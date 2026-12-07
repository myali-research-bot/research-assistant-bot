# -*- coding: utf-8 -*-
"""The results section: the statistics the engine computed, and prose that is not allowed to outrun them.

A results section is where an engine is most tempted to look finished: a plausible t, a tidy p, a sentence that says
"significant". Here nothing of that is written by the writer. The statistical sentences are built by stats.py from
the data in hand, every result is recomputed before it is printed, and the writer's prose is filtered sentence by
sentence against those results. When the research has no data set, the section says so and no test is invented; when
a test may not run, its reason is what the reader gets instead of a number.
"""
from dataclasses import dataclass, field

from . import bind, production, stats

NO_DATA_AR = "مفيش بيانات متاحة للبحث ده، فمفيش اختبار إحصائي اتعمل، ومفيش نتيجة تتكتب."
NO_DATA_EN = "No data set is available for this research, so no statistical test was run and no result is reported."
UNVERIFIED_AR = "النتايج اللي اتقدمت ماتأكدتش من مدخلاتها، فمفيش نتيجة تتكتب."
UNVERIFIED_EN = "The results supplied did not verify against their own inputs, so no result is reported."


def stats_block(results, lang="ar"):
    """The block the writer is given: the computed sentences, and the rule that it may use no other number."""
    if not results:
        return ""
    lines = [stats.paragraph(r, lang) for r in results]
    if str(lang).lower().startswith("en"):
        head = ("\n\nThe statistics that were computed (use these numbers exactly as written; write no other number, "
                "and do not call anything significant unless a sentence below says so). These are the engine's own "
                "numbers: they belong in the engine's sentences, so never place any of them in a sentence that carries "
                "a citation - the engine's statistics are not a finding of the study you cite:\n")
    else:
        head = ("\n\nالإحصاءات اللي اتحسبت (استخدم الأرقام دي زي ما هي بالضبط، ومتكتبش أي رقم تاني، ومتقولش إن نتيجة "
                "دالة إلا لو الجملة اللي تحت بتقول كده). الأرقام دي بتاعة المحرك: مكانها جمل المحرك بس، وممنوع تحط "
                "أي واحد منها في جملة فيها استشهاد بمصدر، لأن إحصاء المحرك مش نتيجة الدراسة اللي بتستشهد بيها:\n")
    return head + "\n".join("- " + x for x in lines)


@dataclass
class ResultsSection:
    topic: str = ""
    heading: str = ""
    lang: str = "ar"
    results: list = field(default_factory=list)
    printed: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    narrative: object = None
    text: str = ""
    dropped: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    final_check: dict = field(default_factory=dict)

    def computed(self):
        return [r for r in self.printed if r.get("status") == stats.COMPUTED]

    def counts(self):
        n = self.narrative
        return {"supplied": len(self.results), "printed": len(self.printed), "computed": len(self.computed()),
                "not_run": len(self.printed) - len(self.computed()),
                "significant": sum(1 for r in self.computed() if (r.get("values") or {}).get("significant")),
                "dropped_results": sum(1 for d in self.dropped if d.get("what") and d.get("kind") == "result"),
                "dropped_sentences": sum(1 for d in self.dropped if d.get("kind") == "sentence"),
                "narrative_supported": int((n.counts or {}).get(bind.SUPPORTED, 0)) if n is not None else 0}

    def deliverable(self):
        """A results section is deliverable only when at least one real test was computed and printed."""
        return bool(self.computed()) and bool(self.text.strip()) and bool(self.final_check.get("ok"))

    def manifest(self):
        return {"kind": "results", "engine": production.VERSION, "topic": self.topic, "lang": self.lang,
                "deliverable": self.deliverable(), "counts": self.counts(), "missing": list(self.missing),
                "dropped": list(self.dropped), "final_check": dict(self.final_check),
                "lines": list(self.lines),
                "results": [{"test": r.get("test"), "status": r.get("status"), "inputs": r.get("inputs"),
                             "values": r.get("values"), "reason": r.get("reason"), "note": r.get("note")}
                            for r in self.printed],
                "narrative": self.narrative.manifest() if self.narrative is not None else None}


def produce_results_section(topic, results, sources=None, writer=None, lang="ar", words=300, heading=None,
                            repair=True, allow_single_source=True):
    """Build the results section from the data the research actually has -> ResultsSection.

    `results` are the records stats.py produced (computed or not run). Each one is recomputed here; a record that
    does not verify is dropped rather than printed. The writer is only asked to discuss what was computed, and its
    prose is filtered sentence by sentence against those numbers.
    """
    en = str(lang).lower().startswith("en")
    sec = ResultsSection(topic=topic, heading=heading or production.label("results", lang), lang=lang,
                         results=list(results or []))
    for r in sec.results:
        if stats.verify(r):
            sec.printed.append(r)
        else:
            sec.dropped.append({"kind": "result", "what": r.get("test"),
                                "reason": "the result did not verify against its own inputs, so it is not printed"})
    sec.lines = [stats.paragraph(r, lang) for r in sec.printed]
    for r in sec.printed:
        if r.get("status") != stats.COMPUTED:
            sec.missing.append("%s: %s" % (r.get("test"), r.get("reason")))

    parts = list(sec.lines)
    if sec.computed() and writer is not None and sources:
        sec.narrative = production.produce_section(topic, sec.heading, sources, writer, lang=lang, words=words,
                                                   repair=repair, allow_single_source=allow_single_source,
                                                   extra=stats_block(sec.computed(), lang),
                                                   engine_numbers=stats.allowed_numbers(sec.computed()))
        for r in sec.narrative.sentences:
            if not bind.deliverable(r):
                sec.dropped.append({"kind": "sentence", "what": r.get("text"), "reason": r.get("why")})
        keep = []
        for s in bind.split_sentences(sec.narrative.text):
            chk = stats.check_text(s, sec.printed, lang, sources)
            if chk["ok"]:
                keep.append(s)
            else:
                sec.dropped.append({"kind": "sentence", "what": s, "reason": "; ".join(chk["reasons"])})
        kept_text = " ".join(keep).strip()
        # the manifest is rebuilt from the text that survived the filter, so it counts the sentences that are in the
        # document and not the ones that were dropped on the way to it - including when nothing survived
        again = bind.bind_text(kept_text, sources, lang, engine_numbers=stats.allowed_numbers(sec.computed()))
        sec.narrative.text = kept_text
        sec.narrative.counts = again["counts"]
        sec.narrative.sentences = again["sentences"]
        sec.narrative.blocked = again["blocked"]
        sec.narrative.words = len(kept_text.split())
        if kept_text:
            parts.append(kept_text)
    if not sec.computed():
        sec.missing.append("no statistical test could be run, so the section carries no results"
                           if en else "مفيش اختبار إحصائي اتعمل، فالقسم مش فيه نتائج")
    if not sec.printed:
        if sec.results:
            parts.append(UNVERIFIED_EN if en else UNVERIFIED_AR)
        else:
            parts.append(NO_DATA_EN if en else NO_DATA_AR)
    sec.text = "\n\n".join(p for p in parts if str(p or "").strip()).strip()
    sec.final_check = stats.check_text(sec.text, sec.printed, lang, sources)
    if not sec.computed():
        why = (UNVERIFIED_EN if sec.results else NO_DATA_EN) if en else (UNVERIFIED_AR if sec.results else NO_DATA_AR)
        sec.final_check = dict(sec.final_check, ok=False,
                               reasons=list(sec.final_check.get("reasons") or []) + [why])
    return sec
