"""Resolve product memory file paths with backward-compatible fallbacks."""

from __future__ import annotations

from pathlib import Path

from feature_paths import session_bootstrap_feature_paths


MEMORY_CHAR_LIMIT = 2200
USER_CHAR_LIMIT = 1375
SOUL_CHAR_LIMIT = 1500


def memories_dir(workspace: Path) -> Path:
    return workspace / "memories"


def user_skills_dir(workspace: Path) -> Path:
    return workspace / "skills"


def loop_meta_dir(workspace: Path) -> Path:
    return workspace / ".loop"


def soul_file(workspace: Path) -> Path:
    return memories_dir(workspace) / "SOUL.md"


def memory_file(workspace: Path) -> Path:
    canonical = memories_dir(workspace) / "MEMORY.md"
    if canonical.exists():
        return canonical
    legacy = workspace / "MEMORY.md"
    if legacy.exists():
        return legacy
    return canonical


def main_plan_file(workspace: Path) -> Path:
    """Canonical product plan: plan/main_plan.md (root main_plan.md = legacy fallback)."""
    canonical = workspace / "plan" / "main_plan.md"
    if canonical.exists():
        return canonical
    legacy = workspace / "main_plan.md"
    if legacy.exists():
        return legacy
    return canonical


def user_file(workspace: Path) -> Path:
    canonical = memories_dir(workspace) / "USER.md"
    if canonical.exists():
        return canonical
    legacy = workspace / "USER.md"
    if legacy.exists():
        return legacy
    return canonical


def context_file(workspace: Path) -> Path:
    return workspace / "CONTEXT.md"


def state_db(workspace: Path) -> Path:
    return workspace / "state.db"


def ensure_memory_layout(workspace: Path) -> dict[str, str]:
    """Create memory layout inside a product workspace."""
    actions: dict[str, str] = {}
    mem_dir = memories_dir(workspace)
    mem_dir.mkdir(parents=True, exist_ok=True)
    user_skills_dir(workspace).mkdir(parents=True, exist_ok=True)
    loop_meta_dir(workspace).mkdir(parents=True, exist_ok=True)
    (loop_meta_dir(workspace) / "pending" / "memory").mkdir(parents=True, exist_ok=True)
    (loop_meta_dir(workspace) / "pending" / "skills").mkdir(parents=True, exist_ok=True)

    root_memory = workspace / "MEMORY.md"
    canonical_memory = mem_dir / "MEMORY.md"
    if not canonical_memory.exists():
        if root_memory.exists():
            canonical_memory.write_text(root_memory.read_text(encoding="utf-8"), encoding="utf-8")
            actions["MEMORY.md"] = "copied legacy root MEMORY.md -> memories/MEMORY.md"
        else:
            starter = _load_template("MEMORY.template.md")
            if starter:
                canonical_memory.write_text(starter, encoding="utf-8")
                actions["MEMORY.md"] = "created memories/MEMORY.md from template"
            else:
                canonical_memory.write_text("# Memory\n\n", encoding="utf-8")
                actions["MEMORY.md"] = "created empty memories/MEMORY.md"
    else:
        actions["MEMORY.md"] = "exists"

    user_path = mem_dir / "USER.md"
    if not user_path.exists():
        user_path.write_text(_load_template("USER.template.md") or "# User Profile\n\n", encoding="utf-8")
        actions["USER.md"] = "created memories/USER.md"
    else:
        actions["USER.md"] = "exists"

    soul_path = soul_file(workspace)
    if not soul_path.exists():
        soul_path.write_text(_load_template("SOUL.template.md") or "# SOUL\n\n", encoding="utf-8")
        actions["SOUL.md"] = "created memories/SOUL.md"
    else:
        actions["SOUL.md"] = "exists"

    ctx_path = context_file(workspace)
    if not ctx_path.exists():
        ctx_path.write_text(_load_template("CONTEXT.template.md") or "# Product Context\n\n", encoding="utf-8")
        actions["CONTEXT.md"] = "created CONTEXT.md"
    else:
        actions["CONTEXT.md"] = "exists"

    db_path = state_db(workspace)
    if not db_path.exists():
        actions["state.db"] = "pending-init"
    else:
        actions["state.db"] = "exists"

    skills = user_skills_dir(workspace)
    readme = skills / "README.md"
    if not readme.exists():
        readme.write_text(
            "# User Skills\n\n"
            "Procedural memory for this product workspace. "
            "Tool canonical skills remain in `loop-engineer/skills/`.\n",
            encoding="utf-8",
        )
        actions["skills/"] = "created"
    else:
        actions["skills/"] = "exists"

    return actions


def _load_template(name: str) -> str:
    path = Path(__file__).resolve().parents[1] / "templates" / name
    if path.exists():
        return path.read_text(encoding="utf-8")
    return ""


# Commands that build. These get the task-scoped slice instead of the whole of
# TASKS.yml, GATES.yml and DOUBTS.md - on a real workspace that is 43KB replaced by
# under 4KB, and the removed content is provably about other tasks.
BUILD_COMMANDS = ("/develop-product", "/develop-product", "/startup-build-loop", "/loop-engine", "/all-in-one")

# Swapped out only when plan/BUILD_CONTEXT.md exists to replace them.
SLICED_BY_BUILD_CONTEXT = ("TASKS.yml", "GATES.yml", "DOUBTS.md")


def _is_build_command(command: str | None) -> bool:
    return bool(command) and any(name in command for name in BUILD_COMMANDS)


def session_bootstrap_paths(workspace: Path, command: str | None = None) -> list[Path]:
    """Session start read order.

    Planning reads the full files - it edits them. A build session reads the slice
    for the active task, and `plan/BUILD_CONTEXT.md` says where to find the rest.
    """
    build_context = workspace / "plan" / "BUILD_CONTEXT.md"
    slice_mode = _is_build_command(command) and build_context.exists()

    ordered = [
        workspace / "plan" / "SESSION_MANIFEST.md",
        soul_file(workspace),
        user_file(workspace),
        memory_file(workspace),
        context_file(workspace),
        workspace / "DOUBTS.md",
        main_plan_file(workspace),
        workspace / "HANDOFF.md",
        workspace / "TASKS.yml",
        workspace / "GATES.yml",
        workspace / "plan" / "PLAN_BOOTSTRAP.md",
        workspace / "plan" / "PLAN_SCALE.md",
        workspace / "plan" / "IDEA.md",
        workspace / "plan" / "PRODUCT_MAP.md",
        workspace / "plan" / "ULTRAPLAN_STATUS.md",
    ]
    ordered.extend(session_bootstrap_feature_paths(workspace, build=slice_mode))
    ordered.extend(
        [
        workspace / "COMPACT.md",
        workspace / "plan" / "AUTO_SKILLS.md",
        ]
    )

    if slice_mode:
        ordered = [p for p in ordered if p.name not in SLICED_BY_BUILD_CONTEXT]
        ordered.insert(1, build_context)

    return [path for path in ordered if path.exists()]


def session_read_paths(workspace: Path, command: str | None = None) -> list[Path]:
    return session_bootstrap_paths(workspace, command)


# Manifest tiers: what the agent reads first vs fetches on demand.
# Research shape (index-and-fetch): startup ships awareness, not contents -
# a session fixing a bug does not need the PRD, and a planning session does
# not need the last closeout. Most sessions need the core 7 only.
CORE_BOOTSTRAP_NAMES = (
    "SESSION_MANIFEST.md",
    "SOUL.md",
    "USER.md",
    "MEMORY.md",
    "CONTEXT.md",
    "main_plan.md",
    "HANDOFF.md",
)

# On-demand file -> when to read it. Everything not core lives here.
ON_DEMAND_TRIGGERS = {
    "DOUBTS.md": "planning or building against open questions (builds use BUILD_CONTEXT.md instead)",
    "TASKS.yml": "planning sessions - builds read the BUILD_CONTEXT.md slice",
    "GATES.yml": "planning sessions, or checking a gate before a build",
    "PLAN_BOOTSTRAP.md": "idea-entry commands (/plan-loop, /loop-engine with fresh text)",
    "PLAN_SCALE.md": "planning a product whose size is still unknown",
    "IDEA.md": "recovering the original product idea",
    "PRODUCT_MAP.md": "platform-scale planning",
    "ULTRAPLAN_STATUS.md": "platform-scale planning, to find the next step",
    "BUILD_CONTEXT.md": "every /develop-product session - the active task slice",
    "spec.md": "developing the active feature",
    "feature-plan.md": "developing the active feature",
    "tasks.md": "developing the active feature",
    "COMPACT.md": "when the context is heavy or you switched tools",
    "AUTO_SKILLS.md": "only when the manifest's Auto section names frontend skills",
    "AUTO_AGENT_SKILLS.md": "only when the manifest's Auto section names agent skills",
    "AUTO_DOMAIN_SKILLS.md": "only when the manifest's Auto section names domain skills",
    "AUTO_AGENTS.md": "only when the manifest's Auto section names agent roles",
}


def bootstrap_tiers(
    workspace: Path, command: str | None = None
) -> tuple[list[Path], list[tuple[Path, str]]]:
    """Split `session_bootstrap_paths` into (core, on-demand with triggers).

    Same file set, same build-slice swap - only the grouping is new, so the
    manifest can say "read these 7, fetch the rest when its trigger fires"
    instead of "read every file listed".
    """
    ordered = session_bootstrap_paths(workspace, command)
    core = [p for p in ordered if p.name in CORE_BOOTSTRAP_NAMES]
    on_demand = [
        (p, ON_DEMAND_TRIGGERS.get(p.name, "when the active task needs it"))
        for p in ordered
        if p not in core
    ]
    return core, on_demand
