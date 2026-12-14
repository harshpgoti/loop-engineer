# Work Chain

> Loaded by `skills/loop-engine/SKILL.md` when the session manifest has a `## Chain`
> block.

Session start routed the user's words to ordered stages of at most three skills each.
Each closes only on evidence that `loop skills chain` re-derives from the ledger, the
verdict files and the source fingerprint.

## Read the block

`CHAIN:` and `STAGE:` give the route and the first open stage, `- Request:` the matched
words, and `- Mode:` plan (stages follow the develop-product phase files and build only
the focus tasks) or plan-free. Stage states: done (with its evidence id), current,
pending, skipped, not offered, blocked. `- Ignored:` lists words the router did not act
on; repeat them in the report. A ship request on a chain with no deploy stage (issue-triage
never deploys) shows once, on the `- Request:` line:
`ship asked - <chain> has no deploy stage, run /deploy after`; offer `/deploy` after. When
`- Request:` says `also matched: <recipe>`, ask the user in one line which they meant
before stage 1 (`automation`, beside a named skill and a
schedule phrase such as "every morning": run it now, or set up a job). `- On demand` names
other matched skills: load one only when a stage needs it.

A menu instead of a `CHAIN:` line means nothing matched: present it, recommended option
first, and stop - Stop Condition 4 (numbered in `docs/CONTINUATION.md`). Re-run session
start with the recipe name picked (`fix-bug`, not `2`) or new words.

First copy the stages into your todo list, one item each, and keep it current.

## Run each stage

1. Load only its skills (Skills column) and, in plan mode, its phase file (File column).
2. Work to its exit, running every command yourself (`AGENTS.md` #13).
3. Record the evidence with the stage's own command, then `loop verify stage <stage>`
   with any flag from the table's last column. It checks the exit and records the
   evidence id: exit 0 done, 1 not yet, 2 blocked or refused.
4. Re-read `loop skills chain` for the derived state. Never declare a stage done
   yourself.

A stage whose State says it asks (approval or consent) stops once before it runs: Stop
Condition 2. Commit only when a stage lists `commit`; never push.

In an unattended run (only `loop run` starts one), nobody answers an ask: follow
`skills/loop-engine/unattended.md`, which parks the step instead of stopping on it. Every
stage after the job's `stop_at` shows as skipped
(`stop_at <stage>: a person carries on from here`), and verifying one answers not yet and
parks nothing.

| Stage | Closes when | Evidence from |
|---|---|---|
| implement | plan-free: source changed and `plan/CHAIN_SPEC.md` has the acceptance list; plan mode: focus tasks at `review` or later | the diff |
| diagnose | a red `loop test` after the chain start, then a source change | `loop test`; `--evidence <repro log>` when no test reproduces it |
| test | a green run for the current source | `loop test`, plus `loop verify done <task>` in plan mode; `--waiver "<why>"` only when tests cannot run, plus `--override-red "<the user's words>"` over a red run |
| review | `plan/CODE_REVIEW.md` newer than the green run, last line Approve or Warning; with a review provider, `plan/REVIEW.md` from `loop review` on the current source. Either verdict must be newer than `.loop/evidence/<chain>/BUNDLE.md` for the current source, and a UI change needs a screenshot or an attended waiver | `loop bundle write`, then `loop review` with a review provider, else a fresh reviewer |
| security | `plan/SECURITY_REVIEW.md` last line Approve or Warning; a high `loop check` finding is Block | a fresh reviewer |
| deploy-prep | no release blockers | `loop release-check` |
| deploy | inventory rows for the environment, created since the chain start | the deploy skill; `--env <env>`, plus `--evidence <file>` for an update |

Other stages close on their skill's own result; measure, ops and docs-write take
`--evidence <file>`.

### Plan-free implement

Write `plan/CHAIN_SPEC.md` before any code: the request in one line, then
`## Acceptance` with numbered, testable lines (`AC-1`, `AC-2`; an empty section does not
count), then `## Decomposition`, the checkpoint, one item each:

- **Blocking first steps** - what must land before anything fans out.
- **Independent workstreams** - disjoint files or layers that can run in parallel.
- **Shared mutable state** - split the target; serialize only for a real invariant.
- **Smallest safe decomposition** - if one worker is best, say why.

An item that does not apply stays, as `n/a: <reason>`. Plan mode with no task covering
the request runs `loop feature new`, then plan-loop's spec-clarify, spec-checklist and
task-compiler phases first.

## Review and security run fresh

Their verdicts count only from an agent that did not write the code: a fresh subagent,
or a separate session where the tool has none.

- Before the review, after the green run: for a UI change, screenshot each touched
  feature whose UI is yes in `plan/FEATURE_MAP.md` through app-driver and record it with
  `loop bundle shot <feature> <png>` (no browser driver: ask the user for an attended
  `loop bundle waive-visual "<why>"`). Then `loop bundle write` (`--catch` also runs the
  new tests without the change). Re-write it after any new shot.
- Its brief's first line is "Read AGENTS.md and <the stage's skill files> before
  anything else".
- Its reading list starts with `.loop/evidence/<chain>/BUNDLE.md`, which counts as part
  of the diff: `loop bundle write` builds it from records. A missing proof in the bundle
  is a finding.
- It gets only the diff, the acceptance list (`plan/CHAIN_SPEC.md` or the task) and `CONTEXT.md` - never
  your reasoning.
- The verdict file's last line is Approve, Warning or Block alone
  (`docs/shared/approval-criteria.md`), outside any code fence; `Verdict: Approve`
  counts. A line starting with Block blocks; INCONCLUSIVE, `Approve with comments` or no
  verdict leaves the stage open.

## Block and re-open

Inside a chain, Block halts the stage, not the chain: fix the finding and the stage
re-runs fresh. Any source change re-opens test, review, security and deploy-prep; run
them again in order. A stage that fails (a Block or a red run) on more than 2 sources is
Stop Condition 5: stop with the findings and what each round tried
(`docs/shared/stop-rollback.md`). It holds until the user answers; `loop skills chain
--clear` or a new request starts over. The report lists every Block finding and its fix.
At the review stage, record each Block finding's mistake once, whether it is in
`plan/CODE_REVIEW.md` or in a review provider's `plan/REVIEW.md`:
`loop correct "<mistake>" --class <slug> --source review`. A fresh code reviewer records its
own; record a provider's yourself. Outside a chain, Block halts for the user.

## Deploy

- Only when the block offers it; otherwise report it as an offer ("say ship it to
  deploy", or `/deploy` when the Request line says so).
- A bare "ship it" mid-chain continues the chain: a build chain gains deploy-prep and
  deploy and keeps its evidence. The deploy and release-prep recipes add review when no
  Approve covers the current source.
- The deploy skill's single approval ask carries the chain summary: chain id,
  environment, provider, fingerprint, test evidence id, review and security verdicts,
  release-check state, skipped stages and any red-run override, quoting the user's
  words, and the approval id that `loop verify stage deploy --env <env>` printed. End
  the turn there: Stop Condition 2. Record the user's yes with
  `loop pending approve <id>`; it holds for that source only.
- An unattended run never deploys: deploy shows as skipped. In the job's chain it comes
  after `stop_at`, so verifying it answers not yet and parks nothing; in a chain without
  the `stop_at` stage, verifying it leaves a note for a person (action `other`) that
  approves nothing; they run `loop verify stage deploy --env <env>` attended.
- "ship it" asks for the stage; it never answers the approval. Only the user's reply to
  the ask does, for the environment, provider and fingerprint it showed, in the same
  session. A "yes", "ok", "proceed" or "continue" that opens a session resumes the
  chain, never approves: ask again with the current fingerprint and environment.
- The `- Deploy target:` environment is a proposal: put it as a question; the user
  names the environment. Prod only when the user named it; never an environment the
  request excluded.

## Skip, clear, new request

- Skip or clear only when the user asks:
  `loop skills chain --skip <stage> --reason "<their words>"`, or
  `loop skills chain --clear`. Implement, test and review cannot be skipped.
- A new request mid-chain: re-run
  `loop session-start --command /loop-engine --tool <tool> --text "<new words>"`.
  The old chain moves to `previous_chain`; "continue" or "yes" keeps it.
- The same words resume the chain unless it is complete or older than
  `resume_max_days` (7); then a new chain starts, and `- New chain:` names the old one.
- Context running out is Stop Condition 6: the next session start resumes at the
  derived stage.

## Report

End with the reply the block's `- Report at the end:` line sets, from
`loop skills chain`: the chain id, one line per stage (state, skills loaded, evidence
id), offers for stages not run, and any Stop Condition that fired.
