#!/usr/bin/env python3
"""Pre-tool hook: in an unattended run, nothing irreversible leaves the machine.

The runner (`loop run <job>`) delivers the run's own branch itself and parks every other
irreversible step for a person (scripts/unattended.py). Inside the run this hook is the
hard stop: a push, a merge, a publish, a deploy, a GitHub write, a data delete, Loop's own
approvals, an edit to the files that leash the run, and a write outside the run's worktree
are refused with exit 2.

It reads the shell text, not the intent, so it fails closed: while unattended, a command
it cannot read with confidence, a command whose name is only known at run time, and a
crash of the hook itself are all refusals. With a person watching it stays out of the
way: it refuses only a force-push, a remote branch delete and a history rewrite (what a
person cannot undo from their own machine) and reports bulk deletes and bulk rewrites on
stderr.

What it cannot see is a program the agent writes to disk and then runs. So the runner
does not hand the agent push or deploy credentials: it strips every secret-named variable
but the one its tool needs to start, the ssh agent socket, askpass programs and git
config passed down by environment, and turns git's credential helpers off. This hook
narrows the path, the missing credential closes it. What the runner cannot strip is what
the machine itself signs in with (an unencrypted ssh key, a keyring login); branch
protection on the default branch is the backstop for those.

The host runs this file with `python -I -S`: no user site folder, no `.pth` file and no
current folder on the import path.

The hook runs on every shell, edit and MCP call, attended too, so this file answers the
common attended call itself before anything heavy loads: when no run is marked unattended,
an edit, a read, an MCP call, and a shell command that names none of the programs the
attended rules act on are allowed at once. Everything else goes to the rules in
`_unattended_guard_rules.py`, an imported module so Python reuses its compiled bytecode.
The payload is read here rather than through `hook_io`, and parsed with the C scanner that
`json.loads` itself drives, because importing `json` (which imports `re`) or `pathlib` costs
more than this whole shortcut.
"""

from __future__ import annotations

import os
import sys

EDIT_TOOLS = {"edit", "write", "multiedit", "notebookedit", "str_replace_based_edit_tool", "str_replace_editor",
              "apply_patch", "edit_file", "search_replace", "delete_file", "create_file", "write_file", "delete"}
READ_TOOLS = {"read", "glob", "grep", "ls", "list", "view", "webfetch", "websearch", "todowrite", "todoread", "task",
              "notebookread", "read_file", "list_dir", "codebase_search", "grep_search", "file_search", "exitplanmode"}

ENV_FLAG = "LOOP_UNATTENDED"  # unattended.ENV_FLAG
SESSION_META = (".loop", "session.json")  # unattended.SESSION_META
RULES = "_unattended_guard_rules"

# The programs and words the attended rules act on. A shell command that names none of them
# gets no verdict and no note with a person watching, so it needs no parsing.
ATTENDED_WORDS = frozenset("""rm rmdir rd ri del erase remove sed gsed drop truncate delete pwsh powershell aws
gsutil gcloud az docker podman nerdctl compose kubectl oc psql mysql mariadb sqlite3 sqlite mongosh mongo dropdb
mysqladmin""".split())
GIT_WORDS = frozenset({"git", "hub"})
GIT_ACTS = frozenset({"push", "send", "http", "filter", "replace", "clean", "reset", "branch", "stash"})
ESCAPES = str.maketrans("", "", "'\"\\`^\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f")
# PowerShell escapes that become whitespace, which the rules strip from a program name.
PS_BLANKS = ("`n", "`t", "`0")


def _utf8_streams() -> None:
    """Hosts send UTF-8; a Windows pipe defaults to the ANSI code page, which can fail on it."""
    for stream, errors in ((sys.stdin, "replace"), (sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):
        try:
            stream.reconfigure(encoding="utf-8", errors=errors)
        except (AttributeError, ValueError, OSError):
            pass


class _Decoder:
    """The settings `json.loads` hands its scanner by default."""

    def __init__(self) -> None:
        self.strict = True
        self.object_hook = self.object_pairs_hook = None
        self.parse_float, self.parse_int = float, int
        self.parse_constant = {"-Infinity": float("-inf"), "Infinity": float("inf"), "NaN": float("nan")}.__getitem__
        self.memo: dict = {}


def _skip_blanks(text: str, at: int) -> int:
    while at < len(text) and text[at] in " \t\n\r":
        at += 1
    return at


def loads(text: str):
    """`json.loads(text)` for a str, without importing `json`; ValueError on bad JSON as json.loads does."""
    try:
        import _json

        scan = _json.make_scanner(_Decoder())
    except (ImportError, AttributeError, TypeError):
        import json

        return json.loads(text)
    if text.startswith("﻿"):
        raise ValueError("Unexpected UTF-8 BOM")
    try:
        value, end = scan(text, _skip_blanks(text, 0))
    except StopIteration:
        raise ValueError("Expecting value") from None
    if _skip_blanks(text, end) != len(text):
        raise ValueError("Extra data")
    return value


def _payload() -> dict:
    try:
        data = loads(sys.stdin.read() or "{}")
    except Exception:  # noqa: BLE001 - an unreadable payload is an empty one; unattended, the rules refuse it
        return {}
    return data if isinstance(data, dict) else {}


def _session_mode(path: str) -> bool:
    """Whether a session file names any mode: over-reads `unattended.is_unattended`, never under-reads it."""
    try:
        with open(path, "rb") as handle:
            meta = loads(handle.read().decode("utf-8", "replace").lstrip("﻿"))
    except (OSError, ValueError):
        return False
    return isinstance(meta, dict) and bool(meta.get("mode"))


def maybe_unattended(data: dict) -> bool:
    """False only when no run can be unattended here: the same places `detect` reads, read more loosely."""
    if os.environ.get(ENV_FLAG, "").strip():
        return True
    roots = data.get("workspace_roots")
    seen: set[str] = set()
    for raw in (data.get("cwd"), *(roots if isinstance(roots, list) else []), os.environ.get("CLAUDE_PROJECT_DIR"),
                os.getcwd()):
        if not raw:
            continue
        for folder in {os.path.abspath(str(raw)), os.path.realpath(str(raw))}:
            while folder not in seen:
                seen.add(folder)
                for candidate in (folder, os.path.join(folder, ".loop-engineer")):
                    if _session_mode(os.path.join(candidate, *SESSION_META)):
                        return True
                parent = os.path.dirname(folder)
                if parent == folder:
                    break
                folder = parent
    return False


def _words(text: str) -> set[str]:
    """Every word the text could name once quotes and escapes are gone, and every word as written."""
    low = text.lower()
    joined = low
    for mark in ("\\", "`", "^"):
        joined = joined.replace(mark + "\r\n", "").replace(mark + "\n", "")
    for blank in PS_BLANKS:
        joined = joined.replace(blank, " ")
    out: set[str] = set()
    for variant in (low, joined.translate(ESCAPES)):
        out.update("".join(c if c.isalnum() else " " for c in variant).split())
    return out


def _tool_input(data: dict) -> dict:
    tool_input = data.get("tool_input")
    if isinstance(tool_input, str):
        try:
            tool_input = loads(tool_input)
        except ValueError:
            tool_input = {}
    return tool_input if isinstance(tool_input, dict) else {}


def quiet_when_attended(data: dict) -> bool:
    """True when the attended rules have nothing to say about this call: no verdict and no note."""
    tool = str(data.get("tool_name") or "").lower()
    if tool.startswith(("mcp__", "mcp:", "mcp_")) or tool in EDIT_TOOLS or tool in READ_TOOLS:
        return True
    command = _tool_input(data).get("command")
    if isinstance(command, list):
        text = " ".join(str(part) for part in command)
    else:
        text = str(command) if command else str(data.get("command") or "")
    if "$'" in text:
        return False
    words = _words(text)
    return not (words & ATTENDED_WORDS or (words & GIT_WORDS and words & GIT_ACTS))


def _rules():
    here = os.path.dirname(os.path.realpath(__file__))
    if here not in sys.path:
        sys.path.append(here)  # after the standard library: nothing planted here shadows a standard module
    import _unattended_guard_rules

    return _unattended_guard_rules


def __getattr__(name: str):
    """The rules' names (`decide`, `detect`, `LEASH_PATTERNS`, ...) read through this module."""
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(_rules(), name)


def is_leash_path(path, root=None) -> bool:
    """Public: whether a repository path is one of the files that leash unattended runs.

    The runner refuses to deliver a branch whose diff touches one, so the hook and the
    runner read one list (`LEASH_PATTERNS`, in the rules module).
    """
    return _rules().is_leash_path(path, root)


def _broken(data: dict, exc: Exception) -> int:
    """The rules would not load: a person's work goes on, an unattended run stops."""
    try:
        watched = not maybe_unattended(data)
    except Exception:  # noqa: BLE001 - cannot tell: treat the run as unattended
        watched = False
    if watched:
        return 0
    print(f"Loop guard: the guard hook failed ({type(exc).__name__}); an unattended run does not proceed past a "
          "broken guard", file=sys.stderr)
    return 2


def main() -> int:
    _utf8_streams()
    data = _payload()
    try:
        if quiet_when_attended(data) and not maybe_unattended(data):
            return 0
    except Exception:  # noqa: BLE001 - whatever this shortcut cannot rule out, the rules decide
        pass
    try:
        rules = _rules()
    except Exception as exc:  # noqa: BLE001 - see _broken
        return _broken(data, exc)
    return rules.verdict(data)


if __name__ == "__main__":
    raise SystemExit(main())
