"""A worktree per task, at the product's home and written on the task.

    loop worktree add <TASK-ID> [--branch NAME] [--base REF]   <product home>/.worktrees/<TASK-ID>, on its own branch
    loop worktree list                                         the worktrees tasks have, and whether each is there
    loop worktree remove <TASK-ID>                             when nothing in it is unsaved

The task says where its worktree is (`worktree:`, `branch:`), so closing the task can clean up after it: a session
start removes the worktree of a finished task when git agrees and nothing in it is unsaved. Never `--force`. The
branch stays, and a worktree with work nobody saved stays too, with one line that says so.

`.loop/` is for Loop's own small files: a worktree made there is what filled workspaces with gigabytes.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

import loop_write as lw
import task_file as tf

FOLDER = ".worktrees"
# Folders only a tool writes into. Any other ignored file (a model, an `.env`, a report, `build/data.sqlite`) keeps
# its worktree: nobody can tell from its name that it can be made again.
REBUILT = {"node_modules", ".venv", "venv", ".tox", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}


class WorktreeError(ValueError):
    """A worktree that is not made or not removed, with the reason."""


def home(workspace: Path) -> Path:
    """The product's own folder: the parent of `.loop-engineer/`, or the workspace when it is the product."""
    from scope_paths import product_folder

    return product_folder(Path(workspace))


def _git(cwd: Path, *args: str, timeout: float = 60) -> tuple[int, str]:
    """git's exit code and output. No hooks, no file watcher, no bare repository planted in the tree."""
    command = ["git", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "-c", "safe.bareRepository=explicit"]
    try:
        done = subprocess.run([*command, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, check=False, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return done.returncode, (done.stdout if done.returncode == 0 else done.stderr or done.stdout).strip()


def _tasks(workspace: Path) -> list[tuple[Path, dict]]:
    """Every open task of the workspace and its sub-products, with the ledger name it is written under."""
    from task_context import parse_tasks_text

    out = []
    for path in lw.ledgers(workspace):
        if path.name == tf.OPEN_FILE:
            out += [(path, row) for block in lw.live(path) if block.id for row in parse_tasks_text(block.text)[:1]]
    return out


def _task(workspace: Path, ident: str) -> tuple[Path, dict]:
    found = [(path, row) for path, row in _tasks(workspace) if str(row.get("id", "")).lower() == ident.lower()]
    if not found:
        raise WorktreeError(f"{ident} is not an open task here")
    return found[0]


def _code(workspace: Path, tasks: Path) -> Path:
    """The folder whose repository a task's worktree comes from: its sub-product's code, else the product's."""
    import scope_paths as sp
    import verification

    if tasks.parent != Path(workspace):
        scope = next((s for s in sp.list_scopes(workspace) if s.path.resolve() == tasks.parent.resolve()), None)
        path = scope.code_path(workspace) if scope else None
        if path and path.is_dir():
            return path
    return verification.code_root(workspace)


def _place(workspace: Path, recorded: str) -> Path:
    """The folder a task's `worktree:` names. Refused unless it is one folder right inside `<home>/.worktrees`."""
    root = home(workspace) / FOLDER
    parts = Path(recorded.replace("\\", "/")).parts
    if len(parts) != 2 or parts[0] != FOLDER or parts[1] in (".", "..") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", parts[1]):
        raise WorktreeError(f"`worktree: {recorded}` is not a folder inside {root}")
    for folder in (root, root / parts[1]):
        try:
            if lw.is_link(folder.lstat()):
                raise WorktreeError(f"{folder} is a link; a worktree is a folder of its own")
        except FileNotFoundError:
            break
    return root / parts[1]


def _repository(workspace: Path, tree: Path) -> Path | None:
    """The git folder a worktree belongs to, read from its files before git runs in it.

    git obeys the configuration of the folder a `.git` file names, filters and all. So that folder has to be a real
    `.git` that knows this worktree, outside the worktrees folder and outside the workspace's own files.
    """
    try:
        admin = Path((tree / ".git").read_text(encoding="utf-8").removeprefix("gitdir:").strip())
        admin = (admin if admin.is_absolute() else tree / admin).resolve()
        back = Path((admin / "gitdir").read_text(encoding="utf-8").strip())
        back = (back if back.is_absolute() else admin / back).resolve()
    except (OSError, ValueError):
        return None
    main = admin.parent.parent
    if admin.parent.name != "worktrees" or main.name != ".git" or back != (tree / ".git").resolve():
        return None
    root, trees = Path(workspace).resolve(), (home(workspace) / FOLDER).resolve()
    if main.is_relative_to(trees) or (main.is_relative_to(root) and main != root / ".git"):
        return None
    return main


def unsaved(tree: Path) -> str:
    """Why a worktree holds something its branch does not, git's own blind spots included. "" when it holds nothing."""
    code, state = _git(tree, "status", "--porcelain", "--ignored", "--untracked-files=all")
    listed = _git(tree, "ls-files", "-v")
    if code or listed[0]:
        return "git could not read it"
    # `S` and lower case: files git was told not to look at (skip-worktree, assume-unchanged).
    if any(line[:1] == "S" or line[:1].islower() for line in listed[1].splitlines()):
        return "it has files git was told not to look at"
    for line in state.splitlines():
        parts = Path(line[3:].strip('"')).parts
        if not line.startswith("!! "):
            return "it has changes nobody committed"
        if not REBUILT & set(parts if line.rstrip('"').endswith("/") else parts[:-1]):
            return f"it has a file git ignores that may not be made again ({line[3:].strip()})"
    if not _git(tree, "branch", "--show-current")[1]:
        return "it is on no branch: its commits could be the only copy"
    return ""


def _contained(cwd: Path, theirs: str, ours: str) -> bool:
    """Whether everything commit `theirs` holds is in commit `ours`: merged, rebased or squashed into it."""
    if theirs == ours or not _git(cwd, "merge-base", "--is-ancestor", theirs, ours)[0]:
        return True
    merged, now = _git(cwd, "merge-tree", "--write-tree", ours, theirs), _git(cwd, "rev-parse", f"{ours}^{{tree}}")
    return not merged[0] and not now[0] and merged[1].split()[:1] == [now[1]]


def unmerged(tree: Path, checkout: Path) -> str:
    """Why a worktree's commits would be left on its own branch alone: "" when the product's checkout has them
    (merged, rebased or squashed in), or another branch or a remote does."""
    (bad_head, head), (bad_ours, ours) = _git(tree, "rev-parse", "HEAD"), _git(checkout, "rev-parse", "HEAD")
    branch = _git(tree, "branch", "--show-current")[1]
    if bad_head or bad_ours:
        return "git could not read its commits"
    if _contained(checkout, head, ours):
        return ""
    code, refs = _git(tree, "for-each-ref", "--format=%(refname)", "--contains", head, "refs/heads", "refs/remotes")
    if not code and any(ref.strip() and ref.strip() != f"refs/heads/{branch}" for ref in refs.splitlines()):
        return ""
    count = _git(checkout, "rev-list", "--count", f"{ours}..{head}")
    return (f"its branch {branch or '?'} has {'some' if count[0] else count[1]} commit(s) no other branch has: merge "
            "or push it first")


def _exclude(top: Path, tree_root: Path) -> None:
    """Keep the worktrees folder out of `git status` of the repository it sits in, in that clone alone."""
    try:
        inside = tree_root.resolve().relative_to(top.resolve()).as_posix()
    except ValueError:
        return
    code, common = _git(top, "rev-parse", "--git-common-dir")
    if code:
        return
    path = (top / common).resolve() / "info" / "exclude"
    line = f"/{inside}/"
    try:
        have = path.read_text(encoding="utf-8", errors="ignore") if path.is_file() else ""
        if line not in have.split():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(have + ("" if have.endswith("\n") or not have else "\n") + line + "\n", encoding="utf-8")
    except OSError:
        pass  # the folder then shows as untracked: a nuisance, not a loss


def add(workspace: Path, ident: str, *, branch: str = "", base: str = "") -> dict:
    """Make the task's worktree and write it on the task. A task that has one gets the one it has."""
    from unattended import is_unattended

    workspace = Path(workspace)
    if is_unattended(workspace):
        raise WorktreeError("an unattended run works in the worktree it was given")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", ident):
        raise WorktreeError(f"{ident!r} is not a task id")
    tasks, row = _task(workspace, ident)
    ident = str(row["id"])  # as the record writes it: the folder and the branch take their names from it
    if not re.fullmatch(lw.ID, ident):
        raise WorktreeError(f"{ident!r} is not a task id")
    if lw.is_closed(tasks, str(row.get("status") or "").lower()):
        raise WorktreeError(f"{ident} is {row.get('status')}: a finished task gets no worktree")
    recorded = str(row.get("worktree") or "")
    tree = _place(workspace, recorded or f"{FOLDER}/{ident}")
    if recorded and tree.is_dir():
        return {"task": ident, "path": tree, "branch": str(row.get("branch") or ""), "made": False}
    if tree.exists():
        raise WorktreeError(f"{tree} is already there and {ident} does not name it; move it away or name another task")
    code_dir = _code(workspace, tasks)
    code, top = _git(code_dir, "rev-parse", "--show-toplevel")
    if code:
        raise WorktreeError(f"{code_dir} is not in a git repository: a worktree needs one")
    branch = branch or f"loop/{ident.lower()}"
    if _git(code_dir, "check-ref-format", "--branch", branch)[0]:
        raise WorktreeError(f"{branch!r} is not a branch name")
    tree.parent.mkdir(parents=True, exist_ok=True)
    _exclude(Path(top), tree.parent)
    known = not _git(code_dir, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")[0]
    args = ["worktree", "add", str(tree), branch] if known else ["worktree", "add", "-b", branch, str(tree), *([base] if base else [])]
    code, said = _git(code_dir, *args, timeout=600)
    if code:
        raise WorktreeError(f"git did not make the worktree: {said.splitlines()[-1] if said else 'no reason given'}")
    lw.set_fields(tasks, ident, {"worktree": tf.quote(f"{FOLDER}/{tree.name}"), "branch": tf.quote(branch)})
    return {"task": ident, "path": tree, "branch": branch, "made": True}


def listed(workspace: Path) -> list[dict]:
    """The worktrees the open tasks name."""
    out = []
    for tasks, row in _tasks(Path(workspace)):
        if row.get("worktree"):
            try:
                there = _place(workspace, str(row["worktree"])).is_dir()
            except WorktreeError:
                there = False
            out.append({"task": str(row["id"]), "status": str(row.get("status") or ""), "worktree": str(row["worktree"]),
                        "branch": str(row.get("branch") or ""), "there": there, "ledger": tasks})
    return out


def remove(workspace: Path, ident: str) -> str:
    """Remove the worktree a task names, when nothing in it is unsaved. Returns what happened, in one line."""
    workspace = Path(workspace)
    tasks, row = _task(workspace, ident)
    ident, recorded = str(row["id"]), str(row.get("worktree") or "")
    if not recorded:
        raise WorktreeError(f"{ident} names no worktree")
    tree = _place(workspace, recorded)
    if tree.name != ident:
        # The folder a task may remove is its own, named after it: a line that names another task's folder (by
        # hand, or `task-001` for `TASK-001` on a disk that does not tell them apart) removes nothing.
        raise WorktreeError(f"`worktree: {recorded}` is not {ident}'s own folder ({FOLDER}/{ident}): nothing is removed")
    if tree.is_dir():
        main = _repository(workspace, tree)
        if main is None:
            raise WorktreeError(f"{tree} is not a worktree of a repository here; look at it and remove it by hand")
        why = unsaved(tree) or unmerged(tree, main.parent)
        if why:
            raise WorktreeError(f"{tree} is kept: {why}")
        code, said = _git(main.parent, "worktree", "remove", str(tree), timeout=600)
        if code:
            raise WorktreeError(f"git did not remove {tree}: {said.splitlines()[-1] if said else 'no reason given'}")
    lw.set_fields(tasks, ident, {"worktree": "" if lw.in_record(tasks) else '""'})
    branch = str(row.get("branch") or "")
    return f"{ident}: worktree removed" + (f"; its branch {branch} stays" if branch else "")


def elsewhere(workspace: Path, ident: str, tested: Path) -> str:
    """Why the checkout that was tested lacks a task's work: the task names a worktree that is there, and it holds
    changes nobody committed or commits that checkout does not have. "" when the task names none, or all of its
    work is in the tested checkout (merged, rebased or squashed into it)."""
    workspace = Path(workspace)
    try:
        _, row = _task(workspace, ident)
    except WorktreeError:
        return ""  # not an open task: the caller says so
    recorded, branch = str(row.get("worktree") or ""), str(row.get("branch") or "")
    tree = None
    if recorded:
        try:
            tree = _place(workspace, recorded)
        except WorktreeError as exc:
            return str(exc)
    if tree is not None and tree.is_dir():
        if _repository(workspace, tree) is None:
            return f"{tree} is not a worktree of a repository here"
        code, state = _git(tree, "status", "--porcelain", "--untracked-files=all")
        if code:
            return f"git could not read {tree}"
        if state.strip():
            return f"{tree} has changes nobody committed"
        bad_theirs, theirs = _git(tree, "rev-parse", "HEAD")
        where = str(tree)
    elif branch and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", branch):
        # The folder is gone and the branch it was on is still there: the work may be on that branch alone.
        bad_theirs, theirs = _git(tested, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
        if bad_theirs:
            return ""  # no such branch in the repository that was tested: nothing is left to compare
        where = f"its branch {branch}"
    else:
        return ""
    bad_ours, ours = _git(tested, "rev-parse", "HEAD")
    if bad_theirs or bad_ours:
        return f"git could not compare {where} with {tested}"
    if _contained(tested, theirs, ours):
        return ""
    count = _git(tested, "rev-list", "--count", f"{ours}..{theirs}")
    return f"{where} has {'some' if count[0] else count[1]} commit(s) that {tested} does not have"


def clear_finished(workspace: Path) -> tuple[list[str], list[str]]:
    """Remove the worktrees of finished tasks. Returns (what was removed, what was kept and why)."""
    done, kept = [], []
    for entry in listed(workspace):
        if not lw.is_closed(tf.OPEN_FILE, entry["status"].lower()):
            continue
        try:
            done.append(remove(workspace, entry["task"]))
        except (WorktreeError, OSError) as exc:
            kept.append(str(exc))
    return done, kept


def held(workspace: Path) -> set[str]:
    """Ids of finished tasks whose worktree is still there: they stay in the open record until it is gone."""
    return {entry["task"] for entry in listed(workspace) if entry["there"]}


def main(argv: list[str] | None = None) -> int:
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(prog="loop worktree", description="A worktree per task, at the product's home.")
    parser.add_argument("--workspace", default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)
    one = sub.add_parser("add", help="Make the task's worktree and write it on the task.")
    one.add_argument("task")
    one.add_argument("--branch", default="", help="Default: loop/<task id>.")
    one.add_argument("--base", default="", help="Where a new branch starts. Default: the current commit.")
    sub.add_parser("list", help="The worktrees the open tasks name.")
    gone = sub.add_parser("remove", help="Remove the task's worktree when nothing in it is unsaved.")
    gone.add_argument("task")
    for each in sub.choices.values():
        each.add_argument("--workspace", default=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    workspace = resolve_workspace(args.workspace)
    try:
        if args.cmd == "add":
            made = add(workspace, args.task, branch=args.branch, base=args.base)
            print(f"{made['task']}: {made['path']} on {made['branch']}" + ("" if made["made"] else " (already there)"))
        elif args.cmd == "remove":
            print(remove(workspace, args.task))
        else:
            rows = listed(workspace)
            for row in rows:
                print(f"{row['task']} ({row['status'] or 'todo'}): {row['worktree']} on {row['branch'] or '?'}"
                      + ("" if row["there"] else " - not there"))
            if not rows:
                print("no task names a worktree")
    except (ValueError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
