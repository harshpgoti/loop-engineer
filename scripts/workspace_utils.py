"""Shared workspace helpers for Loop Engineering OS scripts."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from loop_home import registry_path


ROOT = Path(__file__).resolve().parents[1]


def read_text(path: Path, max_chars: int | None = None, *, strip: bool = True) -> str:
    if not path.exists():
        return ""
    text = path.read_text(encoding="utf-8", errors="ignore")
    text = text.strip() if strip else text
    if max_chars is not None and len(text) > max_chars:
        return text[:max_chars].rstrip() + "\n\n_...truncated_"
    return text


def extract_line(text: str, prefix: str, default: str = "TBD") -> str:
    for line in text.splitlines():
        if line.strip().lower().startswith(prefix.lower()):
            return line.split(":", 1)[-1].strip().strip("* ")
    return default


def load_template(name: str, fallback: str | None = None) -> str:
    path = ROOT / "templates" / name
    if path.exists():
        return path.read_text(encoding="utf-8")
    if fallback is not None:
        return fallback
    raise FileNotFoundError(path)


def render_template(template: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    return template


def bullet(items: list[str], empty: str = "- None.") -> str:
    return "\n".join(f"- {item}" for item in items) if items else empty


SESSION_LOG_MAX_LINES = 300


def append_session_log(workspace: Path, title: str, lines: list[str]) -> None:
    log_path = workspace / ".ai" / "SESSION_LOG.md"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(f"- {line}" for line in lines)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(f"\n## {date.today().isoformat()} - {title}\n\n{body}\n")
    # Per-command diary blocks accumulate forever; MEMORY.md and HANDOFF.md are
    # the sources of truth, so the log keeps a bounded tail only.
    try:
        kept = log_path.read_text(encoding="utf-8").splitlines()
        if len(kept) > SESSION_LOG_MAX_LINES:
            log_path.write_text("\n".join(kept[-SESSION_LOG_MAX_LINES:]) + "\n", encoding="utf-8")
    except OSError:
        pass


def console_utf8() -> None:
    """Let this process print product text on a cp1252 console.

    `loop` sets PYTHONIOENCODING for the scripts it launches; this covers running a
    script directly, which is what the skills' documented `python scripts/x.py` lines
    do. Replacement is deliberate - a mangled character beats a crashed command.
    """
    import sys

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def config_path() -> Path:
    """Registry location: global ~/.loop-engineer/data/registry/workspaces.json.

    A legacy `.loop-workspaces.json` at the tool repo root is honored read-only
    when the global registry doesn't exist yet. New writes always go global -
    the tool repo is never a write target (save_config creates the parent dir).
    """
    global_registry = registry_path()
    if global_registry.exists():
        return global_registry
    legacy = ROOT / ".loop-workspaces.json"
    if legacy.exists():
        return legacy
    return global_registry


def load_config() -> dict:
    path = config_path()
    if not path.exists():
        return {"current": None, "workspaces": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_config(config: dict) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def resolve_workspace(workspace: str | None = None) -> Path:
    """Resolve the product workspace.

    One workspace per product: the folder the agent runs in. An explicit
    `--workspace` path wins; otherwise the current working directory is the
    workspace. There is no global/local detection and no registry lookup -
    product state (plan/, memories/, TASKS.yml, ...) lives directly in that
    folder.
    """
    if workspace:
        return Path(workspace).expanduser().resolve()
    return Path.cwd().resolve()


def normalize_path(path_value: str) -> str:
    """A path as posix, relative to the app root when it is inside it.

    `setup_loop_engine` and `workspace_registry` each carried a byte-identical copy,
    both importing `ROOT` from here - so this was already the shared module, minus the
    function.
    """
    path = Path(path_value)
    if path.is_absolute():
        try:
            return path.resolve().relative_to(ROOT).as_posix()
        except ValueError:
            return path.resolve().as_posix()
    return path.as_posix()
