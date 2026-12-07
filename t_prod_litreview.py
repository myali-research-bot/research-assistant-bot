# -*- coding: utf-8 -*-
"""academic/litreview.py: the studies side by side, and gaps that are computed from the pool or refused.

The gap statement is the easiest place in a research engine to invent something, so these checks are mostly about
it: a gap is asserted only when every study in the set had a readable abstract, an unreadable one turns the claim
into "unverified" with the study named, and every computed line is recomputed before it may be printed.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import bind, litreview, production

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

def src(i, surname, year, text, doi=None):
    return {"id": "S%d" % i, "doi": doi or ("10.1/s%d" % i), "title": "Study %d" % i, "authors": ["%s, X" % surname],
            "surname": surname, "year": year, "status": "verified", "text": text}

SURVEY = src(1, "Hassan", 2020, "A questionnaire was completed by 250 pupils in two districts of Cairo. "
                                "The survey found that 45% of pupils improved.")
SURVEY2 = src(2, "Okafor", 2019, "A cross-sectional survey of 120 students at a university in Lagos took part.")
TRIAL = src(3, "Salem", 2021, "A randomized controlled trial with 60 students compared two teaching methods.")
QUAL = src(4, "Fahmy", 2018, "Interviews with teachers were analysed thematically to describe classroom practice.")
UNREAD = src(5, "Zaki", 2017, "")
POOL = [SURVEY, SURVEY2, TRIAL, QUAL]
# the same records carry the abstract in the document's language beside the published one
SURVEY["text_ar"] = ("شارك 250 تلميذا في الدراسة المسحية في منطقتين بالقاهرة، ووجدت الدراسة أن 45% من التلاميذ "
                     "تحسنوا، وزاد التحصيل اللغوي بنسبة 45% في المدارس.")
SURVEY2["text_ar"] = "شارك 120 طالبا في دراسة مسحية في جامعة."

# ---------------------------------------------------------------- what one abstract evidences
ok(litreview.design_of(SURVEY["text"])["key"] == "survey", "a questionnaire is a survey design",
   litreview.design_of(SURVEY["text"]))
ok(litreview.design_of(TRIAL["text"])["key"] == "experiment", "a randomized trial is an experimental design",
   litreview.design_of(TRIAL["text"]))
ok(litreview.design_of(QUAL["text"])["key"] == "qualitative", "interviews are a qualitative design",
   litreview.design_of(QUAL["text"]))
ok(litreview.design_of("A systematic review of randomized trials.")["key"] == "meta",
   "a review of trials is counted as a review first", litreview.design_of("A systematic review of randomized trials."))
ok(litreview.design_of("دراسة استخدمت استبياناً على عينة من الطلاب")["key"] == "survey",
   "the Arabic word for a questionnaire is read too", litreview.design_of("دراسة استخدمت استبياناً"))
ok(litreview.design_of("Nothing here says how the study was done.") == {}, "no design word means no design, not a guess",
   litreview.design_of("Nothing here says how the study was done."))
ok([d["key"] for d in litreview.designs_in("A longitudinal survey.")] == ["longitudinal", "survey"],
   "every design the abstract evidences is kept, in priority order", litreview.designs_in("A longitudinal survey."))
ok(litreview.design_of(SURVEY["text"])["evidence"] in ("survey", "questionnaire"),
   "the design is carried by the word that evidences it", litreview.design_of(SURVEY["text"]))

# ---------------------------------------------------------------- the sample, as the abstract writes it
ok(litreview.sample_of(SURVEY["text"]) == {"n": 250, "phrase": "250 pupils"},
   "a sample is a number a participant word follows", litreview.sample_of(SURVEY["text"]))
ok(litreview.sample_of("The intervention covered 3 schools in 2020.") == {},
   "a site count is not a sample", litreview.sample_of("The intervention covered 3 schools in 2020."))
ok(litreview.sample_of("Scores rose by 45% for 30 pupils.") == {"n": 30, "phrase": "30 pupils"},
   "a percentage is not read as a sample, the count is", litreview.sample_of("Scores rose by 45% for 30 pupils."))
ok(litreview.sample_of("شارك 250 طالبا في الدراسة")["n"] == 250, "an Arabic sample is read",
   litreview.sample_of("شارك 250 طالبا في الدراسة"))
ok(litreview.sample_of(QUAL["text"]) == {}, "an abstract with no count reports no sample",
   litreview.sample_of(QUAL["text"]))

# ---------------------------------------------------------------- the table
rows, report = litreview.table(POOL)
ok([r["design"] for r in rows] == ["survey", "survey", "experiment", "qualitative"], "each row carries its design",
   [r["design"] for r in rows])
ok([r["sample"] for r in rows] == [250, 120, 60, 0], "and the sample it reports", [r["sample"] for r in rows])
ok(report["studies"] == 4 and report["with_design"] == 4 and report["with_sample"] == 3,
   "the report counts what could be read", report)
ok(report["missing_sample"] == ["S4"], "and names the study that reports no sample", report["missing_sample"])
rows_u, report_u = litreview.table([SURVEY, UNREAD])
ok(report_u["without_evidence"] == ["S5"], "a study with no abstract is named, not quietly treated as read",
   report_u)
ok(rows_u[1]["missing"] == ["design", "sample"], "and its row says what could not be read", rows_u[1]["missing"])

# ---------------------------------------------------------------- the comparison of approaches
comp = litreview.comparison(rows, "ar")
kinds = [l["kind"] for l in comp]
ok(kinds.count("design_shared") == 1 and kinds.count("design_single") == 2,
   "the shared design is compared, the single-use ones are marked as such", kinds)
shared = [l for l in comp if l["kind"] == "design_shared"][0]
ok(shared["ids"] == ["S1", "S2"] and "Hassan, 2020" in shared["text"] and "Okafor, 2019" in shared["text"],
   "a shared design names the studies that share it", shared)
ok("2" in shared["text"], "and how many they are", shared["text"])
ok(all(litreview.verify(l, rows, POOL) for l in comp), "every comparison line passes its own recomputation")
samples_line = [l for l in comp if l["kind"] == "samples"][0]
ok("250 pupils" in samples_line["text"], "the largest reported sample is named with its phrase", samples_line["text"])
ok(samples_line["check"]["count"] == 3 and samples_line["check"]["studies"] == 4,
   "and the count behind it is in the check", samples_line["check"])

# ---------------------------------------------------------------- the gaps, when the pool can support them
gaps = litreview.gaps(rows, POOL, "ar", sample_ceiling=300)
gk = [g["kind"] for g in gaps]
ok("designs_absent" in gk, "the designs no study used are stated", gk)
ok(all(g["kind"] != "gap_unverified" for g in gaps),
   "with every abstract readable, the absence is asserted rather than hedged", gk)
absent = [g for g in gaps if g["kind"] == "designs_absent"][0]
ok("تصميم طولي" in absent["text"], "the missing design is named in Arabic", absent["text"])
ok(absent["check"]["designs"] == ["meta", "quasi", "longitudinal", "case"], "and listed in the check that produced it",
   absent["check"])
ok("مفيش دراسة في المجموعة دي" in absent["text"], "the wording claims the set, not the literature", absent["text"])
ok(all(g["ids"] for g in gaps), "every gap line names the studies it was computed over", [g["ids"] for g in gaps])
ok(all(litreview.verify(g, rows, POOL) for g in gaps), "every gap line passes its own recomputation")
pops = [g for g in gaps if g["kind"] == "populations_absent"]
ok(pops and "المرضى" in pops[0]["text"], "a population no study covers is stated", pops)
ok(not any("جامعة" in g["text"] and g["kind"] == "populations_absent" for g in gaps),
   "a population the pool does cover is not called a gap", [g["text"] for g in gaps])

# ---------------------------------------------------------------- a gap the pool cannot support
rows_u, _r = litreview.table([SURVEY, SURVEY2, UNREAD])
gaps_u = litreview.gaps(rows_u, [SURVEY, SURVEY2, UNREAD], "ar")
ok(gaps_u and all(g["kind"] == "gap_unverified" for g in gaps_u),
   "with a study the engine could not read, no absence is asserted at all", [g["kind"] for g in gaps_u])
ok(all("S5" in g["text"] for g in gaps_u), "the study that made the gap unverifiable is named in the line",
   [g["text"] for g in gaps_u])
ok(all("مش قادرين نتأكد" in g["text"] for g in gaps_u), "and the line says the gap is unverified", gaps_u[0]["text"])
ok(all(litreview.verify(g, rows_u, [SURVEY, SURVEY2, UNREAD]) for g in gaps_u),
   "an unverified-gap line is itself recomputable")

# ---------------------------------------------------------------- a gap that stops being true is dropped
more = POOL + [src(6, "Adel", 2022, "A longitudinal study followed 40 students for two years.")]
rows6, _r6 = litreview.table(more)
gaps6 = litreview.gaps(rows6, more, "ar", sample_ceiling=300)
ok(not any(g["kind"] == "designs_absent" and "longitudinal" in g["check"]["designs"] for g in gaps6),
   "once a longitudinal study is in the set, it is no longer listed as missing",
   [g["check"] for g in gaps6])
ok(not litreview.verify(absent, rows6, more), "the old line no longer verifies against the new table")

# ---------------------------------------------------------------- the whole review
GOOD = ("زاد التحصيل اللغوي بنسبة 45% في المدارس (Hassan, 2020). "
        "شارك 120 طالبا في دراسة مسحية (Okafor, 2019).")


class Writer:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0
    def __call__(self, prompt, system=None):
        self.calls += 1
        return self.answers.pop(0) if len(self.answers) > 1 else (self.answers[0] if self.answers else "")


w = Writer(GOOD)
lr = litreview.review("التحصيل اللغوي", POOL, "ar", writer=w)
ok(lr.narrative is not None and lr.narrative.deliverable(), "the narrative passed the binder",
   lr.narrative.counts if lr.narrative else None)
ok(lr.comparison and lr.gaps, "the comparison and the gaps are in the review", (len(lr.comparison), len(lr.gaps)))
ok(lr.text.startswith("زاد التحصيل"), "the review opens with what the studies said", lr.text[:80])
ok("Hassan, 2020" in lr.text and "مفيش دراسة" in lr.text,
   "then the comparison, then the gaps", lr.text[-200:])
ok(lr.deliverable() is True, "a review with a clean narrative, a comparison and supportable gaps is deliverable",
   (lr.counts(), lr.missing, lr.stale))
c = lr.counts()
ok(c["studies"] == 4 and c["narrative_supported"] == 2 and c["stale_lines"] == 0, "the counts say what it rests on", c)
m = lr.manifest()
ok(m["rows"][0]["design"] == "survey" and m["rows"][0]["sample"] == 250, "the manifest carries the table", m["rows"][0])
ok(m["narrative"]["engine"] == production.VERSION, "and the narrative's own manifest", m["narrative"]["engine"])
ok(m["gaps"] and m["gaps"][0]["ids"], "and which studies each gap was computed over", m["gaps"][0])

# ---------------------------------------------------------------- a narrative that invents a source blocks the review
BAD = "زاد التحصيل 45% في المدارس (Hassan, 2020). وأكدت دراسة أخرى النتيجة (Zaki, 2018)."
lr_bad = litreview.review("التحصيل اللغوي", POOL, "ar", writer=Writer(BAD))
ok(lr_bad.narrative.deliverable() is False, "the invented citation is refused in the narrative",
   lr_bad.narrative.counts)
ok(lr_bad.deliverable() is False, "so the review is not deliverable", lr_bad.counts())
ok("Zaki" not in lr_bad.text, "and the invented citation is not in the review text", lr_bad.text)

# ---------------------------------------------------------------- a pool too thin for a comparison
lr_one = litreview.review("التحصيل اللغوي", [SURVEY], "ar", writer=Writer(GOOD))
ok(lr_one.deliverable() is False, "one study cannot be compared with itself", lr_one.counts())
ok(any("two verified studies" in m for m in lr_one.missing), "and the review says what it is missing", lr_one.missing)
lr_none = litreview.review("التحصيل اللغوي", [], "ar", writer=Writer(GOOD))
ok(lr_none.deliverable() is False and lr_none.text == "", "no pool, no review", lr_none.counts())

# ---------------------------------------------------------------- a stored review re-checked
lr2 = litreview.review("التحصيل اللغوي", POOL, "ar", writer=Writer(GOOD))
old_gap = [g for g in lr2.gaps if g["kind"] == "designs_absent"][0]
litreview.revalidate(lr2, more)
ok(old_gap["text"] not in lr2.text, "a gap a new study filled does not reach the page again", lr2.text[-200:])
ok(lr2.stale and old_gap["text"] in lr2.stale, "it is reported as stale instead of printed", lr2.stale)
ok(lr2.deliverable() is False, "and the review must be rebuilt before it is printed", lr2.counts())

# ---------------------------------------------------------------- English
gaps_en = litreview.gaps(rows, POOL, "en", sample_ceiling=300)
ok(all(g["text"].startswith(("No study in this set", "Every study in this set")) for g in gaps_en),
   "the English gap lines say the same thing in English", [g["text"] for g in gaps_en])
comp_en = litreview.comparison(rows, "en")
ok(any("was used in 2 of the studies" in l["text"] for l in comp_en), "and so do the comparison lines",
   [l["text"] for l in comp_en])
lr_en = litreview.review("Vocabulary retention", POOL, "en", writer=Writer(
    "The survey found that 45% of pupils improved (Hassan, 2020). "
    "A cross-sectional survey of 120 students took part (Okafor, 2019)."))
ok(lr_en.deliverable() is True, "the English review is deliverable too", (lr_en.counts(), lr_en.missing))
ok("Literature Review" == lr_en.narrative.heading, "with the English heading", lr_en.narrative.heading)

# ---------------------------------------------------------------- the sample, written two ways
ok(litreview.sample_of("The study covered 1,200 students in two districts.") == {"n": 1200, "phrase": "1,200 students"},
   "a thousands separator is read: 1,200 students is twelve hundred", litreview.sample_of("The study covered 1,200 students in two districts."))
ok(litreview.sample_of("Participants (N = 250) completed the survey.")["n"] == 250,
   "a labelled count is a sample even when no participant word follows it",
   litreview.sample_of("Participants (N = 250) completed the survey."))
ok(litreview.sample_of("N = 250.")["n"] == 250, "N = 250 on its own is a sample",
   litreview.sample_of("N = 250."))
ok(litreview.sample_of("The sample size was 1,200 students.")["n"] == 1200,
   "and so is a sample size stated in words", litreview.sample_of("The sample size was 1,200 students."))
ok(litreview.sample_of("\u062d\u062c\u0645 \u0627\u0644\u0639\u064a\u0646\u0629 300 \u0637\u0627\u0644\u0628")["n"] == 300,
   "the Arabic label for a sample size is read",
   litreview.sample_of("\u062d\u062c\u0645 \u0627\u0644\u0639\u064a\u0646\u0629 300 \u0637\u0627\u0644\u0628"))
ok(litreview.sample_of("N = 45% of pupils improved.") == {}, "a labelled percentage is still not a sample",
   litreview.sample_of("N = 45% of pupils improved."))
ok(litreview.sample_of("The sample was collected in 2020.") == {}, "and a year is not a sample",
   litreview.sample_of("The sample was collected in 2020."))
rows_1200, rep_1200 = litreview.table([src(7, "Adel", 2022, "The study covered 1,200 students in two districts."),
                                       src(8, "Mansour", 2021, "Participants (N = 250) completed the survey.")])
ok(rep_1200["with_sample"] == 2 and rep_1200["missing_sample"] == [],
   "both shapes of a reported sample reach the table", rep_1200)

# ---------------------------------------------------------------- a design the engine could not read is not a gap
NODESIGN = src(9, "Rashad", 2022, "A total of 180 pupils took part in the study.")
rows_nd, rep_nd = litreview.table([SURVEY, SURVEY2, NODESIGN])
gaps_nd = litreview.gaps(rows_nd, [SURVEY, SURVEY2, NODESIGN], "ar")
design_gap = [g for g in gaps_nd if g["check"].get("designs")][0]
ok(design_gap["kind"] == "gap_unverified",
   "a readable abstract that names no design leaves the gap unverified, not asserted", design_gap)
ok("S9" in design_gap["text"], "and the study the engine could not read is named in the line", design_gap["text"])
ok("مش قادرين نتأكد" in design_gap["text"], "in the unverified form", design_gap["text"])
ok(litreview.verify(design_gap, rows_nd, [SURVEY, SURVEY2, NODESIGN]),
   "the unverified line is recomputable against its own table")
readable = src(9, "Rashad", 2022, "A survey of 180 pupils took part in the study.")
rows_nd2, _ = litreview.table([SURVEY, SURVEY2, readable])
ok(not litreview.verify(design_gap, rows_nd2, [SURVEY, SURVEY2, readable]),
   "once that study's design can be read, the unverified line no longer holds")

# ---------------------------------------------------------------- a sample ceiling over a partly read set
NOSAMPLE = src(10, "Kamal", 2020, "Interviews with teachers were analysed thematically.")
rows_ns, _ = litreview.table([SURVEY, SURVEY2, NOSAMPLE])
gaps_ns = litreview.gaps(rows_ns, [SURVEY, SURVEY2, NOSAMPLE], "ar", sample_ceiling=300)
ceil = [g for g in gaps_ns if g["kind"].startswith("sample_ceiling")]
ok(ceil and ceil[0]["kind"] == "sample_ceiling_unverified",
   "a study whose sample was not reported leaves the ceiling unverified", [g["kind"] for g in gaps_ns])
ok("S10" in ceil[0]["text"], "and that study is named", ceil[0]["text"])
ok(litreview.verify(ceil[0], rows_ns, [SURVEY, SURVEY2, NOSAMPLE]), "which is recomputable")
sampled = src(10, "Kamal", 2020, "Interviews with 30 teachers were analysed thematically.")
rows_ns2, _ = litreview.table([SURVEY, SURVEY2, sampled])
ok(not litreview.verify(ceil[0], rows_ns2, [SURVEY, SURVEY2, sampled]),
   "and stops holding once every study reports a sample")


# ---------------------------------------------------------------- a site is not a sample
ok(litreview.sample_of("A sample of 3 schools took part.") == {},
   "a sample of three schools is a site count, not a sample", litreview.sample_of("A sample of 3 schools took part."))
ok(litreview.sample_of("\u062d\u062c\u0645 \u0627\u0644\u0639\u064a\u0646\u0629 3 \u0645\u062f\u0631\u0633\u0629.") == {},
   "and an Arabic school is not one either, though its name begins with the word for a teacher",
   litreview.sample_of("\u062d\u062c\u0645 \u0627\u0644\u0639\u064a\u0646\u0629 3 \u0645\u062f\u0631\u0633\u0629."))
ar_label = litreview.sample_of("\u062d\u062c\u0645 \u0627\u0644\u0639\u064a\u0646\u0629 300 \u0637\u0627\u0644\u0628.")
ok(ar_label.get("n") == 300,
   "the Arabic labelled form reads as a sample, in the spelling the text is normalised to", ar_label)
ok(litreview.sample_of("\u062d\u062c\u0645 \u0627\u0644\u0639\u064a\u0646\u0629 300.").get("n") == 300,
   "and it is the label that reads it, with no participant word after the number",
   litreview.sample_of("\u062d\u062c\u0645 \u0627\u0644\u0639\u064a\u0646\u0629 300."))
ok(litreview.sample_of("Sample 2 included 40 students.") == {"n": 40, "phrase": "40 students"},
   "a numbered sample is not its size; the count of people is",
   litreview.sample_of("Sample 2 included 40 students."))
ok(litreview.sample_of("The sample size was 1,200 students.")["n"] == 1200,
   "and a real sample size still reads", litreview.sample_of("The sample size was 1,200 students."))
site_pool = [src(11, "Hassan", 2020, "A questionnaire survey: a sample of 3 schools took part."),
             src(12, "Okafor", 2019, "A cross-sectional survey of 120 students at a university took part.")]
rows_site, rep_site = litreview.table(site_pool)
ok(rep_site["missing_sample"] == ["S11"], "a study whose sample is a site count reports no sample", rep_site)
gaps_site = litreview.gaps(rows_site, site_pool, "ar", sample_ceiling=100)
ok(not any(g["kind"] == "sample_ceiling" and g["check"].get("ceiling") == 3 for g in gaps_site),
   "so no ceiling is computed from three schools", [g["check"] for g in gaps_site])

# ---------------------------------------------------------------- a population gap from a set read only partly
NODESIGN2 = src(13, "Rashad", 2022, "A total of 180 pupils took part in the study.")
pop_pool = [SURVEY, SURVEY2, NODESIGN2]
rows_pop, _rp = litreview.table(pop_pool)
gaps_pop = litreview.gaps(rows_pop, pop_pool, "ar")
pop_gap = [g for g in gaps_pop if g["check"].get("populations")][0]
ok(pop_gap["kind"] == "gap_unverified",
   "a population gap from a set the engine could not classify is unverified, not asserted", pop_gap)
ok("S13" in pop_gap["text"], "and the study it could not read is named", pop_gap["text"])
ok(litreview.verify(pop_gap, rows_pop, pop_pool), "and the unverified line is recomputable")
readable2 = src(13, "Rashad", 2022, "A survey of 180 pupils took part in the study.")
rows_pop2, _ = litreview.table([SURVEY, SURVEY2, readable2])
ok(not litreview.verify(pop_gap, rows_pop2, [SURVEY, SURVEY2, readable2]),
   "once that study can be classified, the unverified line no longer holds")
gaps_pop2 = litreview.gaps(rows_pop2, [SURVEY, SURVEY2, readable2], "ar")
pop2 = [g for g in gaps_pop2 if g["check"].get("populations")]
ok(all(g["kind"] == "populations_absent" for g in pop2),
   "and with every study readable the absence is asserted again", [g["kind"] for g in pop2])


print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
