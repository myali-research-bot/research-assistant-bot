# -*- coding: utf-8 -*-
"""The literature review: the studies side by side, what they share, and the gaps the comparison leaves open.

Two kinds of sentence go into a review, and they are kept apart on purpose:

 - what a study did, said only from that study's own abstract (the design word it uses, the sample it reports), and
   attributed to it;
 - what the set of studies shows when they are put side by side (how many used which design, what no study in the
   set did), which is arithmetic over the table above, not a claim about the world.

Every computed sentence carries the check that produced it and is recomputed before it is printed. A gap that has
stopped being true - because a study that fills it is now in the set - is dropped, not printed from memory.
"""
import re
from dataclasses import dataclass, field

from . import bind
from .verify import norm_arabic

# design vocabulary: the word that evidences the design, in the two languages the pool is written in. The order is
# the priority: a systematic review of randomized trials is a review first, and that is what the comparison counts.
DESIGNS = (
    ("meta", "تحليل بعدي أو مراجعة منهجية", "meta-analysis or systematic review",
     ("meta-analysis", "meta analysis", "systematic review", "تحليل بعدي", "مراجعة منهجية")),
    ("experiment", "تصميم تجريبي", "experimental design",
     ("randomized", "randomised", "randomly assigned", "controlled trial", "experimental group", "تجريب", "عشوائي")),
    ("quasi", "تصميم شبه تجريبي", "quasi-experimental design",
     ("quasi-experimental", "quasi experimental", "شبه تجريب")),
    ("longitudinal", "تصميم طولي", "longitudinal design",
     ("longitudinal", "follow-up", "طولي", "تتبعي")),
    ("survey", "منهج مسحي", "survey design",
     ("survey", "questionnaire", "cross-sectional", "استبيان", "استبانة", "مسح", "مقطعي")),
    ("case", "دراسة حالة", "case study", ("case study", "case-study", "دراسة حالة", "حالة دراسية")),
    ("qualitative", "منهج نوعي", "qualitative design",
     ("qualitative", "interview", "focus group", "نوعي", "مقابل", "مجموعة بؤرية")),
)

# a population a study can be about: used only to say what the set does NOT cover, so the words are checked for
# absence in every abstract rather than guessed at
POPULATIONS = (
    ("university", "طلاب الجامعة", "university students", ("university", "undergraduate", "جامعة", "جامعي")),
    ("school", "تلاميذ المدارس", "school pupils", ("school", "pupil", "مدرسة", "مدارس", "تلاميذ")),
    ("teachers", "المعلمين", "teachers", ("teacher", "معلم", "مدرس")),
    ("patients", "المرضى", "patients", ("patient", "مريض", "مرضى")),
)

# who can be counted as a sample: a site ("3 schools") is not a sample, so it is not on this list
PARTICIPANT_WORDS = ("pupils", "students", "participants", "learners", "children", "teachers", "patients",
                     "trainees", "undergraduates", "respondents", "subjects",
                     "طالب", "طلاب", "تلميذ", "تلاميذ", "مشارك", "مشاركين", "معلم", "معلمين", "مدرس", "مدرسين",
                     "أطفال", "مرضى", "طالبة", "طالبات")

SAMPLE_RE = re.compile(r"(?<![\d.,])(\d{1,6})(?![\d])")
SAMPLE_STOP = {"for", "of", "by", "in", "from", "with", "and", "to", "في", "من", "على", "بين", "و", "الى", "إلى"}
WS_RE = re.compile(r"\s+")


def _norm(text):
    s = norm_arabic(str(text or "")).lower()
    return WS_RE.sub(" ", s)


def designs_in(text):
    """Every design the abstract evidences, with the word that evidences it. Priority order, all of them kept."""
    t = _norm(text)
    out = []
    for key, ar, en, words in DESIGNS:
        for w in words:
            if w in t:
                out.append({"key": key, "label_ar": ar, "label_en": en, "evidence": w})
                break
    return out


def design_of(text):
    """The design the comparison counts: the highest-priority one the abstract evidences, or {} when it names none."""
    found = designs_in(text)
    return found[0] if found else {}


def _is_participant(word):
    """True for a word naming who was studied. Arabic inflects the noun (طالب / طالبا / طلاب), so a short prefix
    counts; the floor of three letters keeps a two-letter coincidence out."""
    if word in PARTICIPANT_WORDS:
        return True
    return any(len(w) >= 3 and word.startswith(w) for w in PARTICIPANT_WORDS)


def sample_of(text):
    """The sample a study reports, as the abstract writes it: the number a participant word follows.

    -> {"n": 250, "phrase": "250 pupils"} or {}. A percentage, a year or a site count is never a sample.
    """
    t = _norm(text)
    for m in SAMPLE_RE.finditer(t):
        tail = [re.sub(r"[^\w\u0600-\u06ff]", "", w) for w in t[m.end():m.end() + 40].split()]
        tail = [w for w in tail if w]
        for j, word in enumerate(tail[:2]):
            if not _is_participant(word):
                continue
            # the number has to be the one the participant word counts: an intervening number or a preposition
            # ("45% for 30 pupils") means this number counts something else
            if j == 1 and (tail[0].isdigit() or tail[0] in SAMPLE_STOP):
                continue
            return {"n": int(m.group(1)), "phrase": " ".join([m.group(1)] + tail[:j + 1])}
    return {}


def row_for(source):
    """One study -> its row in the comparison table. Nothing is filled in that the abstract does not say."""
    text = str(source.get("text") or "")
    d = design_of(text)
    s = sample_of(text)
    missing = []
    if not d:
        missing.append("design")
    if not s:
        missing.append("sample")
    return {"id": source.get("id") or "", "doi": source.get("doi") or "", "cite": cite_of(source),
            "year": source.get("year") or 0, "design": d.get("key") or "", "design_ar": d.get("label_ar") or "",
            "design_en": d.get("label_en") or "", "design_evidence": d.get("evidence") or "",
            "designs_all": [x["key"] for x in designs_in(text)],
            "sample": (s or {}).get("n") or 0, "sample_phrase": (s or {}).get("phrase") or "",
            "has_evidence": bool(text.strip()), "missing": missing}


def cite_of(source):
    """How this source is cited in the text: (Surname, year), the same form the binder resolves."""
    fam = str(source.get("surname") or "")
    if not fam:
        for a in source.get("authors") or []:
            a = str(a or "").strip()
            if a:
                fam = a.split(",")[0] if "," in a else a.split()[-1]
                break
    return "%s, %s" % (fam, source.get("year") or "")


def table(sources):
    """The studies -> (rows, report). A study with no abstract is a row with nothing read from it, and is named."""
    rows = [row_for(s) for s in sources or []]
    report = {"studies": len(rows), "with_design": sum(1 for r in rows if r["design"]),
              "with_sample": sum(1 for r in rows if r["sample"]),
              "without_evidence": [r["id"] for r in rows if not r["has_evidence"]],
              "missing_design": [r["id"] for r in rows if "design" in r["missing"]],
              "missing_sample": [r["id"] for r in rows if "sample" in r["missing"]]}
    return rows, report


def _cites(rows, ids):
    by = {r["id"]: r for r in rows}
    return "; ".join(by[i]["cite"] for i in ids if i in by)


def _label(row, lang):
    return row["design_en"] if str(lang).lower().startswith("en") else row["design_ar"]


def _design_label(key, lang):
    for k, ar, en, _w in DESIGNS:
        if k == key:
            return en if str(lang).lower().startswith("en") else ar
    return key


def _pop_label(key, lang):
    for k, ar, en, _w in POPULATIONS:
        if k == key:
            return en if str(lang).lower().startswith("en") else ar
    return key


def comparison(rows, lang="ar"):
    """The approaches side by side -> computed lines, each carrying the check that produced it.

    Every line is derived from the rows at call time. Nothing is stored, so a line cannot outlive the table it
    describes.
    """
    en = str(lang).lower().startswith("en")
    lines = []
    groups = {}
    for r in rows:
        if r["design"]:
            groups.setdefault(r["design"], []).append(r["id"])
    for key in [k for k, _a, _e, _w in DESIGNS if k in groups]:
        ids = groups[key]
        label = _design_label(key, lang)
        if len(ids) >= 2:
            text = ("%s was used in %d of the studies (%s)." % (label.capitalize(), len(ids), _cites(rows, ids))
                    if en else "استُخدم %s في %d من الدراسات (%s)." % (label, len(ids), _cites(rows, ids)))
            kind = "design_shared"
        else:
            text = ("%s was used by a single study (%s)." % (label.capitalize(), _cites(rows, ids))
                    if en else "اقتصر %s على دراسة واحدة (%s)." % (label, _cites(rows, ids)))
            kind = "design_single"
        lines.append({"text": text, "kind": kind, "ids": list(ids),
                      "check": {"kind": kind, "design": key, "ids": list(ids)}})
    with_sample = [r for r in rows if r["sample"]]
    if len(rows) >= 2:
        text = ("%d of the %d studies report a sample size; the largest is %s (%s)."
                % (len(with_sample), len(rows), with_sample and max(with_sample, key=lambda r: r["sample"])["sample_phrase"],
                   _cites(rows, [max(with_sample, key=lambda r: r["sample"])["id"]] if with_sample else []))
                if en else
                "%d من %d دراسة ذكرت حجم العينة، وأكبرها %s (%s)."
                % (len(with_sample), len(rows), with_sample and max(with_sample, key=lambda r: r["sample"])["sample_phrase"],
                   _cites(rows, [max(with_sample, key=lambda r: r["sample"])["id"]] if with_sample else [])))
        lines.append({"text": text, "kind": "samples", "ids": [r["id"] for r in with_sample],
                      "check": {"kind": "samples", "count": len(with_sample), "studies": len(rows)}})
    return lines


def gaps(rows, sources, lang="ar", sample_ceiling=100):
    """What the set leaves open -> computed lines, each one re-checkable against the same table.

    The wording says "in this set", never "in the literature": the engine can see its own pool and nothing more.
    A gap is only asserted when every study in the set had an abstract the engine could read. When one did not, the
    absence cannot be established - the study may well have used the design - so the line says the gap is unverified
    and names the study that made it so, instead of asserting a gap the pool cannot support.
    """
    en = str(lang).lower().startswith("en")
    lines = []
    ids_all = [r["id"] for r in rows]
    unread = [r["id"] for r in rows if not r["has_evidence"]]
    used = {r["design"] for r in rows if r["design"]}
    absent = [k for k, _a, _e, _w in DESIGNS if k not in used]
    if rows and absent:
        labels = ", ".join(_design_label(k, lang) for k in absent)
        if unread:
            text = ("Whether any study in this set used these designs cannot be verified, because %s has no readable "
                    "abstract: %s (%s)." % (", ".join(unread), labels, _cites(rows, ids_all)) if en
                    else "مش قادرين نتأكد إن المجموعة دي استخدمت التصاميم دي ولا لأ، لأن %s ملهاش ملخص مقروء: %s (%s)."
                         % ("، ".join(unread), labels, _cites(rows, ids_all)))
            kind = "gap_unverified"
        else:
            text = ("No study in this set used any of these designs: %s (%s)." % (labels, _cites(rows, ids_all)) if en
                    else "مفيش دراسة في المجموعة دي استخدمت أي من التصاميم دي: %s (%s)." % (labels, _cites(rows, ids_all)))
            kind = "designs_absent"
        lines.append({"text": text, "kind": kind, "ids": list(ids_all),
                      "check": {"kind": kind, "designs": list(absent), "ids": list(ids_all)}})
    samples = [r for r in rows if r["sample"]]
    if samples and all(r["sample"] < sample_ceiling for r in samples):
        ids = [r["id"] for r in samples]
        text = ("Every study in this set that reports a sample stayed below %d participants (%s); %d studies report "
                "no sample at all." % (sample_ceiling, _cites(rows, ids), len(rows) - len(samples)) if en
                else "كل الدراسات في المجموعة دي اللي ذكرت عينة كانت أقل من %d مشارك (%s)، و%d دراسة مش ذاكرة حجم "
                     "عينة أصلاً." % (sample_ceiling, _cites(rows, ids), len(rows) - len(samples)))
        lines.append({"text": text, "kind": "sample_ceiling", "ids": list(ids),
                      "check": {"kind": "sample_ceiling", "ceiling": sample_ceiling, "ids": list(ids)}})
    texts = [_norm(s.get("text")) for s in sources or []]
    if len(rows) >= 2 and texts:
        absent_pops = [k for k, _a, _e, words in POPULATIONS if not any(any(w in t for w in words) for t in texts)]
        if absent_pops:
            labels = ", ".join(_pop_label(k, lang) for k in absent_pops)
            if unread:
                text = ("Whether any study in this set covers these populations cannot be verified, because %s has no "
                        "readable abstract: %s (%s)." % (", ".join(unread), labels, _cites(rows, ids_all)) if en
                        else "مش قادرين نتأكد إن فيه دراسة في المجموعة دي عن الفئات دي ولا لأ، لأن %s ملهاش ملخص "
                             "مقروء: %s (%s)." % ("، ".join(unread), labels, _cites(rows, ids_all)))
                kind = "gap_unverified"
            else:
                text = ("No study in this set is about any of: %s (%s)." % (labels, _cites(rows, ids_all)) if en
                        else "مفيش دراسة في المجموعة دي عن أي من: %s (%s)." % (labels, _cites(rows, ids_all)))
                kind = "populations_absent"
            lines.append({"text": text, "kind": kind, "ids": list(ids_all),
                          "check": {"kind": kind, "populations": list(absent_pops), "ids": list(ids_all)}})
    return lines


def verify(line, rows, sources):
    """Recompute a computed line's check against the current table -> True when it still holds.

    This is what keeps a gap honest: the sentence is not printed because it was once true, but because the table in
    front of it still says the same thing.
    """
    chk = (line or {}).get("check") or {}
    kind = chk.get("kind")
    ids = list(chk.get("ids") or [])
    by = {r["id"]: r for r in rows}
    unread = [r["id"] for r in rows if not r["has_evidence"]]
    texts = [_norm(s.get("text")) for s in sources or []]

    def design_absent(keys):
        return bool(keys) and not any(r["design"] in keys for r in rows)

    def population_absent(keys):
        for k, _ar, _en, words in POPULATIONS:
            if k in keys and any(any(w in t for w in words) for t in texts):
                return False
        return bool(keys)

    if kind in ("design_shared", "design_single"):
        got = [r["id"] for r in rows if r["design"] == chk.get("design")]
        if sorted(got) != sorted(ids):
            return False
        return len(got) >= 2 if kind == "design_shared" else len(got) == 1
    if kind == "designs_absent":
        return not unread and design_absent(list(chk.get("designs") or []))
    if kind == "populations_absent":
        return not unread and population_absent(list(chk.get("populations") or []))
    if kind == "gap_unverified":
        keys = list(chk.get("designs") or [])
        if keys:
            return bool(unread) and design_absent(keys)
        keys = list(chk.get("populations") or [])
        return bool(unread) and population_absent(keys)
    if kind == "samples":
        return (len([r for r in rows if r["sample"]]) == int(chk.get("count", -1))
                and len(rows) == int(chk.get("studies", -1)))
    if kind == "sample_ceiling":
        ceiling = int(chk.get("ceiling") or 0)
        got = [r["id"] for r in rows if r["sample"]]
        return sorted(got) == sorted(ids) and all(by[i]["sample"] < ceiling for i in got)
    return False


@dataclass
class LitReview:
    topic: str = ""
    heading: str = ""
    lang: str = "ar"
    rows: list = field(default_factory=list)
    report: dict = field(default_factory=dict)
    comparison: list = field(default_factory=list)
    gaps: list = field(default_factory=list)
    narrative: object = None
    text: str = ""
    stale: list = field(default_factory=list)
    missing: list = field(default_factory=list)

    def counts(self):
        n = self.narrative
        return {"studies": len(self.rows), "comparison_lines": len(self.comparison), "gap_lines": len(self.gaps),
                "stale_lines": len(self.stale),
                "narrative_supported": int((n.counts or {}).get(bind.SUPPORTED, 0)) if n is not None else 0,
                "narrative_unchecked": int((n.counts or {}).get(bind.UNCHECKED, 0)) if n is not None else 0,
                "narrative_refused": sum(int((n.counts or {}).get(k, 0)) for k in
                                         (bind.UNSUPPORTED, bind.UNCITED, bind.UNKNOWN_SOURCE)) if n is not None else 0}

    def deliverable(self):
        """A review is deliverable when its narrative passed the binder, nothing stale was printed, and the set has
        enough studies for a comparison to mean anything."""
        if self.stale or self.missing:
            return False
        if self.narrative is not None and not self.narrative.deliverable():
            return False
        return bool(self.text.strip()) and len(self.rows) >= 2

    def manifest(self):
        n = self.narrative
        return {"kind": "litreview", "topic": self.topic, "lang": self.lang, "counts": self.counts(),
                "deliverable": self.deliverable(), "missing": list(self.missing), "stale": list(self.stale),
                "rows": [{"id": r["id"], "doi": r["doi"], "cite": r["cite"], "design": r["design"],
                          "design_evidence": r["design_evidence"], "sample": r["sample"],
                          "sample_phrase": r["sample_phrase"], "missing": list(r["missing"])} for r in self.rows],
                "comparison": [{"text": l["text"], "kind": l["kind"], "ids": l["ids"]} for l in self.comparison],
                "gaps": [{"text": l["text"], "kind": l["kind"], "ids": l["ids"]} for l in self.gaps],
                "narrative": n.manifest() if n is not None else None}


def _paragraph(lines):
    return " ".join(l["text"] for l in lines).strip()


def _assemble(lr):
    """The review's text, in the order a reader expects: what the studies said, then the comparison, then the gaps."""
    parts = []
    if lr.narrative is not None and str(lr.narrative.text or "").strip():
        parts.append(lr.narrative.text.strip())
    if lr.comparison:
        parts.append(_paragraph(lr.comparison))
    if lr.gaps:
        parts.append(_paragraph(lr.gaps))
    return "\n\n".join(parts).strip()


def revalidate(lr, sources):
    """Re-check a review that already exists against a fresh pool -> the same review, minus what stopped being true.

    This is the function a stored review goes through before it is printed again: the table is rebuilt from the
    sources in front of it, every computed line is recomputed, and a line that no longer holds moves to `stale`
    instead of reaching the page. A review with a stale line is not deliverable until it is rebuilt.
    """
    rows, report = table(sources)
    lr.rows, lr.report = rows, report
    lr.stale = [l["text"] for l in list(lr.comparison) + list(lr.gaps) if not verify(l, rows, sources)]
    lr.comparison = [l for l in lr.comparison if verify(l, rows, sources)]
    lr.gaps = [l for l in lr.gaps if verify(l, rows, sources)]
    lr.text = _assemble(lr)
    return lr


def review(topic, sources, lang="ar", writer=None, words=400, repair=True, sample_ceiling=100, heading=None):
    """Build the review: the writer's narrative from verified sources, then the comparison, then the gaps.

    The narrative goes through the same binder as any other section. The comparison and the gap lines are computed
    here and re-checked here; a line that no longer holds is dropped and the review says it dropped it.
    """
    from . import production
    rows, report = table(sources)
    lr = LitReview(topic=topic, lang=lang, rows=rows, report=report,
                   heading=heading or production.label("lit", lang))
    if len(rows) < 2:
        lr.missing.append("a comparison needs at least two verified studies; the pool has %d" % len(rows))
    lr.comparison = [l for l in comparison(rows, lang) if verify(l, rows, sources)]
    lr.gaps = [l for l in gaps(rows, sources, lang, sample_ceiling) if verify(l, rows, sources)]
    lr.stale = [l["text"] for l in comparison(rows, lang) + gaps(rows, sources, lang, sample_ceiling)
                if not verify(l, rows, sources)]
    if writer is not None:
        lr.narrative = production.produce_section(topic, heading or production.label("lit", lang), sources, writer,
                                                  lang=lang, words=words, repair=repair)
    lr.text = _assemble(lr)
    return lr
