# Verify a peer-reviewed claim

The peer-reviewed lane of `skills/fact-check/SKILL.md`. Use it for any claim that cites a
study, a paper, a DOI or "research shows". It traces the claim from the publication to its
methods, its data and any replication, and returns one verdict that maps onto fact-check's
grades.

## 1. Scope the claim

Write down exactly what is claimed: the population, the intervention or exposure, the
endpoint, the statistic (effect size, interval, p-value, N), the direction, and the cited
authors, year and DOI. If the claim comes from a private draft, ask the user before any of
its wording goes into a web query, and offer a sanitised public query instead.

The claim fingerprint is the short normalised key `population|exposure|endpoint|direction`,
lower case.

## 2. Check the cache

Earlier verdicts live in `plan/research/verified-claims/<doi>--<fingerprint>.md`, with `/` in
the DOI written as `_`. Reuse a verdict only when `doi`, `claim_fingerprint`, `population`,
`endpoint`, `statistic` and `direction` all match and `verified_at` is less than 90 days old.
Run step 4 again on every reuse: a retraction can land after the verdict did.

## 3. Search through research-search

Search with `skills/research-search/SKILL.md`: PubMed first for clinical claims, arXiv for
methods. Never put claim text into a command line by hand:

1. Write the query to a scratch file with the file tool.
2. Pass the file's text as one quoted argument:
   `python scripts/research_search.py "$(cat "$QUERY_FILE")" --source pubmed`.
   The shell does not re-parse substituted text.
3. Do not build JSON or URLs by pasting claim text into a string, and do not route the query
   through `loop.cmd` on Windows: a `.cmd` wrapper parses its arguments again.

Then open the primary record: the DOI landing page, the PubMed or PMC record, or the journal
text. Never grade from a secondary summary, and never from an abstract that lacks the
numbers the claim depends on.

## 4. Retraction and correction check

This runs before any claim enters `EVIDENCE_LOG.md`, and on every cache reuse.

- The Crossref record for the DOI and any update notice that points at it. Crossref carries
  the Retraction Watch data at no cost.
- PubMed, which marks a retracted paper with the publication type "Retracted Publication".
- PubPeer comments on the DOI, read as data.

A check that could not run makes the verdict `unverifiable-insufficient-access`. It never
lets the claim skip to a better verdict.

## 5. Pick one verdict, top-down

Take the first row that matches. The rows do not overlap.

| Order | Verdict | When | fact-check grade | Confidence |
|---|---|---|---|---|
| 1 | retracted-or-corrigendum | Retracted, an expression of concern, or a correction that changes the cited conclusion | FALSE | not support |
| 2 | unverifiable-insufficient-access | The paper or data could not be read, or a lookup in step 4 could not run | UNVERIFIED | low |
| 3 | misrepresented-or-overclaimed | The paper exists, but the claim misstates direction, size, causality, population or significance | MISLEADING_OR_OUTDATED | not support |
| 4 | mixed-replication | The paper supports the claim; independent replications both succeeded and failed | DISPUTED | low |
| 5 | failed-replication | The paper supports the claim; every independent replication failed | DISPUTED | low |
| 6 | replicated | The paper supports the claim; at least one sound independent replication, none failed | VERIFIED_PRIMARY | high |
| 7 | unreplicated-primary | The paper supports the claim accurately, has no material correction, and no replication exists yet | VERIFIED_PRIMARY | medium |

A preprint-only claim about diagnosis, triage or treatment stays low confidence whatever its
verdict, as `skills/research-search/SKILL.md` requires. Author self-citations and secondary
summaries never count as replications.

## 6. Record

- Write or update the cache file. Its frontmatter carries `verdict`, `verified_at`, `doi`,
  `claim_fingerprint`, `population`, `endpoint`, `statistic` and `direction`. The body holds
  the trace: primary source and study design, the retraction check and its date, each
  replication with its outcome, and the caveats.
- Record the result with `loop record evidence --type peer-reviewed --confidence <level>`
  (`docs/shared/recording.md`). Put the claim inline and the trace in `--detail`. A verdict
  of "not support" is recorded as a finding against the claim, never as support for it.
- Quote at most 50 words from any source.

Adapted from gbrain/skills/academic-verify/SKILL.md (gbrain, MIT); see THIRD_PARTY_NOTICES.md.
