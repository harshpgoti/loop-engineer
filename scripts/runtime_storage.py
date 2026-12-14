"""Keep transient execution output separate from durable Loop state."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

# Never recurse through unfamiliar entries. They may contain entire repositories.
FOLDERS = frozenset("backups pending learning ledger harnesses factory runs run-brief import-review evidence explore".split())
FILES = frozenset("""
session.json events.jsonl verification.jsonl workspace.json active-feature.json
active-scope.json archive-recall.json dev_config.json graph.json graph-history.json
trace.jsonl record-shape.json sessions-legacy.jsonl fog.json contract-locks.json
AUTOMATION_OFF run_stop.json stop_gate.json corrections.jsonl decisions.tsv
RESUME.md gates.yml finding-log.json parent-sync.json queue.jsonl queue.jsonl.lock
""".split())
BASELINE = "legacy_runtime_paths"
GUIDANCE = "Keep .loop/ for runtime records. Use loop scratch -- <command> for disposable output."


def _entries(workspace: Path) -> dict[str, str]:
    from workspace_gc import local_path

    roots = [workspace]
    if workspace.name == ".loop-engineer":
        roots.append(workspace.parent)
    found = {}
    for root in roots:
        folder = root / ".loop"
        if not local_path(root, folder) or not folder.is_dir():
            continue
        for item in folder.iterdir():
            if root == workspace and (item.name in FOLDERS if item.is_dir() else item.name in FILES):
                continue
            relative = ("" if root == workspace else "../") + ".loop/" + item.name
            key = hashlib.sha256(relative.encode("utf-8", "surrogatepass")).hexdigest()[:24]
            found[key] = relative
    return found


def storage_check(workspace: Path, meta: dict | None = None, *, start: bool = False) -> str:
    """Grandfather pre-upgrade paths once. Retrying cannot legitimize new debris."""
    if meta is None:
        from session_lifecycle import read_meta

        meta = read_meta(workspace)
    try:
        entries = _entries(workspace)
    except OSError:
        return "Cannot inspect runtime storage. Check .loop/ permissions."
    if start and BASELINE not in meta:
        meta[BASELINE] = sorted(entries)
    old = meta.get(BASELINE, [])
    known = set(old) if isinstance(old, list) and all(isinstance(k, str) for k in old) else set()
    if start:
        meta[BASELINE] = sorted(known.intersection(entries))
    added = sorted(path for key, path in entries.items() if key not in known)
    if not added:
        return ""
    # Treat filenames as data, including in the generated session manifest.
    sample = ", ".join(re.sub(r"[^a-zA-Z0-9_./-]", "?", p)[:90] for p in added[:3])
    return (f"{len(added)} unmanaged .loop entries ({sample}). Review ownership and preserve work "
            "before moving these outputs out of runtime storage.")


@contextmanager
def scratch_env(workspace: Path):
    """A private temporary directory owned by one invocation, even on failure."""
    base = Path(tempfile.gettempdir()).resolve()
    product = workspace.parent if workspace.name == ".loop-engineer" else workspace
    if base.is_relative_to(product.resolve()) or ".loop" in base.parts:
        raise OSError("Choose a system temporary directory outside the workspace and .loop/.")
    with tempfile.TemporaryDirectory(prefix="loop-", dir=base) as name:
        yield {"LOOP_SCRATCH": name, "TMPDIR": name, "TEMP": name, "TMP": name}


def run_scratch(args) -> int:
    from unattended import is_unattended
    from workspace_utils import resolve_workspace

    workspace = resolve_workspace(args.workspace)
    argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
    if not argv:
        raise SystemExit("Usage: loop scratch -- <command> [args...]")
    if is_unattended(workspace):
        raise SystemExit("Unattended runs must use their approved tool commands.")
    with scratch_env(workspace) as env:
        return subprocess.run(argv, env={**os.environ, **env}, check=False).returncode


# Screen explicit destinations. The runtime gate also sees actual files
# produced by tools and by shells using dynamic arguments.
_DEST = re.compile(
    r"""(?ix)(?:\b(?:mkdir|new-item|set-content|add-content|out-file|tee|touch|git\s+(?:-C\s+\S+\s+)?(?:clone|worktree\s+add)|venv)\b|>>?)"""
    r"""[^;\r\n|&]*?(?:^|[\\/ \t'">])\.loop[\\/]([^\\/\s'";|&]+)"""
)


def write_block(tool: str, args: dict) -> str | None:
    if tool.lower() in {"bash", "powershell", "shell", "run_terminal_cmd"}:
        command = args.get("command", "")
        text = " ".join(map(str, command)) if isinstance(command, list) else str(command)
        names = [match.group(1) for match in _DEST.finditer(text)]
    elif tool.lower() in {"write", "edit", "multiedit", "notebookedit", "write_file", "create_file", "edit_file"}:
        path = str(args.get("file_path") or args.get("path") or "").replace("\\", "/")
        names = re.findall(r"(?:^|/)\.loop/([^/]+)", path, re.I)
    else:
        return None
    return GUIDANCE if any(n not in FILES and n not in FOLDERS for n in names) else None
