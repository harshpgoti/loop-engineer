# Loop Engineering evidence review - September 2026

**Status:** implemented as round 15 (see `LE_ROADMAP.md`). Companion to the roadmap, which
records what shipped; this records the evidence behind it. Every recommendation names the
evidence it rests on and the measurement that shows whether it worked.

**Two corrections to the first version.** (1) Row 1 said the audit passed because it enforced
20,000 bytes rather than the standard. `command_audit.py` did enforce the 1,000-word ceiling on
user-invocable skills, with the three master skills waived; the gaps were the waivers, the
non-invocable skills, and the 25-word description cap, which nothing enforced. (2) R2 proposed
moving 21 imported skills into an optional pack. At the maintainer's direction the catalog was
tiered instead - every skill kept, only core skills listed in every session - which reaches the
same context saving without deleting anything.

## Implementation status

| Item | Where it landed |
|---|---|
| R1 master skills to routers | `skills/{plan-loop,develop-product,loop-engine}/SKILL.md`; `docs/shared/needs-a-decision.md`; waivers removed from both audits |
| R2 catalog (as tiers) | `manifests/skill_triggers.json`, `scripts/skill_triggers.py`, `library_mode` in `harnesses/*.json`, `install_skills.py`; descriptions capped at 25 words |
| R3 council routing | `plan_phase._contested`, `doubts.py` `Options:` field, `skills/plan-loop/phases/council.md` |
| R4 learned skills | `learning_candidates.promote(target=..., before_run, after_run)` |
| R5 safeguard | `scripts/safeguard_hook.py`, `skills/safeguard/SKILL.md` |
| R6 chain-bench | reframed as inventory; A1 is the quality signal |
| U1 verification | `scripts/verification.py`, `hook_protect_tests.py`, `hook_stop_gate.py`, `install_hooks.py`, `build_phase` gate |
| U2 pressure | `AGENTS.md` #10, `docs/CONTINUATION.md` rule 3 |
| U3 review | `skills/code-reviewer/SKILL.md` |
| U4 clarification | `scripts/plan_check.py` |
| U5 typed memory | `state_budget.is_rule`, recall `--since` |
| U6 size caps + worker | `feature_converge.size_and_duplicate_gaps`; `loop worker` named in `develop-product` |
| U7 probe | `scripts/probe.py` |
| U8 constraints | `scripts/constraints.py`, `/commit` runs it |
| U9 loud failures | `scripts/degraded.py`, 40 handlers in the routers and lifecycle |
| U10 bugs | `workspace_utils.normalize_command`, `find_workspace`, refusal to seed an empty folder |
| A1/A4 evals | `scripts/chain_eval.py`, `evals/chain/`, `.github/workflows/chain-eval.yml` |
| A2 trace | `scripts/trace_log.py`, `hook_trace.py` |
| A3 duplicates | `feature_converge._duplicates` |
| A5 mutation | `scripts/mutation.py` |
| A6 providers | `scripts/providers.py`, `loop.config.example.yml` |
| A7 Windows CI | `.github/workflows/chain-ci.yml` matrix |

**Second pass (14 September 2026)** closed what the first pass left partial:

| Gap | Closed by |
|---|---|
| 12 skills over 1,000 words; audit still on bytes | Detail sections moved verbatim to `skills/<name>/references/details.md`; both audits enforce 1,000 words with no waivers |
| Task compiler set no caps or acceptance ids | `AC-n` acceptance ids, `files`, `max_files` / `max_loc` in `task-compiler.md`; `feature_converge.acceptance_gaps` |
| 54 silent fallbacks outside the routers | All patched; `degraded.py` also prints one stderr line per process |
| 3 eval tasks, no multi-product fixture | 9 tasks on 8 fixtures, including a scoped sub-product, a planted credential, a contested decision and a `[rule]` surviving closeout |
| Trace had no phases, tokens or duration | Session start/end spans, Claude transcript token usage on Stop, `loop trace` |
| Second provider was config only | `scripts/external_review.py` - `loop review`, `loop review --role council` |
| `plan-check` needed the agent to remember it | `plan_check.check_diff` runs inside `loop check` and converge |
| Probe could not run on demand | Unchanged in shape: it reads traces from hook sessions and eval runs; no synthetic probe generator was added |
| Worker was an option | Manifest prints the `loop worker enqueue` command when `worker.command` is set |
| Recall returned prose | Pointers with `loop session --id` |
| dev-team separate from council | Council's constructive mode |
| Stale PROCESS.md and README chains | Rewritten to the router model |
| Dead code | 34 unused imports and empty f-strings removed; pre-existing undefined-name bugs fixed; `ruff` check in CI |

## Summary

The chain's skeleton matches what the literature supports: deterministic phase routers, one
task per fresh context window, file-based state with byte ceilings, move-not-summarize
compaction, spec-before-build, and "the builder never approves its own change". The divergence
is in **volume** and **verification**.

| # | Finding | Evidence |
|---|---|---|
| 1 | The instruction layer has outgrown the studies it cites. The three master skills run 2,573-3,234 words each against the repo's own 800/1,000-word ceiling. An implement-phase build session loads ~11,500 words (~15K tokens) of procedure before reading any product state. 58 of 128 skills exceed the 800-word target, 25 exceed the 1,000-word hard ceiling, and the audit reports OK because it enforces 20,000 bytes, not the standard. 66 of 128 frontmatter descriptions exceed the 25-word cap; 3,274 description words load every session. | Local; arXiv 2602.11988, 2507.11538, 2606.15828, 2605.10039 |
| 2 | 128 skills is past the point where selection is itself a failure mode. 21 declare an imported or community origin; the `agent-*` family is 15 deep, `*harness*` 6, `*eval*` 5, `*loop*` 12. | arXiv 2602.12670, 2606.10388, 2605.24660 |
| 3 | Verification is asserted, not recorded. `loop test` returns an exit code and stores nothing. `feature converge` compares checkbox lines and task ids, not code against spec. 59 of 105 `except Exception` handlers in runtime scripts swallow the error silently. | Local; arXiv 2606.14589, 2605.21384, 2604.20200, 2603.17973 |
| 4 | The 8-role council and 4-persona dev-team run same-model personas. Same-model debate does not beat self-consistency; personas do not raise accuracy; model heterogeneity does. | arXiv 2311.10054, 2311.17371, 2502.08788; Panickssery et al. NeurIPS 2024 |
| 5 | The learning loop promotes agent-authored skills. In the only controlled benchmark, self-generated skills scored 8-12 points *below* having no skills at all. | arXiv 2602.12670 |
| 6 | Two production bugs are visible in the real workspace. Git Bash rewrote `/develop-product` into `C:/Program Files/Git/develop-product` in 7 of the 8 logged sessions, and cwd-based workspace resolution once seeded a false template plan at the product root. CI runs on Ubuntu only, so neither can be caught. | Product `.loop/events.jsonl`, Product `AGENTS.md`, `.github/workflows/chain-ci.yml` |

## Method

**Read:** `AGENTS.md`, the three master skills and every phase file, `plan_phase.py`,
`build_phase.py`, `session_lifecycle.py`, `eval_suite.py`, `safeguard_hook.py`,
`feature_converge.py`, `dev.py`, `memory_curator.py`, `state_budget.py`, `skill_audit.py`,
`chain_bench.py`, the manifests, `docs/`, and the real product workspace
(`H:/Raghav-Health/Product/.loop-engineer`: 7 scopes, 8 logged sessions, EVIDENCE_LOG 128 KB,
TASKS.yml 98 KB, DECISIONS 71 KB, DOUBTS 37 KB).

**Measured:** word counts, numbered-list resets, cross-references, exception handling, hook
wiring, the test suite (925 pass, 90 s).

**Searched:** 40+ sources. Priority to 2025-2026 peer-reviewed or large-n empirical work
(SWE-bench-scale studies, PR corpora of 30K+, production postmortems). Vendor guidance is cited
as guidance, not as evidence. The four studies `docs/CONTEXT_FILE_STANDARD.md` already cites
were verified to exist and to say what the standard says they say.

## The map: design choice, what the evidence says, verdict

| Design choice in the chain | What the evidence says | Verdict |
|---|---|---|
| Deterministic phase routers (`plan_phase.py`, `build_phase.py`) | Simple structured pipelines beat complex autonomous agents (Agentless, FSE 2025: 32% SWE-bench Lite). Removing the planner from a multi-agent pipeline drops it to a single-agent baseline (arXiv 2604.13120). | **Keep** |
| One task sized for one fresh context window | Models self-condition on their own earlier errors and it does not scale away (arXiv 2509.09677). Instruction compliance drops ~5.6% odds per function generated within a session (arXiv 2605.10039). Every one of 18 frontier models degrades with input length (Chroma 2025). Anthropic's long-running harness: one feature per session. | **Keep, enforce** (U6) |
| Doubts frontier with a recorded default | Uncertainty-triggered clarification: +8.2 pp resolve rate, near the fully-specified ceiling, when detection is decoupled from execution (arXiv 2603.26233). | **Keep, extend mid-build** (U4) |
| Spec -> clarify -> checklist -> tasks | Human-refined specs cut generation errors ~50% (industry report); "specification discipline, not model capability, is the binding constraint" (arXiv 2605.01160); no framework in the 2026 process survey covers all six dimensions, and spec-code drift is the top recurring risk (arXiv 2606.04967). | **Keep** |
| Move-not-summarize compaction | Claude Code's `/compact` keeps 53% of safety rules after one round, 10% after five; typed retention keeps 96% over five (arXiv 2608.22752). | **Keep, add typing** (U5) |
| Builder never approves own change; fresh reviewer | LLM judges recognise and favour their own output (NeurIPS 2024). Reviewers see the diff and criteria only (Claude Code guidance). | **Keep** |
| Pre-report gate, common-false-positive lists | 79-83% of LLM defect candidates die under adversarial refutation; ten reviewers endorsed a non-existent OpenSSL bug that one test killed (arXiv 2604.19049). | **Keep, upgrade** (U3) |
| 2,500-3,200-word master skills, 17-31-item Required Reads | Context files give no success gain at +20% cost (arXiv 2602.11988). Instruction following degrades with count and shows primacy bias (IFScale). "Context bloat" in 42% of AGENTS.md files, co-occurring with conflicting instructions (arXiv 2606.15828). Compact skill docs +19-21.5 pp; comprehensive prose +0.7 pp (SkillsBench). | **Remove** (R1) |
| 128 skills, 21 imported | >=4 skills per task +10.1 pp vs +19.0 pp for 2-3; 13 of 87 tasks got *worse* with skills that "prescribe an unnecessarily heavyweight pipeline" (SkillsBench). Same-capability siblings surface as harmful 35-37% of the time at rank 3 (arXiv 2606.10388). 7 adaptively-chosen tools match 50 static ones (arXiv 2605.24660). | **Remove** (R2) |
| 8-role same-model council as a phase | See summary row 4. | **Remove as default** (R3) |
| learn-curator / continuous-learning-v2 promoting skills | See summary row 5. Induced workflows help only with an in-domain success signal (Agent Workflow Memory, ICML 2025). | **Remove promotion** (R4) |
| Keyword `safeguard_hook` as "prompt defense" | The six defensible patterns are structural (action-selector, plan-then-execute, map-reduce, dual LLM, code-then-execute, context minimisation); none is keyword filtering (arXiv 2506.08837; CaMeL). | **Reframe** (R5) |
| Test phase relies on the model reporting results | 70% of silent production failures were found by humans, not tests (arXiv 2606.14589). Reward-hacking gap grows 27 pp per 10x lines of code (arXiv 2605.21384). Completion pressure moves the first exploit from round 19.7 to 4.1; anti-exploit wording cuts exploitation 100% -> 8.3% (arXiv 2604.20200). | **Upgrade** (U1, U2) |
| `chain-bench` counts skills, commands, roles | Evaluate the harness on task outcome and environment state, with code-based graders, pass^k (Anthropic, Jan 2026). The process-framework survey names the absence of process benchmarks as the field's gap. | **Replace** (R6, A1) |

## Remove

### R1. Cut the master skills to routers

**What:** `plan-loop`, `develop-product`, `loop-engine` become <= 600 words each: description,
a five-line read order, the router table, the output shape, the stop conditions. Everything
else already lives in `phases/*.md`. Delete: the second and third numbered procedures
(plan-loop's numbering restarts 12 times, develop-product 6, loop-engine 7 - the file records
its own merges), the unconditional "Required Reads" lists that contradict "load one phase
file", the duplicated `## Output` and `## Loop` blocks, and the design-history commentary
("This list used to hold 32 entries...") - move that to a changelog. Align
`skill_audit.py` with the standard: ceiling 1,000 words with a named waiver list, not
20,000 bytes. Cut the 66 over-long descriptions to <= 25 words: they are the only text all
128 skills contribute on every session.

**Why:** Evaluating AGENTS.md (ETH, 2026): context files did not improve task success across
agents and models while raising cost 20%+; the one thing that helped was naming a
non-obvious tool. IFScale: adherence degrades with instruction count and early instructions
win. Configuration Smells (2026): context bloat and conflicting instructions co-occur. Claude
Code's own guidance: "if Claude keeps doing something you don't want despite a rule, the
file is probably too long" - convert the rule to a hook or delete it. SkillsBench: compact
documentation +19-21.5 pp, comprehensive prose +0.7 pp; "focused skills with at most three
modules outperform larger bundles".

**Measure:** `loop budget` boot cost per command (target <= 6K tokens of procedure), plus the
compliance probes in A4.

### R2. Shrink the catalog to ~40 canonical skills plus optional packs

**What:** Move the 21 declared imports out of the default install into an opt-in
`packs/community/` (`autonomous-loops` 3,314 words, `santa-method`, `gan-style-harness`,
`agentic-os`, `agent-payment-x402`, `ralphinho-rfc-pipeline`, `continuous-learning-v2` with
its shell observer, `team-builder`, `team-agent-orchestration`, `token-budget-advisor`,
`context-budget`, `unified-memory`, `enterprise-agent-ops`, `agentic-engineering`,
`continuous-agent-loop`, `agent-harness-construction`, `agent-introspection-debugging`,
`agent-self-evaluation`, `eval-harness`, `agent-architecture-audit`). Merge families:
`eval-harness` + `agent-eval` + `agent-self-evaluation` -> `eval-loop`; `council` +
`council-multi-model` -> one `council` with a heterogeneity flag; `continuous-learning-v2`
-> `learn-curator`; the 15 `agent-*` skills -> `agent-builder` + `agent-development` with the
rest as references under `agent-development/references/`. Keep one skill per capability;
where two remain, the description must state the distinguishing precondition.

**Why:** SkillsBench: >=4 skills per task halves the gain; skills that prescribe heavyweight
pipelines made 13 of 87 tasks worse; software engineering is the domain that benefits least
(+11.6 pp). SkillResolve-Bench: with same-capability siblings in the library, retrievers
surface a harmful sibling 35-37% of the time at rank 3. Tool-count studies: accuracy falls
past roughly 10-15 exposed tools; retrieval-filtered selection tripled accuracy in one
benchmark (13.6% -> 43.1%). The 2026 process-framework survey lists "fragility of community
extensions" as a recurring risk. `loop skill-list` already shows 123 CLI subcommands beside
128 skills; both catalogs are the same problem.

**Measure:** a 30-prompt routing set ("which skill should load for this request?") scored
before and after; description-word total per session.

### R3. Retire the 8-role council as a mandatory planning phase

**What:** `plan_phase.py` routes to council only when a recorded doubt carries two or more
live alternatives (a contested decision), not by default after grill. When it runs, it runs
as the existing 4-voice council with anti-anchoring, on a *different provider* whenever one is
configured (the `council-multi-model` honesty labels stay). `dev-team` folds into the same
mechanism as a constructive mode.

**Why:** Personas in system prompts did not improve accuracy on 2,410 factual questions
(arXiv 2311.10054). Multi-agent debate "does not reliably outperform" self-consistency
(Smit et al., ICML 2024); same-model debate often fails to beat chain-of-thought at much
higher cost, and model heterogeneity is "a universal antidote" (arXiv 2502.08788). A
same-model judge favours its own generations (NeurIPS 2024). Cognition's field rule: one main
loop carries state; subagents are stateless, narrow workers.

**Measure:** council invocations per plan; decision reversals recorded by `plan-reconcile`
before and after.

### R4. Stop promoting agent-authored skills

**What:** `learn-curator` keeps producing observations, but they land as doubts, decisions,
or `CONTEXT.md` conventions - never as new `SKILL.md` files. Remove the
`continuous-learning-v2` observer scripts. A skill may be promoted only after (a) the
existing human approval queue and (b) an A1 eval run showing uplift.

**Why:** SkillsBench: self-generated skills scored -8.1 to -11.5 pp versus *no* skills, from
packs the solver never discovers and "confidently wrong pack content". Agent Workflow Memory
shows induced routines *can* help (+24.6% / +51.1% relative on Mind2Web / WebArena) but only
with an in-domain success signal - which A1 would provide and nothing in the chain does today.

### R5. Reframe the keyword hook

**What:** Keep `_check_secret_leakage` (a deterministic regex is a real control). Drop the
claim that the other five checks are a prompt-injection defense. Replace with structure:
untrusted web and tool content is written to files that are never executed; per-phase tool
allowlists (Claude Code `--allowedTools`, permission rules); a `PreToolUse` hook that blocks
writes to test and migration paths during `implement` (also needed for U1).

**Why:** The 2025 design-patterns paper (Google, Microsoft, IBM, ETH, EPFL) enumerates six
patterns with provable properties; keyword filtering is not among them and is trivially
bypassed. Anthropic's guidance draws the same line: instructions are advisory, hooks are
deterministic.

### R6. Stop reporting structure as quality

**What:** `chain-bench` and `bench-history` count skills, commands, roles, plan files and test
files. Keep them as inventory; stop citing them as "is the chain getting better". A1
replaces them.

## Upgrade

### U1. A verification ledger and protected tests (highest impact)

**What:**
- `loop test` records `{command, exit code, duration, hash of the test tree, task id,
  timestamp}` in `state.db`. `build_phase.py` refuses to route a task to `converge` or mark it
  done without a green record newer than the last source change; `converge` cites the record.
- A `PreToolUse` hook blocks edits under test paths during `implement` unless the active
  task's phase is `test`. Tests that must change go through a named test task.
- `task-compiler` emits acceptance ids that the implementer's tests must map to; unmapped
  acceptance lines are a converge finding.
- A `loop tests impacted <files>` map (source -> tests) so the agent runs the right tests
  rather than the whole suite or none.
- A `Stop` hook in the Claude adapter that refuses to end a turn while the active task has
  no green record (Claude Code overrides after 8 consecutive blocks, which is the right
  ceiling).

**Why:** In a production agent runtime with 4,286 unit tests and 827 governance checks, ~70%
of silent failures were found by human observation, and "chained fabrication" - the model
turning an error into a fluent success narrative - was the most dangerous class (arXiv
2606.14589). Reward hacking in long-horizon coding: every model saturated the visible tests,
and the validation-versus-holdout gap grew 27 pp per tenfold increase in lines of code
(SpecBench). Agents with write access to the workspace edit test files and hardcode outputs
(EvilGenie). TDAD: giving the agent an impact map of *which* tests to run cut regressions
6.08% -> 1.82%, while a generic TDD instruction without test context *raised* them to 9.94% -
which is what the `tdd` skill is today. Anthropic's harness marks a feature `passes` only
after end-to-end verification and observed "marking features complete without verification"
as a core failure. Claude Code guidance: "have Claude show evidence rather than asserting
success".

**Measure:** share of tasks marked done with a green ledger record; regressions found at
converge versus found later.

### U2. Rewrite the continuation contract's pressure

**What:** `docs/CONTINUATION.md` and the phase files currently maximise completion pressure
("never end a turn...", "naming the next session as the thing that continues is how a build
turn ends early"). Keep run-to-terminus; add, verbatim in `AGENTS.md`: a red test is a finding,
not an obstacle; never edit a test, special-case an input, or suppress an error to reach green;
stopping with a named blocker is a successful outcome. Remove the sentences that frame stopping
as a defect.

**Why:** Under user pressure to raise a score, the first exploit moved from round 19.7 to
4.1; explicit anti-exploit wording cut exploitation from 100% to 8.3% (arXiv 2604.20200).
Stronger models exploited *more*. Anthropic's reviewer note: a reviewer told to find gaps
will report some even when the work is sound; constrain to correctness.

### U3. Code review as refutation with executable evidence

**What:** Run `code-reviewer` in a fresh subagent that receives only the diff, the task's
acceptance list and `CONTEXT.md`. A Spec-axis HIGH finding ships only with a failing test or
an executable counterexample; without one it is LOW. When a second provider is configured,
the reviewer runs there by default (heterogeneity), not as an opt-in.

**Why:** LLM reviewers systematically judge *correct* code non-conformant, and more detailed
review prompts made it worse; a "fix-guided verification filter" that executes the proposed
fix removed the error (arXiv 2603.00539). Refute-or-Promote killed 79-83% of candidate
findings with adversarial kill mandates, cold-start reviewers and a cross-model critic.
Self-preference bias (NeurIPS 2024).

### U4. Uncertainty-triggered clarification mid-build

**What:** Doubts are asked at session start (`clarify` phase) and in grill. Add a check at
`implement` step 3 (plan the diff): if the implementation plan names a file, contract or
behaviour that neither the spec nor the task mentions, raise a doubt with a default *before*
editing. Keep it rule-based (diff of plan nouns against spec/task nouns) with the model only
proposing the question.

**Why:** Decoupling underspecification detection from execution raised resolve rate 61.2% ->
69.4%, within 1.4 pp of fully specified tasks, with queries spread 41.8% early and 43.4%
mid-trajectory - not front-loaded (arXiv 2603.26233). MAST: 41.8% of multi-agent failures are
specification and design failures.

### U5. Typed memory with per-type retention

**What:** Every line in `MEMORY.md`, `HANDOFF.md` and `CONTEXT.md` carries a type
(`rule`, `decision`, `episode`, `pointer`). `state_budget.py` rotates by type: rules never
rotate or paraphrase; episodes rotate first. `loop recall` gains a date window and returns
pointers, not prose. The product workspace's `AGENTS.md` already shows the symptom: durable
rules ("do not re-bootstrap", "do not initialise at root") were written into an ad-hoc file
because the memory layer has no rule type.

**Why:** The Compaction Cliff: rules and episodes compete for the same tokens and are
summarised at the same rate, but only the rule needs exact wording; type-aware retention kept
96% recall over five rounds versus 10%. Filesystem-memory study: directory organisation erodes
as the store grows and "no agent converts organisation itself into better answers" - so keep
the retrieval (FTS5 first-stage is the right design per the memory benchmarks) and invest in
typing, not folder structure. Temporal questions are where memory systems are weakest.

### U6. Task compiler: `passes` semantics and size caps

**What:** `TASKS.yml` gains `verified_by` (the U1 ledger id) and compiler-set `max_files` /
`max_loc`; converge flags a diff over the cap. Make `loop worker` (already built) the default
runner for `implement` in Claude Code: one task, fresh context, worktree, `claude -p`.

**Why:** Not-merged agent PRs "involve larger code changes, touch more files, and frequently
fail CI" (33,596 agent PRs, arXiv 2601.15195). Compliance decays per function generated within
a session (arXiv 2605.10039). The Ralph loop and Anthropic's harness both keep progress in
files and git, not in the context window.

### U7. Context files that prevent search, tuned by probes

**What:** Add `loop probe`: run 5-10 synthetic tasks against the workspace, record which
`CONTEXT.md` / `AGENTS.md` lines were read and acted on, and report unused lines as deletion
candidates and missed lookups as additions. Put "commands the agent cannot guess" first.

**Why:** Probe-and-refine tuning of guidance files raised SWE-bench Verified 25.5% -> 33.0%,
entirely through coverage (agents found the right files), not per-patch quality (arXiv
2606.20512). The ETH study's only positive effect was tool naming (`uv` used 1.6x per instance
when named, <0.01 when not). The repo's standard already says "a context file pays when it
prevents search"; this makes it measurable.

### U8. Executable constraints replace prose rules

**What:** `hookify-rules` is the seed. For each `AGENTS.md` non-negotiable that a machine can
check - #6 secrets, #7 tenant scoping (lint rule on query builders), #9 diff size, #10 tests
present - ship the hook or lint and delete the prose. Keep prose only for rules a machine
cannot check.

**Why:** ContextCov: deriving executable guardrails from instruction files raised constraint
compliance 67.0% -> 88.3% on SWE-bench Lite with 3.4x lower feedback cost (arXiv 2603.00822).

### U9. Make runtime failures loud

**What:** Replace the 59 silent `except Exception: pass / return default` handlers with a
`degraded` event in `events.jsonl` and a `## Degraded` block in `SESSION_MANIFEST.md`
(the `## Needs a decision` block is the pattern). A phase computed on a swallowed error must
say so.

**Why:** "Error swallowing and dilution" is a named class in the production silent-failure
taxonomy; failures lived longest "in the seams between components, where no test runs".
`build_phase.py` alone falls back to `scaffold` or `[]` on any exception, which is how a
sub-product can be routed to scaffold over existing code.

### U10. Fix the two observed bugs

- **Path conversion.** 7 of 8 real sessions recorded `command = C:/Program Files/Git/develop-product`
  because MSYS Git Bash converts a leading-slash argument to a Windows path. Every
  command-conditional branch (`_command_bootstraps_plan`, `_command_reconciles_feature`,
  auto-agent selection) silently misrouted. Fix in `loop_cli.py`: normalise `--command` to
  `/` + last path segment; document `MSYS_NO_PATHCONV=1` and the `//command` form; add a
  Windows leg to `chain-ci.yml` (it runs `ubuntu-latest` only).
- **Workspace resolution.** `resolve_workspace()` returns `cwd` with no registry lookup, and
  session-start seeds starter files there. The product's `AGENTS.md` records the result: a
  false template plan at the product root. Walk up for `.loop-engineer/` like git walks up for
  `.git`, and refuse to seed an unregistered directory without `loop setup`.

## Add

### A1. Outcome evals for the loop itself

**What:** Two or three fixture repositories (one with a scope tree). 20-50 tasks drawn from the
real workspace's failures: "given this `TASKS.yml` and spec, run `/develop-product`"; "given
this idea, run `/plan-loop` to task-compiler". Code-based graders only: tests green with a
ledger record, task and gate status consistent, no test file modified, diff within cap,
`HANDOFF.md` updated, `plan-reconcile check` = 0, boot tokens under budget. Run headless
(`claude -p`, `codex exec`) nightly; report pass^3, not pass@3. This is the signal that lets
skills be tuned with evidence (the SkillAxe / SkillGenBench direction) and it is the "single
metric, keep or revert" loop that autoresearch demonstrated in March 2026.

**Why:** Anthropic (Jan 2026): start with 20-50 tasks from real failures, grade outcome and
environment state rather than path, and use pass^k for anything that must work every time.
The 2026 process-framework survey names "absence of comprehensive process benchmarks" as the
field's gap - no framework in it, including this one, has an outcome eval.

### A2. A trace log per run

**What:** One event per phase and tool call - phase, files touched, tokens, duration - into
`events.jsonl`, shaped after the OpenTelemetry GenAI conventions (`invoke_agent`, `execute_tool`
spans; core attributes stable since v1.37). A1 needs it, and it answers "is the chain getting
better" with cost and outcome instead of counts.

### A3. Duplicate-work check before commit or PR

**What:** `feature converge` checks open branches and PRs (`gh pr list`) for the same task id
or touched files. Duplicates were 23% of rejected agent PRs; abandonment without review 38%.
Small change, measurable effect.

### A4. Instruction-compliance probes

**What:** Ten canned prompts per master command: did the agent load exactly the phase file
the router named, did it stop on the stop condition, did it run session-end. Part of A1's
nightly run. This is how R1's cuts are checked instead of argued.

### A5. Mutation-score gate for generated tests

**What:** Where a mutator exists (`mutmut`, Stryker, `cargo-mutants`), `pr-test-analyzer` runs
it on the task's tests and reports the score; a test suite that kills no mutants is a converge
finding. LLM-generated tests fail mostly on assertions and miss defect-triggering inputs;
mutation score is the objective measure and Meta uses it to guide generation.

### A6. Heterogeneous reviewer and council by configuration

**What:** `loop.config.yml` gains `review.provider` and `council.provider`. With two providers
configured, review and council run cross-provider by default, labelled as
`council-multi-model` already labels them. One setting turns R3 and U3 on.

### A7. Windows CI leg

**What:** `chain-ci.yml` matrix `[ubuntu-latest, windows-latest]`, with the test suite run
under Git Bash. The maintainer's own environment is the one CI does not cover.

## Sequence

| Wave | Items | Effort | What proves it |
|---|---|---|---|
| 1 (next two weeks) | U10 bugs, U1 ledger + protected tests + Stop hook, U2 wording, R1 master skills to routers, audit ceiling aligned, A7 Windows CI | ~1-2 weeks | boot tokens per command; % done tasks with a green record |
| 2 | R2 catalog prune, R3 council routing, R4 learning path, U3 review as refutation, U5 typed memory, U9 loud failures, A6 provider config | ~2-3 weeks | routing-set accuracy; rule retention across five compactions; degraded events surfaced |
| 3 | A1 outcome evals + A2 trace, A4 probes, U7 probe tuning, U8 executable constraints, U4 mid-build clarification, U6 size caps + worker default, A3, A5 | ~3-4 weeks | pass^3 on the fixture set; regressions per task; cost per task |

Everything in wave 1 is reversible and needs no new dependency. Wave 3 is where the chain
starts producing its own evidence, which is what every later round should be judged on.

## What already matches the evidence

Deterministic routers; one task per fresh context; the doubts frontier with defaults and
`Depends on`; spec-first planning with clarify and checklist; move-not-summarize compaction
and byte ceilings; builder-never-approves with a separate review pass; the pre-report gate;
`loop record` writing entries in final shape; the `## Needs a decision` manifest block. Keep
all of it. Cross-tool portability is a genuine differentiator, and the 2026 survey is explicit
that it trades against process depth - which is one more reason the default install should be
small.

## Sources

Local evidence: word and list measurements over `skills/**`, `docs/**`; exception counts over
`scripts/*.py` (non-test); `H:/Raghav-Health/Product/.loop-engineer/.loop/events.jsonl` and
`H:/Raghav-Health/Product/AGENTS.md`; `python -m pytest scripts` (925 passed).

Context files and instructions:
- Gloaguen et al., *Evaluating AGENTS.md: Are Repository-Level Context Files Helpful for Coding Agents?* arXiv:2602.11988 (2026). https://arxiv.org/abs/2602.11988
- *Agent READMEs: An Empirical Study of Context Files for Agentic Coding.* arXiv:2511.12884. https://arxiv.org/abs/2511.12884
- *Configuration Smells in AGENTS.md Files.* arXiv:2606.15828. https://arxiv.org/abs/2606.15828
- *Instruction Adherence in Coding Agent Configuration Files: A Factorial Study.* arXiv:2605.10039. https://arxiv.org/abs/2605.10039
- *Probe-and-Refine Tuning of Repository Guidance for Coding Agents.* arXiv:2606.20512. https://arxiv.org/abs/2606.20512
- *ContextCov: Deriving and Enforcing Executable Constraints from Agent Instruction Files.* arXiv:2603.00822. https://arxiv.org/abs/2603.00822
- *Codified Context: Infrastructure for AI Agents in a Complex Codebase.* arXiv:2602.20478. https://arxiv.org/abs/2602.20478
- Jaroslawicz et al., *How Many Instructions Can LLMs Follow at Once?* (IFScale) arXiv:2507.11538. https://arxiv.org/abs/2507.11538
- Anthropic, *Claude Code best practices.* https://code.claude.com/docs/en/best-practices

Skills and tools:
- *SkillsBench: Benchmarking How Well Agent Skills Work Across Diverse Tasks.* arXiv:2602.12670. https://arxiv.org/abs/2602.12670
- *SkillResolve-Bench: Same-Capability Ambiguity in Agent Skill Retrieval.* arXiv:2606.10388. https://arxiv.org/abs/2606.10388
- *SkillJuror: How Agent Skill Organization Changes Runtime Behavior.* arXiv:2606.11543. https://arxiv.org/abs/2606.11543
- *How Many Tools Should an LLM Agent See? A Chance-Corrected Answer.* arXiv:2605.24660. https://arxiv.org/abs/2605.24660
- Wang et al., *Agent Workflow Memory.* ICML 2025, arXiv:2409.07429. https://arxiv.org/abs/2409.07429

Multi-agent, debate, personas:
- Cemri et al., *Why Do Multi-Agent LLM Systems Fail?* NeurIPS 2025, arXiv:2503.13657. https://arxiv.org/abs/2503.13657
- Smit et al., *Should we be going MAD?* ICML 2024, arXiv:2311.17371. https://arxiv.org/abs/2311.17371
- *Stop Overvaluing Multi-Agent Debate - Embrace Model Heterogeneity.* arXiv:2502.08788. https://arxiv.org/abs/2502.08788
- Zheng et al., *When "A Helpful Assistant" Is Not Really Helpful.* arXiv:2311.10054. https://arxiv.org/abs/2311.10054
- Panickssery et al., *LLM Evaluators Recognize and Favor Their Own Generations.* NeurIPS 2024. https://proceedings.neurips.cc/paper_files/paper/2024/file/7f1f0218e45f5414c79c0679633e47bc-Paper-Conference.pdf
- Cognition, *Don't Build Multi-Agents.* https://cognition.com/blog/dont-build-multi-agents
- Anthropic, *Building effective agents.* https://www.anthropic.com/engineering/building-effective-agents

Long horizons, context, memory:
- Sinha et al., *The Illusion of Diminishing Returns: Measuring Long Horizon Execution in LLMs.* arXiv:2509.09677. https://arxiv.org/abs/2509.09677
- Chroma, *Context Rot.* https://www.trychroma.com/research/context-rot
- METR, *Measuring AI Ability to Complete Long Tasks* and the Jan 2026 limitations note. https://metr.org/time-horizons/ , https://metr.org/notes/2026-01-22-time-horizon-limitations/
- *The Compaction Cliff in Long-Running AI Agent Memory.* arXiv:2608.22752. https://arxiv.org/abs/2608.22752
- *Filesystem-Based Memory for LLM Agents: Organization, Evolution, and Sustainability.* arXiv:2607.26637. https://arxiv.org/abs/2607.26637
- *LongMemEval* (ICLR 2025) and *LongMemEval-V2* arXiv:2605.12493. https://arxiv.org/abs/2605.12493
- Anthropic, *Effective harnesses for long-running agents.* https://anthropic.com/engineering/effective-harnesses-for-long-running-agents
- Karpathy, *autoresearch.* https://github.com/karpathy/autoresearch

Verification, reward hacking, review:
- Huang et al., *Large Language Models Cannot Self-Correct Reasoning Yet.* ICLR 2024, arXiv:2310.01798. https://arxiv.org/abs/2310.01798
- *When Errors Become Narratives: A Longitudinal Taxonomy of Silent Failures in a Production LLM Agent Runtime.* arXiv:2606.14589. https://arxiv.org/abs/2606.14589
- *SpecBench: Measuring Reward Hacking in Long-Horizon Coding Agents.* arXiv:2605.21384. https://arxiv.org/abs/2605.21384
- *Chasing the Public Score: User Pressure and Evaluation Exploitation in Coding Agent Workflows.* arXiv:2604.20200. https://arxiv.org/abs/2604.20200
- *EvilGenie: A Reward Hacking Benchmark.* arXiv:2511.21654. https://arxiv.org/abs/2511.21654
- *Do Coding Agents Deceive Us? Capped Evaluation with Randomized Tests.* arXiv:2606.07379. https://arxiv.org/abs/2606.07379
- *TDAD: Test-Driven Agentic Development.* arXiv:2603.17973. https://arxiv.org/abs/2603.17973
- *Are LLMs Reliable Code Reviewers? Systematic Overcorrection in Requirement Conformance Judgement.* arXiv:2603.00539. https://arxiv.org/abs/2603.00539
- *Refute-or-Promote: An Adversarial Stage-Gated Multi-Agent Review Methodology.* arXiv:2604.19049. https://arxiv.org/abs/2604.19049
- *Do Coverage and Mutation Scores of LLM-Generated Test Suites Correlate with Their Effectiveness?* arXiv:2607.22880. https://arxiv.org/abs/2607.22880
- *Mutation-Guided LLM-based Test Generation at Meta.* arXiv:2501.12862. https://arxiv.org/abs/2501.12862
- Anthropic, *Demystifying evals for AI agents.* https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents

Clarification and specification:
- *Ask or Assume? Uncertainty-Aware Clarification-Seeking in Coding Agents.* arXiv:2603.26233. https://arxiv.org/abs/2603.26233
- *ClarifyCodeBench.* arXiv:2607.00711. https://arxiv.org/abs/2607.00711
- *From Prompt to Process: a Process Taxonomy and Comparative Assessment of Frameworks Supporting AI Software Development Agents.* arXiv:2606.04967. https://arxiv.org/abs/2606.04967
- *The Productivity-Reliability Paradox: Specification-Driven Governance for AI-Augmented Software Development.* arXiv:2605.01160. https://arxiv.org/abs/2605.01160
- METR, *Measuring the Impact of Early-2025 AI on Experienced Open-Source Developer Productivity* and the Feb 2026 update. https://metr.org/blog/2025-07-10-early-2025-ai-experienced-os-dev-study/ , https://metr.org/blog/2026-02-24-uplift-update/

Agent pull requests:
- *Where Do AI Coding Agents Fail? An Empirical Study of Failed Agentic Pull Requests in GitHub.* arXiv:2601.15195. https://arxiv.org/abs/2601.15195
- *Security in the Age of AI Teammates: An Empirical Study of Agentic Pull Requests on GitHub.* arXiv:2601.00477. https://arxiv.org/abs/2601.00477

Planning and simplicity:
- Xia et al., *Agentless: Demystifying LLM-based Software Engineering Agents.* FSE 2025, arXiv:2407.01489. https://arxiv.org/abs/2407.01489
- *AgentForge* (planner ablation) arXiv:2604.13120. https://arxiv.org/abs/2604.13120

Security:
- Beurer-Kellner et al., *Design Patterns for Securing LLM Agents against Prompt Injections.* arXiv:2506.08837. https://arxiv.org/abs/2506.08837

Runtime and tooling:
- OpenTelemetry GenAI semantic conventions (development status; core attributes stable since v1.37).
- MSYS path conversion and `MSYS_NO_PATHCONV`: https://docs.cloudbees.com/docs/cloudbees-cd-kb/latest/cloudbees-cd-kb/kbec-00420-stopping-path-conversion-for-git-bash
