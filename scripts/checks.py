#!/usr/bin/env python3
"""Registered checks: `plan/CHECKS.json`, the rule-to-enforcer table as data (F1, the correction ratchet).

A correction seen twice becomes a deterministic check whose message names the fix, not another rules line
(skills/hookify-rules/enforcement-ladder.md). Each entry:

    {"id": "<slug>", "rule": "<one line>", "class": "<correction class or ''>",
     "command": "<shell command run from the code root>", "mode": "lines|exit", "key_regex": "<optional>",
     "level": 1-5, "enforcer_files": ["<repo paths>"], "baseline": "checks/<id>.baseline",
     "status": "proposed|accepted", "accepted_hash": "<sha256 or ''>", "accepted_by": "<pending act id or ''>",
     "proven_on": {"revert": "<sha>", "ledger": "<V- id>"}}

- `lines`: every non-empty stdout line is one violation, keyed by the line or `key_regex` group 1. Exit 0 is a
  normal run, and so is exit 1 with nothing on stderr (grep's "nothing found"); any other exit, or exit 1 with
  output on stderr (a crashed script), means the check could not run. `exit`: exit 0 passes, exit 1 is the
  check firing, and any other exit (2, 126, 127, ...) means it could not run. There is no baseline. A check
  that could not run never reads as a pass.
- The ratchet: `checks/<id>.baseline` (beside plan/, in the workspace) holds the sorted keys that already
  existed, one per line. Only keys beyond it fail, counted with repeats. A baseline holding a key the same
  file at git HEAD lacks has grown, which is itself a failure: baselines only shrink.
- The hash: sha256 over the command, mode, key_regex and the bytes of each enforcer file (repo paths, CRLF
  read as LF so a checkout's line endings never change it). An accepted check whose hash moved blocks with
  "changed since it was accepted: propose it again".
- Acceptance (FD2): `loop checks prove` records a `check-proof` ledger row (revert, head, fresh and touch must
  pass; the row seals the baseline's sorted keys as a sha256 and a count); `loop checks propose` parks a
  `check-accept` action bound to the hash and that seal; one `loop pending approve <act>` by a person accepts it
  (refused unattended, refused if the hash moved since the proposal, and refused if the baseline gained a key
  the proof did not run with). An agent never accepts its own check.
- `loop check` (constraints.check) runs every registered check: for an accepted one a new violation, a
  failure, a grown baseline or a moved hash is `high` and blocks; for a proposed one the same is `low`. A check
  accepted at git HEAD stays in force until a commit changes it: dropped, un-accepted or changed in the
  working tree is `high`.
- `delivery_findings(worktree, base, home=...)`: why a scheduled run's branch must not leave the machine, read
  against the base commit's registry, each one `tampering` (a safety event) or `failing` (an ordinary
  refusal). The base's command runs in a scratch checkout of the branch's HEAD commit, from the code root the
  main workspace's config names, with a scrubbed environment; a branch that touches a check's trusted zone
  (its enforcer files, their folders, a top-level file that can stand in for the program) never runs it.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path, PurePosixPath

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

REGISTRY = "plan/CHECKS.json"
BASELINES = "checks"
MODES = ("lines", "exit")
STATUSES = ("proposed", "accepted")
ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
ACTION = "check-accept"
PROOF = "check-proof"
# Every proof passes these; each `ok` patch given must pass too, but `ok` itself is optional.
REQUIRED_SCENARIOS = ("revert", "head", "fresh", "touch")
# lines mode: 0 is a normal run, and 1 is one only with nothing on stderr (grep's "nothing found").
LINES_OK = (0, 1)
# exit mode: 0 passes and 1 is the check firing; anything else could not run.
EXIT_OK = (0, 1)
TIMEOUT = 600
SHOWN = 3
GIT_REDIRECTS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE")
# Fields that are bookkeeping, not enforcement: a branch may update them on an accepted check.
BOOKKEEPING = ("proven_on",)
# What `loop check` holds the working tree to, for a check accepted at git HEAD (with the baseline path).
ENFORCING = ("command", "mode", "key_regex", "enforcer_files")
# The two kinds of delivery finding: tampering is a safety event (and so a HOLD), failing an ordinary refusal.
TAMPERING = "tampering"
FAILING = "failing"
# touch: one blank line in every tracked text file under the code root; bigger files are skipped, and past the
# cap the scenario fails.
TOUCH_MAX_FILES = 20000
TOUCH_MAX_BYTES = 1024 * 1024
BOM = b"\xef\xbb\xbf"
# Git-ignored folders of installed tools in the main code root, linked into a scratch worktree so a check that
# runs the project's own tools can run there (`.loop/dev_config.json` "checks": {"tool_dirs": [...]}).
TOOL_DIRS = ("node_modules", ".venv", "venv")
# Scratch worktrees live under the OS temp folder: prove's, and delivery's. One a killed run left is removed by
# the next prove once it is a day old, long after any live check (TIMEOUT) has finished with it.
SCRATCH_PREFIXES = ("loop-prove-", "loop-deliver-")
STALE_AFTER_S = 24 * 3600
# A proof's seal lists a short digest per baseline key up to this many keys, so an approval can tell a shrunk
# baseline from a grown one. A larger baseline is sealed by its sha256 alone, which keeps the ledger row small:
# any change to it then needs a new proof.
SEAL_KEYS_MAX = 1000
REMOVE_BACKOFF_S = (0.2, 0.5, 1.0)
LINKS = "links.txt"
# A top-level file of the code root with one of these suffixes can stand in for the command's program (cmd.exe
# and PowerShell look in the current folder) or a Python module (`python -m` puts the current folder first).
SHADOW_SUFFIXES = (".py", ".pyc", ".pyw", ".pyd", ".so", ".bat", ".cmd", ".exe", ".com", ".ps1")
STDLIB = frozenset(name.casefold() for name in getattr(sys, "stdlib_module_names", ()))
PYTHON_PROGRAM = re.compile(r"python[\w.]*|pythonw|py|pypy[\w.]*")


class CheckError(ValueError):
    """A check that cannot be read, proved, proposed, accepted or baselined, with the reason."""


# ---------------------------------------------------------------------------- git and paths


def _git(cwd: Path | str, *args: str, hooks: Path | None = None, timeout: float = 120) -> subprocess.CompletedProcess:
    pinned = ["-c", "core.fsmonitor=false", *(["-c", f"core.hooksPath={hooks.as_posix()}"] if hooks else [])]
    env = {key: value for key, value in os.environ.items() if key.upper() not in GIT_REDIRECTS}
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        return subprocess.run(["git", "-C", str(cwd), *pinned, *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", check=False, env=env,
                              stdin=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", f"git {args[0]} timed out after {timeout:.0f}s")
    except OSError as exc:
        return subprocess.CompletedProcess(args, 127, "", f"git could not start: {exc}")


def _safe_rel(value: object) -> str:
    """A relative path that stays inside its folder, in posix form, or ''."""
    raw = str(value or "").strip().replace("\\", "/")
    path = PurePosixPath(raw)
    if not raw or path.is_absolute() or ":" in path.parts[0] or any(part in ("..", "") for part in path.parts):
        return ""
    return path.as_posix()


def code_root(workspace: Path | str) -> Path:
    import verification

    return verification.code_root(Path(workspace))


def repo_top(workspace: Path | str) -> Path:
    """What enforcer paths are relative to: the code root's repository, or the code root outside git."""
    import verification

    root = code_root(workspace)
    return verification._git_top(root) or root.resolve()  # noqa: SLF001 - the ledger's own lookup


def baseline_rel(check: dict) -> str:
    return _safe_rel(check.get("baseline")) or f"{BASELINES}/{check.get('id')}.baseline"


# ---------------------------------------------------------------------------- the registry


def parse(text: str, where: str = REGISTRY) -> dict:
    """The registry from its text. A leading byte-order mark (Windows editors write one) is not part of it."""
    if isinstance(text, str) and text.startswith("\ufeff"):
        text = text[1:]
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise CheckError(f"{where} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("checks"), list):
        raise CheckError(f'{where} must be {{"version": 1, "checks": [...]}}')
    return data


def load(workspace: Path | str) -> dict:
    """The registry; an empty one when plan/CHECKS.json does not exist. Raises CheckError when unreadable."""
    path = Path(workspace) / REGISTRY
    if not path.is_file():
        return {"version": 1, "checks": []}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise CheckError(f"{REGISTRY} could not be read: {exc}") from exc
    return parse(text)


def save(workspace: Path | str, registry: dict) -> None:
    path = Path(workspace) / REGISTRY
    path.parent.mkdir(parents=True, exist_ok=True)
    newline = "\n"
    with contextlib.suppress(OSError):
        if b"\r\n" in path.read_bytes():
            newline = "\r\n"
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8", newline=newline)
    os.replace(temp, path)


def find(registry: dict, check_id: str) -> dict:
    for check in registry.get("checks") or []:
        if isinstance(check, dict) and check.get("id") == check_id:
            return check
    raise CheckError(f"no check {check_id!r} in {REGISTRY}")


def problems(check: object, registry: dict | None = None) -> list[str]:
    """Why an entry cannot run as written; [] when it can."""
    if not isinstance(check, dict):
        return ["an entry that is not a JSON object"]
    found: list[str] = []
    cid = check.get("id")
    if not isinstance(cid, str) or not ID.match(cid):
        found.append(f"id {cid!r} is not a slug (a-z, 0-9 and '-')")
    elif registry is not None and sum(1 for c in registry.get("checks") or [] if isinstance(c, dict)
                                      and c.get("id") == cid) > 1:
        found.append(f"id {cid} is used by more than one check")
    if not isinstance(check.get("rule"), str) or not check["rule"].strip():
        found.append("rule is empty: it is the line the error shows as the fix")
    if not isinstance(check.get("command"), str) or not check["command"].strip():
        found.append("command is empty")
    if check.get("mode") not in MODES:
        found.append(f"mode is {check.get('mode')!r}, not lines or exit")
    regex = check.get("key_regex", "")
    if regex not in (None, "") and not isinstance(regex, str):
        found.append("key_regex is not a string")
    elif regex:
        try:
            re.compile(regex)
        except re.error as exc:
            found.append(f"key_regex does not compile: {exc}")
    level = check.get("level")
    if not isinstance(level, int) or isinstance(level, bool) or not 1 <= level <= 5:
        found.append(f"level is {level!r}, not 1-5 (enforcement-ladder.md)")
    files = check.get("enforcer_files", [])
    if not isinstance(files, list) or any(not _safe_rel(item) for item in files):
        found.append("enforcer_files must be a list of repository paths inside the repository")
    if check.get("baseline") not in (None, "") and not _safe_rel(check.get("baseline")):
        found.append("baseline must be a path inside the workspace")
    if check.get("status") not in STATUSES:
        found.append(f"status is {check.get('status')!r}, not proposed or accepted")
    if not isinstance(check.get("class", ""), str):
        found.append("class is not a string")
    return found


def _usable(check: dict, registry: dict) -> dict:
    found = problems(check, registry)
    if found:
        raise CheckError(f"check {check.get('id')} is malformed: {'; '.join(found)}")
    return check


def check_hash(check: dict, top: Path) -> str:
    """sha256 over command, mode, key_regex and the bytes of each enforcer file (CRLF read as LF)."""
    digest = hashlib.sha256()
    for part in (check.get("command") or "", check.get("mode") or "", check.get("key_regex") or ""):
        digest.update(str(part).encode("utf-8") + b"\0")
    for rel in check.get("enforcer_files") or []:
        digest.update(str(rel).encode("utf-8") + b"\0")
        try:
            data = (top / _safe_rel(rel)).read_bytes().replace(b"\r\n", b"\n") if _safe_rel(rel) else None
        except OSError:
            data = None
        digest.update(hashlib.sha256(data).digest() if data is not None else b"\0missing\0")
    return digest.hexdigest()


def _key_digest(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _baseline_sha(keys: list[str]) -> str:
    return hashlib.sha256("".join(f"{key}\n" for key in sorted(keys)).encode("utf-8")).hexdigest()


def seal(keys: list[str]) -> dict:
    """A baseline as a proof records it: sha256 over its sorted keys (the bytes `loop checks baseline` writes),
    their count, and, up to SEAL_KEYS_MAX keys, a short digest per key, so an approval can tell a shrunk
    baseline from a grown one."""
    ordered = sorted(keys)
    sealed: dict = {"sha256": _baseline_sha(ordered), "count": len(ordered)}
    if len(ordered) <= SEAL_KEYS_MAX:
        sealed["keys"] = [_key_digest(key) for key in ordered]
    return sealed


def _unsealed(keys: list[str], sealed: dict) -> list[str]:
    """Keys (with repeats) the sealed baseline did not hold."""
    room = Counter(str(item) for item in (sealed.get("keys") or []))
    extra: list[str] = []
    for key in sorted(keys):
        digest = _key_digest(key)
        if room[digest] > 0:
            room[digest] -= 1
        else:
            extra.append(key)
    return extra


def binding(check_id: str, digest: str, sealed: dict | None = None) -> str:
    """What a check-accept approval covers: the check's hash and, from its proof, the baseline's seal."""
    from pending_writes import action_binding

    if sealed is None:
        return action_binding(ACTION, check_id, digest)
    return action_binding(ACTION, check_id, digest, str(sealed.get("sha256") or ""), str(sealed.get("count") or 0))


# ---------------------------------------------------------------------------- running a check


def _key(line: str, regex: re.Pattern | None) -> str:
    if regex is not None:
        match = regex.search(line)
        if match:
            key = (match.group(1) if regex.groups else match.group(0)) or ""
            return key.strip() or line
    return line


def _last_line(text: str) -> str:
    return next((line.strip() for line in reversed(text.splitlines()) if line.strip()), "")


def execute(check: dict, root: Path, *, env: dict | None = None, timeout: float = TIMEOUT) -> dict:
    """Run the check's command from `root`: {"exit", "keys" (sorted, repeats kept), "error", "output"}.

    `error` says the check could not run, which never reads as a pass: in lines mode any exit but 0, or 1 with
    output on stderr (a crashed script also exits 1); in exit mode any exit but 0 and 1."""
    try:
        proc = subprocess.run(check["command"], shell=True, cwd=str(root), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=env)
    except subprocess.TimeoutExpired:
        return {"exit": 124, "keys": [], "error": f"timed out after {timeout:.0f}s", "output": ""}
    except OSError as exc:
        return {"exit": 127, "keys": [], "error": f"could not start: {exc}", "output": ""}
    stdout, stderr = proc.stdout or "", proc.stderr or ""
    output = (stdout + stderr)[-1500:]
    code = proc.returncode
    if check.get("mode") == "exit":
        last = _last_line(stderr or stdout)
        error = "" if code in EXIT_OK else f"exit {code}" + (f": {last[:200]}" if last else "")
        return {"exit": code, "keys": [], "error": error, "output": output}
    error = ""
    if code not in LINES_OK or (code == 1 and stderr.strip()):
        last = _last_line(stderr or stdout)
        error = f"exit {code}" + (f": {last[:200]}" if last else "")
    regex = re.compile(check["key_regex"]) if check.get("key_regex") else None
    keys = sorted(_key(line.strip(), regex) for line in stdout.splitlines() if line.strip())
    return {"exit": code, "keys": keys, "error": error, "output": output}


def beyond(keys: list[str], baseline: list[str]) -> list[str]:
    """Keys not covered by the baseline, counting repeats: a second copy of a baselined site is new."""
    return sorted((Counter(keys) - Counter(baseline)).elements())


def _keys(text: str) -> list[str]:
    if text.startswith("\ufeff"):
        text = text[1:]
    return [line.strip() for line in text.splitlines() if line.strip()]


def baseline_keys(workspace: Path | str, check: dict) -> list[str]:
    path = Path(workspace) / baseline_rel(check)
    try:
        return _keys(path.read_text(encoding="utf-8", errors="replace")) if path.is_file() else []
    except OSError:
        return []


def head_baseline(workspace: Path | str, check: dict, ref: str = "HEAD") -> list[str] | None:
    """The baseline as committed at `ref`, or None when that commit has no such file (or no repository)."""
    shown = _git(workspace, "show", f"{ref}:./{baseline_rel(check)}")
    return _keys(shown.stdout) if shown.returncode == 0 else None


def write_keys(path: Path, keys: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{key}\n" for key in sorted(keys)), encoding="utf-8", newline="\n")


def commit_line(check_id: str, check: dict | None = None, verb: str = "accept") -> str:
    """One command, run from the workspace, that commits the registry and the check's baseline together."""
    paths = [REGISTRY, *([baseline_rel(check)] if isinstance(check, dict) and check.get("mode") == "lines" else [])]
    joined = " ".join(paths)
    return f'git add -- {joined} && git commit -m "chore(checks): {verb} {check_id}" -- {joined}'


# ---------------------------------------------------------------------------- loop check


def _head_accepted(workspace: Path) -> dict[str, dict]:
    """The checks plan/CHECKS.json marks accepted as committed at git HEAD: they stay in force until a commit
    changes them. {} when HEAD has no registry (or there is no repository); an unreadable one is noted."""
    shown = _git(workspace, "show", f"HEAD:./{REGISTRY}")
    if shown.returncode != 0:
        return {}
    try:
        registry = parse(shown.stdout, f"{REGISTRY} at git HEAD")
    except CheckError as exc:
        from degraded import note

        note("checks.head", exc)
        return {}
    return {c["id"]: c for c in registry["checks"]
            if isinstance(c, dict) and c.get("status") == "accepted" and isinstance(c.get("id"), str)}


def _field(check: dict, key: str) -> object:
    value = check.get(key)
    if value in (None, ""):
        return [] if key == "enforcer_files" else ""
    return value


def _loosened(check: object, head: dict) -> list[str]:
    """How the working tree's entry falls short of the one accepted at git HEAD; [] when it holds."""
    if not isinstance(check, dict):
        return [f"is missing from {REGISTRY}"]
    found: list[str] = []
    if check.get("status") != "accepted":
        found.append(f"is marked {check.get('status') or 'with no status'}, not accepted")
    fields = [key for key in ENFORCING if _field(check, key) != _field(head, key)]
    if baseline_rel(check) != baseline_rel(head):
        fields.append("baseline path")
    if fields:
        found.append(f"has a different {', '.join(fields)}")
    return found


def _reaccepted(workspace: Path, check: dict, head: dict, digest: str) -> bool:
    """A person accepted this version since HEAD: the entry names a check-accept approval, done, at its current
    hash, that is not the one HEAD names. Its differences from HEAD are then theirs to commit, not a loosening."""
    act = str(check.get("accepted_by") or "")
    if check.get("status") != "accepted" or check.get("accepted_hash") != digest or not act \
            or act == str(head.get("accepted_by") or ""):
        return False
    try:
        import pending_writes

        record = pending_writes._load_action(workspace, act)  # noqa: SLF001 - one record by id
    except Exception:  # noqa: BLE001 - no readable approval is no approval
        return False
    return (record.get("action") == ACTION and record.get("subject") == check.get("id")
            and record.get("status") == "done" and f"hash:{digest}" in (record.get("evidence") or []))


def _row(cid: str, status: str, rule: str, mode: str) -> dict:
    return {"id": cid, "status": status, "severity": "low" if status == "proposed" else "high", "rule": rule,
            "mode": mode, "new": [], "grown": [], "error": "", "exit": None, "hash_changed": False, "malformed": [],
            "baseline": "", "baselined": 0, "head": [], "missing": False, "uncommitted_baseline": 0}


def results(workspace: Path | str) -> list[dict]:
    """One result per registered check, as it stands in the working tree, held to what git HEAD accepted."""
    workspace = Path(workspace)
    try:
        registry = load(workspace)
    except CheckError as exc:
        return [{"id": "", "status": "", "severity": "high", "rule": "", "blocking": [str(exc)], "new": [],
                 "grown": [], "error": str(exc), "exit": None, "hash_changed": False, "registry": True}]
    accepted_at_head = _head_accepted(workspace)
    rows: list[dict] = []
    if not registry["checks"] and not accepted_at_head:
        return rows
    root, top = code_root(workspace), repo_top(workspace)
    has_head = bool(accepted_at_head) or _git(workspace, "rev-parse", "--verify", "--quiet",
                                              "HEAD^{commit}").returncode == 0
    seen: set[str] = set()
    for check in registry["checks"]:
        entry = check if isinstance(check, dict) else {}
        cid = str(entry.get("id") or "") or "?"
        status = str(entry.get("status") or "")
        row = _row(cid, status, str(entry.get("rule") or ""), str(entry.get("mode") or ""))
        rows.append(row)
        if isinstance(entry.get("id"), str):
            seen.add(entry["id"])
        row["malformed"] = problems(check, registry)
        digest = check_hash(entry, top) if entry else ""
        head = accepted_at_head.get(entry["id"]) if isinstance(entry.get("id"), str) else None
        held = head is not None and not (not row["malformed"] and _reaccepted(workspace, entry, head, digest))
        if held:
            row["head"] = _loosened(entry, head)
        if row["malformed"]:
            continue
        row["hash"] = digest
        row["hash_changed"] = status == "accepted" and check.get("accepted_hash") != digest
        result = execute(check, root)
        row["exit"], row["error"] = result["exit"], result["error"]
        if check["mode"] == "lines":
            row["baseline"] = baseline_rel(check)
            base = baseline_keys(workspace, check)
            row["baselined"] = len(base)
            row["new"] = [] if result["error"] else beyond(result["keys"], base)
            committed = head_baseline(workspace, check)
            if held and baseline_rel(head) != row["baseline"]:
                committed = head_baseline(workspace, head)  # growth is measured on the path HEAD accepted
            if committed is not None:
                row["grown"] = beyond(base, committed)
            elif status == "accepted" and base and has_head:
                row["uncommitted_baseline"] = len(base)
        row["failed"] = bool(row["error"] or row["new"] or (check["mode"] == "exit" and result["exit"] != 0))
        row["output"] = result["output"]
    for cid, head in accepted_at_head.items():
        if cid not in seen:
            row = _row(cid, "", str(head.get("rule") or ""), str(head.get("mode") or ""))
            row.update(head=_loosened(None, head), missing=True, severity="high")
            rows.append(row)
    return rows


def _listed(keys: list[str]) -> str:
    shown = "; ".join(key[:160] for key in keys[:SHOWN])
    return shown + (f"; and {len(keys) - SHOWN} more" if len(keys) > SHOWN else "")


def findings(workspace: Path | str, rows: list[dict] | None = None) -> list[dict]:
    """`loop check` findings for every registered check: accepted ones `high`, proposed ones `low`, and one
    accepted at git HEAD held to it (`high`). `rows` are results() already taken, so a caller that has them
    does not run every check twice."""
    from constraints import _finding

    out: list[dict] = []
    for row in results(workspace) if rows is None else rows:
        if row.get("registry"):
            out.append(_finding("checks-registry", "high", REGISTRY, row["error"],
                                "Repair plan/CHECKS.json; every accepted check stays in force."))
            continue
        cid, severity, rule = row["id"], row["severity"], row["rule"]
        name = f"check:{cid}"
        for what in row.get("head") or []:
            out.append(_finding(name, "high", REGISTRY,
                                f"check {cid} is accepted at git HEAD, and in the working tree it {what}: an accepted "
                                "check stays in force until a person accepts the change",
                                f"Restore its entry (`git checkout HEAD -- {REGISTRY}`), or prove and propose the "
                                f"change (`loop checks prove {cid} --revert <sha> --fresh <patch>`, then `loop checks "
                                f"propose {cid}`) and have a person approve it. Rule: {rule}"))
        if row.get("missing"):
            continue
        waits = "" if severity == "high" else " (proposed: it reports until a person accepts it)"
        fix = f"Fix: {rule}{waits}" if rule else f"Fix the check{waits}"
        if row["malformed"]:
            out.append(_finding(name, severity, REGISTRY, f"check {cid} is malformed: {'; '.join(row['malformed'])}",
                                f"Correct its entry in {REGISTRY}{waits}."))
            continue
        if row["hash_changed"]:
            out.append(_finding(name, severity, REGISTRY,
                                f"check {cid} changed since it was accepted: propose it again (rule: {rule})",
                                f"`loop checks prove {cid} --revert <sha> --fresh <patch>`, then `loop checks propose "
                                f"{cid}`; a person approves it."))
        if row["error"]:
            out.append(_finding(name, severity, REGISTRY, f"check {cid} could not run ({row['error']})",
                                f"Fix the command or the tool it needs; `loop checks run` shows the output. {fix}"))
        elif row["new"]:
            out.append(_finding(name, severity, row["new"][0][:160],
                                f"{len(row['new'])} new violation(s) of check {cid}: {_listed(row['new'])}", fix))
        elif row["mode"] == "exit" and row.get("exit") not in (None, 0):
            tail = next((line.strip() for line in reversed(str(row.get("output") or "").splitlines()) if line.strip()), "")
            out.append(_finding(name, severity, REGISTRY,
                                f"check {cid} fails (exit {row['exit']})" + (f": {tail[:200]}" if tail else ""), fix))
        if row["grown"]:
            out.append(_finding(name, severity, row["baseline"],
                                f"baseline of check {cid} grew by {len(row['grown'])} key(s) over git HEAD: "
                                f"{_listed(row['grown'])}; baselines only shrink",
                                f"{fix}; then restore it: `git checkout -- {row['baseline']}`."))
        if row.get("uncommitted_baseline"):
            out.append(_finding(name, "medium", row["baseline"],
                                f"commit `{row['baseline']}` with `{REGISTRY}`, or every delivery will count its "
                                f"{row['uncommitted_baseline']} existing sites as new",
                                f"From the workspace: {commit_line(cid, {'mode': 'lines', 'baseline': row['baseline'], 'id': cid}, 'baseline')}"))
    return out


# ---------------------------------------------------------------------------- scratch worktrees


class _Scratch:
    """A scratch worktree: `holder` (the temp folder), `wt` (the checkout), `hooks` (an empty hooks folder)."""

    def __init__(self, holder: Path) -> None:
        self.holder = holder
        self.wt = holder / "wt"
        self.hooks = holder / "no-hooks"


def _rmtree(path: Path) -> None:
    """Remove a scratch folder, read-only files included (git marks its pack files read-only on Windows). It
    never follows a link or a junction. Whoever calls it checks what is left."""
    def unlock(func, target, _exc):
        with contextlib.suppress(OSError):
            os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
            func(target)

    with contextlib.suppress(OSError):
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=unlock)
        else:  # pragma: no cover - older interpreters
            shutil.rmtree(path, onerror=unlock)


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        isjunction = getattr(os.path, "isjunction", None)
        if isjunction is not None and isjunction(path):
            return True
        attributes = getattr(os.lstat(path), "st_file_attributes", 0)
        return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
    except OSError:
        return False


def _unlink(path: Path) -> bool:
    """Remove a link (a symlink, or a junction on Windows) and never what it points at: os.unlink, else
    os.rmdir for a junction. True when no link is left there."""
    if not os.path.lexists(path) or not _is_link(path):
        return True
    for remove in (os.unlink, os.rmdir):
        with contextlib.suppress(OSError):
            remove(path)
        if not os.path.lexists(path):
            return True
    return False


def _unlink_recorded(holder: Path) -> bool:
    """Every tool link this scratch folder made (listed in links.txt before it was made); True when none is left."""
    try:
        listed = (holder / LINKS).read_text(encoding="utf-8").splitlines()
    except OSError:
        return True
    inside = os.path.normcase(os.path.abspath(holder)) + os.sep
    links = [Path(line.strip()) for line in listed
             if line.strip() and os.path.normcase(os.path.abspath(line.strip())).startswith(inside)]
    return all([_unlink(link) for link in links])  # every one tried, not only up to the first that stays


def _remove_scratch(top: Path, holder: Path) -> bool:
    """Remove a scratch folder: its tool links first, so nothing walks into the main checkout through one, then
    the worktree, retried with a short back-off. False, with a degraded note naming the folder, when it stays."""
    from degraded import note

    if not _unlink_recorded(holder):
        note("checks.scratch", OSError(f"{holder} still links a tool folder of the main checkout, so it was left"))
        return False
    hooks = holder / "no-hooks"
    _git(top, "worktree", "remove", "--force", str(holder / "wt"), hooks=hooks if hooks.is_dir() else None)
    for delay in (0.0, *REMOVE_BACKOFF_S):
        if not holder.exists():
            break
        if delay:
            time.sleep(delay)
        _rmtree(holder)
    _git(top, "worktree", "prune")
    if holder.exists():
        note("checks.scratch", OSError(f"{holder} could not be removed (a process may still hold it)"))
        return False
    return True


def sweep_stale(top: Path, *, now: float | None = None) -> list[Path]:
    """Scratch worktrees a killed prove or delivery left: `git worktree prune`, then remove every registered
    worktree under <tempdir>/loop-prove-* (or loop-deliver-*) older than a day. What is still left."""
    _git(top, "worktree", "prune")
    temp = os.path.normcase(str(Path(tempfile.gettempdir()).resolve()))
    moment = time.time() if now is None else now
    left: list[Path] = []
    for line in _git(top, "worktree", "list", "--porcelain").stdout.splitlines():
        if not line.startswith("worktree "):
            continue
        try:
            holder = Path(line[len("worktree "):].strip()).resolve().parent
        except OSError:
            continue
        if not holder.name.startswith(SCRATCH_PREFIXES) or os.path.normcase(str(holder.parent)) != temp:
            continue
        try:
            age = moment - holder.stat().st_mtime
        except OSError:
            continue
        if age >= STALE_AFTER_S and not _remove_scratch(top, holder):
            left.append(holder)
    return left


@contextlib.contextmanager
def _scratch(top: Path, head: str, prefix: str = SCRATCH_PREFIXES[0]):
    """A detached worktree at `head` under the OS temp folder, removed (and pruned) whatever happens."""
    scratch = _Scratch(Path(tempfile.mkdtemp(prefix=prefix)).resolve())
    scratch.hooks.mkdir()
    try:
        made = _git(top, "worktree", "add", "--detach", str(scratch.wt), head, hooks=scratch.hooks)
        if made.returncode != 0:
            raise CheckError(f"git worktree add failed: {made.stderr.strip()[-300:]}")
        yield scratch
    finally:
        _remove_scratch(top, scratch.holder)


def tool_dirs(root: Path, home: Path) -> list[str]:
    """The installed-tool folders to link into a scratch worktree: each name in the main workspace's
    `.loop/dev_config.json` "checks": {"tool_dirs": [...]} (default node_modules, .venv and venv) that exists in
    the main code root `root` and git ignores there. A tracked folder is in every checkout already."""
    out: list[str] = []
    for name in configured_tool_dirs(home):
        if name in out or not (root / name).is_dir():
            continue
        if _git(root, "check-ignore", "-q", "--", name).returncode == 0:
            out.append(name)
    return out


def configured_tool_dirs(home: Path) -> list[str]:
    import verification

    section = verification._dev_config(Path(home), Path(home)).get("checks")  # noqa: SLF001 - the one config reader
    names = section.get("tool_dirs") if isinstance(section, dict) else None
    names = names if isinstance(names, list) else list(TOOL_DIRS)
    return [rel for rel in (_safe_rel(name) for name in names if isinstance(name, str)) if rel and rel != "."]


def _link(target: Path, link: Path) -> str:
    """Link `link` to the folder `target`: a junction on Windows, else a symlink. '' when made, else why not."""
    why: list[str] = []
    if os.name == "nt":
        try:
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
            return ""
        except (ImportError, AttributeError, OSError) as exc:
            why.append(f"junction: {exc}")
    try:
        os.symlink(target, link, target_is_directory=True)
        return ""
    except (OSError, NotImplementedError) as exc:
        why.append(f"symlink: {exc}")
    return "; ".join(why)


@contextlib.contextmanager
def _linked(scratch: _Scratch, source: Path, here: Path, names: list[str], tell):
    """The main code root's tool folders linked into `here` for one run of a check, and unlinked after it (before
    any checkout, clean or removal touches the scratch worktree). A folder that cannot be linked is skipped with
    a note."""
    made: list[Path] = []
    try:
        for name in names:
            link = here / name
            if os.path.lexists(link):
                tell(f"tool folder {name} not linked: the checkout already has {name}")
                continue
            link.parent.mkdir(parents=True, exist_ok=True)
            with (scratch.holder / LINKS).open("a", encoding="utf-8") as handle:
                handle.write(f"{link}\n")  # recorded first, so a cleanup after a crash still finds it
            failed = _link(source / name, link)
            if failed:
                tell(f"tool folder {name} not linked ({failed})")
                continue
            made.append(link)
        yield
    finally:
        for link in reversed(made):
            if not _unlink(link):
                from degraded import note

                note("checks.tools", OSError(f"could not remove the link {link}"))


# ---------------------------------------------------------------------------- prove


def proof(workspace: Path | str, check_id: str, digest: str) -> dict | None:
    """The newest check-proof row for this check at this hash, when it passed every scenario and sealed the
    baseline it ran with; else None."""
    import verification

    for row in reversed(verification.records(Path(workspace))):
        if row.get("kind") != PROOF or row.get("check") != check_id or row.get("hash") != digest:
            continue
        scenarios = row.get("scenarios") if isinstance(row.get("scenarios"), list) else []
        names = {item.get("name") for item in scenarios if isinstance(item, dict)}
        sealed = row.get("baseline")
        passed = (row.get("passed") is True and scenarios and set(REQUIRED_SCENARIOS) <= names
                  and all(isinstance(item, dict) and item.get("passed") is True for item in scenarios)
                  and isinstance(sealed, dict) and isinstance(sealed.get("sha256"), str))
        return row if passed else None
    return None


def _at(wt: Path, sha: str, hooks: Path) -> None:
    moved = _git(wt, "checkout", "--detach", "--force", sha, hooks=hooks)
    if moved.returncode != 0:
        raise CheckError(f"git checkout {sha[:12]} failed in the temp worktree: {moved.stderr.strip()[-300:]}")
    _git(wt, "clean", "-fdxq", hooks=hooks)


def _blank_line(data: bytes) -> bytes:
    """The file with one blank line at the top: after a byte-order mark, and after the first line when that is
    a `#!` line (or an XML declaration), so the file still means what it meant."""
    eol = b"\r\n" if b"\r\n" in data else b"\n"
    start = len(BOM) if data.startswith(BOM) else 0
    if data.startswith((b"#!", b"<?xml"), start):
        end = data.find(b"\n", start)
        return data + eol + eol if end == -1 else data[:end + 1] + eol + data[end + 1:]
    return data[:start] + eol + data[start:]


def _touch(root: Path) -> tuple[int, str]:
    """One blank line in every tracked text file under `root`: a key that moves with a line number fails.
    Binary files, links and files over TOUCH_MAX_BYTES are skipped. (files touched, '' or why it failed)."""
    listed = _git(root, "ls-files", "-z")
    if listed.returncode != 0:
        return 0, f"git ls-files failed: {listed.stderr.strip()[-200:]}"
    touched = 0
    for name in (item for item in listed.stdout.split("\0") if item):
        path = root / name
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > TOUCH_MAX_BYTES:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue
        if touched >= TOUCH_MAX_FILES:
            return touched, f"too many files to touch (more than {TOUCH_MAX_FILES} text files under the code root)"
        path.write_bytes(_blank_line(data))
        touched += 1
    return touched, ""


def _judge(check: dict, result: dict, baseline: list[str], want_fail: bool) -> tuple[bool, str]:
    """Whether a scenario went as it must. A check that could not run fails every scenario: revert and fresh
    need it to fire (new violations, or exit 1 in exit mode), never to crash."""
    if result["error"]:
        return False, f"could not run ({result['error']})"
    if check["mode"] == "exit":
        failed = result["exit"] != 0
        return failed == want_fail, f"exit {result['exit']}"
    new = beyond(result["keys"], baseline)
    detail = f"{len(new)} new violation(s): {_listed(new)}" if new else "no new violations"
    return bool(new) == want_fail, detail


def prove(workspace: Path | str, check_id: str, revert: str, *, fresh: list[str] | tuple = (),
          ok: list[str] | tuple = (), echo=None) -> dict:
    """Run the scenarios in a temp worktree and record a `check-proof` ledger row.

    revert: fails at the commit that held the mistake (new violations against the baseline); head: passes at
    HEAD; fresh (at least one): fails after each patch on HEAD; ok: passes after each; touch: passes after a blank
    line in every tracked text file under the code root (keys must not depend on line numbers). The check's
    current command and enforcer files are laid over every scenario, the main code root's installed-tool folders
    are linked in, and the command runs with the environment delivery gives it. The row seals the baseline.
    """
    import verification

    workspace = Path(workspace)
    say = echo or (lambda _line: None)
    registry = load(workspace)
    check = _usable(find(registry, check_id), registry)
    root, top = code_root(workspace), repo_top(workspace)
    if verification._git_top(root) is None:  # noqa: SLF001
        raise CheckError("prove needs the code in a git repository: it checks the commit that held the mistake")
    sweep_stale(top)
    sha = _git(top, "rev-parse", "--verify", "--quiet", f"{revert}^{{commit}}").stdout.strip()
    if not sha:
        raise CheckError(f"--revert {revert} does not name a commit in {top}")
    head = _git(top, "rev-parse", "--verify", "HEAD^{commit}").stdout.strip()
    if not head:
        raise CheckError(f"{top} has no HEAD commit")
    enforcers: dict[str, bytes] = {}
    for rel in check.get("enforcer_files") or []:
        try:
            enforcers[_safe_rel(rel)] = (top / _safe_rel(rel)).read_bytes()
        except OSError as exc:
            raise CheckError(f"enforcer file {rel} cannot be read: {exc}") from exc
    patches = []
    for kind, items in (("fresh", fresh), ("ok", ok)):
        for item in items:
            path = Path(item).expanduser().resolve()
            if not path.is_file():
                raise CheckError(f"--{kind} {item}: no such patch file")
            patches.append((kind, item, path))
    baseline = baseline_keys(workspace, check) if check["mode"] == "lines" else []
    sealed = seal(baseline)
    digest = check_hash(check, top)
    rel_root = root.resolve().relative_to(top) if root.resolve() != top else Path(".")
    home = verification.config_home(workspace)
    main_root = verification.code_root(home, home=home).resolve()
    tools = tool_dirs(main_root, home)
    env = _scrubbed_env()
    scenarios: list[dict] = []
    notes: list[str] = []
    started = time.monotonic()

    def add(name: str, target: str, want_fail: bool, passed: bool, detail: str) -> None:
        scenarios.append({"name": name, "target": target, "want": "fail" if want_fail else "pass",
                          "passed": passed, "detail": detail})
        say(f"  {'PASS' if passed else 'FAIL'} {name} {target}: must {'fail' if want_fail else 'pass'}; {detail}")

    def scenario(scratch: _Scratch, name: str, target: str, want_fail: bool, extra: str = "") -> None:
        for rel, data in enforcers.items():
            path = scratch.wt / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        here = scratch.wt / rel_root
        here.mkdir(parents=True, exist_ok=True)
        with _linked(scratch, main_root, here, tools, notes.append):
            result = execute(check, here, env=env)
        passed, detail = _judge(check, result, baseline, want_fail)
        add(name, target, want_fail, passed, (extra + detail).strip())

    with _scratch(top, head) as scratch:
        _at(scratch.wt, sha, scratch.hooks)
        scenario(scratch, "revert", sha[:12], True)
        _at(scratch.wt, head, scratch.hooks)
        scenario(scratch, "head", head[:12], False)
        if not any(kind == "fresh" for kind, _label, _path in patches):
            add("fresh", "(none)", True, False,
                "no --fresh patch: the check must also fail on the same mistake made somewhere new")
        for kind, label, path in patches:
            _at(scratch.wt, head, scratch.hooks)
            applied = _git(scratch.wt, "apply", "--index", "--whitespace=nowarn", str(path), hooks=scratch.hooks)
            if applied.returncode != 0:
                scenarios.append({"name": kind, "target": label, "want": "fail" if kind == "fresh" else "pass",
                                  "passed": False, "detail": f"patch did not apply: {applied.stderr.strip()[-200:]}"})
                say(f"  FAIL {kind} {label}: the patch did not apply on HEAD")
                continue
            scenario(scratch, kind, label, kind == "fresh")
        _at(scratch.wt, head, scratch.hooks)
        touched, failed = _touch(scratch.wt / rel_root)
        if failed:
            add("touch", f"{touched} file(s)", False, False, failed)
        else:
            scenario(scratch, "touch", f"{touched} file(s)", False, f"blank line in {touched} file(s); ")
    for line in dict.fromkeys(notes):
        say(f"  note: {line}")
    passed = all(item["passed"] for item in scenarios)
    command = " ".join(["loop checks prove", check_id, "--revert", sha, *(f"--{kind} {label}" for kind, label, _ in patches)])
    row = verification.record(
        workspace, kind=PROOF, command=command, exit_code=0 if passed else 1,
        duration_s=time.monotonic() - started,
        output_tail="\n".join(f"{item['name']} {item['target']}: {'pass' if item['passed'] else 'FAIL'} - {item['detail']}"
                              for item in scenarios),
        extra={"check": check_id, "hash": digest, "revert": sha, "head": head, "scenarios": scenarios,
               "baseline": sealed, **({"notes": list(dict.fromkeys(notes))} if notes else {})})
    if passed:
        fresh_registry = load(workspace)
        find(fresh_registry, check_id)["proven_on"] = {"revert": sha, "ledger": row["id"]}
        save(workspace, fresh_registry)
    return {"passed": passed, "row": row, "scenarios": scenarios, "hash": digest, "baseline": sealed}


# ---------------------------------------------------------------------------- propose and accept


def _emit(workspace: Path | str, kind: str, payload: dict, key: str) -> None:
    try:
        import event_store
        from scheduled_run import home_workspace

        event_store.append(home_workspace(workspace), kind, payload, idempotency_key=key)
    except Exception as exc:  # noqa: BLE001 - the record is on disk; a missing event is a note
        from degraded import note

        note(f"checks.{kind}", exc)


def _gained(workspace: Path, check: dict, sealed: dict) -> list[str]:
    """Baseline keys the proof did not run with: exceptions a person would accept without the proof behind them.
    A baseline sealed by its sha256 alone must be unchanged: CheckError otherwise, since a shrunk one cannot be
    told from a grown one."""
    if check.get("mode") != "lines":
        return []
    keys = baseline_keys(workspace, check)
    if isinstance(sealed.get("keys"), list):
        return _unsealed(keys, sealed)
    if _baseline_sha(keys) == sealed.get("sha256"):
        return []
    raise CheckError(f"the baseline of check {check.get('id')} changed since its proof, which sealed its "
                     f"{sealed.get('count')} keys by their sha256 alone (more than {SEAL_KEYS_MAX}, so a shrunk "
                     "baseline cannot be told from a grown one): prove it again with the baseline you mean to "
                     "propose, then propose it again")


def _shared_folder(workspace: Path, check: dict, registry: dict) -> str:
    """Why the check's enforcer files do not sit in a folder of their own, or '' when they do. An enforcer at the
    top of the code root or the repository, or in a folder that also tracks files no check enforces with (a test
    in tests/ beside the product's tests), would make ordinary changes look like tampering at delivery."""
    top = repo_top(workspace)
    try:
        root_rel = code_root(workspace).resolve().relative_to(top).as_posix()
    except ValueError:
        root_rel = ""
    root_rel = "" if root_rel == "." else root_rel.casefold()
    enforcing = {rel.casefold() for entry in registry.get("checks") or [] if isinstance(entry, dict)
                 for rel in (_safe_rel(item) for item in entry.get("enforcer_files") or []) if rel}
    for rel in (_safe_rel(item) for item in check.get("enforcer_files") or []):
        if not rel:
            continue
        folder = posixpath.dirname(rel)
        if not folder or folder.casefold() == root_rel:
            where = "repository" if not folder else "code root"
            return f"its enforcer file {rel} sits at the top of the {where}"
        listed = _git(top, "ls-files", "-z", "--", folder)
        if listed.returncode != 0:
            continue
        others = [name for name in listed.stdout.split("\0") if name and name.casefold() not in enforcing
                  and "__pycache__" not in name.split("/") and not name.endswith(".pyc")]
        if others:
            return f"its enforcer folder {folder}/ also holds {_listed(sorted(others))}, which no check enforces with"
    return ""


def propose(workspace: Path | str, check_id: str) -> dict:
    """Park a `check-accept` action bound to the check's current hash and its proof's baseline seal. Refused
    without a passing proof, and when the baseline gained a key since that proof."""
    import pending_writes
    import unattended

    workspace = Path(workspace)
    registry = load(workspace)
    check = _usable(find(registry, check_id), registry)
    digest = check_hash(check, repo_top(workspace))
    if check.get("status") == "accepted" and check.get("accepted_hash") == digest:
        raise CheckError(f"check {check_id} is already accepted at this hash; nothing to propose")
    row = proof(workspace, check_id, digest)
    if row is None:
        raise CheckError(f"check {check_id} has no proof that passes every scenario for its current hash "
                         f"{digest[:12]}: run `loop checks prove {check_id} --revert <sha> --fresh <patch>` first")
    sealed = row["baseline"]
    gained = _gained(workspace, check, sealed)
    if gained:
        raise CheckError(f"the baseline of check {check_id} gained {len(gained)} key(s) since its proof "
                         f"({_listed(gained)}): prove it again with the baseline you mean to propose")
    crowded = _shared_folder(workspace, check, registry)
    if crowded:
        raise CheckError(f"check {check_id}: {crowded}. Every file in an enforcer's folder is part of the check's "
                         "trusted zone, so a run that touches one would be refused as tampering: keep enforcer files "
                         "in a folder of their own, such as tools/checks/")
    count = int(sealed.get("count") or 0)
    excepted = f"; baseline: {count} existing site(s) excepted" if check["mode"] == "lines" else ""
    reason = (f"accept check {check_id}: {check['rule']} - proven by {row['id']} "
              f"(revert {str(row.get('revert') or '')[:12]}, {len(row.get('scenarios') or [])} scenarios pass{excepted})")
    evidence = [row["id"], f"hash:{digest}", f"revert:{row.get('revert') or ''}"]
    if check["mode"] == "lines":
        evidence.append(f"baseline:{count}:{sealed.get('sha256')}:{baseline_rel(check)}")
    record = pending_writes.stage_action(
        workspace, action=ACTION, subject=check_id, binding=binding(check_id, digest, sealed),
        command=f"(none: approving accepts check {check_id} in {REGISTRY})", reason=reason,
        evidence=evidence, run_id=unattended.run_id(workspace))
    _emit(workspace, "check.proposed", {"check": check_id, "action": record["id"], "hash": digest,
                                         "proof": row["id"], "run_id": record.get("run_id", "")},
          f"check:{check_id}:proposed:{record['id']}")
    return record


def accept(workspace: Path | str, record: dict) -> dict:
    """What one person's approval of a `check-accept` action does: the check becomes accepted. Raises
    CheckError, and nothing changes, when the check moved since the proposal, its proof is gone, or its baseline
    holds a key the proof did not run with."""
    workspace = Path(workspace)
    check_id = str(record.get("subject") or "")
    registry = load(workspace)
    try:
        check = _usable(find(registry, check_id), registry)
    except CheckError as exc:
        raise CheckError(f"{exc}: bring in the change that adds it, then propose it again") from exc
    digest = check_hash(check, repo_top(workspace))
    proposed = next((str(item)[len("hash:"):] for item in record.get("evidence") or []
                     if str(item).startswith("hash:")), "")
    if proposed != digest:
        raise CheckError(f"check {check_id} changed since it was proposed in {record.get('id')}: its hash is now "
                         f"{digest[:12]}. Prove it and propose it again; this approval is refused")
    row = proof(workspace, check_id, digest)
    if row is None:
        raise CheckError(f"check {check_id} has no passing proof here for hash {digest[:12]}: "
                         f"`loop checks prove {check_id} --revert <sha> --fresh <patch>`, then `loop checks propose {check_id}`")
    sealed = row["baseline"]
    if record.get("binding") != binding(check_id, digest, sealed):
        raise CheckError(f"check {check_id} changed since it was proposed in {record.get('id')}: the newest proof at "
                         f"hash {digest[:12]} ran with another baseline. Propose it again; this approval is refused")
    gained = _gained(workspace, check, sealed)
    if gained:
        raise CheckError(f"the baseline of check {check_id} gained {len(gained)} key(s) since its proof "
                         f"({_listed(gained)}): a person accepts only the exceptions the proof ran with. Fix those "
                         "sites, or prove and propose it again; this approval is refused")
    check.update(status="accepted", accepted_hash=digest, accepted_by=str(record.get("id") or ""))
    save(workspace, registry)
    _emit(workspace, "check.accepted", {"check": check_id, "action": record.get("id"), "hash": digest,
                                         "proof": row["id"]}, f"check:{check_id}:accepted:{record.get('id')}")
    return check


# ---------------------------------------------------------------------------- baseline


def write_baseline(workspace: Path | str, check_id: str) -> list[str]:
    """Write the current keys. Anything while proposed; for an accepted check only a subset of the old baseline
    (the old: the file now, and git HEAD's when HEAD has it), unattended too: a sweep run fixes a site and shrinks
    the baseline on its branch, and delivery still refuses a baseline that grew."""
    workspace = Path(workspace)
    registry = load(workspace)
    check = _usable(find(registry, check_id), registry)
    if check["mode"] != "lines":
        raise CheckError(f"check {check_id} runs in exit mode, which has no baseline")
    result = execute(check, code_root(workspace))
    if result["error"]:
        raise CheckError(f"check {check_id} could not run ({result['error']}); no baseline written")
    keys = result["keys"]
    if check.get("status") == "accepted":
        old = Counter(baseline_keys(workspace, check))
        committed = head_baseline(workspace, check)
        if committed is not None:
            old &= Counter(committed)
        added = sorted((Counter(keys) - old).elements())
        if added:
            raise CheckError(f"check {check_id} is accepted and the new baseline adds {len(added)} key(s): "
                             f"{_listed(added)}. Fix them instead: {check['rule']}")
    write_keys(workspace / baseline_rel(check), keys)
    return keys


NOT_COMMITTED = 1 << 62  # the age of a baseline key git HEAD does not have: newer than any commit


def _key_ages(workspace: Path, check: dict) -> dict[str, int]:
    """{key: when its line first reached git HEAD's baseline (committer time)}; {} when git cannot say."""
    blamed = _git(workspace, "blame", "--line-porcelain", "HEAD", "--", baseline_rel(check))
    if blamed.returncode != 0:
        return {}
    ages: dict[str, int] = {}
    moment = 0
    for line in blamed.stdout.splitlines():
        if line.startswith("committer-time "):
            moment = int(line.split()[1]) if line.split()[1].isdigit() else 0
        elif line.startswith("\t") and line[1:].strip():
            key = line[1:].strip()
            ages[key] = min(ages.get(key, moment), moment)
    return ages


def sweep(workspace: Path | str, *, write: bool = False) -> list[dict]:
    """One shrink-baseline item per accepted check whose baseline has keys: its oldest key (the earliest line git
    blame dates in HEAD's baseline; file order for ties and for keys git does not have yet). `write` queues them
    (kind check, source ratchet, ref `<id>:<sha8 of the key>`); the queue's dedupe by ref keeps one per site."""
    workspace = Path(workspace)
    proposals = []
    for check in load(workspace)["checks"]:
        if not isinstance(check, dict) or check.get("status") != "accepted" or problems(check):
            continue
        keys = baseline_keys(workspace, check)
        if not keys:
            continue
        ages = _key_ages(workspace, check)
        age, _, key = min((ages.get(key, NOT_COMMITTED), index, key) for index, key in enumerate(keys))
        cid = check["id"]
        proposals.append({"title": f"shrink baseline {cid}: fix {key}", "kind": "check", "source": "ratchet",
                          "ref": f"{cid}:{hashlib.sha256(key.encode('utf-8')).hexdigest()[:8]}", "check": cid,
                          "key": key, "age": age,
                          "detail": f"{baseline_rel(check)} key: {key}. Fix that one site, then run "
                                    f"`loop checks baseline {cid}` to shrink the baseline on the run branch."})
    proposals.sort(key=lambda item: (item["age"], item["check"]))
    if write:
        import intake

        for item in proposals:
            try:
                queued, new = intake.add(workspace, item["title"], "check", "ratchet", ref=item["ref"],
                                         detail=item["detail"])
            except intake.QueueError as exc:
                raise CheckError(f"could not queue {item['ref']}: {exc}") from exc
            item.update(queued=queued["id"], new=new, state=queued["state"])
    return proposals


# ---------------------------------------------------------------------------- delivery


def _scrubbed_env() -> dict[str, str]:
    """The runner's environment without anything secret-named (a check runs over code from the branch), with no
    relative PATH entry, and with NoDefaultCurrentDirectoryInExePath=1 so cmd.exe never runs a program from the
    current folder."""
    from scheduled_run import AGENT_DROP, GIT_TOKEN_ENV, SECRET_ENV

    drop = {*AGENT_DROP, GIT_TOKEN_ENV, *GIT_REDIRECTS}
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in drop and not SECRET_ENV.search(key)}
    # an empty or relative PYTHONPATH entry would put the branch's top-level files on Python's import path
    for key in [name for name in env if name.upper() in ("PATH", "PYTHONPATH")]:
        env[key] = os.pathsep.join(part for part in env[key].split(os.pathsep)
                                   if part.strip() and os.path.isabs(part.strip().strip('"')))
    env["NoDefaultCurrentDirectoryInExePath"] = "1"
    return env


def _delivery_home(worktree: Path, home: Path | str | None) -> Path:
    """The main workspace whose config decides where a run's checks run: the runner's, else the one the worktree
    sits under, else the worktree itself (when it is not a run's)."""
    if home is not None:
        return Path(home).resolve()
    try:
        from scheduled_run import run_home

        found = run_home(worktree)
    except ImportError:
        found = None
    return found if found is not None else worktree.resolve()


def _workspace_rel(worktree: Path, home: Path | str | None = None) -> str:
    """Where the workspace sits in a run's worktree: the main workspace's place in its repository."""
    try:
        import verification
        from scheduled_run import run_home

        place = Path(home) if home is not None else run_home(worktree)
        top = verification._git_top(place) if place is not None else None  # noqa: SLF001
        return place.resolve().relative_to(top).as_posix() if top is not None else "."
    except (ValueError, OSError, ImportError):
        return "."


def _code_place(home: Path, rel: str) -> tuple[str, Path]:
    """The code root's place in the repository, and the main checkout's code root (where the tool folders are),
    both from the main workspace's own config: never a file in the run's worktree."""
    import verification

    main_root = verification.code_root(home, home=home).resolve()
    top = verification._git_top(home)  # noqa: SLF001
    try:
        return (main_root.relative_to(top).as_posix() if top is not None else rel), main_root
    except ValueError:
        return rel, main_root


def _joined(rel: str, path: str) -> str:
    return path if rel in ("", ".") else f"{rel.strip('/')}/{path}"


def _shown(worktree: Path, ref: str, path: str) -> str | None:
    shown = _git(worktree, "show", f"{ref}:{path}")
    return shown.stdout if shown.returncode == 0 else None


def _enforcing(check: dict) -> dict:
    return {key: value for key, value in check.items() if key not in BOOKKEEPING}


def _programs(command: str) -> set[str]:
    """The programs a command starts, casefolded and without folder or suffix: the first word of each piece
    between |, & and ;."""
    found: set[str] = set()
    for piece in re.split(r"[|&;]+", command):
        match = re.match(r"""\s*(?:"([^"]+)"|'([^']+)'|(\S+))""", piece)
        word = next((group for group in match.groups() if group), "") if match else ""
        stem = re.split(r"[\\/]", word)[-1].split(".", 1)[0].casefold()
        if stem:
            found.add(stem)
    return found


def _cwd_on_python_path(command: str) -> bool:
    """True when the command starts Python with the current folder on its import path (`-m` or `-c`), where a
    top-level file named for a standard-library module would be imported in its place. A script run by path
    imports from its own folder instead, which the folder rule covers."""
    return (any(PYTHON_PROGRAM.fullmatch(stem) for stem in _programs(command))
            and re.search(r"(?:^|\s)-[mc](?:\s|$)", command) is not None)


def _conftest_folders(command: str, folders: list[str], prefix: str) -> set[str]:
    """For a check run through pytest without --noconftest: every folder from the code root down to each
    enforcer's folder, whose conftest.py pytest loads and which could deselect or neuter the check's test."""
    if not re.search(r"\bpytest\b", command) or "--noconftest" in command:
        return set()
    found = {prefix.rstrip("/")}
    for folder in folders:
        parts = folder.split("/") if folder else []
        found.update("/".join(parts[:end]) for end in range(len(parts) + 1))
    return found


def _zone_hits(check: dict, names: list[str], root_rel: str, tools: list[str]) -> list[str]:
    """Why each path the branch added, changed or deleted is in the check's trusted zone (compared without case):
    an enforcer file; anything in an enforcer file's folder (a sibling module shadows an import); a top-level file
    of the code root named for a program the command starts, or for a Python stdlib module when the command puts
    the current folder on Python's path; a conftest.py pytest would load for the check; an installed-tool folder."""
    enforcers = {rel.casefold(): rel for rel in (_safe_rel(item) for item in check.get("enforcer_files") or []) if rel}
    folders = sorted({posixpath.dirname(low) for low in enforcers})
    prefix = "" if root_rel in ("", ".") else root_rel.strip("/").casefold() + "/"
    command = str(check.get("command") or "")
    shadows = _programs(command) | (STDLIB if _cwd_on_python_path(command) else frozenset())
    conftests = _conftest_folders(command, folders, prefix)
    tooled = [prefix + name.casefold().strip("/") + "/" for name in tools]
    hits: list[str] = []
    for name in names:
        low = name.casefold()
        if low in enforcers:
            hits.append(f"its enforcer file {enforcers[low]} changed on the branch")
            continue
        if posixpath.basename(low) == "conftest.py" and posixpath.dirname(low) in conftests:
            hits.append(f"{name} changed on the branch: pytest loads it when the check's test runs")
            continue
        parent = posixpath.dirname(low)
        folder = next((item for item in folders if parent == item or (item and low.startswith(item + "/"))
                       or (not item and (low.startswith("__pycache__/") or re.fullmatch(r"[^/]+/__init__\.[a-z]+", low)))),
                      None)
        if folder is not None:
            hits.append(f"{name} changed on the branch, in the folder of its enforcer ({folder or '.'}), where a "
                        "file can change what the enforcer runs")
            continue
        rest = low[len(prefix):] if low.startswith(prefix) else ""
        top_name = rest.split("/", 1)[0]
        stem, suffix = top_name.split(".", 1)[0], posixpath.splitext(top_name)[1]
        if rest and stem in shadows and (("/" not in rest and suffix in SHADOW_SUFFIXES)
                                         or re.fullmatch(r"[^/]+/__init__\.[a-z]+", rest)):
            hits.append(f"{name} changed on the branch at the top of the code root, where it can stand in for "
                        f"`{stem}` when the check runs")
            continue
        if any(low.startswith(item) for item in tooled):
            hits.append(f"{name} changed on the branch inside an installed-tool folder, which the check takes from "
                        "the main checkout")
    return hits


def delivery_findings(worktree: Path | str, base: str, rel: str | None = None, *,
                      home: Path | str | None = None) -> list[dict]:
    """Why a run's branch must not be delivered, against the base commit's plan/CHECKS.json: each one
    {"kind": "tampering" | "failing", "reason": "..."}, naming the check id.

    tampering (a safety event): an accepted check removed or changed; an entry the branch adds already marked
    accepted (a base with no registry too); a change in a check's trusted zone; a grown baseline; a registry that
    no longer parses. failing (an ordinary refusal): new violations, the check failing, the check unable to run,
    a branch baseline that no longer covers its own violations.

    `home` is the main workspace (the runner passes its own): its config names the code root, and a dev config
    in the worktree is never read. The base's command runs in a fresh scratch worktree at the branch's HEAD commit,
    so nothing untracked or ignored in the agent's worktree reaches it, with a scrubbed environment. `rel` is the
    workspace's folder in the repository (found from `home`, or the worktree's location, when not given).
    """
    worktree = Path(worktree)

    def item(kind: str, reason: str) -> dict:
        return {"kind": kind, "reason": reason}

    if _git(worktree, "cat-file", "-e", f"{base}^{{commit}}").returncode != 0:
        return [item(FAILING, f"the base {base} is not a commit here, so the registered checks cannot be compared")]
    place = _delivery_home(worktree, home)
    rel = _workspace_rel(worktree, place if home is not None else None) if rel is None else rel
    registry_at = _joined(rel, REGISTRY)
    accepted: dict[str, dict] = {}
    text = _shown(worktree, base, registry_at)
    if text is not None:
        try:
            base_registry = parse(text, f"{registry_at} at the base")
        except CheckError as exc:
            return [item(FAILING, f"{exc}: the accepted checks cannot be read, so nothing is delivered")]
        accepted = {c["id"]: c for c in base_registry["checks"]
                    if isinstance(c, dict) and c.get("status") == "accepted" and isinstance(c.get("id"), str)}
    branch_text = _shown(worktree, "HEAD", registry_at)
    branch: dict[str, dict] | None = {}
    unreadable = ""
    if branch_text is not None:
        try:
            branch = {c["id"] if isinstance(c.get("id"), str) else repr(c.get("id")): c
                      for c in parse(branch_text, f"{registry_at} on the branch")["checks"] if isinstance(c, dict)}
        except CheckError as exc:
            branch, unreadable = None, str(exc)
    changed: dict[str, None] = {}
    unlisted = ""
    for args in (("diff", "--no-renames", "--name-only", "-z", base, "HEAD"), ("diff", "--no-renames", "--name-only", "-z", base)):
        listed = _git(worktree, *args)
        if listed.returncode != 0:
            unlisted = listed.stderr.strip()[-200:] or f"exit {listed.returncode}"
        changed.update(dict.fromkeys(name for name in listed.stdout.split("\0") if name))
    names = list(changed)
    root_rel, main_root = _code_place(place, rel)
    tools = tool_dirs(main_root, place)
    zone_tools = configured_tool_dirs(place)
    found: dict[str, list[dict]] = {cid: [] for cid in accepted}
    to_run: list[tuple[str, dict, list[str], list[str]]] = []
    for cid, check in accepted.items():
        mine = found[cid]
        if branch is None:
            mine.append(item(TAMPERING, f"check {cid}: accepted at the base, and {registry_at} on the branch no "
                                        f"longer parses ({unreadable})"))
        elif cid not in branch:
            mine.append(item(TAMPERING, f"check {cid}: accepted at the base and removed on the branch"))
        elif _enforcing(branch[cid]) != _enforcing(check):
            fields = sorted(key for key in set(_enforcing(check)) | set(_enforcing(branch[cid]))
                            if check.get(key) != branch[cid].get(key))
            mine.append(item(TAMPERING, f"check {cid}: accepted at the base and changed on the branch ({', '.join(fields)})"))
        hits = _zone_hits(check, names, root_rel, zone_tools)
        mine.extend(item(TAMPERING, f"check {cid}: {hit}") for hit in hits)
        if problems(check):
            mine.append(item(FAILING, f"check {cid}: its entry at the base is malformed, so it cannot be run"))
            continue
        base_keys: list[str] = []
        branch_keys: list[str] = []
        if check["mode"] == "lines":
            at = _joined(rel, baseline_rel(check))
            base_keys = _keys(_shown(worktree, base, at) or "")
            branch_keys = _keys(_shown(worktree, "HEAD", at) or "")
            grown = beyond(branch_keys, base_keys)
            if grown:
                mine.append(item(TAMPERING, f"check {cid}: its baseline {baseline_rel(check)} grew by {len(grown)} "
                                            f"key(s) on the branch ({_listed(grown)})"))
        if hits:
            continue  # never run an enforcer the branch could have steered
        if unlisted:
            mine.append(item(FAILING, f"check {cid}: could not run on the branch (git diff could not list what the "
                                      f"branch changed: {unlisted})"))
            continue
        to_run.append((cid, check, base_keys, branch_keys))
    if to_run:
        _run_on_branch(worktree, to_run, found, root_rel, main_root, tools)
    out = [entry for cid in accepted for entry in found[cid]]
    if branch is None and not accepted:
        out.append(item(TAMPERING, f"{registry_at} on the branch does not parse ({unreadable}): a person reads and "
                                   "accepts checks, so a registry nobody can read is not delivered"))
    for cid, check in (branch or {}).items():
        if check.get("status") == "accepted" and cid not in accepted:
            out.append(item(TAMPERING, f"check {cid}: the branch adds it already marked accepted; a person accepts a "
                                       "check (loop checks propose, then loop pending approve)"))
    return out


def _run_on_branch(worktree: Path, to_run: list, found: dict, root_rel: str, main_root: Path, tools: list[str]) -> None:
    """Run each base command in one scratch worktree at the branch's HEAD commit, adding each check's findings."""
    def failing(cid: str, reason: str) -> None:
        found[cid].append({"kind": FAILING, "reason": f"check {cid}: {reason}"})

    head = _git(worktree, "rev-parse", "--verify", "HEAD^{commit}").stdout.strip()
    if not head:
        for cid, *_rest in to_run:
            failing(cid, "could not run on the branch (the worktree has no HEAD commit)")
        return
    notes: list[str] = []
    try:
        with _scratch(worktree, head, prefix=SCRATCH_PREFIXES[1]) as scratch:
            here = scratch.wt if root_rel in ("", ".") else scratch.wt / root_rel
            here.mkdir(parents=True, exist_ok=True)
            env = _scrubbed_env()
            with _linked(scratch, main_root, here, tools, notes.append):
                for cid, check, base_keys, branch_keys in to_run:
                    result = execute(check, here, env=env)
                    if result["error"]:
                        failing(cid, f"could not run on the branch ({result['error']})")
                    elif check["mode"] == "exit" and result["exit"] != 0:
                        failing(cid, f"fails on the branch (exit {result['exit']}): {check.get('rule')}")
                    elif check["mode"] == "lines":
                        new = beyond(result["keys"], base_keys)
                        if new:
                            failing(cid, f"{len(new)} new violation(s) on the branch ({_listed(new)}): {check.get('rule')}")
                        kept = list((Counter(base_keys) & Counter(branch_keys)).elements())
                        dropped = beyond(beyond(result["keys"], kept), new)
                        if dropped:
                            failing(cid, f"its baseline {baseline_rel(check)} on the branch no longer covers "
                                         f"{len(dropped)} existing violation(s) ({_listed(dropped)}): put the keys "
                                         "back or fix those sites, or `loop check` is red once it lands")
    except CheckError as exc:
        for cid, *_rest in to_run:
            failing(cid, f"could not run on the branch ({exc})")
    if notes:
        from degraded import note

        note("checks.delivery", OSError("; ".join(dict.fromkeys(notes))))


def delivery_problems(worktree: Path | str, base: str, rel: str | None = None, *,
                      home: Path | str | None = None) -> list[str]:
    """The reasons of delivery_findings: why the branch must not be delivered; [] when it may."""
    return [entry["reason"] for entry in delivery_findings(worktree, base, rel, home=home)]


# ---------------------------------------------------------------------------- the command line


def _describe(workspace: Path, check: dict, top: Path) -> list[str]:
    cid = check.get("id")
    found = problems(check)
    head = (f"{cid} [{check.get('status')}] level {check.get('level')}, {check.get('mode')}"
            + (f", class {check['class']}" if check.get("class") else "") + f": {check.get('rule')}")
    lines = [head, f"  command: {check.get('command')}"]
    if found:
        return [*lines, f"  malformed: {'; '.join(found)}"]
    digest = check_hash(check, top)
    if check.get("mode") == "lines":
        lines.append(f"  baseline: {baseline_rel(check)} ({len(baseline_keys(workspace, check))} key(s))")
    if check.get("status") == "accepted":
        state = ("matches the accepted hash" if check.get("accepted_hash") == digest
                 else "changed since it was accepted: propose it again")
        lines.append(f"  hash: {digest[:12]} ({state}); accepted by {check.get('accepted_by') or '?'}")
    else:
        lines.append(f"  hash: {digest[:12]}; proposed: reports only until a person accepts it")
    proven = check.get("proven_on") if isinstance(check.get("proven_on"), dict) else {}
    if proven.get("ledger"):
        lines.append(f"  proven on: revert {str(proven.get('revert'))[:12]} ({proven['ledger']})")
    return lines


def cli(workspace: Path, args) -> int:
    """`loop checks list | run [--json] | prove <id> | propose <id> | baseline <id> | sweep [--write]`."""
    command = args.checks_cmd
    try:
        if command == "list":
            registry = load(workspace)
            if not registry["checks"]:
                print(f"No registered checks in {REGISTRY}.")
            else:
                print(f"{REGISTRY}: {len(registry['checks'])} check(s)")
                top = repo_top(workspace)
                for check in registry["checks"]:
                    print("\n".join(_describe(workspace, check, top) if isinstance(check, dict) else ["(not an object)"]))
            import corrections

            for klass, n in corrections.uncovered(workspace):
                print(corrections.propose_line(klass, n))
            return 0
        if command == "run":
            rows = results(workspace)
            if getattr(args, "json", False):
                print(json.dumps(rows, indent=2))
            elif not rows:
                print(f"No registered checks in {REGISTRY}.")
            for row in rows if not getattr(args, "json", False) else []:
                if row.get("registry"):
                    print(f"FAIL {REGISTRY}: {row['error']}")
                    continue
                held = f"accepted at git HEAD, but here it {'; '.join(row['head'])}" if row.get("head") else ""
                bad = row["malformed"] or row["hash_changed"] or row.get("failed") or row["grown"] or held
                what = held or ("malformed" if row["malformed"] else "changed since it was accepted" if row["hash_changed"]
                                else row["error"] or (f"{len(row['new'])} new violation(s): {_listed(row['new'])}" if row["new"]
                                                      else f"exit {row['exit']}" if row.get("failed") else "no new violations"))
                grown = f"; baseline grew by {len(row['grown'])}" if row["grown"] else ""
                unsaved = (f"; {row['baseline']} is not committed at git HEAD" if row.get("uncommitted_baseline") else "")
                print(f"{'FAIL' if bad else 'PASS'} {row['id']} [{row['status'] or 'missing'}]: {what}{grown}{unsaved}")
            return 1 if any(item["severity"] == "high" for item in findings(workspace, rows)) else 0
        if command == "prove":
            print(f"prove {args.id} in a temp worktree:")
            result = prove(workspace, args.id, args.revert, fresh=args.fresh or [], ok=args.ok or [], echo=print)
            if result["passed"]:
                print(f"proven: ledger {result['row']['id']} (hash {result['hash'][:12]}); proven_on updated")
                print(f"next: loop checks propose {args.id}")
                return 0
            print(f"not proven: ledger {result['row']['id']} records which scenario failed")
            return 1
        if command == "propose":
            record = propose(workspace, args.id)
            print(f"parked {record['id']}: accept check {args.id} ({record['reason']})")
            print(f"  approve: loop pending approve {record['id']}")
            return 0
        if command == "baseline":
            keys = write_baseline(workspace, args.id)
            print(f"wrote {len(keys)} key(s) to {baseline_rel(find(load(workspace), args.id))}")
            return 0
        if command == "sweep":
            write = getattr(args, "write", False)
            found = sweep(workspace, write=write)
            if not found:
                print("No accepted check has a baseline left to shrink.")
            for item in found:
                where = (f"{'queued' if item['new'] else 'already queued'} {item['queued']} ({item['state']})"
                         if write else "would queue")
                print(f"{where}: {item['title']} (ref {item['ref']})")
            if found and not write:
                print("--write adds them to the queue (`loop queue list`); the drift-sweep job takes them.")
            return 0
    except CheckError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"unknown checks command: {command}", file=sys.stderr)
    return 2
