# -*- coding: utf-8 -*-
"""t_prod_attribution.py: a cited sentence may only say what its source says, about the thing the source says it about.

The rule is not a list of forbidden phrases. Every content word of a cited sentence has to be a word of the cited
abstract, or that word with its clitics taken off, or that word with an ending on it, apart from the verbs that carry a
citation and the words that carry a claim, which are checked against the abstract's meaning instead. A paraphrase
nobody can check is where a claim gets smuggled, and no list can name every way of writing one: "echoes", "mirrors",
"presents", "replicates" and "identical" appear on no list, and all five have to be impossible.
"""
import io, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import bind, stats

FAIL, N = [], [0]


def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c:
        FAIL.append(n)


T = stats.t_test([5, 6, 7, 8, 9], [1, 2, 3, 4, 5])
RETENTION = {"id": "S1", "surname": "Hassan", "authors": ["Hassan, Ali"], "year": 2020,
             "text": "The intervention raised vocabulary retention by 45% after four weeks in 3 schools."}
GROUPS = {"id": "S2", "surname": "Okafor", "authors": ["Okafor, Chidi"], "year": 2019,
          "text": "The experimental group scored higher than the control group, and the difference was significant."}
GROUPS_AR = {"id": "S3", "surname": "Okafor", "authors": ["Okafor, Chidi"], "year": 2019,
             "text": "المجموعة التجريبية سجلت أعلى من المجموعة الضابطة، والفرق دال إحصائيا."}
SUPPORT = {"id": "S4", "surname": "Rashad", "authors": ["Rashad, Mona"], "year": 2021,
           "text": "The activities support vocabulary learning in the classroom."}
NO_DIFF = {"id": "S5", "surname": "Haddad", "authors": ["Haddad, Rana"], "year": 2022,
           "text": "There was no significant difference between the groups."}

# ---------------------------------------------------------------- the words have to be the abstract's
for sentence in ("Hassan (2020) echoes the retention gain in 3 schools.",
                 "Hassan (2020) mirrors the retention gain in 3 schools.",
                 "Hassan (2020) presents the retention gain in 3 schools.",
                 "Hassan (2020) replicates the retention gain in 3 schools.",
                 "Hassan (2020) reports an identical retention gain in 3 schools."):
    got = stats.check_text(sentence, [T], "en", sources=[RETENTION])
    ok(got["ok"] is False, "refused, and no list of phrases had to name it: %s" % sentence[:52], got)
    ok(got["unsupported_words"], "because the word is not the abstract's", got["unsupported_words"])
    ok(bind.bind_sentence(sentence, [RETENTION], lang="en")["status"] == bind.UNSUPPORTED,
       "and the binding gate refuses it too: %s" % sentence[:44])

# ---------------------------------------------------------------- the honest sentences have to survive
for sentence, src in (("Hassan (2020) reported that retention rose by 45% in 3 schools.", RETENTION),
                      ("Hassan (2020) studied 3 schools over four weeks.", RETENTION),
                      ("Okafor (2019) found that the experimental group scored higher.", GROUPS),
                      ("Haddad (2022) did not report a significant difference between the groups.", NO_DIFF),
                      ("Rashad (2021) reported that the activities support vocabulary learning.", SUPPORT)):
    got = stats.check_text(sentence, [T], "en", sources=[src])
    ok(got["ok"] is True, "the honest sentence still passes: %s" % sentence[:52], got)
for sentence, src in (("Hassan (2020) reported that retention rose by 45% in 3 schools.", RETENTION),
                      ("Hassan (2020) studied 3 schools over four weeks.", RETENTION)):
    ok(bind.bind_sentence(sentence, [src], lang="en")["status"] == bind.SUPPORTED,
       "and the binding gate still supports it: %s" % sentence[:44])

# ---------------------------------------------------------------- the group the sentence names
wrong_side = stats.check_text("Okafor (2019) found that the control group scored higher.", [T], "en", sources=[GROUPS])
ok(wrong_side["ok"] is False and wrong_side["contradicted"],
   "a claim about the group the abstract says was lower is refused", wrong_side)
ok(stats.check_text("Okafor (2019) found that the control group scored lower.", [T], "en",
                    sources=[GROUPS])["ok"] is True,
   "while the same claim about the group the abstract does describe passes")
ok(stats.check_text("Okafor (2019) found that the experimental group scored higher.", [T], "en",
                    sources=[GROUPS])["ok"] is True,
   "and so does the group it does say was higher")
ar_wrong = stats.check_text("وجد (Okafor, 2019) أن المجموعة الضابطة أعلى.", [T], "ar", sources=[GROUPS_AR])
ok(ar_wrong["ok"] is False and ar_wrong["contradicted"], "the same check reads the Arabic group words", ar_wrong)
ok(stats.check_text("وجد (Okafor, 2019) أن المجموعة التجريبية أعلى.", [T], "ar",
                    sources=[GROUPS_AR])["ok"] is True,
   "and lets the group the abstract names pass")
# the group word also appears in the abstract, near the direction word, and none of that makes the claim true: the
# abstract gives the higher score to the other group
ONLY_TREAT = {"id": "S7", "surname": "Okafor", "authors": ["Okafor, Chidi"], "year": 2019,
              "text": "Control variables were held constant throughout. The experimental group scored higher and the "
                      "difference was significant."}
ok(stats.check_text("Okafor (2019) found that the control group scored higher.", [T], "en",
                    sources=[ONLY_TREAT])["ok"] is False,
   "when the abstract gives the higher score to another group, the claim about this group is refused")
# a sentence in one language against an abstract in the other has nothing that can be compared with it, so it is
# refused instead of being checked against a word list. The same sentence against the record's own Arabic abstract is
# judged on its words.
ok(stats.check_text("وجد (Okafor, 2019) أن المجموعة التجريبية أعلى.", [T], "ar", sources=[GROUPS])["ok"] is False,
   "an Arabic sentence against an English abstract alone is refused, because no layer can compare the two",
   stats.check_text("وجد (Okafor, 2019) أن المجموعة التجريبية أعلى.", [T], "ar", sources=[GROUPS]))
ok(stats.check_text("وجد (Okafor, 2019) أن المجموعة التجريبية أعلى.", [T], "ar", sources=[GROUPS_AR])["ok"] is True,
   "and passes against the same record's Arabic abstract")
ok(stats.check_text("وجد (Okafor, 2019) أن المجموعة الضابطة أعلى.", [T], "ar", sources=[GROUPS_AR])["ok"] is False,
   "while the swapped group is still refused")

# ---------------------------------------------------------------- a proportion the abstract never states
for sentence, src, lang in (("Hassan (2020) reported most retention gains in 3 schools.", RETENTION, "en"),
                            ("Hassan (2020) reported the majority of retention gains in 3 schools.", RETENTION, "en"),
                            ("وجد (Hassan, 2020) أن معظم التحصيل زاد.", RETENTION, "ar")):
    got = stats.check_text(sentence, [T], lang, sources=[src])
    ok(got["ok"] is False, "a proportion the abstract never states is refused: %s" % sentence[:48], got)
ok(stats.check_text("معظم الطلاب تحسنوا.", [T], "ar")["ok"] is True,
   "while the student saying it about their own data is not refused by this rule")

# ---------------------------------------------------------------- the claim words cross languages
ok(stats.check_text("وجد (Okafor, 2019) فرقاً دالاً إحصائياً.", [T], "ar", sources=[GROUPS_AR])["ok"] is True,
   "an Arabic significance claim is licensed by the Arabic abstract that reports one")
ok(stats.check_text("وجد (Okafor, 2019) فرقاً دالاً إحصائياً.", [T], "ar", sources=[GROUPS])["ok"] is False,
   "and refused against a record that carries only the English abstract")
ok(stats.check_text("وجد (Haddad, 2022) فرقاً دالاً إحصائياً.", [T], "ar", sources=[NO_DIFF])["ok"] is False,
   "and refused by an English abstract that reports none")

# ---------------------------------------------------------------- the numbers written in Arabic
EIGHT = {"id": "S6", "surname": "Rashad", "authors": ["Rashad, Mona"], "year": 2021,
         "text": "A total of 800 pupils took part in the study.",
         "text_ar": "شارك 800 تلميذ في الدراسة."}
ok(stats.check_text("شارك (Rashad, 2021) ثمانمائة تلميذ.", [T], "ar", sources=[EIGHT])["ok"] is True,
   "ثمانمائة is the 800 the abstract reports",
   stats.check_text("شارك (Rashad, 2021) ثمانمائة تلميذ.", [T], "ar", sources=[EIGHT]))
big = stats.check_text("شارك (Rashad, 2021) ثلاثمائة تلميذ.", [T], "ar", sources=[EIGHT])
ok(big["ok"] is False and any("ثلاثمائة" in x for x in big["unattributed"]),
   "and ثلاثمائة is the 300 the abstract does not", big)

# ---------------------------------------------------------------- a direction the abstract never reports, in either language
ok(stats.check_text("وجد (Rashad, 2021) أن التحصيل أعلى.", [T], "ar", sources=[SUPPORT])["ok"] is False,
   "a direction claim in Arabic is refused when the English abstract reports no direction at all")
ok(bind.bind_sentence("Hassan (2020) reported most retention gains in 3 schools.", [RETENTION],
                      lang="en")["status"] == bind.UNSUPPORTED,
   "and the binding gate refuses a proportion on its own")

# ---------------------------------------------------------------- this suite has to be run by CI, not only by hand
WF = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".github/workflows/offline.yml")
ok("t_prod_attribution" in io.open(WF, encoding="utf-8").read(),
   "this suite is named in the workflow, so the pipeline runs it")

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if FAIL:
    print("FAILED: " + "; ".join(FAIL[:8]))
sys.exit(1 if FAIL else 0)
