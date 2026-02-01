import os
import re
import json
import hashlib
import time
import logging
import xml.etree.ElementTree as ET
from typing import List, Dict, Optional, Any, Callable
from dataclasses import dataclass, field
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from difflib import SequenceMatcher

from crossref.restful import Works
from scholarly import scholarly
from pyalex import Works as OpenAlexWorks
import pyalex

try:
    from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
    TENACITY_AVAILABLE = True
except ImportError:
    TENACITY_AVAILABLE = False
    logging.warning("tenacity not available - retry logic disabled. Install: pip install tenacity")

try:
    from pydantic import BaseModel, Field, validator
    PYDANTIC_AVAILABLE = True
except ImportError:
    PYDANTIC_AVAILABLE = False
    logging.warning("pydantic not available - data validation disabled. Install: pip install pydantic")


logger = logging.getLogger(__name__)


@dataclass
class Reference:
    title: str
    authors: List[str] = field(default_factory=list)
    year: Optional[str] = None
    doi: Optional[str] = None
    journal: Optional[str] = None
    publisher: Optional[str] = None


@dataclass
class ValidationResult:
    source: str
    title: str
    doi: Optional[str] = None
    year: Optional[str] = None
    url: Optional[str] = None
    confidence: float = 0.0
    authors: Optional[List[str]] = None
    raw: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            'source': self.source,
            'title': self.title,
            'doi': self.doi,
            'year': self.year,
            'url': self.url,
            'confidence': self.confidence,
            'authors': self.authors
        }


@dataclass
class ValidationConfig:
    DEFAULT_TIMEOUT: int = 10
    GOOGLE_SCHOLAR_TIMEOUT: int = 5
    SIMILARITY_THRESHOLD: float = 0.75
    MIN_CONFIDENCE: float = 0.75
    MAX_WORKERS: int = 5
    ENABLE_CACHING: bool = True
    MAX_CACHE_SIZE: int = 1000
    CROSSREF_RATE_LIMIT: float = 5.0
    OPENALEX_RATE_LIMIT: float = 10.0
    SCHOLAR_RATE_LIMIT: float = 0.5
    RETRY_ATTEMPTS: int = 3
    RETRY_MIN_WAIT: float = 1.0
    RETRY_MAX_WAIT: float = 10.0
    VALIDATE_YEAR: bool = True
    YEAR_TOLERANCE: int = 1
    MATCH_ALL_AUTHORS: bool = False


if PYDANTIC_AVAILABLE:
    class ReferenceModel(BaseModel):
        title: str = Field(..., min_length=1)
        authors: List[str] = Field(default_factory=list)
        year: Optional[str] = None
        doi: Optional[str] = None

        @validator('year')
        def validate_year(cls, v):
            if v and not v[:4].isdigit():
                logger.warning(f'Year format looks incorrect: {v}')
            return v

        @validator('doi')
        def validate_doi(cls, v):
            if v and not v.startswith('10.'):
                logger.warning(f'DOI format looks incorrect: {v}')
            return v


def normalize_doi(doi: str) -> str:
    if not doi:
        return ""
    doi = doi.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:", "doi "):
        if doi.startswith(prefix):
            doi = doi[len(prefix):]
    return doi.strip()


def normalize_title(title: str) -> str:
    if not title:
        return ""
    title = ' '.join(title.split())
    title = re.sub(r'[^\w\s]', ' ', title)
    return title.lower().strip()


def extract_year(when: str) -> str:
    if not when:
        return ""
    year = when.strip()[:4]
    return year if year.isdigit() else ""


class RateLimiter:
    def __init__(self, calls_per_second: float):
        self.min_interval = 1.0 / calls_per_second
        self.last_call = 0.0
        self.lock = Lock()

    def wait(self):
        with self.lock:
            elapsed = time.time() - self.last_call
            if elapsed < self.min_interval:
                time.sleep(self.min_interval - elapsed)
            self.last_call = time.time()


class LRUCacheManager:
    def __init__(self, max_size: int = 1000):
        self.max_size = max_size
        self.cache = OrderedDict()
        self.lock = Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> Optional[Any]:
        with self.lock:
            if key in self.cache:
                self.cache.move_to_end(key)
                self.hits += 1
                return self.cache[key]
            self.misses += 1
            return None

    def set(self, key: str, value: Any):
        with self.lock:
            self.cache[key] = value
            self.cache.move_to_end(key)
            if len(self.cache) > self.max_size:
                self.cache.popitem(last=False)

    def get_key(self, *args, **kwargs) -> str:
        data = json.dumps((args, sorted(kwargs.items())), sort_keys=True)
        return hashlib.sha256(data.encode()).hexdigest()

    def get_stats(self) -> Dict[str, Any]:
        total = self.hits + self.misses
        return {
            'hits': self.hits,
            'misses': self.misses,
            'hit_rate': (self.hits / total * 100) if total > 0 else 0,
            'size': len(self.cache)
        }

    def clear(self):
        with self.lock:
            self.cache.clear()


class TEIReferenceParser:
    def __init__(self):
        self.ns = {'tei': 'http://www.tei-c.org/ns/1.0'}

    def parse_tei_file(self, tei_path: str) -> List[Reference]:
        if not os.path.exists(tei_path):
            raise FileNotFoundError(f"TEI file not found: {tei_path}")

        try:
            tree = ET.parse(tei_path)
            root = tree.getroot()
        except ET.ParseError as e:
            raise ValueError(f"Invalid TEI XML: {e}")

        bibl_elements = root.findall('.//tei:listBibl/tei:biblStruct', self.ns)
        references = []

        for bibl in bibl_elements:
            ref = self._parse_single_reference(bibl)
            if ref and ref.title and len(ref.title) >= 10:
                if PYDANTIC_AVAILABLE:
                    try:
                        ReferenceModel(
                            title=ref.title, authors=ref.authors,
                            year=ref.year, doi=ref.doi
                        )
                    except Exception as e:
                        logger.debug(f"Pydantic validation warning: {e}")
                references.append(ref)

        logger.info(f"Parsed {len(references)} references from TEI")
        return references

    def _parse_single_reference(self, bibl: ET.Element) -> Optional[Reference]:
        ref = Reference(title="")

        analytic_title = (
            bibl.find('.//tei:analytic/tei:title[@type="main"]', self.ns) or
            bibl.find('.//tei:analytic/tei:title[@level="a"]', self.ns)
        )
        monogr_title = bibl.find('.//tei:monogr/tei:title', self.ns)

        title_elem = analytic_title or monogr_title or bibl.find('.//tei:title', self.ns)
        if title_elem is not None and title_elem.text:
            ref.title = title_elem.text.strip()

        for persName in bibl.findall('.//tei:analytic/tei:author/tei:persName', self.ns):
            parts = []
            for child in persName:
                if child.text and child.text.strip():
                    parts.append(child.text.strip())
            if parts:
                ref.authors.append(" ".join(parts))

        if not ref.authors:
            org_elem = bibl.find('.//tei:author/tei:orgName', self.ns)
            if org_elem is not None and org_elem.text:
                ref.authors.append(org_elem.text.strip())

        date_elem = bibl.find('.//tei:monogr/tei:imprint/tei:date[@type="published"]', self.ns)
        if date_elem is not None:
            ref.year = extract_year(date_elem.get('when', ''))

        doi_elem = bibl.find('.//tei:idno[@type="DOI"]', self.ns)
        if doi_elem is not None and doi_elem.text:
            ref.doi = normalize_doi(doi_elem.text)

        if analytic_title and monogr_title is not None and monogr_title.text:
            ref.journal = monogr_title.text.strip()

        publisher_elem = bibl.find('.//tei:monogr/tei:imprint/tei:publisher', self.ns)
        if publisher_elem is not None and publisher_elem.text:
            ref.publisher = publisher_elem.text.strip()

        return ref


class ReferenceValidator:
    def __init__(self, email: str = "", config: Optional[ValidationConfig] = None):
        self.email = email
        self.config = config or ValidationConfig()

        self.crossref = Works()
        pyalex.config.email = email
        logger.info(f"PyAlex polite pool enabled: {email}")

        self.rate_limiters = {
            'crossref': RateLimiter(self.config.CROSSREF_RATE_LIMIT),
            'openalex': RateLimiter(self.config.OPENALEX_RATE_LIMIT),
            'scholar': RateLimiter(self.config.SCHOLAR_RATE_LIMIT)
        }

        self.cache = LRUCacheManager(self.config.MAX_CACHE_SIZE) if self.config.ENABLE_CACHING else None
        self.tei_parser = TEIReferenceParser()

        self._retry_decorator = self._build_retry_decorator()

        logger.info("ReferenceValidator initialized")

    def _get_similarity(self, str1: str, str2: str) -> float:
        if not str1 or not str2:
            return 0.0
        return SequenceMatcher(None, normalize_title(str1), normalize_title(str2)).ratio()

    def _validate_year(self, ref_year: Optional[str], result_year: Optional[str]) -> bool:
        if not self.config.VALIDATE_YEAR or not ref_year or not result_year:
            return True
        try:
            return abs(int(ref_year[:4]) - int(result_year[:4])) <= self.config.YEAR_TOLERANCE
        except (ValueError, IndexError):
            return True

    def _calculate_confidence(
        self,
        title_similarity: float,
        author_similarity: float = 0.5,
        year_match: bool = True,
        has_doi: bool = False
    ) -> float:
        confidence = 0.6 * title_similarity + 0.2 * author_similarity
        if year_match:
            confidence += 0.1
        if has_doi:
            confidence = min(1.0, confidence + 0.1)
        return confidence

    def _match_authors(self, ref_authors: List[str], result_authors: List[str]) -> float:
        if not ref_authors or not result_authors:
            return 0.5

        if self.config.MATCH_ALL_AUTHORS:
            total_sim = sum(
                max(self._get_similarity(ra, res_a) for res_a in result_authors)
                for ra in ref_authors
            )
            return total_sim / len(ref_authors)

        return max(
            self._get_similarity(ref_authors[0].lower(), a.lower())
            for a in result_authors
        )

    def _build_retry_decorator(self):
        if TENACITY_AVAILABLE:
            return retry(
                stop=stop_after_attempt(self.config.RETRY_ATTEMPTS),
                wait=wait_exponential(
                    multiplier=1,
                    min=self.config.RETRY_MIN_WAIT,
                    max=self.config.RETRY_MAX_WAIT
                ),
                retry=retry_if_exception_type((ConnectionError, TimeoutError)),
                before_sleep=lambda rs: logger.debug(f"Retrying after {rs.outcome.exception()}")
            )
        return lambda f: f

    def validate_with_crossref_doi(self, doi: str) -> Optional[ValidationResult]:
        if not doi:
            return None

        doi = normalize_doi(doi)

        if self.cache:
            cache_key = self.cache.get_key('crossref_doi', doi=doi)
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached

        self.rate_limiters['crossref'].wait()

        @self._retry_decorator
        def _call():
            return self.crossref.doi(doi)

        try:
            result = _call()
            if not result:
                return None

            title = result.get('title', [''])[0] if result.get('title') else ''
            authors = [
                f"{a.get('given', '')} {a.get('family', '')}".strip()
                for a in result.get('author', [])
                if a.get('given') or a.get('family')
            ]

            year_parts = (result.get('published-print') or {}).get('date-parts', [[]])
            year = str(year_parts[0][0]) if year_parts and year_parts[0] else ''

            confidence = self._calculate_confidence(
                title_similarity=1.0,  
                author_similarity=1.0,
                year_match=True,
                has_doi=True
            )

            validation_result = ValidationResult(
                source='crossref_doi',
                title=title,
                doi=doi,
                year=year,
                url=result.get('URL', ''),
                confidence=confidence,
                authors=authors,
                raw=result
            )

            if self.cache:
                self.cache.set(cache_key, validation_result)

            return validation_result

        except KeyboardInterrupt:
            raise
        except Exception as e:
            logger.debug(f"Crossref DOI lookup failed: {e}")
            return None

    def validate_with_crossref_search(
        self,
        title: str,
        authors: Optional[List[str]] = None,
        year: Optional[str] = None
    ) -> Optional[ValidationResult]:
        if not title:
            return None

        if self.cache:
            cache_key = self.cache.get_key(
                'crossref_search', title=title,
                author=authors[0] if authors else ''
            )
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached

        self.rate_limiters['crossref'].wait()

        try:
            query = f'{title} {authors[0]}' if authors else title
            results = self.crossref.query(query).sample(5)

            for item in results:
                result_title = item.get('title', [''])[0] if item.get('title') else ''
                title_sim = self._get_similarity(title, result_title)

                if title_sim < self.config.SIMILARITY_THRESHOLD:
                    continue

                result_authors = [
                    f"{a.get('given', '')} {a.get('family', '')}".strip()
                    for a in item.get('author', [])
                    if a.get('given') or a.get('family')
                ]

                author_sim = self._match_authors(authors or [], result_authors)

                year_parts = (item.get('published-print') or {}).get('date-parts', [[]])
                result_year = str(year_parts[0][0]) if year_parts and year_parts[0] else ''
                year_match = self._validate_year(year, result_year)

                confidence = self._calculate_confidence(
                    title_sim, author_sim, year_match, has_doi=bool(item.get('DOI'))
                )

                if confidence >= self.config.MIN_CONFIDENCE:
                    validation_result = ValidationResult(
                        source='crossref_search',
                        title=result_title,
                        doi=normalize_doi(item.get('DOI', '')),
                        year=result_year,
                        url=item.get('URL', ''),
                        confidence=confidence,
                        authors=result_authors,
                        raw=item
                    )

                    if self.cache:
                        self.cache.set(cache_key, validation_result)

                    return validation_result

        except KeyboardInterrupt:
            raise
        except Exception as e:
            logger.debug(f"Crossref search failed: {e}")

        return None


    def validate_with_openalex(
        self,
        title: str,
        authors: Optional[List[str]] = None,
        year: Optional[str] = None
    ) -> Optional[ValidationResult]:
        if not title:
            return None

        if self.cache:
            cache_key = self.cache.get_key('openalex', title=title, author=authors[0] if authors else '')
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached

        self.rate_limiters['openalex'].wait()

        try:
            works = OpenAlexWorks().search(title).get()
            if not works:
                return None

            for result in works[:5]:
                result_title = result.get('display_name') or result.get('title', '')
                title_sim = self._get_similarity(title, result_title)

                if title_sim < self.config.SIMILARITY_THRESHOLD:
                    continue

                result_authors = [
                    a.get('author', {}).get('display_name', '')
                    for a in result.get('authorships', [])
                    if a.get('author', {}).get('display_name')
                ]

                author_sim = self._match_authors(authors or [], result_authors)
                result_year = str(result.get('publication_year', ''))
                year_match = self._validate_year(year, result_year)

                confidence = self._calculate_confidence(
                    title_sim, author_sim, year_match, has_doi=bool(result.get('doi'))
                )

                if confidence >= self.config.MIN_CONFIDENCE:
                    validation_result = ValidationResult(
                        source='openalex',
                        title=result_title,
                        doi=normalize_doi(result.get('doi', '')),
                        year=result_year,
                        url=result.get('id', ''),
                        confidence=confidence,
                        authors=result_authors,
                        raw=result
                    )

                    if self.cache:
                        self.cache.set(cache_key, validation_result)

                    return validation_result

        except Exception as e:
            logger.debug(f"OpenAlex search failed: {e}")

        return None

    def validate_with_google_scholar(
        self,
        title: str,
        authors: Optional[List[str]] = None,
        year: Optional[str] = None
    ) -> Optional[ValidationResult]:
        if not title:
            return None

        if self.cache:
            cache_key = self.cache.get_key('google_scholar', title=title)
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached

        self.rate_limiters['scholar'].wait()

        try:
            result = next(scholarly.search_pubs(title), None)
            if not result:
                return None

            bib = result.get('bib', {})
            result_title = bib.get('title', '')
            title_sim = self._get_similarity(title, result_title)

            if title_sim < self.config.SIMILARITY_THRESHOLD:
                return None

            result_authors = bib.get('author', [])
            if isinstance(result_authors, str):
                result_authors = [result_authors]

            author_sim = self._match_authors(authors or [], result_authors)
            result_year = bib.get('pub_year', '')
            year_match = self._validate_year(year, result_year)

            confidence = self._calculate_confidence(
                title_sim, author_sim, year_match, has_doi=False
            )

            if confidence >= self.config.MIN_CONFIDENCE:
                validation_result = ValidationResult(
                    source='google_scholar',
                    title=result_title,
                    doi=None,
                    year=result_year,
                    url=result.get('pub_url', ''),
                    confidence=confidence,
                    authors=result_authors,
                    raw=result
                )

                if self.cache:
                    self.cache.set(cache_key, validation_result)

                return validation_result

        except StopIteration:
            logger.debug("Google Scholar: No results")
        except Exception as e:
            logger.warning(f"Google Scholar search failed: {e}")

        return None

    def validate_reference(self, ref: Reference) -> Optional[ValidationResult]:
        if ref.doi:
            result = self.validate_with_crossref_doi(ref.doi)
            if result and result.confidence >= self.config.MIN_CONFIDENCE:
                return result

        if not ref.title:
            return None

        for method in (
            self.validate_with_crossref_search,
            self.validate_with_openalex,
            self.validate_with_google_scholar,
        ):
            result = method(ref.title, ref.authors, ref.year)
            if result and result.confidence >= self.config.MIN_CONFIDENCE:
                return result

        return None

    def validate_references_parallel(
        self,
        references: List[Reference],
        max_workers: Optional[int] = None,
        progress_callback: Optional[Callable[[int, int], None]] = None
    ) -> List[Optional[ValidationResult]]:
        max_workers = max_workers or self.config.MAX_WORKERS
        results = [None] * len(references)
        completed = 0

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_idx = {
                executor.submit(self.validate_reference, ref): idx
                for idx, ref in enumerate(references)
            }

            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                try:
                    results[idx] = future.result()
                except Exception as e:
                    logger.error(f"Validation failed for reference {idx}: {e}")

                completed += 1
                if progress_callback:
                    progress_callback(completed, len(references))
                elif completed % 10 == 0:
                    logger.info(f"Progress: {completed}/{len(references)}")

        return results

    def process_tei_file(
        self,
        tei_path: str,
        use_parallel: bool = True,
        show_progress: bool = True
    ) -> Dict[str, Any]:
        references = self.tei_parser.parse_tei_file(tei_path)

        if use_parallel:
            validation_results = self.validate_references_parallel(references)
        else:
            validation_results = [self.validate_reference(ref) for ref in references]

        results = {
            'total': len(references),
            'validated': sum(1 for r in validation_results if r),
            'not_found': sum(1 for r in validation_results if not r),
            'references': references,
            'validations': validation_results
        }

        if show_progress:
            self._print_summary(results)

        if self.cache:
            stats = self.cache.get_stats()
            logger.info(f"Cache: {stats['hits']} hits, {stats['misses']} misses, {stats['hit_rate']:.1f}% hit rate")

        return results

    def _print_summary(self, results: Dict[str, Any]):
        total = results['total']
        validated = results['validated']
        validations = results['validations']

        high_conf = sum(1 for r in validations if r and r.confidence >= 0.9)
        med_conf = sum(1 for r in validations if r and 0.75 <= r.confidence < 0.9)

        sources: Dict[str, int] = {}
        for r in validations:
            if r:
                sources[r.source] = sources.get(r.source, 0) + 1

        print(f"\n{'='*80}")
        print("VALIDATION SUMMARY")
        print(f"{'='*80}")
        print(f"Total references: {total}")
        print(f"Validated: {validated} ({validated/total*100:.1f}%)" if total else "Validated: 0")
        print(f"\nBy confidence:")
        print(f"  High (≥0.90): {high_conf}")
        print(f"  Medium (0.75-0.89): {med_conf}")
        print(f"  Failed: {total - validated}")
        print(f"\nBy source:")
        for source, count in sorted(sources.items()):
            print(f"  {source}: {count}")
        print(f"{'='*80}\n")

    def export_results(self, results: Dict[str, Any], output_format: str = 'json') -> str:
        validations = results['validations']
        references = results['references']

        if output_format == 'json':
            data = [
                {
                    'reference': {
                        'title': ref.title, 'authors': ref.authors,
                        'year': ref.year, 'doi': ref.doi
                    },
                    'validation': val.to_dict() if val else None
                }
                for ref, val in zip(references, validations)
            ]
            return json.dumps(data, indent=2, ensure_ascii=False)

        elif output_format == 'csv':
            import csv
            import io

            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(['Title', 'Authors', 'Year', 'Status', 'Source', 'Confidence', 'DOI'])

            for ref, val in zip(references, validations):
                writer.writerow([
                    ref.title,
                    '; '.join(ref.authors),
                    ref.year,
                    'validated' if val else 'not_found',
                    val.source if val else 'N/A',
                    f"{val.confidence:.2f}" if val else 'N/A',
                    val.doi if val else 'N/A'
                ])

            return output.getvalue()

        else:
            lines = ["VALIDATION RESULTS", f"{'='*80}", ""]
            for i, (ref, val) in enumerate(zip(references, validations), 1):
                lines.append(f"[{i}] {ref.title}")
                if val:
                    lines.append(f"    ✓ Validated via {val.source} (confidence: {val.confidence:.2f})")
                else:
                    lines.append(f"    ✗ Not found")
                lines.append("")
            return "\n".join(lines)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.cache:
            logger.info(f"Final cache stats: {self.cache.get_stats()}")
        logger.info("ReferenceValidator session ended")
        return False