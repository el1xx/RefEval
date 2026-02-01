import os
import logging
import shutil
from pathlib import Path
from typing import Dict, List, Optional
from dataclasses import dataclass, field
import xml.etree.ElementTree as ET

from grobid_client.grobid_client import GrobidClient


logger = logging.getLogger(__name__)

@dataclass
class Reference:
    title: str
    authors: List[str] = field(default_factory=list)
    year: Optional[str] = None
    doi: Optional[str] = None
    journal: Optional[str] = None
    publisher: Optional[str] = None

    def is_valid(self) -> bool:
        if not self.title or len(self.title) < 10:
            return False
        # if not self.authors and not self.doi:
        #     return False
        if self.year:
            try:
                year_int = int(self.year[:4])
                if year_int > 2030:
                    return False
            except (ValueError, IndexError):
                pass
        return True


@dataclass
class ExtractorConfig:
    input_dir: str = "./input"
    output_dir: str = "./output"
    grobid_config_path: str = "config.json"
    n: int = 4                       
    consolidate_citations: bool = False

    def __post_init__(self):
        os.makedirs(self.input_dir, exist_ok=True)
        os.makedirs(self.output_dir, exist_ok=True)
        if not os.path.exists(self.grobid_config_path):
            logger.warning(f"Grobid config not found: {self.grobid_config_path}")


def normalize_doi(doi: str) -> str:
    if not doi:
        return ""
    doi = doi.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:", "doi "):
        if doi.startswith(prefix):
            doi = doi[len(prefix):]
    return doi.strip()


def extract_year(when: str) -> str:
    if not when:
        return ""
    year = when.strip()[:4]
    return year if year.isdigit() else ""

class GrobidServiceError(Exception):
    pass


class TEIParsingError(Exception):
    pass

class TEIReferenceParser:

    def __init__(self):
        self.ns = {'tei': 'http://www.tei-c.org/ns/1.0'}

    def parse_tei_file(self, tei_path: str) -> List[Reference]:
        if not os.path.exists(tei_path):
            raise TEIParsingError(f"TEI file not found: {tei_path}")

        try:
            tree = ET.parse(tei_path)
            root = tree.getroot()
            bibl_elements = root.findall('.//tei:listBibl/tei:biblStruct', self.ns)

            references = []
            skipped = 0

            for bibl in bibl_elements:
                ref = self._parse_single_reference(bibl)
                if ref and ref.is_valid():
                    references.append(ref)
                else:
                    skipped += 1
                    if ref:
                        logger.debug(f"Skipped invalid reference: {ref.title[:50]}...")

            logger.info(f"Parsed {len(references)} valid references ({skipped} skipped) from {Path(tei_path).name}")
            return references

        except ET.ParseError as e:
            raise TEIParsingError(f"Failed to parse TEI XML {tei_path}: {e}")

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

        ref.authors = self._extract_authors(bibl)

        date_elem = bibl.find('.//tei:monogr/tei:imprint/tei:date[@type="published"]', self.ns)
        if date_elem is not None:
            ref.year = extract_year(date_elem.get('when', ''))

        doi_elem = bibl.find('.//tei:idno[@type="DOI"]', self.ns)
        if doi_elem is not None and doi_elem.text:
            ref.doi = normalize_doi(doi_elem.text)

        # FIX: only use monogr title as journal when we already have an analytic title
        if analytic_title and monogr_title is not None and monogr_title.text:
            ref.journal = monogr_title.text.strip()

        publisher_elem = bibl.find('.//tei:monogr/tei:imprint/tei:publisher', self.ns)
        if publisher_elem is not None and publisher_elem.text:
            ref.publisher = publisher_elem.text.strip()

        return ref

    def _extract_authors(self, bibl: ET.Element) -> List[str]:
        authors = []
        for persName in bibl.findall('.//tei:analytic/tei:author/tei:persName', self.ns):
            parts = []
            for child in persName:
                if child.text and child.text.strip():
                    parts.append(child.text.strip())
            if parts:
                authors.append(" ".join(parts))

        if not authors:
            org_elem = bibl.find('.//tei:author/tei:orgName', self.ns)
            if org_elem is not None and org_elem.text:
                authors.append(org_elem.text.strip())

        return authors


# ============================================================================
# Main Extractor
# ============================================================================

class ThesisReferenceExtractor:
    """
    Batch reference extractor using Grobid.

    Usage:
        >>> config = ExtractorConfig(input_dir="./uploads", output_dir="./output", n=4)
        >>> extractor = ThesisReferenceExtractor(config)
        >>> results = extractor.extract_batch()
        >>> for pdf_name, refs in results.items():
        ...     print(f"{pdf_name}: {len(refs)} references")
    """

    def __init__(self, config: Optional[ExtractorConfig] = None):
        self.config = config or ExtractorConfig()
        self.parser = TEIReferenceParser()

        try:
            self.client = GrobidClient(config_path=self.config.grobid_config_path)
            logger.info(f"Initialized Grobid client (n={self.config.n})")
        except Exception as e:
            raise GrobidServiceError(f"Failed to initialize Grobid client: {e}")

    def extract_batch(self, input_dir: Optional[str] = None) -> Dict[str, List[Reference]]:
        input_dir = input_dir or self.config.input_dir
        input_dir = os.path.abspath(input_dir)

        pdfs = sorted(Path(input_dir).glob("*.pdf"))
        if not pdfs:
            logger.warning(f"No PDFs found in {input_dir}")
            return {}

        logger.info(f"Sending {len(pdfs)} PDF(s) to Grobid (n={self.config.n}): {input_dir}")

        try:
            self.client.process(
                service='processReferences',
                input_path=input_dir,
                output=self.config.output_dir,
                n=self.config.n,
                consolidate_citations=self.config.consolidate_citations,
            )
        except Exception as e:
            raise GrobidServiceError(f"Grobid batch processing failed: {e}")

        results: Dict[str, List[Reference]] = {}
        for pdf in pdfs:
            tei_path = os.path.join(self.config.output_dir, f"{pdf.stem}.grobid.tei.xml")
            if not os.path.exists(tei_path):
                logger.warning(f"No TEI output for {pdf.name} — Grobid may have skipped it")
                results[pdf.stem] = []
                continue
            try:
                results[pdf.stem] = self.parser.parse_tei_file(tei_path)
            except TEIParsingError as e:
                logger.error(f"Failed to parse TEI for {pdf.name}: {e}")
                results[pdf.stem] = []

        return results

    def extract_batch_fulltext(self, input_dir: Optional[str] = None) -> Dict[str, str]:
        input_dir = input_dir or self.config.input_dir
        input_dir = os.path.abspath(input_dir)

        pdfs = sorted(Path(input_dir).glob("*.pdf"))
        if not pdfs:
            logger.warning(f"No PDFs found in {input_dir}")
            return {}

        logger.info(f"Sending {len(pdfs)} PDF(s) to Grobid fulltext (n={self.config.n})")

        try:
            self.client.process(
                service='processFulltextDocument',
                input_path=input_dir,
                output=self.config.output_dir,
                n=self.config.n,
                consolidate_citations=self.config.consolidate_citations,
            )
        except Exception as e:
            raise GrobidServiceError(f"Grobid fulltext processing failed: {e}")

        results: Dict[str, str] = {}
        for pdf in pdfs:
            tei_path = os.path.join(self.config.output_dir, f"{pdf.stem}.tei.xml")
            if os.path.exists(tei_path):
                results[pdf.stem] = tei_path
            else:
                logger.warning(f"No fulltext TEI output for {pdf.name}")

        return results

    def extract_references(self, pdf_path: str) -> List[Reference]:
        pdf_path = os.path.abspath(pdf_path)
        if not os.path.exists(pdf_path):
            raise FileNotFoundError(f"PDF not found: {pdf_path}")

        dest = os.path.join(self.config.input_dir, os.path.basename(pdf_path))
        if os.path.abspath(pdf_path) != os.path.abspath(dest):
            shutil.copy2(pdf_path, dest)

        results = self.extract_batch()
        return results.get(Path(pdf_path).stem, [])

    def extract_from_tei(self, tei_xml_path: str) -> List[Reference]:
        return self.parser.parse_tei_file(tei_xml_path)

    def print_references(self, references: List[Reference]):
        for i, ref in enumerate(references, 1):
            print(f"\n[{i}] {ref.title}")
            if ref.authors:
                print(f"    authors: {', '.join(ref.authors)}")
            if ref.year:
                print(f"    year: {ref.year}")
            if ref.journal:
                print(f"    journal: {ref.journal}")
            if ref.doi:
                print(f"    DOI: {ref.doi}")
            if ref.publisher:
                print(f"    publisher: {ref.publisher}")