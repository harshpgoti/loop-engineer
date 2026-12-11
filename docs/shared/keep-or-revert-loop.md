# Keep-or-revert loop

The one contract for any loop that moves a measurable thing one change at a time: unattended
runs, `continuous-agent-loop`, performance, eval and harness tuning. Skills link here; do not
paste it.

## Before unit 1

Write three things down, and change none of them mid-run:

- **Exit predicate**: a check that passes or fails (tests green, p95 under 200 ms, zero lint
  errors). A duration is not a finish condition: "work on it for 4 hours" gives nothing to check.
- **Attempt floor**: the fewest units to try before a plateau may end the run, so neither a lucky
  early win nor an early stall decides it.
- **Budget** the user approved: iterations, wall clock and USD. In an unattended run it is the
  job's budget.

Then build the harness: one repeatable command that prints the measure, sampled enough to clear
the noise (a median of several runs, not one). Record a baseline and a green run of the gate, the
tests that must keep passing. Prove the harness is sensitive: make a deliberate regression, see
the measure move, revert it. Then freeze the harness.

## Each unit

1. Read the decision log.
2. State one hypothesis that names a mechanism ("the config load blocks first paint, defer it"),
   not "try something".
3. Make the smallest change that tests it, and measure on the real artifact, never on a mock or
   a self-report.
4. Keep the change only if it beats the noise with the gate green. Otherwise revert it fully:
   `git restore -- <paths>` (or `git checkout -- <paths>`). A tweak that "might help" is reverted.
5. Commit a kept change locally through `/commit`, naming each path with `--path`; never `-A`.
   In an unattended run, where the job's allow list has `git add` and `git commit` but not
   `/commit`, run `git add -- <paths>` and then `git commit -m "<message>" -- <paths>`.
6. Append one row, kept or reverted.

## The decision log

A tab-separated file at `.loop/decisions.tsv` of the working tree. In an unattended run that is
the run worktree (`<worktree>/.loop/decisions.tsv`); the runner copies it into the run folder at
the end. Outside the worktree, the main workspace's `.loop/runs/` folders (run folders, reports,
locks) belong to the runner: never write there by hand.

```text
id	hypothesis	change	before	after	delta	tests	verdict	note
```

- `verdict` is `VERIFIED` (beat the noise, gate green, kept), `NOT VERIFIED` (reverted) or
  `INCONCLUSIVE` (a gap inside the noise, or no measurement; reverted). INCONCLUSIVE is never a
  pass: say so in the row and in the report.
- Append only. A wrong row gets a new row that supersedes it; never edit history.
- Cells stay on one line: strip tabs and newlines, and prefix a cell that starts with `=`, `+`,
  `-` or `@` with a `'`, so a spreadsheet never runs it as a formula.

## Plateaus and stops

- Inside the attempt floor, a stall calls for a new hypothesis, not a stop.
- After the floor, a plateau earns ONE change of approach: a new category of hypothesis, a
  combination of near-misses, a fresh read of the source. A second plateau is a dead end: stop
  and park it with what was tried (a doubt, in an unattended run).
- Never change the predicate or the harness mid-run. A harness that turns out wrong is a stop,
  fixed in its own change before the loop starts again.
- When a pass comes too easily, suspect the observation first: check that the harness still
  measures the real artifact.
- A spent budget is a stop, reported NOT VERIFIED with the best state reached.
- Only the predicate met is a VERIFIED finish.

## Delivery and report

Commits stay local. Any push or PR goes through the runner (`loop run`, which delivers a
`loop/auto/` branch or a draft PR) or needs the user's approval.

Report: the predicate and target, baseline to final with the delta, units run (kept and
reverted), each kept change in one line, the log path, the final verdict, and the next idea worth
trying.

Adapted from pstack/skills/poteto-mode/playbooks/{hillclimb,autonomous-run,eval}.md, pstack/skills/figure-it-out/SKILL.md and pstack/skills/show-me-your-work/SKILL.md (pstack, MIT); see THIRD_PARTY_NOTICES.md.
