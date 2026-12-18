---
name: deploy
description: "Deploy to the chosen cloud with approval, recording every resource created, what it serves, and how to remove it."
metadata:
  origin: "Loop Engineer; approval bound to one plan, an optional USD cap and connection URLs by variable name adapted from gbrain maintain and postgres-adopt (MIT, Garry Tan)"
---

# Deploy

Inherits `docs/SKILL_CONTRACT.md`.

Two jobs, the second making the first safe to repeat: **deploy** to the cloud
`DEPLOYMENT_PLAN.md` chose, and **record** every resource with what it serves, so a
temporary environment can be found and removed later.

The expensive failure is not a failed deploy. It is a `dev` environment created months
ago, where nobody can tell which resources were the experiment.

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Required Reads

1. `AGENTS.md`
2. `skills/develop-product/phases/deploy.md`
3. `DEPLOYMENT_PLAN.md` - provider, region, compute, database, environments
4. `plan/CLOUD_INVENTORY.md` - what already exists
5. `plan/PROD-GAP.md` - launch blockers still open
6. The deployment decisions (`loop entry <ID>`)
7. `skills/security-compliance/SKILL.md`, `skills/cicd-release/SKILL.md`
## Loop

```text
SESSION-START -> RESOLVE SCOPE -> READ TARGET -> PLAN RESOURCES -> **ASK** -> CREATE + RECORD EACH -> VERIFY -> REPORT
```

### Rules

- Never write a credential into the inventory, the plan, the logs, or the report.
- `prod` deploys stop on any open launch blocker in `plan/PROD-GAP.md`.
- **`dev` is temporary; `prod` and `staging` are not.** Teardown covers dev only.

### Script

Internal runtime the **agent** runs (`docs/INTERNAL_RUNTIME.md`) - run them, report what
they say, never print them as steps for the user:

```bash
loop cloud summary                    # what exists, per environment
loop cloud list --env dev
loop cloud add --env dev --provider aws --service RDS --resource denial-db-dev \
  --purpose "denial engine database" --scope denial --region ca-central-1 \
  --teardown "aws rds delete-db-instance --db-instance-identifier denial-db-dev"
loop cloud mark R-004 deleted
loop cloud teardown                   # dev resources that have outlived their reason
loop cloud orphans                    # live resources with no purpose recorded
```

### This is part of the build chain

`/develop-product` reaches this phase itself once the release gate passes and the plan
names a real provider with an unrecorded environment; "lets deploy this" and `/deploy`
route to the same place. So read the inventory first, or a deploy request creates a
second copy of what exists.

### Never deploy from memory

CLIs, IAM shapes and service defaults change often enough that a remembered command is a
liability. **Read the provider's current docs before running any command**, and cite
them:

| Provider | Documentation |
|---|---|
| AWS | `docs.aws.amazon.com` - service guide plus the CLI reference for the exact subcommand |
| Google Cloud | `cloud.google.com/docs` and the `gcloud` reference |
| Azure | `learn.microsoft.com/azure` and the `az` reference |
| Others (Fly, Render, Vercel, Cloudflare, Supabase, …) | that provider's own current docs |

Unreachable documentation is a Stop Condition. Name the step; never improvise - an
invented flag creates a real resource, or a real outage.

### The order that matters

1. **Target** from `DEPLOYMENT_PLAN.md`. `TBD` provider or region means that plan is
   unfinished - run it first rather than choosing for the user.
2. **Environment** stated explicitly - `dev`, `staging`, `prod`. Never inferred; a
   chain's proposal is asked; the user names it.
3. **Existing resources** from `loop cloud list --env <env>`, so a re-run updates.
4. **Plan every resource** with purpose and rough cost, then ask once, in one message.
5. **Create and record one at a time**, immediately - never batched at the end. A
   deploy that fails halfway is when the inventory matters most.
6. **Verify** each serves: endpoint answers, migrations ran, logs clean.
7. **Report** with inventory ids, naming the dev resources as temporary.

### Recording

Every `loop cloud add` field is required:

| Field | Why |
|---|---|
| `--purpose` | The question the inventory exists to answer; a row without it is a resource nobody can attribute |
| `--scope` | Which sub-product it serves. Blank means platform-wide |
| `--env` | Decides whether it is temporary - `dev` is, `prod` and `staging` are not |
| `--teardown` | The command that removes it, captured while you still know it |

Recording is idempotent on `(env, provider, resource)`, so a retry updates the row.
**Never record a secret** - a parameter's name is fine, its value is
not (`AGENTS.md` #6).

### Approval is not optional

External, costly, not fully reversible: a Stop Condition every time (`AGENTS.md` #5).
Ask once:

> Deploying `denial` to **AWS dev**: ECS `denial-api-dev` (API, ~$15/mo) and RDS
> `denial-db-dev` (database, ~$13/mo), both listed for teardown. Proceed?

Never create first; never ask per resource. Record the yes: `loop pending approve <id>`,
the id `loop verify stage deploy --env <env>` printed, for this source only.
Unattended runs never deploy. What voids an approval, a USD cap, and URLs by variable
name: `approval-and-secrets.md`.

### Answering "what can I delete?"

`loop cloud teardown`, `orphans` and `summary` answer this.

- Only `dev` is ever suggested; `prod` and `staging` are excluded by construction,
  because guessing about production is unacceptable when the action is deletion.
- Staleness is judged on **age**, not on whether work "seems" done.
- Deleting is its own Stop Condition: list what would go, with each purpose, and ask.
- After a confirmed deletion, `loop cloud mark <id> deleted` - the row stays, because
  that a resource existed and was removed is history.

### Failure mid-deploy

Report what was **already created**, with inventory ids. Never roll back automatically -
deleting is a Stop Condition in both directions. Say what exists and ask.

## Continuation

Terminus: the environment is deployed, verified, every resource recorded. Cascades -
verify, report the inventory, continue to closeout in the same run.

**Stop Conditions**, named when one fires: approval to create, before the first resource;
approval to delete; a missing credential, named with how to provide it and never invented;
unreachable provider docs for a step about to run; a `TBD` provider or region, needing the
deployment-plan phase first; an open launch blocker when the target is `prod`.

## Output

1. Environment and provider deployed to
2. Every resource created - inventory id, purpose, cost estimate
3. Verification result per resource
4. Dev resources flagged temporary, with how to remove them
5. Anything awaiting a human, and which Stop Condition it is
