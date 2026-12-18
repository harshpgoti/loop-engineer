#!/usr/bin/env python3
"""Profile what a product workspace makes a session read, and what fills its disk.

    python scripts/workspace_profile.py [--workspace <path>] [--app <loop checkout>] [--json] [--out profile.json]
    python scripts/workspace_profile.py --compare before.json after.json

Reports the size of every file the app has a session read at session start, and of every file it has a build
(`/develop-product`) read, with the core files apart from the ones read on demand. Then files and bytes per
top-level folder, and the largest children of `.loop/`.

How it counts:
- The read list is the app's own: `memory_paths.bootstrap_tiers` of `--app` (this checkout by default), called in
  a process of its own, so the modules of two versions never mix and one script measures old and new code alike.
- Profile a workspace after `loop session-start`. That writes the manifest and the build's slice, so the list is
  another one before it; the profile says so when there is no manifest.
- Tokens are an estimate, bytes / 4 rounded up per file: for comparing two workspaces, not for a bill.
- The disk part reads directory entries only. It opens no file, and counts a link or junction without entering it.

Read-only. It prints names and sizes, never what a file says.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = "/develop-product"
MANIFEST = "plan/SESSION_MANIFEST.md"
BYTES_PER_TOKEN = 4
LARGEST = 10
ROOT_FILES = "(files in the workspace root)"
# Windows: a junction looks like a folder except for this reparse tag.
MOUNT_POINT = 0xA0000003

# Run with the app's scripts folder first on the path. ASCII JSON, so a path in any language survives the pipe.
READER = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from memory_paths import bootstrap_tiers
lists = []
for command in sys.argv[3:]:
    core, later = bootstrap_tiers(Path(sys.argv[2]), command or None)
    lists.append([[[str(path), ""] for path in core], [[str(path), str(when)] for path, when in later]])
print(json.dumps(lists))
"""


class ProfileError(RuntimeError):
    """The workspace or the app's read list could not be read."""


def tokens(size: int) -> int:
    return -(-size // BYTES_PER_TOKEN)


def _shown(path: Path | str) -> str:
    """A path without the user's name in it."""
    return Path(path).as_posix().replace(Path.home().as_posix(), "~")


def read_lists(workspace: Path, app: Path, commands: list[str]) -> list:
    """[core, on demand] per command, each a list of [path, when it is read], as the app's own code answers."""
    scripts = app / "scripts"
    if not (scripts / "memory_paths.py").is_file():
        raise ProfileError(f"{app} is not a Loop checkout: no scripts/memory_paths.py")
    # -B: a measurement must not leave bytecode in the checkout it measures.
    done = subprocess.run([sys.executable, "-B", "-c", READER, str(scripts), str(workspace), *commands], cwd=scripts,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if done.returncode:
        last = (done.stderr.strip().splitlines() or ["no error text"])[-1]
        raise ProfileError(f"the read list of {app} failed: {last}")
    return json.loads(done.stdout.splitlines()[-1])


def _one_record(workspace: Path, app: Path) -> bool:
    """Whether this workspace keeps one record per scope, as the measured app's own code answers. False for an app
    from before that layout."""
    code = ("import sys\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\n"
            "import loop_write\nprint(int(loop_write.new_layout(Path(sys.argv[2]))))")
    done = subprocess.run([sys.executable, "-B", "-c", code, str(app / "scripts"), str(workspace)], cwd=app / "scripts",
                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    return done.returncode == 0 and done.stdout.strip().endswith("1")


def _tier(workspace: Path, listed: list) -> list[dict]:
    rows = []
    for name, when in listed:
        path = Path(name)
        size = path.stat().st_size if path.is_file() else 0
        shown = path.relative_to(workspace).as_posix() if path.is_relative_to(workspace) else _shown(path)
        rows.append({"file": shown, "bytes": size, "tokens": tokens(size), **({"when": when} if when else {})})
    return rows


def _session(workspace: Path, lists: list) -> dict:
    core, on_demand = (_tier(workspace, listed) for listed in lists)
    sums = [sum(row["tokens"] for row in rows) for rows in (core, on_demand)]
    return {"core_tokens": sums[0], "on_demand_tokens": sums[1], "total_tokens": sum(sums),
            "core": core, "on_demand": on_demand}


# ---------------------------------------------------------------------------------------------- disk


def _extended(path: Path) -> str:
    """Windows: the form that also reaches paths over 260 characters, which a package tree has."""
    full = os.path.abspath(path)
    return "\\\\?\\" + full if os.name == "nt" and not full.startswith("\\\\") else full


def _is_folder(info: os.stat_result) -> bool:
    """A real folder: not a symlink and not a junction."""
    return stat.S_ISDIR(info.st_mode) and getattr(info, "st_reparse_tag", 0) != MOUNT_POINT


def _count(entry: os.DirEntry, row: dict, folders: list[str]) -> None:
    """Add one directory entry to a row. A folder is queued; a link is counted and left alone."""
    try:
        info = entry.stat(follow_symlinks=False)
    except OSError:
        row["unreadable"] += 1
        return
    if _is_folder(info):
        folders.append(entry.path)
    elif stat.S_ISLNK(info.st_mode) or stat.S_ISDIR(info.st_mode):
        row["links"] += 1
    else:
        row["files"] += 1
        row["bytes"] += info.st_size


def children(folder: str, skip: str = "") -> list[dict]:
    """One row per direct child of a folder except `skip`, with everything under it.

    A list of folders still to visit instead of recursion, and only counters are kept, so neither a deep tree
    nor a million files is a problem. On Windows a directory entry carries its size: no further call per file.
    """
    rows = []
    with os.scandir(folder) as entries:
        listed = [entry for entry in entries if entry.name != skip]
    for entry in listed:
        row = {"name": entry.name, "files": 0, "bytes": 0, "links": 0, "unreadable": 0}
        folders: list[str] = []
        _count(entry, row, folders)
        row["folder"] = bool(folders)
        while folders:
            try:
                with os.scandir(folders.pop()) as entries:
                    for child in entries:
                        _count(child, row, folders)
            except OSError:
                row["unreadable"] += 1
        rows.append(row)
    return rows


def _sum(name: str, rows: list[dict]) -> dict:
    return {"name": name, **{key: sum(r[key] for r in rows) for key in ("files", "bytes", "links", "unreadable")}}


def _largest_first(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: (-r["bytes"], r["name"]))


def disk(workspace: Path) -> dict:
    """Files and bytes of the workspace: per top-level folder, and the largest children of `.loop/`."""
    root = _extended(workspace)
    # `.loop` is the folder that reaches a million files, so it is walked once, by child, and then summed.
    loop, skip = [], ""
    try:
        if _is_folder(os.lstat(os.path.join(root, ".loop"))):
            loop, skip = children(os.path.join(root, ".loop")), ".loop"
    except OSError:
        pass  # absent, or not readable, which the walk of the root then counts
    top = children(root, skip)
    folders = [_sum(r["name"], [r]) for r in top if r["folder"]] + ([_sum(skip, loop)] if skip else [])
    folders.append(_sum(ROOT_FILES, [r for r in top if not r["folder"]]))
    total = _sum("", folders)
    del total["name"]
    return {**total, "folders": _largest_first(folders), "loop_children": len(loop),
            "loop_largest": [_sum(r["name"], [r]) for r in _largest_first(loop)[:LARGEST]]}


def profile(workspace: Path, app: Path = ROOT) -> dict:
    workspace, app = Path(workspace).resolve(), Path(app).resolve()
    if not workspace.is_dir():
        raise ProfileError(f"no such workspace: {workspace}")
    start, build = read_lists(workspace, app, ["", BUILD])
    if _one_record(workspace, app):
        # The page a session start prints there is not a file, so no size of it can be read from disk.
        notes = ["this workspace keeps one record: session start prints its page, with progress and the active task, "
                 "and the page is not in the lists below. `loop session-start` prints it; count that output"]
    else:
        notes = [] if (workspace / MANIFEST).is_file() else [
            f"no {MANIFEST}: no session start has run here, so a session reads another list than this one"]
    return {"version": 1, "workspace": _shown(workspace), "app": _shown(app),
            "tokens": f"estimate: bytes / {BYTES_PER_TOKEN}, rounded up per file", "notes": notes,
            "session_start": _session(workspace, start), "build": _session(workspace, build),
            "disk": disk(workspace)}


# ------------------------------------------------------------------------------------------- output


def render(data: dict) -> str:
    lines = [f"Workspace {data['workspace']}", f"Read list of {data['app']}. Tokens are an {data['tokens']}.",
             *(f"Note: {note}." for note in data["notes"])]
    for title, part in (("Session start", data["session_start"]), (f"Build ({BUILD})", data["build"])):
        lines += ["", f"{title}: {part['core_tokens']:,} tokens core, {part['on_demand_tokens']:,} on demand, "
                      f"{part['total_tokens']:,} together", "",
                  "| file | read | bytes | tokens |", "|---|---|---:|---:|"]
        for tier, label in (("core", "core"), ("on_demand", "on demand")):
            lines += [f"| {r['file']} | {label} | {r['bytes']:,} | {r['tokens']:,} |" for r in part[tier]]
    found = data["disk"]
    for title, rows in ((f"Disk: {found['files']:,} files, {found['bytes']:,} bytes", found["folders"]),
                        (f"Largest of {found['loop_children']:,} children of .loop", found["loop_largest"])):
        if rows:
            lines += ["", title, "", "| name | files | bytes |", "|---|---:|---:|"]
            lines += [f"| {r['name']} | {r['files']:,} | {r['bytes']:,} |" for r in rows]
    for key, what in (("links", "link(s) counted and not entered"), ("unreadable", "file(s) or folder(s) not readable")):
        if found[key]:
            lines += ["", f"{found[key]:,} {what}"]
    return "\n".join(lines)


def _loop_folder(data: dict, key: str) -> int:
    return next((r[key] for r in data["disk"]["folders"] if r["name"] == ".loop"), 0)


COMPARED = (
    ("session start: core tokens", lambda d: d["session_start"]["core_tokens"]),
    ("session start: on-demand tokens", lambda d: d["session_start"]["on_demand_tokens"]),
    ("session start: all tokens", lambda d: d["session_start"]["total_tokens"]),
    ("build: core tokens", lambda d: d["build"]["core_tokens"]),
    ("build: on-demand tokens", lambda d: d["build"]["on_demand_tokens"]),
    ("build: all tokens", lambda d: d["build"]["total_tokens"]),
    ("files on disk", lambda d: d["disk"]["files"]),
    ("bytes on disk", lambda d: d["disk"]["bytes"]),
    ("files in .loop", lambda d: _loop_folder(d, "files")),
    ("bytes in .loop", lambda d: _loop_folder(d, "bytes")),
)


def compare(before: dict, after: dict) -> str:
    """A before/after table: the totals, then each core file of a session start."""
    def row(name: str, old: int, new: int) -> str:
        return f"| {name} | {old:,} | {new:,} | {f'{(new - old) / old * 100:+.0f}%' if old else 'n/a'} |"

    lines = ["| measure | before | after | change |", "|---|---:|---:|---:|"]
    lines += [row(name, read(before), read(after)) for name, read in COMPARED]
    was, now = ({r["file"]: r["tokens"] for r in d["session_start"]["core"]} for d in (before, after))
    lines += [row(f"core tokens: {name}", was.get(name, 0), now.get(name, 0)) for name in {**was, **now}]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workspace", help="Product workspace. Found from the working directory when not given.")
    parser.add_argument("--app", type=Path, default=ROOT, help="The Loop checkout whose read list to use.")
    parser.add_argument("--json", action="store_true", help="Print the profile as JSON.")
    parser.add_argument("--out", type=Path, help="Also write the JSON profile here.")
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("BEFORE", "AFTER"), help="Compare two saved ones.")
    args = parser.parse_args(argv)
    if args.compare:
        print(compare(*(json.loads(path.read_text(encoding="utf-8")) for path in args.compare)))
        return 0
    from workspace_utils import resolve_workspace

    try:
        data = profile(resolve_workspace(args.workspace), args.app)
    except ProfileError as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(data, indent=1) if args.json else render(data))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
