import os
import concurrent.futures
import xml.etree.ElementTree as ET
from crossref.restful import Works
from scholarly import scholarly, ProxyGenerator
from semanticscholar import SemanticScholar


# Setup scholarly proxy once per session (free rotating proxies)
# pg = ProxyGenerator()
# pg.FreeProxies()
# scholarly.use_proxy(pg)


def parse_references_from_tei(tei_path):
    if not os.path.exists(tei_path):
        raise FileNotFoundError(f"{tei_path} not found")
    tree = ET.parse(tei_path)
    root = tree.getroot()
    ns = {'tei': 'http://www.tei-c.org/ns/1.0'}

    references = []
    for bibl in root.findall('.//tei:listBibl/tei:biblStruct', ns):
        ref = {'title': '', 'authors': [], 'year': '', 'doi': ''}
        title_elem = bibl.find('.//tei:analytic/tei:title[@type="main"]', ns)
        if title_elem is None:
            title_elem = bibl.find('.//tei:monogr/tei:title', ns)
        if title_elem is not None and title_elem.text:
            ref['title'] = title_elem.text.strip()

        for author in bibl.findall('.//tei:analytic/tei:author/tei:persName', ns):
            forename = author.find('tei:forename', ns)
            surname = author.find('tei:surname', ns)
            name = ""
            if forename is not None and forename.text:
                name += forename.text.strip() + " "
            if surname is not None and surname.text:
                name += surname.text.strip()
            if name:
                ref['authors'].append(name.strip())

        date_elem = bibl.find('.//tei:monogr/tei:imprint/tei:date[@type="published"]', ns)
        if date_elem is not None:
            ref['year'] = date_elem.get('when', '')

        doi_elem = bibl.find('.//tei:idno[@type="DOI"]', ns)
        if doi_elem is not None and doi_elem.text:
            ref['doi'] = doi_elem.text.strip()

        references.append(ref)
    return references

def run_with_timeout(func, *args, timeout=5):
    with concurrent.futures.ThreadPoolExecutor() as executor:
        future = executor.submit(func, *args)
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            print("Timeout during API call.")
            return None

def validate_author_and_title_with_crossref(title, authors):
    def _call(title, authors):
        works = Works()
        try:
            first_author = authors[0].split()[-1] if authors else ''
            results = works.query(author=first_author, bibliographic=title)
            for item in results:
                if 'title' in item and title.lower() in item['title'][0].lower():
                    return item
        except Exception:
            return None
    return run_with_timeout(_call, title, authors, timeout=5)


def search_google_scholar(title):
    def _call(title):
        try:
            search_query = scholarly.search_pubs(title)
            first_result = next(search_query)
            return first_result.get('bib', {})
        except Exception:
            return None
    return run_with_timeout(_call, title, timeout=10)

def validate_with_crossref(doi):
    def _call(doi):
        works = Works()
        if not doi:
            return None
        try:
            result = works.doi(doi)
            return result
        except Exception:
            return None
    return run_with_timeout(_call, doi, timeout=10)

def _norm(s):
    return (s or "").strip().lower()

def semantic_scholar_find_by_title(title, year=None, authors=None, timeout=5):
    def _call(title, year, authors):
        sch = SemanticScholar()
        fields = "title,year,authors,doi,url,publicationVenue"
        try:
            res = sch.search_paper(query=f'"{title}"')
            data = res.get("data", []) if isinstance(res, dict) else res
            for p in data:
                if _norm(p.get("title")) == _norm(title):
                    return p

            res2 = sch.search_paper(query=title)
            data2 = res2.get("data", []) if isinstance(res2, dict) else res2
            first_author_last = (authors[0].split()[-1].lower() if authors else "")
            for p in data2:
                if _norm(title) in _norm(p.get("title")):
                    if year and p.get("year") and abs(int(p["year"]) - int(str(year)[:4])) > 1:
                        continue
                    if first_author_last:
                        pauthors = [a.get("name","") for a in (p.get("authors") or [])]
                        if not any(first_author_last in a.lower() for a in pauthors):
                            continue
                    return p
        except Exception:
            return None
        return None
    return run_with_timeout(_call, title, year, authors, timeout=timeout)


def semantic_scholar_find_by_author_title(title, authors, year=None, timeout=5):
    def _call(title, authors, year):
        sch = SemanticScholar()
        fields = "title,year,authors,doi,url,publicationVenue"
        try:
            first_author = authors[0].split()[-1] if authors else ''
            query = f'{first_author} "{title}"' if first_author else f'"{title}"'
            res = sch.search_paper(query=query, fields=fields, limit=10)
            data = res.get("data", []) if isinstance(res, dict) else res
            for p in data:
                if _norm(title) in _norm(p.get("title")):
                    if year and p.get("year") and abs(int(p["year"]) - int(str(year)[:4])) > 1:
                        continue
                    if first_author:
                        pauthors = [a.get("name","") for a in (p.get("authors") or [])]
                        if not any(first_author.lower() in a.lower() for a in pauthors):
                            continue
                    return p
        except Exception:
            return None
        return None
    return run_with_timeout(_call, title, authors, year, timeout=timeout)


def check_references(tei_path):
    references = parse_references_from_tei(tei_path)

    for i, ref in enumerate(references, 1):
        print(f"\nReference #{i}: {ref['title']}")
        doi_result = None
        xref_author_title = None
        ss_match = None
        gs_result = None

        if ref['doi']:
            doi_result = validate_with_crossref(ref['doi'])
        if doi_result:
            print(f"  DOI validation succeeded: {doi_result.get('title', [''])[0] if doi_result.get('title') else 'No title'}")
            continue

        xref_author_title = validate_author_and_title_with_crossref(ref['title'], ref['authors'])
        if xref_author_title:
            print(f"  Crossref author+title search found: {xref_author_title['title'][0]}")
            continue

        ss_match = semantic_scholar_find_by_title(ref['title'], year=ref.get('year'), authors=ref.get('authors'))
        if not ss_match:
            ss_match = semantic_scholar_find_by_author_title(ref['title'], ref.get('authors'), year=ref.get('year'))

        if ss_match:
            title = ss_match.get("title","")
            doi = ss_match.get("doi","")
            year = ss_match.get("year","")
            url = ss_match.get("url","")
            print(f"  Semantic Scholar found: {title}")
            if doi:
                print(f"    DOI: {doi}")
            if year:
                print(f"    Year: {year}")
            if url:
                print(f"    URL: {url}")
            continue

        # print("  DOI and Crossref searches failed, checking Google Scholar with proxy...")
        # gs_result = search_google_scholar(ref['title'])
        # if gs_result:
        #     print(f"  Google Scholar found: {gs_result.get('title', '')}")
        #     if 'author' in gs_result:
        #         print(f"  Author(s): {gs_result.get('author')}")
        #     if 'year' in gs_result:
        #         print(f"  Year: {gs_result.get('year')}")
        #     if 'doi' in gs_result:
        #         print(f"  DOI: {gs_result.get('doi')}")
        # else:
        #     print("  No results found on Google Scholar.")
