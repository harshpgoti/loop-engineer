---
name: app-driver
description: "Generate and prove a project harness that launches the app, drives mapped user journeys like a user, and captures evidence."
metadata:
  origin: "Loop Engineer; adapted from pstack create-verification-skill, maintain-verification-skill and benny control-adapter (MIT, Lauren Tan)"
user-invocable: false
---

# App Driver

Inherits `docs/SKILL_CONTRACT.md`.

A unit test proves a function; this skill proves the product. It writes a harness that
starts the real app, drives a user journey as a person would, keeps the evidence, and runs
once before it counts as done.

## When to use

- `qa-validation` needs end-to-end proof and the repo has no scripted way to drive the app.
- "Build an e2e harness", "drive the app", "prove it in the real ui", "user journey",
  "verification harness".
- A harness exists but its feature map has drifted from the app (the maintenance pass).

## Required Reads

1. The repo's own start command: README quickstart, package scripts, Makefile, and
   `.loop/dev_config.json`.
2. Existing drivers first: Playwright or Cypress specs, expect or PTY scripts, HTTP
   fixtures, a debug port. Reuse before writing a new one. Use Playwright only if the
   project already has it installed; never install it or a browser. Without it, drive what
   needs no browser and say that visual proof needs a browser driver.
3. `docs/shared/pre-report-gate.md`.

## Loop

```text
SURVEY -> GENERATE -> MAP -> PROVE -> REGISTER
```

1. **Survey the repo, not the user.** Answer from the code: the surface a user touches (web
   UI, CLI or TUI, API, desktop), how it starts, how an agent can drive it, what evidence it
   leaves, and whether two instances can run side by side. Ask only what the code cannot
   show. If the checkout does not build or start, report that exactly before generating.
2. **Generate the harness** in the repo's e2e folder, five parts, each filled from the
   survey, no placeholders:
   - **Launch** from an empty data directory, with migrations and synthetic seed data.
     Ready means usable, not that a port answers.
   - **Doctor**: one read-only check that this instance is ours, the right build, and worth
     driving. Run it first, and again after anything surprising.
   - **Drive** with stable handles from this repo: roles, labels, data attributes, prompt
     strings, routes; coordinates only after a fresh screenshot. Never set internal state or
     call hidden methods to fake a symptom.
   - **Evidence**: the real user path and its side effects (rows written, files created,
     messages queued), saved where cleanup cannot remove it. Redact credentials and
     personal data from screenshots, video and logs. Record each redacted shot with
     `loop bundle shot <feature-id> <png>` (ids from `plan/FEATURE_MAP.md`); review waits
     for one per touched UI feature.
   - **Cleanup**: stop what this run started, by its own pid or session, never by process
     name.
3. **Seed the feature map**: a `features/README.md` index plus one file per user-facing
   feature (start with three to five). Each says how a user reaches the feature, how the
   harness drives it, and the end state that proves it. A journey whose precondition the
   seed data lacks fails and records why. Never weaken a journey to make it pass.
4. **Prove it once**: launch, doctor, drive one mapped feature, capture evidence, clean up,
   then confirm the evidence survived the cleanup. Run cleanup after every failed attempt
   too. A harness that never ran is a draft, not a deliverable.
5. **Register** the harness in the command `test.command` runs in `.loop/dev_config.json`,
   so `loop test` runs it and records the result in the verification ledger.

## Maintenance pass

When the app changes, check each feature file against the source and drive every feature
live once. Sort each gap:

- **doc drift**: the map is wrong; fix the map.
- **harness gap**: the app works but the harness cannot drive it; fix the harness and
  drive it again before keeping the fix.
- **product gap**: the app is broken; report it, and never paper over it in the map.

This pass edits only the harness folder, never product code.

## Control contract for scheduled runs

A scheduled fix job (`skills/issue-triage/SKILL.md`) reproduces a report through this
harness only. The harness must be able to: bring up a named revision with synthetic
accounts and an artifact folder; drive real user actions and return each action with the
state change it caused; read the feature's map entry before driving; and tell the target
app apart from a similar window or a production instance. When any of these is missing, the
repro fails closed and names the missing capability.

`loop explore` walks the features of `plan/FEATURE_MAP.md` that name a Journey, one harness
call a feature, from `.loop/dev_config.json`:
`"explore": {"command": "<argv with {feature} {journey} {base_url} {evidence_dir}>", "timeout_s": 120}`.
The template is split into arguments and never runs through a shell. Each call drives that
one feature's journey against `{base_url}` (staging, never production), writes its evidence
into `{evidence_dir}`, and exits 0 for a pass; any other code, or a timeout, is a failure.
Print why it failed: the last 40 lines, redacted, go into the repro.
The template's first argument is a program: name a script's interpreter first (`python e2e/drive.py ...`).

## Output

```text
## App driver
Surface:     <web | cli | api | desktop> - harness <path> - run by test.command
Proof:       launch <ok> - doctor <ok> - journey <feature> - evidence <path> - cleanup <ok, evidence kept>
Feature map: <n> features - <names>
Gaps:        <doc drift | harness gap | product gap> - <feature or file:line> - <what was done>
Validation:  loop test run <id> - <pass | fail>
```

## Failure modes

Stop and name the setup a person must do when a journey needs production data, a real
account, a paid service, or a dependency outside `.loop/dev_config.json`. Never drive
production: synthetic seed data and disposable accounts only. A journey that would send,
post or spend waits for the user's approval. Rollback is cleanup: stop every process the
run started and remove its scratch data, keeping the evidence; the harness files are a
normal change, reverted with the commit if unwanted. Recovery after a crashed run: run the
harness cleanup, then doctor, before driving again.
