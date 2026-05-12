import re
from typing import List, Optional
from dataclasses import dataclass, field


def normalize_title_for_dedup(title: str) -> str:
    if not title:
        return ""
    title = ' '.join(title.split())
    title = re.sub(r'[^\w\s]', ' ', title)
    return title.lower().strip()


@dataclass
class Reference:
    title: str
    authors: List[str] = field(default_factory=list)
    year: Optional[str] = None
    doi: Optional[str] = None
    journal: Optional[str] = None
    publisher: Optional[str] = None
    issn: Optional[str] = None

    def is_valid(self) -> bool:
        if not self.title or len(self.title) < 10:
            return False
        if self.year:
            try:
                year_int = int(self.year[:4])
                if year_int < 1900 or year_int > 2030:
                    return False
            except (ValueError, IndexError):
                pass
        return True

    def get_dedupe_key(self) -> str:
        parts = [
            normalize_title_for_dedup(self.title) if self.title else "",
            self.authors[0].lower() if self.authors else "",
            self.year or ""
        ]
        return "|".join(parts)

    def to_dict(self) -> dict:
        return {
            'title': self.title,
            'authors': self.authors,
            'year': self.year,
            'doi': self.doi,
            'journal': self.journal,
            'publisher': self.publisher,
            'issn': self.issn,
        }


@dataclass
class ValidationResult:
    source: str
    title: str
    doi: Optional[str] = None
    year: Optional[str] = None
    url: Optional[str] = None
    confidence: float = 0.0
    authors: Optional[List[str]] = None
    issn: Optional[str] = None
    raw: Optional[dict] = None

    def to_dict(self) -> dict:
        return {
            'source': self.source,
            'title': self.title,
            'doi': self.doi,
            'year': self.year,
            'url': self.url,
            'confidence': self.confidence,
            'authors': self.authors,
            'issn': self.issn
        }