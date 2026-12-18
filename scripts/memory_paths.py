"""Resolve product memory file paths with backward-compatible fallbacks."""

from __future__ import annotations

from pathlib import Path

from feature_paths import session_bootstrap_feature_paths


MEMORY_CHAR_LIMIT = 2200
USER_CHAR_LIMIT = 1375
SOUL_CHAR_LIMIT = 1500
USER_SKILLS_README = (
    "# User Skills\n\n"
    "Procedural memory for this product workspace. "
    "Tool canonical skills remain in `loop-engineer/skills/`.\n"
)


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
    """A retired session database. Nothing creates one; `state_db_export.py` moves one aside."""
    return workspace / "state.db"


def ensure_memory_layout(workspace: Path, *, minimal: bool = False) -> dict[str, str]:
    """Seed the full layout for setup/import, or just durable memory for routine sessions."""
    loop_meta_dir(workspace).mkdir(parents=True, exist_ok=True)
    if minimal:
        # Keep a legacy root diary in use until an explicit migration.
        path = memory_file(workspace)
        if path.exists():
            return {"MEMORY.md": "exists"}
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8") as handle:
                handle.write("# Memory\n")
        except FileExistsError:  # Another session seeded it first.
            return {"MEMORY.md": "exists"}
        return {"MEMORY.md": "created empty memories/MEMORY.md"}

    actions: dict[str, str] = {}
    mem_dir = memories_dir(workspace)
    mem_dir.mkdir(parents=True, exist_ok=True)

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

    if state_db(workspace).exists():
        actions["state.db"] = "retired - exported and moved aside at the next session start"

    skills = user_skills_dir(workspace)
    skills.mkdir(parents=True, exist_ok=True)
    readme = skills / "README.md"
    if not readme.exists():
        readme.write_text(USER_SKILLS_README, encoding="utf-8")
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
    from task_context import generated_context

    slice_mode = _is_build_command(command) and generated_context(workspace)

    ordered = [
        workspace / "plan" / "SESSION_MANIFEST.md",
        workspace / "HANDOFF.md",
        context_file(workspace),
        main_plan_file(workspace),
        memory_file(workspace),
        user_file(workspace),
        soul_file(workspace),
        workspace / "DOUBTS.md",
        workspace / "TASKS.yml",
        workspace / "GATES.yml",
    ]
    if command in ("/plan-loop", "/startup-discovery-loop", "/ultraplan-loop", "/loop-engine", "/all-in-one", "/revise-plan"):
        ordered.extend(workspace / "plan" / name for name in (
            "PLAN_SCALE.md", "IDEA.md", "PRODUCT_MAP.md", "ULTRAPLAN_STATUS.md",
        ))
    ordered.extend(session_bootstrap_feature_paths(workspace, build=slice_mode))

    if slice_mode:
        ordered = [p for p in ordered if p.name not in SLICED_BY_BUILD_CONTEXT]
        ordered.insert(1, build_context)

    return [path for path in ordered if path.exists()]


# Manifest tiers: what the agent reads first vs fetches on demand.
# Research shape (index-and-fetch): startup ships awareness, not contents -
# a session fixing a bug does not need the PRD, the plan or the memory log. The manifest,
# the handoff and the constraints. A workspace that keeps one record has no manifest file
# and no handoff file: `loop session-start` prints both, and CONTEXT.md is all it reads.
CORE_BOOTSTRAP_NAMES = (
    "SESSION_MANIFEST.md",
    "HANDOFF.md",
    "CONTEXT.md",
)

# On-demand file -> when to read it. Everything not core lives here.
ON_DEMAND_TRIGGERS = {
    "main_plan.md": "planning, or a question about what the product is (its strategy sections are in plan/main_plan/)",
    "MEMORY.md": "before repeating work an earlier session did, or when it may have learned something here",
    "USER.md": "writing for the user, or choosing how to work with them",
    "SOUL.md": "writing in the product's voice",
    "DOUBTS.md": "by id, through `loop entry <ID>`; open ones through `loop doubts list`",
    "TASKS.yml": "by id, through `loop entry <ID>`; a build gets its active task from session start",
    "GATES.yml": "by id, through `loop entry <ID>`, before a build that needs the gate",
    "PLAN_SCALE.md": "planning a product whose size is still unknown",
    "IDEA.md": "recovering the original product idea",
    "PRODUCT_MAP.md": "platform-scale planning",
    "ULTRAPLAN_STATUS.md": "platform-scale planning, to find the next step",
    "BUILD_CONTEXT.md": "every /develop-product session - the active task slice",
    "spec.md": "developing the active feature",
    "feature-plan.md": "developing the active feature",
    "tasks.md": "developing the active feature",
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
