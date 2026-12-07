# -*- coding: utf-8 -*-
"""A title that carries a full stop inside it keeps its whole text.

The parser cuts a reference line at the first sentence end, so "Deep learning for Arabic text. A systematic review."
was stored as "Deep learning for Arabic text" and the subtitle was read as the venue. The engine tolerated the
shortened title (it never rejected the reference) but the record and the field check carried a title the line does
not say. These checks prove the full printed title is kept, that verification uses it, and that nothing else moves:
the venue/volume/pages parse, the shortened-title fallback and the no-false-reject path all stay as they were.

No network: a fake net stands in for the registry, exactly as t_academic_verify does.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import urllib.parse
from urllib.parse import urlsplit
from academic import refs
from academic.verify import verify_reference

FAIL = []
N = [0]


def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c:
        FAIL.append(n)


class FakeNet:
    """Routes are matched in order by URL substring; a host that is down answers nothing and records an error."""

    def __init__(self, routes, down=()):
        self.routes = list(routes)
        self.down = set(down)
        self.checked = []
        self.errors = []
        self.calls = []

    def get_json(self, url, params=None, timeout=None):
        if params:
            url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        host = urlsplit(url).hostname or ""
        if host not in self.checked:
            self.checked.append(host)
        self.calls.append(url)
        if host in self.down:
            self.errors.append((host, "timeout"))
            return None
        for key, val in self.routes:
            if key in url:
                return val
        return None


DOI = "10.1234/title.2021.42"
SHORT = "Deep learning for Arabic text"
FULL = "Deep learning for Arabic text. A systematic review"
AR_SHORT = "التعلم العميق للكتابة العربية"
AR_FULL = "التعلم العميق للكتابة العربية. مراجعة منهجية"
AUTHORS = ["Hassan, Mona", "El-Sayed, Ahmed"]


def handle_ok():
    return {"responseCode": 1, "values": [{"type": "URL", "data": {"value": "https://doi.org/" + DOI}}]}


def crossref_msg(title=FULL):
    return {"message": {"DOI": DOI, "title": [title],
                        "author": [{"family": "Hassan", "given": "Mona"}, {"family": "El-Sayed", "given": "Ahmed"}],
                        "issued": {"date-parts": [[2021]]}, "container-title": ["Journal of Arabic Computing"],
                        "volume": "12", "issue": "3", "page": "45-67", "type": "journal-article"}}


def oa_work(title=FULL):
    return {"id": "https://openalex.org/W42", "doi": "https://doi.org/" + DOI, "title": title,
            "publication_year": 2021, "is_retracted": False,
            "authorships": [{"author": {"display_name": "Mona Hassan"}}]}


def net_doi(title=FULL):
    return FakeNet([("api/handles/", handle_ok()), ("doi.org/ra/", [{"RA": "Crossref"}]),
                    ("api.crossref.org/works/" + DOI, crossref_msg(title)), ("api.openalex.org/works/", oa_work(title))])


def ref(**over):
    r = {"doi": DOI, "title": SHORT, "title_full": FULL, "authors": AUTHORS, "year": 2021,
         "venue": "Journal of Arabic Computing", "volume": "12", "pages": "45-67"}
    r.update(over)
    return r


# ---------------------------------------------------------------- the parser keeps the printed title
APA = ("Hassan, M., & El-Sayed, A. (2021). Deep learning for Arabic text. A systematic review. "
       "Journal of Arabic Computing, 12(3), 45-67.")
p = refs.parse_line(APA)
ok(p["title"] == SHORT, "parse: the parsed title still ends at the first sentence end", p["title"])
ok(p.get("title_full") == FULL, "parse: the full printed title keeps the subtitle", p.get("title_full"))
ok(p["venue"] == "Journal of Arabic Computing", "parse: the venue is unchanged", p["venue"])
ok(p["volume"] == "12" and p["issue"] == "3" and p["pages"] == "45-67",
   "parse: volume, issue and pages are unchanged", (p["volume"], p["issue"], p["pages"]))
ok(p["year"] == 2021, "parse: the year is unchanged", p["year"])
ok(len(p["authors"]) == 2, "parse: the authors are unchanged", p["authors"])

plain = refs.parse_line("Hassan, M., & El-Sayed, A. (2021). " + SHORT + ". Journal of Arabic Computing, 12(3), 45-67.")
ok(plain.get("title_full") == plain["title"], "parse: a title with no full stop inside is not extended",
   (plain["title"], plain.get("title_full")))

yearnext = refs.parse_line("Hassan, M. (2021). " + SHORT + ". 2021. Journal of Arabic Computing, 12, 45-67.")
ok(yearnext.get("title_full") == yearnext["title"], "parse: a following sentence that is a year is not taken as title",
   (yearnext["title"], yearnext.get("title_full")))

AR_LINE = "حسن، منى. (2021). " + AR_SHORT + ". مراجعة منهجية. مجلة الحوسبة العربية, 12(3), 45-67."
pa = refs.parse_line(AR_LINE)
ok(pa["title"] == AR_SHORT, "parse (ar): the parsed title ends at the first full stop", pa["title"])
ok(pa.get("title_full") == AR_FULL, "parse (ar): the full title keeps the second sentence", pa.get("title_full"))
ok("مجلة" not in (pa.get("title_full") or ""), "parse (ar): the journal name is not pulled into the title", pa.get("title_full"))

q = refs.parse_line('Hassan, M., "Deep learning for Arabic text. A systematic review," Journal of Arabic Computing, '
                    'vol. 12, no. 3, pp. 45-67, 2021.')
ok(q["title"] == FULL, "parse (quoted): a quoted title keeps its own full stop", q["title"])
ok(q.get("title_full") in ("", FULL), "parse (quoted): the quoted title is not extended past its quote", q.get("title_full"))

noyear = refs.parse_line(SHORT + ". A systematic review. Journal of Arabic Computing, 12(3), 45-67. "
                        "https://doi.org/" + DOI)
ok(noyear is not None, "parse (no year): the line is still read")
ok(noyear and noyear["title"] == SHORT, "parse (no year): the parsed title is unchanged",
   noyear and noyear["title"])
ok(noyear and noyear.get("title_full") == FULL, "parse (no year): the full title keeps the subtitle",
   noyear and noyear.get("title_full"))

# ---------------------------------------------------------------- verification uses the full title
r1 = verify_reference(ref(), net=net_doi())
ok(r1.status == "verified", "verify: a reference whose line prints the full title is verified", (r1.status, r1.reasons))
ok("title_prefix" not in r1.flags, "verify: no shortened-title flag when the full title matches", r1.flags)
title_field = [f for f in r1.fields if f.field == "title"][0]
ok(title_field.status == "match", "verify: the title field is a match", title_field.to_dict())
ok(title_field.expected == FULL, "verify: the compared title is the full printed title", title_field.expected)

r2 = verify_reference(ref(title_full=""), net=net_doi())
ok(r2.status == "verified", "verify: the old shape (short title only) is still accepted", (r2.status, r2.reasons))
ok("title_prefix" in r2.flags, "verify: the old shape still carries the shortened-title flag - the defect this fixes",
   r2.flags)

r3 = verify_reference(ref(title_full=SHORT + " Health Affairs"), net=net_doi())
ok(r3.status == "verified", "verify: a wrong long title does not cost a correct reference", (r3.status, r3.reasons))
ok(not any("R3" in x for x in r3.reasons), "verify: a wrong long title never rejects on the title rule", r3.reasons)

r3b = verify_reference(ref(title=FULL, title_full=FULL + " Health Affairs"), net=net_doi())
ok(r3b.status == "verified" and "title_prefix" not in r3b.flags,
   "verify: a wrong long title next to an exact parsed title changes nothing", (r3b.status, r3b.flags))
ok([f for f in r3b.fields if f.field == "title"][0].status == "match",
   "verify: the exact parsed title is the one that matches", [f.to_dict() for f in r3b.fields if f.field == "title"])

r4 = verify_reference({"doi": DOI, "title": AR_SHORT, "title_full": AR_FULL, "authors": AUTHORS, "year": 2021},
                      net=net_doi(title=AR_FULL))
ok(r4.status == "verified", "verify (ar): the full Arabic title matches the registry record", (r4.status, r4.reasons))
ok("title_prefix" not in r4.flags, "verify (ar): no shortened-title flag", r4.flags)

# ---------------------------------------------------------------- the no-DOI search uses the full title too
SEARCH_SHORT = "query.bibliographic=" + urllib.parse.urlencode({"q": SHORT})[2:]
SEARCH_FULL = "query.bibliographic=" + urllib.parse.urlencode({"q": FULL})[2:]


def net_search(full_hits):
    return FakeNet([(SEARCH_FULL, {"message": {"items": full_hits}}),
                    (SEARCH_SHORT, {"message": {"items": []}}),
                    ("api/handles/", handle_ok()), ("doi.org/ra/", [{"RA": "Crossref"}]),
                    ("api.crossref.org/works/" + DOI, crossref_msg()),
                    ("api.openalex.org/works/", oa_work())])


hits = [{"DOI": DOI, "title": [FULL], "author": [{"family": "Hassan", "given": "Mona"}],
         "issued": {"date-parts": [[2021]]}, "container-title": ["Journal of Arabic Computing"],
         "volume": "12", "issue": "3", "page": "45-67", "type": "journal-article"}]

ns = net_search(hits)
r5 = verify_reference({"title": SHORT, "title_full": FULL, "authors": AUTHORS, "year": 2021}, net=ns)
ok(r5.status in ("verified", "single_source"), "verify: a shortened title still finds the record by its full text",
   (r5.status, r5.reasons))
ok(sum(1 for c in ns.calls if "query.bibliographic" in c) == 2,
   "verify: the full title is searched once, after the short title misses",
   [c for c in ns.calls if "query.bibliographic" in c])

ns2 = net_search(hits)
r6 = verify_reference({"title": FULL, "title_full": FULL, "authors": AUTHORS, "year": 2021}, net=ns2)
ok(r6.status in ("verified", "single_source"), "verify: a title that hits on the first search is accepted",
   (r6.status, r6.reasons))
ok(sum(1 for c in ns2.calls if "query.bibliographic" in c) == 1,
   "verify: no second search when the first one already matched",
   [c for c in ns2.calls if "query.bibliographic" in c])

print("\n%d checks, %d failed" % (N[0], len(FAIL)))
if FAIL:
    print("failed:", FAIL)
    sys.exit(1)
