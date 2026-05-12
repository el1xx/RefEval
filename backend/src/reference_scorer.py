import logging
from typing import List, Optional, Dict, Any
from datetime import datetime
from .sjr_lookup import SJRLookup

logger = logging.getLogger(__name__)

_JOURNAL_DOI_PREFIXES = (
    '10.1016/',   # Elsevier (Composites, IJSS, etc.)
    '10.1007/s',  # Springer journals (s-prefix = serial/journal)
    '10.1115/',   # ASME
    '10.1177/',   # SAGE
    '10.1002/',   # Wiley journals
    '10.1080/',   # Taylor & Francis
    '10.3103/',   # Springer/Allerton (Ukrainian journals)
    '10.1615/',   # Begell House
    '10.1615/j',
    '10.1615/jautomatinfscien',
)

_BOOK_DOI_PREFIXES = (
    '10.1007/978-',  # Springer books
    '10.1007/b',
    '10.1016/b978-', # Elsevier books
    '10.1201/',      # CRC Press / Taylor & Francis books
    '10.1533/',      # Woodhead books
    '10.1002/97',    # Wiley books
)

_BOOK_PUBLISHERS = {
    'springer', 'elsevier', 'wiley', 'crc press', 'woodhead',
    'kluwer', 'academic press', 'taylor', 'francis', 'cambridge',
    'oxford', 'mcgraw', 'pergamon', 'lambert academic',
    'begell house', 'nova science',
}


def _doi_suggests_journal(doi: str) -> bool:
    doi = (doi or '').lower()
    return any(doi.startswith(p) for p in _JOURNAL_DOI_PREFIXES)


def _doi_suggests_book(doi: str) -> bool:
    doi = (doi or '').lower()
    return any(doi.startswith(p) for p in _BOOK_DOI_PREFIXES)


def _publisher_is_book(publisher: str) -> bool:
    pub = (publisher or '').lower()
    return any(p in pub for p in _BOOK_PUBLISHERS)


class ReferenceScore:
    """Plain class to avoid Pylance false-positive on @dataclass + @property mix."""
    __slots__ = (
        'completeness', 'recency', 'quality', 'verification',
        'completeness_details', 'recency_details',
        'quality_details', 'verification_details',
        'sjr_quartile', 'reference_title', 'reference_index',
    )

    def __init__(
        self,
        completeness: float,
        recency: float,
        quality: float,
        verification: float,
        completeness_details: str = "",
        recency_details: str = "",
        quality_details: str = "",
        verification_details: str = "",
        sjr_quartile: Optional[str] = None,
        reference_title: str = "",
        reference_index: Optional[int] = None,
    ):
        self.completeness         = completeness
        self.recency              = recency
        self.quality              = quality
        self.verification         = verification
        self.completeness_details = completeness_details
        self.recency_details      = recency_details
        self.quality_details      = quality_details
        self.verification_details = verification_details
        self.sjr_quartile         = sjr_quartile
        self.reference_title      = reference_title
        self.reference_index      = reference_index

    @property
    def total_score(self) -> float:
        """
        Weighted average:
          Quality      35%  — venue prestige (SJR quartile)
          Verification 30%  — DOI + external validation
          Completeness 25%  — all key fields present
          Recency      10%  — publication age (low weight: citing older
                              foundational works is legitimate)
        """
        return (
            self.quality      * 0.35 +
            self.verification * 0.30 +
            self.completeness * 0.25 +
            self.recency      * 0.10
        )

    @property
    def letter_grade(self) -> str:
        s = self.total_score
        if s >= 90: return 'A'
        if s >= 78: return 'B'
        if s >= 65: return 'C'
        if s >= 50: return 'D'
        return 'F'

    def to_dict(self) -> Dict[str, Any]:
        return {
            'title':        self.reference_title,
            'index':        self.reference_index,
            'total_score':  self.total_score,
            'letter_grade': self.letter_grade,
            'completeness': self.completeness,
            'recency':      self.recency,
            'quality':      self.quality,
            'verification': self.verification,
            'sjr_quartile': self.sjr_quartile,
            'details': {
                'completeness':  self.completeness_details,
                'recency':       self.recency_details,
                'quality':       self.quality_details,
                'verification':  self.verification_details,
            }
        }


class BatchScoreStats:
    __slots__ = (
        'total_references', 'average_score', 'grade_distribution',
        'component_averages', 'highest_score', 'lowest_score',
    )

    def __init__(self, total_references, average_score,
                 grade_distribution, component_averages,
                 highest_score=None, lowest_score=None):
        self.total_references   = total_references
        self.average_score      = average_score
        self.grade_distribution = grade_distribution
        self.component_averages = component_averages
        self.highest_score      = highest_score
        self.lowest_score       = lowest_score


class ReferenceScorer:

    def __init__(self, current_year: Optional[int] = None, enable_sjr: bool = True):
        self.current_year = current_year or datetime.now().year
        self.enable_sjr   = enable_sjr
        self.sjr_lookup: Optional[SJRLookup] = None

        if self.enable_sjr:
            try:
                self.sjr_lookup = SJRLookup()
                if self.sjr_lookup.load():
                    logger.info("✓ SJR rankings loaded")
                else:
                    logger.warning("✗ SJR failed to load")
                    self.enable_sjr = False
                    self.sjr_lookup = None
            except ImportError:
                logger.warning("✗ sjr_lookup not found")
                self.enable_sjr = False

    def score_completeness(self, reference: Dict[str, Any]) -> tuple[float, str]:
        """
        Title    20 pts
        Authors  20 pts
        Year     15 pts
        Venue    20 pts  (journal or publisher; also awarded when DOI implies
                          a journal article even if journal field is empty)
        DOI      25 pts
        """
        pts = 0.0
        present = []

        if reference.get('title') and len(reference['title']) >= 10:
            pts += 20; present.append('title')

        if reference.get('authors') and len(reference['authors']) > 0:
            pts += 20; present.append('authors')

        if reference.get('year'):
            try:
                y = int(str(reference['year'])[:4])
                if 1700 <= y <= self.current_year + 1:
                    pts += 15; present.append('year')
            except (ValueError, TypeError):
                pass

        has_venue = bool(reference.get('journal') or reference.get('publisher'))
        doi = reference.get('doi', '') or ''
        doi_implies_journal = _doi_suggests_journal(doi)

        if has_venue or doi_implies_journal:
            pts += 20
            present.append('venue' if has_venue else 'venue(via DOI)')

        if doi:
            pts += 25; present.append('doi')

        return pts, f"{int(pts)}/100: {', '.join(present) or 'no fields'}"

    def score_recency(self, reference: Dict[str, Any]) -> tuple[float, str]:
        year_str = reference.get('year')
        if not year_str:
            return 50.0, "No year (neutral)"
        try:
            pub_year = int(str(year_str)[:4])
        except (ValueError, TypeError):
            return 50.0, "Invalid year (neutral)"

        if pub_year < 1700 or pub_year > self.current_year + 1:
            return 50.0, f"Year {pub_year} out of range (neutral)"

        age = self.current_year - pub_year
        if age <= 3:  return 100.0, f"{age}y (very recent)"
        if age <= 7:  return 90.0,  f"{age}y (recent)"
        if age <= 15: return 80.0,  f"{age}y (good)"
        if age <= 25: return 65.0,  f"{age}y (acceptable)"
        if age <= 40: return 50.0,  f"{age}y (older, foundational)"
        return            35.0,     f"{age}y (classic)"

    def score_quality(
        self, reference: Dict[str, Any]
    ) -> tuple[float, str, Optional[str]]:
        journal   = (reference.get('journal') or '').strip()
        publisher = (reference.get('publisher') or '').strip()
        doi       = (reference.get('doi') or '').strip()
        venue     = journal or publisher

        doi_is_journal = _doi_suggests_journal(doi)
        doi_is_book    = _doi_suggests_book(doi)
        pub_is_book    = _publisher_is_book(publisher)

        pts = 0.0
        parts: List[str] = []
        sjr_quartile: Optional[str] = None

        sjr_data = None
        if self.enable_sjr and self.sjr_lookup and venue:
            try:
                year_int: Optional[int] = None
                if reference.get('year'):
                    try:
                        year_int = int(str(reference['year'])[:4])
                    except (ValueError, TypeError):
                        pass
                sjr_data = self.sjr_lookup.lookup_journal(
                    journal_name=venue,
                    issn=reference.get('issn'),
                    year=year_int,
                )
            except Exception as e:
                logger.debug(f"SJR lookup error for '{venue}': {e}")

        if sjr_data:
            q         = (sjr_data.get('quartile') or '').upper()
            sjr_score = sjr_data.get('sjr_score', 0)
            h_index   = sjr_data.get('h_index', 0)
            q_map = {
                'Q1': (100.0, f"Q1 top 25% | SJR={sjr_score:.2f} H={h_index}"),
                'Q2': ( 82.0, f"Q2 top 50% | SJR={sjr_score:.2f} H={h_index}"),
                'Q3': ( 65.0, f"Q3 top 75% | SJR={sjr_score:.2f} H={h_index}"),
                'Q4': ( 50.0, f"Q4 indexed  | SJR={sjr_score:.2f} H={h_index}"),
            }
            if q in q_map:
                sjr_quartile = q
                pts, qlabel  = q_map[q]
                short = venue[:40] + '…' if len(venue) > 40 else venue
                parts.append(f"Venue: {short}")
                parts.append(qlabel)
            elif sjr_data.get('is_indexed'):
                pts = 45.0
                parts.append(f"SJR indexed | SJR={sjr_score:.2f}")
            else:
                sjr_data = None

        if not sjr_data:
            if venue:
                short = venue[:40] + '…' if len(venue) > 40 else venue
                parts.append(f"Venue: {short}")
                if doi_is_journal:
                    pts = 55.0
                    parts.append("journal confirmed by DOI")
                elif pub_is_book or doi_is_book:
                    pts = 40.0
                    parts.append("book/monograph")
                else:
                    pts = 35.0
                    parts.append("venue unclassified")
            elif doi_is_journal:
                pts = 45.0
                parts.append("journal inferred from DOI prefix")
            elif doi_is_book:
                pts = 30.0
                parts.append("book inferred from DOI prefix")
            else:
                pts = 0.0
                parts.append("no venue information")

        return pts, " | ".join(parts), sjr_quartile


    def score_verification(
        self,
        reference: Dict[str, Any],
        validation_result: Optional[Any] = None,
    ) -> tuple[float, str]:
        has_doi      = bool(reference.get('doi'))
        is_validated = validation_result is not None

        if has_doi and is_validated:
            conf   = getattr(validation_result, 'confidence', 0.0)
            source = getattr(validation_result, 'source', 'unknown')
            return 100.0, f"DOI + validated via {source} (conf={conf:.2f})"
        elif has_doi:
            return 75.0, "DOI present (not externally validated)"
        elif is_validated:
            conf   = getattr(validation_result, 'confidence', 0.0)
            source = getattr(validation_result, 'source', 'unknown')
            return 55.0, f"Validated via {source} (conf={conf:.2f}), no DOI"
        else:
            return 15.0, "No DOI, not validated"

    def score_reference(
        self,
        reference: Dict[str, Any],
        validation_result: Optional[Any] = None,
        index: Optional[int] = None,
    ) -> ReferenceScore:
        comp_pts, comp_det          = self.score_completeness(reference)
        rec_pts,  rec_det           = self.score_recency(reference)
        qual_pts, qual_det, sjr_q   = self.score_quality(reference)
        ver_pts,  ver_det           = self.score_verification(reference, validation_result)

        return ReferenceScore(
            completeness=comp_pts,   completeness_details=comp_det,
            recency=rec_pts,         recency_details=rec_det,
            quality=qual_pts,        quality_details=qual_det,
            verification=ver_pts,    verification_details=ver_det,
            sjr_quartile=sjr_q,
            reference_title=reference.get('title', '(no title)')[:60],
            reference_index=index,
        )

    def score_references_batch(
        self,
        references: List[Dict[str, Any]],
        validation_results: Optional[List[Any]] = None,
    ) -> List[ReferenceScore]:
        if validation_results is None:
            validation_results = [None] * len(references)
        if len(references) != len(validation_results):
            logger.warning(f"Mismatch: {len(references)} refs, {len(validation_results)} validations")
            validation_results = list(validation_results) + [None] * (
                len(references) - len(validation_results)
            )
        return [
            self.score_reference(ref, val, index=i)
            for i, (ref, val) in enumerate(zip(references, validation_results), 1)
        ]

    def get_batch_stats(self, scores: List[ReferenceScore]) -> BatchScoreStats:
        if not scores:
            return BatchScoreStats(0, 0.0, {}, {})
        n = len(scores)
        grade_dist: Dict[str, int] = {'A': 0, 'B': 0, 'C': 0, 'D': 0, 'F': 0}
        for s in scores:
            grade_dist[s.letter_grade] += 1
        return BatchScoreStats(
            total_references=n,
            average_score=sum(s.total_score for s in scores) / n,
            grade_distribution=grade_dist,
            component_averages={
                'completeness': sum(s.completeness for s in scores) / n,
                'recency':      sum(s.recency      for s in scores) / n,
                'quality':      sum(s.quality      for s in scores) / n,
                'verification': sum(s.verification for s in scores) / n,
            },
            highest_score=max(scores, key=lambda s: s.total_score),
            lowest_score=min(scores, key=lambda s: s.total_score),
        )

    def print_reference_score(self, score: ReferenceScore) -> None:
        idx = f"[{score.reference_index}] " if score.reference_index else ""
        print(f"\n{idx}{score.reference_title}")
        print(f"  Total: {score.total_score:.1f}/100  Grade: {score.letter_grade}")
        print(f"    Quality      (35%): {score.quality:.0f}/100 — {score.quality_details}")
        print(f"    Verification (30%): {score.verification:.0f}/100 — {score.verification_details}")
        print(f"    Completeness (25%): {score.completeness:.0f}/100 — {score.completeness_details}")
        print(f"    Recency      (10%): {score.recency:.0f}/100 — {score.recency_details}")

    def print_batch_summary(self, scores: List[ReferenceScore]) -> None:
        stats = self.get_batch_stats(scores)
        n = stats.total_references
        print(f"\n{'='*80}\nSCORING SUMMARY\n{'='*80}")
        print(f"Total: {n}  |  Average: {stats.average_score:.1f}/100")
        print("\nGrade distribution:")
        for g, rng in [('A','≥90'),('B','78–89'),('C','65–77'),('D','50–64'),('F','<50')]:
            cnt = stats.grade_distribution.get(g, 0)
            print(f"  {g} ({rng}): {cnt:3d}  ({cnt/n*100:5.1f}%)" if n else f"  {g}: 0")
        print("\nComponent averages (weights):")
        for comp, w in [('quality','35%'),('verification','30%'),
                        ('completeness','25%'),('recency','10%')]:
            print(f"  {comp.capitalize():14s} {w}: {stats.component_averages[comp]:5.1f}/100")
        print(f"{'='*80}\n")


def score_from_objects(
    references: List[Any],
    validation_results: Optional[List[Any]] = None,
    enable_sjr: bool = True,
) -> List[ReferenceScore]:
    ref_dicts = [
        {'title': r.title, 'authors': r.authors, 'year': r.year,
         'doi': r.doi, 'journal': r.journal, 'publisher': r.publisher, 'issn': r.issn}
        for r in references
    ]
    return ReferenceScorer(enable_sjr=enable_sjr).score_references_batch(
        ref_dicts, validation_results
    )