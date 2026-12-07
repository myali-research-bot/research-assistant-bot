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
     ("meta-analysis", "meta analysis", "systematic review", "systematic literature", "literature review",
      "scoping review", "narrative review", "review of the literature", "تحليل بعدي", "مراجعة منهجية",
      "مراجعة الأدبيات")),
    ("experiment", "تصميم تجريبي", "experimental design",
     ("randomized", "randomised", "randomly assigned", "controlled trial", "experimental group", "cluster trial",
      "cluster randomised", "cluster randomized", "randomised controlled trial", "randomized controlled trial",
      "rct", "تجريب", "عشوائي")),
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
                     "trainees", "undergraduates", "respondents", "subjects", "adolescents", "adolescent",
                     "teenagers", "youths", "adults", "women", "men", "nurses", "caregivers", "carers",
                     "طالب", "طلاب", "تلميذ", "تلاميذ", "مشارك", "مشاركين", "معلم", "معلمين", "مدرس", "مدرسين",
                     "أطفال", "مرضى", "طالبة", "طالبات")

_NUM_TOK = r"\d{1,3}(?:[,\u066c]\d{3})+|\d{1,6}"
SAMPLE_RE = re.compile(r"(?<![\w.,\u066c])(" + _NUM_TOK + r")(?![\d])")
# a sample stated as a labelled quantity: "N = 250", "sample size 1,200", "حجم العينة 300". The number has to be the
# one the label counts, and a percentage is not a sample
# the Arabic labels are written in their normalised spelling, because the sentence is normalised before it is read and
# a pattern written with the original spelling can never match the text it is matched against
AR_SAMPLE_LABELS = ("\u062d\u062c\u0645 \u0627\u0644\u0639\u064a\u0646\u0629", "\u0639\u062f\u062f \u0627\u0644\u062d\u0627\u0644\u0627\u062a")
SAMPLE_LABEL = re.compile(r"(?:^|[^\w\u0600-\u06ff])(n|sample size|total sample|sample|"
                          + "|".join(re.escape(norm_arabic(w)) for w in AR_SAMPLE_LABELS) + r")\s*"
                          r"(?:=|:|\bof\b|\bwas\b|\bwere\b|\u0628\u0644\u063a|\u0628\u0644\u063a\u062a)?\s*"
                          r"(" + _NUM_TOK + r")(?![\d.,]*\s*[%\u066a])", re.I)
SAMPLE_STOP = {"for", "of", "by", "in", "from", "with", "and", "to", "في", "من", "على", "بين", "و", "الى", "إلى"}
# a site is not a sample: "a sample of 3 schools" is three places, and reading it as n = 3 makes a ceiling line false
SITE_WORDS = ("school", "schools", "district", "districts", "class", "classes", "site", "sites", "schools.", "grade",
              "grades", "centre", "centers", "centres", "مدرسة", "مدارس", "صف", "صفوف", "منطقة", "مناطق", "موقع",
              "مواقع", "فصل", "فصول")
# the sentence is normalised before the word is read, and a school normalises to the spelling of a teacher's first three
# letters: the comparison is made on the normalised form so that a school is still a place and not a sample
SITE_WORDS_NORM = frozenset(norm_arabic(w).lower() for w in SITE_WORDS)
# what may follow a labelled count and still leave it a count: a participant word, a neutral word, or the end
SAMPLE_FOLLOWERS = ("in", "of", "from", "who", "and", "took", "completed", "were", "was", "participated", "each",
                    "per", "في", "من", "شارك", "شاركوا", "تم", "و")
WS_RE = re.compile(r"\s+")


TAG_RE = re.compile(r"<[^>]{1,40}>")


def _norm(text):
    """Lowercased, tags removed, whitespace collapsed. An abstract arrives with <h4>Methods</h4> inside it, and the
    tag glues itself to the next word: "objectives<h4>To" reads as one token, and every word after it is a wrong tail."""
    s = TAG_RE.sub(" ", norm_arabic(str(text or ""))).lower()
    return WS_RE.sub(" ", s)


def _denied(t, pos):
    """True when the word at this position sits inside a denial: "was not longitudinal", "did not run a trial".

    The scope is the sentence, and two denials in one sentence cancel. The test itself lives in stats, next to the
    direction and comparison rules that need the same answer.
    """
    from . import stats
    return bool(stats._denied_in(t, pos))


# a design word names the study's design only when it is attached to the study: "a longitudinal design", "this study
# was longitudinal", "we used a survey". In "longitudinal academic trajectories" and "longitudinal coaching programs"
# the word describes a noun phrase, and reading it as the design writes a design the study never had.
DESIGN_NOUNS = ("design", "study", "studies", "survey", "approach", "method", "methodology", "analysis", "trial",
                "review", "cohort", "data", "evaluation", "research", "investigation", "work", "sample", "interviews",
                "questionnaire", "observation", "programme", "program", "project", "\u062a\u0635\u0645\u064a\u0645",
                "\u062f\u0631\u0627\u0633\u0629", "\u0645\u0646\u0647\u062c", "\u0645\u0646\u0647\u062c\u064a\u0629",
                "\u062a\u062d\u0644\u064a\u0644", "\u0645\u0633\u062d", "\u0627\u0633\u062a\u0628\u064a\u0627\u0646",
                "\u0628\u064a\u0627\u0646\u0627\u062a")
DESIGN_VERBS = ("was", "were", "is", "are", "remained", "being", "be", "used", "use", "using", "employed", "employ",
                "adopted", "adopt", "conducted", "conduct", "applied", "followed", "designed", "carried", "chose")
PREPOSITIONS = ("in", "of", "for", "about", "on", "with", "from", "by", "into", "within", "at", "to")
# a design named in a sentence about what research still needs is not the design this study used
FUTURE_WORDS = ("needed", "required", "should", "warranted", "recommended", "future", "ought", "must")
SMALL_BEFORE = ("not", "only", "also", "still", "mainly", "primarily", "essentially", "clearly", "no", "longer",
                "a", "an", "the", "of", "as", "and")


# F2: the instrument is not the design. "participants completed a questionnaire", "they answered the survey",
# "the questionnaire for user interaction satisfaction (quis)" and a word inside quotation marks name what was
# administered or mentioned, not the design the study used.
INSTRUMENT_VERBS = ("completed", "completing", "complete", "answered", "answering", "answer", "filled", "filling",
                    "administered", "administering", "returned", "received")
# a design word that is the subject of one of these is a general statement about the instrument: "pooled multi-site
# surveys mix several reasons", "surveys measure knowledge". A study's own design is stated passively ("interviews
# were conducted") or by a design verb ("we used a survey").
GENERAL_VERBS = ("mix", "mixes", "measure", "measures", "record", "records", "report", "reports", "show", "shows",
                 "tend", "tends", "vary", "varies", "differ", "differs", "provide", "provides", "offer", "offers",
                 "capture", "captures", "rely", "relies", "depend", "depends", "often", "usually", "can", "may")


def _tokens(chunk):
    out = [re.sub(r"[^\w\u0600-\u06ff]", "", w).lower() for w in chunk.split()]
    return [w for w in out if w]


def _after_word(t, pos, word, width):
    """The words after this design word, read past the plural: "surveys" is one token, not "survey" + "s"."""
    end = pos + len(word)
    while end < len(t) and t[end].isalpha():
        end += 1
    return _tokens(t[end:end + width])


def _instrument_position(t, pos, word, after):
    """True when this design word names an instrument or a mention rather than the study's design."""
    from . import stats as _st
    before = _tokens(t[_st._sentence_start(t, pos):pos])
    seg = t[_st._sentence_start(t, pos):pos]
    if seg.count('"') % 2 == 1 or seg.count("\u201c") > seg.count("\u201d") or seg.count("\u00ab") > seg.count("\u00bb"):
        return True                   # inside quotation marks: the abstract is naming the word, not using it
    if after[:1] == ["for"] and "(" in t[pos:pos + 90]:
        return True                   # "the questionnaire for user interaction satisfaction (quis)": an instrument name
    if after and after[0] in GENERAL_VERBS:
        return True                   # "surveys mix several reasons": a general statement, not this study's design
    return False


def _design_position(t, pos, word):
    """True when this design word is attached to the study rather than to a noun phrase around it.

    The word counts in three positions: it is followed by a design noun ("a longitudinal design", "a survey study"),
    it is a predicate after a copula ("the study was longitudinal"), or a design verb governs it ("we used a survey",
    "the study employed a longitudinal approach"). Anything else is a noun phrase the study happens to mention, and a
    design read from it would be the engine's, not the study's.
    """
    from . import stats as _st
    after = _after_word(t, pos, word, 40)
    if _instrument_position(t, pos, word, after):
        return False                  # an instrument or a mention is not the design the study used
    if any(w in FUTURE_WORDS for w in after[:6]):
        return False                  # "randomized controlled trials are needed": the study is not that trial
    seg = t[_st._sentence_start(t, pos):pos]
    cut = seg.rfind(",")
    before = _tokens(seg[cut + 1:] if cut >= 0 else seg)
    if any(n in word or word in n for n in DESIGN_NOUNS) and before and \
            any(w in PREPOSITIONS for w in before[-4:]) and not any(w in DESIGN_VERBS for w in before[-4:]):
        # "in survey design", "in a case study", "in the national survey": a noun that is itself a design word, inside
        # a prepositional phrase with no design verb after the preposition, is being mentioned. An adjective such as
        # "longitudinal" is left alone: "data from a longitudinal study" names the design of that study.
        return False
    head = next((j for j, w in enumerate(after[:3]) if w in DESIGN_NOUNS), None)
    if head is not None and "and" not in after[:head]:
        # "This randomized controlled experimental study was conducted": the word modifies the study noun, with only
        # adjectives between. "Questionnaires, and interviews are" coordinates two instruments, not one design.
        return True
    if not before:
        # a design word that opens the sentence is the subject of it, and it names the design only when a design verb
        # follows: "Interviews with teachers were analysed" is a qualitative design, "survey marginalia are the
        # unsolicited annotations" opens with a compound noun the paper is about
        if after[:1] and after[0] not in DESIGN_VERBS and after[0] not in PREPOSITIONS and after[0] != "and":
            return False
        return any(w in DESIGN_VERBS for w in after[:5])
    if any(n in word or word in n for n in DESIGN_NOUNS):
        # "a case study of 200 teachers" names the design; "in a case study" only mentions one
        prev = before[-2] if len(before) >= 2 else ""
        return before[-1] not in PREPOSITIONS and prev not in PREPOSITIONS
    # the design word after a copula or a design verb, with only small words between: "was not longitudinal",
    # "was not only longitudinal", "used a longitudinal design"
    trimmed = list(before)
    while trimmed and trimmed[-1] in SMALL_BEFORE:
        trimmed.pop()
    return bool(trimmed) and trimmed[-1] in DESIGN_VERBS


def designs_in(text):
    """Every design the abstract asserts, with the word that asserts it. Priority order, all of them kept.

    A design the abstract names only to deny it is not a design the study used: "the study was not longitudinal" and
    "we did not run a randomized trial" would otherwise be read as a longitudinal design and an experiment, which is
    the opposite of what the abstract says.
    """
    t = _norm(text)
    out = []
    for key, ar, en, words in DESIGNS:
        hit = ""
        for w in words:
            pos = t.find(w)
            while pos >= 0:
                if not _denied(t, pos) and _design_position(t, pos, w):
                    hit = w
                    break
                pos = t.find(w, pos + 1)
            if hit:
                break
        if hit:
            out.append({"key": key, "label_ar": ar, "label_en": en, "evidence": hit})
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


WORD_UNITS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
             "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
             "seventeen": 17, "eighteen": 18, "nineteen": 19}
WORD_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
             "ninety": 90}
WORD_NUM_RE = re.compile(r"\b((?:" + "|".join(WORD_TENS) + r")(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?"
                         r"|(?:ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen))\b")


def _word_number(t, pos):
    """A count written in words, read only in the shapes that cannot be anything else.

    "Seventy-seven third-year pupils" is a sample of 77. A bare "one" or "second" is left alone: it is a pronoun or an
    ordinal far more often than a count, and reading it as a number would put a sample in studies that report none.
    """
    m = WORD_NUM_RE.match(t, pos)
    if not m:
        return 0
    parts = m.group(1).replace("-", " ").split()
    if len(parts) == 2 and parts[0] in WORD_TENS:
        return WORD_TENS[parts[0]] + WORD_UNITS.get(parts[1], 0)
    if parts[0] in WORD_TENS:
        return WORD_TENS[parts[0]]
    return WORD_UNITS.get(parts[0], 0) if WORD_UNITS.get(parts[0], 0) >= 10 else 0


def _int_of(tok):
    """A written count -> an int. "1,200" is twelve hundred; the separator is not a decimal point."""
    t = str(tok).replace(",", "").replace("\u066c", "").strip()
    try:
        return int(t)
    except Exception:
        return 0


# a number inside a bracket or followed by one of these names a group inside the study, not the study's sample:
# "37 schools (18 intervention, 19 control) ... 2896 pupils were analysed" reports 2896, not 19
GROUP_WORDS = ("intervention", "control", "experimental", "comparison", "treatment", "group", "groups", "arm", "cohort",
               "\u062a\u062f\u062e\u0644", "\u0636\u0627\u0628\u0637\u0629", "\u062a\u062c\u0631\u064a\u0628\u064a\u0629",
               "\u0645\u062c\u0645\u0648\u0639\u0629")


def _in_group_bracket(t, pos):
    """True when this position sits inside a bracket that lists groups, not inside a bracket that states the sample.

    "Participants (N = 250)" states the sample; "(18 intervention, 19 control)" lists two groups inside the study.
    """
    if t.rfind("(", 0, pos) <= t.rfind(")", 0, pos):
        return False
    inner = t[t.rfind("(", 0, pos):pos + 15]
    words = [re.sub(r"[^\w\u0600-\u06ff]", "", w).lower() for w in inner.split()]
    return "," in re.sub(r"[0-9][0-9.,]*", "N", inner) or any(w in GROUP_WORDS for w in words)


GROUP_WINDOW = 4          # how many words a group word may sit from the count it labels
NUM_TOKEN = re.compile(r"^\d[\d.,\u066c]*$")


def _group_count(t, pos, word):
    """True when this number counts a group inside the study rather than the sample.

    A group word labels the count that sits nearest to it with no other number in between, not every count inside the
    window: in "intervention (n = 3) and control schools (n = 2)" the group words label 3 and 2, while in "176 pupils
    (99 intervention, 77 control)" the number between "intervention" and 176 is 99, so 176 is the study's sample and
    not a group size. Reading the window alone, without this test, drops the sample and reports a group as one.
    """
    if _in_group_bracket(t, pos):
        return True
    toks = [(m.group(0).lower(), m.start(), m.end()) for m in re.finditer(r"[\w\u0600-\u06ff]+", t)]
    idx = None
    for i, (_w, a, e) in enumerate(toks):
        if a <= pos < e or a == pos:
            idx = i
            break
    if idx is None:
        return False
    groups = [i for i, (w, _a, _e) in enumerate(toks) if w in GROUP_WORDS
              and not (w == "experimental" and i and toks[i - 1][0] == "quasi")]
    if not groups:
        return False
    near = min(groups, key=lambda g: abs(g - idx))
    if abs(near - idx) > GROUP_WINDOW:
        return False
    numbers = [i for i, (w, _a, _e) in enumerate(toks) if NUM_TOKEN.match(w)]
    seg = t[toks[near][2]:toks[idx][1]] if near < idx else t[toks[idx][2]:toks[near][1]]
    if ')' in seg or ';' in seg:
        return False                  # the bracket that named the groups is closed: this number is outside it
    lo, hi = min(near, idx), max(near, idx)
    return not any(lo < n < hi for n in numbers if n != idx)


def _year_like(n, t, end):
    """A four-digit number in the calendar range, with no participant word after it, is the year the study ran.

    "In 2017 and 2018 however, pupils attending the FYSAK school..." reads 2018 as a sample of 2018 pupils. A real
    sample of 2018 pupils is written "2018 pupils", and the participant word after the number keeps it a count.
    """
    if not (1900 <= n <= 2100):
        return False
    rest = t[end:end + 24].split()
    word = re.sub(r"[^\w\u0600-\u06ff]", "", rest[0]).lower() if rest else ""
    return not (word and _is_participant(word))


# a count the abstract states as the study's whole sample, whatever groups it then splits into:
# "total N = 2,176,039", "The experimental cohort comprised 240 patients (120 in the test group and 120 in control)"
TOTAL_RE = re.compile(r"(?:total\s+(?:n|number|sample)\s*[=:]?\s*|a total of\s+|in total,?\s*|"
                      r"(?:comprised|comprising|included|consisted of|enrolled)\s+)" + "(" + _NUM_TOK + ")")
PARTICIPANT_RE = re.compile(r"^\s*([^\W\d_]+)")


# the phrases that state a total in the abstract's own words, rather than a count a verb happens to precede
EXPLICIT_TOTAL_RE = re.compile(r"(?:total\s+(?:n|number|sample)\s*[=:]?\s*|a total of\s+|in total,?\s*|"
                               r"(?:comprised|comprising|consisted of|enrolled)\s+)")


def _explicit_total(t):
    """True when the abstract states a total itself, before it splits it into arms."""
    return bool(EXPLICIT_TOTAL_RE.search(t))


def _stated_total(t):
    """The count the abstract states as the study's sample, before any split into groups, or 0."""
    for m in TOTAL_RE.finditer(t):
        n = _int_of(m.group(1))
        if n <= 0 or _year_like(n, t, m.end(1)):
            continue
        after = PARTICIPANT_RE.match(t[m.end(1):m.end(1) + 24])
        word = re.sub(r"[^\w\u0600-\u06ff]", "", after.group(1)).lower() if after else ""
        if word and (not _is_participant(word) or word in SITE_WORDS_NORM):
            continue
        if not word and not m.group(0).lower().startswith("total"):
            continue                  # "comprised 240" with nothing after it names no sample
        return n
    return 0


# two arms are one sample: "Fifty-six patients with FMS and 56 controls were included", "80 patients and 40 healthy
# controls", "PE teachers (n=8) and parents (n=8)". One arm is half a study, and a half-study sample is a wrong number.
ARM_RE = re.compile(r"(?:and|plus)\s+(\d[\d,]*)\s+(?:[a-z-]+\s+){0,2}(?:healthy\s+)?controls?\b")
# "Of them, 30 were assigned to the experimental group and 30 to the control group": the second number splits the
# first, so it is not a second arm and adding it doubles nothing but the sample.
SPLIT_RE = re.compile(r"of (?:them|these|whom)|assigned|allocated|randomi[sz]ed|distributed|split into|divided into")
LABEL_N_RE = re.compile(r"\(\s*n\s*=\s*(\d[\d,]*)\s*\)")
WORD_ARM_RE = re.compile(r"(?:and|plus)\s+(?:[a-z-]+\s+){0,3}(?:controls?|control group|comparison group)\b")


# a participant word followed by a verb that takes the people out of the study: "Nineteen pupils were excluded"
DENY_AFTER_RE = re.compile(r"(?<![a-z])(?:were|was|are|is|been|be)\s+(?:[a-z-]+\s+){0,2}"
                           r"(?:excluded|omitted|left out|kept out|dropped|barred|removed|withdrawn|ineligible)\b")


def _in_paren(t, pos):
    """True when this position sits inside brackets: a group listed in brackets is part of the count before it."""
    return t.rfind("(", 0, pos) > t.rfind(")", 0, pos)


def _arms(t):
    """The sizes of the comparison arms the abstract adds to the first one, or () when it states a single sample.

    Only an arm the abstract attaches to a control or a second participant group counts. Anything looser adds
    unrelated numbers together, and an invented total is worse than the single arm it replaced.
    """
    for m in ARM_RE.finditer(t):
        if _in_paren(t, m.start()) or SPLIT_RE.search(t[max(0, m.start() - 90):m.start()]):
            continue                   # "240 patients (120 in the test group and 120 in control)": the total is 240
        n = _int_of(m.group(1))
        if n > 0 and not _year_like(n, t, m.end(1)):
            return (n,)
    labels = []
    for m in LABEL_N_RE.finditer(t):
        n = _int_of(m.group(1))
        if n > 0 and not _year_like(n, t, m.end(1)):
            labels.append(n)
    if len(labels) == 2 and re.search(r"\)\s*and\s+(?:[a-z-]+\s+){0,6}\(", t):
        # "PE teachers (n=8) and parents of children with disabilities (n=8)" names two arms. "(n = 180) or a control
        # group (n = 180)" names the two halves of a stated total, and "group" before the first label says so.
        first = LABEL_N_RE.search(t)
        if first and not re.search(r"group|assigned|allocated|included:", t[max(0, first.start() - 70):first.start()]):
            return (labels[1],)
    return ()


def _phrase_at(t, n):
    """The number as the abstract wrote it, with the word after it."""
    tok = "{:,}".format(n)
    for form in (tok, str(n)):
        i = t.find(form)
        if i >= 0:
            tail = [re.sub(r"[^\w\u0600-\u06ff]", "", w) for w in t[i + len(form):i + len(form) + 30].split()[:1]]
            tail = [w for w in tail if w]
            return (form + (" " + tail[0] if tail else "")).strip()
    return str(n)


def sample_of(text):
    """The sample a study reports, as the abstract writes it: a labelled count, or the number a participant word follows.

    -> {"n": 250, "phrase": "250 pupils"} or {}. A percentage, a year or a site count is never a sample. Both shapes
    are read: "1,200 students" and "N = 250" are the same fact written two ways, and a parser that reads only the
    first leaves the second study looking like one that reports no sample at all.
    """
    t = _norm(text)
    stated = _stated_total(t)
    arms = _arms(t)
    if stated and _explicit_total(t):
        # "A total of 120 patients were included, 60 in the intervention group and 60 in the control group": the
        # total the abstract states itself is the sample, and the arms it then splits into are already inside it.
        return {"n": stated, "phrase": _phrase_at(t, stated)}
    if stated:
        if arms:
            return {"n": stated + sum(arms), "phrase": "%d + %d" % (stated, sum(arms))}
        return {"n": stated, "phrase": _phrase_at(t, stated)}
    counts = []
    for m in WORD_NUM_RE.finditer(t):
        n = _word_number(t, m.start())
        if not n:
            continue
        # "Seventy-seven third-year (S3; 14-15 years) ... pupils who vaped": the participant word can sit a few words
        # after the count, so the lookahead reads up to eight words and stops at another number
        ahead = []
        for w in t[m.end():m.end() + 140].split():
            if w.endswith("."):
                break
            ahead.append(re.sub(r"[^\w\u0600-\u06ff]", "", w).lower())
        ahead = [w for w in ahead if w][:20]
        cut = next((j for j, w in enumerate(ahead) if w in SITE_WORDS_NORM), None)
        if cut is not None:
            ahead = ahead[:cut]        # "Twelve schools and 240 pupils": the site word ends that number's reach
        tail = next((w for w in ahead if _is_participant(w) and w not in SITE_WORDS_NORM), "")
        if tail and not _group_count(t, m.start(), m.group(0)) and not _denied(t, m.start()) \
                and not DENY_AFTER_RE.search(t[m.start():m.start() + 90]):
            counts.append((n, m.group(0) + " " + tail, m.start()))
    for m in SAMPLE_RE.finditer(t):
        tail = re.sub(r"[^\w\u0600-\u06ff]", "", (t[m.end():m.end() + 30].split() or [""])[0]).lower()
        if tail and _is_participant(tail) and tail not in SITE_WORDS_NORM and not _group_count(
                t, m.start(1), m.group(1)):
            n = _int_of(m.group(1))
            if n > 0 and not _year_like(n, t, m.end(1)) and not _denied(t, m.start(1)):
                counts.append((n, m.group(1) + " " + tail, m.start(1)))
    if arms and counts:
        return {"n": counts[0][0] + sum(arms), "phrase": "%d + %d" % (counts[0][0], sum(arms))}
    if len(set(c[0] for c in counts)) > 1:
        return {}          # "Group 1 had 25 pupils and Group 2 had 30": the study reports two samples, not one
    own_label = counts and any(lab.start(2) <= counts[0][2] and counts[0][2] - lab.end(2) < 20
                               for lab in SAMPLE_LABEL.finditer(t))
    if counts and not own_label:
        # a count that a participant word follows is the study's sample, and it beats a labelled count later in the
        # abstract: "176 pupils (99 intervention, 77 control)" is the sample even though "UFSM (n = 19)" comes after.
        # A count that follows its own label is left to the labelled path below, which checks what follows it.
        return {"n": counts[0][0], "phrase": counts[0][1]}
    for m in SAMPLE_LABEL.finditer(t):
        n = _int_of(m.group(2))
        if n <= 0 or _group_count(t, m.start(2), m.group(2)) or _year_like(n, t, m.end(2)):
            continue
        rest = t[m.end(2):].strip()
        word = re.sub(r"[^\w\u0600-\u06ff]", "", rest.split()[0]) if rest.split() else ""
        if word and word.lower() in SITE_WORDS_NORM:
            continue                     # "a sample of 3 schools" is a site count, not a sample of three people
        if word and not (_is_participant(word) or word.lower() in SAMPLE_FOLLOWERS):
            continue                     # "Sample 2 included 40 students" names a sample, not its size
        if rest[:1] and rest[:1] in ".:;,!؟":
            pass
        if arms:
            return {"n": n + sum(arms), "phrase": "%d + %d" % (n, sum(arms))}
        return {"n": n, "phrase": WS_RE.sub(" ", t[m.start(1):m.end(2)]).strip()}
    for m in SAMPLE_RE.finditer(t):
        if _group_count(t, m.start(1), m.group(1)) or _year_like(_int_of(m.group(1)), t, m.end(1)):
            continue
        tail = [re.sub(r"[^\w\u0600-\u06ff]", "", w) for w in t[m.end():m.end() + 40].split()]
        tail = [w for w in tail if w]
        for j, word in enumerate(tail[:2]):
            if word.lower() in SITE_WORDS_NORM:
                break                # "3 schools" counts places, and a school is not a participant however it is spelled
            if not _is_participant(word):
                continue
            # the number has to be the one the participant word counts: an intervening number or a preposition
            # ("45% for 30 pupils") means this number counts something else
            if j == 1 and (tail[0].isdigit() or tail[0] in SAMPLE_STOP):
                continue
            return {"n": _int_of(m.group(1)), "phrase": " ".join([m.group(1)] + tail[:j + 1])}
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
    """The citations for these ids, or nothing at all: a printed line never carries an empty bracket.

    A row whose own citation is empty contributes nothing, so a line built from it does not print "(, )".
    """
    by = {r["id"]: r for r in rows}
    # a citation with no name in it is not a citation: "(, 2021)" tells the reader nothing and looks like a defect
    return "; ".join(str(by[i]["cite"]).strip() for i in ids
                     if i in by and re.search(r"[^\W\d_]", str(by[i]["cite"])))


def _with_cites(text, cites):
    """The sentence with its citations in brackets, or the sentence alone when there is nothing to cite."""
    return "%s (%s)" % (text, cites) if cites else text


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
        cites = _cites(rows, ids)
        if len(ids) >= 2:
            base = ("%s was used in %d of the studies" % (label.capitalize(), len(ids))) if en else \
                ("\u0627\u0633\u062a\u064f\u062e\u062f\u0645 %s \u0641\u064a %d \u0645\u0646 \u0627\u0644\u062f\u0631\u0627\u0633\u0627\u062a" % (label, len(ids)))
            kind = "design_shared"
        else:
            base = ("%s was used by a single study" % label.capitalize()) if en else \
                ("\u0627\u0642\u062a\u0635\u0631 %s \u0639\u0644\u0649 \u062f\u0631\u0627\u0633\u0629 \u0648\u0627\u062d\u062f\u0629" % label)
            kind = "design_single"
        text = _with_cites(base, cites) + "."
        lines.append({"text": text, "kind": kind, "ids": list(ids),
                      "check": {"kind": kind, "design": key, "ids": list(ids)}})
    with_sample = [r for r in rows if r["sample"]]
    # a set where no study reports a sample has no largest sample: the line is left out rather than raised over, so a
    # review of such studies still assembles
    biggest = max(with_sample, key=lambda r: r["sample"]) if with_sample else {}
    if len(rows) >= 2 and biggest:
        base = ("%d of the %d studies report a sample size; the largest is %s"
                % (len(with_sample), len(rows), biggest.get("sample_phrase", ""))) if en else \
            ("%d \u0645\u0646 %d \u062f\u0631\u0627\u0633\u0629 \u0630\u0643\u0631\u062a \u062d\u062c\u0645 \u0627\u0644\u0639\u064a\u0646\u0629\u060c \u0648\u0623\u0643\u0628\u0631\u0647\u0627 %s"
             % (len(with_sample), len(rows), biggest.get("sample_phrase", "")))
        text = _with_cites(base, _cites(rows, [biggest["id"]] if "id" in biggest else [])) + "."
        lines.append({"text": text, "kind": "samples", "ids": [r["id"] for r in with_sample],
                      "check": {"kind": "samples", "count": len(with_sample), "studies": len(rows)}})
    return lines


EMPTY_BRACKETS = re.compile(r"\s*\(\s*[,;]?\s*\)")


def _tidy_cites(text):
    """A line with nothing to cite says it without a bracket.

    Each gap line carries the citations of the studies it is about. When those studies have no citation to print, the
    format string would leave "()" or "(, )" in a delivered sentence, which reads as a defect. This is the last guard
    before the line leaves the function, so no line can carry an empty bracket however it was built.
    """
    return EMPTY_BRACKETS.sub("", str(text or ""))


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
    # a study whose abstract is readable but names no design is not evidence that it used none: the engine simply
    # could not read it. Counting it as "no design" is what turns an unread study into an asserted gap
    unread_design = [r["id"] for r in rows if not r["has_evidence"] or "design" in r["missing"]]
    unread_sample = [r["id"] for r in rows if not r["has_evidence"] or "sample" in r["missing"]]
    # a study the engine could not classify was read only partly, so its silence about a population is not evidence
    unread_any = list(unread_design)
    used = {r["design"] for r in rows if r["design"]}
    absent = [k for k, _a, _e, _w in DESIGNS if k not in used]
    if rows and absent:
        labels = ", ".join(_design_label(k, lang) for k in absent)
        if unread_design:
            text = ("Whether any study in this set used these designs cannot be verified, because %s has no readable "
                    "design: %s (%s)." % (", ".join(unread_design), labels, _cites(rows, ids_all)) if en
                    else "مش قادرين نتأكد إن المجموعة دي استخدمت التصاميم دي ولا لأ، لأن %s مفيش تصميم مقروء فيه: %s (%s)."
                         % ("، ".join(unread_design), labels, _cites(rows, ids_all)))
            kind = "gap_unverified"
        else:
            text = ("No study in this set used any of these designs: %s (%s)." % (labels, _cites(rows, ids_all)) if en
                    else "مفيش دراسة في المجموعة دي استخدمت أي من التصاميم دي: %s (%s)." % (labels, _cites(rows, ids_all)))
            kind = "designs_absent"
        lines.append({"text": text, "kind": kind, "ids": list(ids_all),
                      "check": {"kind": kind, "designs": list(absent), "ids": list(ids_all),
                                "unread": list(unread_design)}})
    samples = [r for r in rows if r["sample"]]
    if samples and all(r["sample"] < sample_ceiling for r in samples):
        ids = [r["id"] for r in samples]
        if unread_sample:
            # the ceiling is only a fact about the studies whose sample was read; saying it about the whole set would
            # assert something the pool does not support for the rest
            text = ("Every study in this set whose sample could be read stayed below %d participants (%s); for %s that "
                    "cannot be verified, because no sample is reported there." %
                    (sample_ceiling, _cites(rows, ids), ", ".join(unread_sample)) if en
                    else "كل الدراسات في المجموعة دي اللي اتقرا حجم عينتها كانت أقل من %d مشارك (%s)، و%s مش قادرين "
                         "نتأكد منها لأن مفيش حجم عينة مذكور فيها." %
                         (sample_ceiling, _cites(rows, ids), "، ".join(unread_sample)))
            lines.append({"text": text, "kind": "sample_ceiling_unverified", "ids": list(ids),
                          "check": {"kind": "sample_ceiling_unverified", "ceiling": sample_ceiling, "ids": list(ids),
                                    "unread": list(unread_sample)}})
        else:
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
            if unread_any:
                text = ("Whether any study in this set covers these populations cannot be verified, because %s could "
                        "not be read as a study: %s (%s)." % (", ".join(unread_any), labels, _cites(rows, ids_all)) if en
                        else "مش قادرين نتأكد إن فيه دراسة في المجموعة دي عن الفئات دي ولا لأ، لأن %s ماتقريش كدراسة: "
                             "%s (%s)." % ("، ".join(unread_any), labels, _cites(rows, ids_all)))
                kind = "gap_unverified"
            else:
                text = ("No study in this set is about any of: %s (%s)." % (labels, _cites(rows, ids_all)) if en
                        else "مفيش دراسة في المجموعة دي عن أي من: %s (%s)." % (labels, _cites(rows, ids_all)))
                kind = "populations_absent"
            lines.append({"text": text, "kind": kind, "ids": list(ids_all),
                          "check": {"kind": kind, "populations": list(absent_pops), "ids": list(ids_all),
                                    "unread": list(unread_any)}})
    for _line in lines:
        _line["text"] = _tidy_cites(_line["text"])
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
        return not unread and not [r for r in rows if "design" in r["missing"]] and \
            design_absent(list(chk.get("designs") or []))
    if kind == "populations_absent":
        return (not unread and not [r for r in rows if "design" in r["missing"]]
                and population_absent(list(chk.get("populations") or [])))
    if kind == "gap_unverified":
        keys = list(chk.get("designs") or [])
        if keys:
            now = [r["id"] for r in rows if not r["has_evidence"] or "design" in r["missing"]]
            stored = list(chk.get("unread") or now)
            return bool(now) and design_absent(keys) and sorted(now) == sorted(stored)
        keys = list(chk.get("populations") or [])
        now = [r["id"] for r in rows if not r["has_evidence"] or "design" in r["missing"]]
        stored = list(chk.get("unread") or now)
        return bool(now) and sorted(now) == sorted(stored) and population_absent(keys)
    if kind == "samples":
        return (len([r for r in rows if r["sample"]]) == int(chk.get("count", -1))
                and len(rows) == int(chk.get("studies", -1)))
    if kind == "sample_ceiling":
        ceiling = int(chk.get("ceiling") or 0)
        got = [r["id"] for r in rows if r["sample"]]
        if [r for r in rows if "sample" in r["missing"]]:
            return False                     # a study's sample is now unread, so the ceiling is no longer a fact
        return sorted(got) == sorted(ids) and all(by[i]["sample"] < ceiling for i in got)
    if kind == "sample_ceiling_unverified":
        ceiling = int(chk.get("ceiling") or 0)
        got = [r["id"] for r in rows if r["sample"]]
        now = [r["id"] for r in rows if not r["has_evidence"] or "sample" in r["missing"]]
        stored = list(chk.get("unread") or now)
        return (bool(now) and sorted(now) == sorted(stored) and sorted(got) == sorted(ids)
                and all(by[i]["sample"] < ceiling for i in got))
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
