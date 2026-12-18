#!/usr/bin/env python3
"""The verification ledger: what was actually run, against which source, with what result.

Before this, "tests pass" was something an agent said. `loop test` returned an exit
code and stored nothing, and a task moved to done when the agent edited its status.
Two measurements say that is the wrong place for the fact to live:

- In a production agent runtime with thousands of unit tests, ~70% of silent failures
  were found by a human, and the most dangerous class was the model turning an error
  into a fluent success narrative (arXiv:2606.14589).
- Every model saturated the visible tests while the gap to held-out tests grew 27
  points per tenfold increase in code size (arXiv:2605.21384).

So a run is recorded with a fingerprint of the source it ran against, and a task is
only marked done through `loop verify done`, which requires a green run for the
*current* source - or a written reason it could not run (`AGENTS.md` #10). Nothing
here depends on a particular coding agent: the ledger is a file, the gate is a
command, and the build router reads both.

Records live in `<workspace>/.loop/verification.jsonl`, one JSON object per line.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

LEDGER = ".loop/verification.jsonl"
MAX_RECORDS = 500

# State the loop itself writes. Touching these must not invalidate a green run, or
# every handoff update would demand a re-test.
STATE_DIRS = {".loop", ".loop-engineer", "plan", "memories", ".ai", "benchmarks", ".git"}
STATE_FILES = {
    "TASKS.yml", "TASKS_ARCHIVE.yml", "GATES.yml", "DOUBTS.md", "HANDOFF.md", "DECISIONS.md", "EVIDENCE_LOG.md",
    "CURRENT_STATE.md", "CONTEXT.md", "DEPLOYMENT_PLAN.md", "STATUS.md", "state.db",
    # Root reports of release-check, doctor and sync: running a check must not invalidate the green run.
    "RELEASE_CHECK.md", "DOCTOR.md", "SYNC_REPORT.md",
}
SKIP_DIRS = {"node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", ".pytest_cache", "target"}

TEST_DIR_NAMES = {"tests", "test", "__tests__", "spec", "specs", "e2e"}
TEST_NAME = re.compile(
    r"(^test_.+\.py$)|(_test\.[a-z]+$)|(\.test\.[a-z]+$)|(\.spec\.[a-z]+$)|(Test\.(java|kt|cs)$)|(_spec\.rb$)"
)


class VerificationError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ledger(workspace: Path) -> Path:
    return workspace / LEDGER


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False,
                          encoding="utf-8", errors="replace")


DEV_CONFIG = ".loop/dev_config.json"


def config_home(workspace: Path) -> Path:
    """The workspace whose .loop/dev_config.json applies to `workspace`.

    Inside an unattended run's worktree it is the main workspace the runner named in LOOP_RUN_HOME: the
    commands a run tests, lints and formats with are the project's, and a copy in the worktree (the agent's
    to edit) changes nothing. In a worktree a run left behind, with no config of its own, it is the main
    workspace too, so a person carrying the run on by hand can still `loop test`. Anywhere else, itself.
    """
    here = Path(workspace)
    try:
        import scheduled_run

        home = scheduled_run.home_workspace(here)
        if home != here.resolve() or (here / DEV_CONFIG).is_file():
            return home
        kept = scheduled_run.run_home(here)
        return kept if kept is not None and (kept / DEV_CONFIG).is_file() else here
    except Exception as _degraded_exc:  # noqa: BLE001 - the workspace's own config, as before runs existed
        _degraded_note("verification.config_home", _degraded_exc)
        return here


def _dev_config(workspace: Path, home: Path | None = None) -> dict:
    """The dev config that applies to `workspace`: config_home's, or `home`'s when given."""
    path = (config_home(workspace) if home is None else Path(home)) / DEV_CONFIG
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _cwd(configured: str, workspace: Path, home: Path) -> Path:
    """`test.cwd` from `home`'s config, placed in `workspace`: relative to it, or, for an absolute path inside
    the main workspace, the same folder inside the worktree."""
    path = Path(configured)
    if path.is_absolute() and home.resolve() != workspace.resolve():
        try:
            path = workspace / path.resolve().relative_to(home.resolve())
        except ValueError:
            pass
    return (path if path.is_absolute() else (workspace / path)).resolve()


def code_root(workspace: Path, home: Path | None = None) -> Path:
    """Where the product's code lives: `test.cwd`, else the active scope's code dir, else the workspace.

    `home` is the workspace whose dev config applies (config_home when not given)."""
    home = config_home(workspace) if home is None else Path(home)
    configured = (_dev_config(workspace, home).get("test") or {}).get("cwd")
    if configured:
        return _cwd(str(configured), workspace, home)
    try:
        import scope_paths as sp

        active = sp.resolve(workspace)
        if active.scope is not None:
            path = active.scope.code_path(workspace)
            if path and path.is_dir():
                return path
    except Exception as _degraded_exc:  # noqa: BLE001 - a workspace without scopes uses the workspace
        _degraded_note("verification.code_root", _degraded_exc)
        pass
    return workspace.resolve()


def is_state_path(rel: str) -> bool:
    parts = Path(rel).parts
    if not parts:
        return True
    return parts[0] in STATE_DIRS or Path(rel).name in STATE_FILES


def is_test_path(rel: str) -> bool:
    path = Path(rel)
    return bool(TEST_NAME.search(path.name)) or any(part in TEST_DIR_NAMES for part in path.parts[:-1])


# ---------------------------------------------------------------------------
# fingerprint
# ---------------------------------------------------------------------------


def _git_top(root: Path) -> Path | None:
    if not root.exists():
        return None
    result = _git(root, "rev-parse", "--show-toplevel")
    if result.returncode != 0 or not result.stdout.strip():
        return None
    return Path(result.stdout.strip()).resolve()


def _status_paths(top: Path) -> tuple[set[str], set[str]]:
    """(changed-or-untracked paths, deleted paths), repo-relative, from porcelain -z."""
    result = _git(top, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    changed: set[str] = set()
    deleted: set[str] = set()
    if result.returncode != 0:
        return changed, deleted
    items = result.stdout.split("\0")
    i = 0
    while i < len(items):
        entry = items[i]
        i += 1
        if len(entry) < 4:
            continue
        code, rel = entry[:2], entry[3:]
        if code[0] in "RC":
            i += 1  # the original path follows a rename or copy
        if "D" in code:
            deleted.add(rel)
        else:
            changed.add(rel)
    return changed, deleted


def _scoped(rel: str, top: Path, root: Path) -> bool:
    """Whether a repo-relative path sits under the code root (the root may be a subfolder)."""
    try:
        (top / rel).resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def changed_files(workspace: Path, home: Path | None = None) -> list[str]:
    """Source files changed against HEAD (tracked or untracked), state files excluded."""
    root = code_root(workspace, home)
    top = _git_top(root)
    if top is None:
        return []
    changed, deleted = _status_paths(top)
    return sorted(p for p in changed | deleted if not is_state_path(p) and _scoped(p, top, root))


def source_fingerprint(workspace: Path, home: Path | None = None) -> str:
    """Hash of the source tree's content, stable across commits of the same content.

    Git repos: HEAD's blob ids overlaid with `git hash-object` of changed files, so a
    commit of exactly the tested content keeps the fingerprint. Elsewhere: path, size
    and mtime of every non-state file. `home` as for code_root.
    """
    root = code_root(workspace, home)
    top = _git_top(root)
    digest = hashlib.sha256()
    if top is not None:
        blobs: dict[str, str] = {}
        tree = _git(top, "ls-tree", "-r", "HEAD")
        if tree.returncode == 0:
            for line in tree.stdout.splitlines():
                meta, _, rel = line.partition("\t")
                parts = meta.split()
                if len(parts) == 3 and parts[1] == "blob":
                    blobs[rel] = parts[2]
        changed, deleted = _status_paths(top)
        for rel in deleted:
            blobs.pop(rel, None)
        present = sorted(rel for rel in changed if (top / rel).is_file())
        if present:
            hashed = subprocess.run(
                ["git", "-C", str(top), "hash-object", "--stdin-paths"],
                input="\n".join(present) + "\n", capture_output=True, text=True, check=False,
                encoding="utf-8", errors="replace",
            )
            for rel, sha in zip(present, hashed.stdout.split()):
                blobs[rel] = sha
        for rel in sorted(blobs):
            if not is_state_path(rel) and _scoped(rel, top, root):
                digest.update(f"{rel}\t{blobs[rel]}\n".encode("utf-8"))
        return digest.hexdigest()[:20]

    count = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if is_state_path(rel) or any(part in SKIP_DIRS for part in path.parts):
            continue
        stat = path.stat()
        digest.update(f"{rel}\t{stat.st_size}\t{stat.st_mtime_ns}\n".encode("utf-8"))
        count += 1
        if count > 20_000:
            break
    return digest.hexdigest()[:20]


# ---------------------------------------------------------------------------
# ledger
# ---------------------------------------------------------------------------


def records(workspace: Path) -> list[dict]:
    path = _ledger(workspace)
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def _run_tag(workspace: Path) -> dict:
    """{"run_id": ...} for a row written while nobody is watching, so a run's evidence can be told apart.

    Set last, after any caller's extra: the run context is the runner's, never the writer's.
    Attended rows carry nothing new.
    """
    import unattended

    return {"run_id": unattended.run_id(workspace)} if unattended.is_unattended(workspace) else {}


def record(
    workspace: Path,
    *,
    kind: str,
    command: str,
    exit_code: int,
    duration_s: float = 0.0,
    task: str | None = None,
    output_tail: str = "",
    fingerprint: str | None = None,
    extra: dict | None = None,
) -> dict:
    rows = records(workspace)
    stamp = _now()
    entry = {
        "id": f"V-{len(rows) + 1:04d}-{hashlib.sha256((stamp + command).encode('utf-8')).hexdigest()[:6]}",
        "recorded_at": stamp,
        "kind": kind,
        "task": task,
        "command": command,
        "exit_code": int(exit_code),
        "passed": int(exit_code) == 0,
        "duration_s": round(float(duration_s), 2),
        "fingerprint": fingerprint or source_fingerprint(workspace),
        "output_tail": output_tail[-1500:],
    }
    if extra:
        entry.update(extra)
    entry.update(_run_tag(workspace))
    path = _ledger(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows.append(entry)
    rows = rows[-MAX_RECORDS:]
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")
    try:
        import trace_log

        trace_log.span(workspace, "loop.verify", {"loop.kind": kind, "loop.passed": entry["passed"], "loop.task": task or ""})
    except Exception as _degraded_exc:  # noqa: BLE001 - tracing never blocks a record
        _degraded_note("verification.record", _degraded_exc)
        pass
    return entry


def latest(workspace: Path, *, kind: str = "test", task: str | None = None) -> dict | None:
    for row in reversed(records(workspace)):
        if row.get("kind") != kind:
            continue
        if task and row.get("task") not in (task, None):
            continue
        return row
    return None


def status(workspace: Path, *, task: str | None = None) -> dict:
    """Whether the current source has a green test run."""
    current = source_fingerprint(workspace)
    row = latest(workspace, kind="test", task=task)
    if row is None:
        return {"verified": False, "reason": "no test run recorded - run `loop test`", "record": None, "fingerprint": current}
    if not row.get("passed"):
        return {"verified": False, "reason": f"last test run {row['id']} failed (exit {row['exit_code']})", "record": row, "fingerprint": current}
    if row.get("fingerprint") != current:
        return {"verified": False, "reason": f"source changed since green run {row['id']} - run `loop test` again", "record": row, "fingerprint": current}
    return {"verified": True, "reason": f"green run {row['id']} matches the current source", "record": row, "fingerprint": current}


# ---------------------------------------------------------------------------
# running tests
# ---------------------------------------------------------------------------


def run_tests(workspace: Path, *, task: str | None = None, coverage: bool = False,
              files: list[str] | None = None, timeout: int = 1800, echo: bool = True, full: bool = False) -> dict:
    """Run the configured test command in the code root and record the result. The command comes from
    config_home's dev config: inside a run's worktree, the main workspace's."""
    config = _dev_config(workspace).get("test") or {}
    if files and config.get("impacted_command"):
        command = config["impacted_command"].replace("{files}", " ".join(f'"{f}"' for f in files))
    else:
        command = config.get("coverage_command" if coverage else "command")
    if not command:
        raise VerificationError(
            "No test command configured. Add <workspace>/.loop/dev_config.json -> "
            '{"test": {"command": "pytest -q"}} (optional "cwd" and "impacted_command" with {files}).'
        )
    root = code_root(workspace)
    task = task or _active_task_id(workspace)
    started = time.monotonic()
    from runtime_storage import scratch_env

    code, output = 1, ""
    try:
        with scratch_env(workspace) as scratch:
            try:
                proc = subprocess.run(command, shell=True, cwd=root, capture_output=True, text=True,
                                      timeout=timeout, encoding="utf-8", errors="replace", env={**os.environ, **scratch})
                code, output = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
            except subprocess.TimeoutExpired as exc:
                code, output = 124, f"timeout after {timeout}s\n{exc.stdout or ''}"
    except OSError as exc:
        code = code or 1
        output += f"\nTest execution or scratch directory failed: {exc}\n"
    if echo:
        from output_summary import summarize

        sys.stdout.write(output if full else summarize(output, passed=code == 0))
    return record(workspace, kind="test", command=command, exit_code=code,
                  duration_s=time.monotonic() - started, task=task, output_tail=output)


def _active_task_id(workspace: Path) -> str | None:
    try:
        from task_context import active_task, parse_tasks

        task = active_task(parse_tasks(workspace))
        return task["id"] if task else None
    except Exception as _degraded_exc:  # noqa: BLE001
        _degraded_note("verification._active_task_id", _degraded_exc)
        return None


# ---------------------------------------------------------------------------
# marking a task done
# ---------------------------------------------------------------------------


def _task_files(workspace: Path) -> list[Path]:
    return [p for p in [workspace / "TASKS.yml", *sorted(workspace.glob("plan/products/*/TASKS.yml"))] if p.is_file()]


TASK_HEAD = re.compile(r"^(?P<indent>\s*)-\s+id:\s*(?P<id>\S+)\s*$")


def set_task_fields(path: Path, task_id: str, fields: dict[str, str]) -> bool:
    """Set scalar fields on one task block in a TASKS.yml, preserving everything else."""
    import loop_write

    with loop_write.locked(path):
        if loop_write.in_record(path):
            return loop_write.set_fields(path, task_id, fields)
        return _set_task_fields(path, task_id, fields)


def _set_task_fields(path: Path, task_id: str, fields: dict[str, str]) -> bool:
    from loop_write import load, save

    lines = load(path).splitlines(keepends=True)
    start = None
    base = 0
    for i, line in enumerate(lines):
        head = TASK_HEAD.match(line)
        if head and head.group("id").strip("\"'") == task_id:
            start = i
            base = len(head.group("indent"))
            break
    if start is None:
        return False
    end = len(lines)
    for j in range(start + 1, len(lines)):
        stripped = lines[j].strip()
        if not stripped:
            continue
        indent = len(lines[j]) - len(lines[j].lstrip())
        if TASK_HEAD.match(lines[j]) or indent <= base:
            end = j
            break
    field_indent = " " * (base + 2)
    block = lines[start:end]
    for key, value in fields.items():
        pattern = re.compile(rf"^\s+{re.escape(key)}:")
        for k, line in enumerate(block):
            if pattern.match(line):
                block[k] = f"{field_indent}{key}: {value}\n"
                break
        else:
            insert_at = len(block)
            while insert_at > 1 and not block[insert_at - 1].strip():
                insert_at -= 1
            if not block[insert_at - 1].endswith("\n"):
                block[insert_at - 1] += "\n"
            block.insert(insert_at, f"{field_indent}{key}: {value}\n")
    lines[start:end] = block
    save(path, "".join(lines))
    return True


def red_run(workspace: Path, fingerprint: str | None = None) -> dict | None:
    """The newest test run for this source, when it failed; None when it passed or none ran.

    A waiver says why tests could not run. Tests that ran and failed are not that, so a
    waiver over this run needs an explicit override in the user's words.
    """
    current = fingerprint or source_fingerprint(workspace)
    for row in reversed(records(workspace)):
        if row.get("kind") == "test" and row.get("fingerprint") == current:
            return None if row.get("passed") else row
    return None


def mark_done(workspace: Path, task_id: str, *, waiver: str = "", override_red: str = "") -> dict:
    """Set a task done, citing the green run - or a written reason no run was possible.

    A waiver is refused while the newest run for this source failed, unless
    override_red gives the user's reason to accept the red run; the ledger keeps both.
    """
    from runtime_storage import storage_check

    storage = storage_check(workspace)
    if storage:
        raise VerificationError(storage)
    state = status(workspace, task=task_id)
    if state["verified"]:
        import worktrees

        apart = worktrees.elsewhere(workspace, task_id, code_root(workspace))
        if apart:
            # The green run is for a checkout that lacks this task's work: it proves nothing about the task.
            state = {**state, "verified": False,
                     "reason": f"its work was done apart from the checkout the tests run on, and {apart}: `loop test` "
                               "ran without that work. Merge it there and run `loop test` again"}
    if not state["verified"] and not waiver.strip():
        raise VerificationError(
            f"{task_id} cannot be marked done: {state['reason']}. "
            "Fix and re-run, or pass --waiver \"<why the tests could not run>\"."
        )
    if override_red.strip() and (state["verified"] or not waiver.strip()):
        raise VerificationError("--override-red goes with --waiver, over a failed run for this source")
    red = None if state["verified"] else red_run(workspace, state["fingerprint"])
    if red is not None and not override_red.strip():
        raise VerificationError(
            f"{task_id} cannot be waived: the newest run for this source ({red['id']}) failed. Fix it and re-run, "
            "or, if the user accepts the red run, add --override-red \"<their reason>\"."
        )
    if state["verified"]:
        evidence = state["record"]["id"]
    else:
        reason = waiver.strip().replace('"', "'")
        evidence = f'"waived - {reason}"'
        extra = None
        if red is not None:
            override = override_red.strip().replace('"', "'")
            evidence = f'"waived over red run {red["id"]} - {reason}; override: {override}"'
            extra = {"override_red": override, "red_run": red["id"]}
        record(workspace, kind="waiver", command="loop verify done --waiver", exit_code=0,
               task=task_id, output_tail=reason, fingerprint=state["fingerprint"], extra=extra)
    import loop_write

    today = datetime.now().date().isoformat()
    proof = (f"{today} | {state['record']['id']} | {' '.join(str(state['record'].get('command') or '').split())[:120]} "
             f"passed | source {state['fingerprint'][:8]}" if state["verified"] else f"{today} | {evidence.strip(chr(34))}")
    for path in _task_files(workspace):
        with loop_write.locked(path):
            if not loop_write.in_record(path):
                if set_task_fields(path, task_id, {"status": "done", "verified_by": evidence}):
                    return {"task": task_id, "file": str(path), "verified_by": evidence, "verified": state["verified"]}
                continue
            # What proved it goes on the task first: `status: done` is the last thing written.
            if loop_write.add_item(path, task_id, "proof", proof):
                set_task_fields(path, task_id, {"status": "done", "verified_by": evidence, "completed_on": today})
                return {"task": task_id, "file": str(path), "verified_by": evidence, "verified": state["verified"]}
            if any(row["id"] == task_id for row in loop_write.rows(path, archived=True)):
                raise VerificationError(f"{task_id} is already done: it is in {loop_write.archive(path).name}")
    raise VerificationError(f"{task_id} not found in TASKS.yml")


# ---------------------------------------------------------------------------
# impacted tests
# ---------------------------------------------------------------------------


def _all_tests(root: Path) -> tuple[Path, list[str]]:
    top = _git_top(root)
    if top is not None:
        listed = _git(top, "ls-files", "--cached", "--others", "--exclude-standard")
        rels = listed.stdout.splitlines() if listed.returncode == 0 else []
        return top, [r for r in rels if is_test_path(r) and _scoped(r, top, root)]
    rels = []
    for path in root.rglob("*"):
        if path.is_file() and not any(part in SKIP_DIRS for part in path.parts):
            rel = path.relative_to(root).as_posix()
            if is_test_path(rel):
                rels.append(rel)
        if len(rels) >= 5000:
            break
    return root, rels


def _stem(rel: str) -> str:
    name = Path(rel).name
    for suffix in (".test", ".spec", "_test", "_spec", "Test"):
        name = re.sub(rf"{re.escape(suffix)}(\.[A-Za-z]+)$", r"\1", name)
    name = re.sub(r"^test_", "", name)
    return Path(name).stem


def impacted_tests(workspace: Path, files: list[str] | None = None) -> list[str]:
    """Tests that exercise the changed files: by name, or by referencing the module.

    Static and language-agnostic on purpose. Handing an agent the tests that cover
    its change cut regressions 6.08% -> 1.82% (TDAD, arXiv:2603.17973); a generic
    "write tests first" instruction without that context raised them to 9.94%.
    """
    root = code_root(workspace)
    base, tests = _all_tests(root)
    files = files if files is not None else changed_files(workspace)
    selected: set[str] = {f for f in files if is_test_path(f)}
    stems = {_stem(f) for f in files if not is_test_path(f) and len(_stem(f)) >= 3}
    if not stems:
        return sorted(selected)
    word = re.compile(r"\b(" + "|".join(re.escape(s) for s in sorted(stems)) + r")\b")
    for rel in tests:
        if _stem(rel) in stems:
            selected.add(rel)
            continue
        path = base / rel
        try:
            if path.stat().st_size > 200_000:
                continue
            if word.search(path.read_text(encoding="utf-8", errors="ignore")):
                selected.add(rel)
        except OSError:
            continue
    return sorted(selected)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(description="Verification ledger: recorded runs and the done gate.")
    parser.add_argument("--workspace", default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="Run the configured tests and record the result.")
    run.add_argument("--task", default=None)
    run.add_argument("--coverage", action="store_true")
    run.add_argument("--impacted", action="store_true", help="Run only tests impacted by changed files (needs test.impacted_command).")
    run.add_argument("--full", action="store_true", help="Print the whole test output, not the summary.")
    st = sub.add_parser("status", help="Is the current source verified?")
    st.add_argument("--task", default=None)
    st.add_argument("--json", action="store_true")
    done = sub.add_parser("done", help="Mark a task done, citing the green run.")
    done.add_argument("task")
    done.add_argument("--waiver", default="", help="Why tests could not run (recorded verbatim).")
    done.add_argument("--override-red", default="", help="With --waiver over a failed run: the user's reason to accept it.")
    sub.add_parser("changed", help="Changed source files.")
    imp = sub.add_parser("impacted", help="Tests impacted by changed (or given) files.")
    imp.add_argument("files", nargs="*")
    args = parser.parse_args(argv)
    workspace = resolve_workspace(args.workspace)

    try:
        if args.cmd == "run":
            files = impacted_tests(workspace) if args.impacted else None
            entry = run_tests(workspace, task=args.task, coverage=args.coverage, files=files, full=args.full)
            print(f"\nverification: {entry['id']} {'PASSED' if entry['passed'] else 'FAILED'} (exit {entry['exit_code']})")
            return 0 if entry["passed"] else 1
        if args.cmd == "status":
            state = status(workspace, task=args.task)
            if args.json:
                print(json.dumps(state, indent=2))
            else:
                print(f"{'VERIFIED' if state['verified'] else 'NOT VERIFIED'}: {state['reason']}")
            return 0 if state["verified"] else 1
        if args.cmd == "done":
            result = mark_done(workspace, args.task, waiver=args.waiver, override_red=args.override_red)
            print(f"{result['task']} -> done (verified_by: {result['verified_by']}) in {result['file']}")
            return 0
        if args.cmd == "changed":
            print("\n".join(changed_files(workspace)))
            return 0
        if args.cmd == "impacted":
            print("\n".join(impacted_tests(workspace, args.files or None)))
            return 0
    except VerificationError as exc:
        print(f"verification: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main())
