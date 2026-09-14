"""Shared workspace helpers for Loop Engineering OS scripts."""

from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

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
        except Exception as _degraded_exc:
            _degraded_note("workspace_utils.console_utf8", _degraded_exc)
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


WORKSPACE_DIRNAME = ".loop-engineer"


def _is_initialized_workspace(path: Path) -> bool:
    return (path / "plan" / "main_plan.md").is_file()


def find_workspace(start: Path) -> Path | None:
    """The nearest initialized workspace at or above `start`, or None.

    A folder is a workspace when it holds `plan/main_plan.md`. A folder whose
    `.loop-engineer/` child holds one resolves to that child - the layout a product
    with sibling application repos uses (`Product/.loop-engineer`).

    Resolving to the bare working directory is what seeded a false template plan at
    a real product's root: the agent ran in `Product/`, the plan lived in
    `Product/.loop-engineer/`, and session-start initialized a second, empty product
    beside it. The search stops at the user's home folder and never treats the Loop
    home (`~/.loop-engineer`, which holds the app, not a product) as a workspace.
    """
    try:
        from loop_home import loop_home

        excluded = {loop_home().resolve()}
    except Exception:  # noqa: BLE001 - no loop home yet; nothing to exclude
        excluded = set()
    home = Path.home().resolve()
    start = start.resolve()
    chain = [start, *start.parents]
    for candidate in chain:
        for option in (candidate, candidate / WORKSPACE_DIRNAME):
            if option.resolve() in excluded:
                continue
            if _is_initialized_workspace(option):
                return option.resolve()
        if candidate == home:
            break
    return None


def resolve_workspace(workspace: str | None = None) -> Path:
    """Resolve the product workspace.

    Order: an explicit `--workspace` path, then `LOOP_WORKSPACE`, then the nearest
    initialized workspace at or above the working directory (see `find_workspace`),
    then the working directory itself - which is where a brand-new product starts.
    Product state (plan/, memories/, TASKS.yml, ...) lives directly in that folder.
    """
    if workspace:
        return Path(workspace).expanduser().resolve()
    env = os.environ.get("LOOP_WORKSPACE", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    cwd = Path.cwd().resolve()
    return find_workspace(cwd) or cwd


def has_loop_state(path: Path) -> bool:
    """Whether a folder already carries any Loop state at all."""
    return any(
        (path / marker).exists()
        for marker in ("plan", "memories", "TASKS.yml", "CONTEXT.md", "HANDOFF.md")
    )


# MSYS (Git Bash on Windows) rewrites any argument that starts with `/` into a Windows
# path: `--command /develop-product` arrives as `C:/Program Files/Git/develop-product`.
# Seven of eight sessions on a real workspace were recorded that way, and every branch
# keyed on the command name - plan bootstrap, feature reconcile, build slicing - missed.
_DRIVE_PATH = re.compile(r"^[A-Za-z]:/")


def normalize_command(value: str | None) -> str | None:
    """`/name` for a slash command however the shell mangled it.

    Leaves `$skill` (Codex) alone, adds a missing leading slash, and reduces a
    path-converted command to its last path segment. The converted path itself can
    contain spaces (`C:/Program Files/Git/...`), so the drive-letter form is reduced
    before any split on whitespace; trailing text after the command is kept.
    """
    if value is None:
        return None
    raw = str(value).strip()
    if not raw or raw.startswith("$"):
        return raw
    text = raw.replace("\\", "/")
    if _DRIVE_PATH.match(text):
        text = text.rsplit("/", 1)[-1]
    head, sep, tail = text.partition(" ")
    if "/" in head.strip("/"):
        head = head.rstrip("/").rsplit("/", 1)[-1]
    head = "/" + head.lstrip("/")
    return head + sep + tail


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
