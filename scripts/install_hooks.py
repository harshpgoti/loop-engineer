#!/usr/bin/env python3
"""Wire Loop's hooks into the coding agents whose hook format is verified.

The gates themselves live in the runtime and work everywhere: `loop verify done`
refuses an unverified task, the build router sends unverified work back to `test`,
and closeout reports unverified changes. Hooks add hard enforcement on top, and only
where the host's wire format has been checked against its documentation:

| Harness     | File                          | Events wired                                        |
|-------------|-------------------------------|-----------------------------------------------------|
| claude      | `.claude/settings.json`       | PreToolUse (shell, edits, MCP), Stop, PostToolUse   |
| cursor      | `.cursor/hooks.json`          | preToolUse, stop, postToolUse                       |

Before a tool runs: `hook_protect_tests.py` keeps edits off the frozen tests,
`safeguard_hook.py` stops secrets and known destructive commands, and
`hook_unattended_guard.py` keeps an unattended run from pushing, merging, publishing,
deploying or loosening its own leash. The shell matcher names PowerShell as well as
Bash: on Windows Claude Code can run either, and a guard on one is a door left open.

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
OURS = ("hook_protect_tests.py", "hook_stop_gate.py", "hook_trace.py", "safeguard_hook.py", "hook_unattended_guard.py")
VERIFIED = ("claude", "cursor")
GUARD = "hook_unattended_guard.py"
CLAUDE_HOOKS: dict[str, list[tuple[str | None, list[str]]]] = {
    "PreToolUse": [
        ("Bash|PowerShell", ["safeguard_hook.py", GUARD]),
        ("Edit|Write|MultiEdit|NotebookEdit", ["hook_protect_tests.py", "safeguard_hook.py", GUARD]),
        ("mcp__.*", [GUARD]),
    ],
    "Stop": [(None, ["hook_stop_gate.py", "hook_trace.py"])],
    "PostToolUse": [("*", ["hook_trace.py"])],
}
CURSOR_HOOKS = {
    "preToolUse": ["hook_protect_tests.py", "safeguard_hook.py", GUARD],
    "stop": ["hook_stop_gate.py", "hook_trace.py"],
    "postToolUse": ["hook_trace.py"],
}


def _cmd(script: str) -> str:
    """`-I -S`: no user site folder, no .pth file from site-packages, no current folder on the import path, and
    no PYTHON* variable. The hooks are standard library only and put their own folder on the path themselves,
    so nothing the agent drops into an import path runs inside them."""
    return f'"{sys.executable}" -I -S "{(SCRIPTS / script).as_posix()}"'


def _is_ours(command: str) -> bool:
    return any(name in command for name in OURS)


def _load(path: Path, default: dict) -> dict:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{path} is not valid JSON ({exc}); fix it before installing hooks.")


def _without_ours(entries: list, *, grouped: bool) -> list:
    """The entries of one event with Loop's commands taken out; a group left empty goes too."""
    if not grouped:
        return [e for e in entries if not (isinstance(e, dict) and _is_ours(str(e.get("command", ""))))]
    kept = []
    for group in entries:
        if not isinstance(group, dict):
            kept.append(group)
            continue
        hooks = [h for h in group.get("hooks", []) if not (isinstance(h, dict) and _is_ours(str(h.get("command", ""))))]
        if hooks:
            kept.append({**group, "hooks": hooks})
    return kept


def _set_event(hooks: dict, event_name: str, entries: list) -> None:
    if entries:
        hooks[event_name] = entries
    else:
        hooks.pop(event_name, None)


def claude_hook_groups(event_name: str = "PreToolUse") -> list[dict]:
    """The groups `loop hooks install` writes for one Claude event. The unattended runner hands the
    PreToolUse ones to `claude --settings`, so a run is guarded whatever the repo's own file says."""
    groups = []
    for matcher, scripts in CLAUDE_HOOKS[event_name]:
        group = {"hooks": [{"type": "command", "command": _cmd(script)} for script in scripts]}
        groups.append({"matcher": matcher, **group} if matcher else group)
    return groups


def claude_config(existing: dict, *, remove: bool = False) -> dict:
    hooks = existing.setdefault("hooks", {})
    # Loop's entries come out of every event first, so a group an older Loop wired elsewhere does not linger.
    for event_name in [name for name, value in hooks.items() if isinstance(value, list)]:
        _set_event(hooks, event_name, _without_ours(hooks[event_name], grouped=True))
    if not remove:
        for event_name in CLAUDE_HOOKS:
            hooks[event_name] = hooks.get(event_name, []) + claude_hook_groups(event_name)
    if not hooks:
        existing.pop("hooks", None)
    return existing


def cursor_config(existing: dict, *, remove: bool = False) -> dict:
    existing.setdefault("version", 1)
    hooks = existing.setdefault("hooks", {})
    for event_name in [name for name, value in hooks.items() if isinstance(value, list)]:
        _set_event(hooks, event_name, _without_ours(hooks[event_name], grouped=False))
    if not remove:
        for event_name, scripts in CURSOR_HOOKS.items():
            hooks[event_name] = [*hooks.get(event_name, []), *({"command": _cmd(script)} for script in scripts)]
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
