#!/usr/bin/env python3
"""Deterministic build-phase router for /develop-product.

Planning already works this way: `plan_phase.py` computes which phase applies and
the skill loads exactly one `phases/*.md`. Development did not - its `Read First`
listed 32 items, 27 of them unconditional, and the five conditions were prose the
model had to evaluate for itself ("when requirements blocked"). So a session that
only needed to write a test still pulled in the agent-builder, deployment-plan and
security-compliance skills.

Same contract as the planning router: cheap state signals, rules first (`AGENTS.md`
non-negotiable #4), one phase file loaded.

Phases, in loop order:
    [clarify if a blocking doubt is answerable]
    scaffold -> implement -> test -> converge -> release -> deploy
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

PHASE_FILES = {
    "scaffold": "skills/develop-product/phases/scaffold.md",
    "implement": "skills/develop-product/phases/implement.md",
    "test": "skills/develop-product/phases/test.md",
    "converge": "skills/develop-product/phases/converge.md",
    "evaluate": "skills/eval-loop/SKILL.md",
    "clarify": "skills/plan-loop/phases/resolve-doubts.md",
    "release": "skills/develop-product/phases/release.md",
    "deploy": "skills/develop-product/phases/deploy.md",
}

# Skills worth loading per phase. Everything else stays unread until its phase.
PHASE_SKILLS = {
    "scaffold": ["skills/implementation-planner/SKILL.md", "skills/tool-orchestrator/SKILL.md"],
    "implement": ["skills/implementation-planner/SKILL.md", "skills/feature-workflow/SKILL.md"],
    "test": ["skills/qa-validation/SKILL.md"],
    "converge": ["skills/feature-converge/SKILL.md", "skills/code-reviewer/SKILL.md"],
    "evaluate": ["skills/eval-loop/SKILL.md"],
    "clarify": ["skills/research-search/SKILL.md"],
    "release": [
        "skills/security-compliance/SKILL.md",
        "skills/prod-gap/SKILL.md",
        "skills/deployment-plan/SKILL.md",
        "skills/cicd-release/SKILL.md",
    ],
    "deploy": [
        "skills/deploy/SKILL.md",
        "skills/deployment-plan/SKILL.md",
        "skills/cicd-release/SKILL.md",
        "skills/security-compliance/SKILL.md",
    ],
}

DONE = ("completed", "done", "complete")


def _tasks(workspace: Path) -> list[dict]:
    """The tasks this build should choose from.

    Scope-filtered when a sub-product is selected. Reading only the root `TASKS.yml`
    made `/develop-product work on payer forms` pick a *platform* task, because the
    scope's own tasks were never loaded - the session would announce one sub-product
    and then build something else entirely.

    Platform tasks stay in the list on purpose: platform work gates scope work, so a
    scope that could not see it would report itself unblocked when it is not.
    """
    try:
        import scope_paths as sp
        import scope_state

        if sp.list_scopes(workspace):
            active = sp.resolve(workspace)
            slug = active.scope.slug if active.scope is not None else None
            return scope_state.load_tasks(workspace, scope=slug)
    except Exception as _degraded_exc:  # noqa: BLE001 - a workspace without scopes reads as it always did
        _degraded_note("build_phase._tasks", _degraded_exc)
        pass
    try:
        from task_context import parse_tasks

        return parse_tasks(workspace)
    except Exception as _degraded_exc:
        _degraded_note("build_phase._tasks", _degraded_exc)
        return []


def _active(workspace: Path, tasks: list[dict]) -> dict | None:
    """The task to build now.

    When a sub-product is selected, its own tasks are considered first, and platform
    tasks only once it has nothing available. Otherwise the choice falls out of file
    order - a session that announced `payer-forms` would pick a platform task simply
    because platform tasks are listed first, which is not what the user asked for.
    """
    try:
        from task_context import active_task
    except Exception as _degraded_exc:
        _degraded_note("build_phase._active", _degraded_exc)
        return None

    try:
        import scope_paths as sp

        active = sp.resolve(workspace)
        if active.scope is not None:
            mine = [t for t in tasks if t.get("scope") == active.scope.slug]
            chosen = active_task(mine) if mine else None
            if chosen is not None:
                return chosen
    except Exception as _degraded_exc:  # noqa: BLE001
        _degraded_note("build_phase._active", _degraded_exc)
        pass

    try:
        return active_task(tasks)
    except Exception as _degraded_exc:
        _degraded_note("build_phase._active", _degraded_exc)
        return None


def _scope_code_roots(workspace: Path) -> tuple[Path | None, list[Path]]:
    """(active scope's code dir, every scope's code dir) - both may be empty.

    In a unified workspace the product's code lives under each scope's `code_dir`, not
    at the root. Looking only at the root reports "no source tree" for a platform whose
    sub-products are all built, which routes the build to `scaffold` - telling the user
    to create a repo that already exists, on top of code that already exists.
    """
    try:
        import scope_paths as sp

        scopes = sp.list_scopes(workspace)
        if not scopes:
            return None, []
        active = sp.resolve(workspace)
        active_root = None
        if active.scope is not None:
            path = active.scope.code_path(workspace)
            active_root = path if path and path.is_dir() else None
        roots = [p for p in (s.code_path(workspace) for s in scopes) if p and p.is_dir()]
        return active_root, roots
    except Exception as _degraded_exc:  # noqa: BLE001 - a workspace without scopes behaves as before
        _degraded_note("build_phase._scope_code_roots", _degraded_exc)
        return None, []


def _has_source_tree(workspace: Path) -> bool:
    try:
        from source_tree_scan import find_source_root
    except Exception as _degraded_exc:
        _degraded_note("build_phase._has_source_tree", _degraded_exc)
        return False

    active_root, roots = _scope_code_roots(workspace)
    if active_root is not None:
        # A scope is selected: its own tree is the one that decides. Another scope
        # being built says nothing about whether this one has been scaffolded.
        return find_source_root(active_root) is not None
    try:
        if find_source_root(workspace) is not None:
            return True
    except Exception as _degraded_exc:
        _degraded_note("build_phase._has_source_tree", _degraded_exc)
        return False
    # No scope selected and no root tree: if any sub-product is already built, this is
    # not a fresh product. Scaffolding here would be scaffolding over existing work.
    return any(find_source_root(root) is not None for root in roots)


def _release_gate_open(workspace: Path) -> bool:
    path = workspace / "GATES.yml"
    try:
        from loop_write import exists, load

        if not exists(path):
            return False
        text = load(path)
    except OSError:
        return False
    return "G-RELEASE-01" in text and "passed" not in text.split("G-RELEASE-01", 1)[1][:200]


def _evals_needed(workspace: Path) -> str:
    """Why the evals must run before anything else, or "" when they need not.

    Deterministic on purpose. The previous trigger was a line of prose telling the
    agent to run evals "after any change to agent behaviour", which asks the model to
    judge whether behaviour changed - exactly the kind of decision this harness
    computes instead. A recorded run carries a fingerprint of the behaviour surface;
    if that surface has moved, the score no longer describes the current agent.
    """
    try:
        import eval_suite
    except Exception as _degraded_exc:
        _degraded_note("build_phase._evals_needed", _degraded_exc)
        return ""
    if not eval_suite.discover_cases(workspace):
        return ""  # no suite: nothing to be stale about

    change = eval_suite.regressions(workspace)
    if change.get("regressed"):
        return f"{len(change['regressed'])} eval case(s) regressed"
    drift = eval_suite.behaviour_changed(workspace)
    if drift["stale"]:
        return drift["reason"]
    gate = eval_suite.gate_status(workspace)
    if not gate["ok"] and gate.get("score") is None:
        return "eval cases exist but no run has been recorded"
    return ""



# A provider cell holding one of these is still a question. `loop deployment-plan` writes
# TBD; people write the rest. Compared after dropping backticks, emphasis and spaces.
_UNDECIDED_PROVIDER = frozenset({"", "TBD", "N/A", "NA", "-", "NONE", "UNRESOLVED", "UNKNOWN", "?"})
# The value cell exactly as `_deploy_requested` has always read it, then the rest of the row:
# the Source cell in the generated three-column table, every later cell in a wider one.
_PROVIDER_ROW = re.compile(r"^\|\s*Cloud provider\s*\|\s*([^|]+)\|([^\n]*)", re.M)


def _decided_provider(plan_text: str) -> str:
    """The deployment plan's cloud provider, or "" while nobody has decided one.

    Deploying spends money in a real account, so only a recorded choice counts:

    - a placeholder value (TBD, N/A, `?` and the like, or a template never rendered)
      names nothing;
    - a row whose Source says Unresolved is what `loop deployment-plan` writes when it
      found no answer;
    - a row whose Source cites DOUBTS.md is an open question. Once the generator has
      appended its own questions there, a re-run "reuses" the question text ("Which
      cloud provider will we use (AWS, GCP, ...)?") as if it were the answer.
    """
    match = _PROVIDER_ROW.search(plan_text)
    if not match:
        return ""
    provider = match.group(1).strip().strip("`*_ ")
    bare = re.sub(r"[`*_\s]", "", provider).upper()
    if bare in _UNDECIDED_PROVIDER or not re.search(r"\w", bare) or "{{" in provider:
        return ""
    source = match.group(2)
    if re.search(r"(?<![a-z])unresolved(?![a-z])", source, re.I) or "doubts.md" in source.lower():
        return ""
    return provider


def _deploy_requested(workspace: Path) -> str:
    """Why this build should be deploying rather than closing out, or "" when it should not.

    Deployment is the one phase that spends money and touches an account, so it is never
    entered by inference from "the build looks done". It needs a stated target and an
    unfinished environment: a `DEPLOYMENT_PLAN.md` naming a real provider, and at least
    one environment in it with nothing recorded in `plan/CLOUD_INVENTORY.md`.

    A product that has already deployed every environment its plan names falls through to
    converge, which is correct - re-deploying is a request, not a default.
    """
    plan = workspace / "DEPLOYMENT_PLAN.md"
    if not plan.is_file():
        return ""
    try:
        text = plan.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""

    provider = _decided_provider(text)
    if not provider:
        return ""

    try:
        import cloud_inventory

        recorded = {r.env for r in cloud_inventory.parse(workspace) if r.live}
    except Exception:  # noqa: BLE001 - no inventory yet is the normal first deploy
        recorded = set()

    wanted = {env for env in cloud_inventory_environments(text) if env not in recorded}
    if not wanted:
        return ""
    return (
        f"deployment target is {provider} and no resources are recorded for "
        + ", ".join(sorted(wanted))
    )


def cloud_inventory_environments(plan_text: str, default: frozenset[str] = frozenset({"dev"})) -> set[str]:
    """Environments the deployment plan names anywhere in its text, else `default`.

    The build router keeps the dev default - the safe one to start in - because it only
    asks whether anything is left to deploy. `deploy_target` passes an empty default: an
    environment the plan never named must not be offered as a deploy target.
    """
    found = {
        env
        for env in ("dev", "staging", "prod", "production")
        if re.search(rf"(?<![a-z]){env}(?![a-z])", plan_text, re.I)
    }
    found = {"prod" if e == "production" else e for e in found}
    return found or set(default)


# Promotion order. A proposal walks it from the front and never reaches prod by itself.
ENV_ORDER = ("dev", "staging", "prod")
_ENV_ALIASES = {
    "dev": "dev",
    "development": "dev",
    "staging": "staging",
    "stage": "staging",
    "prod": "prod",
    "production": "prod",
}
_ENV_WORD = re.compile(r"(?<![a-z])(development|dev|staging|stage|production|prod)(?![a-z])", re.I)


def _normalize_env(name: str) -> str:
    """dev, staging or prod for any of their spellings; any other name lower-cased as is."""
    key = str(name or "").strip().strip("`*_ ").lower()
    return _ENV_ALIASES.get(key, key)


def _is_prod(env: str) -> bool:
    """Prod by name, hand-written variants such as `prod-eu` included."""
    return bool(re.search(r"(?<![a-z])prod(?:uction)?(?![a-z])", env, re.I))


def _environments_section(plan_text: str) -> str | None:
    """Body of the plan's `## Environments` section (nested headings kept), or None."""
    lines = plan_text.splitlines()
    for index, line in enumerate(lines):
        heading = re.match(r"^(#{1,6})\s+Environments\b", line, re.I)
        if not heading:
            continue
        body: list[str] = []
        for following in lines[index + 1:]:
            nested = re.match(r"^(#{1,6})\s", following)
            if nested and len(nested.group(1)) <= len(heading.group(1)):
                break
            body.append(following)
        return "\n".join(body)
    return None


def _named_environments(plan_text: str) -> list[str]:
    """The environments the deployment plan names, in promotion order.

    Entries of `## Environments` are read by their label - the bullet or sub-heading text
    before a colon or a dash - so "Staging: required before production" names staging,
    not prod. A section without labelled entries (a table, a sentence) is scanned as a
    whole. Only a plan with no such section is scanned end to end: the generated plan's
    CI/CD and checklist boilerplate mention staging and production in every plan, so an
    end-to-end scan cannot tell a plan that names them from one that does not.
    """
    section = _environments_section(plan_text)
    found: set[str] = set()
    for line in (section or "").splitlines():
        entry = re.match(r"^\s*(?:[-*+]|\d+[.)]|#{1,6})\s+(.*)", line)
        if entry:
            label = re.split(r":|\s[-\u2013\u2014]\s", entry.group(1), maxsplit=1)[0]
            found.update(_ENV_ALIASES[word.lower()] for word in _ENV_WORD.findall(label))
    if not found:
        found = cloud_inventory_environments(plan_text if section is None else section, default=frozenset())
    return [env for env in ENV_ORDER if env in found]


def _live_environments(workspace: Path) -> list[str]:
    """Environments with live resources in `plan/CLOUD_INVENTORY.md`, spellings folded."""
    try:
        import cloud_inventory

        resources = cloud_inventory.parse(workspace)
    except Exception as _degraded_exc:  # noqa: BLE001 - parse already tolerates a missing or malformed table
        _degraded_note("build_phase._live_environments", _degraded_exc)
        return []
    return sorted({_normalize_env(r.env) for r in resources if r.live and r.env})


def _proposed_environment(new: list[str], existing: list[str], env_hint: str) -> str | None:
    """The user's environment; else the first new one short of prod; else a live non-prod one."""
    hint = _normalize_env(env_hint)
    if hint:
        return hint
    live = [env for env in ENV_ORDER if env in existing] + [env for env in existing if env not in ENV_ORDER]
    for env in [*new, *live]:
        if not _is_prod(env):
            return env
    return None


def deploy_target(workspace: Path, *, env_hint: str = "") -> dict | None:
    """Where a deploy could go, or None while `DEPLOYMENT_PLAN.md` has no decided provider.

    The "is an environment available" question, as opposed to `_deploy_requested`'s "is
    a deploy due". Returns {provider, named, existing, new, proposed}:

    - named: the environments the plan lists, in promotion order;
    - existing: environments with live resources recorded in `plan/CLOUD_INVENTORY.md`;
    - new: named and not live yet, in promotion order;
    - proposed: `env_hint` (development, stage and production folded to dev, staging and
      prod); else the first new environment short of prod; else the first live non-prod
      one, which makes the deploy an update; else None.

    Prod is proposed only when the hint names it. It is where a wrong guess costs most, so
    it is never reached by elimination - and every deploy still stops for approval.
    """
    plan = workspace / "DEPLOYMENT_PLAN.md"
    if not plan.is_file():
        return None
    try:
        text = plan.read_text(encoding="utf-8", errors="ignore")
    except OSError as _degraded_exc:
        _degraded_note("build_phase.deploy_target", _degraded_exc)
        return None
    provider = _decided_provider(text)
    if not provider:
        return None
    named = _named_environments(text)
    existing = _live_environments(workspace)
    new = [env for env in named if env not in existing]
    return {
        "provider": provider,
        "named": named,
        "existing": existing,
        "new": new,
        "proposed": _proposed_environment(new, existing, env_hint),
    }



def _verification(workspace: Path, task_id: str | None = None) -> dict:
    """Ledger state for the current source. An unreadable ledger reads as unverified."""
    try:
        import verification

        return verification.status(workspace, task=task_id)
    except Exception as exc:  # noqa: BLE001
        return {"verified": False, "reason": f"verification ledger unreadable ({exc.__class__.__name__})"}


def _worker_lines(workspace: Path, task_id: str | None, phase: str) -> list[str]:
    """The isolated-run command for the active task, when `worker.command` is configured.

    One task per fresh context window is what keeps compliance from decaying as a session
    generates more code (arXiv:2605.10039). When the workspace names a headless agent
    command, running the implement phase through `loop worker` is the default, and the
    manifest carries the exact command rather than a description of it.
    """
    if not task_id or phase not in ("implement", "test"):
        return []
    try:
        import json as _json

        import verification

        argv = (verification._dev_config(workspace).get("worker") or {}).get("command")
        if not isinstance(argv, list) or not argv:
            return []
        prompt = f"/develop-product\n\nBuild task {task_id} only, through `loop test` and `loop verify done {task_id}`."
        command = [str(part).replace("{prompt}", prompt) for part in argv]
        repository = verification.code_root(workspace)
        return [
            f"- Isolated run (default - `worker.command` is configured): "
            f"`loop worker enqueue {task_id} --repository \"{repository}\" --command-json '{_json.dumps(command)}'` "
            "then `loop worker dispatch`"
        ]
    except Exception as _degraded_exc:  # noqa: BLE001
        _degraded_note("build_phase._worker_lines", _degraded_exc)
        return []


def _blocking_doubts(workspace: Path) -> list[str]:
    """Blocking doubts that can be answered *this round*, by id.

    `frontier` excludes resolved, deferred and dependency-blocked ones, so a doubt the
    user parked stays parked and the build continues - deferring is the documented way
    to proceed without an answer.
    """
    try:
        import doubts

        return [
            d.id
            for d in doubts.frontier(workspace, scope=doubts.selected_scope(workspace))
        ]
    except Exception as _degraded_exc:  # noqa: BLE001 - a malformed DOUBTS.md must not stop a build
        _degraded_note("build_phase._blocking_doubts", _degraded_exc)
        return []


def compute_build_phase(workspace: Path) -> dict:
    """Return {phase, file, skills, pipeline, reason} for the active workspace."""
    tasks = _tasks(workspace)
    task = _active(workspace, tasks)
    remaining = [t for t in tasks if str(t.get("status", "")).lower() not in DONE]

    verification_state = None
    askable = _blocking_doubts(workspace)
    if askable:
        # Ahead of everything, including evals. Building on an unanswered blocking
        # question means finding out after the code exists, and every one of these
        # already carries a recorded default as its recommended answer - so asking is
        # one round, not an interrogation. Deferred and dependency-blocked doubts are
        # excluded by `frontier`, so this can never stall the loop.
        head = ", ".join(askable[:3])
        return {
            "phase": "clarify",
            "file": PHASE_FILES["clarify"],
            "skills": PHASE_SKILLS["clarify"],
            "pipeline": list(PHASE_FILES),
            "reason": (
                f"{len(askable)} blocking doubt(s) can be answered now ({head}"
                f"{', ...' if len(askable) > 3 else ''}) - ask before building on them"
            ),
            "task": (task or {}).get("id"),
        }

    evals = _evals_needed(workspace)
    if evals and _has_source_tree(workspace):
        # Ahead of implement and release both: building on an unscored change, or on
        # a regression, means finding out later and unpicking more.
        return {
            "phase": "evaluate",
            "file": PHASE_FILES["evaluate"],
            "skills": PHASE_SKILLS["evaluate"],
            "pipeline": list(PHASE_FILES),
            "reason": evals,
            "task": (task or {}).get("id"),
        }

    if not _has_source_tree(workspace):
        phase, reason = "scaffold", "no product source tree yet - scaffold the repo before implementing"
    elif task is None:
        if remaining:
            phase, reason = (
                "implement",
                "no task is unblocked - clear a dependency or a gate before continuing",
            )
        elif _release_gate_open(workspace):
            phase, reason = "release", "all tasks complete and the release gate is still open"
        elif _deploy_requested(workspace):
            phase, reason = "deploy", _deploy_requested(workspace)
        else:
            phase, reason = "converge", "no task outstanding - verify the build matches the spec"
    else:
        phase_hint = str(task.get("phase", "")).lower()
        status = str(task.get("status", "")).lower()
        if "deploy" in phase_hint:
            phase, reason = "deploy", f"{task['id']} is deployment work"
        elif "release" in phase_hint:
            phase, reason = "release", f"{task['id']} is release-phase work"
        elif "test" in phase_hint or "qa" in phase_hint:
            phase, reason = "test", f"{task['id']} is a QA task"
        elif status in ("review", "verifying"):
            verified = verification_state = _verification(workspace, task["id"])
            if verified.get("verified", True):
                phase, reason = "converge", f"{task['id']} is built and awaiting verification"
            else:
                # Converge reviews what was built against the spec. Reviewing code no
                # recorded test run has passed is how "looks done" becomes "done".
                phase, reason = "test", f"{task['id']} is built but not verified - {verified['reason']}"
        else:
            phase, reason = "implement", f"{task['id']} is the active build task"

    return {
        "phase": phase,
        "file": PHASE_FILES[phase],
        "skills": PHASE_SKILLS[phase],
        "pipeline": list(PHASE_FILES),
        "reason": reason,
        "task": task.get("id") if task else None,
        "verification": verification_state,
    }


def render_phase_block(workspace: Path, *, heading: str = "## Build phase") -> str:
    """Markdown block for plan/SESSION_MANIFEST.md."""
    result = compute_build_phase(workspace)
    lines = [
        heading,
        "",
        f"BUILD PHASE: {result['phase']}",
        "",
        f"- Reason: {result['reason']}",
        f"- Load only: `{result['file']}` (progressive disclosure - do not preload all phases)",
        f"- Skills for this phase: {', '.join(f'`{s}`' for s in result['skills'])}",
        "- Everything else in `skills/` stays unread until its phase.",
        f"- Pipeline: {' -> '.join(result['pipeline'])}",
        "- Router: `skills/develop-product/SKILL.md`",
    ]
    if result["task"]:
        from loop_write import in_record
        from task_context import generated_context
        source = ("`plan/BUILD_CONTEXT.md`" if generated_context(workspace) else
                  "the active-task block of the session-start page" if in_record(workspace / "TASKS.yml") else
                  "`TASKS.yml`, `GATES.yml` and `DOUBTS.md`")
        lines.append(f"- Active task: `{result['task']}` - detail in {source}")
    state = result.get("verification") or _verification(workspace, result["task"])
    lines.append(
        f"- Verification: {'green' if state.get('verified') else 'NOT verified'} - {state.get('reason', '')}. "
        "Record runs with `loop test`; mark a task done only with `loop verify done <task>`."
    )
    lines.extend(_worker_lines(workspace, result["task"], result["phase"]))
    return "\n".join(lines)


def main() -> int:
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()

    parser = argparse.ArgumentParser(description="Which development phase applies to this workspace.")
    parser.add_argument("--workspace", default=None)
    args = parser.parse_args()

    result = compute_build_phase(resolve_workspace(args.workspace))
    print(f"BUILD PHASE: {result['phase']}")
    print(f"  reason: {result['reason']}")
    print(f"  file:   {result['file']}")
    print(f"  skills: {', '.join(result['skills'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
