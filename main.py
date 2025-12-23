import json
from grobid_client.grobid_client import GrobidClient
from http.server import BaseHTTPRequestHandler, HTTPServer
from src.reference_extractor import ThesisReferenceExtractor
from src.checker import check_references


def main():
    extractor = ThesisReferenceExtractor(config_path="config.json")
    
    pdf_file = "tests/A97-1011.pdf"  
    references = extractor.process_thesis(pdf_file)
    extractor.print_references(references)
    with open('references.json', 'w', encoding='utf-8') as f:
        json.dump(references, f, ensure_ascii=False, indent=2)
    print("\n\nSaved to references.json")
    check_references("output/A97-1011.grobid.tei.xml")

if __name__ == "__main__":  
    main()
