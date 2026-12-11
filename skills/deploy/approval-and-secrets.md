# Deploy Approval, Cost Cap and Connection Secrets

> Loaded by `skills/deploy/SKILL.md` before the approval ask, and whenever a deploy needs
> a database or service URL.

## The approval covers one plan

A yes approves one chain, one environment and one source. It is never a standing
permission, and the scripts enforce that.

1. Before creating anything, run `loop verify stage deploy --env <env>`. With no approval
   on record it parks a deploy action bound to the chain id, the environment and the
   source fingerprint, prints its id, and exits 1. Nothing ran.
2. Put that id in the single approval ask, with the resource plan, the cost and the
   fingerprint.
3. After the user's yes, run `loop pending approve <id>`. Then create and record each
   resource.
4. Run `loop verify stage deploy --env <env>` again. It finds the approval, checks the
   inventory rows (or `--evidence <file>` for an update), and marks the action done with
   the ledger id. A retry with the same binding counts that done record, so it does not
   ask again.

The approval is void when anything it is bound to moves:

- **The source changed.** The fingerprint differs, so verify parks a fresh action. Ask
  again and show the new fingerprint.
- **A newer deploy was parked** for the same environment. The older proposal is rejected
  as `superseded by <id>`.
- **It is older than 7 days.** It expired; verify parks a fresh one.
- **The run is unattended.** `loop pending approve` and `loop pending reject` both refuse.
  Verifying deploy parks no deploy action. In the job's chain deploy comes after the job's
  `stop_at`, so verify answers not yet and parks nothing. In a chain without that stage it
  leaves a note for a person (action `other`, subject `deploy <env>`) that approves nothing.
  Either way they run `loop verify stage deploy --env <env>` in an attended session, which
  parks the action to approve.

## An optional cost cap

When the user gives a spend limit, record it under that environment in
`DEPLOYMENT_PLAN.md` as `max USD per month: <n>` before the ask, and repeat it in the ask.
The cap counts every live resource in the environment, including any a retried or resumed
deploy already created: add up the estimates from `loop cloud list --env <env>` first. A
resource that would cross the cap is not created. Stop, report what exists, and ask. With
no cap, the estimates in the ask are what the user agreed to; a resource that costs
materially more is a new ask.

## Connection URLs by variable name

A database or service URL usually carries a password, so it is a secret.

- Ask the user to put it in an environment variable, or the provider's secret store,
  without pasting it into the conversation.
- Every command, plan line, inventory row and report names the variable (`DATABASE_URL`),
  never its value. When a tool can read the URL from a named variable, use that over
  passing it as an argument: arguments show up in process lists and shell history.
- A missing variable is a Stop Condition. Name it and say how to set it; never invent,
  echo or log a value.
- Starting a container or creating a database is its own line in the approval ask.
- Changing a database engine is a migration with its own plan and approval, never a
  configuration switch.

Adapted from gbrain/skills/{maintain,postgres-adopt}/SKILL.md (gbrain, MIT); see THIRD_PARTY_NOTICES.md.
