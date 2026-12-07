# -*- coding: utf-8 -*-
"""The claim rules run on every section, not only on the results narrative.

Word coverage says a sentence is built out of the cited abstract's words. That is necessary and it is not proof of
meaning: the abstract can contain every word and still say the opposite. So a cited sentence now also has to have its
claim words evidenced by the abstract, name the group the abstract names, and keep the abstract's polarity, in Arabic,
English and across the two. These checks are the same ones the results section uses, run by one function, so a sentence
cannot pass one gate and fail the other.

Every sentence here is one that reached a page in an earlier round, or one the same hole would let through.
"""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import bind, claims, compose, document, litreview, production, stats

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:400]) if x and not c else ""))
    if not c: FAIL.append(n)


def src(i, surname, year, text):
    return {"id": "S%d" % i, "doi": "10.1/r5-%d" % i, "title": "Study %d" % i, "authors": ["%s, X" % surname],
            "surname": surname, "year": year, "status": "verified", "text": text}

NODIR = src(1, "Hassan", 2020, "The study measured vocabulary scores in 3 schools over four weeks.")
DIR = src(2, "Hassan", 2020, "The study measured vocabulary scores in 3 schools. Scores increased after the "
                              "intervention over four weeks.")
NODIR_AR = src(3, "Hassan", 2020, "\u0642\u0627\u0633\u062a \u0627\u0644\u062f\u0631\u0627\u0633\u0629 \u062f\u0631\u062c\u0627\u062a \u0627\u0644\u0645\u0641\u0631\u062f\u0627\u062a \u0641\u064a 3 \u0645\u062f\u0627\u0631\u0633 \u0639\u0644\u0649 \u0645\u062f\u0649 \u0623\u0631\u0628\u0639\u0629 \u0623\u0633\u0627\u0628\u064a\u0639.")
DIR_AR = src(4, "Hassan", 2020, "\u0632\u0627\u062f \u0627\u0644\u062a\u062d\u0635\u064a\u0644 \u0627\u0644\u0644\u063a\u0648\u064a \u0628\u0646\u0633\u0628\u0629 45% \u0641\u064a 3 \u0645\u062f\u0627\u0631\u0633 \u0628\u0639\u062f \u0627\u0644\u062a\u062f\u062e\u0644.")
RETENTION = src(5, "Hassan", 2020, "The intervention raised vocabulary retention by 45% after four weeks in 3 schools.")
GROUPS = src(6, "Okafor", 2019, "The experimental group scored higher than the control group (p = 0.01).")
SIG = src(7, "Salem", 2021, "The difference between the groups was significant (p = 0.01).")
QUIET = src(8, "Haddad", 2022, "There was no significant difference between the two groups.")
BARE = src(9, "Fahmy", 2018, "Interviews with teachers described classroom practice in two districts.")


class Writer:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0
    def __call__(self, prompt, system=None):
        self.calls += 1
        return self.answers.pop(0) if len(self.answers) > 1 else (self.answers[0] if self.answers else "")


# ================================================================ 1. the case that named the gap, in a literature review
sec = production.produce_section("Vocabulary", "Literature review", [NODIR],
                                 Writer("Scores increased (Hassan, 2020)."), lang="en", key="lit")
ok("Scores increased" not in sec.text, "a direction the cited abstract never states does not reach the literature review",
   sec.text[:300])
ok(any(("direction" in str(d.get("why") or d.get("reason") or "").lower())
       or ("does not make" in str(d.get("why") or d.get("reason") or "")) for d in sec.blocked),
   "and it is dropped with the direction named as the reason", [d.get("why") or d.get("reason") for d in sec.blocked])
ok(sec.deliverable() is False, "and the section does not pass itself off as clean after a refusal", sec.counts)

sec_ok = production.produce_section("Vocabulary", "Literature review", [DIR],
                                    Writer("Scores increased (Hassan, 2020)."), lang="en", key="lit")
ok("Scores increased" in sec_ok.text, "the same sentence against an abstract that says it was kept",
   (sec_ok.text[:200], sec_ok.blocked))

# ================================================================ 2. Arabic, English, mixed
ok(bind.bind_sentence("\u0627\u0631\u062a\u0641\u0639\u062a \u0627\u0644\u062f\u0631\u062c\u0627\u062a (Hassan, 2020).", [NODIR_AR])["status"] == bind.UNSUPPORTED,
   "an Arabic direction claim the Arabic abstract does not make is refused",
   bind.bind_sentence("\u0627\u0631\u062a\u0641\u0639\u062a \u0627\u0644\u062f\u0631\u062c\u0627\u062a (Hassan, 2020).", [NODIR_AR]))
ok(bind.bind_sentence("\u0627\u0631\u062a\u0641\u0639 \u0627\u0644\u062a\u062d\u0635\u064a\u0644 \u0627\u0644\u0644\u063a\u0648\u064a \u0628\u0646\u0633\u0628\u0629 45% \u0641\u064a 3 \u0645\u062f\u0627\u0631\u0633 (Hassan, 2020).", [DIR_AR])["status"] == bind.SUPPORTED,
   "and an Arabic sentence the Arabic abstract does say is kept",
   bind.bind_sentence("\u0627\u0631\u062a\u0641\u0639 \u0627\u0644\u062a\u062d\u0635\u064a\u0644 \u0627\u0644\u0644\u063a\u0648\u064a \u0628\u0646\u0633\u0628\u0629 45% \u0641\u064a 3 \u0645\u062f\u0627\u0631\u0633 (Hassan, 2020).", [DIR_AR]))
ok(bind.bind_sentence("\u0627\u0644\u062f\u0631\u062c\u0627\u062a increased (Hassan, 2020).", [NODIR], lang="en")["status"] == bind.UNSUPPORTED,
   "a mixed sentence is judged on the same rule, not skipped because it has two scripts",
   bind.bind_sentence("\u0627\u0644\u062f\u0631\u062c\u0627\u062a increased (Hassan, 2020).", [NODIR], lang="en"))
ok(bind.bind_sentence("Scores \u0627\u0631\u062a\u0641\u0639\u062a (Hassan, 2020).", [NODIR_AR])["status"] == bind.UNSUPPORTED,
   "and the same the other way round", bind.bind_sentence("Scores \u0627\u0631\u062a\u0641\u0639\u062a (Hassan, 2020).", [NODIR_AR]))
ok(bind.bind_sentence("Scores increased (Hassan, 2020).", [NODIR_AR])["status"] == bind.UNSUPPORTED,
   "an English direction claim against an Arabic abstract with no direction is refused",
   bind.bind_sentence("Scores increased (Hassan, 2020).", [NODIR_AR]))

# ================================================================ 3. a significance claim needs the abstract to make it
r = bind.bind_sentence("The difference was significant (Fahmy, 2018).", [BARE], lang="en")
ok(r["status"] == bind.UNSUPPORTED and any(f.startswith("unevidenced") for f in r["flags"]),
   "a significance claim the cited abstract does not make is refused in any section", r)
ok(bind.bind_sentence("The difference was significant (Salem, 2021).", [SIG], lang="en")["status"] == bind.SUPPORTED,
   "and kept when the abstract reports it",
   bind.bind_sentence("The difference was significant (Salem, 2021).", [SIG], lang="en"))

# ================================================================ 4. the group the sentence names is the abstract's group
r = bind.bind_sentence("Okafor (2019) found that the control group scored higher.", [GROUPS], lang="en")
ok(r["status"] == bind.UNSUPPORTED, "the group that scored higher is the abstract's group, not the sentence's", r)
ok(any(f.startswith("unevidenced") or f.startswith("contradicted") for f in r["flags"]),
   "and the record says which claim failed", r["flags"])
ok(bind.bind_sentence("Okafor (2019) found that the experimental group scored higher.", [GROUPS],
                      lang="en")["status"] == bind.SUPPORTED,
   "the same sentence naming the group the abstract names is kept",
   bind.bind_sentence("Okafor (2019) found that the experimental group scored higher.", [GROUPS], lang="en"))

# ================================================================ 5. polarity: a denial of what the abstract says
r = bind.bind_sentence("There was no significant difference between the groups (Salem, 2021).", [SIG], lang="en")
ok(r["status"] == bind.UNSUPPORTED and any(f.startswith("denied") for f in r["flags"]),
   "a sentence that denies the claim the abstract makes is refused", r)
ok(bind.bind_sentence("There was no significant difference between the two groups (Haddad, 2022).", [QUIET],
                      lang="en")["status"] == bind.SUPPORTED,
   "the same denial against an abstract that reports no difference is honest and is kept",
   bind.bind_sentence("There was no significant difference between the two groups (Haddad, 2022).", [QUIET], lang="en"))

# ================================================================ 6. the honest synonyms, and the door they could open
for sentence in ("Hassan (2020) reported a 45% gain in 3 schools.",
                 "Hassan (2020) reported higher retention after four weeks in 3 schools.",
                 "Hassan (2020) reported that retention rose by 45% in 3 schools."):
    r = bind.bind_sentence(sentence, [RETENTION], lang="en")
    ok(r["status"] == bind.SUPPORTED, "an honest synonym of the abstract's own word is not refused: %s" % sentence[:46], r)
for sentence in ("Hassan (2020) reported a 45% loss in 3 schools.",
                 "Hassan (2020) reported a 45% decline in 3 schools.",
                 "Hassan (2020) reported lower retention after four weeks in 3 schools."):
    r = bind.bind_sentence(sentence, [RETENTION], lang="en")
    ok(r["status"] == bind.UNSUPPORTED, "a synonym from the other direction is still refused: %s" % sentence[:44], r)
ok(bind.bind_sentence("\u0627\u0646\u062e\u0641\u0636 \u0627\u0644\u062a\u062d\u0635\u064a\u0644 \u0627\u0644\u0644\u063a\u0648\u064a \u0628\u0646\u0633\u0628\u0629 45% \u0641\u064a 3 \u0645\u062f\u0627\u0631\u0633 (Hassan, 2020).", [DIR_AR])["status"] == bind.UNSUPPORTED,
   "and the Arabic word for a fall against an abstract that reports a rise is refused",
   bind.bind_sentence("\u0627\u0646\u062e\u0641\u0636 \u0627\u0644\u062a\u062d\u0635\u064a\u0644 \u0627\u0644\u0644\u063a\u0648\u064a \u0628\u0646\u0633\u0628\u0629 45% \u0641\u064a 3 \u0645\u062f\u0627\u0631\u0633 (Hassan, 2020).", [DIR_AR]))

# ================================================================ 7. the checks built in the earlier rounds are still here
ok(bind.bind_sentence("Hassan (2020) reported a 55% gain in 3 schools.", [RETENTION], lang="en")["status"]
   == bind.UNSUPPORTED, "a number the abstract does not report is still refused")
ok(bind.bind_sentence("Hassan (2020) studied 3 schools over four weeks.", [RETENTION], lang="en",
                      engine_numbers={3.0})["status"] == bind.SUPPORTED,
   "a true number that happens to equal a computed value is still not thrown out",
   bind.bind_sentence("Hassan (2020) studied 3 schools over four weeks.", [RETENTION], lang="en", engine_numbers={3.0}))
for sentence, why in (("Hassan (2020) echoes the present study.", "a stranger word"),
                      ("Hassan (2020) mirrors the present study.", "another stranger word"),
                      ("Hassan (2020) reported identical results.", "identical"),
                      ("Hassan (2020) tried to replicate the study.", "replicate"),
                      ("Hassan (2020) reported 45% of pupils in 3 schools in Cairo.", "a place the abstract never names")):
    r = bind.bind_sentence(sentence, [RETENTION], lang="en")
    ok(r["status"] == bind.UNSUPPORTED, "word coverage still refuses %s" % why, r)
ok(bind.bind_sentence("Hassan (2020) reported that retention rose 45% in 3 schools.", [RETENTION],
                      lang="en")["status"] == bind.SUPPORTED,
   "and the honest version of the same sentence is still kept")

# ================================================================ 8. one rule, both gates
CASES = [("Scores increased (Hassan, 2020).", [NODIR], "en"),
         ("\u0627\u0631\u062a\u0641\u0639\u062a \u0627\u0644\u062f\u0631\u062c\u0627\u062a (Hassan, 2020).", [NODIR_AR], "ar"),
         ("The difference was significant (Fahmy, 2018).", [BARE], "en"),
         ("Okafor (2019) found that the control group scored higher.", [GROUPS], "en"),
         ("Hassan (2020) reported a 45% loss in 3 schools.", [RETENTION], "en")]
for sentence, pool, lang in CASES:
    rec = bind.bind_sentence(sentence, pool, lang=lang)
    chk = stats.check_text(sentence, None, lang, sources=pool)
    ok(rec["status"] == bind.UNSUPPORTED and chk["ok"] is False,
       "the section binder and the results gate refuse the same sentence: %s" % sentence[:44],
       (rec["status"], chk["ok"], chk["reasons"]))

ok(bind.bind_text("Scores increased (Hassan, 2020). Scores fell in 3 schools (Hassan, 2020).", [NODIR], "en")
   ["counts"]["supported"] == 0,
   "a section made only of refusals supports nothing",
   bind.bind_text("Scores increased (Hassan, 2020). Scores fell in 3 schools (Hassan, 2020).", [NODIR], "en")["counts"])


# ================================================================ 9. the reviewer's round-five attacks, in Arabic
# free Arabic prose attributed to an English abstract: nothing in the engine can compare the two, so every one of these
# is refused rather than passed on the strength of a word list
ATTACKS_AR = ("وجد (Hassan, 2020) أن خسائر كبيرة حدثت.",
              "وجد (Hassan, 2020) أن الطلاب في شعبة أ تفوقوا على شعبة ب.",
              "وجد (Hassan, 2020) أن كل الطلاب تحسنوا.",
              "وتتفق النتيجة مع ما وجده (Hassan, 2020).",
              "وجد (Hassan, 2020) أن المجموعة الضابطة اتفوقت على التجريبية.",
              "وجد (Hassan, 2020) أن الفرق مش دال.")
for sentence in ATTACKS_AR:
    r = bind.bind_sentence(sentence, [RETENTION])
    ok(r["status"] == bind.UNSUPPORTED and any(f.startswith("cross_language") for f in r["flags"]),
       "Arabic prose attributed to an English abstract is refused: %s" % sentence[:46], r)
    ok(stats.check_text(sentence, None, "ar", sources=[RETENTION])["ok"] is False,
       "and the results gate refuses it too: %s" % sentence[:40])

# the same sentences against the record's Arabic abstract are judged on their words, and the fabrications still fail
RETENTION_AR = src(11, "Hassan", 2020, "زاد التدخل التحصيل اللغوي بنسبة 45% بعد أربعة أسابيع في 3 مدارس.")
for sentence in ATTACKS_AR:
    ok(bind.bind_sentence(sentence, [RETENTION_AR])["status"] == bind.UNSUPPORTED,
       "and against an Arabic abstract the fabrication is refused on its content: %s" % sentence[:44],
       bind.bind_sentence(sentence, [RETENTION_AR]))
ok(bind.bind_sentence("زاد التحصيل اللغوي بنسبة 45% في 3 مدارس (Hassan, 2020).", [RETENTION_AR])["status"]
   == bind.SUPPORTED, "while the honest Arabic sentence against the Arabic abstract is kept",
   bind.bind_sentence("زاد التحصيل اللغوي بنسبة 45% في 3 مدارس (Hassan, 2020).", [RETENTION_AR]))

# end to end: the section does not print the fabrication, and says why
sec_ar = production.produce_section("التحصيل", "مراجعة الأدبيات", [RETENTION],
                                    Writer("وجد (Hassan, 2020) أن خسائر كبيرة حدثت."), lang="ar", key="lit")
ok("خسائر" not in sec_ar.text, "the fabricated Arabic sentence does not reach the page", sec_ar.text[:200])
ok(any("بلغة تانية" in str(d.get("why") or "") for d in sec_ar.blocked),
   "and the record says the sentence and the abstract are in different languages",
   [d.get("why") for d in sec_ar.blocked])

# ================================================================ 10. the group a study labels instead of names
LABELLED = src(12, "Okafor", 2019, "Group 2 scored higher than Group 1 (p = 0.01).")
ok(bind.bind_sentence("Okafor (2019) found that Group 1 scored higher than Group 2.", [LABELLED],
                      lang="en")["status"] == bind.UNSUPPORTED,
   "two labelled groups ranked the other way round are refused",
   bind.bind_sentence("Okafor (2019) found that Group 1 scored higher than Group 2.", [LABELLED], lang="en"))
ok(bind.bind_sentence("Okafor (2019) found that Group 2 scored higher than Group 1.", [LABELLED],
                      lang="en")["status"] == bind.SUPPORTED,
   "and the ranking the abstract reports is kept")
CLASSES = src(13, "Salem", 2021, "Class B did better than Class A on the post-test.")
ok(bind.bind_sentence("Salem (2021) found that Class A did better than Class B.", [CLASSES],
                      lang="en")["status"] == bind.UNSUPPORTED, "the same for class letters",
   bind.bind_sentence("Salem (2021) found that Class A did better than Class B.", [CLASSES], lang="en"))
SHAAAB = src(14, "Hassan", 2020, "شعبة ب تفوقت على شعبة أ في الاختبار البعدي.")
ok(bind.bind_sentence("وجد (Hassan, 2020) أن شعبة أ تفوقت على شعبة ب.", [SHAAAB])["status"] == bind.UNSUPPORTED,
   "and for the Arabic words a student writes for a class",
   bind.bind_sentence("وجد (Hassan, 2020) أن شعبة أ تفوقت على شعبة ب.", [SHAAAB]))
GROUPS_AR2 = src(15, "Hassan", 2020, "المجموعة الثانية أعلى من المجموعة الأولى.")
ok(bind.bind_sentence("وجد (Hassan, 2020) أن المجموعة الأولى أعلى من المجموعة الثانية.", [GROUPS_AR2])["status"]
   == bind.UNSUPPORTED, "and for two numbered groups in Arabic",
   bind.bind_sentence("وجد (Hassan, 2020) أن المجموعة الأولى أعلى من المجموعة الثانية.", [GROUPS_AR2]))
ok(bind.bind_sentence("وجد (Hassan, 2020) أن المجموعة الثانية أعلى من المجموعة الأولى.", [GROUPS_AR2])["status"]
   == bind.SUPPORTED, "while the ranking the Arabic abstract reports is kept")

# ================================================================ 11. a number and the thing it counts
ok(bind.bind_sentence("Hassan (2020) raised retention by 3% after 45 weeks in four schools.", [RETENTION],
                      lang="en")["status"] == bind.UNSUPPORTED,
   "the abstract's numbers moved onto the wrong quantities are refused",
   bind.bind_sentence("Hassan (2020) raised retention by 3% after 45 weeks in four schools.", [RETENTION], lang="en"))
ok(bind.bind_sentence("Hassan (2020) reported a 45% gain after four weeks in 3 schools.", [RETENTION],
                      lang="en")["status"] == bind.SUPPORTED,
   "and the same numbers on the quantities the abstract gives them are kept")
ok(bind.bind_sentence("Hassan (2020) raised retention by 45% after 3 weeks in four schools.", [RETENTION],
                      lang="en")["status"] == bind.UNSUPPORTED,
   "a swap between two of the abstract's own numbers is refused too",
   bind.bind_sentence("Hassan (2020) raised retention by 45% after 3 weeks in four schools.", [RETENTION], lang="en"))

# ================================================================ 12. a citation with nothing of its own behind it
ok(bind.bind_sentence("Hassan (2020) found this too.", [RETENTION], lang="en")["status"] == bind.UNSUPPORTED,
   "a citation carrying no content word of its own is refused",
   bind.bind_sentence("Hassan (2020) found this too.", [RETENTION], lang="en"))
ok(bind.bind_sentence("Hassan (2020) found the same.", [RETENTION], lang="en")["status"] == bind.UNSUPPORTED,
   "and so is the same sentence in other words")

# ================================================================ 13. the verbs that carry a citation are not strangers
for verb in ("investigated", "evaluated", "tested", "compared", "observed", "noted", "concluded", "suggested",
             "demonstrated", "assessed", "explored", "measured", "tracked", "surveyed", "interviewed"):
    r = bind.bind_sentence("Hassan (2020) %s retention in 3 schools." % verb, [RETENTION], lang="en")
    ok(r["status"] == bind.SUPPORTED, "'%s' carries the citation and is not a stranger word" % verb, r)


# ================================================================ 14. what the engine says itself, from fields it read
SEC_AR = production.produce_section("Vocabulary", "Literature review", [RETENTION],
                                    Writer("زاد التحصيل اللغوي بنسبة 45% في 3 مدارس (Hassan, 2020)."), lang="ar",
                                    key="lit", compose_missing=True)
ok("زاد التحصيل اللغوي" not in SEC_AR.text, "the writer's sentence in the other language is still refused",
   SEC_AR.text[:200])
ok(bool(SEC_AR.composed) and "45%" in SEC_AR.text and "3 مدارس" in SEC_AR.text,
   "and the engine prints what it read from the abstract, with the numbers the abstract gives", SEC_AR.text[:200])
ok(SEC_AR.counts.get("engine_composed") == 1, "the section counts the sentence as the engine's own", SEC_AR.counts)
ok(SEC_AR.deliverable() is True, "so the section stands on verified content", (SEC_AR.counts, SEC_AR.text[:120]))
plain = production.produce_section("Vocabulary", "Literature review", [RETENTION],
                                   Writer("زاد التحصيل اللغوي بنسبة 45% في 3 مدارس (Hassan, 2020)."), lang="ar",
                                   key="lit")
ok(plain.text.strip() == "" and plain.composed == [],
   "without that option the section prints nothing rather than the unverified prose", plain.text[:120])

rec = compose.build(RETENTION, "ar")
ok(compose.verify(rec, RETENTION) is True, "the composed sentence re-checks against the abstract's fields", rec)
tampered = dict(rec, fields=dict(rec["fields"], sample=999))
ok(compose.verify(tampered, RETENTION) is True,
   "the check reads the sentence against the abstract, not the record's own extractor")
ok(compose.verify(dict(rec, text=rec["text"].replace("45%", "95%")), RETENTION) is False,
   "and so does a number changed in the sentence itself")
NO_DIR = src(16, "Fahmy", 2018, "Interviews with 12 teachers described classroom practice.")
rec_nd = compose.build(NO_DIR, "ar")
ok("اتجاه" not in rec_nd["text"], "a source with no direction in its abstract gets no direction in the sentence",
   rec_nd["text"])
EMPTY = src(17, "Zaki", 2017, "")
ok(compose.build(EMPTY, "ar")["text"] == "", "and a source with no abstract gets no sentence at all")
ok(compose.build(NO_DIR, "en")["text"].startswith("From Fahmy"), "the same in English", compose.build(NO_DIR, "en"))
# the engine composes no direction and no significance at all: a claim it cannot establish from the abstract's own text
# is left out of the sentence, not filled with a default
ok("دلالة" not in rec_nd["text"] and "دلالة" not in compose.build(SIG, "ar")["text"],
   "the composed sentence carries no significance claim, even for a source that reports one")
for text in ("The difference failed to reach significance between the groups.",
             "The effect was non-significant.", "Significance was not found in any comparison.",
             "The program lacked statistical significance.",
             "No significant difference was found overall, but a significant difference emerged for girls.",
             "The intervention failed to improve scores.",
             "Teachers expected scores to increase, but they stayed flat.",
             "We hypothesised that retention would be higher; it was not."):
    made = compose.build(src(20, "Salem", 2021, text), "ar")
    ok("دلالة" not in made["text"] and "اتجاه" not in made["text"],
       "no significance and no direction from this abstract: %s" % text[:44], made["text"])
THOUSAND = compose.build(src(21, "Salem", 2021, "A sample of 1,200 pupils took part."), "en")["text"]
ok("1200" in THOUSAND and "200" not in THOUSAND.replace("1200", ""),
   "a number with a thousands separator stays one number", THOUSAND)


# ================================================================ 15. the sixth review: numbers, units, groups
for text, value in (("A sample of 1,200 pupils took part.", 1200.0), ("4,500 students enrolled.", 4500.0),
                    ("r = 0.3 in the whole sample.", 0.3), ("The mean was 12.5 points.", 12.5),
                    ("The interval ran from 0.2 to 0.6.", 0.6)):
    pairs = stats._number_pairs(text)
    ok(value in pairs, "the number in '%s' is read whole" % text[:34], sorted(pairs))
    ok(len([v for v in pairs if v != value]) <= 2, "and it is not also split into pieces", sorted(pairs))
YEARS = src(22, "Salem", 2021, "The programme ran for 3 years and covered 1,200 pupils.")
ok(stats._number_pairs(YEARS["text"]).get(3.0) == {"year"}, "a count of years keeps its unit",
   stats._number_pairs(YEARS["text"]))
ok(1200.0 in stats._number_pairs(YEARS["text"]), "and 1,200 is not 1, 200 and 2",
   stats._number_pairs(YEARS["text"]))
HASSAN45B = src(23, "Hassan", 2020, "The intervention raised retention by 45% after four weeks.")
for claim in ("Hassan (2020) reported r = .62 for the gain.", "Hassan (2020) reported p < .001 for the gain.",
              "Hassan (2020) reported a gain of .75."):
    r = bind.bind_sentence(claim, [HASSAN45B], lang="en")
    ok(r["status"] == bind.UNSUPPORTED, "a figure written with a leading dot is still a figure: %s" % claim[:44], r)
POINTS = src(24, "Salem", 2021, "Scores rose by 12 points on the scale.")
ok(bind.bind_sentence("Salem (2021) found scores rose by 12% on the scale.", [POINTS], lang="en")["status"]
   == bind.UNSUPPORTED, "12 points in the abstract is not 12% in the sentence",
   bind.bind_sentence("Salem (2021) found scores rose by 12% on the scale.", [POINTS], lang="en"))
PCT = src(25, "Salem", 2021, "Scores rose by 30% after the programme.")
ok(bind.bind_sentence("Salem (2021) found scores rose by 30 points.", [PCT], lang="en")["status"] == bind.UNSUPPORTED,
   "and 30% in the abstract is not 30 points in the sentence",
   bind.bind_sentence("Salem (2021) found scores rose by 30 points.", [PCT], lang="en"))
ok(bind.bind_sentence("Hassan (2020) examined the same schools.", [RETENTION], lang="en")["status"]
   == bind.UNSUPPORTED, "a sentence that adds 'same schools' is not passed as an empty one",
   bind.bind_sentence("Hassan (2020) examined the same schools.", [RETENTION], lang="en"))
LAB = src(26, "Okafor", 2019, "Group 2 scored higher than Group 1 (p = 0.01).")
ok(bind.bind_sentence("Okafor (2019) found that Group 1 scored higher.", [LAB], lang="en")["status"]
   == bind.UNSUPPORTED, "one labelled group ranked against the abstract is refused",
   bind.bind_sentence("Okafor (2019) found that Group 1 scored higher.", [LAB], lang="en"))
ok(bind.bind_sentence("Okafor (2019) found that Group 2 scored higher.", [LAB], lang="en")["status"]
   == bind.SUPPORTED, "and the group the abstract ranks higher is kept")
LAB2 = src(27, "Okafor", 2019, "Group 2 improved more than Group 1 (p = 0.01).")
# the honest comparison the sixth review named: the abstract ranks two groups, the sentence ranks the same two the same
# way in another verb. The ranking is what is checked, so the verb does not have to be the abstract's.
for abstract, sentence in ((LAB, "Okafor (2019) found that Group 2 improved more than Group 1."),
                           (LAB2, "Okafor (2019) found that Group 2 improved more than Group 1."),
                           (LAB2, "Okafor (2019) found that Group 2 scored higher than Group 1."),
                           (GROUPS, "Okafor (2019) found that the experimental group improved more than the control group.")):
    r = bind.bind_sentence(sentence, [abstract], lang="en")
    ok(r["status"] == bind.SUPPORTED,
       "a sentence that ranks the abstract's own groups the abstract's own way is kept: %s" % sentence[24:60], r)
# and the same words with the ranking turned round are still refused, whichever verb they use
for abstract, sentence in ((LAB2, "Okafor (2019) found that Group 1 improved more than Group 2."),
                           (LAB2, "Okafor (2019) found that Group 1 scored higher than Group 2."),
                           (LAB, "Okafor (2019) found that Group 1 scored higher than Group 2."),
                           (GROUPS, "Okafor (2019) found that the control group improved more than the "
                                    "experimental group.")):
    r = bind.bind_sentence(sentence, [abstract], lang="en")
    ok(r["status"] == bind.UNSUPPORTED and any(f.startswith(("groups", "contradicted", "unevidenced"))
                                               for f in r["flags"]),
       "the same sentence with the ranking reversed is refused: %s" % sentence[24:60], r)
# a sentence that names its groups differently from the abstract is refused rather than mapped onto them: the engine
# cannot know that this study's "Group 2" is the abstract's "experimental group", and guessing it would be invention
r = bind.bind_sentence("Okafor (2019) found that Group 2 improved more than Group 1.", [GROUPS], lang="en")
ok(r["status"] == bind.UNSUPPORTED and any(f.startswith("groups") for f in r["flags"]),
   "groups the abstract does not name are refused, and the record says which ones", r)
# a figure written with a leading dot is read as a figure before anything can be said about it: the refusal above only
# means something if the number is seen in the first place
for text, value in (("r = .62 for the gain.", 0.62), ("p < .001 for the gain.", 0.001), ("a gain of .75.", 0.75)):
    ok(value in stats._number_pairs(text), "a figure written with a leading dot is read whole: %s" % text[:26],
       sorted(stats._number_pairs(text)))
ITEMS = src(30, "Salem", 2021, "The scale had 12 items and pupils were measured on it.")
r = bind.bind_sentence("Salem (2021) found 12 pupils on the scale.", [ITEMS], lang="en")
ok(r["status"] == bind.UNSUPPORTED and any(f.startswith("units") for f in r["flags"]),
   "a unit the abstract does not use is not the same as no unit", r)
ok(bind.bind_sentence("Salem (2021) found 12 items on the scale.", [ITEMS], lang="en")["status"] == bind.SUPPORTED,
   "and the number in the abstract's own unit is kept")
# the engine's own sentence is re-read from the abstract, and the two claims it never makes are refused even when they
# are the only thing wrong with it
POINTS_SRC = src(31, "Salem", 2021, "Scores rose by 12 points (p = 0.01).")
for text in ("From Salem (2021): reported values 12 points; direction up.",
             "From Salem (2021): reported values 12 points; significance p = 0.01.",
             "\u0645\u0646 \u062f\u0631\u0627\u0633\u0629 Salem (2021): \u0623\u0631\u0642\u0627\u0645 \u0645\u0639\u0644\u0646\u0629: 12 \u062f\u0631\u062c\u0627\u062a\u061b \u062f\u0644\u0627\u0644\u0629."):
    ok(compose.verify({"text": text}, POINTS_SRC) is False,
       "a composed sentence that carries a direction or a significance is refused: %s" % text[:40])

# ================================================================ 16. the seventh review: a ranking, a design, a unit
# 1. a group named once has no ranking: only the abstract's own comparisons may be used
THREE = src(60, "Okafor", 2019, "Group 1, Group 2 and Group 3 took part; Group 2 scored higher than Group 1.")
ok(stats._label_claims(THREE["text"]) == [(2, "up", 1)],
   "the abstract ranks the two groups it compares and no others", stats._label_claims(THREE["text"]))
ok(stats._label_singles(THREE["text"]) == [], "and a group it only lists is not ranked by a word that is not about it",
   stats._label_singles(THREE["text"]))
r = bind.bind_sentence("Okafor (2019) found that Group 3 scored higher than Group 1.", [THREE], lang="en")
ok(r["status"] == bind.UNSUPPORTED and any(f.startswith("groups") for f in r["flags"]),
   "a ranking the abstract never made is refused", r)
ok(bind.bind_sentence("Okafor (2019) found that Group 3 scored higher.", [THREE], lang="en")["status"]
   == bind.UNSUPPORTED, "and so is a lone group the abstract does not rank",
   bind.bind_sentence("Okafor (2019) found that Group 3 scored higher.", [THREE], lang="en"))
ok(bind.bind_sentence("Okafor (2019) found that Group 2 scored higher.", [THREE], lang="en")["status"]
   == bind.SUPPORTED, "while the group the abstract does rank above another is kept")
LISTED = src(61, "Salem", 2021, "Group 1 and Group 2 took part in the programme.")
ok(stats._label_claims(LISTED["text"]) == [] and stats._label_singles(LISTED["text"]) == [],
   "a list of groups with no comparison is not a ranking", (stats._label_claims(LISTED["text"]),
                                                            stats._label_singles(LISTED["text"])))

# 2. a design the abstract denies is not a design the study used
NEG_LONG = src(62, "Salem", 2021, "The study was not longitudinal; 200 teachers were surveyed once.")
NEG_TRIAL = src(63, "Salem", 2021, "We did not run a randomized trial.")
ok([d["key"] for d in litreview.designs_in(NEG_LONG["text"])] == ["survey"],
   "a denied design is not read as a design, and the asserted one is", litreview.designs_in(NEG_LONG["text"]))
ok([d["key"] for d in litreview.designs_in(NEG_TRIAL["text"])] == [],
   "a trial the study did not run is not an experimental design", litreview.designs_in(NEG_TRIAL["text"]))
ok(litreview.design_of(NEG_LONG["text"]).get("key") == "survey", "so the design read off it is the survey",
   litreview.design_of(NEG_LONG["text"]))
ok("longitudinal" not in compose.build(NEG_LONG, "en")["text"].lower()
   and "طول" not in compose.build(NEG_LONG, "ar")["text"],
   "and no composed sentence calls it longitudinal", compose.build(NEG_LONG, "en")["text"])
DESIGNED = src(64, "Salem", 2021, "A longitudinal survey of 200 teachers ran for four weeks.")
rec_d = compose.build(DESIGNED, "en")
ok("longitudinal" in rec_d["text"].lower(), "a design the abstract does assert is kept", rec_d["text"])
ok(compose.verify(dict(rec_d, fields=dict(rec_d["fields"], design="experiment")), DESIGNED) is False,
   "and a design word swapped for another one is refused by the check")
ok(compose.verify(rec_d, DESIGNED) is True, "while the design it does assert passes")

# 3. the number carries the unit the source put after it, and a group's own number is a name
TAIL = "Scores rose 45% in 3 schools (p < .001)."
ok(stats._number_pairs(TAIL).get(0.001) == set(),
   "a p value at the end of a sentence is not counting the schools before it", stats._number_pairs(TAIL))
ok(stats._number_pairs(TAIL).get(3.0) == {"school"}, "and the 3 that does count schools keeps its unit",
   stats._number_pairs(TAIL))
TWOGROUPS = "Group 1 had 25 pupils and Group 2 had 30 pupils."
ok(1.0 not in stats._number_pairs(TWOGROUPS) and 2.0 not in stats._number_pairs(TWOGROUPS),
   "the number in a group's name is not a count of anything", sorted(stats._number_pairs(TWOGROUPS)))
ok(litreview.sample_of(TWOGROUPS) == {}, "and a study reporting two group sizes reports no single sample",
   litreview.sample_of(TWOGROUPS))
ok((litreview.sample_of("The sample of 250 pupils took part.") or {}).get("n") == 250,
   "while one reported sample is still read", litreview.sample_of("The sample of 250 pupils took part."))
PUPILS250 = src(65, "Hassan", 2020, "The study followed 250 pupils for 6 months.")
for sentence in ("Hassan (2020) followed 250 groups for 6 months.", "Hassan (2020) followed 250 studies for 6 months.",
                 "Hassan (2020) followed 250 results for 6 months."):
    r = bind.bind_sentence(sentence, [PUPILS250], lang="en")
    ok(r["status"] == bind.UNSUPPORTED and any(f.startswith("units") for f in r["flags"]),
       "a number the source counts differently is refused: %s" % sentence[18:46], r)
ok(bind.bind_sentence("Hassan (2020) followed 250 pupils for 6 months.", [PUPILS250], lang="en")["status"]
   == bind.SUPPORTED, "and the sentence in the source's own units is kept")

# 4. the units the vocabulary reads are the units the engine can write, and verify tells the two cases apart
ok(stats._unit_axis("point") == "point" and stats._unit_axis("sd") == "sd",
   "points and SD are units the engine reads", (stats._unit_axis("point"), stats._unit_axis("sd")))
POINTS12 = src(66, "Salem", 2021, "Scores rose by 12 points on the scale.")
rec_p = compose.build(POINTS12, "en")
ok("12 points" in rec_p["text"], "so a sentence the abstract states in points keeps its points", rec_p["text"])
ok(compose.verify(rec_p, POINTS12) is True, "and re-checks against the abstract", rec_p)
ok(compose.verify({"text": "From Salem (2021): reported values: 12%.", "fields": {}}, POINTS12) is False,
   "a composed sentence that turned points into percent is refused")
ok(compose.verify({"text": "From Salem (2021): reported values: 12.", "fields": {}}, POINTS12) is True,
   "a sentence with no unit at all is not the same as a sentence with a unit the engine cannot read")
ok(compose.verify({"text": "From Salem (2021): reported values: 12 widgets.", "fields": {}}, POINTS12) is False,
   "and a unit the engine cannot read is refused against an abstract that states one")
ok("point" in stats.UNIT_AXIS and "point" in compose.UNIT_LABEL,
   "the vocabulary the engine reads and the vocabulary it writes agree on points")

# 5. no empty list and no empty citation reaches a printed line
NOSAMPLE_A = src(67, "Hassan", 2020, "Interviews with teachers described classroom practice.")
NOSAMPLE_B = src(68, "Salem", 2021, "A survey of school leaders described planning.")
rows5, _rep5 = litreview.table([NOSAMPLE_A, NOSAMPLE_B])
lines5 = [ln["text"] for ln in litreview.comparison(rows5, "en")]
ok(lines5 and not any("[]" in t or "()" in t for t in lines5),
   "a review of studies that report no sample prints no empty list and no empty bracket", lines5)
ok(not any("sample size" in t for t in lines5), "and no line claims a sample the set does not report", lines5)
ok(litreview._cites(rows5, []) == "", "the citation helper prints nothing when there is nothing to cite")

# 6. a composed section that dropped refused prose tells the reader so
SEC7 = production.produce_section("Vocabulary", "Literature review", [RETENTION],
                                 Writer("زاد التحصيل اللغوي بنسبة 45% في 3 مدارس (Hassan, 2020)."), lang="ar",
                                 key="lit", compose_missing=True)
ok(SEC7.counts.get(bind.UNSUPPORTED, 0) >= 1 and SEC7.composed,
   "the section kept the engine's sentence and dropped the writer's", SEC7.counts)
ok(SEC7.note() and SEC7.note() in SEC7.text,
   "and the note saying what was refused is in the section's own text, not only in the manifest", SEC7.text[-160:])
ok(SEC7.deliverable() is True, "so the reader is not given a section that was silently cut", SEC7.counts)
stripped = production.Section(heading="h", key="lit", lang="ar", text=SEC7.text.replace(SEC7.note(), ""),
                              counts=dict(SEC7.counts))
stripped.composed = list(SEC7.composed)
ok(stripped.deliverable() is False, "and a composed section with the note taken out is not deliverable")

# 7. nothing is swallowed in silence
class _BadSection:
    key = "bad"
    def counts(self):
        raise RuntimeError("boom")
    def deliverable(self):
        return False
_c = document.Document(text="x", sections=[_BadSection()]).counts()
ok(_c.get("sections_count_unread") == 1 and _c.get("count_errors"),
   "a section whose counts cannot be read is counted as unread, with the error kept", _c)

# ================================================================ 17. the eighth review: a denial, a sentence, a unit
# G1. a denied comparison is not a comparison the study made, in either language
NEG_EN = "Group 1 did not score higher than Group 2."
ok(stats._label_claims(NEG_EN) == [] and stats._label_denials(NEG_EN) == [(1, "up", 2)],
   "a denied comparison ranks nobody, and is kept as a denial",
   (stats._label_claims(NEG_EN), stats._label_denials(NEG_EN)))
NEG_AR = "\u0644\u0645 \u062a\u062d\u0635\u0644 \u0627\u0644\u0645\u062c\u0645\u0648\u0639\u0629 1 \u0639\u0644\u0649 \u0646\u062a\u064a\u062c\u0629 \u0623\u0639\u0644\u0649 \u0645\u0646 \u0627\u0644\u0645\u062c\u0645\u0648\u0639\u0629 2."
ok(stats._label_claims(NEG_AR) == [] and stats._label_denials(NEG_AR) == [(1, "up", 2)],
   "and the same in Arabic", (stats._label_claims(NEG_AR), stats._label_denials(NEG_AR)))
DENIES = src(80, "Okafor", 2019, NEG_EN)
for claim in ("Okafor (2019) found that Group 1 scored higher than Group 2.",
              "Okafor (2019) found that Group 2 scored higher than Group 1.",
              "Okafor (2019) found that Group 1 did not score higher than Group 2."):
    r = bind.bind_sentence(claim, [DENIES], lang="en")
    ok(r["status"] == bind.UNSUPPORTED,
       "no ranking is licensed by an abstract that denies the comparison: %s" % claim[24:66], r)
DENIES_AR = src(82, "Okafor", 2019, NEG_AR)
r = bind.bind_sentence("\u062d\u0635\u0644\u062a \u0627\u0644\u0645\u062c\u0645\u0648\u0639\u0629 1 \u0639\u0644\u0649 \u0646\u062a\u064a\u062c\u0629 \u0623\u0639\u0644\u0649 \u0645\u0646 \u0627\u0644\u0645\u062c\u0645\u0648\u0639\u0629 2 (Okafor, 2019).",
                      [DENIES_AR], lang="ar")
ok(r["status"] == bind.UNSUPPORTED, "and the Arabic sentence is refused the same way", r)
ASSERTS = src(81, "Okafor", 2019, "Group 1 scored higher than Group 2 (p = 0.01).")
r = bind.bind_sentence("Okafor (2019) found that Group 1 did not score higher than Group 2.", [ASSERTS], lang="en")
ok(r["status"] == bind.UNSUPPORTED and any(f.startswith("groups") and "denied" in f for f in r["flags"]),
   "a sentence that denies a comparison the abstract makes is refused, and the record says it was a denial", r)

# G2. a design word in a denial, in a contrast, or about another study, is not this study's design
for text, want in (("We did not, at any point during the two years of data collection, run a randomized trial.", []),
                   ("Unlike a longitudinal study, this was a survey of 200 teachers.", ["survey"]),
                   ("Previous longitudinal studies were reviewed; our survey covered 200 teachers.", ["survey"]),
                   ("The study was cross-sectional rather than longitudinal.", ["survey"])):
    got = [d["key"] for d in litreview.designs_in(text)]
    ok(got == want, "the design this abstract asserts is the only one read: %s" % text[:52], got)
NO_TRIAL = src(83, "Hassan", 2017, "We did not, at any point during the two years of data collection, run a "
                                    "randomized trial.")
rec_nt = compose.build(NO_TRIAL, "en")
ok("experimental" not in rec_nt["text"].lower()
   and "\u062a\u062c\u0631\u064a\u0628" not in compose.build(NO_TRIAL, "ar")["text"],
   "and the engine does not tell the reader it was an experiment", rec_nt["text"])
ok(compose.verify({"text": "From Hassan (2017): experimental design; reported values: 2 years.",
                   "fields": {"design": "experiment"}}, NO_TRIAL) is False,
   "a sentence claiming the trial the abstract denies is refused")

# G3. a denial in the sentence before says nothing about this one; two denials are left unproven, not read as a yes
for text, want in (("The study was not a trial. It was longitudinal.", ["longitudinal"]),
                   ("There was no evidence that the study was not longitudinal.", [])):
    got = [d["key"] for d in litreview.designs_in(text)]
    ok(got == want, "a design the abstract asserts survives a denial that is not about it: %s" % text[:50], got)

# G4. a unit the abstract does not give a number is not a licence to give it one
NO_UNIT = src(84, "Salem", 2021, "Scores rose by 12 after the programme.")
for text in ("From Salem (2021): reported values: 12%.", "From Salem (2021): reported values: 12 points."):
    ok(compose.verify({"text": text, "fields": {}}, NO_UNIT) is False,
       "a unit added to a number the abstract gives none is refused: %s" % text[-12:])
ok(compose.verify({"text": "From Salem (2021): reported values: 12.", "fields": {}}, NO_UNIT) is True,
   "while the number with no unit at all is what the abstract says")

# G5. an empty citation is not printed
BLANK = [{"id": "S85", "doi": "", "cite": "", "year": 0, "design": "survey", "design_ar": "", "design_en": "",
          "sample": 0, "sample_phrase": "", "has_evidence": True, "missing": []}]
HALF = [{"id": "S86", "doi": "", "cite": ", 2021", "year": 2021, "design": "survey", "design_ar": "",
         "design_en": "", "sample": 0, "sample_phrase": "", "has_evidence": True, "missing": []}]
for rows8, what in ((BLANK, "no citation at all"), (HALF, "a citation with no name in it")):
    blank_lines = [ln["text"] for ln in litreview.comparison(rows8, "en")]
    ok(blank_lines and not any("(" in t for t in blank_lines),
       "a line built from a study with %s prints no bracket" % what, blank_lines)
ok(litreview._cites(BLANK, ["S85"]) == "" and litreview._cites(HALF, ["S86"]) == "",
   "and the citation helper returns nothing for either")

# G6. a section's counts are read whether they are a method or an attribute
class _DictCounts:
    counts = {"supported": 2}
    def deliverable(self):
        return True
_c6 = document.Document(text="x", sections=[_DictCounts()]).counts()
ok(_c6.get("supported") == 2, "a section whose counts are a mapping contributes them", _c6)

# G7. a word the number reader cannot parse does not take the sentence down
_orig = claims.word_numbers_in
try:
    claims.word_numbers_in = lambda w: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        got = stats._coverage("Hassan (2020) reported widgets in the study.", ["The study reported widgets by 45%."],
                              "en", {"hassan"})
    except Exception as ex:
        got = ex
    ok(isinstance(got, list), "an unreadable number word is checked as a word instead of raising", got)
finally:
    claims.word_numbers_in = _orig

# ================================================================ 18. the ninth review: a denial, and what it denies
# H1. a word or a number the abstract names only to deny it is not something the abstract offers
NOT_EXAMINED = src(92, "Salem", 2021, "The study did not examine teachers.")
for claim in ("Salem (2021) studied teachers.", "Salem (2021) examined teachers."):
    r = bind.bind_sentence(claim, [NOT_EXAMINED], lang="en")
    ok(r["status"] == bind.UNSUPPORTED, "a sentence about what the abstract denies is refused: %s" % claim[:34], r)
NOT_INCLUDED = src(93, "Salem", 2021, "The programme did not include 200 pupils.")
for claim in ("Salem (2021) found 200 pupils.", "Salem (2021) found 200."):
    r = bind.bind_sentence(claim, [NOT_INCLUDED], lang="en")
    ok(r["status"] == bind.UNSUPPORTED, "and so is a number the abstract names only to deny it: %s" % claim[:34], r)
ok(200 not in claims.source_values(NOT_INCLUDED["text"]),
   "the source's numbers do not include one it denies", sorted(claims.source_values(NOT_INCLUDED["text"])))
ok(0.01 in claims.source_values("There was no significant difference between the groups (p = 0.01)."),
   "while a figure the abstract reports beside a denial is still reported",
   sorted(claims.source_values("There was no significant difference between the groups (p = 0.01).")))
ok(bind.bind_sentence("There was no significant difference between the two groups (Haddad, 2022).",
                      [src(8, "Haddad", 2022, "There was no significant difference between the two groups.")],
                      lang="en")["status"] == bind.SUPPORTED,
   "and a sentence that denies what the abstract denies is honest and kept")
NEG_SECTION = production.produce_section("Teachers", "Results", [NOT_EXAMINED],
                                         Writer("Salem (2021) studied teachers."), lang="en", key="res")
ok(NEG_SECTION.deliverable() is False and int(NEG_SECTION.counts.get(bind.UNSUPPORTED, 0)) == 1,
   "and a section built on it is not deliverable", NEG_SECTION.counts)

# H2. two denials joined by "and" deny both, and a second denial never cancels the first
ok([d["key"] for d in litreview.designs_in("The study was not longitudinal and not a survey; 200 teachers "
                                           "took part.")] == [],
   "two denials in one sentence deny both designs",
   [d["key"] for d in litreview.designs_in("The study was not longitudinal and not a survey; 200 teachers took part.")])
ok([d["key"] for d in litreview.designs_in("There was no evidence that the study was not longitudinal.")] == [],
   "and a double denial leaves the design unproven rather than read as a yes")

# H3. a contrast or a mention of earlier work denies only the design attached to it
for text in ("In contrast to previous work, this survey covered 200 teachers.",
             "Our study, unlike previous work, was a survey of 200 teachers.",
             "This study, in the literature on vocabulary, was a survey of 200 teachers."):
    got = [d["key"] for d in litreview.designs_in(text)]
    ok(got == ["survey"], "the design this study asserts survives a mention of earlier work: %s" % text[:44], got)
ok(litreview.design_of("In contrast to previous work, this survey covered 200 teachers.").get("key") == "survey",
   "so the comparison counts it as a survey",
   litreview.design_of("In contrast to previous work, this survey covered 200 teachers."))

# H4. a design in a question or a condition is not a design the study had
for text in ("Was the study longitudinal? We asked 200 teachers.",
             "If the study had been longitudinal, the result would differ."):
    ok([d["key"] for d in litreview.designs_in(text)] == [],
       "a design that is only asked about or supposed is not read: %s" % text[:44],
       [d["key"] for d in litreview.designs_in(text)])
ok("longitudinal" not in compose.build(src(94, "Salem", 2021, "Was the study longitudinal? We asked 200 teachers."),
                                       "en")["text"].lower(),
   "and the engine does not write it into a sentence")

# H5. no gap line prints an empty bracket
GAP_ROWS = [{"id": "S95", "doi": "", "cite": "", "year": 0, "design": "", "design_ar": "", "design_en": "",
             "sample": 0, "sample_phrase": "", "has_evidence": True, "missing": ["design", "sample"],
             "designs_all": [], "design_evidence": ""}]
gap_lines = [ln["text"] for ln in litreview.gaps(GAP_ROWS, [{"id": "S95", "surname": "", "year": 0, "text": ""}],
                                                 "en")]
ok(gap_lines and not any("(" in t for t in gap_lines),
   "a gap line about a study with no citation prints no bracket at all", gap_lines)

# H6. the number reader cannot take a sentence down through the source's own values
_orig2 = claims._word_hits
try:
    claims._word_hits = lambda t: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        got = claims.source_values("The study measured 200 pupils over four weeks.")
    except Exception as ex:
        got = ex
    ok(isinstance(got, set) and 200.0 in got,
       "an unreadable word form leaves the digits the source reports, instead of raising", got)
finally:
    claims._word_hits = _orig2

# H7. a denial inside a parenthetical does not deny the comparison outside it
PAREN = "Group 1, which was not small, scored higher than Group 2."
ok(stats._label_claims(PAREN) == [(1, "up", 2)] and stats._label_denials(PAREN) == [],
   "a denial about something else in a parenthetical leaves the comparison standing",
   (stats._label_claims(PAREN), stats._label_denials(PAREN)))
ok(bind.bind_sentence("Okafor (2019) found that Group 1, which was not small, scored higher than Group 2.",
                      [src(96, "Okafor", 2019, "Group 1 was not small; Group 1 scored higher than Group 2 "
                                                "(p = 0.01).")], lang="en")["status"] == bind.SUPPORTED,
   "and the honest sentence is kept")

# H8. a group a text lists is not a group it ranks, and a ranking only asked about is not a ranking
BROKEN_LIST = "Group 1 scored higher than Group 2; Group 3 scored lower than Group 4."
ok(stats._label_claims(BROKEN_LIST) == [(1, "up", 2), (4, "up", 3)],
   "a clause break keeps each comparison inside its own clause", stats._label_claims(BROKEN_LIST))
ok(stats._label_singles(BROKEN_LIST) == [],
   "and neither group is ranked against one from the other clause", stats._label_singles(BROKEN_LIST))
LONE_LOWER = "Group 1 scored higher than Group 2; Group 3 scored lower."
ok(stats._label_singles(LONE_LOWER) == [(3, "down")],
   "a group that scored lower on its own is read the way its own clause reads it", stats._label_singles(LONE_LOWER))
LONE_PAREN = "Group 1 scored higher than Group 2. Group 3, which scored lower, was smaller."
ok(stats._label_singles(LONE_PAREN) == [],
   "and a direction inside a parenthetical about something else ranks nobody", stats._label_singles(LONE_PAREN))
BROKEN_RANK = "Group 1 completed the programme; the higher scores came from Group 2 rather than Group 3."
ok(stats._label_claims(BROKEN_RANK) == [],
   "a direction word that belongs to the other clause does not rank the group before it",
   stats._label_claims(BROKEN_RANK))
_r8 = bind.bind_sentence("Okafor (2019) found that Group 1 scored higher than Group 2.",
                         [src(99, "Okafor", 2019, BROKEN_RANK)], lang="en")
ok(_r8["status"] == bind.UNSUPPORTED, "and a sentence that ranks the two of them is refused", _r8)

for q in ("Was Group 1 higher than Group 2?", "Group 1 scored higher than Group 2?"):
    ok(stats._label_claims(q) == [] and stats._label_singles(q) == [] and stats._label_denials(q) == [],
       "a comparison that is only asked about is neither made nor denied: %s" % q[:34],
       (stats._label_claims(q), stats._label_singles(q), stats._label_denials(q)))
AR_Q = ("\u0647\u0644 \u062d\u0642\u0642\u062a \u0627\u0644\u0645\u062c\u0645\u0648\u0639\u0629 1 "
        "\u0646\u062a\u064a\u062c\u0629 \u0623\u0639\u0644\u0649 \u0645\u0646 \u0627\u0644\u0645\u062c\u0645\u0648\u0639\u0629 2\u061f")
ok(stats._label_claims(AR_Q) == [] and stats._label_singles(AR_Q) == [],
   "and the Arabic question the same way", (stats._label_claims(AR_Q), stats._label_singles(AR_Q)))
SPLIT = src(97, "Okafor", 2019, "Group 1 scored higher than Group 2; Group 3 scored lower than Group 4 (p = 0.01).")
r = bind.bind_sentence("Okafor (2019) found that Group 2 scored higher than Group 3.", [SPLIT], lang="en")
ok(r["status"] == bind.UNSUPPORTED and any(f.startswith("groups") for f in r["flags"]),
   "a ranking built across the abstract's clause break is refused", r)
ASKS = src(98, "Okafor", 2019, "Was Group 1 higher than Group 2? We measured both groups.")
r = bind.bind_sentence("Okafor (2019) found that Group 1 scored higher than Group 2.", [ASKS], lang="en")
ok(r["status"] == bind.UNSUPPORTED, "and so is a ranking the abstract only asks about", r)

# H9. every production-engine suite in the tree is named in the workflow, so a round cannot add a suite CI never runs
_HERE = os.path.dirname(os.path.abspath(__file__))
_WF = open(os.path.join(_HERE, ".github/workflows/offline.yml"), encoding="utf-8").read()
_PROD = sorted(f[:-3] for f in os.listdir(_HERE) if re.match(r"t_prod[a-z0-9_]*\.py$", f))
ok(not [t for t in _PROD if t not in set(re.findall(r"t_[a-z0-9_]+", _WF))],
   "every production-engine suite in the tree is named in the workflow",
   [t for t in _PROD if t not in set(re.findall(r"t_[a-z0-9_]+", _WF))])

# ================================================================ 19. the tenth review: the denial stops at the contrast
# I1. "not X but Y" denies X and asserts Y, in the words, the design and the numbers
NOT_X = src(101, "Salem", 2021, "The study did not examine teachers but studied pupils in 3 schools.")
r = bind.bind_sentence("Salem (2021) studied pupils in 3 schools.", [NOT_X], lang="en")
ok(r["status"] == bind.SUPPORTED, "the clause after 'but' is asserted, not denied", r)
r = bind.bind_sentence("Salem (2021) examined teachers.", [NOT_X], lang="en")
ok(r["status"] == bind.UNSUPPORTED, "and the clause before the contrast is still denied", r)
ok(stats._coverage("Salem (2021) studied pupils in 3 schools.", [NOT_X["text"]], "en", ("salem",)) == [],
   "the words after the contrast sit in the abstract's own pool",
   stats._coverage("Salem (2021) studied pupils in 3 schools.", [NOT_X["text"]], "en", ("salem",)))
ok(stats._coverage("Salem (2021) examined teachers.", [NOT_X["text"]], "en"),
   "and the denied ones do not", stats._coverage("Salem (2021) examined teachers.", [NOT_X["text"]], "en"))
BUT_DESIGN = "The study was not longitudinal, but it was a survey of 200 teachers."
ok([d["key"] for d in litreview.designs_in(BUT_DESIGN)] == ["survey"],
   "a design denied before the contrast and asserted after it is the design the study used",
   [d["key"] for d in litreview.designs_in(BUT_DESIGN)])
BUT_NUM = src(102, "Salem", 2021, "The programme did not include 200 pupils, but it did include 300 teachers.")
ok(claims.source_values(BUT_NUM["text"]) == {300.0}, "a number denied before the contrast is not reported",
   sorted(claims.source_values(BUT_NUM["text"])))
r = bind.bind_sentence("Salem (2021) included 300 teachers.", [BUT_NUM], lang="en")
ok(r["status"] == bind.SUPPORTED, "and a sentence built on the clause after it is kept", r)
ok(bind.bind_sentence("Salem (2021) included 200 pupils.", [BUT_NUM], lang="en")["status"] == bind.UNSUPPORTED,
   "while a sentence built on the denied clause is refused")
AR_BUT = ("\u0644\u0645 \u062a\u0641\u062d\u0635 \u0627\u0644\u062f\u0631\u0627\u0633\u0629 "
          "\u0627\u0644\u0645\u0639\u0644\u0645\u064a\u0646 \u0644\u0643\u0646 \u062f\u0631\u0633\u062a "
          "\u0627\u0644\u0637\u0644\u0627\u0628 \u0641\u064a 3 \u0645\u062f\u0627\u0631\u0633.")
ok(stats._coverage("\u062f\u0631\u0633\u062a \u0627\u0644\u062f\u0631\u0627\u0633\u0629 \u0627\u0644\u0637\u0644\u0627\u0628",
                   [AR_BUT], "ar") == [],
   "and the Arabic contrast ends the denial the same way",
   stats._coverage("\u062f\u0631\u0633\u062a \u0627\u0644\u062f\u0631\u0627\u0633\u0629 \u0627\u0644\u0637\u0644\u0627\u0628",
                   [AR_BUT], "ar"))

# I1b. one denied word does not send the rest of the sentence to the denied pool
ok(stats._coverage("The study did not examine teachers but studied pupils in 3 schools.",
                   ["The study did not examine teachers but studied pupils in 3 schools."], "en", ("study",)) == [],
   "a sentence read against its own abstract finds every word it uses",
   stats._coverage("The study did not examine teachers but studied pupils in 3 schools.",
                   ["The study did not examine teachers but studied pupils in 3 schools."], "en", ("study",)))

# I2. a question inside the sentence is not a finding
ASKED_DESIGN = "The study asked whether it was longitudinal."
ok([d["key"] for d in litreview.designs_in(ASKED_DESIGN)] == [],
   "a design the abstract only asked about is not a design it had",
   [d["key"] for d in litreview.designs_in(ASKED_DESIGN)])
ok("longitudinal" not in compose.build(src(103, "Salem", 2021, ASKED_DESIGN), "en")["text"].lower(),
   "and the engine does not write it into a sentence")
ASKED_DIR = src(104, "Salem", 2021, "We asked whether scores rose.")
ok(bind.bind_sentence("Salem (2021) found scores rose.", [ASKED_DIR], lang="en")["status"] == bind.UNSUPPORTED,
   "a direction the abstract only asked about licenses nothing")
ok(bind.bind_sentence("Salem (2021) asked whether scores rose.", [ASKED_DIR], lang="en")["status"] == bind.SUPPORTED,
   "while a sentence that reports the asking is what the abstract says")
ASKED_IF = "The authors did not know if the sample was large."
ok([d["key"] for d in litreview.designs_in(ASKED_IF)] == [],
   "and an 'if' the sentence does not settle is not a design either",
   [d["key"] for d in litreview.designs_in(ASKED_IF)])
REPORTED = "Teachers were asked whether they used the programme, and scores rose."
ok(bool(stats._asserted(REPORTED, "en", "up")),
   "a finding reported after the question it began with is still a finding",
   stats._asserted(REPORTED, "en", "up"))

ASK_THEN_FIND = "The study asked whether it was longitudinal and it was a survey of 200 teachers."
ok([d["key"] for d in litreview.designs_in(ASK_THEN_FIND)] == ["survey"],
   "the question's reach stops at its own clause, so the design after it is read",
   [d["key"] for d in litreview.designs_in(ASK_THEN_FIND)])

# I3. a question with no question mark
NO_MARK = "Was the study longitudinal. We asked 200 teachers."
ok([d["key"] for d in litreview.designs_in(NO_MARK)] == [],
   "an inverted verb at the head of a sentence asks, with or without the mark",
   [d["key"] for d in litreview.designs_in(NO_MARK)])
ok([d["key"] for d in litreview.designs_in("Was the study longitudinal. The study was a survey of 200 teachers.")]
   == ["survey"], "while the sentence after the question is still read")

# H8 residual: a single group the abstract itself ranks is licensed
RANKED_LOWER = src(105, "Okafor", 2019, "Group 3 scored lower than Group 1.")
ok(bind.bind_sentence("Okafor (2019) found that Group 3 scored lower.", [RANKED_LOWER], lang="en")["status"]
   == bind.SUPPORTED, "a lone group the abstract itself ranks the same way is licensed",
   bind.bind_sentence("Okafor (2019) found that Group 3 scored lower.", [RANKED_LOWER], lang="en"))
ok(bind.bind_sentence("Okafor (2019) found that Group 3 scored higher.", [RANKED_LOWER], lang="en")["status"]
   == bind.UNSUPPORTED, "and the same group the other way round is still refused")

# H8b. the two label traps the tenth review found on the way
SINGLE_ONLY = src(106, "Okafor", 2019, "Group 3 scored lower.")
ok(bind.bind_sentence("Okafor (2019) found that Group 3 scored lower.", [SINGLE_ONLY], lang="en")["status"]
   == bind.SUPPORTED, "a group the abstract ranks on its own licenses the same statement",
   bind.bind_sentence("Okafor (2019) found that Group 3 scored lower.", [SINGLE_ONLY], lang="en"))
DENIED_PAIR = src(107, "Okafor", 2019, "Group 1 did not score higher than Group 2.")
ok(bind.bind_sentence("Okafor (2019) found that Group 2 scored higher.", [DENIED_PAIR], lang="en")["status"]
   == bind.UNSUPPORTED, "a group named in a denied comparison is not a lone group the abstract ranked")
ok(stats._label_singles("Group 1 did not score higher than Group 2.") == [],
   "a denied comparison ranks nobody and leaves no lone group behind",
   stats._label_singles("Group 1 did not score higher than Group 2."))

# ================================================================ 20. the eleventh review: the denial is fail-closed
# J1. a contrast does not release a clause that denies something itself
BOTH_DENY = "The study did not use a survey but avoided longitudinal work; 200 teachers took part."
ok([d["key"] for d in litreview.designs_in(BOTH_DENY)] == [],
   "a contrast whose other side denies offers neither side", [d["key"] for d in litreview.designs_in(BOTH_DENY)])
_rec_j1 = compose.build(src(201, "Salem", 2021, BOTH_DENY), "en")
ok("longitudinal" not in _rec_j1["text"].lower(), "so no sentence calls it a longitudinal design", _rec_j1["text"])
ok(compose.verify(_rec_j1, src(201, "Salem", 2021, BOTH_DENY)) is True,
   "and the sentence the engine does write still checks against the abstract")
IGNORES = src(202, "Salem", 2021, "The study did not examine teachers but ignored pupils.")
ok(bind.bind_sentence("Salem (2021) examined pupils.", [IGNORES], lang="en")["status"] == bind.UNSUPPORTED,
   "a word from the denied clause welded to a word from the denying clause is refused")
ok(bind.bind_sentence("Salem (2021) ignored pupils.", [IGNORES], lang="en")["status"] == bind.UNSUPPORTED,
   "and the denying clause on its own is not a finding either")
RATHER = src(203, "Salem", 2021, "The study did not examine teachers but rather avoided pupils.")
ok(bind.bind_sentence("Salem (2021) examined pupils.", [RATHER], lang="en")["status"] == bind.UNSUPPORTED,
   "and 'but rather' denies the same way")
STILL_ASSERTS = src(204, "Salem", 2021, "The study did not examine teachers, but it surveyed 200 pupils.")
ok(bind.bind_sentence("Salem (2021) surveyed 200 pupils.", [STILL_ASSERTS], lang="en")["status"] == bind.SUPPORTED,
   "while a contrast whose other side asserts keeps the assertion")
ok(bind.bind_sentence("Salem (2021) examined teachers.", [STILL_ASSERTS], lang="en")["status"] == bind.UNSUPPORTED,
   "and the denied side stays denied")
AR_BUT2 = ("\u0644\u0645 \u062a\u0641\u062d\u0635 \u0627\u0644\u062f\u0631\u0627\u0633\u0629 "
           "\u0627\u0644\u0645\u0639\u0644\u0645\u064a\u0646 \u0644\u0643\u0646\u0647\u0627 \u062f\u0631\u0633\u062a "
           "\u0627\u0644\u0637\u0644\u0627\u0628 \u0641\u064a 200 \u0645\u062f\u0631\u0633\u0629.")
_AR_W = "\u062f\u0631\u0633\u062a"
_AR_T = "\u0627\u0644\u0645\u0639\u0644\u0645\u064a\u0646"
ok(not stats._denied_in(AR_BUT2, AR_BUT2.index(_AR_W)) and stats._denied_in(AR_BUT2, AR_BUT2.index(_AR_T)),
   "and the Arabic 'لكن' with its suffix ends the denial the same way")

# J2a. "not only X but also Y" asserts both
ok([d["key"] for d in litreview.designs_in("The study was not only longitudinal but also surveyed 200 teachers.")]
   == ["longitudinal", "survey"], "not only keeps the design before it",
   [d["key"] for d in litreview.designs_in("The study was not only longitudinal but also surveyed 200 teachers.")])
ok([d["key"] for d in litreview.designs_in("The design was not only a survey but also a case study of 200 teachers.")]
   == ["survey", "case"], "and both designs in a two-design sentence",
   [d["key"] for d in litreview.designs_in("The design was not only a survey but also a case study of 200 teachers.")])

# J2b/J2c. a subordinate clause that closes at a comma is its own scope
WHILE_CLAUSE = src(205, "Salem", 2021, "While the study did not examine teachers, it surveyed 200 pupils.")
ok(bind.bind_sentence("Salem (2021) surveyed 200 pupils.", [WHILE_CLAUSE], lang="en")["status"] == bind.SUPPORTED,
   "the main clause after a subordinate denial is asserted")
ok(bind.bind_sentence("Salem (2021) examined teachers.", [WHILE_CLAUSE], lang="en")["status"] == bind.UNSUPPORTED,
   "and the subordinate denial still denies")
ok([d["key"] for d in litreview.designs_in("If the study was longitudinal, it surveyed 200 teachers.")] == ["survey"],
   "a condition that closes at a comma does not swallow the finding after it",
   [d["key"] for d in litreview.designs_in("If the study was longitudinal, it surveyed 200 teachers.")])
ok([d["key"] for d in litreview.designs_in("Although the study did not run a trial, it surveyed 200 teachers.")]
   == ["survey"], "nor does a concession that closes at a comma",
   [d["key"] for d in litreview.designs_in("Although the study did not run a trial, it surveyed 200 teachers.")])

# the shapes the engine now refuses rather than guesses about: every one of them is a sentence it will not offer
GUESSED = (("did not use a survey but avoided longitudinal work", BOTH_DENY, "longitudinal", True),
           ("did not examine teachers but ignored pupils", IGNORES["text"], "pupils", True),
           ("did not examine teachers but was not a survey",
            "The study did not examine teachers but was not a survey.", "survey", True),
           ("while the study did not examine teachers it surveyed 200 pupils",
            "While the study did not examine teachers it surveyed 200 pupils.", "pupils", True),
           ("did not examine teachers and it surveyed 200 pupils",
            "The study did not examine teachers and it surveyed 200 pupils.", "pupils", True))
for label, text, word, want in GUESSED:
    ok(stats._denied_in(text, text.lower().index(word)) is want,
       "refused rather than guessed: %s" % label, stats._denied_in(text, text.lower().index(word)))

# ================================================================ 21. the twelfth review: the rule, not the list
# K1. a verb the engine does not know is withheld, so the denying verbs nobody listed are covered too
for _verb in ("sidestepped", "overlooked", "skipped", "dodged", "bypassed", "declined", "shunned", "ignored",
              "avoided"):
    _t = "The study did not examine teachers but %s pupils." % _verb
    ok(stats._denied_in(_t, _t.index("pupils")),
       "a verb the engine cannot vouch for is withheld after a contrast: %s" % _verb,
       stats._denied_in(_t, _t.index("pupils")))
for _verb in ("studied", "examined", "included", "surveyed"):
    _t = "The study did not examine teachers but %s pupils." % _verb
    ok(not stats._denied_in(_t, _t.index("pupils")),
       "and a verb it can vouch for is asserted: %s" % _verb, stats._denied_in(_t, _t.index("pupils")))
SIDESTEP = "The study did not use a survey but sidestepped longitudinal work; 200 teachers took part."
ok([d["key"] for d in litreview.designs_in(SIDESTEP)] == [],
   "a design word behind a verb the engine cannot vouch for is not a design",
   [d["key"] for d in litreview.designs_in(SIDESTEP)])
SIDE_SRC = src(301, "Salem", 2021, "The study did not examine teachers but sidestepped pupils.")
ok(bind.bind_sentence("Salem (2021) examined pupils.", [SIDE_SRC], lang="en")["status"] == bind.UNSUPPORTED,
   "and a claim that welds the denied word to the withheld one is refused")

# K2. a design word names the study's design only when it is attached to the study
for _t in ("Little is known about longitudinal academic trajectories in this population.",
           "This study aimed to examine the longitudinal association between the two.",
           "Longitudinal coaching programs have become an increasingly important component."):
    ok([d["key"] for d in litreview.designs_in(_t)] == [],
       "a design word inside a noun phrase is not the design: %s" % _t[:48],
       [d["key"] for d in litreview.designs_in(_t)])
for _t, _want in (("The study was longitudinal and followed 200 teachers.", ["longitudinal"]),
                  ("We used a longitudinal design with 200 teachers.", ["longitudinal"]),
                  ("A cross-sectional survey of 200 teachers took part.", ["survey"]),
                  ("This randomized controlled trial included 200 teachers.", ["experiment"]),
                  ("The study employed a qualitative approach with interviews.", ["qualitative"]),
                  ("Interviews with teachers were analysed thematically.", ["qualitative"]),
                  ("A case study of 200 teachers was conducted.", ["case"])):
    ok([d["key"] for d in litreview.designs_in(_t)] == _want,
       "and the design the study states is read: %s" % _t[:48], [d["key"] for d in litreview.designs_in(_t)])

# K3. a group size is not the study's sample
GROUP_ONLY = "The trial had 18 intervention and 19 control pupils."
ok(litreview.sample_of(GROUP_ONLY) == {}, "a study whose only numbers are group sizes reports no sample",
   litreview.sample_of(GROUP_ONLY))
BIG = ("This randomized controlled trial included 37 German primary schools (18 intervention, 19 control). "
       "Data from 2896 pupils were analyzed between 2023 and 2024, with 62.3% completing.")
ok(litreview.sample_of(BIG).get("n") == 2896, "the sample is the number the study analysed, not a group inside it",
   litreview.sample_of(BIG))
ok(litreview.sample_of("Participants (N = 250) completed the survey.").get("n") == 250,
   "while a bracket that states the sample is still the sample")
_BIG_SRC = src(302, "Author", 2026, BIG)
_big_rec = compose.build(_BIG_SRC, "en")
ok("sample of 2896" in _big_rec["text"] and "sample of 19" not in _big_rec["text"],
   "and the delivered sentence reports the sample the study analysed", _big_rec["text"])

# K4. a year is not a reported value
ok(not any(v in (2023.0, 2024.0) for v, _u in _big_rec["fields"]["numbers"]),
   "the years are not printed as reported values", _big_rec["fields"]["numbers"])
ok("2023" not in _big_rec["text"] and "2024" not in _big_rec["text"], "and they are not in the sentence",
   _big_rec["text"])
ok(any(v == 2896.0 for v, _u in _big_rec["fields"]["numbers"]), "while the sample is still a reported value")

# K5. a sentence with a design and no number still says something the abstract carries
_DESIGN_ONLY = src(303, "Author", 2026, "The study used a longitudinal design.")
ok(compose.verify({"text": "From Author (2026): longitudinal design.", "fields": {"design": "longitudinal"}},
                  _DESIGN_ONLY) is True, "a design sentence with no number is verified, not dropped")
ok(compose.verify({"text": "From Author (2026): experimental design.", "fields": {"design": "experiment"}},
                  _DESIGN_ONLY) is False, "while a design the abstract does not state is refused")
ok(compose.verify({"text": "From Author (2026): .", "fields": {}}, _DESIGN_ONLY) is False,
   "and a sentence with nothing to check is still refused")

# ================================================================ 22. the thirteenth review: the count, the year, the trial
print()
print("22. the count, the year, the trial")

BIG = ("A cluster sample of 37 schools (18 intervention, 19 control) was drawn and 2896 pupils were analysed.")
ok((litreview.sample_of(BIG) or {}).get("n") == 2896,
   "the sample is the pupils, not a group inside them", litreview.sample_of(BIG))

UFSM = ("Natural experiment using a mixed longitudinal cross-sectional design in intervention (n = 3) and control "
        "schools (n = 2). Dietary data pre- and post- UFSM was captured for 176 pupils (99 intervention, 77 control). "
        "Only a small number of pupils in the intervention schools changed lunch-type to take up UFSM (n = 19).")
ok((litreview.sample_of(UFSM) or {}).get("n") == 176,
   "a counted sample beats a labelled count that comes after it", litreview.sample_of(UFSM))
ok((litreview.sample_of("intervention (n = 3) and control schools (n = 2).") or {}).get("n") in (None, 0),
   "two group sizes with no sample are not a sample", litreview.sample_of("intervention (n = 3) and control schools (n = 2)."))

SEL = ("Using a pre-test/post-test control group design, data were collected from 360 pupils. Participants were "
       "randomly assigned to either an SEL-integrated assessment group (n = 180) or a control group (n = 180).")
ok((litreview.sample_of(SEL) or {}).get("n") == 360, "the arms of a trial are not its sample", litreview.sample_of(SEL))
ok((litreview.sample_of("Participants (N = 250) completed the questionnaire.") or {}).get("n") == 250,
   "a bracket that states the sample is still read", litreview.sample_of("Participants (N = 250) completed the questionnaire."))
CLUSTER = "The project involved 101 schools (10,000 pupils: intervention group 5000 + control group 5000)."
ok((litreview.sample_of(CLUSTER) or {}).get("n") == 10000,
   "a count of pupils is the sample even when groups follow it", litreview.sample_of(CLUSTER))

YEAR = ("The paper draws on device-measured PA data from a three-year (2016-2018) longitudinal study of pupils from "
        "11 schools. Data from 535 adolescents was derived. In 2017 and 2018 however, pupils attending the FYSAK "
        "school had higher levels of PA.")
ok((litreview.sample_of(YEAR) or {}).get("n") == 535, "a year is not the sample", litreview.sample_of(YEAR))
ok((litreview.sample_of("A total of 2018 pupils were surveyed.") or {}).get("n") == 2018,
   "a real count of 2018 pupils is still read", litreview.sample_of("A total of 2018 pupils were surveyed."))
ok(litreview.sample_of("In 2017 and 2018 however, pupils attending the FYSAK school had higher levels of PA.") == {},
   "a year on its own is no sample at all",
   litreview.sample_of("In 2017 and 2018 however, pupils attending the FYSAK school had higher levels of PA."))

TRIAL = ("A multisite cluster trial involving a complex intervention was performed with one experimental group and "
         "one control group.")
ok((litreview.design_of(TRIAL) or {}).get("key") == "experiment", "a cluster trial is an experiment", litreview.design_of(TRIAL))
REG = ("This pilot study evaluated the process of implementing standing desks in secondary schools. Trial registration: "
       "this study has been registered at ClinicalTrials.gov in January 2020.")
ok((litreview.design_of(REG) or {}).get("key") != "experiment",
   "a trial registration heading is not a trial", litreview.design_of(REG))

# ================================================================ 23. the thirteenth review: the total, the tag, the sentence
print()
print("23. the total, the tag, the sentence")

TOTAL = "<h4>Methods</h4>Across five cycles from 2016 to 2024 (total N = 2,176,039), a survey-weighted model was fitted."
ok((litreview.sample_of(TOTAL) or {}).get("n") == 2176039, "a stated total with a thousands separator is the sample",
   litreview.sample_of(TOTAL))
COHORT = ("The experimental cohort comprised 240 patients (120 in the test group and 120 in the control group).")
ok((litreview.sample_of(COHORT) or {}).get("n") == 240, "the study's own cohort is the sample, not one arm of it",
   litreview.sample_of(COHORT))
TAGGED = "<h4>Results</h4>240 pupils took part in the study."
ok((litreview.sample_of(TAGGED) or {}).get("n") == 240, "a section tag does not glue itself to the next number",
   litreview.sample_of(TAGGED))

ok((litreview.design_of("This randomized controlled experimental study was conducted with 60 students.") or {}).get("key")
   == "experiment", "a design word that modifies the study noun is the design")
ok((litreview.design_of("Data were gathered through semi-structured interviews with 20 teachers.") or {}).get("key")
   == "qualitative", "a method named inside the method sentence is the design")
TWOSENT = ("Students were recruited from six schools in Vietnam. Questionnaires, and interviews are the primary "
           "research instruments.")
ok((litreview.design_of(TWOSENT) or {}).get("key") == "survey",
   "a sentence that opens with the instrument names the design, and the sentence before it does not decide it")
ok(compose.fields({"text": "A quasi-experimental design was used."})["design"] == "quasi",
   "a quasi-experimental study has a design, not an empty field")

SKIP = "The study did not examine teachers but surveyed 200 pupils and skipped the parents."
ok(stats._denied_in(SKIP, SKIP.find("parents")), "a denial after a known verb is still a denial: skipped")
SIDE = "The study did not examine teachers but studied and sidestepped pupils."
ok(stats._denied_in(SIDE, SIDE.find("pupils")), "a denial after a known verb is still a denial: sidestepped")
KEPT = "The study was not longitudinal but it was a survey of 200 pupils."
ok(not stats._denied_in(KEPT, KEPT.find("pupils")), "a clause that only asserts keeps its words")
ok((litreview.sample_of("Sample 2 included 40 students.") or {}).get("n") == 40,
   "the count that follows a named sample is still read as a count", litreview.sample_of("Sample 2 included 40 students."))
ok(litreview.sample_of("Sample 2 included 40.") == {},
   "a labelled count with no participant word after it is not a sample", litreview.sample_of("Sample 2 included 40."))
ok(litreview.sample_of("The sample of 3 schools was drawn.") == {},
   "a labelled count of schools is not a sample of people", litreview.sample_of("The sample of 3 schools was drawn."))

# ================================================================ 24. the second half of the thirteenth review
print()
print("24. the review, the word-number, the honest verify")

REVIEW = "This systematic literature review examined school-based programmes across 12 countries."
ok((litreview.design_of(REVIEW) or {}).get("key") == "meta", "a literature review is a review, not an empty design",
   litreview.design_of(REVIEW))
ok((litreview.design_of("We conducted a scoping review of the literature.") or {}).get("key") == "meta",
   "a scoping review is a review", litreview.design_of("We conducted a scoping review of the literature."))
ok((litreview.sample_of("Seventy-seven third-year pupils took part.") or {}).get("n") == 77,
   "a count written in words is a count", litreview.sample_of("Seventy-seven third-year pupils took part."))
ok((litreview.sample_of("Twenty participants were interviewed.") or {}).get("n") == 20,
   "a tens word before a participant word is a count", litreview.sample_of("Twenty participants were interviewed."))
ok(litreview.sample_of("One of the studies reported a difference.") == {},
   "a bare one is a pronoun, not a sample", litreview.sample_of("One of the studies reported a difference."))
ok("not checked" in (compose.verify.__doc__ or ""),
   "verify says in its own docstring which half of it is not a check")
FUTURE = "More rigorous designs, such as randomized controlled trials, are needed to establish causality."
ok((litreview.design_of(FUTURE) or {}).get("key") is None,
   "a trial the abstract says is still needed is not the study's design", litreview.design_of(FUTURE))

# ================================================================ 25. the fourteenth review
print()
print("25. the fourteenth review: the particle, the arm, the denied sample")

DENIALS = ("The study did not examine teachers but surveyed 200 pupils and left out the parents.",
           "The study did not examine teachers but surveyed 200 pupils and kept parents away.",
           "The study did not examine teachers but surveyed 200 pupils and forgot the parents.",
           "The study did not examine teachers but surveyed 200 pupils and cut parents out.",
           "The study did not examine teachers but surveyed 200 pupils, parents aside.",
           "The study did not examine teachers but surveyed 200 pupils and barred parents.")
for s in DENIALS:
    ok(stats._denied_in(s, s.find("parents")) is True,
       "a denial written without a 'not' is still a denial: %s" % s[-30:], s)
HONEST = ("The study did not examine teachers but surveyed 200 pupils including 50 with special needs.",
          "The study did not examine teachers but surveyed 200 pupils across 12 classes.",
          "The study did not examine teachers but surveyed 200 pupils during the spring term.",
          "The study did not examine teachers but surveyed 200 pupils in three counties.")
for s in HONEST:
    ok(stats._denied_in(s, s.find("pupils")) is False,
       "a plural or an -ing word is not a denial: %s" % s[-28:], s)
ok((litreview.sample_of("The study did not examine teachers but surveyed 200 pupils including 50 with "
                        "special needs.") or {}).get("n") == 200,
   "the honest count survives the denial rule", litreview.sample_of(
       "The study did not examine teachers but surveyed 200 pupils including 50 with special needs."))

ARMS = (("Fifty-six patients with FMS and 56 controls were included in the study.", 112),
        ("The study included 80 patients and 40 immunocompetent healthy controls.", 120),
        ("PE teachers (n=8) and parents of children with disabilities (n=8) were recruited.", 16))
for text, want in ARMS:
    ok((litreview.sample_of(text) or {}).get("n") == want,
       "two arms are one sample, never one arm: %d" % want, litreview.sample_of(text))
ok((litreview.sample_of("We analyzed 671 unique data items contributed by 404 participants.") or {}).get("n") == 404,
   "the single-arm sample the review measured as correct stays correct",
   litreview.sample_of("We analyzed 671 unique data items contributed by 404 participants."))
ok((litreview.sample_of("Sixty students took part. Of them, 30 were assigned to the experimental group and "
                        "30 to the control group.") or {}).get("n") == 60,
   "a split inside a stated total is not a second arm",
   litreview.sample_of("Sixty students took part. Of them, 30 were assigned to the experimental group and "
                       "30 to the control group."))
ok((litreview.sample_of("Sixty participants were included: an attrition and possible side effect group (n = 30) "
                        "and a matched control group (n = 30).") or {}).get("n") == 60,
   "two labelled groups that split a stated total are that total, not its double",
   litreview.sample_of("Sixty participants were included: an attrition and possible side effect group (n = 30) "
                       "and a matched control group (n = 30)."))
ok((litreview.sample_of("The trial enrolled 240 patients (120 in the test group and 120 in control).") or {}).get("n") == 240,
   "two arms named inside the total's own bracket add nothing to it",
   litreview.sample_of("The trial enrolled 240 patients (120 in the test group and 120 in control)."))
ok(stats._denied_in("The study did not examine teachers but surveyed 200 pupils and videotaped the parents.",
                    "The study did not examine teachers but surveyed 200 pupils and videotaped the parents.".find("parents")) is True,
   "a clause whose verb the engine cannot vouch for is refused, not asserted")
ok((litreview.sample_of("Twelve schools and 240 pupils took part.") or {}).get("n") == 240,
   "a site count written in words does not become the sample",
   litreview.sample_of("Twelve schools and 240 pupils took part."))
ok(litreview.sample_of("Nineteen pupils were excluded.") == {},
   "a count the abstract excludes is not a sample", litreview.sample_of("Nineteen pupils were excluded."))

# ================================================================ 26. the fifteenth review: the instrument is not the design
print()
print("26. the fifteenth review: the instrument, the mention, the compound")

INSTRUMENTS = ("Usability was assessed using the system usability scale (sus), the questionnaire for user interaction "
               "satisfaction (quis), and task performance metrics.",
               )
for text in INSTRUMENTS:
    ok((litreview.design_of(text) or {}).get("key") != "survey",
       "an instrument's own name is not the study's design", litreview.design_of(text))
ok((litreview.design_of("Survey marginalia are the unsolicited annotations left by participants.") or {}).get("key") != "survey",
   "a compound noun that opens the sentence is not a design",
   litreview.design_of("Survey marginalia are the unsolicited annotations left by participants."))
ok((litreview.design_of("Pooled multi-site surveys mix several reasons a predictor can be absent.") or {}).get("key") != "survey",
   "a general statement about surveys is not this study's design",
   litreview.design_of("Pooled multi-site surveys mix several reasons a predictor can be absent."))
ok((litreview.design_of("These findings add nuance to survey design.") or {}).get("key") != "survey",
   "a design noun inside a prepositional phrase is a mention",
   litreview.design_of("These findings add nuance to survey design."))
KEPT = (("We conducted a survey among residents of 25 villages.", "survey"),
        ("Data came from a three-year longitudinal study of lower secondary schools.", "longitudinal"),
        ("Participants completed a survey of 40 items.", "survey"),
        ("A quasi-experimental design was used.", "quasi"))
for text, want in KEPT:
    ok((litreview.design_of(text) or {}).get("key") == want,
       "the study's own design is still read: %s" % want, litreview.design_of(text))

# ================================================================ 27. the sixteenth review: the -ing denial, the stated total
print()
print("27. the sixteenth review: the -ing denial and the stated total")

DENY_ING = ("but surveyed 200 pupils, excluding parents.",
            "but surveyed 200 pupils, omitting parents.",
            "but surveyed 200 pupils, ignoring parents.",
            "but surveyed 200 pupils, avoiding parents.",
            "but surveyed 200 pupils, failing to reach parents.",
            "but surveyed 200 pupils, lacking parents.",
            "but surveyed 200 pupils and excluding parents.",
            "but surveyed 200 pupils, barring parents.")
for tail in DENY_ING:
    text = "The study did not examine teachers " + tail
    ok(stats._denied_in(text, text.find("parents")) is True,
       "a denial written as an -ing participle is still a denial: %s" % tail[-22:], text)
HONEST_AGAIN = ("but carried out interviews with 200 pupils.",
                "but the study set out to survey 200 pupils.",
                "but pointed out that 200 pupils took part.",
                "but surveyed 200 pupils in a deprived area.",
                "but surveyed 200 pupils in selected schools.")
for tail in HONEST_AGAIN:
    text = "The study did not examine teachers " + tail
    ok(stats._denied_in(text, text.find("pupils")) is False,
       "an honest clause is not refused: %s" % tail[-26:], text)
ok(stats._denied_in("The study did not examine teachers but surveyed 200 pupils including 50 with special needs.",
                    "The study did not examine teachers but surveyed 200 pupils including 50 with special needs.".find("pupils")) is False,
   "including is still not a denial")
TOTALS = (("A total of 120 patients were included, 60 in the intervention group and 60 in the control group.", 120),
          ("A total of 150 patients were recruited: 100 patients and 50 healthy controls.", 150))
for text, want in TOTALS:
    ok((litreview.sample_of(text) or {}).get("n") == want,
       "a stated total wins over the arms it splits into: %d" % want, litreview.sample_of(text))
ok((litreview.sample_of("The study included 80 patients and 40 immunocompetent healthy controls.") or {}).get("n") == 120,
   "an arm is still an arm when no total is stated",
   litreview.sample_of("The study included 80 patients and 40 immunocompetent healthy controls."))

# ================================================================ 28. the seventeenth review: a compound is not a denial
print()
print("28. the seventeenth review: no-nut is not a denial")

COMPOUND = "Preventive measures such as food-handling guidance and a no-nut policy were present in most schools."
ok(stats._denied_in(COMPOUND, COMPOUND.find("present")) is False,
   "a compound noun with a hyphen is not a denial of the sentence", COMPOUND)
for text, word in (("The programme ran a no-nut policy and surveyed 200 pupils.", "pupils"),
                   ("The study used a non-invasive test, and 200 pupils took part.", "pupils"),
                   ("The not-for-profit body surveyed 200 pupils.", "pupils")):
    ok(stats._denied_in(text, text.find(word)) is False,
       "a hyphenated compound does not deny: %s" % text[:28], text)
ok(stats._asserts_positively("preventive measures such as food-handling guidance and a no-nut policy were "
                             "present in most schools") is True,
   "a compound noun does not stop the clause from asserting")
ok(stats._asserts_positively("there was no randomization and 200 pupils were observed") is False,
   "a real denial still stops the clause from asserting")
for text, word in (("There was no randomization and 200 pupils were observed.", "pupils"),
                   ("The study had no control group, so 200 pupils were compared with norms.", "pupils")):
    ok(stats._denied_in(text, text.find(word)) is True,
       "a real denial still denies: %s" % text[:28], text)

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
