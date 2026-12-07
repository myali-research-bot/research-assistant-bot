# -*- coding: utf-8 -*-
"""The engine that writes one section of the research, with every sentence tied to a verified source.

Nothing here writes prose: a writer callable does (in the bot that is llm.ask). What the engine owns is what may be
printed. It hands the writer only verified sources and only the facts their own abstracts carry, then binds every
sentence back to its source, gives the writer one repair pass with the refused sentences and the reason each was
refused, and finally drops whatever still cannot be accounted for. A section that lost a sentence says so in its
counts; it never quietly becomes a section with fewer claims than the reader is told.
"""
import json
import logging
import re
from dataclasses import dataclass, field

from . import bind

VERSION = "prod-1"

_log = logging.getLogger(__name__)
_URL_RE = re.compile(r"[a-z]+://[^\s\"'<>]+", re.I)
_SECRET_RE = re.compile(r"(?i)((?:api[_-]?key|access[_-]?token|token|key|secret|password)=)[^\s&\"'<>]+")
_JSON_SECRET_RE = re.compile(r'(?i)("[^"]*(?:api[_-]?key|access[_-]?token|token|secret|password)[^"]*"\s*:\s*)"[^"]*"')

_JSON_MASK = r'\1"<redacted>"'
_KEY_MASK = r"\1<redacted>"

def _scrub(text):
    """An exception's text with the request URL and any value after a key name taken out.

    This is the log's copy, never the reader's. A provider's exception carries the URL it failed on, and on some
    providers the key travels inside that URL, so the text is cut down before it is written anywhere a person or a
    log archive can read it back.
    """
    s = _URL_RE.sub("<url>", str(text or ""))
    s = _JSON_SECRET_RE.sub(_JSON_MASK, s)      # {"api_key": "..."} is a key too, not only key=...
    return _SECRET_RE.sub(_KEY_MASK, s)[:300]


def writer_failure(ex):
    """The code a failed writer is recorded under: the exception's type, and nothing the exception said.

    The section record is handed to the reader, so it may not carry a provider's sentence: that sentence is where a
    request URL, a key and a slice of a response body live. The type is what a reader needs to know which failure
    happened; the rest goes to the log through _scrub.
    """
    return "writer_failed:%s" % type(ex).__name__


SYS_AR = ("أنت باحث أكاديمي محترف تكتب بالعربية الفصحى. كل جملة تكتبها لازم تكون مستندة لمصدر من القائمة اللي "
          "اتقدمت لك، وممنوع تخترع مرجع أو رقم أو اقتباس. ممنوع الماركداون والنجوم والرموز، فقرات نثرية بس.")
SYS_EN = ("You are a professional academic researcher writing in precise academic English. Every sentence you write "
          "must be supported by a source from the list you were given. Never invent a reference, a number or a "
          "quotation. No markdown, no asterisks or symbols, plain prose paragraphs only.")

LABELS = {
    "ar": {"intro": "المقدمة", "lit": "الدراسات السابقة", "method": "المنهجية", "results": "النتائج",
           "discussion": "المناقشة", "conclusion": "الخاتمة"},
    "en": {"intro": "Introduction", "lit": "Literature Review", "method": "Methodology", "results": "Results",
           "discussion": "Discussion", "conclusion": "Conclusion"},
}


def label(key, lang="ar"):
    """A section heading in the document's language; an unknown key is printed as given, never guessed at."""
    table = LABELS.get("en" if str(lang).lower().startswith("en") else "ar", LABELS["ar"])
    return table.get(str(key or ""), str(key or ""))


def _clean_out(text):
    """The writer's answer as prose: no markdown, no stray symbols, no wrapped quotes, one paragraph flow kept."""
    s = str(text or "")
    s = re.sub(r"```.*?```", " ", s, flags=re.S)
    s = s.replace("*", "").replace("#", "").replace("`", "")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s.strip("\"\u201c\u201d' ")


def usable(sources, allow_single_source=True):
    """The sources a sentence may cite: a registry verified the work, and it is not retracted."""
    ok_status = ("verified", "single_source") if allow_single_source else ("verified",)
    out = []
    for s in sources or []:
        if not isinstance(s, dict):
            continue
        if str(s.get("status") or "") not in ok_status:
            continue
        if str(s.get("retraction") or "") == "retracted":
            continue
        if not (s.get("doi") or s.get("title")):
            continue
        out.append(s)
    return out


def _cite_name(src):
    fam = str(src.get("surname") or "")
    if not fam:
        for a in src.get("authors") or []:
            a = str(a or "").strip()
            if a:
                fam = a.split(",")[0] if "," in a else a.split()[-1]
                break
    return fam or str(src.get("id") or "")


def source_block(sources, lang="ar", evidence_chars=700):
    """The list the writer is given: who it is, and the only facts it may attribute to it."""
    lines = []
    for src in sources:
        text = re.sub(r"\s+", " ", str(src.get("text") or "")).strip()
        head = "- %s (%s, %s): %s." % (src.get("id") or "", _cite_name(src), src.get("year") or "",
                                       str(src.get("title") or "").strip())
        if text:
            body = (" ملخص الدراسة (ممنوع تنسب لها أي حاجة براه): " if lang == "ar" else
                    " Abstract (the only facts you may attribute to it): ") + text[:evidence_chars]
        else:
            body = (" مفيش ملخص متاح: استشهد بيها للموضوع العام بس، ومتنسبلهاش نتيجة ولا رقم." if lang == "ar" else
                    " No abstract available: cite for general topical relevance only, attribute no finding or number.")
        lines.append(head + body)
    return "\n".join(lines)


def build_prompt(topic, heading, sources, lang="ar", words=350, extra=""):
    block = source_block(sources, lang)
    extra = str(extra or "")
    if str(lang).lower().startswith("en"):
        return (
            "Write the section \"%s\" of a research paper titled \"%s\", about %d words.\n"
            "Rules, all of them enforced afterwards:\n"
            "1. Every sentence ends with an in-text citation of a source from the list, in the form (Surname, year), "
            "with the surname exactly as it appears in the list. A sentence with no citation is refused.\n"
            "2. Mention no study, author or reference that is not in the list. Never write a DOI or a year of your own.\n"
            "3. Every number you write must appear word for word in the abstract of the source you are citing. If it "
            "is not there, do not write it.\n"
            "4. The wording is entirely your own: never copy a sentence or phrase from the abstracts.\n"
            "5. No sub-headings, no markdown, no bullet lists. Plain paragraphs. Start with the prose: do not repeat "
            "the section heading.\n\nVerified sources:\n%s" % (heading, topic, words, block) + extra)
    return (
        "اكتب مبحث «%s» في بحث عنوانه «%s» بطول حوالي %d كلمة.\n"
        "القواعد دي كلها بتتنفذ بعد الكتابة:\n"
        "1. كل جملة تنتهي باستشهاد داخل النص بصيغة (اسم العائلة، السنة) لمصدر من القائمة اللي تحت، واسم العائلة "
        "بالحروف اللاتينية زي ما هو مكتوب بالضبط. أي جملة من غير استشهاد بترفض.\n"
        "2. ممنوع تذكر أي دراسة أو باحث أو مرجع مش في القائمة، وممنوع تكتب DOI أو سنة من عندك.\n"
        "3. أي رقم تكتبه لازم يكون موجود حرفياً في ملخص الدراسة اللي بتستشهد بيها، ولو مش موجود متكتبهوش.\n"
        "4. الصياغة أصلية بالكامل: ممنوع نسخ جملة أو عبارة من الملخصات.\n"
        "5. بدون عناوين فرعية وبدون ماركداون ولا قوايم. فقرات نثرية بس، وابدأ بالنص مباشرة من غير ما تكتب عنوان "
        "المبحث.\n\nالمصادر المتحققة:\n%s" % (heading, topic, words, block) + extra)


def build_repair_prompt(topic, heading, sources, blocked, lang="ar", words=350, extra=""):
    """The second pass: the refused sentences, why each was refused, and the same verified source list."""
    block = source_block(sources, lang)
    extra = str(extra or "")
    if str(lang).lower().startswith("en"):
        bad = "\n".join("- %s   [refused: %s]" % (r.get("text"), r.get("why")) for r in blocked[:12])
        return (
            "Rewrite the section \"%s\" of the paper titled \"%s\" (about %d words). These sentences were refused:\n%s\n"
            "Fix each one: cite a source from the list in the form (Surname, year), and use only numbers that appear "
            "in that source's abstract. Keep the section whole and in the same order. Same rules as before: no "
            "invented reference, no uncited sentence, no markdown, no heading.\n\nVerified sources:\n%s"
            % (heading, topic, words, bad, block) + extra)
    bad = "\n".join("- %s   [مرفوضة: %s]" % (r.get("text"), r.get("why")) for r in blocked[:12])
    return (
        "أعد كتابة مبحث «%s» في بحث عنوانه «%s» (حوالي %d كلمة). الجمل دي اترفضت:\n%s\n"
        "صلّح كل واحدة: استشهد بمصدر من القائمة بصيغة (اسم العائلة، السنة)، ومتكتبش أي رقم مش موجود في ملخص "
        "المصدر اللي بتستشهد بيه. سيب المبحث كامل وبنفس الترتيب. نفس القواعد السابقة: ممنوع مرجع مخترع، ممنوع "
        "جملة من غير استشهاد، ممنوع ماركداون ولا عنوان.\n\nالمصادر المتحققة:\n%s"
        % (heading, topic, words, bad, block) + extra)


@dataclass
class Section:
    """One produced section and everything needed to defend it: its sentences, their sources, and what was refused."""
    heading: str = ""
    key: str = ""
    topic: str = ""
    lang: str = "ar"
    text: str = ""
    counts: dict = field(default_factory=dict)
    sentences: list = field(default_factory=list)
    blocked: list = field(default_factory=list)
    composed: list = field(default_factory=list)
    sources: list = field(default_factory=list)
    attempts: int = 0
    words: int = 0
    writer_error: str = ""

    def deliverable(self):
        """A section reaches a document only when nothing in it was refused, or when the reader is told what was.

        A section that carries the engine's own sentences for sources whose abstracts are in another language stands on
        those sentences: they are built from extracted fields and re-checked against them, and the refused prose was
        dropped. Dropping it silently would leave the reader with a shorter section and no sign that anything was cut,
        so a composed section whose prose was refused also carries the note saying so in its own text, and is not
        deliverable without it. A citation to a work outside the verified pool still blocks the section, because that
        is a different failure.
        """
        c = self.counts or {}
        if self.composed and str(self.text or "").strip():
            if any(int(c.get(k, 0)) for k in (bind.UNCITED, bind.UNKNOWN_SOURCE)):
                return False
            if int(c.get(bind.UNSUPPORTED, 0)) and self.note() and self.note() not in str(self.text or ""):
                return False
            return True
        return bool(self.text.strip()) and not any(int(c.get(k, 0)) for k in (bind.UNSUPPORTED, bind.UNCITED,
                                                                             bind.UNKNOWN_SOURCE))

    def note(self):
        return bind.note(self.counts, self.lang)

    def manifest(self):
        """JSON-safe record stored next to the document, never printed in it."""
        return {
            "engine": VERSION,
            "key": self.key,
            "heading": self.heading,
            "topic": self.topic,
            "lang": self.lang,
            "words": self.words,
            "attempts": self.attempts,
            "counts": dict(self.counts or {}),
            "composed": [{"text": r.get("text"), "source": r.get("source"), "doi": r.get("doi"),
                          "fields": dict(r.get("fields") or {})} for r in self.composed],
            "deliverable": self.deliverable(),
            "writer_error": self.writer_error,
            "sentences": [{"text": r.get("text"), "status": r.get("status"), "why": r.get("why"),
                           "sources": list(r.get("sources") or []), "missing": list(r.get("missing") or []),
                           "citations": list(r.get("citations") or []), "flags": list(r.get("flags") or [])}
                          for r in self.sentences],
            "sources": [{"id": s.get("id"), "doi": s.get("doi"), "title": s.get("title"), "year": s.get("year"),
                         "status": s.get("status"), "evidence_source": s.get("evidence_source"),
                         "evidence_chars": s.get("evidence_chars", 0)} for s in self.sources],
        }

    def manifest_json(self):
        return json.dumps(self.manifest(), ensure_ascii=False, indent=1)


def _public(src):
    return {"id": src.get("id"), "doi": src.get("doi"), "title": src.get("title"), "year": src.get("year"),
            "status": src.get("status"), "surname": src.get("surname"),
            "evidence_source": src.get("evidence_source") or "", "evidence_chars": len(str(src.get("text") or ""))}


def produce_section(topic, heading, sources, writer, lang="ar", words=350, repair=True,
                    allow_single_source=True, key="", max_sources=10, extra="", engine_numbers=None,
                    compose_missing=False):
    """Produce one section -> Section. `writer(prompt, system)` returns the model's text; it is never trusted.

    One repair pass at most: the writer gets the refused sentences and the reason for each, then the engine decides
    again. What still fails is dropped, and the section reports it.
    """
    pool = usable(sources, allow_single_source=allow_single_source)[:max(1, int(max_sources))]
    sec = Section(heading=heading, key=key or heading, topic=topic, lang=lang, sources=[_public(s) for s in pool])
    if not pool:
        sec.writer_error = "no verified source was supplied, so nothing could be written"
        return sec
    system = SYS_EN if str(lang).lower().startswith("en") else SYS_AR
    prompt = build_prompt(topic, heading, pool, lang, words, extra)
    for attempt in (1, 2):
        try:
            raw = writer(prompt, system)
        except Exception as ex:
            sec.writer_error = writer_failure(ex)
            _log.warning("writer failed in section %r: %s: %s", heading, type(ex).__name__, _scrub(ex))
            return sec
        sec.attempts = attempt
        res = bind.bind_text(_clean_out(raw), pool, lang, engine_numbers=engine_numbers)
        sec.text = res["text"]
        sec.counts = res["counts"]
        sec.sentences = res["sentences"]
        sec.blocked = res["blocked"]
        sec.words = len(re.findall(r"\w+", sec.text))
        if res["ok"] or not repair or attempt == 2:
            break
        prompt = build_repair_prompt(topic, heading, pool, res["blocked"], lang, words, extra)
    if compose_missing:
        _compose_into(sec, pool, lang)
    return sec


def _compose_into(sec, pool, lang):
    """Add the engine's own sentence for a cited source whose abstract is in another language.

    The writer's prose across languages is refused, and the engine does not translate it. What it can do is say what it
    read, in the document's language, from fields it extracted: the design, the sample, the numbers with their units and
    the direction. Each sentence is re-checked against the abstract's fields before it is added.
    """
    from . import compose, stats
    ar = not str(lang).lower().startswith("en")
    cited = set()
    for rec in sec.sentences or []:
        cited.update(str(x) for x in (rec.get("sources") or []))
    added = []
    for src in pool:
        if str(src.get("id") or "") not in cited:
            continue
        text = str(src.get("text") or "")
        if not text.strip() or stats._arabic(text) == ar:
            continue                  # no abstract, or the abstract is already in the document's language
        rec = compose.build(src, lang)
        if not rec.get("text") or not compose.verify(rec, src):
            continue
        added.append(rec)
    if added:
        sec.text = (sec.text.rstrip() + "\n\n" if str(sec.text or "").strip() else "") + \
                   "\n".join(r["text"] for r in added)
        sec.composed = added
        sec.counts = dict(sec.counts or {})
        sec.counts["engine_composed"] = len(added)
        # the reader has to know the section is shorter than the writer's draft: what was refused is named in the
        # section's own text, not only in the manifest
        if int(sec.counts.get(bind.UNSUPPORTED, 0)) and sec.note():
            sec.text = sec.text.rstrip() + "\n\n" + sec.note()


def llm_writer(temperature=0.7, timeout=120):
    """The writer the bot uses. Imported lazily so this module and its tests need no model key and no network."""
    def write(prompt, system):
        import llm
        return llm.ask(prompt, system, temperature=temperature, timeout=timeout, tag="engine:write")
    return write
