import os
import sys
import json
import logging
import shutil
import tempfile
import asyncio
import urllib.request
from pathlib import Path
from typing import List, Optional, Dict, Any
from dataclasses import dataclass, field

from .reference_extractor import (
    ThesisReferenceExtractor,
    ExtractorConfig,
    GrobidServiceError,
)
from .models import Reference, ValidationResult
from .reference_validator import ReferenceValidator, ValidationConfig
from .reference_scorer import ReferenceScorer, ReferenceScore

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


@dataclass
class Config:
    email: str = field(default_factory=lambda: os.getenv("EMAIL", ""))
    input_dir: str = "./input"
    output_dir: str = "./output"
    n: int = 8
    consolidate_citations: bool = False
    validate: bool = True
    min_confidence: float = 0.65
    validation_timeout: int = 30
    enable_cache: bool = True
    validate_year: bool = True
    max_concurrent: int = 20
    enable_deduplication: bool = True
    use_tiered_matching: bool = True
    enable_disk_cache: bool = False
    disk_cache_path: str = "./cache.db"
    output_file: Optional[str] = None
    verbose: bool = False
    quiet: bool = False

    def __post_init__(self):
        if self.validate and not self.email:
            raise ValueError("Email required for validation. Set EMAIL or use --email")
        if not 0.0 <= self.min_confidence <= 1.0:
            raise ValueError("min_confidence must be between 0.0 and 1.0")
        os.makedirs(self.output_dir, exist_ok=True)


@dataclass
class ProcessingResult:
    pdf_path: str
    success: bool = False
    error: Optional[str] = None
    references: List[Reference] = field(default_factory=list)
    validation_results: List[Optional[ValidationResult]] = field(default_factory=list)
    scores: List[ReferenceScore] = field(default_factory=list)

    @property
    def extracted_count(self) -> int:
        return len(self.references)

    @property
    def validated_count(self) -> int:
        return sum(1 for v in self.validation_results if v)

    @property
    def average_score(self) -> float:
        if not self.scores:
            return 0.0
        return sum(s.total_score for s in self.scores) / len(self.scores)


def check_grobid_running() -> bool:
    try:
        urllib.request.urlopen("http://localhost:8070/api/isalive", timeout=2)
        logger.info("✓ Grobid server is running")
        return True
    except Exception:
        logger.error("✗ Grobid not running. Start with:")
        logger.error("docker run --rm --init -p 8070:8070 lfoppiano/grobid:latest-full")
        return False


def resolve_input(paths: List[str]):
    if len(paths) == 1 and os.path.isdir(paths[0]):
        return paths[0], False
    tmp = tempfile.mkdtemp()
    try:
        found = 0
        for p in paths:
            path = Path(p)
            if path.is_dir():
                for pdf in path.glob("*.pdf"):
                    shutil.copy2(pdf, tmp)
                    found += 1
            elif path.is_file() and path.suffix.lower() == '.pdf':
                shutil.copy2(path, tmp)
                found += 1
            else:
                logger.warning(f"Skipping: {p}")
        if found == 0:
            logger.error("No PDF files found")
            shutil.rmtree(tmp, ignore_errors=True)
            return None, False
        logger.info(f"Collected {found} PDF(s)")
        return tmp, True
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


async def validate_references_async(
    references: List[Reference],
    config: Config,
) -> List[Optional[ValidationResult]]:
    if not references:
        return []

    val_config = ValidationConfig(
        max_concurrent=config.max_concurrent,
        min_confidence=config.min_confidence,
        default_timeout=config.validation_timeout,
        enable_caching=config.enable_cache,
        validate_year=config.validate_year,
        enable_deduplication=config.enable_deduplication,
        use_tiered_matching=config.use_tiered_matching,
        enable_disk_cache=config.enable_disk_cache,
        disk_cache_path=config.disk_cache_path,
    )

    try:
        async with ReferenceValidator(email=config.email, config=val_config) as validator:
            return await validator.validate_references_batch(references)
    except Exception:
        logger.exception("Validation failed")
        return [None] * len(references)


def validate_references(
    references: List[Reference],
    config: Config,
) -> List[Optional[ValidationResult]]:
    return asyncio.run(validate_references_async(references, config))


def run_pipeline(input_dir: str, config: Config) -> List[ProcessingResult]:
    if not check_grobid_running():
        return [
            ProcessingResult(pdf_path=str(p), success=False, error="Grobid not running")
            for p in sorted(Path(input_dir).glob("*.pdf"))
        ]

    extractor = ThesisReferenceExtractor(ExtractorConfig(
        input_dir=input_dir,
        output_dir=config.output_dir,
        n=config.n,
        consolidate_citations=config.consolidate_citations,
    ))

    try:
        batch = extractor.extract_batch()
    except GrobidServiceError as e:
        logger.error(f"Extraction failed: {e}")
        return [
            ProcessingResult(pdf_path=str(p), success=False, error=str(e))
            for p in sorted(Path(input_dir).glob("*.pdf"))
        ]

    scorer = ReferenceScorer(enable_sjr=True)
    if scorer.enable_sjr and scorer.sjr_lookup:
        sjr_stats = scorer.sjr_lookup.get_stats()
        logger.info(f"SJR enabled: {sjr_stats['total_journals']:,} journals loaded")
    else:
        logger.warning("SJR disabled or failed to load")

    try:
        from tqdm import tqdm
        use_tqdm = not config.quiet
    except ImportError:
        use_tqdm = False

    items = list(batch.items())
    iterator = tqdm(items, desc="Processing", disable=not use_tqdm) if use_tqdm else items

    results: List[ProcessingResult] = []

    for stem, refs in iterator:
        result = ProcessingResult(pdf_path=f"{stem}.pdf", success=True, references=refs)

        if config.validate and refs:
            try:
                logger.info(f"Validating {stem}.pdf ({len(refs)} refs)...")
                result.validation_results = validate_references(refs, config)
                logger.info(
                    f"✓ {stem}.pdf: {result.extracted_count} extracted, "
                    f"{result.validated_count} validated"
                )
            except Exception:
                logger.exception(f"Validation failed for {stem}.pdf")

        if refs:
            ref_dicts = [
                {
                    'title': r.title, 'authors': r.authors, 'year': r.year,
                    'doi': r.doi, 'journal': r.journal,
                    'publisher': r.publisher, 'issn': r.issn,
                }
                for r in refs
            ]
            result.scores = scorer.score_references_batch(
                ref_dicts,
                result.validation_results if config.validate else None,
            )
            logger.info(f"  Average score: {result.average_score:.1f}/100")

        results.append(result)

    return results


def print_references(
    result: ProcessingResult,
    show_validation: bool = False,
    show_scores: bool = False,
) -> None:
    if not result.success:
        print(f"\n✗ {Path(result.pdf_path).name}: {result.error}")
        return

    print(f"\n{'='*60}")
    print(f"  {Path(result.pdf_path).name} — {result.extracted_count} references")
    if result.scores:
        print(f"  Average quality: {result.average_score:.1f}/100")
    print(f"{'='*60}")

    if not result.references:
        print("  (none)")
        return

    for i, ref in enumerate(result.references, 1):
        print(f"\n[{i}] {ref.title}")

        if show_scores and i <= len(result.scores):
            score = result.scores[i - 1]
            print(
                f"    Score: {score.total_score:.0f}/100 ({score.letter_grade}) — "
                f"C:{score.completeness:.0f} R:{score.recency:.0f} "
                f"Q:{score.quality:.0f} V:{score.verification:.0f}"
            )
            if score.sjr_quartile:
                print(f"    📊 {score.sjr_quartile} — {score.quality_details}")

        if ref.authors:
            authors_str = ', '.join(ref.authors[:3])
            if len(ref.authors) > 3:
                authors_str += f" et al. (+{len(ref.authors)-3})"
            print(f"    Authors: {authors_str}")
        if ref.year:
            print(f"    Year: {ref.year}")
        if ref.journal:
            print(f"    Journal: {ref.journal}")
        if ref.doi:
            print(f"    DOI: {ref.doi}")

        if show_validation and i <= len(result.validation_results):
            val = result.validation_results[i - 1]
            if val:
                print(f"    ✓ Validated: {val.source} (confidence={val.confidence:.2f})")
                if val.doi and val.doi != ref.doi:
                    print(f"      Found DOI: {val.doi}")
            else:
                print(f"    ✗ Not validated")


def print_summary(results: List[ProcessingResult], config: Config) -> None:
    total_pdfs = len(results)
    successful = sum(1 for r in results if r.success)
    total_refs = sum(r.extracted_count for r in results)
    total_validated = sum(r.validated_count for r in results)

    print(f"\n{'='*80}")
    print("SUMMARY")
    print(f"{'='*80}")
    print(f"PDFs processed: {total_pdfs} (✓ {successful}  ✗ {total_pdfs - successful})")
    print(f"References extracted: {total_refs}")

    if config.validate and total_refs > 0:
        print(f"References validated: {total_validated} ({total_validated/total_refs*100:.1f}%)")
        high = sum(1 for r in results for v in r.validation_results if v and v.confidence >= 0.9)
        med  = sum(1 for r in results for v in r.validation_results if v and 0.75 <= v.confidence < 0.9)
        if total_validated > 0:
            print(f"  High confidence (≥0.90): {high}")
            print(f"  Medium (0.75-0.89): {med}")
            sources: Dict[str, int] = {}
            for r in results:
                for v in r.validation_results:
                    if v:
                        sources[v.source] = sources.get(v.source, 0) + 1
            if sources:
                print("  Sources:", ", ".join(
                    f"{s}={c}" for s, c in sorted(sources.items(), key=lambda x: -x[1])
                ))

    all_scores = [s for r in results for s in r.scores]
    if all_scores:
        avg = sum(s.total_score for s in all_scores) / len(all_scores)
        grades = {'A': 0, 'B': 0, 'C': 0, 'D': 0, 'F': 0}
        for s in all_scores:
            grades[s.letter_grade] += 1

        print(f"\nQuality Scores:")
        print(f"  Average: {avg:.1f}/100")
        print(f"  Grades: A={grades['A']}, B={grades['B']}, C={grades['C']}, "
              f"D={grades['D']}, F={grades['F']}")

        # FIX: use structured sjr_quartile field, not string-parsing quality_details
        sjr_counts: Dict[str, int] = {'Q1': 0, 'Q2': 0, 'Q3': 0, 'Q4': 0, 'Not in SJR': 0}
        for s in all_scores:
            q = s.sjr_quartile
            if q in sjr_counts:
                sjr_counts[q] += 1
            else:
                sjr_counts['Not in SJR'] += 1

        total_in_sjr = sum(sjr_counts[q] for q in ('Q1', 'Q2', 'Q3', 'Q4'))
        n = len(all_scores)

        print(f"\nSJR Journal Rankings:")
        print(f"  Total references: {n}")
        if n > 0:
            print(f"  In SJR database: {total_in_sjr}/{n} ({total_in_sjr/n*100:.1f}%)")
            print(f"  Not in SJR: {sjr_counts['Not in SJR']}/{n} ({sjr_counts['Not in SJR']/n*100:.1f}%)")

        if total_in_sjr > 0:
            print(f"\n  Quartile distribution (of {total_in_sjr} journals in SJR):")
            labels = {'Q1': 'Q1 (top 25%)', 'Q2': 'Q2 (top 50%)',
                      'Q3': 'Q3 (top 75%)', 'Q4': 'Q4 (indexed)'}
            for q, label in labels.items():
                count = sjr_counts[q]
                pct_sjr = count / total_in_sjr * 100
                pct_all = count / n * 100
                print(f"    {label:16s}: {count:3d} ({pct_sjr:5.1f}% of SJR, {pct_all:5.1f}% of all)")

    print(f"{'='*80}\n")


def save_results(results: List[ProcessingResult], output_path: str) -> None:
    output_data = {}
    for result in results:
        output_data[result.pdf_path] = {
            'success': result.success,
            'error': result.error,
            'extracted': result.extracted_count,
            'validated': result.validated_count,
            'avg_score': result.average_score,
            'references': [
                {'title': r.title, 'authors': r.authors, 'year': r.year,
                 'doi': r.doi, 'journal': r.journal, 'publisher': r.publisher}
                for r in result.references
            ],
            'validations': [v.to_dict() if v else None for v in result.validation_results],
            'scores': [s.to_dict() for s in result.scores],
        }
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(output_data, f, indent=2, ensure_ascii=False)
    logger.info(f"✓ Saved to {output_path}")


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description='Extract and validate references from PDFs',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('pdf_files', nargs='+', help='PDF file(s) or directory')
    parser.add_argument('--email', default=os.getenv("SCHOLAR_API_EMAIL", ""))
    parser.add_argument('-n', type=int, default=8)
    parser.add_argument('--output-dir', default='./output')
    parser.add_argument('--validate', action='store_true')
    parser.add_argument('--min-confidence', type=float, default=0.75)
    parser.add_argument('--validation-timeout', type=int, default=30)
    parser.add_argument('--max-concurrent', type=int, default=20)
    parser.add_argument('--no-cache', action='store_true')
    parser.add_argument('--no-year-validation', action='store_true')
    parser.add_argument('--no-deduplication', action='store_true')
    parser.add_argument('--no-tiered-matching', action='store_true')
    parser.add_argument('--disk-cache', action='store_true')
    parser.add_argument('--output', '-o')
    parser.add_argument('--show-scores', action='store_true')
    parser.add_argument('--verbose', '-v', action='store_true')
    parser.add_argument('--quiet', '-q', action='store_true')
    args = parser.parse_args()

    if args.quiet:
        logging.getLogger().setLevel(logging.ERROR)
    elif args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    input_dir, needs_cleanup = resolve_input(args.pdf_files)
    if not input_dir:
        return 1

    try:
        config = Config(
            email=args.email,
            input_dir=input_dir,
            output_dir=args.output_dir,
            n=args.n,
            validate=args.validate,
            min_confidence=args.min_confidence,
            validation_timeout=args.validation_timeout,
            enable_cache=not args.no_cache,
            validate_year=not args.no_year_validation,
            max_concurrent=args.max_concurrent,
            enable_deduplication=not args.no_deduplication,
            use_tiered_matching=not args.no_tiered_matching,
            enable_disk_cache=args.disk_cache,
            output_file=args.output,
            verbose=args.verbose,
            quiet=args.quiet,
        )
    except ValueError as e:
        logger.error(f"Config error: {e}")
        if needs_cleanup:
            shutil.rmtree(input_dir, ignore_errors=True)
        return 1

    try:
        results = run_pipeline(input_dir, config)
        if not config.quiet:
            for result in results:
                print_references(result, show_validation=config.validate, show_scores=args.show_scores)
        print_summary(results, config)
        if config.output_file:
            save_results(results, config.output_file)
        return 0 if all(r.success for r in results) else 1
    finally:
        if needs_cleanup:
            shutil.rmtree(input_dir, ignore_errors=True)


def quick_extract(pdf_path: str) -> List[Reference]:
    tmp = tempfile.mkdtemp()
    try:
        shutil.copy2(pdf_path, tmp)
        extractor = ThesisReferenceExtractor(ExtractorConfig(input_dir=tmp))
        return extractor.extract_batch().get(Path(pdf_path).stem, [])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def quick_validate(pdf_path: str, email: Optional[str] = None) -> Dict[str, Any]:
    email = email or os.getenv("EMAIL", "")
    if not email:
        raise ValueError("Email required")
    refs = quick_extract(pdf_path)
    config = Config(email=email, validate=True)
    vals = validate_references(refs, config)
    scorer = ReferenceScorer()
    ref_dicts = [
        {'title': r.title, 'authors': r.authors, 'year': r.year,
         'doi': r.doi, 'journal': r.journal, 'publisher': r.publisher, 'issn': r.issn}
        for r in refs
    ]
    scores = scorer.score_references_batch(ref_dicts, vals)
    return {
        'references': refs, 'validations': vals, 'scores': scores,
        'extracted': len(refs),
        'validated': sum(1 for v in vals if v),
        'avg_score': sum(s.total_score for s in scores) / len(scores) if scores else 0.0,
    }


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        logger.info("\nInterrupted")
        sys.exit(130)
    except Exception:
        logger.exception("Fatal error")
        sys.exit(1)