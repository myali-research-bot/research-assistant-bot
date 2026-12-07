# The production engine

The part of the academic engine that writes the research itself, rather than only checking its references. Every
sentence it prints is bound to a verified source, and what cannot be bound is refused with a written reason.

Nothing here is wired into `bot.py` or `pipeline.py` yet: the live path is untouched.

## The rule the whole engine rests on

A sentence reaches a document only when the engine can account for it:

| status | meaning | printed |
| --- | --- | --- |
| `supported` | the cited source's own abstract carries every number the sentence asserts | yes |
| `unchecked` | bound to a verified source that has no abstract, and the sentence asserts no number | yes, and counted |
| `unsupported` | a number the cited source never reports | no |
| `uncited` | no citation at all | no |
| `unknown_source` | any citation in the sentence matches no work in the verified pool | no |
| `engine_number` | the sentence carries a value the engine computed itself | no |

The pool itself is decided by `verify.py`, the same gate the reference list uses (DOI registered, record matches the
work, retraction gate). A work that failed it never reaches the writer, so it cannot be cited by accident.

## Modules

- `evidence.py` - the text a verified record actually carries (Crossref JATS, OpenAlex inverted index), and an empty
  string when the registry holds no abstract. Never a summary, never a guess. A registry whose call raised is
  recorded as a failure, not as a registry that answered, and an abstract a finder hands back is used only when its
  DOI is the DOI the gate verified.
- `pool.py` - discovery (`refs.find_references`) plus the registry gate plus evidence -> the sources a writer may see.
  A verified work with no abstract still enters, with empty evidence, so its claims come back `unchecked`.
- `bind.py` - sentence-level binding and the statuses above. Every citation in a sentence has to resolve, not just
  one of them; a sentence carrying a value the engine computed itself may not cite a source at all (the engine prints
  its numbers in its own sentences), which is what stops the student's t and p from being read as a published
  study's finding. A section that leaks an engine number into the writer's own prose is recorded as `contaminated`
  in its manifest, which is a fact about how the writer worked; the sentences are still judged one by one, because a
  leaked number can never reach a reader and the misleading case is a sentence with no number at all, which is what
  `check_text` is for. A cited sentence also describes the cited study and nothing else: one that says the study
  agrees with, is in line with or confirms the research's own result is refused, because the abstract cannot support a
  comparison with the student's own numbers. The rule is not a list of forbidden phrases: every content word of a
  cited sentence has to be a word of the cited abstract, or that word with its clitics off, or that word with an ending
  on it, apart from a short list of verbs that carry the citation (found, reported, studied, examined, showed,
  according) and the words that carry a claim, which are checked against the abstract's meaning instead. "echoes",
  "mirrors", "presents", "replicates" and "identical" are on no list and cannot pass. A sentence that claims a
  proportion ("most", "the majority", معظم) is refused unless the abstract states it.
- `production.py` - `produce_section()`: prompt with the rules and only the verified sources, bind the answer, one
  repair pass with the refused sentences and the reason for each, drop what still fails, return a `Section` with
  counts and a JSON manifest.
- `litreview.py` - the studies side by side (design each abstract evidences, sample it reports - `250 pupils`,
  `1,200 students` and `N = 250` are all read), the comparison of approaches, and the gaps. Every computed line
  carries its check and is recomputed before printing; a study whose abstract could not be read, or whose abstract
  names no design or no sample, turns an absence into an "unverified gap" that names it instead of an assertion.
  A sample is a count of people: "a sample of 3 schools" is three places, in the labelled form and in the
  number-plus-participant form alike, and the Arabic labels are matched in the spelling the normaliser produces
  (حجم العينه), which is the spelling the text actually has.
- `stats.py` - the tests above `dist.py`, the guards that stop a test running on data that cannot carry it,
  `verify()` (recompute before printing; a NaN, an edited refusal reason or a provenance claim with nothing behind it
  fails it, and a `from_source` refusal is re-checked through `from_source` so its reason can be printed),
  `check_text()` (a number in the engine's own sentence is the engine's; anywhere else it has to be a value the engine
  computed; in a sentence that cites a source both the numbers and the claim words - significance, direction - have to
  be in that source's own abstract, a citation with nothing around it is refused, an unparsable number is refused and a
  number written in words is read as the number it is (خمسين في المائة, half, 1.2 million, two thirds), a sentence that
  says the study agrees with this research is refused, and a direction is checked only against the mean the sentence
  names in a t test, where a sign means something; in a cited sentence the direction word has to sit near the thing the
  sentence is about in that abstract, and an abstract that puts the opposite direction there refuses the claim; a
  claim that names a group (control, experimental, boys, girls, ضابطة, تجريبية, بنين, بنات) is checked against what the
  abstract says about that same group, and an abstract that gives the higher score to the other group refuses it; the
  group and claim words are read in both languages, so an Arabic sentence citing an English abstract is judged on the
  same terms, while word-for-word form cannot be compared across scripts and is not asked to be),
  `from_source()` (an effect size recomputed
  from values a study reports, only when its abstract reports them as those values - a mean as a mean, an SD as an
  SD, an n as an n - and only then does the sentence say "recomputed from the reported values").
- `results.py` - the results section: the statistical sentences are the engine's, the writer only discusses them and
  is filtered against them; with no data set the section says so and no test is invented.
- `document.py` - the sections assembled in order, one source list, the originality guard (`integrity.overlap`) run on
  the whole assembled text, and parity between the Arabic and the English document built from one verified material
  set: same sections, same works cited, and the same numbers and results claimed in each one. The verdict is bound to
  the hash of the text it was given for, and the document must cite nothing outside the material passed in.

## Calling it

```python
from academic import http, pool, production, litreview, results, stats, document

sources, report = pool.gather(topic, queries, want=8, net=http.shared())
intro = production.produce_section(topic, production.label("intro", "ar"), sources, production.llm_writer())
review = litreview.review(topic, sources, "ar", writer=production.llm_writer())
res = results.produce_results_section(topic, [stats.t_test(a, b)], sources, production.llm_writer())
doc = document.assemble(topic, [intro, review, res], lang="ar", material=sources)
doc.deliverable(), doc.manifest()
```

`stats` needs the research's own data. With none, `produce_results_section` returns a section that says the test
could not be run, calls no writer, and is not deliverable.

## Tests

`t_prod_evidence.py`, `t_prod_pool.py`, `t_prod_bind.py`, `t_prod_section.py`, `t_prod_litreview.py`,
`t_academic_stats.py`, `t_prod_results.py`, `t_prod_document.py` - all offline, no model key, no network, and all
named in `.github/workflows/offline.yml`.

## Not built here

- No wiring into `bot.py`, `pipeline.py`, or the Word/PDF builders.
- The reference list is still formatted by the existing path (`refs.fmt_apa`, `modD`); the document carries the
  sources with their DOIs and does not render them itself.
- Originality is measured against the retrieved abstracts only, which is what the bot already owns. It is not a
  plagiarism database and the record says so.
