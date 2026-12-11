#!/usr/bin/env python3
"""Validate the Loop Engineering OS template before publishing.

This script intentionally uses only the Python standard library so it works in
fresh clones and direct agent environments.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

REQUIRED_PATHS = [
    "AGENTS.md",
    "README.md",
    ".gitignore",
    "loop.config.example.yml",
    "CURSOR.md",
    "CLAUDE.md",
    "CODEX.md",
    "OPENCODE.md",
    "GROK.md",
    "skills/setup-loop-engine/SKILL.md",
    "skills/plan-loop/SKILL.md",
    "skills/revise-plan/SKILL.md",
    "skills/ask-loop/SKILL.md",
    "skills/develop-product/SKILL.md",
    "skills/loop-engine/SKILL.md",
    "skills/prod-gap/SKILL.md",
    "skills/status/SKILL.md",
    "skills/doctor/SKILL.md",
    "skills/sync-loop-state/SKILL.md",
    "skills/release-check/SKILL.md",
    "skills/deployment-plan/SKILL.md",
    "skills/session-recall/SKILL.md",
    "skills/memory-review/SKILL.md",
    "skills/migrate-import/SKILL.md",
    "skills/session-start/SKILL.md",
    "skills/session-end/SKILL.md",
    "skills/frontend-animation/SKILL.md",
    "skills/feature-new/SKILL.md",
    "skills/spec-clarify/SKILL.md",
    "skills/spec-checklist/SKILL.md",
    "skills/resolve-doubts/SKILL.md",
    "skills/feature-converge/SKILL.md",
    "skills/product-tree/SKILL.md",
    "skills/eval-loop/SKILL.md",
    "skills/ultraplan-loop/SKILL.md",
    "skills/upgrade-loop-engineer/SKILL.md",
    "skills/feature-workflow/SKILL.md",
    "skills/plan-loop/phases/spec-clarify.md",
    "skills/plan-loop/phases/spec-checklist.md",
    "skills/plan-loop/phases/resolve-doubts.md",
    "skills/plan-loop/phases/ultraplan.md",
    "skills/frontend-animation/references/ui-motion.md",
    "skills/frontend-animation/references/gsap-animation.md",
    "skills/frontend-animation/references/3d-rendering.md",
    "skills/frontend-animation/references/modern-web-design.md",
    "skills/frontend-animation/references/motion-reference.md",
    "skills/frontend-animation/references/3d-reference.md",
    "skills/frontend-animation/references/design-patterns.md",
    "skills/frontend-animation/references/quality-checklists.md",
    "skills/frontend-animation/references/external-skill-chain.md",
    "skills/frontend-animation/examples/motion-patterns.md",
    "skills/plan-loop/phases/council.md",
    "skills/plan-loop/phases/task-compiler.md",
    "skills/implementation-planner/SKILL.md",
    "skills/code-reviewer/SKILL.md",
    "templates/main_plan.template.md",
    "templates/step_plan.template.md",
    "templates/prd.template.md",
    "templates/adr.template.md",
    "templates/risks.template.md",
    "templates/metrics.template.md",
    "templates/acceptance_criteria.template.md",
    "templates/test_plan.template.md",
    "templates/prod_gap.template.md",
    "templates/status.template.md",
    "templates/doctor.template.md",
    "templates/sync_loop_state.template.md",
    "templates/release_check.template.md",
    "templates/deployment_plan.template.md",
    "templates/USER.template.md",
    "templates/SOUL.template.md",
    "templates/CONTEXT.template.md",
    "templates/session_recall.template.md",
    "templates/memory_review.template.md",
    "templates/plan_deployment_questions.md",
    "templates/starter/docs/ACCEPTANCE_CRITERIA.md",
    "templates/starter/docs/TEST_PLAN.md",
    "templates/starter/docs/interview_script.md",
    "docs/PROCESS.md",
    "docs/UPGRADE.md",
    "docs/DATA_LAYOUT.md",
    "templates/feature_spec.template.md",
    "templates/feature_plan.template.md",
    "templates/feature_tasks.template.md",
    "templates/feature_clarifications.template.md",
    "templates/feature_research.template.md",
    "templates/feature_spec_checklist.template.md",
    "templates/product_map.template.md",
    "scripts/workspace_tree.py",
    "scripts/scope_paths.py",
    "scripts/scope_absorb.py",
    "scripts/scope_readiness.py",
    "scripts/scope_layout.py",
    "scripts/contracts.py",
    "scripts/cloud_inventory.py",
    "scripts/hierarchy_drift.py",
    "scripts/dependency_ledger.py",
    "scripts/graph_index.py",
    "scripts/graph_schema.py",
    "scripts/evidence_review.py",
    "scripts/eval_suite.py",
    "scripts/task_context.py",
    "scripts/freshness.py",
    "templates/ultraplan_overview.template.md",
    "templates/ultraplan_prd.template.md",
    "templates/ultraplan_architecture.template.md",
    "templates/ultraplan_agents.template.md",
    "templates/ultraplan_data.template.md",
    "templates/ultraplan_integrations.template.md",
    "templates/ultraplan_risks.template.md",
    "templates/ultraplan_acceptance.template.md",
    "docs/FEATURE_WORKFLOW.md",
    "docs/ULTRAPLAN.md",
    "docs/SESSION_LIFECYCLE.md",
    "docs/INTERNAL_RUNTIME.md",
    "evals/plan_quality_rubric.md",
    "evals/development_quality_rubric.md",
    "scripts/setup_loop_engine.py",
    "scripts/setup_options.py",
    "scripts/workspace_resolver.py",
    "scripts/init_product.py",
    "scripts/workspace_utils.py",
    "scripts/workspace_registry.py",
    "scripts/prod_gap.py",
    "scripts/source_tree_scan.py",
    "scripts/detect_workspace.py",
    "scripts/status.py",
    "scripts/doctor.py",
    "scripts/sync_loop_state.py",
    "scripts/release_check.py",
    "scripts/deployment_plan.py",
    "scripts/deployment_topics.py",
    "scripts/migrate_workspace.py",
    "scripts/loop_home.py",
    "scripts/memory_paths.py",
    "scripts/session_history.py",
    "scripts/state_db_export.py",
    "scripts/session_search.py",
    "scripts/migrate_import.py",
    "scripts/import_scanner.py",
    "scripts/frontend_skill_router.py",
    "scripts/session_lifecycle.py",
    "scripts/feature_paths.py",
    "scripts/new_feature.py",
    "scripts/feature_converge.py",
    "scripts/plan_paths.py",
    "scripts/plan_scale.py",
    "scripts/plan_extract.py",
    "scripts/plan_idea.py",
    "scripts/ultraplan_harness.py",
    "scripts/loop_update.py",
    "scripts/runtime_update.py",
    "scripts/loop_cli.py",
    "scripts/execution_runtime.py",
    "scripts/execution_cli.py",
    "scripts/execution_backends.py",
    "scripts/execution_schemas.py",
    "scripts/execution_supervisor.py",
    "scripts/supervisor_process.py",
    "scripts/local_process_runner.py",
    "scripts/install_skills.py",
    "scripts/harness_adapters.py",
    "scripts/capabilities.py",
    "scripts/test_capabilities.py",
    "manifests/capabilities.json",
    "manifests/install_profiles.json",
    "docs/SKILL_CONTRACT.md",
    "manifests/skill_policy.json",
    "scripts/skill_audit.py",
    "scripts/test_skill_audit.py",
    "scripts/domain_skill_router.py",
    "scripts/test_domain_skill_router.py",
    "skills/data-engineering/SKILL.md",
    "skills/ml-engineering/SKILL.md",
    "skills/operations/SKILL.md",
    "manifests/agents.json",
    "scripts/agent_registry.py",
    "scripts/test_agent_registry.py",
    "scripts/agent_router.py",
    "scripts/test_agent_router.py",
    "manifests/events.json",
    "scripts/assurance_findings.py",
    "scripts/test_assurance_findings.py",
    "scripts/event_store.py",
    "scripts/test_event_store.py",
    "scripts/learning_candidates.py",
    "scripts/test_learning_candidates.py",
    "harnesses/worker_versions.json",
    "docs/LOOP_EXECUTION_ARCHITECTURE_PLAN.md",
    "scripts/auto_update.py",
    "scripts/team_init.py",
    "docs/DISTRIBUTION.md",
    "docs/CONTINUATION.md",
    "scripts/memory_curator.py",
    "scripts/session_recall.py",
    "scripts/skill_resolver.py",
    "scripts/pending_writes.py",
    "scripts/unattended.py",
    "loop.cmd",
    "loop",
    "install.sh",
    "install.ps1",
    "scripts/upgrade_loop_engineer.py",
    "scripts/validate_outputs.py",
    "templates/starter/plan/main_plan.md",
    "templates/starter/plan/README.md",
    "templates/starter/DOUBTS.md",
    "templates/starter/TASKS.yml",
    "templates/starter/GATES.yml",
    "templates/starter/HANDOFF.md",
    "templates/starter/CURRENT_STATE.md",
    "templates/starter/DECISIONS.md",
    "templates/starter/EVIDENCE_LOG.md",
    "templates/starter/.ai/SESSION_LOG.md",
    "templates/MEMORY.template.md",
    # /loop-engine work chains: the recipes, their router, the agent-facing procedure and
    # the tests that keep the three from drifting apart.
    "manifests/chains.json",
    "scripts/chain_router.py",
    "scripts/test_chain_router.py",
    "scripts/test_deploy_target.py",
    "scripts/test_chain_session.py",
    "skills/loop-engine/chain.md",
]

# Product-specific terms should not appear in the open-source template.
# Keep the default list empty so this repo stays product-neutral. Maintainers
# can create a local `.template-banned-terms` file with one regex per line.
BANNED_PATTERNS: list[str] = []

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".tmp"}

FEATURE_WIRING = [
    ("AGENTS.md", "/feature-new"),
    ("AGENTS.md", "/feature-converge"),
    ("skills/plan-loop/SKILL.md", "PLAN_BOOTSTRAP"),
    # The old form asserted the usage line of `commands/plan-loop.md`, which no longer
    # exists. What the assertion was protecting - that the user's idea is the input the
    # command carries into the session - is now expressed by the session-start call.
    ("skills/plan-loop/SKILL.md", '--text "<user product idea>"'),
    ("skills/loop-engine/SKILL.md", "PLAN_BOOTSTRAP"),
    ("skills/plan-loop/SKILL.md", "PLAN_BOOTSTRAP"),
    ("skills/plan-loop/SKILL.md", "loop feature new"),
    ("skills/plan-loop/SKILL.md", "loop session-end"),
    ("skills/develop-product/SKILL.md", "feature converge"),
    ("skills/develop-product/SKILL.md", "AUTO_SKILLS"),
    ("skills/develop-product/SKILL.md", "loop session-end"),
    ("skills/loop-engine/SKILL.md", "session-start"),
    ("skills/loop-engine/SKILL.md", "feature-converge"),
    ("skills/loop-engine/SKILL.md", "skills/plan-loop/SKILL.md"),
    ("skills/loop-engine/SKILL.md", "skills/develop-product/SKILL.md"),
    ("skills/loop-engine/SKILL.md", "feature-converge"),
    ("skills/loop-engine/SKILL.md", "session-start"),
    ("skills/plan-loop/phases/task-compiler.md", "tasks.md"),
    ("skills/develop-product/SKILL.md", "feature-converge"),
    ("skills/plan-loop/SKILL.md", "spec-clarify"),
    ("AGENTS.md", "docs/CONTINUATION.md"),
    ("AGENTS.md", "docs/INTERNAL_RUNTIME.md"),
    ("docs/INTERNAL_RUNTIME.md", "Compatibility policy"),
    ("scripts/loop_cli.py", "Internal deterministic runtime"),
    ("skills/plan-loop/SKILL.md", "terminus"),
    ("skills/loop-engine/SKILL.md", "Continuation"),
    ("skills/plan-loop/phases/spec-clarify.md", "Continue automatically"),
    ("skills/plan-loop/phases/spec-checklist.md", "Continue automatically"),
    ("skills/plan-loop/phases/task-compiler.md", "Continue automatically"),
    ("scripts/loop_cli.py", "feature"),
    ("scripts/memory_paths.py", "session_bootstrap_feature_paths"),
    ("scripts/session_lifecycle.py", "read_active_feature"),
]

MAIN_LOOP_COMMANDS = ["skills/plan-loop/SKILL.md", "skills/develop-product/SKILL.md", "skills/loop-engine/SKILL.md"]

MAIN_LOOP_FEATURES = [
    "session-start",
    "PLAN_BOOTSTRAP",
    "ultraplan",
    "session-end",
    "SESSION_MANIFEST",
    "feature new",
    "spec-clarify",
    "spec-checklist",
    "task-compiler",
    "AUTO_SKILLS",
    "feature converge",
    "prod-gap",
    "memory review",
    "loop skills chain",
]
TEXT_SUFFIXES = {
    ".md",
    ".yml",
    ".yaml",
    ".json",
    ".txt",
    ".py",
    ".ps1",
    ".sh",
}


def iter_text_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.is_file() and path.suffix in TEXT_SUFFIXES:
            files.append(path)
    return files


def check_required_paths(errors: list[str]) -> None:
    for rel in REQUIRED_PATHS:
        if not (ROOT / rel).exists():
            errors.append(f"missing required path: {rel}")


def check_uninitialized_template(errors: list[str]) -> None:
    main_plan = ROOT / "templates" / "starter" / "plan" / "main_plan.md"
    if main_plan.exists() and "Status: **UNINITIALIZED**" not in main_plan.read_text(encoding="utf-8"):
        errors.append("templates/starter/plan/main_plan.md must remain UNINITIALIZED")

    step_files = [
        path
        for path in (ROOT / "plan").glob("step_*.md")
        if path.name != "README.md"
    ]
    if step_files:
        joined = ", ".join(str(path.relative_to(ROOT)) for path in step_files)
        errors.append(f"template repo must not contain product step files: {joined}")

    feature_dirs = [
        path
        for path in (ROOT / "plan" / "features").iterdir()
        if path.is_dir()
    ] if (ROOT / "plan" / "features").is_dir() else []
    if feature_dirs:
        joined = ", ".join(str(path.relative_to(ROOT)) for path in feature_dirs)
        errors.append(f"template repo must not contain product feature folders: {joined}")

    active_feature = ROOT / ".loop" / "active-feature.json"
    if active_feature.exists():
        errors.append("template repo must not contain .loop/active-feature.json")


def check_banned_terms(errors: list[str]) -> None:
    local_terms = ROOT / ".template-banned-terms"
    raw_patterns = list(BANNED_PATTERNS)
    if local_terms.exists():
        raw_patterns.extend(
            line.strip()
            for line in local_terms.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        )

    patterns = [re.compile(pattern, re.IGNORECASE) for pattern in raw_patterns]
    for path in iter_text_files():
        rel = path.relative_to(ROOT)
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pattern in patterns:
            if pattern.search(text):
                errors.append(f"product-specific term {pattern.pattern!r} found in {rel}")


# A `loop` subcommand that no skill or command file mentions is unreachable in
# practice: users type slash commands, and the agent works from the files listed here.
# Four checks shipped in exactly that state - `loop evidence`, `loop fresh`,
# `loop graph` and `loop archive` - reachable only by someone who already knew they
# existed, which is the same way the approval queue reached 164 entries nobody drained.
#
# Anything genuinely manual belongs below with the reason it cannot be automatic.
# Each of these needs an argument the harness cannot derive, or acts outside the
# workspace, so firing it on its own would be wrong rather than merely unhelpful.
MANUAL_BY_DESIGN = {
    "setup": "creates the workspace; must be intentional",
    "update": "updates the runtime the agent is running from",
    "migrate": "needs a --source path only the user knows",
    "team-init": "commits a bootstrap to the repo for teammates",
    "skills": "writes routers outside the workspace; setup and update already call it",
    "home": "diagnostic; prints the layout and changes nothing",
    "bootstrap": "diagnostic; prints the session read order",
    "session": "ad-hoc search over past sessions",
    "pending": "the opt-in --stage memory path only",
}


def loop_subcommands() -> list[str]:
    """Top-level `loop` subcommands, read from the parser that defines them."""
    source = (ROOT / "scripts" / "loop_cli.py").read_text(encoding="utf-8", errors="ignore")
    # `sub` is the top-level subparser; nested groups use their own variable names,
    # so this deliberately matches only the outermost level.
    return sorted(set(re.findall(r'\bsub\.add_parser\(\s*"([a-z][a-z-]*)"', source)))


def check_command_reachability(errors: list[str]) -> None:
    surface_files = list((ROOT / "skills").rglob("*.md")) + list((ROOT / "commands").rglob("*.md"))
    surface = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in surface_files)

    for name in loop_subcommands():
        if name in MANUAL_BY_DESIGN:
            continue
        # Reachable in any form the surface actually uses: the CLI form, a slash
        # command, or a skill directory. `compact` is reached as `/compact-loop` and
        # `sync` as `/sync-loop-state`, so matching only `loop <name>` reports
        # capabilities that are wired perfectly well.
        escaped = re.escape(name)
        if re.search(
            rf"\bloop {escaped}\b|/{escaped}\b|/{escaped}-|skills/{escaped}\b|skills/{escaped}-",
            surface,
        ):
            continue
        errors.append(
            f"`loop {name}` is named in no skill or command file, so nothing will ever run it. "
            f"Wire it into the skill that owns the capability, or add it to "
            f"MANUAL_BY_DESIGN in {Path(__file__).name} with the reason it cannot be automatic."
        )

    stale = sorted(set(MANUAL_BY_DESIGN) - set(loop_subcommands()))
    for name in stale:
        errors.append(f"MANUAL_BY_DESIGN lists `loop {name}`, which is no longer a command - drop it.")


# A skill nothing points at is as unreachable as a CLI command nothing names.
#
# What "points at it" means changed when `commands/` was removed. This check used to seed
# its walk from root `*.md` plus `commands/*.md`, on the assumption that a command file
# named each skill by path. With `commands/` gone and AGENTS.md's 101-row table gone with
# it, that seed set collapsed and the check reported ~120 of 128 skills as dead - on every
# `loop update`, for skills that route perfectly well.
#
# The routing model it should encode is the one AGENTS.md states and `skill_audit`'s
# SKILL-REACHABILITY-006 already implements: **a user-invocable skill is reachable by
# construction**, because its frontmatter `description` is the trigger the host routes on.
# Only `user-invocable: false` skills - model-invoked knowledge like `codebase-design` -
# need a parent that names them.
def _skill_refs(text: str, known: set[str]) -> set[str]:
    return set(re.findall(r"skills/([a-z0-9-]+)/", text)) & known


def check_skill_reachability(errors: list[str]) -> None:
    from skill_meta import command_skills, skill_files

    skills = {p.parent.name: p.parent for p in skill_files(ROOT)}
    if not skills:
        return
    # Entry points: every skill a user can type, plus anything the root files name.
    queue = [p.parent.name for p in command_skills(ROOT)]
    for path in ROOT.glob("*.md"):
        queue += _skill_refs(path.read_text(encoding="utf-8", errors="ignore"), set(skills))

    seen: set[str] = set()
    while queue:
        name = queue.pop()
        if name in seen:
            continue
        seen.add(name)
        for path in skills[name].rglob("*.md"):
            queue += _skill_refs(path.read_text(encoding="utf-8", errors="ignore"), set(skills))

    for name in sorted(set(skills) - seen):
        errors.append(
            f"`skills/{name}/` sets `user-invocable: false` and no reachable skill names "
            "it, so nothing will ever load it. Point at it from the skill that owns the "
            "capability, or drop `user-invocable: false` so a user can type it."
        )


# README.md is the only one of these files a human reads before installing anything, and
# it is the one nothing was checking. It drifted five commits: `/ask-loop`, `/revise-plan`,
# `/resolve-doubts`, `/eval-loop`, `/product-tree-sync` and `/diagnose-loop` all shipped
# without ever appearing in it. AGENTS.md's Portable Commands table is the source of truth;
# an alias row does not need its own README entry, since it points at a command that has one.
#
# The source of truth moved. It used to be AGENTS.md's Portable Commands table, which was
# deleted deliberately - it restated all 101 commands, named two files per row, and was
# 20,878 bytes read on every invocation. With the table gone this check reported only
# "AGENTS.md has no Portable Commands table", which is true and useless.
#
# The skills are the registry now, so ask them directly: every skill a user can type
# should appear in the README under the name they would type it by (`/adr`, not
# `/architecture-decision-records`). An alias needs no separate row - it points at a
# command that has one.
def documented_commands() -> dict[str, set[str]]:
    from skill_meta import public_names

    return public_names(ROOT)


def check_readme_covers_commands(errors: list[str]) -> None:
    commands = documented_commands()
    if not commands:
        errors.append("no user-invocable skills found - nothing can be checked against README.md.")
        return
    readme = (ROOT / "README.md").read_text(encoding="utf-8", errors="ignore")
    for skill, names in sorted(commands.items()):
        if any(re.search(rf"/{re.escape(n)}\b", readme) for n in names):
            continue
        typed = " or ".join(f"`/{n}`" for n in sorted(names))
        errors.append(
            f"{typed} reaches `skills/{skill}/` but no such name appears in README.md, "
            "so nobody reading the README knows it exists. Add it to the matching section."
        )


# AGENTS.md #13: never end a turn by telling the user to run a command you could have
# run. `/product-tree-sync` shipped saying "Writes reports, then stops... hand off to
# `/resolve-doubts`", so a user who ran it got a list of chores instead of the questions
# the sync had just computed - each of which already carried a recommended answer.
#
# Handing a command back is legitimate exactly twice: when the command is read-only by
# design and the next step writes, and when a real Stop Condition is named. Both are
# declared, not inferred.
HANDS_BACK = re.compile(r"hand off to\s+`?/", re.I)
READ_ONLY_BY_DESIGN = {
    "skills/product-tree/SKILL.md": "a read-only view; resolving is a different command",
    "skills/ask-loop/SKILL.md": "answers questions without writing, by design",
}


def _continuation_of(text: str) -> str:
    match = re.search(r"^##+\s*Contin\w*.*$", text, re.M)
    return text[match.start():] if match else ""


def check_continuation_handoffs(errors: list[str]) -> None:
    for path in sorted(list((ROOT / "commands").glob("*.md")) + list((ROOT / "skills").rglob("*.md"))):
        rel = path.relative_to(ROOT).as_posix()
        if rel in READ_ONLY_BY_DESIGN:
            continue
        section = _continuation_of(path.read_text(encoding="utf-8", errors="ignore"))
        if not section or not HANDS_BACK.search(section):
            continue
        if re.search(r"Stop Condition", section, re.I):
            continue
        errors.append(
            f"{rel} ends by handing the user a slash command, with no Stop Condition named "
            "(AGENTS.md #13). Run it, or name the Stop Condition - or add the file to "
            "READ_ONLY_BY_DESIGN with the reason it cannot act."
        )
    stale = sorted(set(READ_ONLY_BY_DESIGN) - {
        p.relative_to(ROOT).as_posix()
        for p in list((ROOT / "commands").glob("*.md")) + list((ROOT / "skills").rglob("*.md"))
    })
    for rel in stale:
        errors.append(f"READ_ONLY_BY_DESIGN lists {rel}, which no longer exists - drop it.")


# `/loop-engine` carries flow diagrams for both branches, and they drift. Its develop
# diagram named prod-gap and deployment-plan but not `evaluate` or `release-check`, so an
# agent following it skipped the eval gate entirely - while the routers it summarises had
# moved on. A diagram that omits a phase the router can select is worse than no diagram.
def _routed_phases() -> dict[str, list[str]]:
    sys.path.insert(0, str(ROOT / "scripts"))
    import build_phase
    import plan_phase

    return {"build": sorted(build_phase.PHASE_FILES), "plan": sorted(plan_phase.PHASE_FILES)}


def check_flow_covers_phases(errors: list[str]) -> None:
    path = ROOT / "commands" / "loop-engine.md"
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8", errors="ignore").lower()
    try:
        routed = _routed_phases()
    except Exception as exc:  # noqa: BLE001 - a broken import is another check's problem
        errors.append(f"could not read the phase routers to check /loop-engine: {exc}")
        return
    for branch, phases in routed.items():
        for phase in phases:
            if phase.lower() not in text:
                errors.append(
                    f"skills/loop-engine/SKILL.md never names the `{phase}` phase, which the "
                    f"{branch} router can select. An agent following its flow would skip it."
                )


def check_skill_frontmatter(errors: list[str]) -> None:
    for skill_path in (ROOT / "skills").glob("*/SKILL.md"):
        text = skill_path.read_text(encoding="utf-8", errors="ignore")
        if not text.startswith("---\n"):
            errors.append(f"skill missing YAML frontmatter: {skill_path.relative_to(ROOT)}")
            continue
        frontmatter = text.split("---", 2)[1]
        if "name:" not in frontmatter or "description:" not in frontmatter:
            errors.append(f"skill frontmatter needs name and description: {skill_path.relative_to(ROOT)}")


def check_feature_wiring(errors: list[str]) -> None:
    for rel, needle in FEATURE_WIRING:
        path = ROOT / rel
        if not path.exists():
            errors.append(f"feature wiring file missing: {rel}")
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if needle not in text:
            errors.append(f"feature workflow not wired: {rel} must mention {needle!r}")


def check_main_loop_coverage(errors: list[str]) -> None:
    """Ensure /plan-loop, /develop-product, /loop-engine each reference core cycle features."""
    combined = ""
    for rel in MAIN_LOOP_COMMANDS:
        path = ROOT / rel
        if not path.exists():
            errors.append(f"main loop command missing: {rel}")
            continue
        combined += path.read_text(encoding="utf-8", errors="ignore") + "\n"
    if not combined:
        return
    for feature in MAIN_LOOP_FEATURES:
        if feature not in combined:
            errors.append(
                f"main loop gap: none of {MAIN_LOOP_COMMANDS} mention {feature!r}"
            )
    # Each master command used to carry a "Cycle checklist" table restating every step,
    # beside two more copies of the same procedure - 2,500-3,200 words loaded every run.
    # The routers now carry one table mapping computed phase (or state) to the one file
    # that runs it; that table is what keeps every step reachable, so it is what is checked.
    for rel in MAIN_LOOP_COMMANDS:
        text = (ROOT / rel).read_text(encoding="utf-8", errors="ignore")
        if "Cycle checklist" not in text and not re.search(r"^\|\s*(Phase|State)\s*\|", text, re.M):
            errors.append(f"main loop command has neither a cycle checklist nor a phase router table: {rel}")


def check_capability_registry(errors: list[str]) -> None:
    try:
        from capabilities import CapabilityRegistry

        errors.extend(f"capability registry: {error}" for error in CapabilityRegistry.load(ROOT).validate())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        errors.append(f"capability registry could not be loaded: {exc}")


def check_skill_contracts(errors: list[str]) -> None:
    try:
        from skill_audit import SkillAudit, load_policy

        for finding in SkillAudit(ROOT, load_policy(ROOT)).validate():
            errors.append(
                f"skill contract: {finding['rule_id']} {finding['location']}: {finding['evidence']}"
            )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        errors.append(f"skill contracts could not be audited: {exc}")


def main() -> int:
    errors: list[str] = []
    check_required_paths(errors)
    check_uninitialized_template(errors)
    check_banned_terms(errors)
    check_skill_frontmatter(errors)
    check_feature_wiring(errors)
    check_main_loop_coverage(errors)
    check_command_reachability(errors)
    check_skill_reachability(errors)
    check_readme_covers_commands(errors)
    check_continuation_handoffs(errors)
    check_flow_covers_phases(errors)
    check_capability_registry(errors)
    check_skill_contracts(errors)

    if errors:
        print("Template validation failed:\n")
        for error in errors:
            print(f"- {error}")
        return 1

    print("Template validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
