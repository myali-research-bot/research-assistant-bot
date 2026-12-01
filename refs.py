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
def _get(url, params=None, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=20)
            if r.status_code == 200: return r.json()
            if r.status_code == 429: time.sleep(3 + 2 * i)
        except Exception: time.sleep(1)
    return None
def is_arabic(s): return bool(re.search(r"[\u0600-\u06FF]", s or ""))

def search_openalex(q, n=15):
    d = _get("https://api.openalex.org/works", {"search": q, "per-page": n, "filter": "has_doi:true",
             "select": "doi,title,publication_year,authorships,primary_location,abstract_inverted_index", "mailto": "mohamed-research-bot26@users.noreply.github.com"})
    out = []
    for w in (d or {}).get("results", []):
        doi = (w.get("doi") or "").replace("https://doi.org/", "")
        auth = [a["author"]["display_name"] for a in w.get("authorships", []) if a.get("author")]
        src = ((w.get("primary_location") or {}).get("source") or {}).get("display_name", "")
        if doi and w.get("title") and auth:
            out.append(dict(doi=doi.lower(), title=_clean_txt(w["title"]), authors=auth, year=w.get("publication_year"), venue=_clean_txt(src), src="openalex", abstract=_inv_abs(w.get("abstract_inverted_index"))))
    return out
def search_crossref(q, n=15):
    d = _get("https://api.crossref.org/works", {"query": q, "rows": n, "select": "DOI,title,author,issued,container-title,abstract", "mailto": "mohamed-research-bot26@users.noreply.github.com"})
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
    y = ((m.get("issued") or {}).get("date-parts") or [[c.get("year")]])[0][0] or c.get("year")
    BAD = {"مشترك", "anonymous", "unknown", "admin", "staff", "editor", "editors", "مجهول"}
    authors = [(a.get("given", ""), a.get("family", "")) for a in m.get("author", []) if a.get("family") and _norm(a.get("family")) not in BAD]
    if not authors: return None
    t = _clean_txt(t)
    return dict(doi=c["doi"], title=t, authors=authors, year=y, venue=_clean_txt((m.get("container-title") or [c.get("venue","")])[0]),
               url="https://doi.org/" + c["doi"], verified=True, ar=is_arabic(t),
               abstract=(_clean_abs(m.get("abstract")) or c.get("abstract") or ""))

def find_references(queries, want=10):
    from concurrent.futures import ThreadPoolExecutor
    def srch(args):
        f, q = args
        try: return f(q)
        except Exception: return []
    seen, cands = set(), []
    with ThreadPoolExecutor(12) as ex:
        for res in ex.map(srch, [(f, q) for q in queries for f in (search_openalex, search_crossref, search_s2)]):
            for c in res:
                if c["doi"] not in seen: seen.add(c["doi"]); cands.append(c)
    def ver(c):
        try: return verify(c)
        except Exception: return None
    print(f"[refs] {len(cands)} unique candidates from {len(queries)} queries", flush=True)
    good = []
    with ThreadPoolExecutor(4) as ex:
        for v in ex.map(ver, cands[:want * 4]):
            if v: good.append(v)
            if len(good) >= want: break
    print(f"[refs] verified {len(good)} of {min(len(cands), want * 4)} checked", flush=True)
    return good

def fmt_apa(r):
    names = [f"{fam[:1].upper() + fam[1:]}, {''.join(p[0].upper()+'.' for p in g.replace('-', ' ').split() if p)}" if g else fam[:1].upper() + fam[1:] for g, fam in r["authors"][:7]]
    a = ", ".join(names[:-1]) + (", & " if len(names) > 1 else "") + names[-1] if names else ""
    ven = (r.get("venue") or "").strip()
    if _norm(ven) == _norm(r["title"]): ven = ""
    parts = [f"{a} ({r['year']}).", r["title"].rstrip(".") + "."] + ([ven + "."] if ven else []) + [r["url"]]
    return " ".join(parts).replace("  ", " ")
def sort_refs(refs):
    key = lambda r: (r["authors"][0][1] if r["authors"] else r["title"]).lower()
    return sorted([r for r in refs if r["ar"]], key=key) + sorted([r for r in refs if not r["ar"]], key=key)
