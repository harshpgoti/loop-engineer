---
name: deployment-plan
description: Writes or refreshes DEPLOYMENT_PLAN.md at loop closeout, reusing prior cloud, LLM, and deployment decisions from plan/main_plan.md, DECISIONS.md, and DOUBTS.md. Use when /plan-loop, /develop-product, or /loop-engine completes, or when deployment planning is needed.
---

# Deployment Plan

Inherits `docs/SKILL_CONTRACT.md`.

Produce a durable deployment plan when planning or development loops complete. Reuse decisions already captured in `plan/main_plan.md` and planning files. Ask the user only for unresolved deployment choices.

## When to use

- At closeout of `/plan-loop` once deployment choices are captured or marked TBD
- At closeout of `/develop-product`
- At closeout of `/loop-engine`
- After `/release-check` when preparing production launch
- When the user asks for deployment planning

## Write

- `DEPLOYMENT_PLAN.md`
- `DOUBTS.md` for unresolved deployment questions
- `HANDOFF.md`
- `.ai/SESSION_LOG.md`

## Questions To Resolve

Ask the user directly when unresolved:

- cloud provider
- single-cloud vs multi-cloud
- production region(s)
- compute model
- database hosting
- LLM provider and model(s)
- embedding provider/model
- agent runtime
- CI/CD platform
- secrets management

## Reuse Rule

If a question was already answered in `DECISIONS.md`, resolved `DOUBTS.md`, `plan/main_plan.md`, or step plans:

1. Reuse the same answer in `DEPLOYMENT_PLAN.md`
2. Mark it under **Confirmed Decisions (Reused)**
3. Inform the user which decisions were reused
4. Do not ask again unless the user wants to change it

If cloud provider, multi-cloud strategy, LLM provider/model, or related deployment choices were already discussed:

- copy the same answer into `DEPLOYMENT_PLAN.md`
- mark it as reused
- inform the user instead of asking again
## Script

### Optional script

```bash
python scripts/deployment_plan.py --source plan
```

Custom workspace:

```bash
python scripts/deployment_plan.py --workspace ../product
```

Then refine the draft with product-specific infrastructure details.

```bash
python scripts/deployment_plan.py
```

Custom workspace:

```bash
python scripts/deployment_plan.py --workspace ../product
```

## Reconcile-first, verify-after (mandatory)

The generator scrapes keywords - it once filled every field with random
mid-sentence fragments from other files. So:

1. Before writing, run `loop plan-reconcile check` and reconcile what it
   reports. A deployment plan drafted on top of dead planning bakes the old
   story into the file every other chain reads.
2. After writing, verify every field traces to a **live** decision id in
   `DECISIONS.md` (no `Status: superseded`, no `plan/RETIRED.md` entry).
3. Never blind-overwrite a hand-maintained `DEPLOYMENT_PLAN.md`: diff first,
   carry its warnings and corrections forward, and keep its `Updated:` stamp
   truthful to the day you reconciled it.

## Closeout Behavior

1. Write or refresh `DEPLOYMENT_PLAN.md`
2. List reused decisions for user confirmation
3. Ask only unresolved deployment questions
4. Record unresolved items in `DOUBTS.md`
5. Mention deployment follow-ups in `HANDOFF.md`

## Output

- `DEPLOYMENT_PLAN.md` path
- Reused decisions count
- Open deployment questions
- User actions required

Return:

1. `DEPLOYMENT_PLAN.md` path
2. Reused decisions
3. Open deployment questions
4. Whether the user must answer now
## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Required Reads

In central-tool setup, read command/skill files from `loop-engineer/`, but read and write product-state files in the registered product workspace.

1. `AGENTS.md`
2. `plan/main_plan.md`
3. `DECISIONS.md`
4. `DOUBTS.md`
5. `memories/MEMORY.md`
6. `plan/PROD-GAP.md`
7. `RELEASE_CHECK.md`
8. relevant `plan/step_*.md`

- `plan/main_plan.md`
- `DECISIONS.md`
- `DOUBTS.md`
- `memories/MEMORY.md`
- `plan/PROD-GAP.md`
- `RELEASE_CHECK.md`
- relevant `plan/step_*.md`
## Loop

```text
READ PRIOR DECISIONS -> REUSE KNOWN ANSWERS -> IDENTIFY OPEN QUESTIONS -> WRITE DEPLOYMENT_PLAN.md -> UPDATE DOUBTS/HANDOFF -> ASK USER IF NEEDED
```

## Continuation

Terminus: **deployment plan current, open questions captured.** Reuse every answer
already in `DECISIONS.md` / `plan/main_plan.md` rather than re-asking, and record
anything still undecided in `DOUBTS.md` so it is tracked - do not end with loose
questions that live only in the chat. Ask the user only for choices that block the
next action. See `docs/CONTINUATION.md`.
