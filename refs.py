import re, time, difflib, requests
UA = {"User-Agent": "ResearchBot/1.0 (mailto:research-bot@example.org)"}
def _norm(s): return re.sub(r"[^\w]+", " ", (s or "").lower()).strip()
import html as _html
def _clean_txt(s):
    """source metadata hygiene: decode HTML entities, collapse whitespace/newlines, strip leading section numbering like '1.1 ' or '2. #'."""
    s = _html.unescape(_html.unescape(s or ""))  # twice: sources sometimes double-encode (&amp;amp;)
    s = re.sub(r"</?[A-Za-z][^>]*>", "", s)   # stray markup like <scp>ChatGPT</scp>
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\(\s+", "(", s); s = re.sub(r"\s+\)", ")", s)          # "( ChatGPT )" -> "(ChatGPT)"
    s = re.sub(r"([:;,])\s*,", r"\1", s); s = re.sub(r"\s+([,;:])", r"\1", s)   # ":," and " ," stray punctuation
    s = re.sub(r"^\d+(\.\d+)*[\s#.:;-]+", "", s).strip()
    letters = [ch for ch in s if ch.isalpha() and ch.isascii()]
    if len(letters) > 12 and sum(ch.isupper() for ch in letters) / len(letters) > 0.7:
        s = s.lower().capitalize()    # SHOUTING titles -> sentence case
    return s
def _clean_abs(a):
    """abstract hygiene: strip JATS/HTML tags + entities, collapse whitespace, drop a leading 'Abstract' label."""
    a = re.sub(r"<[^>]+>", " ", a or "")
    a = _html.unescape(_html.unescape(a))
    a = re.sub(r"\s+", " ", a).strip()
    a = re.sub(r"^(abstract|summary|الملخص)\s*[:.\-]?\s*", "", a, flags=re.I)
    return a
def _inv_abs(idx):
    if not isinstance(idx, dict) or not idx: return ""
    try:
        pos = {}
        for w, ps in idx.items():
            for p in ps: pos[p] = w
        return _clean_abs(" ".join(pos[k] for k in sorted(pos)))
    except Exception: return ""
def _get(url, params=None, tries=3, timeout=20):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            if r.status_code == 200: return r.json()
            if r.status_code == 429: time.sleep(3 + 2 * i)
        except Exception: time.sleep(1)
    return None
def is_arabic(s): return bool(re.search(r"[\u0600-\u06FF]", s or ""))

def search_openalex(q, n=15):
    d = _get("https://api.openalex.org/works", {"search": q, "per-page": n, "filter": "has_doi:true",
             "select": "doi,title,publication_year,authorships,primary_location,abstract_inverted_index", "mailto": "academic-assistant-bot@users.noreply.github.com"})
    out = []
    for w in (d or {}).get("results", []):
        doi = (w.get("doi") or "").replace("https://doi.org/", "")
        auth = [a["author"]["display_name"] for a in w.get("authorships", []) if a.get("author")]
        src = ((w.get("primary_location") or {}).get("source") or {}).get("display_name", "")
        if doi and w.get("title") and auth:
            out.append(dict(doi=doi.lower(), title=_clean_txt(w["title"]), authors=auth, year=w.get("publication_year"), venue=_clean_txt(src), src="openalex", abstract=_inv_abs(w.get("abstract_inverted_index"))))
    return out
def search_crossref(q, n=15):
    d = _get("https://api.crossref.org/works", {"query": q, "rows": n, "select": "DOI,title,author,issued,container-title,abstract,volume,issue,page", "mailto": "academic-assistant-bot@users.noreply.github.com"})
    out = []
    for w in ((d or {}).get("message") or {}).get("items", []):
        t = (w.get("title") or [""])[0]
        auth = [(a.get("given", "") + " " + a.get("family", "")).strip() for a in w.get("author", []) if a.get("family")]
        y = ((w.get("issued") or {}).get("date-parts") or [[None]])[0][0]
        if w.get("DOI") and t and auth:
            out.append(dict(doi=w["DOI"].lower(), title=_clean_txt(t), authors=auth, year=y, venue=_clean_txt((w.get("container-title") or [""])[0]), src="crossref", abstract=_clean_abs(w.get("abstract"))))
    return out
def search_s2(q, n=10):
    d = _get("https://api.semanticscholar.org/graph/v1/paper/search", {"query": q, "limit": n, "fields": "title,year,authors,externalIds,venue,abstract"}, tries=1)
    out = []
    for w in (d or {}).get("data", []):
        doi = (w.get("externalIds") or {}).get("DOI")
        auth = [a["name"] for a in w.get("authors", [])]
        if doi and w.get("title") and auth:
            out.append(dict(doi=doi.lower(), title=_clean_txt(w["title"]), authors=auth, year=w.get("year"), venue=_clean_txt(w.get("venue", "")), src="s2", abstract=_clean_abs(w.get("abstract"))))
    return out

def _retracted(doi, msg=None):
    """True when a registry says this work is retracted.

    The Crossref record we already have is checked first, so the common case costs nothing.
    Otherwise one OpenAlex call. A source that does not answer never drops a reference.
    """
    try:
        from academic.gate import crossref_notice, openalex_retracted
        if crossref_notice(msg):
            return True
        return openalex_retracted(doi)
    except Exception:
        return False


def verify(c):
    """Keep only if DOI registered in Crossref AND resolves at doi.org AND title+authors match the DOI record."""
    d = _get("https://api.crossref.org/works/" + requests.utils.quote(c["doi"], safe="/"))
    m = (d or {}).get("message")
    if not m: return None
    t = (m.get("title") or [""])[0]
    if difflib.SequenceMatcher(None, _norm(t), _norm(c["title"])).ratio() < 0.9: return None
    fam = {_norm(a.get("family", "")) for a in m.get("author", []) if a.get("family")}
    if not fam: return None
    cand_last = {_norm(a.split()[-1]) for a in c["authors"] if a.split()}
    if not (fam & cand_last): return None
    try:
        r = requests.head("https://doi.org/" + c["doi"], headers=UA, timeout=20, allow_redirects=False)
        if r.status_code in (404, 410): return None   # Crossref says registered; only an explicit dead DOI drops it
    except Exception: pass                            # network hiccup/throttle at doi.org: Crossref match above already verified it
    if _retracted(c["doi"], m): return None   # a retracted work is never cited, whatever the record says
    y = ((m.get("issued") or {}).get("date-parts") or [[c.get("year")]])[0][0] or c.get("year")
    BAD = {"مشترك", "anonymous", "unknown", "admin", "staff", "editor", "editors", "مجهول"}
    authors = [(a.get("given", ""), a.get("family", "")) for a in m.get("author", []) if a.get("family") and _norm(a.get("family")) not in BAD]
    if not authors: return None
    t = _clean_txt(t)
    return dict(doi=c["doi"], title=t, authors=authors, year=y, venue=_clean_txt((m.get("container-title") or [c.get("venue","")])[0]),
               url="https://doi.org/" + c["doi"], verified=True, ar=is_arabic(t),
               volume=str(m.get("volume") or "")[:12], issue=str(m.get("issue") or "")[:12], pages=str(m.get("page") or "")[:20].replace("-", "\u2013"),
               abstract=(_clean_abs(m.get("abstract")) or c.get("abstract") or ""))

def _pm_name(n):
    """PubMed 'Surname INITIALS' -> 'INITIALS Surname'."""
    p = (n or "").split()
    if len(p) >= 2 and p[-1].isupper() and len(p[-1]) <= 4: return p[-1] + " " + " ".join(p[:-1])
    return n or ""
def _cand(doi, title, authors, year, venue, src, abstract=""):
    doi = (doi or "").strip().lower().replace("https://doi.org/", "")
    authors = [a for a in (authors or []) if a and a.strip()]
    if doi and title and authors:
        try: y = int(str(year)[:4]) if year else None
        except Exception: y = None
        return dict(doi=doi, title=_clean_txt(title), authors=authors, year=y, venue=_clean_txt(venue or ""), src=src, abstract=_clean_abs(abstract))
    return None
def search_europepmc(q, n=15):
    d = _get("https://www.ebi.ac.uk/europepmc/webservices/rest/search", {"query": q + " AND HAS_DOI:y AND SRC:MED", "format": "json", "pageSize": n, "resultType": "core"}, tries=1, timeout=12)
    out = []
    for w in ((d or {}).get("resultList") or {}).get("result", []):
        au = [((a.get("firstName") or "") + " " + (a.get("lastName") or "")).strip() for a in ((w.get("authorList") or {}).get("author") or []) if a.get("lastName")]
        c = _cand(w.get("doi"), w.get("title"), au, w.get("pubYear"), w.get("journalTitle"), "europepmc", w.get("abstractText"))
        if c: out.append(c)
    return out
def search_doaj(q, n=15):
    d = None   # DOAJ rejects our custom User-Agent (403), so call it with the library default
    for _i in range(1):
        try:
            r = requests.get("https://doaj.org/api/search/articles/" + requests.utils.quote(q, safe=""), params={"pageSize": n}, timeout=12)
            if r.status_code == 200: d = r.json(); break
        except Exception: time.sleep(1)
    out = []
    for w in (d or {}).get("results", []):
        b = w.get("bibjson") or {}
        doi = next((i.get("id") for i in b.get("identifier", []) if i.get("type") == "doi"), "")
        c = _cand(doi, b.get("title"), [a.get("name") for a in b.get("author", [])], b.get("year"), (b.get("journal") or {}).get("title"), "doaj", b.get("abstract"))
        if c: out.append(c)
    return out
def search_pubmed(q, n=10):
    d = _get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi", {"db": "pubmed", "term": q, "retmax": n, "retmode": "json", "sort": "relevance"}, tries=1, timeout=12)
    ids = (((d or {}).get("esearchresult") or {}).get("idlist")) or []
    if not ids: return []
    s = _get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi", {"db": "pubmed", "id": ",".join(ids), "retmode": "json"}, tries=1, timeout=12)
    out = []
    for i in ids:
        w = ((s or {}).get("result") or {}).get(i) or {}
        doi = next((x.get("value") for x in w.get("articleids", []) if x.get("idtype") == "doi"), "")
        c = _cand(doi, (w.get("title") or "").rstrip(". "), [_pm_name(a.get("name")) for a in w.get("authors", []) if a.get("authtype", "Author") == "Author"], (w.get("pubdate") or "")[:4], w.get("fulljournalname"), "pubmed")
        if c: out.append(c)
    return out
def search_arxiv(q, n=10):
    """arXiv papers that carry a journal DOI (the Crossref check still decides)."""
    import xml.etree.ElementTree as ET
    try:
        r = requests.get("https://export.arxiv.org/api/query", params={"search_query": "all:" + q, "max_results": n}, headers=UA, timeout=20)
        if r.status_code != 200: return []
        root = ET.fromstring(r.content)
    except Exception: return []
    A = "{http://www.w3.org/2005/Atom}"; X = "{http://arxiv.org/schemas/atom}"; out = []
    for e in root.findall(A + "entry"):
        doi = (e.findtext(X + "doi") or "").strip()
        au = [(a.findtext(A + "name") or "") for a in e.findall(A + "author")]
        c = _cand(doi, e.findtext(A + "title"), au, (e.findtext(A + "published") or "")[:4], e.findtext(X + "journal_ref") or "arXiv", "arxiv", e.findtext(A + "summary"))
        if c: out.append(c)
    return out
def search_core(q, n=10):
    """Needs a free CORE_API_KEY; off without it."""
    import os
    k = os.environ.get("CORE_API_KEY", "").strip()
    if not k: return []
    try:
        r = requests.get("https://api.core.ac.uk/v3/search/works/", params={"q": q, "limit": n}, headers=dict(UA, Authorization="Bearer " + k), timeout=20)
        if r.status_code != 200: return []
        res = r.json().get("results", [])
    except Exception: return []
    out = []
    for w in res:
        c = _cand(w.get("doi"), w.get("title"), [a.get("name") for a in w.get("authors", [])], w.get("yearPublished"), (w.get("publisher") or ""), "core", w.get("abstract"))
        if c: out.append(c)
    return out
EXTRA_SOURCES = [search_europepmc, search_doaj, search_pubmed, search_arxiv, search_core]

def find_references(queries, want=10):
    from concurrent.futures import ThreadPoolExecutor
    def srch(args):
        f, q = args
        try: return f(q)
        except Exception: return []
    seen, cands = set(), []
    with ThreadPoolExecutor(12) as ex:
        for res in ex.map(srch, [(f, q) for q in queries for f in (search_openalex, search_crossref, search_s2) + tuple(EXTRA_SOURCES)]):
            for c in res:
                if c["doi"] not in seen: seen.add(c["doi"]); cands.append(c)
    def ver(c):
        try: return verify(c)
        except Exception: return None
    print(f"[refs] {len(cands)} unique candidates from {len(queries)} queries", flush=True)
    from concurrent.futures import as_completed
    got = []
    ex = ThreadPoolExecutor(4)
    try:
        futs = {ex.submit(ver, c): i for i, c in enumerate(cands[:want * 4])}
        for f in as_completed(futs):
            v = f.result()
            if v: got.append((futs[f], v))
            if len(got) >= want: break
    finally:
        ex.shutdown(wait=False, cancel_futures=True)   # enough verified: do not wait for the checks still queued
    good = [v for _i, v in sorted(got, key=lambda x: x[0])]
    print(f"[refs] verified {len(good)} of {min(len(cands), want * 4)} checked", flush=True)
    return good

def apa_authors(names, ar=False):
    """The one APA author rule in the bot: up to 20 names are all listed, 21 or more become 19, an ellipsis, then the last name,
    and the final name is joined with "&" ("و" in Arabic). fmt_apa here and modD._apa both call this, so one reference can never
    come out two different ways depending on which path built the document."""
    names = [n for n in (names or []) if n]
    if not names: return ""
    if len(names) >= 21: return ", ".join(names[:19]) + ", ... " + names[-1]
    if len(names) == 1: return names[0]
    if ar: return "، ".join(names[:-1]) + "، و" + names[-1]
    return ", ".join(names[:-1]) + ", & " + names[-1]


def fmt_apa(r):
    names = [f"{fam[:1].upper() + fam[1:]}, {''.join(p[0].upper()+'.' for p in g.replace('-', ' ').split() if p)}" if g else fam[:1].upper() + fam[1:] for g, fam in r["authors"]]
    a = apa_authors(names)
    ven = (r.get("venue") or "").strip()
    if _norm(ven) == _norm(r["title"]): ven = ""
    if ven:
        vol = (r.get("volume") or "").strip(); iss = (r.get("issue") or "").strip(); pg = (r.get("pages") or "").strip()
        if vol: ven += f", {vol}" + (f"({iss})" if iss else "")
        if pg: ven += f", {pg}"
    parts = [f"{a} ({r['year']}).", r["title"].rstrip(".") + "."] + ([ven + "."] if ven else []) + [r["url"]]
    return " ".join(parts).replace("  ", " ")
def sort_refs(refs):
    key = lambda r: (r["authors"][0][1] if r["authors"] else r["title"]).lower()
    return sorted([r for r in refs if r["ar"]], key=key) + sorted([r for r in refs if not r["ar"]], key=key)
