import os
import json
from pathlib import Path
from grobid_client.grobid_client import GrobidClient
import xml.etree.ElementTree as ET
output_dir = "./output"

class ThesisReferenceExtractor:
    def __init__(self, config_path="config.json"):
        self.client = GrobidClient(config_path=config_path)
        with open(config_path, 'r') as f:
            config = json.load(f)
        
        os.makedirs(output_dir, exist_ok=True)
    
    def extract_references_from_pdf(self, pdf_path, consolidate=True):
        print(f"Processing: {pdf_path}")
        
        self.client.process(
            service='processReferences',
            input_path=pdf_path,
            output=output_dir,
            n=10,
            consolidate_citations=consolidate,
        )
        
 
        pdf_name = Path(pdf_path).stem
        return os.path.join(output_dir, f"{pdf_name}.grobid.tei.xml")
    
    def parse_tei_references(self, tei_xml_path):
        if not os.path.exists(tei_xml_path):
            print(f"File {tei_xml_path} doesn`t exist.")
            return []
        
        tree = ET.parse(tei_xml_path)
        root = tree.getroot()
        
        ns = {'tei': 'http://www.tei-c.org/ns/1.0'}
        
        references = []
        
        for bibl in root.findall('.//tei:listBibl/tei:biblStruct', ns):
            ref_data = {
                'title': '',
                'authors': [],
                'year': '',
                'doi': '',
                'journal': '',
                'publisher': '',
                'type': ''
            }
            
            title_elem = bibl.find('.//tei:analytic/tei:title[@type="main"]', ns)
            if title_elem is not None and title_elem.text:
                ref_data['title'] = title_elem.text.strip()
            else:
                title_elem = bibl.find('.//tei:monogr/tei:title', ns)
                if title_elem is not None and title_elem.text:
                    ref_data['title'] = title_elem.text.strip()
            
            for author in bibl.findall('.//tei:analytic/tei:author/tei:persName', ns):
                forename = author.find('tei:forename', ns)
                surname = author.find('tei:surname', ns)
                name = ""
                if forename is not None and forename.text:
                    name += forename.text.strip() + " "
                if surname is not None and surname.text:
                    name += surname.text.strip()
                if name:
                    ref_data['authors'].append(name.strip())
            
            date_elem = bibl.find('.//tei:monogr/tei:imprint/tei:date[@type="published"]', ns)
            if date_elem is not None:
                ref_data['year'] = date_elem.get('when', '')
            
            doi_elem = bibl.find('.//tei:idno[@type="DOI"]', ns)
            if doi_elem is not None and doi_elem.text:
                ref_data['doi'] = doi_elem.text.strip()
            
            journal_elem = bibl.find('.//tei:monogr/tei:title', ns)
            if journal_elem is not None and journal_elem.text:
                ref_data['journal'] = journal_elem.text.strip()
            
            publisher_elem = bibl.find('.//tei:monogr/tei:imprint/tei:publisher', ns)
            if publisher_elem is not None and publisher_elem.text:
                ref_data['publisher'] = publisher_elem.text.strip()
            
            references.append(ref_data)
        
        return references
    
    def process_full_pdf(self, pdf_path):
        print(f"Processing: {pdf_path}")
        
        self.client.process(
            service='processFulltextDocument',
            input_path=pdf_path,
            output=output_dir,
            n=10,
            consolidate_citations=True,
        )
        
 
        pdf_name = Path(pdf_path).stem
        return os.path.join(output_dir, f"{pdf_name}.tei.xml")
    def process_thesis(self, pdf_path):
        tei_path = self.extract_references_from_pdf(pdf_path)
        
        references = self.parse_tei_references(tei_path)
        
        print(f"\nFound {len(references)} references:")
        
        return references
    
    def print_references(self, references):
        for i, ref in enumerate(references, 1):
            print(f"\n[{i}] {ref['title']}")
            if ref['authors']:
                print(f"    authors: {', '.join(ref['authors'])}")
            if ref['year']:
                print(f"    year: {ref['year']}")
            if ref['journal']:
                print(f"    journal: {ref['journal']}")
            if ref['doi']:
                print(f"    DOI: {ref['doi']}")
            if ref['publisher']:
                print(f"    publisher: {ref['publisher']}")

