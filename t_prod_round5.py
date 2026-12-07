# -*- coding: utf-8 -*-
"""The claim rules run on every section, not only on the results narrative.

Word coverage says a sentence is built out of the cited abstract's words. That is necessary and it is not proof of
meaning: the abstract can contain every word and still say the opposite. So a cited sentence now also has to have its
claim words evidenced by the abstract, name the group the abstract names, and keep the abstract's polarity, in Arabic,
English and across the two. These checks are the same ones the results section uses, run by one function, so a sentence
cannot pass one gate and fail the other.

Every sentence here is one that reached a page in an earlier round, or one the same hole would let through.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import bind, compose, production, stats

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
ok(compose.verify(tampered, RETENTION) is False, "a field that no longer matches the abstract fails the check")
ok(compose.verify(dict(rec, text=rec["text"].replace("45%", "95%")), RETENTION) is False,
   "and so does a number changed in the sentence itself")
NO_DIR = src(16, "Fahmy", 2018, "Interviews with 12 teachers described classroom practice.")
rec_nd = compose.build(NO_DIR, "ar")
ok("اتجاه" not in rec_nd["text"], "a source with no direction in its abstract gets no direction in the sentence",
   rec_nd["text"])
EMPTY = src(17, "Zaki", 2017, "")
ok(compose.build(EMPTY, "ar")["text"] == "", "and a source with no abstract gets no sentence at all")
ok(compose.build(NO_DIR, "en")["text"].startswith("From Fahmy"), "the same in English", compose.build(NO_DIR, "en"))
ok("دلالة" not in rec_nd["text"], "and no significance when the abstract reports none")
ok("دلالة" in compose.build(SIG, "ar")["text"], "while a source that reports it gets it",
   compose.build(SIG, "ar")["text"])

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
