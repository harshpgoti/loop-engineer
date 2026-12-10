# scope - details

Moved verbatim from `skills/scope/SKILL.md` to keep the skill body under 1,000 words.
Read the section a pointer names when the work reaches it.

## Loop

### Rules

- **The `loop` lines in this file are yours to run, never to print.** Report findings,
  not commands. If you catch yourself writing "run `loop scope check`", run it instead
  and report the result. Users only ever see slash commands.
- Resolve the scope, announce it, then act. Exit `2` means ask.
- Write inside the active scope. Crossing into another one requires the user's yes.
- Platform-level work (CI, schema, design system, shared infra) is a **listed choice**,
  never the fallback.
- **Never show the user a `loop` command.** The shell bridge is yours (`docs/INTERNAL_RUNTIME.md`).
  Run it, then report *what it found*. "Run `loop scope check`" is never an acceptable
  answer - run it and say what it said. The only commands a user should ever see are
  slash commands like `/scope` and `/develop-product`.
- **Shared platform is explicit.** Phrases such as `shared platform`, `platform work`,
  or `root plan` resolve to root plan/tasks; they are never a fallback.
- **Never guess which sub-product.** `loop scope resolve` exits `2` when it cannot answer;
  that is an instruction to ask the user, not a soft failure. A forgotten word must never
  become edits to shared CI, database schema, or design-system code.
- **A change needed in another sub-product is a question first.** Locate the impact site,
  ask, then apply it there in the same run..
- **Absorb refuses rather than half-migrates.** Unbound folder, staged writes, an existing
  scope folder, or a decision conflict all stop the run before the first write.
- **The archived workspace is a backup.** `.loop-engineer.absorbed-<date>/` is what the
  absorb replaced. Nothing reads it; delete it once the absorb is verified.
<!-- rules -->

### Script

Internal runtime the **agent** runs (`docs/INTERNAL_RUNTIME.md`). Never print these as
steps for the user, and never ask them to run one:

```bash
loop scope list                       # every sub-product, in dependency order
loop scope show auth                  # one scope: plan dir, code dir, contracts, tasks
loop scope use auth                   # remember it for later commands
loop scope clear                      # forget it, so the next command asks
loop scope new auth --name "Auth and Identity" --code-dir services/auth --map-id 01
loop scope rename auth identity       # folder and every reference, together
loop scope check                      # contract, dependency, gate and cycle findings
loop scope impact auth.session-v1     # who a change to this contract affects

loop scope discover                   # sub-product workspaces that could be absorbed
loop scope absorb ./auth-service --dry-run
loop scope absorb ./auth-service
loop scope absorb --all               # dependency order; stops at the first refusal
```
<!-- script -->

### Which sub-product is this command about?

The user runs **every** command from the main product folder and names the sub-product in
the text:

```text
/plan-loop start working on auth product
/develop-product continue the portal checkout flow
```

So resolution happens inside the command. **You** run this - the user never types it,
and you never re-parse their text yourself:

```bash
loop scope resolve --text "<what the user typed>" --session "<session id>" --remember
```

| Exit | Meaning | What to do |
|---|---|---|
| `0` | resolved scope or explicitly selected shared platform | Print the `banner`, then work in `plan_dir` and `code_dir` |
| `2` | not resolved, or needs confirming | **Ask the user.** Do not proceed |

Order: explicit `--scope`, then the command text, then a `.loop-scope` pointer, then the
remembered scope. Three rules make it safe:

- **Ambiguous never resolves.** Two scopes matched is a question with both named.
- **Remembered is re-confirmed after a break** - a different session, or more than 12
  hours. Within one session it continues silently.
- **Nothing resolved asks**, listing the sub-products *and* shared platform work. Never
  treat "no scope named" as "shared work": that turns a forgotten word into edits to CI,
  schema, or the design system.
- **Shared platform phrases resolve.** `shared platform`, `platform work`, `root platform`,
  `root plan`, and `root tasks` are affirmative root selections, not missing scope names.
<!-- which-sub-product-is-this-command-about -->

### When work in one scope needs a change in another

This is the case the federated design could not handle. Do not switch scope, and do not
queue a note. In the same run:

1. **Locate** the impact site deterministically - `loop scope impact <contract-id>` names
   the provider scope, its plan folder, the contract file, and every live consumer.
2. **Ask the user**, naming exactly what would change:

   > `portal` needs `tenant_id` on the session payload, provided by `auth`
   > (`plan/contracts/auth.session-v1.yml`). This requires a new contract version
   > `auth.session-v2`, one new task in `plan/products/auth/TASKS.yml`, and
   > `AUTH-TASK-011` reopened. Apply this?

3. **Apply on confirmation** - write the contract, tasks and plan in the other scope now.
4. **A no is also an answer.** Record the doubt against the asking scope with what it
   blocks, and leave its task blocked rather than building against a contract that will
   not exist.

The old rule was "authored state never crosses a workspace boundary". Here the protection
is the question, not the boundary.
<!-- when-work-in-one-scope-needs-a-change-in-another -->

### One layout for every sub-product

Root holds platform rows; each scope holds its own under `plan/products/<slug>/`. Keeping
one sub-product's tasks in its own `TASKS.yml` and another's in the root file is the drift
this checks for, and it is invisible without the check: a scope whose rows sit at the root
reports `0/0 done`, so the status you read describes a sub-product that is not the one on
disk. `loop scope check` reports it - `scope-rows-in-root`, `scope-file-stub`,
`gate-undeclared`, `scope-unknown`, `scope-unplanned`, `scope-file-missing`,
`scope-steps-in-root`, `gate-form-split`. See `docs/SCOPES.md` for what each one means.

Fixing one is a **move**, not a rewrite: a row that carries `scope: <slug>` is already read
as that scope's, so relocating it to `plan/products/<slug>/TASKS.yml` changes no count and
no id. Do that when the user asks to tidy the layout, one scope at a time, and say which
rows moved. Rows nothing claims (`scope-unplanned`) need the user to say where they belong -
never infer it from a title.
<!-- one-layout-for-every-sub-product -->

### Absorbing a federated sub-product

A sub-product that still has its own `.loop-engineer/`. The user asks for this in words -
"merge the auth sub-product into main", `/scope absorb ./auth-service` - and **you** run
the runtime below; do not hand them a command list:

```bash
loop scope discover                      # what could be absorbed, in dependency order
loop scope absorb ./auth-service --dry-run
loop scope absorb ./auth-service
```

What happens: the plan becomes `plan/products/<slug>/`; task, gate and doubt ids are
prefixed with the scope and every reference rewritten with them; decisions merge into the
shared `DECISIONS.md` tagged by scope; memory becomes `memories/scopes/<slug>.md`;
sessions fold into `.loop/sessions-legacy.jsonl` carrying their scope (the child is read, never changed); `PARENT_CONTEXT.md`, the watermark and
the finding log are dropped as generated.

Four refusals, all of them before the first write:

- the folder holds no workspace, or no map row binds it (pass `--map-id`)
- staged writes are still pending there
- `plan/products/<slug>/` already exists (pass `--merge`)
- **both plans decided the same topic differently** - the one thing that is never
  auto-merged. Resolve it in `DECISIONS.md`, or pass `--accept-conflicts` to keep both
  sides side by side

A dangling `blocked_by` is recorded as a doubt in the scope, never dropped.

Afterwards the child workspace is **renamed** to `.loop-engineer.absorbed-<date>/`. That
rename is load-bearing: leave the original path intact and every future session run in
that folder silently resolves to the dead workspace instead of the main one. It is also
the backup of what was absorbed - nothing reads it, so delete it once you have verified the absorb.
<!-- absorbing-a-federated-sub-product -->
