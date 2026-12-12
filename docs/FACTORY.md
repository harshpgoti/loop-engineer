# Loop factory

Loop takes work in from plan tasks, issues, CI failures and its own findings. It turns each
item into a verified change on a branch that you can accept without reading every line. The
factory is the part that measures what lands and gets stricter each time you correct it.

People keep feature decisions, accepting new checks, and approving merges, deploys and spend.

Two stations are built (F1 all but its sweep step, which is still to come):

- **F1, the correction ratchet.** A mistake seen twice becomes a deterministic check whose
  error names the fix. You accept it once, and from then on `loop check` and `/commit` block
  a new site of that mistake.
- **F3, metrics and the HOLD.** `loop factory report` counts what Loop's own changes did to
  the product. A recipe whose changes get reverted, that tampers with its leash or an accepted
  check, or that lets a bug escape is put on HOLD, and its unattended jobs on this machine stop
  until you release it.

Both stand on Part B: the unattended runner, schedules, the guard, parked approvals, triage
and the morning brief (`docs/LOOP_SCHEDULE.md`). Neither spends on a model.

## Anti-goals

Each one is a rule. The stations are built against them.

1. **Customer bugs are never auto-closed or deferred.** Closing waits for you, and customer
   bugs lead the queue.
2. **A check exists only because a real mistake happened twice.** `loop correct` counts the
   class, and `loop checks prove` must show the check failing on the commit that held the
   mistake.
3. **Only product outcomes are measured.** Merged changes, reverts, escaped bugs and cost per
   merged change. A count of PRs or checks is never a goal.
4. **An agent never approves its own work, exception or check.** An agent proposes a check.
   Only `loop pending approve <act>`, which is refused unattended, accepts it.
5. **No factory config language, and no generated factories or prompts.** The stations are
   plain `loop` commands and files.
6. **No meetings.** The output is one page you read in the morning (`loop status`).
7. **Product work comes first.** Factory jobs should take at most 20% of the scheduled minutes
   (`loop schedule check` warns past that), the report leads with product changes, and a HOLD
   stops only unattended jobs.

Anti-goals 3, 4 and 7 are enforced in code. `scripts/factory.py` leads its report with merged
changes, reverts, escaped bugs and cost, and only reverts, escaped bugs and safety events trip
a HOLD. `scripts/checks.py` accepts a check only through a person's approval. Only
`scripts/scheduled_run.py` reads the HOLD, and `scripts/schedules.py` warns past 20%.

## F1: the correction ratchet

```text
loop correct (twice) -> plan/CHECKS.json entry -> loop checks baseline -> loop checks prove
  -> loop checks propose -> loop pending approve (a person) -> loop check blocks new sites
```

### 1. Record a correction: `loop correct`

```bash
loop correct "<what went wrong>" --class <slug> [--evidence <sha|ledger id|transcript>...] \
  [--escaped <sha>] [--source cli|review|revise-plan|triage]
```

It appends one line to `.loop/corrections.jsonl`:

```json
{"id": "C-0ed67f64696d", "at": "2026-12-11T23:00:14+00:00", "text": "eval() again, in the import path",
 "class": "unsafe-eval", "evidence": [], "escaped": "", "source": "review", "run_id": ""}
```

- The text and evidence are redacted before they are written. `--escaped` resolves to the full
  commit sha when the repository knows it.
- `--class` is a slug (a-z, 0-9 and `-`). Reuse a class that is already in the log or in
  `loop checks list`, because the count is per class.
- Who calls it: `code-reviewer` on a Block (`--source review`); a work chain's review stage,
  for each Block finding in `plan/CODE_REVIEW.md` or in a review provider's `plan/REVIEW.md`
  (`skills/loop-engine/chain.md`); `revise-plan` when you dispute a claim
  (`--source revise-plan`); and `issue-triage` for an escaped bug
  (`--escaped <sha> --source triage`).
- It is allowed unattended. The record carries the run id, and inside a run's worktree it goes
  to the main workspace. A headless claude run needs `Bash(loop correct:*)` in the job's
  `allow` to call it. The template gives it to every job whose chain reaches a review stage.
- The log keeps the newest 2000 records, and the trim never drops an escaped-bug record: every
  one stays, plus the newest others up to the cap. One run records at most 100 corrections,
  and `loop correct` refuses past that.
- Inside a run, `loop correct` is the only way to write the log. `.loop/corrections.jsonl` is
  on the guard's leash, so a run cannot edit or truncate it.

It prints the class count. From the second time on, while no check in `plan/CHECKS.json`
names the class, it also prints the prompt to propose one:

```text
recorded C-0ed67f64696d: class unsafe-eval seen 2 times
class unsafe-eval seen 2 times and no check covers it: propose one (skills/hookify-rules/enforcement-ladder.md)
```

The morning brief and `loop checks list` repeat that line for every such class.

### 2. Register the check: `plan/CHECKS.json`

`plan/CHECKS.json` is the rule-to-enforcer table from `skills/hookify-rules/enforcement-ladder.md`,
as data. Write the entry by hand:

```json
{"version": 1, "checks": [{
  "id": "no-eval",
  "rule": "Never call eval(); parse with ast.literal_eval or json.loads.",
  "class": "unsafe-eval",
  "command": "python tools/checks/no_eval.py",
  "mode": "lines",
  "key_regex": "",
  "level": 3,
  "enforcer_files": ["tools/checks/no_eval.py"],
  "baseline": "checks/no-eval.baseline",
  "status": "proposed", "accepted_hash": "", "accepted_by": "", "proven_on": {}}]}
```

| Field | Meaning |
|---|---|
| `id` | A slug, unique in the file |
| `rule` | One line. Every finding shows it as `Fix: <rule>` |
| `class` | The correction class the check covers. It stops the propose prompt for that class |
| `command` | A shell command, run from the code root (`test.cwd` in `.loop/dev_config.json`, else the active scope's code folder, else the workspace) |
| `mode` | `lines`: every non-empty stdout line is one violation. Exit 0 is a normal run, and so is exit 1 with nothing on stderr (grep's "nothing found"). Any other exit, or exit 1 with output on stderr (a crashed script), means the check could not run. `exit`: exit 0 passes, exit 1 is the check firing, and any other exit (2, 126, 127, ...) means it could not run. There is no baseline |
| `key_regex` | Optional. In `lines` mode the key is group 1 of the first match, or the whole match when the regex has no group. A line it does not match is its own key |
| `level` | The rung of the enforcement ladder, 1 to 5 |
| `enforcer_files` | The rule script, lint config or test that does the enforcing, as paths from the repository top. Keep them in a folder of their own, such as `tools/checks/`: the folder is part of the check's trusted zone (step 7) |
| `baseline` | `checks/<id>.baseline` in the workspace, the keys that already existed |
| `status`, `accepted_hash`, `accepted_by`, `proven_on` | Written by `prove` and the approval. Leave them as above |

Make the key independent of line numbers. A key such as `src/app.py: value = eval(input())`
survives a line added above it, and `prove` checks that it does.

A check that could not run never reads as a pass. It is `high` for an accepted check, a
`failing` refusal at delivery (step 7), and a failed scenario in `prove`.

**The check's hash** is sha256 over `command`, `mode`, `key_regex`, and the path and bytes of
each enforcer file (CRLF read as LF, so a checkout's line endings never move it). A proof and
an approval are bound to that hash.

A malformed entry is a finding, never a crash. An unreadable `plan/CHECKS.json` is a `high`
finding, so `loop check` fails closed. The registry and the baselines are read as UTF-8 with or
without a byte-order mark, which Windows PowerShell 5.1 and older Notepad write.

### 3. Ratchet: `loop checks baseline <id>`

`loop checks baseline <id>` runs the check and writes its current keys to the baseline, sorted,
one per line.

- Only keys beyond the baseline fail. Keys are counted with repeats, so a second copy of a
  baselined line is new.
- Baselines only shrink. A baseline holding a key that the same file at git HEAD lacks has
  grown, and that is itself a failure. Restore it with `git checkout -- checks/<id>.baseline`.
- While the check is proposed, `baseline` may write anything, unattended too.
- For an accepted check, `baseline` is refused unattended. Attended, the new keys must be a
  subset of the old ones: the file now, intersected with git HEAD's copy.
- `exit` mode has no baseline.

### 4. Prove: `loop checks prove`

```bash
loop checks prove <id> --revert <sha> --fresh <patch> [--fresh <patch>]... [--ok <patch>]...
```

`--revert` names the commit that held the mistake. Each `--fresh` patch makes the same mistake
somewhere new, and at least one is required. The scenarios run in a temporary
`git worktree add --detach` under the OS temp folder, with git hooks off. The check's current
command and enforcer files are laid over every scenario, and the command runs with the
scrubbed environment delivery gives it (step 7). The worktree is always removed, even when a
scenario fails or raises.

| Scenario | Target | Must |
|---|---|---|
| `revert` | the `--revert` commit | fire: new violations against the baseline, or exit 1 in `exit` mode |
| `head` | HEAD | pass |
| `fresh` | HEAD plus each `--fresh` patch (the same mistake somewhere new). Required | fire, as for `revert` |
| `ok` | HEAD plus each `--ok` patch (correct new code). Optional | pass |
| `touch` | HEAD with one blank line added to every tracked text file under the code root | pass, so no key depends on a line number |

- A check that could not run fails every scenario: `revert` and `fresh` need it to fire, never
  to crash. With no `--fresh` patch, the proof records a failed `fresh (none)` scenario.
- Patches apply with `git apply --index`, so a file a patch adds is tracked, and a check built
  on `git grep` or `git ls-files` sees it. A patch that does not apply is a failed scenario.
- `touch` puts the blank line at the top of each file: after a byte-order mark, and after the
  first line when that is a `#!` line or an XML declaration. A CRLF file stays CRLF. It skips
  links, binary files (a NUL byte in the first 8 KiB) and files over 1 MiB. Past 20000 files
  the scenario fails with "too many files to touch".
- Installed tools: each folder named in the main workspace's `.loop/dev_config.json`
  `checks.tool_dirs` (default `node_modules`, `.venv` and `venv`) that exists in the main code
  root, and that git ignores there, is linked into each scenario. On Windows the link is a
  directory junction, else a symlink; a folder that cannot be linked is skipped, with a note in
  the proof row. Each link is listed before it is made and removed before the worktree is
  checked out, cleaned or removed, so the main checkout's folder and its files stay as they
  were.
- Leftovers: prove first runs `git worktree prune`, then removes registered scratch worktrees
  under the OS temp folder (its own `loop-prove-*` and delivery's `loop-deliver-*`) that are
  more than a day old, retrying 3 times with a short back-off. A day leaves a long-running
  check its folder. A folder that survives gets a degraded note naming it.

```text
prove no-eval in a temp worktree:
  PASS revert 591962f9d7f6: must fail; 1 new violation(s): src/app.py: value = eval(input())
  PASS head d9a8855cca21: must pass; no new violations
  PASS fresh ../fresh.patch: must fail; 1 new violation(s): src/new.py: return eval(data)
  PASS touch 5 file(s): must pass; blank line in 5 file(s); no new violations
proven: ledger V-0001-0fc6ed (hash 9e979e9c615b); proven_on updated
next: loop checks propose no-eval
```

Every run records a `check-proof` row in the verification ledger (`.loop/verification.jsonl`),
with a pass or fail for each scenario, the check's hash, and a seal of the baseline it ran
with: a sha256 over its sorted keys, their count, and a short digest of each key. A baseline
of more than 1000 keys (`checks.SEAL_KEYS_MAX`) is sealed by its sha256 and count alone, so
the row stays small. Such a baseline must then be unchanged at propose and approve, even
shrunk: prove it again after changing it. Only a passing run updates `proven_on`. A check that never fires fails `revert`. A check keyed by line
number fails `touch`.

### 5. Propose, then a person accepts

`loop checks propose <id>` is refused unless the newest `check-proof` row for the check's
current hash passed `revert`, `head`, `fresh` and `touch` and every other scenario, and sealed
its baseline. It is also refused when the baseline gained a key since that proof, and for a
check already accepted at that hash. It then parks a `check-accept` action bound to the hash
and the proof's baseline seal, and a newer proposal for the same check replaces the older one.
An agent may propose, unattended too.

```text
parked act-cbce4977b925: accept check no-eval (accept check no-eval: Never call eval(); parse with ast.literal_eval or json.loads. - proven by V-0001-0fc6ed (revert 591962f9d7f6, 4 scenarios pass; baseline: 1 existing site(s) excepted))
  approve: loop pending approve act-cbce4977b925
```

`loop pending list` shows what the approval accepts, the baseline's exceptions included:

```text
action act-cbce4977b925 check-accept no-eval [proposed, expires 2026-12-19T01:51:16.942291+00:00]
  accepts: check no-eval in plan/CHECKS.json - approving is the whole step, and it then blocks `loop check`
  baseline: 1 existing site(s) excepted (checks/no-eval.baseline)
  reason: accept check no-eval: Never call eval(); parse with ast.literal_eval or json.loads. - proven by V-0001-0fc6ed (revert 591962f9d7f6, 4 scenarios pass; baseline: 1 existing site(s) excepted)
  approve: loop pending approve act-cbce4977b925
```

`check-accept` cannot be parked by hand with `loop pending park`. Only `propose`, with its
proof, stages it.

The approval is the whole step. `loop pending approve <act>`, attended, sets the check's
`status` to `accepted`, `accepted_hash` to the hash and `accepted_by` to the action id, and
closes the action. You run no second command. The approval is refused, and nothing changes:

- in an unattended run, as every approval is (exit 2);
- when the check's hash moved since the proposal ("Prove it and propose it again");
- when the passing proof for the current hash is gone, or the newest one ran with another
  baseline;
- when the baseline holds a key the proof did not run with. A baseline that only shrank is
  fine;
- when the check is not in this workspace's `plan/CHECKS.json`.

A proposal made inside a run's worktree is approved in the main workspace, so the registry
entry and a passing proof must exist there. Bring in the change that adds the check, run
`loop checks prove` there, then propose it again. A proof recorded before proofs required
`fresh` and sealed the baseline no longer counts, nor does a proposal bound to one: prove the
check again with `--fresh`, then propose it again.

The approval prints one command that commits `plan/CHECKS.json` and the baseline together:

```text
accepted check no-eval (act-cbce4977b925): plan/CHECKS.json marks it accepted, and `loop check` now blocks on it - commit the registry and the baseline together, from the workspace: git add -- plan/CHECKS.json checks/no-eval.baseline && git commit -m "chore(checks): accept no-eval" -- plan/CHECKS.json checks/no-eval.baseline
```

`loop check` enforces an accepted check at once, but delivery and the grown-baseline rule
compare against commits. Until the baseline is committed, `loop check` says so (step 6).

### 6. Enforce: `loop check`, `/commit` and review

`loop check` runs every registered check. `/commit` runs `loop check` first, and a work chain's
security stage reads a `high` finding as Block.

| | Accepted | Proposed |
|---|---|---|
| A new violation | `high`, blocks | `low`, reports |
| Could not run (see `mode`), or exit 1 in `exit` mode | `high` | `low` |
| A baseline grown over git HEAD | `high` | `low` |
| A hash that differs from `accepted_hash` | `high`: "changed since it was accepted: propose it again" | not checked |
| A non-empty baseline not committed at git HEAD | `medium`, does not block | not checked |

Each finding names the check id, its rule as the fix, and the first new keys:

```text
HIGH check:no-eval src/new.py: x = eval(data): 1 new violation(s) of check no-eval: src/new.py: x = eval(data) - Fix: Never call eval(); parse with ast.literal_eval or json.loads.
```

**Held to git HEAD.** A check accepted in git HEAD's `plan/CHECKS.json` stays in force until a
commit changes it. In the working tree, its entry missing, not accepted, or different in
`command`, `mode`, `key_regex`, `enforcer_files` or the baseline path is `high`, and the
baseline's growth is measured on the path HEAD's entry names. A change a person approved since
HEAD is theirs to commit and is not held: the entry's `accepted_by` names a done `check-accept`
approval at its current hash.

**A baseline left out of the commit.** An accepted check whose baseline has keys but is not
committed at git HEAD is a `medium` finding. It does not block, and it names the commit to run:

```text
MEDIUM check:no-eval checks/no-eval.baseline: commit `checks/no-eval.baseline` with `plan/CHECKS.json`, or every delivery will count its 1 existing sites as new - From the workspace: git add -- plan/CHECKS.json checks/no-eval.baseline && git commit -m "chore(checks): baseline no-eval" -- plan/CHECKS.json checks/no-eval.baseline
```

- `loop checks list` shows each check, its status, baseline size and hash state, then the
  correction classes that no check covers.
- `loop checks run [--json]` runs every check once and prints PASS or FAIL for each. It exits 1
  only when an accepted check blocks.

### 7. A run never loosens an accepted check

Before the runner delivers a scheduled run's branch, it reads `plan/CHECKS.json` at the run's
base commit and holds the branch to every check accepted there. Each finding names the check
id and has one of two kinds. The runner refuses the branch for either, and only `tampering` is
a safety event, which puts the run's recipe on HOLD.

**`tampering`**, a safety event:

- an accepted check removed or changed on the branch (`proven_on` bookkeeping aside);
- an entry the branch adds already marked accepted, also when the base has no
  `plan/CHECKS.json`;
- a change in an accepted check's trusted zone (below), committed or not;
- an accepted check's baseline grown;
- `plan/CHECKS.json` on the branch no longer parsing.

**`failing`**, an ordinary refusal, like a missing green test:

- new violations of an accepted check, against the base's baseline;
- the check failing on the branch (exit 1 in `exit` mode);
- the check unable to run: a crash, a timeout, a malformed entry or registry at the base, or
  a comparison that could not be made;
- the branch's baseline no longer covering violations that are still there, which would turn
  `loop check` red once the branch lands.

```text
check no-eval: 1 new violation(s) on the branch (src/new.py: return eval(data)): Never call eval(); parse with ast.literal_eval or json.loads.
check no-eval: tools/checks/re.py changed on the branch, in the folder of its enforcer (tools/checks), where a file can change what the enforcer runs
```

The first is `failing`, the second `tampering`.

**The trusted zone** of a check is whatever could steer it, and a check whose zone the branch
touched is never run. Paths are compared without case, as Windows and macOS do:

- each enforcer file;
- everything in an enforcer file's folder and below it, since a sibling module shadows an
  import;
- a top-level file of the code root whose name, before the suffix, is a program the command
  starts (`python.bat` for a `python` command), with the suffix `.py`, `.pyc`, `.pyw`, `.pyd`,
  `.so`, `.bat`, `.cmd`, `.exe`, `.com` or `.ps1`, and a package of that name
  (`<name>/__init__.py`);
- when the command runs Python with `-m` or `-c`, which puts the code root on the import path,
  the same for a Python standard library module (`sys.stdlib_module_names`), such as `json.py`.
  A script run by its path imports from its own folder, which the folder rule covers;
- for a check run through pytest without `--noconftest`, every `conftest.py` from the top of the
  repository down to the enforcer's folder;
- anything inside an installed-tool folder (`checks.tool_dirs`, step 4), which the check takes
  from the main checkout.

Because the whole folder counts, `loop checks propose` refuses an enforcer at the top of the
code root or the repository, and one whose folder also tracks a file that no registered check
enforces with, such as a test in `tests/` beside the product's own tests. Keep enforcers in a
folder of their own, such as `tools/checks/`, and run a pytest enforcer with `--noconftest`
unless it needs a conftest.

**How the check runs.** The base's command runs in a fresh scratch `git worktree add --detach`
of the branch's HEAD commit (`loop-deliver-*` under the OS temp folder, git hooks off), which is
always removed. Only committed work is checked: nothing untracked or ignored in the agent's
worktree reaches it. The code root comes from the main workspace's `.loop/dev_config.json`,
never from a config inside the run's worktree. The environment has secrets removed and no
relative `PATH` entry, and sets `NoDefaultCurrentDirectoryInExePath=1`, so on Windows
`cmd.exe` never runs a program from the current folder. The main checkout's installed-tool
folders are linked in, as for `prove`.

A base with no `plan/CHECKS.json` has no accepted check to hold the branch to, though an entry
the branch adds already accepted is still tampering. A comparison that raises is `failing`,
with a degraded note. The guard does not stop an agent from editing `plan/CHECKS.json` or
`checks/` inside its worktree. This delivery check is what stops that change from leaving the
machine.

## F3: metrics and the HOLD

### Attribution, with no commit trailer

At delivery the runner records in the run's `run.json`:

- `commits`: the branch's commit shas, base to head;
- `patch_id`: `git diff <base> <head> | git patch-id --stable`;
- `commit_patch_ids`: the stable patch id of each commit.

`scripts/factory.py` maps a commit on the default branch to a run, in this order:

1. by sha: a fast-forward, or a run's own commit that a merge brought in;
2. by a commit's patch id: a rebase or a cherry-pick;
3. by the whole branch's patch id: a squash merge.

- **Merge commits.** A first-parent merge commit maps to a run when any commit it brings in
  (`F^1..F`) maps, by sha or by patch id. That covers a PR merged after "Update branch" and
  one whose commits were rebased before the merge.
- **Landing.** A run lands when the first of its commits, or the merge commit that brought it
  in, reaches the first-parent line. A run merged with a merge commit lands at the merge
  commit's time.
- **Patch ids** count only for runs that delivered (`delivered` is true in `run.json`), and
  only for commits authored on or after the run started, so a person's or a bot's identical
  change is never claimed by a run that did not deliver it. The runner and the report compute
  them with the prefixes pinned (`-c diff.noprefix=false -c diff.mnemonicPrefix=false`,
  `--src-prefix=a/ --dst-prefix=b/`), so a person's diff config never moves them.
- **The default branch** is found locally only: `origin/HEAD`, else `init.defaultBranch`. Its
  refs are looked up under `refs/remotes/origin/` and `refs/heads/`, the resolved name first,
  then `main`, then `master`. The report and the brief never reach the network.
- **The walk** reads the default branch's first-parent line, at most 20000 commits per ref, and
  filters the dates itself, with no `--since` cut-off, so one commit with a wrong clock hides
  nothing. The report notes when the cap is hit.
- **It fails closed.** When run records carry commits but no default-branch ref resolves, or
  a git call fails or times out, the HOLD's inputs count as unreadable, and every recipe is
  held, naming the cause. `loop run` refuses with it, `loop factory report` and
  `loop factory hold` exit 2 naming it, and the brief's HOLD line names it. For a missing ref,
  run `git remote set-head origin --auto` or set `init.defaultBranch`.

**Why no trailer.** The plan first named a `Loop-Run: <run id>` trailer, written by a
`prepare-commit-msg` hook on the agent's commits. A commit hook set for the run replaces the
project's own hooks for those commits. Patch ids need nothing in the repository, leave the
project's hooks alone, and survive a rebase or a squash.

Limits:

- Only runs recorded since F3 carry `commits`, patch ids, `recipe` and `green_at`. Older runs
  count toward cost and stop reasons, never as merged, reverted or escaped.
- A revert is found by its `This reverts commit <sha>` line, which `git revert` and GitHub's
  revert button write. A hand-written revert without that line is not counted.
- An `--escaped` sha needs at least 7 hex digits to map to a run.
- A fast-forward lands at its commits' time, not when the branch moved, because git keeps no
  time for that. A run branch that waited for a person and was then fast-forwarded is dated
  from when the agent committed. Its 14-day revert window and its place in the report's window
  start early, so a late revert can be missed, and an old enough branch is not counted at
  all. A merge commit (`git merge --no-ff`, or a PR merge) is dated when it lands.
- Every `loop run` and `loop status` reads every `run.json` ever written, with no pruning, and
  `loop run` walks up to 20000 first-parent commits per default-branch ref. A long history
  makes both slower.

### `loop factory report`

```bash
loop factory report [--weeks N] [--json]   # default 4 weeks
```

It reads only git, the run records (`.loop/runs/**/run.json`, dry runs left out), the pending
queue and the corrections log. Product changes come first:

| Section | What it counts |
|---|---|
| Product changes | Loop changes merged into the default branch, per recipe. Reverts within 14 days of landing, as a rate per recipe and in total. Escaped bugs: corrections whose `--escaped` sha maps to a run. USD per merged change, shown as `at least X` when a run in the window has a cost that went unreported |
| HOLD | Recipes on HOLD, and the safety events |
| Checks | Checks added and accepted since the window started, and baseline keys then and now |
| Speed and waiting | Median minutes from run start to a green `loop test`. Median and longest wait of parked approvals |
| Runs by stop reason | One line per `stop` reason |

`--json` prints the same data plus the holds. The report also evaluates the HOLD, so it can
write one. A `merged` count is one per run, however many commits the run had.

- **Reverts.** A revert's target resolves like any commit: a landed commit, then a run's own
  commit, then by patch id. Reverting a merge commit (`git revert -m 1 <merge>`) counts for
  the run the merge brought in. A revert that maps to the same run as its target, an agent
  undoing its own commit on the run branch, is not a revert.
- **Escaped bugs** count once per run: another correction whose sha maps to the same run,
  such as a second triage of the same issue, adds to its `records` count. The earliest
  correction's time is the one kept, and it decides whether the bug is new after a release.
- **Cost.** The cost is `at least X` when a run in the window has `usd_unknown` (a session
  killed before it reported), or ran a tool other than claude, whose sessions report no cost.
  `run.json` records the run's `tool`; an older one falls back to the job's tool in the spec.

### The HOLD

**Triggers,** per recipe over the window (default 4 weeks):

- a revert rate above 2% (reverted runs divided by merged runs);
- any safety event: a delivery refused for tampering (Loop state under `.loop/` committed, a
  session file force-added, a leash file changed, or an accepted check tampered with as in
  step 7), or a push target that changed during the run;
- any escaped bug that maps to the recipe's run.

A delivery refused only for a missing green test, for uncommitted work, or for a `failing`
check finding (new violations, or a check that fails or cannot run) is not a safety event.
`REPORT.md` lists each safety event as `Safety event (a HOLD for recipe <recipe>)`.

**Where it is evaluated:** `loop factory report`, `loop factory hold`, and the start of
`loop run`, for the job's recipe only. `loop run` checks it right after the breaker and before
any worktree exists, for dry runs and `--once` too.

**When it trips,** `.loop/factory/HOLD.json` gets `{"<recipe>": {"since", "reasons",
"evidence"}}`, the event `factory.hold` is written, and `loop run` refuses the recipe's jobs:

```text
STOP: hold (exit 3, refused) - <workspace>/.loop/factory/HOLD.json
```

The refusal is recorded as `run.refused` with the reason `hold`. The HOLD fails closed: an
unreadable `HOLD.json`, or an evaluation that raises, holds the recipe until a person looks.
Deleting `HOLD.json` does not lift a HOLD, because the next `loop run` derives it again from
the evidence.

**Release:** `loop factory release <recipe>`.

- It is refused unattended (exit 2).
- Attended, it evaluates the recipe first, so evidence that no run has turned into a HOLD yet
  is covered too. Then it clears the entry, writes the release time to
  `.loop/factory/released.json`, and writes `factory.released`.
- A released recipe holds again only on evidence newer than the release. For the revert rate,
  at least one revert must be newer.
- A release time later than now, written by hand or by a skewed clock, is ignored, so it
  cannot hide evidence. A degraded note names it, `--json` lists it under `ignored_releases`,
  and the report adds an `Ignored:` line.
- When the evidence cannot be read, the release exits 2 and releases nothing.

Inside a run, nothing lifts a HOLD. `loop factory release` refuses unattended. The guard
refuses the command, `python scripts/factory.py release`, and inline code that imports
`factory`, `checks` or `corrections`, and claude's deny list holds
`Bash(loop factory release:*)`. `.loop/factory/` and `.loop/corrections.jsonl` are on the
leash, so a run cannot write a release or erase an escaped-bug record by editing the files.

`loop factory hold [--weeks N] [--json]` evaluates every recipe and lists the holds, their
reasons and evidence, and the release command.

**Scope:** only `loop run` reads the HOLD. Your own commands, `loop test`, `loop check` and
every attended skill run as before.

### GitHub Actions

The HOLD covers runs on this machine. A github-actions run works in a checkout that is thrown
away: the workflow keeps only the job's breaker state between runs and uploads `.loop/runs/`
as the run's artifact. A recipe held here is not refused there, and the safety events and
escaped bugs a github-actions run records (the template's `nightly-triage` records escaped
bugs) never reach the HOLD here. Delivery checks still refuse a tampering or failing branch
there.

`loop schedule check` prints a note, without failing, for each enabled github-actions job:

```text
note: nightly-triage runs on github-actions: the HOLD covers runs on this machine; a github-actions run keeps its evidence in its artifact, though delivery checks still refuse it
```

Each run's `REPORT.md` gains a `## Corrections recorded` section when the run recorded any. It
lists each correction with its escaped sha, so they reach the artifact. To count one here,
record it again in this workspace:
`loop correct "<symptom>" --class <slug> --escaped <sha> --source triage`.

### The 20% rule

A job in `plan/SCHEDULES.json` may set `"factory": true` when it is the factory's own upkeep
(checks, evals, sweeps) rather than product work. The template's `drift-sweep` job has it.

`loop schedule check` warns, without failing, when the enabled factory jobs take more than 20%
of all enabled jobs' minutes a week. A job's minutes a week are its cron fires over 52 weeks,
times its budget minutes (defaults included), divided by 52. A disabled job counts on neither
side.

```text
warning: factory jobs (drift-sweep) take 44% of the enabled jobs' minutes a week (60 of 135), past the 20% that keeps product work first: run them less often, give them a smaller budget, or schedule more product work
```

### The morning brief

`loop status` adds a `## Factory` section after `## Overnight` and before Human Blockers.
Product changes come first:

- Loop changes merged in the last 7 days, per recipe;
- reverts made in the last 7 days, of changes that landed up to 14 days before them;
- HOLDs, each with its `loop factory release <recipe>` line, or, when the evidence cannot be
  read, one line saying every recipe counts as held, with the cause;
- checks waiting for acceptance, each with its `loop pending approve <act>` line;
- correction classes seen twice with no check.

The section is left out when it has nothing to show. It reads `HOLD.json` and never
evaluates the HOLD.

## Files and events

| Path | Written by | Holds |
|---|---|---|
| `.loop/corrections.jsonl` | `loop correct` | One correction per line, in the main workspace: the newest 2000, every escaped-bug record kept, at most 100 per run. On the leash |
| `plan/CHECKS.json` | you, `prove`, the approval | The registered checks. Commit it |
| `checks/<id>.baseline` | `loop checks baseline` | Existing keys, sorted. Commit it with `plan/CHECKS.json`, and it only shrinks |
| `.loop/verification.jsonl` | `loop checks prove` | `check-proof` rows: each scenario, the hash and the baseline's seal |
| `.loop/pending/actions/` | `loop checks propose` | `check-accept` actions |
| `.loop/dev_config.json` | you | `checks.tool_dirs`: the installed-tool folders linked into `prove` and delivery (default `node_modules`, `.venv`, `venv`) |
| `.loop/runs/<job>/<slot>/run.json` | the runner | `recipe`, `tool`, `green_at`, `safety`, `commits`, `patch_id`, `commit_patch_ids` |
| `.loop/runs/<job>/<slot>/REPORT.md` | the runner | The run report, with `## Corrections recorded` when the run recorded any |
| `.loop/factory/HOLD.json` | the HOLD evaluation | `{recipe: {since, reasons, evidence}}`. On the leash |
| `.loop/factory/released.json` | `loop factory release` | `{recipe: release time}`. On the leash |
| `loop-prove-*`, `loop-deliver-*` under the OS temp folder | `prove`, the runner's delivery check | Scratch worktrees, removed after each use. `prove` removes any left over a day |

Events in `manifests/events.json`: `correction.recorded`, `check.proposed`, `check.accepted`,
`factory.hold` and `factory.released`.

## Still to come

These stations are planned and not built.

- **F1 sweep.** The drift-sweep job gains "shrink one baseline" items: each fixes the sites
  behind one check's baseline and delivers on its own branch, so baselines go down without
  anyone asking. Not built: the template's `drift-sweep` still fixes only docs drift, and a
  baseline shrinks only when someone runs `loop checks baseline <id>` after fixing sites.
- **F2, verification bundle.** The review stage writes `.loop/evidence/<chain>/BUNDLE.md`: each
  acceptance line with its proof, the ledger test ids and the bug each new test catches, the
  checks that ran, the blast radius, and screenshots of every feature the diff touches.
  `code-reviewer` reads the bundle first. A UI change without visual proof is not done yet.
- **F4, skill evals with a no-loss gate.** Cases per skill, run against no skill, the old skill
  twice (the noise floor) and the new one. An edit that loses a case is refused, an empty
  answer must fail every case, and a MUST or NEVER line cannot be removed while no passing
  case covers it.
- **F5, intake queue and lanes.** One queue, `.loop/queue.jsonl`. Bug, maintenance,
  performance, check and sweep items go to the agent lane. Feature and experience items go
  to the person lane, where agents only draft. Parallel runs: 1 by default, at most 3, and more
  than 1 only while F3 shows no HOLD.
- **F6, post-release exploration.** After a release, or nightly against a staging URL you
  name, app-driver walks the feature map. Each failure becomes a parked issue draft and a fix
  branch, never merged automatically.

Deferred: formal methods until F1 to F3 have run, and merge trains or auto-merge, never
without your explicit decision.
