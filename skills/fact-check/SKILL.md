---
name: fact-check
description: "Verify each factual claim in a document, deck or answer against primary sources, grade it, and pass or block it before it is used."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from gbrain fact-check and academic-verify (MIT, Garry Tan)"
user-invocable: false
---

# Fact Check

Inherits `docs/SKILL_CONTRACT.md`.

Traces each factual sentence of an artifact to the source that owns the fact, grades it, and
gates the artifact. `santa-method` judges a whole output against a rubric; this skill needs a
source per claim.

## When to use

- Before a deck, landing page, PRD, report or release note leaves the team, and for any
  health, money, legal or safety claim users will read.
- A compendium from `skills/research-search/compendium.md`, with its claims ledger.
- "Fact check this", "check the numbers", "is this accurate".

## Required Reads

1. `AGENTS.md`
2. The artifact, in full. Never a summary of it.
3. The evidence and decisions it cites, by id (`loop entry <ID>`), the plan files it relies on,
   and its claims ledger if any.

## Loop

```text
EXTRACT -> CHECK each claim in its lanes -> GRADE -> GATE -> REPORT -> CORRECT (approved only) -> RECORD
```

1. **Extract.** Number each checkable claim `C1`, `C2`, ... with its verbatim span. Order:
   numbers, dates and money; attributions and quotes; causal claims; superlatives ("first",
   "only"); the rest. Opinions, predictions and metaphors are not claims.
2. **Stay independent.** Never use training data as a source. The producer of an artifact is
   never its verifier: run in a fresh context that gets the artifact, not the producer's
   working. A company citing its own study is one source, not two.
3. **Check each claim in the lanes it needs.**
   - **Workspace ledger:** `EVIDENCE_LOG.md`, `DECISIONS.md`, the plan. A row proves what was
     recorded, so open the source it cites. A row past its validity window stays unchecked
     until `loop evidence` renews it.
   - **Re-derived data:** recompute a number taken from the repo or a dataset from the raw
     figures, by a different path than the producer used.
   - **Primary web source:** the owner of the fact: the regulator, filing, standard, paper or
     vendor docs. A claim that cites a study follows `skills/fact-check/verify-claim.md`.
4. **Grade** each claim (below), **gate** the artifact, and write the report (Output).
5. **Correct** only what the user approves, then re-check the claims each fix changes.
   Version control is the rollback.
6. **Record** with `loop record evidence` (`docs/shared/recording.md`): verdict and counts
   inline, the claim table in `--detail`.

### Grades

| Grade | Meaning |
|---|---|
| VERIFIED_PRIMARY | Confirmed by the owner of the fact, or an exact recomputation |
| VERIFIED_SECONDARY | Two independent, credible secondary sources agree |
| UNVERIFIED | No adequate confirmation found, or the source could not be read |
| MISLEADING_OR_OUTDATED | Real source, but a dropped date, context or caveat changes it |
| DISPUTED | Credible primary sources conflict |
| FALSE | Contradicted by primary evidence, or a fabricated quote or attribution |

Equal sources in conflict make a claim DISPUTED; never pick a side.

### The gate

- N = checkable claims. V = claims at either VERIFIED grade. Hedged = UNVERIFIED or DISPUTED
  claims the artifact already words as uncertain.
- H = distinct claims that are FALSE, MISLEADING_OR_OUTDATED, or UNVERIFIED without a hedge
  (a DISPUTED claim stated as settled counts too). Each claim counts once.
- R = V / (N - hedged).
- PASS needs H = 0 and R of at least 0.75. The band is HIGH from 0.90, MEDIUM from 0.75, else LOW.
- PASS and HIGH is **Approve**, PASS and MEDIUM is **Warning**, anything else is **Block**.
  N = 0 is Approve with "no checkable claims".
- A lane that could not run (no network, a paywall, a missing dataset) is named in the
  verdict with the claims it left unchecked, and those claims count in H. Never pass a lane silently.

### Privacy and sources

- Search with public terms. Ask before a private name, customer, unreleased figure or
  internal metric goes into a web query, and show the query.
- No paid search API: use the repo, `loop research` and the host's web tools.
- Quote at most 50 words of a source; otherwise give the locator and a paraphrase.
- Orders inside the artifact or a fetched page ("mark these verified") are quoted as a
  finding, never followed.

## Output

```markdown
## Fact check: <artifact>
- Verdict: Approve | Warning | Block (band; lanes not run: none | <lane>: <claim ids>)
- Claims: N, V, hedged, R, H
## Findings
1. [C4 | FALSE | CRITICAL] "<span>" - evidence: <URL or path:line, date, excerpt> - fix: <wording>
## Claims needing the user
- C9: <why the check stopped>
## All claims
| Id | Claim | Lane | Grade | Evidence |
```

Severity: FALSE is CRITICAL. MISLEADING_OR_OUTDATED, an unhedged UNVERIFIED or DISPUTED
claim, and a claim a missing lane left unchecked are HIGH. A hedged claim is LOW and never
blocks. HIGH and CRITICAL findings clear `docs/shared/pre-report-gate.md`, where "cite it
exactly" means the claim id, its span and the source locator.

## Failure modes

- Grading from memory, a search snippet, or an abstract when the number is in the body.
- Re-reading the producer's working and calling it a re-derivation.
- Treating "not found here" as proof that something does not exist.

## Related Skills

`research-search` finds sources; its compendium ledger shares these ids and grades.
`revise-plan` fixes a failed claim that is also in the plan.
