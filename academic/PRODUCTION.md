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
| `unknown_source` | the citation matches no work in the verified pool | no |

The pool itself is decided by `verify.py`, the same gate the reference list uses (DOI registered, record matches the
work, retraction gate). A work that failed it never reaches the writer, so it cannot be cited by accident.

## Modules

- `evidence.py` - the text a verified record actually carries (Crossref JATS, OpenAlex inverted index), and an empty
  string when the registry holds no abstract. Never a summary, never a guess.
- `pool.py` - discovery (`refs.find_references`) plus the registry gate plus evidence -> the sources a writer may see.
  A verified work with no abstract still enters, with empty evidence, so its claims come back `unchecked`.
- `bind.py` - sentence-level binding, the statuses above, and `strip_engine_numbers()`: numbers the engine computed
  itself are not claims about the cited source, so they leave the sentence before the source gate reads it.
- `production.py` - `produce_section()`: prompt with the rules and only the verified sources, bind the answer, one
  repair pass with the refused sentences and the reason for each, drop what still fails, return a `Section` with
  counts and a JSON manifest.
- `litreview.py` - the studies side by side (design each abstract evidences, sample it reports), the comparison of
  approaches, and the gaps. Every computed line carries its check and is recomputed before printing; a study whose
  abstract could not be read turns an absence into an "unverified gap" that names it instead of an assertion.
- `stats.py` - the tests above `dist.py`, the guards that stop a test running on data that cannot carry it,
  `verify()` (recompute before printing), `check_text()` (no number in the prose that no computation produced, no
  significance claim nothing supports), `from_source()` (an effect size recomputed from values a study reports, only
  when its abstract carries them).
- `results.py` - the results section: the statistical sentences are the engine's, the writer only discusses them and
  is filtered against them; with no data set the section says so and no test is invented.
- `document.py` - the sections assembled in order, one source list, the originality guard (`integrity.overlap`) run on
  the assembled text, and parity between the Arabic and the English document built from one verified material set.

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
