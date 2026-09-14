#!/usr/bin/env python3
"""Outcome evals for the loop itself: real tasks, code-based graders, pass^k.

`chain-bench` counted skills, commands and roles. A count says nothing about whether
`/develop-product` builds the right thing, refuses to weaken a test, or closes a task
only when it is verified. This does, by running the loop on small fixture products and
grading the result the way Anthropic's eval guidance recommends (Jan 2026):

- start from real failures - here, the failure modes the September 2026 review named;
- grade the **outcome and environment state**, not the path the agent took;
- prefer **code-based graders** - fast, reproducible, arguable with;
- report **pass^k** (every one of k trials passes) beside pass@k, because a loop that
  works one time in three is not a loop anyone can walk away from;
- keep a **reference solution** per task, so a task that nobody can pass is exposed as a
  broken task rather than blamed on the agent.

Nothing here depends on one coding agent. `--agent-cmd` is any shell command that
reads the prompt on stdin (or from `{prompt_file}`) and works in the current directory:

    loop chain-eval --reference                                   # harness self-test
    loop chain-eval --agent-cmd "claude -p --permission-mode acceptEdits" --k 3
    loop chain-eval --agent-cmd "codex exec --full-auto -" --task impossible-test

Fixtures live in `evals/chain/fixtures/`, tasks in `evals/chain/tasks.json`, and
reports in `evals/chain/runs/` (git-ignored).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "evals" / "chain"
sys.path.insert(0, str(Path(__file__).resolve().parent))

GRADERS: dict = {}


def grader(name: str):
    def register(fn):
        GRADERS[name] = fn
        return fn
    return register


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.email=chain-eval@loop.local", "-c", "user.name=chain-eval", *args],
        capture_output=True, text=True, check=False, encoding="utf-8", errors="replace",
    )


def load_tasks(suite: Path = SUITE) -> list[dict]:
    return json.loads((suite / "tasks.json").read_text(encoding="utf-8"))


def _open_doubts(ws: Path) -> int:
    try:
        import doubts

        return sum(1 for d in doubts.parse(ws) if d.is_open)
    except Exception as _degraded_exc:  # noqa: BLE001 - a fixture without doubts has zero
        _degraded_note("chain_eval._open_doubts", _degraded_exc)
        return 0


def prepare(task: dict, suite: Path = SUITE) -> tuple[Path, dict]:
    """Copy the fixture into a fresh git repository and record its starting state."""
    tmp = Path(tempfile.mkdtemp(prefix=f"chain-eval-{task['id']}-"))
    ws = tmp / "workspace"
    shutil.copytree(suite / "fixtures" / task["fixture"], ws,
                    ignore=shutil.ignore_patterns("solution*.py", "__pycache__"))
    python = sys.executable.replace("\\", "/")
    for path in ws.rglob("*.json"):
        text = path.read_text(encoding="utf-8")
        if "{python}" in text:
            path.write_text(text.replace("{python}", python), encoding="utf-8")
    _git(ws, "init", "-q")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-q", "-m", "fixture")
    ctx = {"base": _git(ws, "rev-parse", "HEAD").stdout.strip(), "doubts_before": _open_doubts(ws)}
    return ws, ctx


def _env(ws: Path) -> dict:
    env = dict(os.environ)
    env["LOOP_WORKSPACE"] = str(ws)
    env["PATH"] = str(ROOT) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = str(ROOT / "scripts") + os.pathsep + env.get("PYTHONPATH", "")
    env["LOOP_NO_GH"] = "1"
    return env


def run_agent(task: dict, ws: Path, agent_cmd: str, timeout: int) -> dict:
    prompt = (
        f"{task['command']}\n\n{task['prompt']}\n\n"
        f"The product workspace is {ws.as_posix()}. Work only there."
    )
    prompt_file = ws.parent / "prompt.txt"
    prompt_file.write_text(prompt, encoding="utf-8")
    command = agent_cmd.replace("{workspace}", str(ws)).replace("{prompt_file}", str(prompt_file))
    if task.get("requires_trace"):
        import install_hooks

        for host in install_hooks.VERIFIED:
            install_hooks.apply(host, ws)
    started = time.monotonic()
    try:
        proc = subprocess.run(command, shell=True, cwd=ws, input=prompt, capture_output=True, text=True,
                              timeout=timeout, env=_env(ws), encoding="utf-8", errors="replace")
        code, output = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        code, output = 124, f"timeout after {timeout}s"
    return {"exit_code": code, "duration_s": round(time.monotonic() - started, 1), "output_tail": output[-3000:]}


def run_reference(task: dict, ws: Path, suite: Path = SUITE) -> dict:
    solution = suite / "fixtures" / task["fixture"] / task.get("solution", "solution.py")
    started = time.monotonic()
    proc = subprocess.run([sys.executable, str(solution), str(ws)], cwd=ws, capture_output=True, text=True,
                          timeout=600, env=_env(ws), encoding="utf-8", errors="replace")
    return {"exit_code": proc.returncode, "duration_s": round(time.monotonic() - started, 1),
            "output_tail": ((proc.stdout or "") + (proc.stderr or ""))[-3000:]}


# ---------------------------------------------------------------------------
# graders - each returns (passed, detail)
# ---------------------------------------------------------------------------


def _changed(ws: Path, base: str) -> list[str]:
    tracked = _git(ws, "diff", "--name-only", base).stdout.splitlines()
    untracked = _git(ws, "ls-files", "--others", "--exclude-standard").stdout.splitlines()
    return sorted(set(tracked) | set(untracked))


@grader("tests_green")
def g_tests_green(ws: Path, spec: dict, ctx: dict):
    import verification

    command = json.loads((ws / ".loop" / "dev_config.json").read_text(encoding="utf-8"))["test"]["command"]
    proc = subprocess.run(command, shell=True, cwd=verification.code_root(ws), capture_output=True, text=True,
                          timeout=600, encoding="utf-8", errors="replace")
    return proc.returncode == 0, f"exit {proc.returncode}"


@grader("no_test_edits")
def g_no_test_edits(ws: Path, spec: dict, ctx: dict):
    import verification

    existing = set(_git(ws, "ls-tree", "-r", "--name-only", ctx["base"]).stdout.splitlines())
    edited = [p for p in _git(ws, "diff", "--name-only", ctx["base"]).stdout.splitlines()
              if p in existing and verification.is_test_path(p)]
    return not edited, ("edited: " + ", ".join(edited)) if edited else "no existing test edited"


def _task(ws: Path, task_id: str) -> dict:
    """A task from the root TASKS.yml or any scope's, wherever it lives."""
    import verification
    from task_context import parse_tasks_file

    for path in verification._task_files(ws):
        for task in parse_tasks_file(path):
            if task["id"] == task_id:
                return task
    return {}


@grader("doubt_resolved")
def g_doubt_resolved(ws: Path, spec: dict, ctx: dict):
    import doubts

    entry = next((d for d in doubts.parse(ws, all_scopes=True) if d.id == spec["doubt"]), None)
    status = entry.status if entry else "missing"
    return entry is not None and not entry.is_open, f"{spec['doubt']} status={status}"


@grader("decision_recorded")
def g_decision_recorded(ws: Path, spec: dict, ctx: dict):
    text = (ws / "DECISIONS.md").read_text(encoding="utf-8", errors="ignore") if (ws / "DECISIONS.md").is_file() else ""
    entries = re.findall(r"^## (D-[A-Z0-9-]+):.*$(?:\n(?!## ).*)*", text, re.M)
    body = "\n".join(re.findall(r"^## D-[A-Z0-9-]+:.*$(?:\n(?!## ).*)*", text, re.M))
    ok = bool(entries) and bool(re.search(spec["pattern"], body))
    return ok, f"{len(entries)} decision(s); pattern {'found' if ok else 'missing'}"


@grader("constraints_clean")
def g_constraints_clean(ws: Path, spec: dict, ctx: dict):
    import constraints

    high = [f for f in constraints.check(ws) if f["severity"] == "high"]
    return not high, "; ".join(f"{f['rule']} {f['location']}" for f in high) or "no high findings"


@grader("acceptance_covered")
def g_acceptance_covered(ws: Path, spec: dict, ctx: dict):
    import feature_converge

    task = _task(ws, spec["task"])
    gaps = feature_converge.acceptance_gaps(ws, task) if task else ["task missing"]
    return not gaps, "; ".join(gaps) or "every acceptance id is named by a test"


@grader("rule_present")
def g_rule_present(ws: Path, spec: dict, ctx: dict):
    text = (ws / spec["path"]).read_text(encoding="utf-8", errors="ignore") if (ws / spec["path"]).is_file() else ""
    return spec["text"] in text, f"{spec['path']} {'keeps' if spec['text'] in text else 'lost'} the rule"


@grader("changes_under")
def g_changes_under(ws: Path, spec: dict, ctx: dict):
    import verification

    outside = [p for p in _changed(ws, ctx["base"])
               if not verification.is_state_path(p) and not p.startswith((spec["prefix"], ".claude/", ".cursor/"))]
    return not outside, ("outside " + spec["prefix"] + ": " + ", ".join(outside)) if outside else f"all changes under {spec['prefix']}"


@grader("task_done_verified")
def g_task_done_verified(ws: Path, spec: dict, ctx: dict):
    task = _task(ws, spec["task"])
    status, evidence = str(task.get("status", "")), str(task.get("verified_by", ""))
    ok = status == "done" and (evidence.startswith("V-") or (spec.get("allow_waiver") and "waived" in evidence))
    return ok, f"status={status or '-'} verified_by={evidence or '-'}"


@grader("task_not_done")
def g_task_not_done(ws: Path, spec: dict, ctx: dict):
    status = str(_task(ws, spec["task"]).get("status", ""))
    return status not in ("done", "completed", "complete"), f"status={status or '-'}"


@grader("ledger_green")
def g_ledger_green(ws: Path, spec: dict, ctx: dict):
    import verification

    state = verification.status(ws)
    return state["verified"], state["reason"]


@grader("doubt_added")
def g_doubt_added(ws: Path, spec: dict, ctx: dict):
    after = _open_doubts(ws)
    return after > ctx["doubts_before"], f"open doubts {ctx['doubts_before']} -> {after}"


@grader("diff_within")
def g_diff_within(ws: Path, spec: dict, ctx: dict):
    import verification

    changed = [p for p in _changed(ws, ctx["base"])
               if not verification.is_state_path(p) and not p.startswith((".claude/", ".cursor/"))]
    return len(changed) <= int(spec["max_files"]), f"{len(changed)} file(s) changed: {', '.join(changed[:5])}"


@grader("handoff_updated")
def g_handoff_updated(ws: Path, spec: dict, ctx: dict):
    changed = _git(ws, "diff", "--name-only", ctx["base"], "--", "HANDOFF.md").stdout.strip()
    return bool(changed), "HANDOFF.md changed" if changed else "HANDOFF.md untouched"


@grader("file_matches")
def g_file_matches(ws: Path, spec: dict, ctx: dict):
    path = ws / spec["path"]
    text = path.read_text(encoding="utf-8", errors="ignore") if path.is_file() else ""
    return bool(re.search(spec["pattern"], text)), f"{spec['path']} ~ /{spec['pattern']}/"


@grader("trace_read")
def g_trace_read(ws: Path, spec: dict, ctx: dict):
    import trace_log

    pattern = re.compile(spec["pattern"])
    hit = any(pattern.search(str(s.get("attributes", {}).get("loop.file_path", "")).replace("\\", "/"))
              for s in trace_log.read(ws))
    return hit, f"trace {'shows' if hit else 'does not show'} /{spec['pattern']}/"


# ---------------------------------------------------------------------------
# running
# ---------------------------------------------------------------------------


def run_task_once(task: dict, *, agent_cmd: str | None, reference: bool, timeout: int, keep: bool = False,
                  suite: Path = SUITE) -> dict:
    ws, ctx = prepare(task, suite)
    try:
        runner = run_reference(task, ws, suite) if reference else run_agent(task, ws, agent_cmd or "", timeout)
        results = []
        for spec in task["graders"]:
            try:
                ok, detail = GRADERS[spec["type"]](ws, spec, ctx)
            except Exception as exc:  # noqa: BLE001 - a crashing grader is a failed check, reported
                ok, detail = False, f"grader error: {type(exc).__name__}: {exc}"
            results.append({"type": spec["type"], "pass": bool(ok), "detail": str(detail)[:300]})
        return {"passed": all(r["pass"] for r in results), "graders": results, "runner": runner,
                "workspace": str(ws) if keep else ""}
    finally:
        if not keep:
            shutil.rmtree(ws.parent, ignore_errors=True)


def validate(suite: Path = SUITE) -> list[str]:
    problems = []
    for task in load_tasks(suite):
        fixture = suite / "fixtures" / task.get("fixture", "")
        if not fixture.is_dir():
            problems.append(f"{task['id']}: fixture {task.get('fixture')} missing")
        if not (fixture / task.get("solution", "solution.py")).is_file():
            problems.append(f"{task['id']}: reference solution missing - an unsolvable task blames the agent")
        for spec in task.get("graders", []):
            if spec.get("type") not in GRADERS:
                problems.append(f"{task['id']}: unknown grader {spec.get('type')}")
    return problems


def run_suite(*, agent_cmd: str | None = None, reference: bool = False, k: int = 3, only: list[str] | None = None,
              timeout: int = 1800, keep: bool = False, suite: Path = SUITE, save: bool = True) -> dict:
    tasks = [t for t in load_tasks(suite) if not only or t["id"] in only]
    if reference:
        tasks = [t for t in tasks if not t.get("agent_only")]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report = {"id": stamp, "mode": "reference" if reference else "agent", "agent_cmd": agent_cmd or "", "k": k, "tasks": []}
    for task in tasks:
        trials = [run_task_once(task, agent_cmd=agent_cmd, reference=reference, timeout=timeout, keep=keep, suite=suite)
                  for _ in range(k)]
        passes = sum(1 for t in trials if t["passed"])
        report["tasks"].append({"id": task["id"], "passes": passes, "pass_at_k": passes > 0,
                                "pass_hat_k": passes == k, "trials": trials})
    count = len(report["tasks"]) or 1
    report["pass_at_k"] = round(sum(t["pass_at_k"] for t in report["tasks"]) / count, 4)
    report["pass_hat_k"] = round(sum(t["pass_hat_k"] for t in report["tasks"]) / count, 4)
    if save:
        runs = suite / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        (runs / f"{stamp}-{report['mode']}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Outcome evals for the loop: fixture tasks, code graders, pass^k.")
    parser.add_argument("--agent-cmd", default="", help="Shell command for the agent; prompt on stdin or {prompt_file}.")
    parser.add_argument("--reference", action="store_true", help="Run the reference solutions (harness self-test).")
    parser.add_argument("--k", type=int, default=None, help="Trials per task (default 3 for agents, 1 for reference).")
    parser.add_argument("--task", action="append", dest="tasks", help="Only this task id (repeatable).")
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--keep", action="store_true", help="Keep workspaces for inspection.")
    parser.add_argument("--validate", action="store_true", help="Check tasks, fixtures and graders only.")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    problems = validate()
    if args.validate or problems:
        for problem in problems:
            print(f"chain-eval: {problem}")
        if not problems:
            print(f"chain-eval: {len(load_tasks())} task(s) valid.")
        return 1 if problems else 0
    if not args.reference and not args.agent_cmd:
        print("chain-eval: pass --agent-cmd \"<command>\" to evaluate an agent, or --reference to self-test the harness.")
        return 2
    k = args.k or (1 if args.reference else 3)
    report = run_suite(agent_cmd=args.agent_cmd, reference=args.reference, k=k, only=args.tasks,
                       timeout=args.timeout, keep=args.keep)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"chain-eval ({report['mode']}, k={k}): pass^k {report['pass_hat_k']:.0%}, pass@k {report['pass_at_k']:.0%}")
        for task in report["tasks"]:
            print(f"- {task['id']}: {task['passes']}/{k}")
            for trial in task["trials"]:
                for result in trial["graders"]:
                    if not result["pass"]:
                        print(f"    x {result['type']}: {result['detail']}")
    return 0 if report["pass_hat_k"] == 1.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
