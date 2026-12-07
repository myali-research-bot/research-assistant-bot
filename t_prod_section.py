# -*- coding: utf-8 -*-
"""academic/production.py: the vertical slice - a topic in, one complete section out, every sentence bound.

No model and no network here: the writer is a callable the test supplies, which is exactly how the bot calls it.
The checks are the promises the engine makes to a reader: the writer never sees a source that failed the gate, a
sentence that cites an invented work never reaches the document, one repair pass gets a chance to fix it, and what
still fails is dropped and counted instead of printed.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import bind, production

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

SOURCES = [
    {"id": "S1", "doi": "10.1/a", "title": "Vocabulary retention after a four-week intervention",
     "authors": ["Hassan, Ali"], "surname": "Hassan", "year": 2020, "status": "verified",
     "text": "The intervention raised vocabulary retention by 45% after four weeks in 3 schools.",
     "text_ar": "زاد التدخل من التحصيل اللغوي بنسبة 45% بعد أربعة أسابيع في 3 مدارس."},
    {"id": "S2", "doi": "10.1/b", "title": "Pupils in two districts", "authors": ["Okafor, Chidi"],
     "surname": "Okafor", "year": 2019, "status": "verified",
     "text": "A total of 250 pupils in two districts took part.", "text_ar": "شارك 250 تلميذا في الدراسة المسحية في منطقتين."},
    {"id": "S3", "doi": "10.1/c", "title": "A work with no abstract held", "authors": ["Haddad, Rana"],
     "surname": "Haddad", "year": 2021, "status": "verified", "text": ""},
]
GOOD = ("زاد التحصيل اللغوي بنسبة 45% في 3 مدارس بعد أربعة أسابيع من التدخل (Hassan, 2020). "
        "شارك 250 تلميذا في الدراسة (Okafor, 2019). "
        "وتناولت دراسة أخرى الموضوع نفسه (Haddad, 2021).")
GOOD_EN = ("The intervention raised vocabulary retention by 45% in 3 schools after four weeks (Hassan, 2020). "
           "A total of 250 pupils took part in two districts (Okafor, 2019).")


class Writer:
    """A writer that answers with the text the test gives it, in order, and records what it was asked."""
    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts, self.systems, self.calls = [], [], 0
    def __call__(self, prompt, system=None):
        self.calls += 1
        self.prompts.append(prompt)
        self.systems.append(system)
        if not self.answers:
            return ""
        a = self.answers[0]
        if len(self.answers) > 1:
            self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


# ---------------------------------------------------------------- the slice itself
w = Writer(GOOD)
sec = production.produce_section("أثر التدخل على التحصيل اللغوي", production.label("lit", "ar"), SOURCES, w, lang="ar")
ok(sec.deliverable() is True, "a topic produces one complete, deliverable section", sec.counts)
ok(sec.counts[bind.SUPPORTED] == 2 and sec.counts[bind.UNCHECKED] == 1,
   "two sentences are checked against their source and one is bound but unchecked", sec.counts)
ok(sec.counts[bind.UNSUPPORTED] == 0 and sec.counts[bind.UNCITED] == 0, "nothing was refused", sec.counts)
ok(sec.heading == "الدراسات السابقة", "the Arabic section label is the one the document prints", sec.heading)
ok(sec.words > 20, "the section carries real prose", sec.words)
ok(all(r["sources"] for r in sec.sentences), "every sentence names the source it is bound to",
   [r["sources"] for r in sec.sentences])
ok(all(r["status"] in bind.DELIVERABLE for r in sec.sentences), "only deliverable sentences are in the section")
ok(sec.attempts == 1, "a section that passes first time is not sent back", sec.attempts)

# the writer was told the rules, and only the sources the gate passed
p = w.prompts[0]
ok("كل جملة" in p, "the prompt asks for a citation in every sentence", p[:200])
ok("45% after four weeks" in p, "the writer is given the abstract it may attribute facts to", p[-400:])
ok("Vocabulary retention" in p and "Pupils in two districts" in p, "every verified source is offered to the writer")
ok(w.systems[0] == production.SYS_AR, "the Arabic system prompt is the one used", w.systems[0][:60])

# ---------------------------------------------------------------- an invented reference never reaches the document
BAD_THEN_GOOD = ("زاد التحصيل 45% في 3 مدارس (Hassan, 2020). "
                 "وأكدت دراسة أخرى النتيجة نفسها (Zaki, 2018).")
w2 = Writer(BAD_THEN_GOOD, GOOD)
sec2 = production.produce_section("التحصيل اللغوي", "الدراسات السابقة", SOURCES, w2, lang="ar")
ok(sec2.attempts == 2, "a refused sentence earns one repair pass", sec2.attempts)
ok(sec2.deliverable() is True, "the repaired section is deliverable", sec2.counts)
ok("Zaki" not in sec2.text, "the invented citation is not in the delivered text", sec2.text)
ok("الجمل دي اترفضت" in w2.prompts[1], "the repair prompt shows the writer what was refused", w2.prompts[1][:200])
ok("Zaki" in w2.prompts[1], "and which sentence it was", w2.prompts[1][:400])

NEVER_FIXED = ("زاد التحصيل 45% في 3 مدارس (Hassan, 2020). وأكدت دراسة أخرى النتيجة (Zaki, 2018).")
w3 = Writer(NEVER_FIXED)
sec3 = production.produce_section("التحصيل اللغوي", "الدراسات السابقة", SOURCES, w3, lang="ar")
ok(sec3.deliverable() is False, "a section that still cites an invented work is not deliverable", sec3.counts)
ok(sec3.counts[bind.UNKNOWN_SOURCE] == 1, "and the refusal is counted, not hidden", sec3.counts)
ok("Zaki" not in sec3.text, "the refused sentence is dropped from the text", sec3.text)
ok(len(sec3.blocked) == 1 and "Zaki" in sec3.blocked[0]["text"], "it is kept in the record with its reason",
   [b["why"] for b in sec3.blocked])

# ---------------------------------------------------------------- a number the source never reports
FABRICATED = "زاد التحصيل بنسبة 78% في المدارس (Hassan, 2020)."
w4 = Writer(FABRICATED)
sec4 = production.produce_section("التحصيل اللغوي", "الدراسات السابقة", SOURCES, w4, lang="ar")
ok(sec4.deliverable() is False, "an invented number blocks the section", sec4.counts)
ok(sec4.counts[bind.UNSUPPORTED] == 1, "the refused number is counted", sec4.counts)
ok("78" not in sec4.text, "and the number is not in the delivered text", sec4.text)
ok(sec4.blocked and "78" in sec4.blocked[0]["why"], "the record names the number that was refused", sec4.blocked[0]["why"])

# ---------------------------------------------------------------- the gate the writer cannot talk its way past
REJECTED = dict(SOURCES[0], status="rejected", id="S9", title="A retracted neighbour", doi="10.1/zzz")
w5 = Writer(GOOD)
sec5 = production.produce_section("التحصيل اللغوي", "الدراسات السابقة", SOURCES + [REJECTED], w5, lang="ar")
ok("A retracted neighbour" not in w5.prompts[0], "a source that failed the gate is never offered to the writer")
ok(any(s["doi"] == "10.1/zzz" for s in sec5.manifest()["sources"]) is False,
   "and it is not in the section's source list")

RETRACTED = dict(SOURCES[0], id="S8", doi="10.1/rr", retraction="retracted")
w6 = Writer(GOOD)
sec6 = production.produce_section("التحصيل اللغوي", "الدراسات السابقة", [RETRACTED], w6, lang="ar")
ok(sec6.deliverable() is False and w6.calls == 0, "a retracted source is never written from, and no call is made",
   (sec6.writer_error, w6.calls))

NO_SOURCE = Writer(GOOD)
sec7 = production.produce_section("التحصيل اللغوي", "الدراسات السابقة", [], NO_SOURCE, lang="ar")
ok(sec7.deliverable() is False, "with no verified source there is no section", sec7.counts)
ok("no verified source" in sec7.writer_error, "and the engine says why", sec7.writer_error)
ok(NO_SOURCE.calls == 0, "no model is asked to write from nothing", NO_SOURCE.calls)

# ---------------------------------------------------------------- failures are reported, never raised
class Boom:
    def __call__(self, prompt, system=None):
        raise RuntimeError("provider down")


sec8 = production.produce_section("التحصيل اللغوي", "الدراسات السابقة", SOURCES, Boom(), lang="ar")
ok(sec8.deliverable() is False, "a writer that raises produces no section", sec8.counts)
ok(sec8.writer_error == "writer_failed:RuntimeError",
   "and the failure is named by its type, not by what it said", sec8.writer_error)


# ---------------------------------------------------------------- the failure record carries no URL and no key
class Leaky:
    """The exception a real provider client raises: the request URL, with the key inside it."""
    def __call__(self, prompt, system=None):
        raise RuntimeError("POST https://api.example.com/v1/generate?key=SECRET123 returned 500")


sec8b = production.produce_section("التحصيل اللغوي", "الدراسات السابقة", SOURCES, Leaky(), lang="ar")
ok(sec8b.deliverable() is False, "a leaking writer failure still produces no section", sec8b.counts)
ok(sec8b.writer_error == "writer_failed:RuntimeError",
   "the record is the fixed code plus the exception type", sec8b.writer_error)
ok("http" not in sec8b.writer_error.lower() and "SECRET" not in sec8b.writer_error,
   "and no URL or key from the exception text is in it", sec8b.writer_error)
_public_json = sec8b.manifest_json()
ok("SECRET" not in _public_json and "api.example.com" not in _public_json,
   "nor in the section record handed to the reader", "")
ok(sec8b.manifest()["writer_error"] == "writer_failed:RuntimeError",
   "the manifest keeps the same code and no text", sec8b.manifest()["writer_error"])
ok(production._scrub(RuntimeError("POST https://api.example.com/v1?key=SECRET123 boom")) ==
   "POST <url> boom",
   "the log's copy drops the URL and everything it carried", production._scrub(RuntimeError("x")))
_js = production._scrub(RuntimeError('{"api_key": "SECRET123", "model": "x"}'))
ok("SECRET123" not in _js and "<redacted>" in _js,
   "and a key written the JSON way is scrubbed out of the log's copy too", _js)
ok('"api_key": "<redacted>"' in _js, "with the key's name kept and only its value gone", _js)
ok('"model": "x"' in _js, "while the field beside it stays readable", _js)

sec9 = production.produce_section("التحصيل اللغوي", "الدراسات السابقة", SOURCES, Writer(""), lang="ar")
ok(sec9.deliverable() is False, "an empty answer is not a section", sec9.counts)

sec10 = production.produce_section("التحصيل اللغوي", "الدراسات السابقة", SOURCES, Writer(NEVER_FIXED),
                                   lang="ar", repair=False)
ok(sec10.attempts == 1, "with repair off there is exactly one attempt", sec10.attempts)
ok(sec10.deliverable() is False, "and the refusal stands", sec10.counts)

# ---------------------------------------------------------------- English
w_en = Writer(GOOD_EN)
sec_en = production.produce_section("Vocabulary retention", production.label("lit", "en"), SOURCES, w_en, lang="en")
ok(sec_en.deliverable() is True, "the English section is deliverable too", sec_en.counts)
ok(sec_en.heading == "Literature Review", "the English label is used", sec_en.heading)
ok(w_en.systems[0] == production.SYS_EN, "the English system prompt is the one used", w_en.systems[0][:40])
ok("Every sentence ends with an in-text citation" in w_en.prompts[0], "the English prompt carries the same rules")
ok(sec_en.counts[bind.SUPPORTED] == 2, "English sentences are bound the same way", sec_en.counts)

# ---------------------------------------------------------------- the manifest a document is defended with
m = sec.manifest()
ok(m["engine"] == production.VERSION, "the manifest names the engine version", m["engine"])
ok(m["deliverable"] is True and m["counts"][bind.SUPPORTED] == 2, "it carries the counts", m["counts"])
ok(len(m["sentences"]) == len(sec.sentences), "every sentence is in the manifest", len(m["sentences"]))
ok(all(set(("text", "status", "sources", "why")) <= set(s) for s in m["sentences"]),
   "each manifest sentence carries its text, status, sources and reason")
ok([s["doi"] for s in m["sources"]] == ["10.1/a", "10.1/b", "10.1/c"], "the sources are listed with their DOIs",
   [s["doi"] for s in m["sources"]])
ok(m["sources"][0]["evidence_chars"] > 0 and m["sources"][2]["evidence_chars"] == 0,
   "the manifest says which sources had an abstract to check against",
   [(s["doi"], s["evidence_chars"]) for s in m["sources"]])
json.dumps(m, ensure_ascii=False)
ok(True, "the manifest is JSON-serialisable as it stands")
ok(production.label("lit", "ar") == "الدراسات السابقة" and production.label("unknown-key", "ar") == "unknown-key",
   "an unknown section key is printed as given, never guessed at")

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
