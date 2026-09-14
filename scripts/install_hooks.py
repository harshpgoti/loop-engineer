#!/usr/bin/env python3
"""Wire Loop's hooks into the coding agents whose hook format is verified.

The gates themselves live in the runtime and work everywhere: `loop verify done`
refuses an unverified task, the build router sends unverified work back to `test`,
and closeout reports unverified changes. Hooks add hard enforcement on top, and only
where the host's wire format has been checked against its documentation:

| Harness     | File                          | Events wired                              |
|-------------|-------------------------------|-------------------------------------------|
| claude      | `.claude/settings.json`       | PreToolUse (edits), Stop, PostToolUse     |
| cursor      | `.cursor/hooks.json`          | preToolUse, stop, postToolUse             |

Every other harness is reported as "runtime gates only" rather than given a guessed
config. Entries are recognised by the script name they run, so install is idempotent
and uninstall removes only Loop's entries.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
OURS = ("hook_protect_tests.py", "hook_stop_gate.py", "hook_trace.py")
VERIFIED = ("claude", "cursor")


def _cmd(script: str) -> str:
    return f'"{sys.executable}" "{(SCRIPTS / script).as_posix()}"'


def _is_ours(command: str) -> bool:
    return any(name in command for name in OURS)


def _load(path: Path, default: dict) -> dict:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{path} is not valid JSON ({exc}); fix it before installing hooks.")


def claude_config(existing: dict, *, remove: bool = False) -> dict:
    hooks = existing.setdefault("hooks", {})
    wanted = {
        "PreToolUse": ("Edit|Write|MultiEdit|NotebookEdit", ["hook_protect_tests.py"]),
        "Stop": (None, ["hook_stop_gate.py", "hook_trace.py"]),
        "PostToolUse": ("*", ["hook_trace.py"]),
    }
    for event_name, (matcher, scripts) in wanted.items():
        groups = [
            {**g, "hooks": [h for h in g.get("hooks", []) if not _is_ours(str(h.get("command", "")))]}
            for g in hooks.get(event_name, [])
        ]
        groups = [g for g in groups if g["hooks"]]
        if not remove:
            group = {"hooks": [{"type": "command", "command": _cmd(script)} for script in scripts]}
            if matcher:
                group = {"matcher": matcher, **group}
            groups.append(group)
        if groups:
            hooks[event_name] = groups
        else:
            hooks.pop(event_name, None)
    if not hooks:
        existing.pop("hooks", None)
    return existing


def cursor_config(existing: dict, *, remove: bool = False) -> dict:
    existing.setdefault("version", 1)
    hooks = existing.setdefault("hooks", {})
    wanted = {"preToolUse": ["hook_protect_tests.py"], "stop": ["hook_stop_gate.py", "hook_trace.py"], "postToolUse": ["hook_trace.py"]}
    for event_name, scripts in wanted.items():
        entries = [e for e in hooks.get(event_name, []) if not _is_ours(str(e.get("command", "")))]
        if not remove:
            entries.extend({"command": _cmd(script)} for script in scripts)
        if entries:
            hooks[event_name] = entries
        else:
            hooks.pop(event_name, None)
    return existing


def target(host: str, project: Path) -> Path:
    return project / (".claude/settings.json" if host == "claude" else ".cursor/hooks.json")


def apply(host: str, project: Path, *, remove: bool = False, dry_run: bool = False) -> Path:
    path = target(host, project)
    data = _load(path, {})
    data = claude_config(data, remove=remove) if host == "claude" else cursor_config(data, remove=remove)
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("install", "uninstall", "status"))
    parser.add_argument("--project", default=".", help="Project root that holds .claude/ or .cursor/")
    parser.add_argument("--host", action="append", dest="hosts", help="claude, cursor (repeatable). Default: both.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    project = Path(args.project).expanduser().resolve()
    hosts = args.hosts or list(VERIFIED)

    for host in hosts:
        if host not in VERIFIED:
            print(f"  [{host}] runtime gates only - hook format not verified, nothing written")
            continue
        path = target(host, project)
        if args.action == "status":
            text = path.read_text(encoding="utf-8") if path.is_file() else ""
            wired = [name for name in OURS if name in text]
            print(f"  [{host}] {path}: {', '.join(wired) if wired else 'not wired'}")
            continue
        written = apply(host, project, remove=args.action == "uninstall", dry_run=args.dry_run)
        verb = "would update" if args.dry_run else ("removed Loop hooks from" if args.action == "uninstall" else "wired")
        print(f"  [{host}] {verb} {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
