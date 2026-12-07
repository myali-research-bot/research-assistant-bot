# -*- coding: utf-8 -*-
"""academic/document.py: the sections joined into one research, and the guard that runs on the joined text.

Two things are checked here that no single section can check: that the originality guard sees the assembled text
rather than the parts (a copied run can start at a section boundary), and that the Arabic and English documents are
the same research - same sections, same works cited in each one, nothing cited outside the verified material.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import document, litreview, production, results, stats

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

SOURCES = [
    {"id": "S1", "doi": "10.1/a", "title": "Vocabulary retention", "authors": ["Hassan, Ali"], "surname": "Hassan",
     "year": 2020, "status": "verified",
     "text": "The intervention raised vocabulary retention by 45% after four weeks in 3 schools.",
     "text_ar": "زاد التحصيل اللغوي بنسبة 45% في 3 مدارس بعد أربعة أسابيع من التدخل."},
    {"id": "S2", "doi": "10.1/b", "title": "Pupils in two districts", "authors": ["Okafor, Chidi"],
     "surname": "Okafor", "year": 2019, "status": "verified",
     "text": "A cross-sectional survey of 250 pupils in two districts took part.",
     "text_ar": "شارك 250 تلميذا في الدراسة المسحية في منطقتين."},
]
AR1 = "زاد التحصيل اللغوي بنسبة 45% في 3 مدارس بعد أربعة أسابيع من التدخل (Hassan, 2020)."
AR2 = "شارك 250 تلميذا في الدراسة المسحية (Okafor, 2019)."
EN1 = "Vocabulary retention rose by 45% in 3 schools after four weeks (Hassan, 2020)."
EN2 = "A cross-sectional survey of 250 pupils took part (Okafor, 2019)."
CLEAN = lambda par, abstracts: (0.0, 0, "")


class Writer:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0
    def __call__(self, prompt, system=None):
        self.calls += 1
        return self.answers.pop(0) if len(self.answers) > 1 else (self.answers[0] if self.answers else "")


def sec(heading, text_answer, sources=None):
    return production.produce_section("التحصيل اللغوي", heading, sources or SOURCES, Writer(text_answer), lang="ar")


intro = sec("المقدمة", AR1)
body = sec("الدراسات السابقة", AR1 + " " + AR2)

# ---------------------------------------------------------------- the sections joined in order
doc = document.assemble("التحصيل اللغوي", [intro, body], lang="ar", overlap_fn=CLEAN, material=SOURCES)
ok(doc.deliverable() is True, "two clean sections make a deliverable document", (doc.counts(), doc.missing))
ok(doc.text.index("المقدمة") < doc.text.index("الدراسات السابقة"), "the sections keep their order", doc.text[:120])
ok("المقدمة\n\n" in doc.text, "each section keeps its heading over its text", doc.text[:60])
ok([s["doi"] for s in doc.sources] == ["10.1/a", "10.1/b"], "the document collects the works it rests on, once each",
   [s["doi"] for s in doc.sources])
ok(doc.counts()["sections"] == 2 and doc.counts()["sections_not_deliverable"] == 0,
   "and says how many of its sections passed", doc.counts())

# ---------------------------------------------------------------- the guard runs on the joined text
seen = {}
def recorder(par, abstracts):
    seen.setdefault("paras", []).append(par)
    seen["abstracts"] = abstracts
    return (0.0, 0, "")


doc_r = document.assemble("التحصيل اللغوي", [intro, body], lang="ar", overlap_fn=recorder, material=SOURCES)
joined_seen = "\n\n".join(seen.get("paras") or [])
ok(joined_seen.strip() == doc_r.text.strip(),
   "the originality guard is given the assembled text, exactly as it will be delivered", joined_seen[:200])
ok("المقدمة" in joined_seen and "الدراسات السابقة" in joined_seen and "Okafor" in joined_seen,
   "which is every section, headings included, not one section at a time", seen.get("paras"))
ok(seen["abstracts"] and "45%" in seen["abstracts"][0], "and the abstracts of the works it was written from",
   seen.get("abstracts"))
ok(doc_r.originality["checked"] is True and doc_r.originality["clean"] is True, "a clean result is recorded as clean",
   doc_r.originality)

# ---------------------------------------------------------------- the real guard, not a stand-in
real_copy = document.originality(SOURCES[0]["text"], SOURCES)
ok(real_copy["checked"] is True, "the bot's own originality guard is reachable from here", real_copy)
ok(real_copy["clean"] is False and real_copy["longest_run"] >= 8,
   "an abstract copied word for word is caught by it", real_copy)
real_para = document.originality("Word knowledge improved substantially in the schools that were studied.", SOURCES)
ok(real_para["checked"] is True and real_para["clean"] is True, "and an original sentence passes it", real_para)

# ---------------------------------------------------------------- the guard cannot be skipped
doc_copied = document.assemble("التحصيل اللغوي", [intro, body], lang="ar", material=SOURCES,
                               overlap_fn=lambda par, abstracts: (0.42, 14, "raised vocabulary retention by 45%"))
ok(doc_copied.originality["clean"] is False, "copied phrasing is caught on the assembled text", doc_copied.originality)
ok(doc_copied.deliverable() is False, "and the document is not deliverable", doc_copied.counts())
ok(any("14" in m for m in doc_copied.missing), "the run that was shared is named", doc_copied.missing)

doc_noguard = document.assemble("التحصيل اللغوي", [intro, body], lang="ar", check_originality=False, material=SOURCES)
ok(doc_noguard.originality["checked"] is False, "a document built without the guard says so", doc_noguard.originality)
ok(doc_noguard.deliverable() is False, "and cannot be delivered on that basis", doc_noguard.counts())
ok(any("did not run" in m for m in doc_noguard.missing), "the missing guard is in the missing list", doc_noguard.missing)

no_abstracts = [dict(SOURCES[0], text=""), dict(SOURCES[1], text="")]
doc_noabs = document.assemble("التحصيل اللغوي", [sec("المقدمة", AR1, no_abstracts)], lang="ar", material=no_abstracts)
ok(doc_noabs.originality["checked"] is False, "with no abstract there is nothing to compare against",
   doc_noabs.originality)
ok(doc_noabs.deliverable() is False, "and the document is not deliverable", doc_noabs.counts())

# ---------------------------------------------------------------- one bad part spoils the whole
bad = production.produce_section("التحصيل اللغوي", "النتائج", SOURCES, Writer("زاد التحصيل 78% (Hassan, 2020)."),
                                 lang="ar")
doc_bad = document.assemble("التحصيل اللغوي", [intro, bad], lang="ar", overlap_fn=CLEAN, material=SOURCES)
ok(doc_bad.deliverable() is False, "a document with a refused section is not deliverable", doc_bad.counts())
ok(any("النتائج" in m for m in doc_bad.missing), "and the section is named", doc_bad.missing)
ok(doc_bad.counts()["sections_not_deliverable"] == 1, "the count of failed sections is there", doc_bad.counts())

empty = document.assemble("التحصيل اللغوي", [], lang="ar", overlap_fn=CLEAN, material=SOURCES)
ok(empty.deliverable() is False and empty.text == "", "no sections, no document", empty.counts())

# ---------------------------------------------------------------- a lit review and a results section join too
lr = litreview.review("التحصيل اللغوي", SOURCES, "ar", writer=Writer(AR1 + " " + AR2))
res_sec = results.produce_results_section("التحصيل اللغوي", [stats.t_test([5, 6, 7, 8, 9], [1, 2, 3, 4, 5])],
                                          SOURCES, Writer("كان الفرق دالاً إحصائياً عند 0.05 (Hassan, 2020)."),
                                          lang="ar")
doc_mixed = document.assemble("التحصيل اللغوي", [intro, lr, res_sec], lang="ar", overlap_fn=CLEAN, material=SOURCES)
ok(doc_mixed.deliverable() is True, "the three kinds of section assemble together", (doc_mixed.counts(), doc_mixed.missing))
ok([s["doi"] for s in doc_mixed.sources] == ["10.1/a", "10.1/b"], "with one source list for the whole document",
   [s["doi"] for s in doc_mixed.sources])
ok("t(8) = 4.00" in doc_mixed.text, "the computed statistics are in the assembled text", doc_mixed.text[-300:])

# ---------------------------------------------------------------- the two languages, one material set
ar_doc = document.assemble("التحصيل اللغوي", [intro, body], lang="ar", overlap_fn=CLEAN, material=SOURCES)
en_intro = production.produce_section("Vocabulary retention", production.label("intro", "en"), SOURCES, Writer(EN1),
                                      lang="en")
en_body = production.produce_section("Vocabulary retention", production.label("lit", "en"), SOURCES,
                                     Writer(EN1 + " " + EN2), lang="en")
en_doc = document.assemble("Vocabulary retention", [en_intro, en_body], lang="en", overlap_fn=CLEAN, material=SOURCES)
par = document.parity_report(ar_doc, en_doc, material=SOURCES)
ok(par["ok"] is True, "the same research in two languages passes parity", par)
ok(par["same_sections"] is True and par["same_citations"] is True and par["material_ok"] is True,
   "section count, citations and material all agree", par)

# a citation that appears in one language only is a defect
en_thin = production.produce_section("Vocabulary retention", production.label("lit", "en"), SOURCES, Writer(EN1),
                                     lang="en")
en_thin_doc = document.assemble("Vocabulary retention", [en_intro, en_thin], lang="en", overlap_fn=CLEAN, material=SOURCES)
par_thin = document.parity_report(ar_doc, en_thin_doc, material=SOURCES)
ok(par_thin["ok"] is False, "a study cited in Arabic and missing from English is a defect", par_thin)
ok(par_thin["same_citations"] is False, "and it is named as a citation difference", par_thin)
ok(any("cites different works" in r for r in par_thin["reasons"]), "in words the owner can act on", par_thin["reasons"])

# a section missing on one side is a defect
en_one = document.assemble("Vocabulary retention", [en_intro], lang="en", overlap_fn=CLEAN, material=SOURCES)
par_one = document.parity_report(ar_doc, en_one, material=SOURCES)
ok(par_one["same_sections"] is False and par_one["ok"] is False, "one section fewer is a parity failure", par_one)

# a work outside the verified material is a defect
outsider = [dict(SOURCES[0]), dict(SOURCES[1]), dict(SOURCES[0], id="S9", doi="10.1/zzz")]
en_extra = production.produce_section("Vocabulary retention", production.label("lit", "en"), outsider, Writer(EN1),
                                      lang="en")
en_extra_doc = document.assemble("Vocabulary retention", [en_intro, en_extra], lang="en", overlap_fn=CLEAN, material=outsider)
par_mat = document.parity_report(ar_doc, en_extra_doc, material=SOURCES)
ok(par_mat["material_ok"] is False and par_mat["ok"] is False,
   "a work outside the verified material fails parity", par_mat)

ar2, en2, par2 = document.bilingual("التحصيل اللغوي", [intro, body], [en_intro, en_body], title="التحصيل اللغوي",
                                    material=SOURCES, overlap_fn=CLEAN)
ok(ar2.lang == "ar" and en2.lang == "en", "bilingual builds both documents", (ar2.lang, en2.lang))
ok([s["doi"] for s in ar2.sources] == [s["doi"] for s in en2.sources], "from the same works",
   ([s["doi"] for s in ar2.sources], [s["doi"] for s in en2.sources]))
ok(par2["ok"] is True, "and reports them as the same research", par2)

# ---------------------------------------------------------------- the manifest
m = doc_mixed.manifest()
ok(m["kind"] == "document" and m["deliverable"] is True, "the manifest names the document and its verdict", m["kind"])
ok(len(m["sections"]) == 3 and all("manifest" in s for s in m["sections"]),
   "every section carries its own manifest inside it", [s["heading"] for s in m["sections"]])
ok(m["originality"]["checked"] is True, "the originality result is part of the record", m["originality"])
ok([s["doi"] for s in m["sources"]] == ["10.1/a", "10.1/b"], "and the source list with DOIs", m["sources"])
import json
json.dumps(m, ensure_ascii=False)
ok(True, "the whole manifest is JSON-serialisable as it stands")

# ---------------------------------------------------------------- parity compares what is claimed
en_less = production.produce_section("Vocabulary retention", production.label("lit", "en"), SOURCES,
                                     Writer("Vocabulary retention rose in 3 schools (Hassan, 2020). " + EN2), lang="en")
en_less_doc = document.assemble("Vocabulary retention", [en_intro, en_less], lang="en", overlap_fn=CLEAN,
                                material=SOURCES)
par_less = document.parity_report(ar_doc, en_less_doc, material=SOURCES)
ok(par_less["same_citations"] is True, "the same works are cited in both languages", par_less["same_citations"])
ok(par_less["same_claims"] is False and par_less["ok"] is False,
   "a number claimed in Arabic and absent from English is a parity failure", par_less)
ok(any("different numbers" in r for r in par_less["reasons"]), "and the difference is named in numbers",
   par_less["reasons"])
ok(document.section_facts(body)["numbers"] == {45.0, 3.0, 250.0, 2020.0, 2019.0, 4.0},
   "a section's facts are the numbers it prints, citation years included", document.section_facts(body)["numbers"])

r_ar = results.produce_results_section("التحصيل اللغوي", [stats.t_test([5, 6, 7, 8, 9], [1, 2, 3, 4, 5])], SOURCES,
                                       Writer(""), lang="ar")
r_en = results.produce_results_section("Vocabulary retention", [stats.t_test([5, 6, 7, 8, 9], [1, 2, 3, 4, 5])],
                                       SOURCES, Writer(""), lang="en")
ok(document.section_facts(r_ar)["results"] == document.section_facts(r_en)["results"],
   "the same computation is the same result in both languages", document.section_facts(r_ar)["results"])
r_other = results.produce_results_section("Vocabulary retention", [stats.t_test([5, 6, 7, 8, 9], [2, 3, 4, 5, 6])],
                                          SOURCES, Writer(""), lang="en")
ok(document.section_facts(r_other)["results"] != document.section_facts(r_ar)["results"],
   "a different computation is a different result", document.section_facts(r_other)["results"])
doc_ar_r = document.assemble("التحصيل اللغوي", [r_ar], lang="ar", overlap_fn=CLEAN, material=SOURCES)
doc_en_r = document.assemble("Vocabulary retention", [r_other], lang="en", overlap_fn=CLEAN, material=SOURCES)
par_res = document.parity_report(doc_ar_r, doc_en_r, material=SOURCES)
ok(par_res["same_claims"] is False and any("different results" in r for r in par_res["reasons"]),
   "two languages reporting different statistics is a parity failure", par_res["reasons"])

# ---------------------------------------------------------------- the verdict is bound to the text it was given for
doc_edited = document.assemble("التحصيل اللغوي", [intro, body], lang="ar", overlap_fn=CLEAN, material=SOURCES)
ok(doc_edited.deliverable() is True and doc_edited.text_sha,
   "an assembled document carries the hash of the text it was checked on", doc_edited.text_sha)
doc_edited.text = doc_edited.text.replace("45%", "78%")
ok(doc_edited.deliverable() is False, "a document whose text was edited after the check is no longer deliverable",
   doc_edited.counts())
ok(doc_edited.manifest()["text_sha_ok"] is False, "and the manifest says the text no longer matches its verdict",
   doc_edited.manifest()["text_sha"])

# ---------------------------------------------------------------- the guard sees the whole document
calls = []
def boundary(text, abstracts):
    calls.append(text)
    return (0.2, 9, "shared run") if "\n\n" in text else (0.0, 0, "")
doc_b = document.assemble("التحصيل اللغوي", [intro, body], lang="ar", overlap_fn=boundary, material=SOURCES)
ok(len(calls) == 1, "the guard is called once, on the assembled document", len(calls))
ok(doc_b.originality["longest_run"] == 9 and doc_b.originality["clean"] is False,
   "a copied run that crosses a paragraph boundary is caught", doc_b.originality)
ok(doc_b.originality["sources_compared"] == 2 and doc_b.originality["sources_total"] == 2,
   "and the record says how much of the material was compared", doc_b.originality)

# ---------------------------------------------------------------- the material has to cover the document
doc_gap = document.assemble("التحصيل اللغوي", [intro, body], lang="ar", overlap_fn=CLEAN, material=[SOURCES[0]])
ok(doc_gap.material_gap == ["10.1/b"], "a source the verified material does not contain is named",
   doc_gap.material_gap)
ok(doc_gap.deliverable() is False, "and the document is not deliverable on that material", doc_gap.missing)


# ---------------------------------------------------------------- a number that cannot be read still counts
ok("1,2,3" in document._numbers_in("قال 1,2,3 من الطلاب."),
   "an unparsable number is kept as it stands rather than dropped from the comparison",
   document._numbers_in("قال 1,2,3 من الطلاب."))
ok(document._numbers_in("زاد 45% في 3 مدارس") == {45.0, 3.0}, "while readable numbers are compared as values",
   document._numbers_in("زاد 45% في 3 مدارس"))


print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
