"""
Reference Extraction and Validation Pipeline
Usage:
    # Single file
    python main.py paper.pdf
    
    # Multiple files with validation
    python main.py paper1.pdf paper2.pdf --validate
    
    # Directory with parallel processing
    python main.py ./papers/ --validate --workers 3
    
    # With output
    python main.py ./papers/ --validate --output results.json
"""

import os
import sys
import json
import logging
import shutil
import tempfile
import subprocess
import time
import urllib.request
import urllib.error
from pathlib import Path
from typing import List, Optional, Dict, Any
from dataclasses import dataclass, field

from src.reference_extractor import (
    ThesisReferenceExtractor,
    ExtractorConfig,
    Reference,
    GrobidServiceError,
    TEIParsingError
)
from src.reference_validator import (
    ReferenceValidator,
    ValidationConfig,
    ValidationResult
)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


@dataclass
class Config:
    email: str = field(default_factory=lambda: os.getenv("SCHOLAR_API_EMAIL", ""))
    input_dir: str = "./input"
    output_dir: str = "./output"
    n: int = 4                            
    consolidate_citations: bool = True 
    validate: bool = True
    min_confidence: float = 0.75
    validation_timeout: int = 10
    enable_cache: bool = True
    validate_year: bool = True
    validation_workers: int = 5
    output_file: Optional[str] = None
    verbose: bool = False
    quiet: bool = False

    def __post_init__(self):
        if self.validate and not self.email:
            raise ValueError(
                "Email is required for validation.\n"
                "  1. Set SCHOLAR_API_EMAIL environment variable, or\n"
                "  2. Use --email flag"
            )
        if not 0.0 <= self.min_confidence <= 1.0:
            raise ValueError("min_confidence must be between 0.0 and 1.0")
        if self.validation_workers < 1:
            raise ValueError("validation_workers must be at least 1")
        os.makedirs(self.output_dir, exist_ok=True)


@dataclass
class ProcessingResult:
    pdf_path: str
    success: bool = False
    error: Optional[str] = None
    references: List[Reference] = field(default_factory=list)
    validation_results: List[Optional[ValidationResult]] = field(default_factory=list)

    @property
    def extracted_count(self) -> int:
        return len(self.references)

    @property
    def validated_count(self) -> int:
        return sum(1 for v in self.validation_results if v)

# def check_grobid_running(auto_start: bool = True) -> bool:
#     grobid_url = "http://localhost:8070/api/isalive"

#     try:
#         urllib.request.urlopen(grobid_url, timeout=2)
#         logger.info("Grobid server is running")
#         return True
#     except (urllib.error.URLError, Exception):
#         logger.warning("Grobid server is not running")

#     if not auto_start:
#         return False

#     logger.info("Attempting to start Grobid...")
#     script_path = Path(__file__).parent / "start_grobid.sh"

#     if not script_path.exists():
#         logger.warning(f"start_grobid.sh not found at {script_path}")
#         _print_grobid_instructions()
#         return False

#     try:
#         subprocess.run(["chmod", "+x", str(script_path)], check=True)
#         result = subprocess.run(
#             [str(script_path), "start"],
#             capture_output=True, text=True, timeout=60
#         )
#         if result.returncode == 0:
#             if _wait_for_grobid(timeout=30):
#                 logger.info("Grobid started successfully")
#                 return True
#             else:
#                 logger.error("Grobid started but not responding")
#                 return False
#         else:
#             logger.error(f"Failed to start Grobid: {result.stderr}")
#     except subprocess.TimeoutExpired:
#         logger.error("Timeout waiting for Grobid to start")
#     except Exception as e:
#         logger.error(f"Error starting Grobid: {e}")

#     _print_grobid_instructions()
#     return False


def _wait_for_grobid(timeout: int = 30) -> bool:
    start_time = time.time()
    while time.time() - start_time < timeout:
        try:
            resp = urllib.request.urlopen("http://localhost:8070/api/isalive", timeout=2)
            if resp.status == 200:
                return True
        except Exception:
            pass
        time.sleep(2)
    return False


# def _print_grobid_instructions():
#     logger.error("\nPlease start Grobid manually:")
#     logger.error("  docker run --rm --gpus all --init --ulimit core=0 -p 8070:8070 grobid/grobid:0.8.2-full")

def resolve_input(paths: List[str]):
    """
    Turn CLI arguments into a single input directory.
    Returns (input_dir, needs_cleanup).
    """
    if len(paths) == 1 and os.path.isdir(paths[0]):
        return paths[0], False

    tmp = tempfile.mkdtemp()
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
            logger.warning(f"Skipping non-PDF / non-directory: {p}")

    if found == 0:
        shutil.rmtree(tmp, ignore_errors=True)
        logger.error("No PDF files found in the given paths")
        return None, True

    logger.info(f"Collected {found} PDF(s) into input directory")
    return tmp, True

def validate_references(
    references: List[Reference],
    config: Config,
) -> List[Optional[ValidationResult]]:
    if not references:
        return []

    val_config = ValidationConfig(
        MAX_WORKERS=config.validation_workers,
        MIN_CONFIDENCE=config.min_confidence,
        DEFAULT_TIMEOUT=config.validation_timeout,
        ENABLE_CACHING=config.enable_cache,
        VALIDATE_YEAR=config.validate_year,
    )

    try:
        validator = ReferenceValidator(email=config.email, config=val_config)
        # FIX: was converting Reference objects to dicts here, then passing to
        # validate_references_parallel() which calls validate_reference(ref)
        # using ref.doi / ref.title attribute access. Dicts don't have attributes.
        # Now we pass the Reference objects directly — which is what the validator expects.
        return validator.validate_references_parallel(
            references, max_workers=config.validation_workers
        )
    except Exception as e:
        logger.error(f"Validation failed: {e}")
        return []


def run_pipeline(input_dir: str, config: Config) -> List[ProcessingResult]:
    extractor = ThesisReferenceExtractor(ExtractorConfig(
        input_dir=input_dir,
        output_dir=config.output_dir,
        n=config.n,
        consolidate_citations=config.consolidate_citations,
    ))

    try:
        batch = extractor.extract_batch()
    except GrobidServiceError as e:
        logger.error(f"✗ Extraction failed: {e}")
        pdfs = sorted(Path(input_dir).glob("*.pdf"))
        return [
            ProcessingResult(pdf_path=str(p), success=False, error=str(e))
            for p in pdfs
        ]

    results: List[ProcessingResult] = []

    try:
        from tqdm import tqdm
        use_tqdm = not config.quiet
    except ImportError:
        use_tqdm = False

    items = list(batch.items())
    iterator = tqdm(items, desc="Validating") if (use_tqdm and config.validate) else items

    for stem, refs in iterator:
        result = ProcessingResult(
            pdf_path=f"{stem}.pdf",
            success=True,
            references=refs,
        )

        if config.validate and refs:
            try:
                result.validation_results = validate_references(refs, config)
                logger.info(
                    f"✓ {stem}.pdf: {result.extracted_count} extracted, "
                    f"{result.validated_count} validated"
                )
            except Exception as e:
                logger.error(f"✗ {stem}.pdf validation failed: {e}")
        else:
            logger.info(f"✓ {stem}.pdf: {result.extracted_count} references extracted")

        results.append(result)

    return results

def print_references(result: ProcessingResult, show_validation: bool = False):
    if not result.success:
        print(f"\n✗ {Path(result.pdf_path).name}: {result.error}")
        return

    print(f"\n{'='*60}")
    print(f"  {Path(result.pdf_path).name} — {result.extracted_count} references")
    print(f"{'='*60}")

    if not result.references:
        print("  (none)")
        return

    for i, ref in enumerate(result.references, 1):
        print(f"\n[{i}] {ref.title}")
        if ref.authors:
            print(f"    Authors: {', '.join(ref.authors[:3])}", end="")
            if len(ref.authors) > 3:
                print(f" et al. (+{len(ref.authors)-3} more)", end="")
            print()
        if ref.year:
            print(f"    Year: {ref.year}")
        if ref.journal:
            print(f"    Journal: {ref.journal}")
        if ref.doi:
            print(f"    DOI: {ref.doi}")
        if ref.publisher:
            print(f"    Publisher: {ref.publisher}")
        if show_validation and i <= len(result.validation_results):
            val = result.validation_results[i - 1]
            if val:
                print(f"    ✓ Validated via {val.source} (confidence: {val.confidence:.2f})")
                if val.doi and val.doi != ref.doi:
                    print(f"      Validated DOI: {val.doi}")
            else:
                print(f"    ✗ Could not validate")


def print_summary(results: List[ProcessingResult], config: Config):
    total_pdfs = len(results)
    successful = sum(1 for r in results if r.success)
    failed = total_pdfs - successful
    total_refs = sum(r.extracted_count for r in results)
    total_validated = sum(r.validated_count for r in results)

    print(f"\n{'='*60}")
    print("SUMMARY")
    print(f"{'='*60}")
    print(f"PDFs: {total_pdfs}  ✓ {successful}  ✗ {failed}")
    print(f"References extracted: {total_refs}")

    if config.validate and total_refs > 0:
        print(f"References validated: {total_validated} ({total_validated/total_refs*100:.1f}%)")

        high = sum(1 for r in results for v in r.validation_results if v and v.confidence >= 0.9)
        med  = sum(1 for r in results for v in r.validation_results if v and 0.75 <= v.confidence < 0.9)
        if total_validated > 0:
            print(f"  High confidence (≥0.90): {high}")
            print(f"  Medium confidence (0.75-0.89): {med}")

            sources: Dict[str, int] = {}
            for r in results:
                for v in r.validation_results:
                    if v:
                        sources[v.source] = sources.get(v.source, 0) + 1
            if sources:
                print("  Sources:", ", ".join(f"{s} ({c})" for s, c in sorted(sources.items(), key=lambda x: -x[1])))

    print(f"{'='*60}\n")


def save_results(results: List[ProcessingResult], output_path: str):
    output_data = {}
    for result in results:
        refs_data = [
            {
                'title': r.title, 'authors': r.authors, 'year': r.year,
                'doi': r.doi, 'journal': r.journal, 'publisher': r.publisher,
            }
            for r in result.references
        ]
        val_data = [v.to_dict() if v else None for v in result.validation_results]
        output_data[result.pdf_path] = {
            'success': result.success,
            'error': result.error,
            'extracted_count': result.extracted_count,
            'validated_count': result.validated_count,
            'references': refs_data,
            'validation_results': val_data,
        }

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(output_data, f, indent=2, ensure_ascii=False)
    logger.info(f"✓ Results saved to {output_path}")

def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description='Extract and validate references from PDFs',
        epilog='''
        Examples:
        %(prog)s ./papers/
        %(prog)s paper.pdf
        %(prog)s ./papers/ --validate
        %(prog)s ./papers/ --validate --output results.json

        Environment Variables:
        SCHOLAR_API_EMAIL    Email for validation API (required only with --validate)
        ''',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    parser.add_argument('pdf_files', nargs='+',
                       help='PDF file(s) or directory containing PDFs')
    parser.add_argument('--email',
                       default=os.getenv("SCHOLAR_API_EMAIL", ""),
                       help='Email for validation API')
    parser.add_argument('-n', type=int, default=5,
                       help='Grobid concurrency level (default: 5)')
    parser.add_argument('--output-dir', default='./output',
                       help='Output directory for TEI files (default: ./output)')
    parser.add_argument('--validate', action='store_true',
                       help='Validate references against academic databases')
    parser.add_argument('--min-confidence', type=float, default=0.75,
                       help='Minimum confidence for validation (default: 0.75)')
    parser.add_argument('--validation-timeout', type=int, default=10,
                       help='Validation API timeout in seconds (default: 10)')
    parser.add_argument('--no-cache', action='store_true',
                       help='Disable validation caching')
    parser.add_argument('--no-year-validation', action='store_true',
                       help='Disable year validation')
    parser.add_argument('--validation-workers', type=int, default=5,
                       help='Parallel validation workers (default: 5)')
    parser.add_argument('--output', '-o', help='Save results to JSON file')
    parser.add_argument('--verbose', '-v', action='store_true')
    parser.add_argument('--quiet', '-q', action='store_true')

    args = parser.parse_args()

    if args.quiet:
        logging.getLogger().setLevel(logging.ERROR)
    elif args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    input_dir, needs_cleanup = resolve_input(args.pdf_files)
    if input_dir is None:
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
            validation_workers=args.validation_workers,
            output_file=args.output,
            verbose=args.verbose,
            quiet=args.quiet,
        )
    except ValueError as e:
        logger.error(f"Configuration error: {e}")
        if needs_cleanup:
            shutil.rmtree(input_dir, ignore_errors=True)
        return 1

    try:
        # if not check_grobid_running(auto_start=True):
        #     logger.error("\nCannot proceed without Grobid server")
        #     return 1

        results = run_pipeline(input_dir, config)

        if not config.quiet:
            for result in results:
                print_references(result, show_validation=config.validate)

        print_summary(results, config)

        if config.output_file:
            save_results(results, config.output_file)

        successful = sum(1 for r in results if r.success)
        failed = len(results) - successful
        if failed == 0:
            return 0
        elif successful > 0:
            return 1
        else:
            return 2

    finally:
        if needs_cleanup:
            shutil.rmtree(input_dir, ignore_errors=True)

def quick_extract(pdf_path: str) -> List[Reference]:
    """
    Quick single-file extraction.

    >>> from main import quick_extract
    >>> refs = quick_extract("paper.pdf")
    >>> print(f"Found {len(refs)} references")
    """
    tmp = tempfile.mkdtemp()
    try:
        shutil.copy2(pdf_path, tmp)
        extractor = ThesisReferenceExtractor(ExtractorConfig(
            input_dir=tmp,
            output_dir="./output",
        ))
        batch = extractor.extract_batch()
        return batch.get(Path(pdf_path).stem, [])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def quick_validate(pdf_path: str, email: Optional[str] = None) -> Dict[str, Any]:
    """
    Quick extraction + validation.

    >>> from main import quick_validate
    >>> result = quick_validate("paper.pdf")
    >>> print(f"Validated {result['validated_count']} refs")
    """
    email = email or os.getenv("SCHOLAR_API_EMAIL", "")
    if not email:
        raise ValueError("Email required. Set SCHOLAR_API_EMAIL or pass email argument")

    references = quick_extract(pdf_path)

    val_config = ValidationConfig(ENABLE_CACHING=True, MAX_WORKERS=5)
    validator = ReferenceValidator(email=email, config=val_config)

    validation_results = validator.validate_references_parallel(references)

    return {
        'references': references,
        'validation_results': validation_results,
        'extracted_count': len(references),
        'validated_count': sum(1 for v in validation_results if v),
    }


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        logger.info("\nInterrupted by user")
        sys.exit(130)
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)