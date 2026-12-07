# -*- coding: utf-8 -*-
"""Every guard the engine claims, reverted one at a time, against the suite that has to catch it.

Run it from the tree:
    python3 mutation_checks.py             every mutation
    python3 mutation_checks.py R10 I1      only the labels containing one of these words

Each entry is (label, file, the exact text to revert, the text to put in its place, the suite that must fail). The
harness copies the tree to a scratch directory, applies one revert, and runs one suite there, so the working tree is
never touched. A mutation counts as caught only when the suite fails with a named FAIL line: a suite that crashes is
reported as a dead check, because a guard proven by a traceback is not proven.
"""
import io, os, shutil, subprocess, sys, tempfile
REPO = os.path.dirname(os.path.abspath(__file__))
MUT = [
 # --- second review
 ("R1 cited-claim evidence", "academic/stats.py",
  '        if sig_words and not _evidenced(texts, "sig"):', "        if False:", "t_academic_stats"),
 ("R1 dangling citation", "academic/stats.py",
  "            if not _has_content(body):", "            if False:", "t_academic_stats"),
 ("R1 unparsable number in a cited sentence", "academic/stats.py",
  "                if v is None or round(v, 6) not in pool:",
  "                if v is None:\n                    continue\n                if round(v, 6) not in pool:", "t_academic_stats"),
 ("R1 direction needs a named mean", "academic/stats.py",
  "        named = [m for m in means if m in nums]", "        named = means", "t_academic_stats"),
 ("R2 a site is not a sample (label path)", "academic/litreview.py",
  "        if word and word.lower() in SITE_WORDS_NORM:\n            continue",
  "        if False:\n            continue", "t_prod_litreview"),
 ("R2 a site is not a sample (participant path)", "academic/litreview.py",
  "            if word.lower() in SITE_WORDS_NORM:\n                break",
  "            if False:\n                break", "t_prod_litreview"),
 ("R2 a labelled count needs a participant word", "academic/litreview.py",
  "        if word and not (_is_participant(word) or word.lower() in SAMPLE_FOLLOWERS):\n            continue",
  "        if False:\n            continue", "t_prod_round5"),
 ("R2 Arabic label spelled as written, not normalised", "academic/litreview.py",
  '+ "|".join(re.escape(norm_arabic(w)) for w in AR_SAMPLE_LABELS) +',
  '+ "|".join(re.escape(w) for w in AR_SAMPLE_LABELS) +', "t_prod_litreview"),
 ("R3 population gap from an unread set", "academic/litreview.py",
  "    unread_any = list(unread_design)", "    unread_any = []", "t_prod_litreview"),
 ("R4 Arabic clitics", "academic/stats.py", "        for c in AR_CLITICS:", "        for c in ():", "t_academic_stats"),
 ("R4 clause-scoped negation", "academic/stats.py",
  "    ws = _words(before[cut:])", "    ws = _words(before)", "t_academic_stats"),
 ("R5 from_source refusal re-checked from its own fields", "academic/stats.py",
  '    if res.get("origin") == "from_source":', "    if False:", "t_academic_stats"),
 ("R7 alpha and mu are not licensed", "academic/stats.py",
  'NOT_IN_ALLOWED = {"df", "df2", "rows", "cols", "alpha", "mu"}',
  'NOT_IN_ALLOWED = {"df", "df2", "rows", "cols"}', "t_academic_stats"),
 ("numbers fail closed in the document", "academic/document.py",
  "        out.add(round(float(v), 6) if v is not None else tok)",
  "        if v is not None:\n            out.add(round(float(v), 6))", "t_prod_document"),
 ("stats_block wording", "academic/results.py",
  "اوصف النتيجة بكلامك من غير أرقام", "استخدم الأرقام المحسوبة زي ما هي", "t_prod_results"),
 # --- third pass
 ("a harakat and tatweel stripped before the words are found", "academic/stats.py",
  '    return AR_MARKS.sub("", str(text or ""))', "    return str(text or '')", "t_academic_stats"),
 ("a كلا is not a negation", "academic/stats.py", "    if low in NOT_NEG_AR:", "    if False:", "t_academic_stats"),
 ("a فلم is not exempted from being a negation", "academic/stats.py",
  'NOT_NEG_AR = ("كلا",', 'NOT_NEG_AR = ("فلم", "كلا",', "t_academic_stats"),
 ("b a cited sentence cannot agree with our result (check_text)", "academic/stats.py",
  '        out["compared"] = [m for m, _pos in _agreement(body)]',
  '        out["compared"] = []', "t_academic_stats"),
 ("b the bind gate refuses what the claim rules refuse", "academic/bind.py",
  """    problems = _stats.cited_claim_problems(s, sources, lang, results)
    if problems["reasons"]:""",
  """    problems = _stats.cited_claim_problems(s, sources, lang, results)
    if False:""", "t_prod_bind"),
 ("c the direction words a student writes", "academic/stats.py",
  '              "increase", "increases", "increased",', '              ', "t_academic_stats"),
 ("c more than / less than are directions", "academic/stats.py",
  '    pool = PHRASES_UP if kind == "up" else PHRASES_DOWN if kind == "down" else ()',
  "    pool = ()", "t_academic_stats"),
 ("c a count after more than is not a direction", "academic/stats.py",
  '        if after in WORD_NUMBER_WORDS or re.match(r"\\s*[\\d\\u0660-\\u0669]", tail):',
  "        if False:", "t_academic_stats"),
 ("c not only negates nothing", "academic/stats.py",
  '        if str(w).lower() == "not" and i + 1 < len(ws) and str(ws[i + 1][0]).lower() == "only":',
  "        if False:", "t_academic_stats"),
 ("d the direction word must sit near the subject", "academic/stats.py",
  "                    if any(s in set(ws[max(0, i - 8):i + 9]) for s in subject):",
  "                    if True:", "t_academic_stats"),
 ("d an abstract's opposite direction refuses the claim", "academic/stats.py",
  "                        opposite = True", "                        opposite = False", "t_academic_stats"),
 ("e a number written in words is read in check_text", "academic/stats.py",
  "    out.extend(_word_numbers(text))", "    pass", "t_academic_stats"),
 ("e the oblique tens after a preposition", "academic/claims.py",
  '           "عشرين": 20, "ثلاثين": 30,', '           ', "t_academic_claims"),
 ("e half is a number", "academic/claims.py",
  'EN_FRACTION = {"half": 0.5, "quarter": 0.25, "dozen": 12}',
  'EN_FRACTION = {"quarter": 0.25, "dozen": 12}', "t_academic_claims"),
 ("e million scales", "academic/claims.py",
  'EN_SCALE = {"hundred": 100, "thousand": 1000, "million": 1000000, "billion": 1000000000}',
  'EN_SCALE = {"hundred": 100, "thousand": 1000}', "t_academic_claims"),
 ("e numbers in words count in the document parity", "academic/document.py",
  '    for v in claims.word_numbers_in(str(text or "")):\n        out.add(round(float(v), 6))',
  "    pass", "t_prod_document"),
 # --- fourth pass
 ("1 the coverage rule in check_text", "academic/stats.py",
  '        out["unsupported_words"] = _coverage(body, texts, lang, names)',
  '        out["unsupported_words"] = []', "t_prod_attribution"),
 ("1 a word the abstract does not use is not waved through", "academic/stats.py",
  """        if wl in here or _ar_strip(wl) in here:
            continue""",
  """        if True:
            continue""", "t_prod_attribution"),
 ("1 the verbs that carry a citation", "academic/stats.py",
  '"found", "find", "finds", "reported", "report", "reports",', '"reported", "report", "reports",', "t_prod_attribution"),
 ("2 the group a claim is about", "academic/stats.py",
  "    verdict, why = _side_check(texts, body, lang)", "    verdict, why = (None, None)", "t_prod_attribution"),
 ("2 a different group claiming the same direction", "academic/stats.py",
  '        if other and (other, want) in said:', "        if False:", "t_prod_attribution"),
 ("3 a claim in one script against an abstract in the other", "academic/stats.py",
  """    same = [t for t in texts if _arabic(t) == _arabic(body)]
    if not same:""",
  """    same = [t for t in texts if _arabic(t) == _arabic(body)]
    if False:""", "t_prod_round5"),
 ("4 the hundreds written as one word", "academic/claims.py",
  "        if t in AR_COMPOUND_HUNDREDS:", "        if False:", "t_academic_claims"),
 ("4 three quarters", "academic/claims.py",
  'AR_DENOMINATORS = {"أرباع": 4, "أثلاث": 3}', 'AR_DENOMINATORS = {"أثلاث": 3}', "t_academic_claims"),
 ("4 نصفين is half", "academic/claims.py", '"نصفين": 0.5,', "", "t_academic_claims"),
 ("4 a proportion the abstract never states", "academic/stats.py",
  '        out["vague"] = _vague_proportions(body)', '        out["vague"] = []', "t_prod_attribution"),
 ("4 a denied comparison is never licensed", "academic/stats.py",
  """    for a, k, b in denied:""",
  """    for a, k, b in []:""", "t_prod_round5"),
 ("6 a source number that equals an engine value", "academic/bind.py",
  "        engine_hits = [h for h in engine_hits if claims._value(h) not in own]", "        pass", "t_prod_bind"),
 ("7 the new suite is named in offline.yml", ".github/workflows/offline.yml",
  "t_prod_round5; do", "; do", "t_prod_round5"),
 # --- fifth review
 ("R5 a claim in one language against an abstract in the other", "academic/stats.py",
  "    if not same:", "    if False:", "t_prod_round5"),
 ("R5 a number and the thing it counts", "academic/stats.py",
  "        if not (axes & theirs[v]):", "        if False:", "t_prod_round5"),
 ("R5 labelled groups ranked the other way", "academic/stats.py",
  """    for a, k, b in mine:
        if k == "up" and (a, "up", b) not in theirs:""",
  """    for a, k, b in mine:
        if False:""", "t_prod_round5"),
 ("R5 a citation with no content of its own", "academic/stats.py",
  "    return not _number_pairs(body)", "    return False", "t_prod_round5"),
 ("R5 a sentence that denies what the abstract says", "academic/stats.py",
  '        if any(_asserted(t, "en", kind) or _asserted(t, "ar", kind) for t in texts):', "        if False:",
  "t_prod_round5"),
 ("R5 the verbs that carry a citation", "academic/stats.py",
  '"investigated", "investigate", "investigates", ', "", "t_prod_round5"),
 ("R5b the question's reach stops at its own clause", "academic/stats.py",
  """    clause = " %s " % sentence[clause_start:rel].lower()
    return any(m in clause for m in ASK_MARKERS)""",
  """    clause = " %s " % sentence.lower()
    return any(m in clause for m in ASK_MARKERS)""", "t_prod_round5"),
 ("R5b only for a source whose abstract is in another language", "academic/production.py",
  "        if not text.strip() or stats._arabic(text) == ar:", "        if True:", "t_prod_round5"),
 ("R5b a composed section stands on its own sentences", "academic/production.py",
  "        if self.composed and str(self.text or \"\").strip():", "        if False:", "t_prod_round5"),
 # --- sixth review
 ("R6 a leading decimal point is a number", "academic/claims.py",
  'NUM_RE = re.compile(r"(?<![\\d.,\\u066b])(?:\\d+(?:[.,\\u066b]\\d+)*|[.,]\\d+)(?![\\d])")',
  'NUM_RE = re.compile(r"(?<![\\d.,\\u066b])(?:\\d+(?:[.,\\u066b]\\d+)*)(?![\\d])")', "t_prod_round5"),
 ("R6 a number is read whole", "academic/stats.py",
  "            found.append((float(claims._canon(m.group(0))), m.start(), m.end(), m.group(0)))",
  "            for _piece in re.split(r'[.,\\u066b]', m.group(0)):\n"
  "                found.append((float(_piece), m.start(), m.end(), _piece))", "t_prod_round5"),
 ("R6 an unknown unit is not no unit", "academic/stats.py",
  '                unit = "?"       # a unit the engine does not know is not the same as no unit',
  "                unit = None", "t_prod_round5"),
 ("R6 'same' is not a stop word", "academic/stats.py",
  '    "which", "while", "their", "there", "they", "them", "also", "more", "most", "much", "many", "some", "such",',
  '    "which", "while", "their", "there", "they", "them", "also", "more", "most", "much", "many", "some", "such", "same",',
  "t_prod_round5"),
 ("R6 compose invents a direction", "academic/compose.py",
  '    if not parts:\n        return {"text": "", "fields": f, "source": str((src or {}).get("id") or "")}',
  '    parts.append(("\u0627\u062a\u062c\u0627\u0647: \u0627\u0631\u062a\u0641\u0627\u0639") if lang == "ar" else "direction: up")\n'
  '    if not parts:\n        return {"text": "", "fields": f, "source": str((src or {}).get("id") or "")}',
  "t_prod_round5"),
 ("R6 verify checks the sentence, not the extractor", "academic/compose.py",
  "    said = stats._number_pairs(claims.strip_citations(text))",
  '    said = stats._number_pairs(abstract)', "t_prod_round5"),
 ("R6 verify refuses direction and significance words", "academic/compose.py",
  '    for word in ("\u0627\u062a\u062c\u0627\u0647", "\u062f\u0644\u0627\u0644\u0629", "direction", "significan"):',
  "    for word in ():", "t_prod_round5"),
 ("R6 a ranking the abstract contradicts", "academic/stats.py",
  '        if k == "up" and (a, "up", b) not in theirs:', "        if False:", "t_prod_round5"),
 # --- seventh review
 ("R7 a group named once has no ranking", "academic/stats.py",
  """        between = plain[spans[i][2]:spans[j][1]].lower()
        if any(b in between for b in CLAUSE_BREAKS):
            continue""",
  """        between = plain[spans[i][2]:spans[j][1]].lower()
        if False:
            continue""", "t_prod_round5"),
 ("R7 a lone group needs the abstract's ranking", "academic/stats.py",
  """        if A in paired or i >= len(spans):
            continue""",
  """        if i >= len(spans):
            continue""", "t_prod_round5"),
 ("R7 a design word inside a denial", "academic/litreview.py",
  "    return bool(stats._denied_in(t, pos))",
  "    return False", "t_prod_round5"),
 ("R7 the unit the source put after the number", "academic/stats.py",
  """            after = [w for w, s0, _e in words if s0 >= end]
            nxt = str(after[0]).lower() if after else """"",
  """            after = [w for w, _s2, e2 in words if e2 <= start]
            nxt = str(after[-1]).lower() if after else """"", "t_prod_round5"),
 ("R7 points are a unit the engine reads", "academic/stats.py",
  '    "point": "point", "points": "point", "sd": "sd", "iqr": "iqr", "ci": "ci",',
  '    "sd": "sd", "iqr": "iqr", "ci": "ci",', "t_prod_round5"),
 ("R7 verify checks the units", "academic/compose.py",
  "        if known and not (known & theirs.get(value, set())):",
  "        if False:", "t_prod_round5"),
 ("R7 compose writes the design it read", "academic/compose.py",
  '    if f["design"]:\n        parts.append(DESIGN_LABEL[f["design"]][0 if lang == "ar" else 1])',
  '    if False:\n        parts.append(DESIGN_LABEL[f["design"]][0 if lang == "ar" else 1])', "t_prod_round5"),
 ("R7 verify checks the design word", "academic/compose.py",
  '        if design not in [d.get("key") for d in litreview.designs_in(abstract)]:', "        if False:",
  "t_prod_round5"),
 ("R7 no empty bracket in a review line", "academic/litreview.py",
  "    if len(rows) >= 2 and biggest:", "    if len(rows) >= 2:", "t_prod_round5"),
 ("R7 the note reaches the section text", "academic/production.py",
  '        if int(sec.counts.get(bind.UNSUPPORTED, 0)) and sec.note():', "        if False:", "t_prod_round5"),
 ("R7 a composed section needs its note", "academic/production.py",
  '            if int(c.get(bind.UNSUPPORTED, 0)) and self.note() and self.note() not in str(self.text or ""):',
  "            if False:", "t_prod_round5"),
 ("R7 an unreadable section is counted", "academic/document.py",
  """                except Exception as ex:
                    # a section whose counts cannot be read is counted as unread, never passed over in silence: the
                    # document totals would otherwise look complete while one section was never added
                    c["sections_count_unread"] = int(c.get("sections_count_unread", 0)) + 1
                    c.setdefault("count_errors", []).append("%s: %s: %s"
                                                            % (getattr(s, "key", ""), type(ex).__name__, str(ex)[:80]))""",
  """                except Exception as ex:
                    pass""", "t_prod_round5"),
 # --- eighth review
 ("R8 a denied comparison is not a claim", "academic/stats.py",
  "            if _denied_in(text, spans[k][1]):", "            if False:", "t_prod_round5"),
  ("R8 a contrast word denies the design after it", "academic/stats.py",
  "    for m in CONTRAST_MARKERS + OTHER_STUDY_MARKERS:",
  "    for m in OTHER_STUDY_MARKERS:", "t_prod_round5"),
 ("R8 a design on other studies is not this study's", "academic/stats.py",
  "    for m in CONTRAST_MARKERS + OTHER_STUDY_MARKERS:",
  "    for m in CONTRAST_MARKERS:", "t_prod_round5"),
 ("R8 the denial scope stops at the sentence", "academic/stats.py",
  "        return i + 1\n    return 0", "        return 0\n    return 0", "t_prod_round5"),
 ("R8 two denials cancel", "academic/stats.py",
  """            continue                      # "not X but Y": the contrast ends the reach of this denial
        return True""",
  """            continue
        seen = sum(1 for w2, _a, _b in _words(window) if _is_neg(w2, "en") or _is_neg(w2, "ar"))
        return seen % 2 == 1""", "t_prod_round5"),
 ("R8 a unit the abstract does not give", "academic/compose.py",
  "        if known and not (known & theirs.get(value, set())):",
  "        if known and theirs.get(value) and not (known & theirs[value]):", "t_prod_round5"),
 ("R8 an empty citation is not printed", "academic/litreview.py",
  """    return "; ".join(str(by[i]["cite"]).strip() for i in ids
                     if i in by and re.search(r"[^\\W\\d_]", str(by[i]["cite"])))""",
  '    return "; ".join(str(by[i]["cite"]) for i in ids if i in by)', "t_prod_round5"),
 ("R8 no bracket when there is nothing to cite", "academic/litreview.py",
  '    return "%s (%s)" % (text, cites) if cites else text', '    return "%s (%s)" % (text, cites)', "t_prod_round5"),
 ("R8 a section whose counts are a mapping", "academic/document.py",
  "            if fn is not None:", "            if callable(fn):", "t_prod_round5"),
 ("R8 an unreadable number word", "academic/stats.py",
  """        try:
            numbers = claims.word_numbers_in(wl)
        except Exception:""",
  """        try:
            numbers = claims.word_numbers_in(wl)
        except (TypeError, ValueError):""", "t_prod_round5"),
 # --- ninth review
 ("R9 a word the abstract denies is not offered", "academic/stats.py",
  """            target = denied_pool if _denied_in(t, s0) else pool
            target.add(wl)""",
  """            target = pool
            target.add(wl)""", "t_prod_round5"),
 ("R9 a number the abstract denies is not reported", "academic/claims.py",
  "        if v is not None:\n            out.append((v, stats._denied_number(s, pos)))",
  "        if v is not None:\n            out.append((v, False))", "t_prod_round5"),
 ("R9 a denial never cancels", "academic/stats.py",
  "        return True\n    for m in CONTRAST_MARKERS + OTHER_STUDY_MARKERS:",
  "        return False\n    for m in CONTRAST_MARKERS + OTHER_STUDY_MARKERS:", "t_prod_round5"),
 ("R9 a contrast denies only what is attached to it", "academic/stats.py",
  '        if i >= 0 and "," not in window[i + len(m):] and len(window) - (i + len(m)) <= 25:',
  "        if i >= 0:", "t_prod_round5"),
 ("R9 a question asserts nothing", "academic/stats.py",
  '    if sentence.rstrip().endswith(("?", "\\u061f")):', "    if False:", "t_prod_round5"),
  ("R9 a parenthetical denial does not reach out", "academic/stats.py",
  '        if "," in window[:s0] and "," in window[s0:]:', "        if False:", "t_prod_round5"),
 ("R9 no empty bracket in a gap line", "academic/litreview.py",
  '        _line["text"] = _tidy_cites(_line["text"])', "        pass", "t_prod_round5"),
 ("R9 a number reader that cannot parse a word", "academic/claims.py",
  """    try:
        hits = _word_hits(s)
    except Exception:
        hits = []              # a word form the reader cannot parse is not a number this text reports""",
  """    hits = _word_hits(s)""", "t_prod_round5"),
 ("R6 a group ranking the abstract agrees with", "academic/stats.py",
  "    mine = [c for c in _label_claims(body) if c[2] is not None]",
  "    mine = []", "t_prod_round5"),
 ("R9 a question makes a comparison", "academic/stats.py",
  """            if _asserts_nothing(text, spans[k][1]):
                break""",
  """            if False:
                break""", "t_prod_round5"),
 ("R9 a group only asked about is ranked", "academic/stats.py",
  """        if _asserts_nothing(text, spans[i][1]):
            continue                      # a group only asked about is not a group the study ranked""",
  """        if False:
            continue""", "t_prod_round5"),
 ("R9 a lone group takes its direction from another clause", "academic/stats.py",
  """            if "," in between or any(b in between for b in CLAUSE_BREAKS):
                continue""",
  """            if False:
                continue""", "t_prod_round5"),
 # --- tenth review
 ("R10 a denial reaches past the contrast (words)", "academic/stats.py",
  "            if not _asserts_positively(rest):",
  "            if False:", "t_prod_round5"),
 ("R10 a denial reaches past the contrast (numbers)", "academic/stats.py",
  '    cut = max([window.rfind(","), window.rfind("("), window.rfind(")"), _last_contrast(window)])',
  '    cut = max([window.rfind(","), window.rfind("("), window.rfind(")")])', "t_prod_round5"),
 ("R10 one denied word sends the rest of the sentence to the denied pool", "academic/stats.py",
  "        here = denied_pool if _denied_in(body, s0) else pool",
  "        here = denied_pool if _denied_in(body, s0) else pool\n        pool = here", "t_prod_round5"),
 ("R10 a question inside the sentence is a finding", "academic/stats.py",
  "    return any(m in clause for m in ASK_MARKERS)", "    return False", "t_prod_round5"),
 ("R10 an inverted verb is not a question", "academic/stats.py",
  """    if first in ASK_FIRST:
        cut = sentence.rfind(",", 0, rel)""",
  """    if first in ():
        cut = sentence.rfind(",", 0, rel)""", "t_prod_round5"),
 ("R10 a lone group is not licensed by the abstract's own single", "academic/stats.py",
  "            ranked = any(x == a and kk == k for t in texts for x, kk in _label_singles(t))",
  "            ranked = False", "t_prod_round5"),
 ("R10 a denied comparison is not treated as a lone group", "academic/stats.py",
  "    for a, _k, b in _label_claims(text) + _label_denials(text):",
  "    for a, _k, b in _label_claims(text):", "t_prod_round5"),
 # --- eleventh review
 ("R11 a contrast whose other side denies is released", "academic/stats.py",
  """                # both sides of the contrast deny: the engine cannot place the denial, so it offers neither side
                return True""",
  """                return False""", "t_prod_round5"),
 ("R11 not only denies what follows it", "academic/stats.py",
  """        if str(w).lower() == "not" and idx + 1 < len(words) and str(words[idx + 1][0]).lower() == "only":
            continue""",
  """        if False:
            continue""", "t_prod_round5"),
 ("R11 a subordinate denial reaches the main clause", "academic/stats.py",
  """    if first in SUBORDINATORS:
        cut = sentence.rfind(",", 0, max(0, pos - start))
        if cut >= 0:""",
  """    if False:
        cut = sentence.rfind(",", 0, max(0, pos - start))
        if cut >= 0:""", "t_prod_round5"),
 ("R11 a condition swallows the clause after it", "academic/stats.py",
  """        cut = sentence.rfind(",", 0, rel)
        if cut < 0 or first not in SUBORDINATORS:""",
  """        cut = -1
        if cut < 0 or first not in SUBORDINATORS:""", "t_prod_round5"),
 ("R11 the Arabic contrast needs a space after it", "academic/stats.py",
  "    cuts = [tail.rfind(m) for m in DENIAL_ENDS] + [m.start() for m in DENIAL_END_RE.finditer(tail)]",
  "    cuts = [tail.rfind(m) for m in DENIAL_ENDS]", "t_prod_round5"),
 # --- twelfth review
 ("R12 an unknown verb is taken as an assertion", "academic/stats.py",
  """        if VERB_SHAPE.match(w):
            # a participle used as an adjective""",
  """        if VERB_SHAPE.match(w):
            return True
            # a participle used as an adjective""", "t_prod_round5"),
 ("R12 the contrast clause is read only up to the word", "academic/stats.py",
  "            rest = t[start + s0 + cut:_sentence_end(t, pos)]",
  "            rest = tail[cut:]", "t_prod_round5"),
 ("R12 a design word in a noun phrase is the design", "academic/litreview.py",
  "    return bool(trimmed) and trimmed[-1] in DESIGN_VERBS",
  "    return True", "t_prod_round5"),
 ("R12 a sentence-initial design word needs no verb", "academic/litreview.py",
  "        if after[:1] and after[0] not in DESIGN_VERBS and after[0] not in PREPOSITIONS and after[0] != \"and\":",
  "        if False:", "t_prod_round5"),
 ("R12 every bracketed number is a group count", "academic/litreview.py",
  """    if t.rfind("(", 0, pos) <= t.rfind(")", 0, pos):
        return False""",
  """    if True:
        return True""", "t_prod_round5"),
 ("R12 a year is a reported value", "academic/compose.py",
  "                             if not (not axes and 1900 <= float(v) <= 2100)],",
  "                             if True],", "t_prod_round5"),
 ("R12 a sentence with no number is refused", "academic/compose.py",
  '        return bool(design) and design in [d.get("key") for d in litreview.designs_in(abstract)]',
  "        return False", "t_prod_round5"),
 # --- thirteenth review
 ("R13 a group word labels every number in its window", "academic/litreview.py",
  "    return not any(lo < n < hi for n in numbers if n != idx)",
  "    return True", "t_prod_round5"),
 ("R13 the bracket close does not end the group scope", "academic/litreview.py",
  "    if ')' in seg or ';' in seg:",
  "    if False:", "t_prod_round5"),
 ("R13 a year is a sample", "academic/litreview.py",
  "    return not (word and _is_participant(word))",
  "    return False", "t_prod_round5"),
 ("R13 a comma inside a number lists groups", "academic/litreview.py",
  '    return "," in re.sub(r"[0-9][0-9.,]*", "N", inner) or any(w in GROUP_WORDS for w in words)',
  '    return "," in inner or any(w in GROUP_WORDS for w in words)', "t_prod_round5"),
 ("R13 a labelled count beats a counted sample", "academic/litreview.py",
  "    if counts and not own_label:",
  "    if False:", "t_prod_round5"),
 ("R13 a trial registration is a trial", "academic/litreview.py",
  '      "rct", ',
  '      "rct", "trial", ', "t_prod_round5"),
 # --- thirteenth review (second pass)
 ("R13 the section tag stays glued to the next word", "academic/litreview.py",
  '    s = TAG_RE.sub(" ", norm_arabic(str(text or ""))).lower()',
  '    s = TAG_RE.sub("", norm_arabic(str(text or ""))).lower()', "t_prod_round5"),
 ("R13 the stated total is ignored", "academic/litreview.py",
  "    stated = _stated_total(t)\n    arms = _arms(t)",
  "    stated = 0\n    arms = _arms(t)", "t_prod_round5"),
 ("R13 a quasi design has no label", "academic/compose.py",
  '    "quasi": ("تصميم شبه تجريبي", "quasi-experimental design"),\n',
  "", "t_prod_round5"),
 ("R13 a design word before a design noun is not attached", "academic/litreview.py",
  "    head = next((j for j, w in enumerate(after[:3]) if w in DESIGN_NOUNS), None)",
  "    head = next((j for j, w in enumerate(after[:0]) if w in DESIGN_NOUNS), None)", "t_prod_round5"),
 ("R13 the sentence before the design word is not read", "academic/litreview.py",
  "    seg = t[_st._sentence_start(t, pos):pos]\n    cut = seg.rfind(\",\")",
  "    seg = t[max(0, pos - 45):pos]\n    cut = seg.rfind(\",\")", "t_prod_round5"),
 ("R13 the clause is read only up to its first known verb", "academic/stats.py",
  "        if VERB_SHAPE.match(w):\n            # a participle used as an adjective",
  "        if VERB_SHAPE.match(w):\n            return asserted\n            # a participle used as an adjective", "t_prod_round5"),
 # --- thirteenth review (second half)
 ("R13 a literature review is not a review", "academic/litreview.py",
  '"scoping review", "narrative review", "review of the literature", ',
  '', "t_prod_round5"),
 ("R13 a count written in words is not a count", "academic/litreview.py",
  "    m = WORD_NUM_RE.match(t, pos)",
  "    m = None", "t_prod_round5"),
 ("R13 verify calls the design a check", "academic/compose.py",
  "    design is re-read, not checked.",
  "    design is checked.", "t_prod_round5"),
 ("R13 a design the abstract says is still needed is the design", "academic/litreview.py",
  "    if any(w in FUTURE_WORDS for w in after[:6]):",
  "    if False:", "t_prod_round5"),
]
only = sys.argv[1:] or None
bad = 0
MUT.extend([
 # --- fourteenth review
 ("R14 a particle denies too", "academic/stats.py",
  "        if w not in PARTICLES:\n            continue", "        if True:\n            continue", "t_prod_round5"),
 ("R14 plurals are not verbs", "academic/stats.py",
  r'(ed|\u062a|\u0648\u0627)$")', r'(ed|es|ing|\u062a|\u0648\u0627)$")', "t_prod_round5"),
 ("R14 two arms are one sample", "academic/litreview.py",
  "    if arms and counts:", "    if False:", "t_prod_round5"),
 ("R14 a denied sample is no sample", "academic/litreview.py",
  "                and not DENY_AFTER_RE.search(t[m.start():m.start() + 90]):", "                and True:",
  "t_prod_round5"),
 ("R14 a split inside a total is no arm", "academic/litreview.py",
  '        if first and not re.search(r"group|assigned|allocated|included:", t[max(0, first.start() - 70):first.start()]):',
  "        if first:", "t_prod_round5"),
 ("R14 an arm in a bracket is not an arm", "academic/litreview.py",
  "        if _in_paren(t, m.start()) or SPLIT_RE.search(t[max(0, m.start() - 90):m.start()]):",
  "        if False:", "t_prod_round5"),
])
MUT.extend([
 # --- fifteenth review (F2: the instrument is not the design)
 ("R15 an instrument name is not a design", "academic/litreview.py",
  '    if after[:1] == ["for"] and "(" in t[pos:pos + 90]:', "    if False:", "t_prod_round5"),
 ("R15 a compound noun opening the sentence", "academic/litreview.py",
  "        if after[:1] and after[0] not in DESIGN_VERBS and after[0] not in PREPOSITIONS and after[0] != \"and\":",
  "        if False:", "t_prod_round5"),
 ("R15 a general statement about surveys", "academic/litreview.py",
  "    if after and after[0] in GENERAL_VERBS:", "    if False:", "t_prod_round5"),
 ("R15 a mention inside a prepositional phrase", "academic/litreview.py",
  "    if any(n in word or word in n for n in DESIGN_NOUNS) and before and \\",
  "    if False and before and \\", "t_prod_round5"),
 ("R15 the plural belongs to the token", "academic/litreview.py",
  "    while end < len(t) and t[end].isalpha():\n        end += 1",
  "    pass", "t_prod_round5"),
])
MUT.extend([
 # --- sixteenth review (the -ing denial, the neutral phrasal verb, the stated total)
 ("R16 a denial is caught by its stem", "academic/stats.py",
  "    for v in NEGATIVE_STEMS:", "    for v in ():", "t_prod_round5"),
 ("R16 a phrasal verb that asserts is not a denial", "academic/stats.py",
  '        if i and "%s %s" % (words[i - 1], w) in NEUTRAL_PARTICLES:', "        if True:", "t_prod_round5"),
 ("R16 a participle used as an adjective", "academic/stats.py",
  "            if prev in ADJECTIVE_BEFORE:", "            if False:", "t_prod_round5"),
 ("R16 a stated total wins over the arms", "academic/litreview.py",
  "    if stated and _explicit_total(t):", "    if False:", "t_prod_round5"),
])
MUT.extend([
 # --- the store's switch and the two writers behind the same door
 ("R19 a switch that is not a boolean is not on", "academic/flag.py",
  '    if not isinstance(node.get("enabled"), bool):', "    if False:", "t_engine_flag"),
 ("R19 the switch decides which writer runs", "academic/flag.py",
  "    return build_with_engine if enabled_for(cid, scope, path, reader) else build",
  "    return build_with_engine",
  "t_engine_flag"),
 ("R19 one read per request", "academic/flag.py",
  "    if isinstance(scope, dict) and _BLOCK in scope:", "    if False:", "t_engine_flag"),
 ("R19 the bot asks the store, not the deploy", "bot.py",
  "                _build = engine_flag.pick(pipeline.build, pipeline.build_with_engine, cid)",
  "                _build = pipeline.build", "t_engine_flag"),
])
MUT.extend([
 # --- eighteenth review (a writer failure is a code, not the provider's sentence)
 ("R18 writer failure carries the exception text", "academic/production.py",
  "            sec.writer_error = writer_failure(ex)",
  '            sec.writer_error = "%s: %s" % (type(ex).__name__, str(ex)[:200])', "t_prod_section"),
])
MUT.extend([
 # --- seventeenth review (a hyphenated compound is not a denial)
 ("R17 a compound noun is not a denial", "academic/stats.py",
  '        if t[start + _e:start + _e + 1] == "-" and t[start + _e + 1:start + _e + 2].isalpha():',
  "        if False:", "t_prod_round5"),
 ("R17 a compound noun in the asserting clause", "academic/stats.py",
  '        if low[_e0:_e0 + 1] == "-" and low[_e0 + 1:_e0 + 2].isalpha():',
  "        if False:", "t_prod_round5"),
])
MUT.extend([
 # --- the allowlist: off wins, the list filters, a list that is not ids closes it, and a JSON key is a key
 ("R20 a stored false closes every chat", "academic/flag.py",
  '    if not b or not b.get("enabled"):\n        return False', "    if not b:\n        return False", "t_engine_flag"),
 ("R20 the chat list filters", "academic/flag.py",
  '    chats = b.get("chats") or []\n    if not chats:\n        return True',
  "    chats = []\n    if not chats:\n        return True", "t_engine_flag"),
 ("R20 a chat list that is not ids closes it", "academic/flag.py",
  '        chats = _numbers(node.get("chats"))', '        chats = node.get("chats")', "t_engine_flag"),
 ("R18 a JSON-style key is scrubbed too", "academic/production.py",
  "    s = _JSON_SECRET_RE.sub(_JSON_MASK, s)", "    s = s", "t_prod_section"),
 ("R21 the switch reads the private store, not a local file", "academic/flag.py",
  "    getter = reader or _store_get", "    getter = reader or (lambda p: open(p, encoding=\"utf-8\").read())",
  "t_engine_flag"),
])

for label, rel, old, new, suite in MUT:
    if only and not any(o in label for o in only):
        continue
    d = os.path.join(tempfile.gettempdir(), "mutation-work")
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(REPO, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    p = os.path.join(d, rel)
    s = io.open(p, encoding="utf-8").read()
    n = s.count(old)
    if n != 1:
        print("!! %-58s pattern matched %d times in %s" % (label, n, rel)); bad += 1; continue
    io.open(p, "w", encoding="utf-8").write(s.replace(old, new, 1))
    r = subprocess.run([sys.executable, "-u", suite + ".py"], cwd=d, capture_output=True, text=True)
    fails = [l.split("<-")[0].replace("FAIL", "").strip() for l in r.stdout.splitlines() if l.startswith("FAIL")]
    if r.returncode == 0:
        print("!! %-58s NOT CAUGHT by %s" % (label, suite)); bad += 1
    elif not fails:
        # a suite that dies proves nothing: a guard has to be caught by a named failure, not by a traceback
        print("!! %-58s CRASHED the suite instead of failing it by name" % label); bad += 1
    else:
        print("ok %-58s %s" % (label, fails[0][:70]))
print("mutations not caught or not applied:", bad)
