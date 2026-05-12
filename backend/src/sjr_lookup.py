import logging
import re
from typing import Optional, Dict, Any, List

import pandas as pd
from rapidfuzz import fuzz

logger = logging.getLogger(__name__)


class SJRLookup:

    _GITHUB_URL = (
        'https://raw.githubusercontent.com/Michael-E-Rose/SCImagoJournalRankIndicators/master/all.csv'
    )

    def __init__(
        self,
        csv_url: Optional[str] = None,
        use_latest_year: bool = True,
    ):
        self.csv_url = csv_url or self._GITHUB_URL
        self.use_latest_year = use_latest_year
        self.df: Optional[pd.DataFrame] = None
        self.loaded: bool = False
        self.latest_year: Optional[int] = None
        self._issn_index: Dict[str, List[int]] = {}   

    def load(self) -> bool:
        if self.loaded:
            return True
        try:
            logger.info(f"Loading SJR dataset from {self.csv_url} …")

            self.df = pd.read_csv(
                self.csv_url,
            )

            self.df.columns = [c.strip() for c in self.df.columns]
            logger.debug(f"SJR columns: {self.df.columns.tolist()}")
            self.df['year'] = pd.to_numeric(self.df['year'], errors='coerce')
            self.df = self.df.dropna(subset=['year'])
            self.df = self.df.drop_duplicates(subset=['Sourceid', 'year'], keep='first')
            self.df = self.df.reset_index(drop=True)
            self.df['year'] = self.df['year'].astype(int)
            self.latest_year = int(self.df['year'].max())
            self._compute_quartiles()

            for col in ('SJR', 'H index', 'Cites / Doc. (2years)'):
                if col in self.df.columns:
                    self.df[col] = pd.to_numeric(self.df[col], errors='coerce')

            self.df['_norm_title'] = self.df['Title'].apply(self._norm)

            self._issn_index = {}
            for pos, raw in enumerate(self.df['Issn'].astype(str)):
                for part in re.split(r'[,;\s]+', raw):
                    cleaned = re.sub(r'[^0-9Xx]', '', part).upper()
                    if cleaned and cleaned != 'NAN':
                        self._issn_index.setdefault(cleaned, []).append(pos)

            self.loaded = True
            logger.info(
                f"✓ SJR loaded: {len(self.df):,} rows, "
                f"years {self.df['year'].min()}-{self.latest_year}, "
                f"{len(self._issn_index):,} unique ISSNs indexed"
            )
            return True

        except Exception as e:
            logger.error(f"Failed to load SJR dataset: {e}")
            return False

    @staticmethod
    def _norm(name: str) -> str:
        if not name:
            return ""
        name = re.sub(
            r'\b(the|journal of|international journal of|proceedings of(?: the)?'
            r'|transactions on|annals of|advances in|letters in|reviews? (?:in|of))\b',
            ' ',
            name,
            flags=re.IGNORECASE,
        )
        name = re.sub(r'[^\w\s]', ' ', name)
        return ' '.join(name.split()).lower().strip()


    def _df_for_year(self, year: Optional[int]) -> pd.DataFrame:
        if year is None:
            year = self.latest_year if self.use_latest_year else None
        if year is None:
            return self.df
        mask = self.df['year'] == year
        if not mask.any():
            closest = int(
                self.df.iloc[(self.df['year'] - year).abs().argsort()[:1]]['year'].values[0]
            )
            logger.debug(f"SJR: year {year} not in dataset, using {closest}")
            mask = self.df['year'] == closest
        return self.df[mask]

    def _issn_match(self, issn: str, df_year: pd.DataFrame) -> Optional[pd.Series]:
        cleaned = re.sub(r'[^0-9Xx]', '', issn).upper()
        if not cleaned:
            return None
        year_set = set(df_year.index)
        for pos in self._issn_index.get(cleaned, []):
            if pos in year_set:
                return self.df.iloc[pos]
        return None

    def _fuzzy_match(
        self,
        journal_name: str,
        df_year: pd.DataFrame,
        threshold: float,
    ) -> Optional[tuple]:

        norm_search = self._norm(journal_name)
        if not norm_search:
            return None

        norm_titles = self.df.loc[df_year.index, '_norm_title']

        def _score(a, b):
            return (
                0.5 * fuzz.token_set_ratio(a, b) +
                0.3 * fuzz.partial_ratio(a, b) +
                0.2 * fuzz.ratio(a, b)
            ) / 100.0

        scores = norm_titles.apply(lambda x: _score(norm_search, x))

        best_idx = scores.idxmax()
        best_score = float(scores[best_idx])

        if best_score < threshold:
            return None

        best_title = norm_titles.loc[best_idx]
        length_ratio = min(len(norm_search), len(best_title)) / max(len(norm_search), len(best_title))

        if length_ratio < 0.5:
            return None

        return self.df.loc[best_idx], best_score


    def lookup_journal(
        self,
        journal_name: Optional[str] = None,
        issn: Optional[str] = None,
        year: Optional[int] = None,
        similarity_threshold: float = 0.85,
    ) -> Optional[Dict[str, Any]]:
        if not self.loaded and not self.load():
            return None
        if not journal_name and not issn:
            return None

        df_year = self._df_for_year(year)
        if df_year.empty:
            return None
        effective_year = int(df_year['year'].iloc[0])

        if issn:
            row = self._issn_match(issn, df_year)
            if row is not None:
                return self._fmt(row, effective_year, match_score=1.0)

        if journal_name:
            hit = self._fuzzy_match(journal_name, df_year, similarity_threshold)
            if hit is not None:
                row, score = hit
                return self._fmt(row, effective_year, match_score=score)

        return None

    def lookup_batch(
        self,
        journal_names: List[str],
        issns: Optional[List[Optional[str]]] = None,
        years: Optional[List[Optional[int]]] = None,
        similarity_threshold: float = 0.75,
    ) -> List[Optional[Dict[str, Any]]]:
        if not self.loaded and not self.load():
            return [None] * len(journal_names)

        if issns is None:
            issns = [None] * len(journal_names)
        if years is None:
            years = [None] * len(journal_names)

        from collections import defaultdict
        year_groups: Dict[Optional[int], List[int]] = defaultdict(list)
        for idx, yr in enumerate(years):
            resolved = yr if yr is not None else (self.latest_year if self.use_latest_year else None)
            year_groups[resolved].append(idx)

        results: List[Optional[Dict[str, Any]]] = [None] * len(journal_names)

        for yr_key, indices in year_groups.items():
            df_year = self._df_for_year(yr_key)
            if df_year.empty:
                continue
            effective_year = int(df_year['year'].iloc[0])

            for idx in indices:
                if issns[idx]:
                    row = self._issn_match(issns[idx], df_year)
                    if row is not None:
                        results[idx] = self._fmt(row, effective_year, match_score=1.0)
                        continue
                if journal_names[idx]:
                    hit = self._fuzzy_match(journal_names[idx], df_year, similarity_threshold)
                    if hit is not None:
                        row, score = hit
                        results[idx] = self._fmt(row, effective_year, match_score=score)

        return results

    def _fmt(self, row: pd.Series, year: int, match_score: float) -> Dict[str, Any]:

        def _f(v) -> float:
            try:
                return float(v) if pd.notna(v) else 0.0
            except (ValueError, TypeError):
                return 0.0

        def _i(v) -> int:
            try:
                return int(v) if pd.notna(v) else 0
            except (ValueError, TypeError):
                return 0

        rows = self.df[
            (self.df['Sourceid'] == row['Sourceid']) &
            (self.df['year'] == year)
        ]

        quartiles = rows['quartile'].dropna()

        if not quartiles.empty:
            quartile = sorted(quartiles)[0]  
        else:
            quartile = None

        if pd.notna(quartile):
            quartile = str(quartile)
        else:
            quartile = None

        return {
            'journal_name': row.get('Title', ''),
            'quartile': quartile,
            'sjr_score': _f(row.get('SJR')),
            'h_index': _i(row.get('H index')),
            'citations_per_doc': _f(row.get('Cites / Doc. (2years)')),
            'year': year,
            'is_indexed': True,
            'match_score': match_score,
            'issn': row.get('Issn', ''),
        }

    def get_stats(self) -> Dict[str, Any]:
        if not self.loaded:
            return {}

        df_latest = self.df[self.df['year'] == self.latest_year]
        valid_q = df_latest['quartile'].dropna()

        return {
            'total_journals': len(df_latest),
            'year_range': f"{self.df['year'].min()}–{self.df['year'].max()}",
            'latest_year': self.latest_year,
            'quartile_distribution': valid_q.value_counts().to_dict(),
        }
    
    def _compute_quartiles(self):

        def assign_q(group):
            return pd.qcut(
                group['SJR'].rank(method='first'),
                4,
                labels=['Q4', 'Q3', 'Q2', 'Q1'],
                duplicates='drop'
            )

        self.df['quartile'] = (
            self.df.groupby(['field', 'year'], group_keys=False)
            .apply(assign_q)
        )


def lookup_journal_sjr(
    journal_name: Optional[str] = None,
    issn: Optional[str] = None,
    year: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    return SJRLookup().lookup_journal(journal_name, issn, year)