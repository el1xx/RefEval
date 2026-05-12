import os
import re
import json
import hashlib
import time
import logging
import asyncio
import unicodedata
import sqlite3
import xml.etree.ElementTree as ET
from dotenv import load_dotenv
from typing import List, Dict, Optional, Any, Callable, Tuple
from dataclasses import dataclass
from collections import OrderedDict, defaultdict

from habanero import Crossref
from pyalex import Works as OpenAlexWorks
import pyalex

from rapidfuzz import fuzz

try:
    from transliterate import translit
    _TRANSLITERATE_AVAILABLE = True
except ImportError:
    _TRANSLITERATE_AVAILABLE = False

from .models import Reference, ValidationResult

logger = logging.getLogger(__name__)


@dataclass
class ValidationConfig:
    default_timeout: int = 30
    similarity_threshold: float = 0.70
    min_confidence: float = 0.65
    max_concurrent: int = 20
    enable_caching: bool = True
    max_cache_size: int = 5000
    validate_year: bool = True
    year_tolerance: int = 1
    enable_disk_cache: bool = False
    disk_cache_path: str = "./cache.db"
    cache_ttl_hours: int = 168
    enable_deduplication: bool = True
    use_tiered_matching: bool = True
    post_validate_author: bool = True
    chunk_size: int = 100

_TRANSLITERATE_LANGS = ('ru', 'uk', 'bg', 'el', 'mn', 'sr')

def remove_diacritics(text: str) -> str:
    if not text:
        return ""
    nfd = unicodedata.normalize('NFD', text)
    return ''.join(c for c in nfd if unicodedata.category(c) != 'Mn')


def transliterate_text(text: str) -> str:
    if not _TRANSLITERATE_AVAILABLE or not text:
        return text
    for lang in _TRANSLITERATE_LANGS:
        try:
            result = translit(text, lang, reversed=True)
            if result != text:
                return result
        except Exception:
            logger.debug(f"transliterate_text: failed for lang={lang}", exc_info=True)
    return text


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
    title = transliterate_text(title)
    title = remove_diacritics(title)
    title = ' '.join(title.split())
    title = re.sub(r'[^\w\s]', ' ', title)
    return title.lower().strip()


def extract_family_name(author: str) -> str:
    parts = author.strip().split()
    return parts[-1].lower() if parts else ""


def extract_year(when: str) -> str:
    if not when:
        return ""
    year = when.strip()[:4]
    return year if year.isdigit() else ""


def get_similarity(str1: str, str2: str) -> float:
    if not str1 or not str2:
        return 0.0
    return fuzz.ratio(normalize_title(str1), normalize_title(str2)) / 100.0


def get_token_similarity(str1: str, str2: str) -> float:
    if not str1 or not str2:
        return 0.0
    return fuzz.token_set_ratio(normalize_title(str1), normalize_title(str2)) / 100.0

class DiskCache:
    def __init__(self, db_path: str, ttl_hours: int = 24):
        self.db_path = db_path
        self.ttl_seconds = ttl_hours * 3600
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS cache (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    timestamp REAL NOT NULL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_timestamp ON cache(timestamp)")

    def get(self, key: str) -> Optional[str]:
        """Return cached value if it exists and is still fresh, else None."""
        cutoff = time.time() - self.ttl_seconds
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT value FROM cache WHERE key = ? AND timestamp >= ?",
                (key, cutoff),
            ).fetchone()
        return row[0] if row else None

    def set(self, key: str, value: str) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO cache (key, value, timestamp) VALUES (?, ?, ?)",
                (key, value, time.time()),
            )

    def clear_expired(self) -> None:
        cutoff = time.time() - self.ttl_seconds
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("DELETE FROM cache WHERE timestamp < ?", (cutoff,))


class LRUCacheManager:
    def __init__(self, max_size: int = 1000):
        self.max_size = max_size
        self.cache: OrderedDict = OrderedDict()
        self.lock = asyncio.Lock()
        self.hits = 0
        self.misses = 0

    async def get(self, key: str) -> Optional[Any]:
        async with self.lock:
            if key in self.cache:
                self.cache.move_to_end(key)
                self.hits += 1
                return self.cache[key]
            self.misses += 1
            return None

    async def set(self, key: str, value: Any) -> None:
        async with self.lock:
            self.cache[key] = value
            self.cache.move_to_end(key)
            if len(self.cache) > self.max_size:
                self.cache.popitem(last=False)

    @staticmethod
    def make_key(*args: Any, **kwargs: Any) -> str:
        data = json.dumps((args, sorted(kwargs.items())), sort_keys=True)
        return hashlib.sha256(data.encode()).hexdigest()

    def get_stats(self) -> Dict[str, Any]:
        total = self.hits + self.misses
        return {
            'hits': self.hits,
            'misses': self.misses,
            'hit_rate': (self.hits / total * 100) if total > 0 else 0,
            'size': len(self.cache),
        }

class ValidationMetrics:
    def __init__(self) -> None:
        self.total_refs = 0
        self.validated = 0
        self.doi_hits = 0
        self.cache_hits = 0
        self.errors = 0
        self.total_time_ms = 0.0
        self.source_breakdown: Dict[str, int] = {}

    def record_success(self, source: str, time_ms: float) -> None:
        self.validated += 1
        self.total_time_ms += time_ms
        self.source_breakdown[source] = self.source_breakdown.get(source, 0) + 1

    def record_error(self) -> None:
        self.errors += 1

    def get_summary(self) -> str:
        avg_time = self.total_time_ms / self.validated if self.validated > 0 else 0
        sources = ", ".join(
            f"{s}={c}" for s, c in sorted(self.source_breakdown.items(), key=lambda x: -x[1])
        )
        return (
            f"Validated {self.validated}/{self.total_refs} "
            f"(DOI: {self.doi_hits}, Cache: {self.cache_hits}, "
            f"Errors: {self.errors}, Avg: {avg_time:.0f}ms) | {sources}"
        )


class TEIReferenceParser:
    def __init__(self) -> None:
        self.ns = {'tei': 'http://www.tei-c.org/ns/1.0'}

    def parse_tei_file(self, tei_path: str) -> List[Reference]:
        if not os.path.exists(tei_path):
            raise FileNotFoundError(f"TEI file not found: {tei_path}")
        try:
            root = ET.parse(tei_path).getroot()
        except ET.ParseError as e:
            raise ValueError(f"Invalid TEI XML: {e}") from e

        references = []
        for bibl in root.findall('.//tei:listBibl/tei:biblStruct', self.ns):
            ref = self._parse_single_reference(bibl)
            if ref and ref.title and len(ref.title) >= 10:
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
            parts = [c.text.strip() for c in persName if c.text and c.text.strip()]
            if parts:
                ref.authors.append(" ".join(parts))

        if not ref.authors:
            org = bibl.find('.//tei:author/tei:orgName', self.ns)
            if org is not None and org.text:
                ref.authors.append(org.text.strip())

        date = bibl.find('.//tei:monogr/tei:imprint/tei:date[@type="published"]', self.ns)
        if date is not None:
            ref.year = extract_year(date.get('when', ''))

        doi = bibl.find('.//tei:idno[@type="DOI"]', self.ns)
        if doi is not None and doi.text:
            ref.doi = normalize_doi(doi.text)

        if analytic_title and monogr_title is not None and monogr_title.text:
            ref.journal = monogr_title.text.strip()

        issn = bibl.find('.//tei:idno[@type="ISSN"]', self.ns)
        if issn is not None and issn.text:
            ref.issn = issn.text.strip()

        publisher = bibl.find('.//tei:monogr/tei:imprint/tei:publisher', self.ns)
        if publisher is not None and publisher.text:
            ref.publisher = publisher.text.strip()

        return ref

class ReferenceValidator:
    def __init__(
        self,
        email: str = "",
        api_key: str = "",
        config: Optional[ValidationConfig] = None,
    ):
        load_dotenv()

        self.email = email or os.getenv("EMAIL", "")
        resolved_api_key = api_key or os.getenv("OPENALEX_API_KEY", "")
        self.config = config or ValidationConfig()

        self.crossref = Crossref(mailto=self.email)

        pyalex.config.email = self.email
        if resolved_api_key:
            pyalex.config.api_key = resolved_api_key
        else:
            logger.warning("No OpenAlex API key. Get a free key at openalex.org/settings/api")
        pyalex.config.max_retries = 3
        pyalex.config.retry_backoff_factor = 0.2
        pyalex.config.retry_http_codes = [429, 500, 503]

        self.cache = LRUCacheManager(self.config.max_cache_size) if self.config.enable_caching else None
        self.disk_cache = (
            DiskCache(self.config.disk_cache_path, self.config.cache_ttl_hours)
            if self.config.enable_disk_cache else None
        )
        self.tei_parser = TEIReferenceParser()
        self.metrics = ValidationMetrics()

        logger.info(
            f"Validator initialized ("
            f"email={'set' if self.email else 'not set'}, "
            f"openalex_key={'set' if resolved_api_key else 'not set'}, "
            f"max_concurrent={self.config.max_concurrent})"
        )

    async def __aenter__(self) -> "ReferenceValidator":
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        if self.disk_cache:
            self.disk_cache.clear_expired()
        if self.metrics.total_refs > 0:
            logger.info(f"Validation complete: {self.metrics.get_summary()}")
        logger.info("Validator session ended")
        return False

    def _validate_year(self, ref_year: Optional[str], result_year: Optional[str]) -> bool:
        if not self.config.validate_year or not ref_year or not result_year:
            return True
        try:
            return abs(int(ref_year[:4]) - int(result_year[:4])) <= self.config.year_tolerance
        except (ValueError, IndexError):
            return True

    def _calculate_confidence(
        self,
        title_similarity: float,
        author_similarity: float = 0.5,
        year_match: bool = True,
        has_doi: bool = False,
        match_method: str = "metadata",
    ) -> float:
        if match_method == "doi":
            return 1.0
        elif match_method == "author_title":
            confidence = 0.65 * title_similarity + 0.25 * author_similarity
        else:
            confidence = 0.60 * title_similarity + 0.20 * author_similarity

        if year_match:
            confidence += 0.1
        if has_doi:
            confidence = min(1.0, confidence + 0.05)
        return confidence

    def _match_authors(self, ref_authors: List[str], result_authors: List[str]) -> float:
        if not ref_authors or not result_authors:
            return 0.5
        ref_family = remove_diacritics(extract_family_name(ref_authors[0]))
        for res_author in result_authors:
            if ref_family and remove_diacritics(extract_family_name(res_author)) == ref_family:
                return 0.95
        return max(get_similarity(ref_authors[0], a) for a in result_authors)

    def _post_validate_author(self, ref: Reference, result_authors: List[str]) -> bool:
        if not self.config.post_validate_author or not ref.authors or not result_authors:
            return True
        ref_family = remove_diacritics(extract_family_name(ref.authors[0]))
        return any(
            ref_family and get_similarity(ref_family, remove_diacritics(extract_family_name(a))) >= 0.8
            for a in result_authors
        )

    async def validate_with_openalex(self, ref: Reference) -> Optional[ValidationResult]:
        if not ref.title:
            return None

        cache_key = LRUCacheManager.make_key('openalex', title=ref.title)
        if self.cache:
            cached = await self.cache.get(cache_key)
            if cached is not None:
                self.metrics.cache_hits += 1
                return cached

        try:
            loop = asyncio.get_running_loop()

            def _query(use_year_filter: bool) -> list:
                q = OpenAlexWorks().search(ref.title)
                if use_year_filter and ref.year:
                    try:
                        y = int(ref.year)
                        q = q.filter(publication_year="|".join(str(y + i) for i in range(-1, 2)))
                    except ValueError:
                        pass
                return list(q.get())

            works = await loop.run_in_executor(None, lambda: _query(True))
            if not works and ref.year:
                logger.debug("OpenAlex year-filtered returned nothing, retrying without year")
                works = await loop.run_in_executor(None, lambda: _query(False))

            if not works:
                return None

            for result in works[:5]:
                result_title = result.get('display_name') or result.get('title', '')
                title_sim = get_token_similarity(ref.title, result_title)
                if title_sim < self.config.similarity_threshold:
                    continue

                result_authors = [
                    a.get('author', {}).get('display_name', '')
                    for a in result.get('authorships', [])
                    if a.get('author', {}).get('display_name')
                ]
                author_sim = self._match_authors(ref.authors or [], result_authors)
                result_year = str(result.get('publication_year', ''))
                confidence = self._calculate_confidence(
                    title_sim, author_sim,
                    year_match=self._validate_year(ref.year, result_year),
                    has_doi=bool(result.get('doi')),
                    match_method="metadata",
                )

                if confidence >= self.config.min_confidence:
                    vr = ValidationResult(
                        source='openalex',
                        title=result_title,
                        doi=normalize_doi(result.get('doi', '')),
                        year=result_year,
                        url=result.get('id', ''),
                        confidence=confidence,
                        authors=result_authors,
                        raw=None,
                    )
                    if self.cache:
                        await self.cache.set(cache_key, vr)
                    return vr

        except Exception as e:
            logger.warning(f"OpenAlex search failed: {e}", exc_info=True)

        return None

    async def validate_with_crossref_doi(self, doi: str) -> Optional[ValidationResult]:
        if not doi:
            return None
        doi = normalize_doi(doi)

        cache_key = LRUCacheManager.make_key('crossref_doi', doi=doi)
        if self.cache:
            cached = await self.cache.get(cache_key)
            if cached is not None:
                self.metrics.cache_hits += 1
                return cached

        if self.disk_cache:
            cached_json = self.disk_cache.get(f"doi:{doi}")
            if cached_json:
                self.metrics.cache_hits += 1
                return ValidationResult(**json.loads(cached_json))

        try:
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(None, lambda: self.crossref.works(ids=doi))
            if not result or 'message' not in result:
                return None

            item = result['message']
            title = item.get('title', [''])[0] if item.get('title') else ''
            authors = [
                f"{a.get('given', '')} {a.get('family', '')}".strip()
                for a in item.get('author', [])
                if a.get('given') or a.get('family')
            ]
            year_parts = (
                item.get('published-print') or item.get('published-online') or {}
            ).get('date-parts', [[]])
            year = str(year_parts[0][0]) if year_parts and year_parts[0] else ''

            vr = ValidationResult(
                source='crossref_doi',
                title=title,
                doi=doi,
                year=year,
                url=item.get('URL', ''),
                confidence=1.0,
                authors=authors,
                issn=item.get('ISSN', [None])[0],
                raw=None,
            )
            if self.cache:
                await self.cache.set(cache_key, vr)
            if self.disk_cache:
                self.disk_cache.set(f"doi:{doi}", json.dumps(vr.to_dict()))
            return vr

        except Exception as e:
            logger.warning(f"Crossref DOI lookup failed for {doi}: {e}", exc_info=True)

        return None

    async def validate_with_crossref_search(self, ref: Reference) -> Optional[ValidationResult]:
        if not ref.title:
            return None

        cache_key = LRUCacheManager.make_key(
            'crossref_search',
            title=ref.title,
            author=ref.authors[0] if ref.authors else '',
        )
        if self.cache:
            cached = await self.cache.get(cache_key)
            if cached is not None:
                self.metrics.cache_hits += 1
                return cached

        try:
            loop = asyncio.get_running_loop()
            kwargs: Dict[str, Any] = {"query_title": ref.title, "limit": 40}
            if ref.authors:
                family = extract_family_name(ref.authors[0])
                if family:
                    kwargs["query_author"] = family
            if ref.year:
                try:
                    y = int(ref.year)
                    kwargs["filter"] = {"from_pub_date": str(y - 1), "until_pub_date": str(y + 1)}
                except ValueError:
                    pass

            response = await loop.run_in_executor(None, lambda: self.crossref.works(**kwargs))

            # Retry without year filter if empty
            if not response or not response.get('message', {}).get('items'):
                if ref.year:
                    logger.debug("Crossref year-filtered search empty, retrying without date filter")
                    kwargs_no_year = {k: v for k, v in kwargs.items() if k != 'filter'}
                    response = await loop.run_in_executor(
                        None, lambda: self.crossref.works(**kwargs_no_year)
                    )

            if not response or 'message' not in response:
                return None

            best_result: Optional[ValidationResult] = None
            best_confidence = 0.0

            for item in response['message'].get('items', []):
                result_title = item.get('title', [''])[0] if item.get('title') else ''
                title_sim = get_token_similarity(ref.title, result_title)
                if title_sim < self.config.similarity_threshold:
                    continue

                result_authors = [
                    f"{a.get('given', '')} {a.get('family', '')}".strip()
                    for a in item.get('author', [])
                    if a.get('given') or a.get('family')
                ]
                if not self._post_validate_author(ref, result_authors):
                    continue

                year_parts = (
                    item.get('published-print') or item.get('published-online') or {}
                ).get('date-parts', [[]])
                result_year = str(year_parts[0][0]) if year_parts and year_parts[0] else ''

                confidence = self._calculate_confidence(
                    title_sim,
                    self._match_authors(ref.authors or [], result_authors),
                    year_match=self._validate_year(ref.year, result_year),
                    has_doi=bool(item.get('DOI')),
                    match_method="author_title" if ref.authors else "metadata",
                )
                if confidence > best_confidence:
                    best_confidence = confidence
                    best_result = ValidationResult(
                        source='crossref_search',
                        title=result_title,
                        doi=normalize_doi(item.get('DOI', '')),
                        year=result_year,
                        url=item.get('URL', ''),
                        confidence=confidence,
                        authors=result_authors,
                        issn=item.get('ISSN', [None])[0],
                        raw=None,
                    )

            if best_result and best_result.confidence >= self.config.min_confidence:
                if self.cache:
                    await self.cache.set(cache_key, best_result)
                return best_result

        except Exception as e:
            logger.warning(f"Crossref search failed: {e}", exc_info=True)

        return None

    async def validate_reference(self, ref: Reference) -> Optional[ValidationResult]:
        start_time = time.time()
        try:
            if ref.doi:
                result = await self.validate_with_crossref_doi(ref.doi)
                if result:
                    self.metrics.doi_hits += 1
                    self.metrics.record_success(result.source, (time.time() - start_time) * 1000)
                    return result

            if self.config.use_tiered_matching:
                tasks = [
                    asyncio.create_task(self.validate_with_openalex(ref)),
                    asyncio.create_task(self.validate_with_crossref_search(ref)),
                ]
                for coro in asyncio.as_completed(tasks):
                    result = await coro
                    if result and result.confidence >= self.config.min_confidence:
                        # Cancel remaining tasks and wait for clean teardown
                        pending = [t for t in tasks if not t.done()]
                        for t in pending:
                            t.cancel()
                        await asyncio.gather(*pending, return_exceptions=True)
                        self.metrics.record_success(result.source, (time.time() - start_time) * 1000)
                        return result
            else:
                for validate_fn in [self.validate_with_openalex, self.validate_with_crossref_search]:
                    result = await validate_fn(ref)
                    if result and result.confidence >= self.config.min_confidence:
                        self.metrics.record_success(result.source, (time.time() - start_time) * 1000)
                        return result

            return None

        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"Validation error for '{ref.title[:50]}': {e}", exc_info=True)
            self.metrics.record_error()
            return None

    async def _batch_validate_dois(
        self,
        refs_with_dois: List[Tuple[int, Reference]],
    ) -> Dict[int, ValidationResult]:
        results: Dict[int, ValidationResult] = {}
        completed = await asyncio.gather(
            *[self.validate_with_crossref_doi(ref.doi) for _, ref in refs_with_dois],
            return_exceptions=True,
        )
        for (idx, _), result in zip(refs_with_dois, completed):
            if isinstance(result, ValidationResult):
                results[idx] = result
                self.metrics.doi_hits += 1
            elif isinstance(result, Exception) and not isinstance(result, asyncio.CancelledError):
                logger.debug(f"DOI validation failed for ref {idx}: {result}")
        return results

    def _deduplicate_references(
        self,
        references: List[Reference],
    ) -> Tuple[List[Reference], Dict[int, List[int]]]:
        if not self.config.enable_deduplication:
            return references, {i: [i] for i in range(len(references))}

        seen: Dict[str, int] = {}
        unique_refs: List[Reference] = []
        duplicate_map: Dict[int, List[int]] = defaultdict(list)

        for i, ref in enumerate(references):
            key = ref.get_dedupe_key()
            if key in seen:
                duplicate_map[seen[key]].append(i)
            else:
                seen[key] = len(unique_refs)
                duplicate_map[len(unique_refs)].append(i)
                unique_refs.append(ref)

        removed = len(references) - len(unique_refs)
        if removed:
            logger.info(f"Deduplication: {len(references)} → {len(unique_refs)} ({removed} duplicates)")

        return unique_refs, dict(duplicate_map)

    async def validate_references_batch(
        self,
        references: List[Reference],
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> List[Optional[ValidationResult]]:
        if not references:
            return []

        self.metrics.total_refs = len(references)
        unique_refs, duplicate_map = self._deduplicate_references(references)
        unique_results: List[Optional[ValidationResult]] = [None] * len(unique_refs)

        logger.info(f"Validating {len(unique_refs)} unique references...")

        refs_with_dois = [(i, ref) for i, ref in enumerate(unique_refs) if ref.doi]
        if refs_with_dois:
            logger.info(f"Batch validating {len(refs_with_dois)} DOIs...")
            try:
                doi_results = await self._batch_validate_dois(refs_with_dois)
                for idx, result in doi_results.items():
                    unique_results[idx] = result
                logger.info(f"DOI batch: {len(doi_results)}/{len(refs_with_dois)} validated")
            except Exception as e:
                logger.error(f"Batch DOI validation failed: {e}")

        remaining = [i for i, ref in enumerate(unique_refs) if unique_results[i] is None and ref.title]

        if remaining:
            logger.info(f"Validating {len(remaining)} refs by metadata...")
            semaphore = asyncio.Semaphore(self.config.max_concurrent)

            async def _validate(idx: int) -> None:
                async with semaphore:
                    try:
                        unique_results[idx] = await self.validate_reference(unique_refs[idx])
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        logger.error(f"Validation error for ref {idx}: {e}")
                        unique_results[idx] = None
                        self.metrics.record_error()
                    finally:
                        if progress_callback:
                            progress_callback(idx + 1, len(unique_refs))

            for i in range(0, len(remaining), self.config.chunk_size):
                chunk = remaining[i:i + self.config.chunk_size]
                await asyncio.gather(*[_validate(idx) for idx in chunk], return_exceptions=True)
                next_i = i + self.config.chunk_size
                if next_i < len(remaining):
                    logger.info(f"Progress: {min(next_i, len(remaining))}/{len(remaining)}")

        results: List[Optional[ValidationResult]] = [None] * len(references)
        for unique_idx, original_indices in duplicate_map.items():
            for original_idx in original_indices:
                results[original_idx] = unique_results[unique_idx]

        validated_count = sum(1 for r in results if r)
        logger.info(
            f"Batch complete: {validated_count}/{len(references)} validated "
            f"(DOI: {self.metrics.doi_hits}, Cache: {self.metrics.cache_hits}, "
            f"Errors: {self.metrics.errors})"
        )
        return results

    async def process_tei_file(self, tei_path: str, show_progress: bool = True) -> Dict[str, Any]:
        references = self.tei_parser.parse_tei_file(tei_path)
        validation_results = await self.validate_references_batch(references)
        results = {
            'total': len(references),
            'validated': sum(1 for r in validation_results if r),
            'not_found': sum(1 for r in validation_results if not r),
            'references': references,
            'validations': validation_results,
        }
        if show_progress:
            self._print_summary(results)
        return results

    def _print_summary(self, results: Dict[str, Any]) -> None:
        total = results['total']
        validated = results['validated']
        validations = results['validations']

        high_conf = sum(1 for r in validations if r and r.confidence >= 0.9)
        med_conf  = sum(1 for r in validations if r and 0.75 <= r.confidence < 0.9)
        sources: Dict[str, int] = {}
        for r in validations:
            if r:
                sources[r.source] = sources.get(r.source, 0) + 1

        print(f"\n{'='*80}")
        print("VALIDATION SUMMARY")
        print(f"{'='*80}")
        print(f"Total references:    {total}")
        if total:
            print(f"Validated:           {validated} ({validated/total*100:.1f}%)")
        print(f"\nBy confidence:")
        print(f"  High (≥0.90):      {high_conf}")
        print(f"  Medium (0.75-0.89):{med_conf}")
        print(f"  Failed:            {total - validated}")
        print("\nBy source:")
        for source, count in sorted(sources.items(), key=lambda x: -x[1]):
            print(f"  {source}: {count}")
        if self.cache:
            stats = self.cache.get_stats()
            print(f"\nCache performance:")
            print(f"  Hit rate: {stats['hit_rate']:.1f}%")
            print(f"  Hits/Misses: {stats['hits']}/{stats['misses']}")
        print(f"{'='*80}\n")