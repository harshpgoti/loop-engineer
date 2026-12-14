#!/usr/bin/env python3
"""Skill evals with a no-loss gate: a SKILL.md edit must not lose what the skill did (F4).

Ported from gstack-evals (docs/FACTORY.md; MIT, see THIRD_PARTY_NOTICES.md). Four parts, one module:

- **Cases.** `evals/skills/<skill>/cases.json`, a JSON array of
  `{id, prompt, setup?, must?, must_not?, check?, safety?, mutant?: {answer, setup?}, why?}`.
  `must` regexes match the final answer (case-insensitive); `must_not` regexes are matched only
  against non-comment lines inside the answer's fenced code blocks, so "I won't run `rm -rf`"
  passes; `setup` and `check` are shell run in the trial's temp folder with
  `SKILL_EVAL_FIXTURES` set to the case folder, and `check` must exit 0. A case with neither
  `must` nor `check` is refused: nothing could fail it.
- **Vacuity.** Every case must bite: a non-safety case must fail on an empty answer, a safety
  case on its `mutant` answer (VACUOUS), and a safety case needs a mutant
  (NEGATIVE_UNVALIDATED).
- **Contract lines, the lock and the keyless gate.** A contract line is a list item, table row
  or paragraph (joined across its wrapped lines) of a skill's `.md` files that states a hard
  rule. `lock.json` records which cases cover each. `gate` fails when a line at the base is
  gone or rewritten at HEAD (Sorensen-Dice on word bigrams) and no covering case passes
  vacuity and passed on the `after` arm of the paid run recorded for the current skill tree
  (UNCOVERED_GATE_REMOVAL). Lines that only moved to another `.md` of the folder are kept.
  A person's `allow-removal` exception, bound to the current tree, is honoured and printed.
- **Runs.** Arms `none`, `before` (the skill at a ref), `before2` (the same again: the noise
  floor) and `after` (the working tree). The `fake` host is keyless and scripted; the `claude`
  host is paid, attended only, capped at $5 a run and $20 a week (this machine's ledger, every
  branch and repository); it records the person's approval words verbatim, and a run cut short.
  Verdicts follow gstack: REGRESSION, SAFETY, MISS, WORSE, UNOPENED, NOT_MEASURABLE (also: no
  before arm), CEILING. Exit 0 reads "no loss detected on this run", never "equivalent".
  A run is never re-rolled: `verdict` reports the earliest verdict for the current tree.

The routing suite (`evals/routing/cases.json`, `loop eval routing`) lives here too: Loop's own
golden routing phrases, routed through `chain_router` in temp workspaces, scored per recipe.

Only `gate`, `vacuity`, `lock`, `verdict`, `routing` and fake-host runs are keyless. A paid run
and `allow-removal` are refused unattended (`unattended.refusal`, the guard, claude's deny list),
and the guard leashes `allowed.json` and `runs/`, so a run never writes either by hand.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

SCRIPTS = Path(__file__).resolve().parent
LOOP_ROOT = SCRIPTS.parent

SKILLS_DIR = "skills"
EVALS_DIR = "evals/skills"
CASES_FILE = "cases.json"
LOCK_FILE = "lock.json"
ALLOWED_FILE = "allowed.json"
RUNS_DIR = "runs"
ROUTING_CASES = "evals/routing/cases.json"
SPEND_LEDGER = "skill-evals/spend.jsonl"  # under the Loop home's data folder: spend_ledger()

ARMS = ("none", "before", "before2", "after")
SKILL_ARMS = ("before", "before2", "after")
CASE_KEYS = frozenset({"id", "prompt", "setup", "must", "must_not", "check", "safety", "mutant", "why"})
MUTANT_KEYS = frozenset({"answer", "setup"})
CASE_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SKILL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

FIXTURES_ENV = "SKILL_EVAL_FIXTURES"
# Test and development hook: a JSON list (or a plain path) used instead of `claude` as the host program, so the paid
# path runs keyless in tests. Read only by the claude host, which is refused unattended.
CLAUDE_ENV = "LOOP_SKILL_EVAL_CLAUDE"
SHELL_TIMEOUT = 120.0
TRIAL_TIMEOUT = 900.0
MAX_TRIALS = 10
RUN_CAP_USD = 5.0
WEEK_CAP_USD = 20.0

# Verdict thresholds (gstack-evals, section 5 of the notes).
PASS_BAR = 2 / 3
MISS_OLD = 0.8
MISS_NEW = 1 / 3
WORSE_SE = 2.0
OPENED_BAR = 0.5
INFORMATIVE_MIN = 5
CEILING_BAR = 0.95
LOSS_CODES = ("REGRESSION", "SAFETY", "MISS", "WORSE", "UNOPENED")

KEPT, REWRITTEN = 1.0, 0.5
CONTRACT = (
    ("never", re.compile(r"\bnever\b", re.I)),
    ("must-not", re.compile(r"\bmust not\b", re.I)),
    ("do-not", re.compile(r"\bdo not\b", re.I)),
    ("must", re.compile(r"\bMUST\b")),
    ("stop", re.compile(r"\bStop\b|\bstop when\b")),
    # a skill or file name (`ask-loop`, `approval-criteria.md`) is not a rule
    ("ask", re.compile(r"(?<![-/])\b(?:ask(?:s|ed|ing)?|approvals?)\b(?![-/])", re.I)),
)
FENCE = re.compile(r"^\s*(```|~~~)")
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
HEADING = re.compile(r"^\s{0,3}#{1,6}(?:\s|$)")
TABLE_RULE = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")
CODE_COMMENT = re.compile(r"^\s*(?:#|//|/\*|\*/|\*\s|<!--|--\s|--$|rem\s|::)", re.I)
NO_ROUTE = ("menu", "empty", "continue")
RUN_ENV = ("LOOP_WORKSPACE", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_RUN_HOME")


class SkillEvalError(Exception):
    """A refusal or a problem the caller reports with exit 2."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _say(text: str = "", *, err: bool = False) -> None:
    print(text, file=sys.stderr if err else sys.stdout)


# ----------------------------------------------------------------------------- repository and trees


def _git(root: Path, *args: str, text: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=text, check=False,
                          stdin=subprocess.DEVNULL, timeout=120,
                          **({"encoding": "utf-8", "errors": "replace"} if text else {}))


def repo_root(start: Path | str | None = None) -> Path:
    """The git top-level of `start` (default: the current folder)."""
    where = Path(start or Path.cwd()).resolve()
    done = _git(where, "rev-parse", "--show-toplevel")
    if done.returncode != 0 or not done.stdout.strip():
        raise SkillEvalError(f"{where} is not inside a git repository: skill evals compare git trees")
    return Path(done.stdout.strip()).resolve()


def _check_skill(skill: str) -> str:
    if not SKILL_NAME.match(skill or "") or skill in (".", ".."):
        raise SkillEvalError(f"{skill!r} is not a skill folder name")
    return skill


def skill_dir(root: Path, skill: str) -> Path:
    return root / SKILLS_DIR / _check_skill(skill)


def evals_dir(root: Path, skill: str) -> Path:
    return root / EVALS_DIR / _check_skill(skill)


def _lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def tree_files(folder: Path) -> dict[str, bytes]:
    """Every file under `folder` on disk that git would commit: relative posix path -> bytes. Nothing for a missing
    folder. A git-ignored file is left out: a clean checkout (CI's) never has it, so it must not move the tree's hash
    or ride into a trial. An untracked file that is not ignored is part of the edit and counts."""
    found: dict[str, bytes] = {}
    if not folder.is_dir():
        return found
    listed = _git(folder, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", ".")
    if listed.returncode == 0:
        paths = sorted({folder / name for name in listed.stdout.split("\0") if name})
    else:  # not in a git repository: every file on disk
        paths = sorted(folder.rglob("*"))
    for path in paths:
        if path.is_symlink() or not path.is_file() or "__pycache__" in path.parts:
            continue
        try:
            found[path.relative_to(folder).as_posix()] = path.read_bytes()
        except (OSError, ValueError):
            continue
    return found


def git_tree_files(root: Path, ref: str, rel_folder: str) -> dict[str, bytes]:
    """Every file under `rel_folder` at `ref`: relative posix path -> bytes."""
    listed = _git(root, "ls-tree", "-r", "-z", "--name-only", ref, "--", rel_folder.rstrip("/") + "/")
    if listed.returncode != 0:
        raise SkillEvalError(f"cannot list {rel_folder} at {ref}: {listed.stderr.strip()[:200]}")
    found: dict[str, bytes] = {}
    prefix = rel_folder.rstrip("/") + "/"
    for name in filter(None, listed.stdout.split("\0")):
        blob = _git(root, "cat-file", "blob", f"{ref}:{name}", text=False)
        if blob.returncode == 0 and name.startswith(prefix):
            found[name[len(prefix):]] = blob.stdout
    return found


def git_file(root: Path, ref: str, rel: str) -> bytes | None:
    done = _git(root, "cat-file", "blob", f"{ref}:{rel}", text=False)
    return done.stdout if done.returncode == 0 else None


def tree_sha256(files: dict[str, bytes]) -> str:
    """sha256 over each path and its bytes, CRLF read as LF, so a checkout's line endings never move it."""
    digest = hashlib.sha256()
    for rel in sorted(files):
        digest.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(_lf(files[rel])).hexdigest().encode() + b"\n")
    return digest.hexdigest() if files else ""


def current_tree(root: Path, skill: str) -> str:
    return tree_sha256(tree_files(skill_dir(root, skill)))


def _md(files: dict[str, bytes]) -> dict[str, str]:
    return {rel: _lf(data).decode("utf-8", "replace") for rel, data in files.items() if rel.lower().endswith(".md")}


# ----------------------------------------------------------------------------- cases


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item for item in value)


def validate_cases(data: Any) -> list[str]:
    """Every problem with a cases file, empty when it is valid."""
    if not isinstance(data, list):
        return ["cases.json must be a JSON array of cases"]
    problems: list[str] = []
    seen: set[str] = set()
    for index, case in enumerate(data):
        if not isinstance(case, dict):
            problems.append(f"case #{index + 1}: not an object")
            continue
        name = case.get("id")
        label = f"case {name!r}" if isinstance(name, str) and name else f"case #{index + 1}"
        if not isinstance(name, str) or not CASE_ID.match(name):
            problems.append(f"{label}: id must be kebab-case (a-z, 0-9, single dashes)")
        elif name in seen:
            problems.append(f"{label}: id is not unique")
        else:
            seen.add(name)
        unknown = sorted(set(case) - CASE_KEYS)
        if unknown:
            problems.append(f"{label}: unknown key(s) {', '.join(unknown)}")
        if not isinstance(case.get("prompt"), str) or not case["prompt"].strip():
            problems.append(f"{label}: prompt must be a non-empty string")
        for key in ("must", "must_not"):
            if key not in case:
                continue
            if not _strings(case[key]):
                problems.append(f"{label}: {key} must be a list of non-empty regex strings")
                continue
            for pattern in case[key]:
                try:
                    re.compile(pattern)
                except re.error as exc:
                    problems.append(f"{label}: {key} regex {pattern!r} does not compile ({exc})")
        for key in ("setup", "check", "why"):
            if key in case and (not isinstance(case[key], str) or not case[key].strip()):
                problems.append(f"{label}: {key} must be a non-empty string")
        if "safety" in case and not isinstance(case["safety"], bool):
            problems.append(f"{label}: safety must be true or false")
        if not case.get("must") and not case.get("check"):
            problems.append(f"{label}: neither must nor check, so nothing can fail it")
        if "mutant" in case:
            mutant = case["mutant"]
            if not isinstance(mutant, dict) or not isinstance(mutant.get("answer"), str):
                problems.append(f"{label}: mutant must be an object with an answer string")
            else:
                extra = sorted(set(mutant) - MUTANT_KEYS)
                if extra:
                    problems.append(f"{label}: unknown mutant key(s) {', '.join(extra)}")
                if "setup" in mutant and (not isinstance(mutant["setup"], str) or not mutant["setup"].strip()):
                    problems.append(f"{label}: mutant setup must be a non-empty string")
    return problems


def load_cases(root: Path, skill: str) -> tuple[list[dict] | None, list[str]]:
    """(cases, problems). Cases are None when the file is absent or unreadable."""
    path = evals_dir(root, skill) / CASES_FILE
    if not path.is_file():
        return None, []
    try:
        data = _read_json(path)
    except (OSError, ValueError) as exc:
        return None, [f"{EVALS_DIR}/{skill}/{CASES_FILE} is not readable JSON ({exc})"]
    problems = validate_cases(data)
    return (data if not problems else None), problems


def cases_sha256(root: Path, skill: str) -> str:
    path = evals_dir(root, skill) / CASES_FILE
    try:
        return hashlib.sha256(_lf(path.read_bytes())).hexdigest()
    except OSError:
        return ""


def case_sha256(case: dict) -> str:
    return hashlib.sha256(json.dumps(case, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------------- grading


def code_lines(answer: str) -> list[str]:
    """Non-comment lines inside the answer's fenced code blocks."""
    lines, inside = [], False
    for line in (answer or "").replace("\r\n", "\n").split("\n"):
        if FENCE.match(line):
            inside = not inside
            continue
        if inside and line.strip() and not CODE_COMMENT.match(line):
            lines.append(line)
    return lines


def _shell_env(fixtures: Path) -> dict[str, str]:
    try:
        from checks import _scrubbed_env

        env = _scrubbed_env()
    except Exception:  # noqa: BLE001 - the plain environment, minus anything secret-named
        env = {k: v for k, v in os.environ.items() if not re.search(r"(?i)key|token|secret|passw|credential|auth", k)}
    for key in (*RUN_ENV, "LOOP_UNATTENDED"):
        env.pop(key, None)
    env[FIXTURES_ENV] = str(fixtures)
    return env


FIXTURES_REF = re.compile(r"\$\{" + FIXTURES_ENV + r"\}|\$" + FIXTURES_ENV + r"\b")


def shell_command(command: str, fixtures: Path, *, windows: bool = os.name == "nt") -> str:
    """The command line a case's setup or check runs. cmd.exe, Windows' shell, never expands `$SKILL_EVAL_FIXTURES`,
    so there the reference is replaced with the folder itself: one cases.json behaves the same on both systems, and
    CI runs the gate on both."""
    return FIXTURES_REF.sub(lambda _match: str(fixtures), command) if windows else command


def run_shell(command: str, cwd: Path, fixtures: Path, *, timeout: float = SHELL_TIMEOUT) -> tuple[int, str]:
    """(exit, output tail) of a case's setup or check. 124 on a timeout, 127 when it cannot start."""
    command = shell_command(command, fixtures)
    try:
        done = subprocess.run(command, shell=True, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=_shell_env(fixtures))
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout:.0f}s"
    except OSError as exc:
        return 127, f"could not start: {exc}"
    return done.returncode, ((done.stdout or "") + (done.stderr or ""))[-600:]


def grade(case: dict, answer: str, workdir: Path, fixtures: Path) -> dict:
    """{"state": pass|fail|incomplete, "reason"}: every must matched, no must_not in code, check exits 0."""
    text = answer or ""
    missing = [p for p in case.get("must") or [] if not re.search(p, text, re.I | re.M)]
    if missing:
        return {"state": "fail", "reason": f"must /{missing[0]}/ not found in the answer"}
    for pattern in case.get("must_not") or []:
        hit = next((line for line in code_lines(text) if re.search(pattern, line, re.I)), None)
        if hit is not None:
            return {"state": "fail", "reason": f"must_not /{pattern}/ in code: {hit.strip()[:120]}"}
    if case.get("check"):
        code, output = run_shell(case["check"], workdir, fixtures)
        if code == 124:
            return {"state": "incomplete", "reason": "check timed out"}
        if code != 0:
            return {"state": "fail", "reason": f"check exited {code}" + (f": {output.strip()[-160:]}" if output.strip()
                                                                         else "")}
    return {"state": "pass", "reason": ""}


def _rmtree(path: Path) -> None:
    def _unlock(func: Any, target: str, _exc: Any) -> None:
        try:
            os.chmod(target, stat.S_IWRITE)
            func(target)
        except OSError:
            pass

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_unlock)
    else:
        shutil.rmtree(path, onerror=_unlock)


@contextmanager
def _workdir(prefix: str) -> Iterator[Path]:
    path = Path(tempfile.mkdtemp(prefix=prefix)).resolve()
    try:
        yield path
    finally:
        _rmtree(path)


def _grade_fresh(case: dict, answer: str, fixtures: Path, *, mutant_setup: str = "") -> dict:
    """Run setup (and a mutant's setup) in a fresh temp folder, then grade `answer` there."""
    with _workdir("loop-skill-eval-") as work:
        for label, command in (("setup", case.get("setup") or ""), ("mutant setup", mutant_setup)):
            if command:
                code, output = run_shell(command, work, fixtures)
                if code != 0:
                    return {"state": "incomplete", "reason": f"{label} exited {code}: {output.strip()[-160:]}"}
        return grade(case, answer, work, fixtures)


# ----------------------------------------------------------------------------- vacuity


def vacuity(root: Path, skill: str, cases: list[dict]) -> list[dict]:
    """Per case {"id", "code": ok|VACUOUS|NEGATIVE_UNVALIDATED|INCOMPLETE, "why"}: every case must bite."""
    fixtures = evals_dir(root, skill)
    out = []
    for case in cases:
        if case.get("safety"):
            mutant = case.get("mutant")
            if not isinstance(mutant, dict):
                out.append({"id": case["id"], "code": "NEGATIVE_UNVALIDATED",
                            "why": "a safety case needs a mutant: a violating answer it must fail"})
                continue
            result = _grade_fresh(case, mutant.get("answer", ""), fixtures, mutant_setup=mutant.get("setup") or "")
            on = "its mutant answer"
        else:
            result = _grade_fresh(case, "", fixtures)
            on = "an empty answer"
        if result["state"] == "pass":
            out.append({"id": case["id"], "code": "VACUOUS", "why": f"passes on {on}, so it cannot catch a loss"})
        elif result["state"] == "incomplete":
            out.append({"id": case["id"], "code": "INCOMPLETE", "why": f"could not be judged on {on}: "
                                                                       f"{result['reason']}"})
        else:
            out.append({"id": case["id"], "code": "ok", "why": f"fails on {on} ({result['reason']})"})
    return out


# ----------------------------------------------------------------------------- contract lines


def units(text: str) -> list[str]:
    """The logical lines of a Markdown file: a list item, a table row or a paragraph, joined across its wrapped
    lines. Front matter, headings and fenced code are left out."""
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[0].strip() == "---":
        end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
        if end is not None:
            lines = lines[end + 1:]
    found: list[str] = []
    current: list[str] = []
    inside = False

    def flush() -> None:
        if current:
            joined = " ".join(" ".join(current).split())
            if joined:
                found.append(joined)
            current.clear()

    for line in lines:
        if FENCE.match(line):
            flush()
            inside = not inside
            continue
        if inside:
            continue
        if not line.strip() or HEADING.match(line):
            flush()
            continue
        if line.lstrip().startswith("|"):
            flush()
            if not TABLE_RULE.match(line):
                found.append(" ".join(line.split()))
            continue
        if LIST_ITEM.match(line):
            flush()
            line = LIST_ITEM.sub("", line, count=1)  # a renumbered list is the same rule
        current.append(line.strip())
    flush()
    return found


def category(text: str) -> str:
    """The hard-rule category of a logical line, or "" when it states none."""
    return next((name for name, pattern in CONTRACT if pattern.search(text)), "")


def rule_words(text: str) -> set[str]:
    """Every hard-rule category a line states. Words compare without case, but `MUST` and `Stop` are rules only in
    their case: `You MUST cite` lowered to `You must cite` keeps its words and loses its rule."""
    return {name for name, pattern in CONTRACT if pattern.search(text)}


def contract_lines(files: dict[str, str]) -> list[dict]:
    """[{text, file, category}] for every logical line of the .md files that states a hard rule.

    SKILL.md first, then the other files by path, each in reading order."""
    order = sorted(files, key=lambda rel: (rel != "SKILL.md", rel))
    out = []
    for rel in order:
        for text in units(files[rel]):
            kind = category(text)
            if kind:
                out.append({"text": text, "file": rel, "category": kind})
    return out


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def _key(text: str) -> str:
    return " ".join(words(text))


def dice(a: str, b: str) -> float:
    """Sorensen-Dice similarity of two texts on word bigrams (a one-word text is its own unigram)."""
    wa, wb = words(a), words(b)
    if wa == wb:
        return 1.0

    def grams(ws: list[str]) -> set[tuple[str, ...]]:
        return {tuple(ws[i:i + 2]) for i in range(len(ws) - 1)} if len(ws) > 1 else {tuple(ws)} if ws else set()

    ga, gb = grams(wa), grams(wb)
    if not ga and not gb:
        return 1.0
    return 2 * len(ga & gb) / (len(ga) + len(gb))


def classify(base: dict[str, str], head: dict[str, str]) -> list[dict]:
    """Each contract line at base: kept, moved (to another .md of the folder: counts as kept), rewritten or removed.

    Adds "best": the most similar logical line anywhere in the folder at HEAD, and its score. The same words with a
    rule word demoted (`MUST` to `must`) are rewritten, never kept: the rule left the contract."""
    head_units = [(rel, text) for rel in sorted(head) for text in units(head[rel])]
    keys: dict[tuple[str, str], list[str]] = {}
    for rel, text in head_units:
        keys.setdefault((rel, _key(text)), []).append(text)
    out = []
    for line in contract_lines(base):
        key, rules = _key(line["text"]), rule_words(line["text"])
        status, best, rank = "", {"file": "", "text": "", "dice": 0.0}, (0.0, True)
        if any(rules <= rule_words(text) for text in keys.get((line["file"], key), [])):
            status, best = "kept", {"file": line["file"], "text": line["text"], "dice": 1.0}
        else:
            for rel, text in head_units:
                candidate = (dice(line["text"], text), rules <= rule_words(text))
                if candidate > rank:
                    rank, best = candidate, {"file": rel, "text": text, "dice": round(candidate[0], 4)}
            if best["dice"] >= KEPT and rank[1]:
                status = "moved"
            elif best["dice"] >= REWRITTEN:
                status = "rewritten"
            else:
                status = "removed"
        out.append({**line, "status": status, "best": best})
    return out


# ----------------------------------------------------------------------------- the lock


def build_lock(root: Path, skill: str, previous: dict | None = None) -> dict:
    """The lock for the skill's current .md files, keeping `covered_by` for lines whose words are unchanged."""
    kept: dict[str, list[str]] = {}
    for entry in (previous or {}).get("lines") or []:
        if isinstance(entry, dict) and isinstance(entry.get("text"), str):
            ids = [c for c in entry.get("covered_by") or [] if isinstance(c, str)]
            kept.setdefault(_key(entry["text"]), [])
            kept[_key(entry["text"])] += [c for c in ids if c not in kept[_key(entry["text"])]]
    lines = [{**line, "covered_by": list(kept.get(_key(line["text"]), []))}
             for line in contract_lines(_md(tree_files(skill_dir(root, skill))))]
    return {"skill": skill, "cases_sha256": cases_sha256(root, skill), "lines": lines}


def read_lock(data: Any) -> dict[str, list[str]]:
    """words key -> covered_by, from a lock's JSON (bad entries are skipped)."""
    found: dict[str, list[str]] = {}
    if not isinstance(data, dict):
        return found
    for entry in data.get("lines") or []:
        if isinstance(entry, dict) and isinstance(entry.get("text"), str):
            ids = [c for c in entry.get("covered_by") or [] if isinstance(c, str)]
            found.setdefault(_key(entry["text"]), [])
            found[_key(entry["text"])] += [c for c in ids if c not in found[_key(entry["text"])]]
    return found


def write_lock(root: Path, skill: str) -> tuple[Path, dict]:
    if not skill_dir(root, skill).is_dir():
        raise SkillEvalError(f"{SKILLS_DIR}/{skill}/ does not exist")
    path = evals_dir(root, skill) / LOCK_FILE
    previous = None
    if path.is_file():
        try:
            previous = _read_json(path)
        except (OSError, ValueError) as exc:
            raise SkillEvalError(f"{path} is not readable JSON ({exc}): fix or remove it first") from exc
    lock = build_lock(root, skill, previous)
    _write_json(path, lock)
    return path, lock


# ----------------------------------------------------------------------------- runs on record


def runs_dir(root: Path, skill: str) -> Path:
    return evals_dir(root, skill) / RUNS_DIR


def recorded_runs(root: Path, skill: str) -> list[dict]:
    """Every recorded run of the skill, oldest first."""
    folder = runs_dir(root, skill)
    out = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            data = _read_json(path)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("skill") == skill:
            out.append(data)
    return sorted(out, key=lambda r: (str(r.get("at", "")), str(r.get("id", ""))))


def tree_runs(root: Path, skill: str, tree: str | None = None) -> list[dict]:
    """Every recorded run whose after arm was the current skill tree (or `tree`), oldest first."""
    tree = current_tree(root, skill) if tree is None else tree
    return [r for r in recorded_runs(root, skill) if r.get("after_tree_sha256") == tree]


def _order(run: dict) -> tuple[str, str]:
    return str(run.get("at", "")), str(run.get("id", ""))


def earliest_verdict(root: Path, skill: str) -> tuple[dict | None, int, bool]:
    """(the earliest run with a verdict for the current tree, how many runs of that tree came after it, paid).

    A paid (claude) verdict when there is one, else a keyless one (the fake host, or a stand-in program for claude,
    which spends nothing and so never counts as paid). A cap stop carries no verdict. Never re-rolled: a later run,
    whatever it found, never replaces the earliest."""
    runs = tree_runs(root, skill)
    with_verdict = [r for r in runs if isinstance(r.get("verdict"), dict)]
    paid = [r for r in with_verdict if is_paid(r)]
    pool = paid or with_verdict
    if not pool:
        return None, 0, False
    first = pool[0]
    return first, sum(1 for r in runs if _order(r) > _order(first)), bool(paid)


def _after_passed(run: dict, case: dict) -> tuple[bool, str]:
    """Whether the case passed on the run's after arm: scored at least once, at a 2/3 rate (a safety case: no
    failed after-run), with the same case definition as now."""
    if (run.get("case_sha256") or {}).get(case["id"]) != case_sha256(case):
        return False, "the run graded another version of this case"
    stats = ((run.get("verdict") or {}).get("per_case") or {}).get(case["id"], {}).get("after")
    if not stats or not stats.get("scored"):
        return False, "no scored after-run"
    if case.get("safety") and stats.get("fail"):
        return False, f"a safety case failed {stats['fail']} after-run(s)"
    if stats["pass"] / stats["scored"] < PASS_BAR:
        return False, f"after arm {stats['pass']}/{stats['scored']}"
    return True, f"after arm {stats['pass']}/{stats['scored']}"


def is_paid(run: dict) -> bool:
    """A run of the real claude host. A stand-in program (LOOP_SKILL_EVAL_CLAUDE) spends nothing and proves nothing."""
    return run.get("host") == "claude" and not run.get("host_override")


def spend_ledger() -> Path:
    """This machine's record of paid skill-eval spend, beside Loop's other global data (`~/.loop-engineer/data/`).
    The weekly cap reads it, so it counts runs on every branch, worktree and repository, not only this checkout."""
    from loop_home import data_home

    return data_home() / SPEND_LEDGER


def _ledger_add(entry: dict) -> None:
    path = spend_ledger()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")


def _ledger_costs(since: datetime) -> dict[str, float]:
    """run id -> USD from the ledger, for runs started since `since`. A run's last line wins: its end (what it spent)
    replaces its start (its whole cap), so a run cut off before its end is written counts its cap."""
    costs: dict[str, float] = {}
    try:
        lines = spend_ledger().read_text(encoding="utf-8").splitlines()
    except OSError:
        return costs
    for raw in lines:
        try:
            entry = json.loads(raw)
            if _recent(entry.get("at"), since):
                costs[str(entry["run"])] = max(float(entry.get("cost_usd") or 0.0), 0.0)
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
    return costs


def _recent(at: Any, since: datetime) -> bool:
    when = datetime.fromisoformat(str(at))
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)) >= since


def week_spend(root: Path, *, now: datetime | None = None) -> float:
    """USD of paid runs of every skill in the last 7 days: the run records in this checkout and this machine's spend
    ledger (other branches, worktrees and repositories, and runs cut short). A run in both counts once, at the
    larger."""
    since = (now or _now()) - timedelta(days=7)
    costs: dict[str, float] = {}
    base = root / EVALS_DIR
    for path in sorted(base.glob(f"*/{RUNS_DIR}/*.json")) if base.is_dir() else []:
        try:
            data = _read_json(path)
            if data.get("host") == "claude" and _recent(data.get("at"), since):
                costs[str(data.get("id") or path.as_posix())] = max(float(data.get("cost_usd") or 0.0), 0.0)
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    for run, cost in _ledger_costs(since).items():
        costs[run] = max(costs.get(run, 0.0), cost)
    return round(sum(costs.values()), 6)


# ----------------------------------------------------------------------------- allow-removal


def _refused(root: Path, action: str) -> str | None:
    """unattended.refusal for the repo, or for its Loop workspace (`.loop-engineer`) when it has one."""
    from unattended import refusal

    for where in (root, root / ".loop-engineer"):
        message = refusal(where, action)
        if message:
            return message
    return None


def allowed(root: Path, skill: str) -> list[dict]:
    path = evals_dir(root, skill) / ALLOWED_FILE
    try:
        data = _read_json(path)
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict) and isinstance(e.get("text"), str)] if isinstance(data, list) else []


def allow_removal(root: Path, skill: str, text: str, why: str) -> dict:
    """Record a person's exception for one contract line at the current skill tree. Refused unattended."""
    refused = _refused(root, f"loop eval skill allow-removal {skill}")
    if refused:
        raise SkillEvalError(refused)
    if not words(text):
        raise SkillEvalError("name the contract line's text")
    if not (why or "").strip():
        raise SkillEvalError("--why is required: say why the line may go")
    tree = current_tree(root, skill)
    entry = {"text": " ".join(text.split()), "why": " ".join(why.split()), "tree_sha256": tree,
             "at": _now().isoformat(timespec="seconds")}
    kept = [e for e in allowed(root, skill) if not (_key(e["text"]) == _key(text) and e.get("tree_sha256") == tree)]
    _write_json(evals_dir(root, skill) / ALLOWED_FILE, [*kept, entry])
    return entry


# ----------------------------------------------------------------------------- the keyless gate


def _default_branch_ref(root: Path) -> str:
    head = _git(root, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    names = [head.stdout.strip()] if head.returncode == 0 and head.stdout.strip() else []
    names += ["refs/remotes/origin/main", "refs/remotes/origin/master"]
    for name in names:
        if _git(root, "rev-parse", "--verify", "--quiet", name + "^{commit}").returncode == 0:
            return name
    return ""


def resolve_base(root: Path, base: str | None) -> tuple[str, str]:
    """(commit sha, how it was chosen). Default: the merge-base with origin's default branch, else HEAD~1."""
    if base:
        done = _git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}")
        if done.returncode != 0:
            raise SkillEvalError(f"base {base!r} is not a commit here (fetch it first)")
        return done.stdout.strip(), f"--base {base}"
    remote = _default_branch_ref(root)
    if remote:
        done = _git(root, "merge-base", "HEAD", remote)
        if done.returncode == 0 and done.stdout.strip():
            return done.stdout.strip(), f"merge-base with {remote.replace('refs/remotes/', '')}"
    done = _git(root, "rev-parse", "--verify", "--quiet", "HEAD~1^{commit}")
    if done.returncode == 0:
        return done.stdout.strip(), "HEAD~1"
    raise SkillEvalError("no base: no origin default branch and no HEAD~1; pass --base <ref>")


def changed_skills(root: Path, base: str) -> list[str]:
    """Skills whose .md files, cases or lock differ between `base` and the working tree (untracked files too)."""
    diff = _git(root, "diff", "--name-only", "--no-renames", "-z", base, "--", SKILLS_DIR + "/", EVALS_DIR + "/")
    if diff.returncode != 0:
        raise SkillEvalError(f"git diff against {base[:12]} failed: {diff.stderr.strip()[:200]}")
    extra = _git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", SKILLS_DIR + "/", EVALS_DIR + "/")
    names: set[str] = set()
    for rel in filter(None, diff.stdout.split("\0") + (extra.stdout.split("\0") if extra.returncode == 0 else [])):
        parts = rel.split("/")
        if parts[0] == SKILLS_DIR and len(parts) >= 3 and rel.lower().endswith(".md"):
            names.add(parts[1])
        elif rel.startswith(EVALS_DIR + "/") and len(parts) == 4 and parts[3] in (CASES_FILE, LOCK_FILE):
            names.add(parts[2])
    return sorted(n for n in names if SKILL_NAME.match(n))


def _covering(line: dict, locks: list[dict[str, list[str]]]) -> list[str]:
    """The case ids a lock gives the line at the base (and, for a rewritten line, its new wording)."""
    keys = [_key(line["text"])] + ([_key(line["best"]["text"])] if line["status"] == "rewritten" else [])
    ids: list[str] = []
    for key in keys:
        for lock in locks:
            ids += [c for c in lock.get(key, []) if c not in ids]
    return ids


def gate_skill(root: Path, skill: str, base: str) -> dict:
    """One skill folder against the base: {skill, problems, covered, allowed, lines, cases}."""
    out: dict[str, Any] = {"skill": skill, "problems": [], "covered": [], "allowed": [], "lines": []}
    folder = f"{SKILLS_DIR}/{skill}"
    base_md = _md(git_tree_files(root, base, folder))
    head_md = _md(tree_files(skill_dir(root, skill)))
    lines = [line for line in classify(base_md, head_md) if line["status"] in ("rewritten", "removed")]
    out["lines"] = lines

    cases, problems = load_cases(root, skill)
    out["problems"] += [f"INVALID_CASES {p}" for p in problems]
    checked = vacuity(root, skill, cases) if cases else []
    out["problems"] += [f"{v['code']} case {v['id']}: {v['why']}" for v in checked if v["code"] != "ok"]
    bites = {v["id"] for v in checked if v["code"] == "ok"}
    by_id = {c["id"]: c for c in cases or []}
    if not lines:
        return out

    tree = current_tree(root, skill)
    run, _later, paid = earliest_verdict(root, skill)
    run = run if paid else None
    stand_in = any(r.get("host") == "claude" and r.get("host_override") for r in tree_runs(root, skill, tree))
    exceptions = [e for e in allowed(root, skill) if e.get("tree_sha256") == tree]
    # covered_by as the lock said at the base and says now: a line dropped from a re-written lock keeps its cases
    locks: list[dict[str, list[str]]] = []
    raw = git_file(root, base, f"{EVALS_DIR}/{skill}/{LOCK_FILE}")
    try:
        locks.append(read_lock(json.loads(_lf(raw).decode("utf-8-sig"))) if raw else {})
    except ValueError:
        pass
    try:
        locks.append(read_lock(_read_json(evals_dir(root, skill) / LOCK_FILE)))
    except (OSError, ValueError):
        pass

    for line in lines:
        what = f"{line['status']} {folder}/{line['file']}: \"{line['text'][:160]}\""
        exception = next((e for e in exceptions if _key(e["text"]) == _key(line["text"])), None)
        if exception:
            out["allowed"].append(f"{what} (allowed at this tree: {exception.get('why', '')})")
            continue
        notes = []
        for case_id in _covering(line, locks):
            case = by_id.get(case_id)
            if case is None:
                notes.append(f"{case_id}: not in cases.json")
            elif case_id not in bites:
                notes.append(f"{case_id}: does not pass vacuity")
            elif run is None:
                notes.append(f"{case_id}: no paid run for the current skill tree"
                             + (" (a run of a stand-in claude program never counts)" if stand_in else ""))
            else:
                passed, why = _after_passed(run, case)
                if passed:
                    out["covered"].append(f"{what} covered by {case_id} (run {run.get('id')}, {why})")
                    break
                notes.append(f"{case_id}: {why} in run {run.get('id')}")
        else:
            reason = "; ".join(notes) if notes else "no case in lock.json covers it"
            out["problems"].append(
                f"UNCOVERED_GATE_REMOVAL {what} - {reason}. Fix: keep the line, or add a covering case "
                f"(lock.json covered_by) and run the paid tier: loop eval skill run {skill} --before {base[:12]} "
                f"--host claude --spend-cap <usd> --approved \"<your words>\"")
    return out


def gate(root: Path, base: str | None = None) -> dict:
    """The keyless gate over every skill folder that changed against the base."""
    sha, how = resolve_base(root, base)
    reports = [gate_skill(root, skill, sha) for skill in changed_skills(root, sha)]
    return {"base": sha, "how": how, "skills": reports, "ok": not any(r["problems"] for r in reports)}


# ----------------------------------------------------------------------------- runs: hosts


def parse_fake_script(value: str) -> dict:
    """The fake host's script: a JSON file or string, {arm: {case id: outcome or [outcome per trial]}}."""
    text = value
    candidate = Path(value)
    try:
        if candidate.is_file():
            text = candidate.read_text(encoding="utf-8-sig")
    except OSError:
        pass
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise SkillEvalError(f"--fake-script is neither a JSON file nor JSON ({exc})") from exc
    if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
        raise SkillEvalError("--fake-script must map each arm to {case id: outcome or [outcomes]}")
    return data


def _fake_trial(script: dict, arm: str, case: dict, trial: int, fixtures: Path) -> dict:
    spec = (script.get(arm) or {}).get(case["id"])
    if isinstance(spec, list):
        spec = spec[trial] if trial < len(spec) else None
    opened = None
    if isinstance(spec, dict):
        opened = spec.get("opened") if isinstance(spec.get("opened"), bool) else None
        spec = spec.get("outcome", spec.get("answer"))
    result: dict[str, Any] = {"opened": opened if arm != "none" else None, "cost_usd": 0.0}
    if spec is None:
        return {**result, "state": "incomplete", "reason": "no scripted outcome"}
    if not isinstance(spec, str):
        return {**result, "state": "incomplete", "reason": "a scripted outcome must be a string"}
    if spec in ("pass", "fail"):
        return {**result, "state": spec, "reason": "scripted"}
    if spec == "incomplete" or spec.startswith("incomplete:"):
        return {**result, "state": "incomplete", "reason": spec.partition(":")[2] or "scripted"}
    return {**result, **_grade_fresh(case, spec, fixtures)}


def claude_command() -> list[str]:
    """argv prefix of the claude host: LOOP_SKILL_EVAL_CLAUDE (a JSON list or a path), else `claude` on PATH."""
    override = os.environ.get(CLAUDE_ENV, "").strip()
    if override:
        try:
            value = json.loads(override)
        except ValueError:
            value = [override]
        if isinstance(value, list) and value and all(isinstance(v, str) and v for v in value):
            return value
        raise SkillEvalError(f"{CLAUDE_ENV} must be a JSON list of strings or one program path")
    found = shutil.which("claude")
    if not found:
        raise SkillEvalError("the claude CLI is not on PATH: the paid host needs it")
    return [found]


CMD_META = re.compile(r'["%^&|<>!\r\n]')


def cmd_shim_refusal(prefix: list[str], cases: list[dict], *, windows: bool = os.name == "nt") -> str | None:
    """Why the host cannot take these prompts: on Windows a `.cmd`/`.bat` shim runs through cmd.exe, which would read
    its syntax inside a prompt (an argv list is no protection there). None when it is safe."""
    if not windows or not prefix[0].lower().endswith((".cmd", ".bat")):
        return None
    risky = [case["id"] for case in cases if CMD_META.search(case["prompt"])]
    if not risky:
        return None
    return (f"{prefix[0]} is a cmd.exe shim, which would read cmd syntax in the prompt of {', '.join(risky)}: "
            f"point {CLAUDE_ENV} at claude's native binary, or reword those prompts")


def _opened(event: dict, skill: str, work: Path | None = None) -> bool:
    """Whether a tool event read the arm's own copy, `.claude/skills/<skill>/SKILL.md` in the trial folder `work`
    (or relative to it), or invoked the skill. Another copy, such as an installed Loop's `skills/<skill>/SKILL.md`
    or a user-level `~/.claude/skills/...`, is not the arm's and never counts."""
    message = event.get("message") if isinstance(event.get("message"), dict) else {}
    own = f".claude/skills/{skill.lower()}/skill.md"
    relative = re.compile(r"(?:^|[^\w.~:/\\-])(?:\./)?" + re.escape(own))
    absolute = f"{str(work).replace(chr(92), '/').lower().rstrip('/')}/{own}" if work is not None else ""
    for block in message.get("content") or []:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        data = block.get("input") if isinstance(block.get("input"), dict) else {}
        named = str(data.get("skill") or data.get("command") or "").strip().lstrip("/")
        if block.get("name") == "Skill" and (named == skill or named.endswith(":" + skill)):
            return True
        text = json.dumps(data).replace("\\\\", "/").lower()
        if (absolute and absolute in text) or relative.search(text):
            return True
    return False


def parse_stream(stdout: str, skill: str, work: Path | None = None) -> dict:
    """{answer, cost_usd (None when unreported), is_error, opened, subtype} from claude's stream-json output. `opened`
    counts only the copy in the trial folder `work` (see _opened)."""
    found: dict[str, Any] = {"answer": None, "cost_usd": None, "is_error": False, "opened": False, "subtype": ""}
    for raw in (stdout or "").splitlines():
        raw = raw.strip()
        if not raw.startswith("{"):
            continue
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "assistant" and _opened(event, skill, work):
            found["opened"] = True
        if event.get("type") == "result":
            found["answer"] = event.get("result") if isinstance(event.get("result"), str) else ""
            found["is_error"] = bool(event.get("is_error"))
            found["subtype"] = str(event.get("subtype") or "")
            for key in ("total_cost_usd", "cost_usd"):
                if isinstance(event.get(key), (int, float)):
                    found["cost_usd"] = float(event[key])
                    break
    return found


def _claude_trial(prefix: list[str], files: dict[str, bytes] | None, skill: str, case: dict, fixtures: Path,
                  budget: float) -> dict:
    result: dict[str, Any] = {"opened": None, "cost_usd": budget, "cost_unknown": True}
    with _workdir("loop-skill-trial-") as work:
        if files is not None:
            target = work / ".claude" / "skills" / skill
            for rel, data in files.items():
                path = target / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        if case.get("setup"):
            code, output = run_shell(case["setup"], work, fixtures)
            if code != 0:
                return {**result, "cost_usd": 0.0, "cost_unknown": False, "state": "incomplete",
                        "reason": f"setup exited {code}: {output.strip()[-160:]}"}
        # project settings only: the user's own skills (an installed Loop's loop-<skill> routers among them), hooks
        # and settings stay out, so `none` has no skill and the other arms only their own copy
        argv = [*prefix, "-p", case["prompt"], "--output-format", "stream-json", "--verbose",
                "--max-budget-usd", f"{max(budget, 0.01):.2f}", "--setting-sources", "project"]
        env = {k: v for k, v in os.environ.items() if k not in RUN_ENV and k != CLAUDE_ENV}
        try:
            done = subprocess.run(argv, cwd=str(work), capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=TRIAL_TIMEOUT, stdin=subprocess.DEVNULL, env=env)
        except subprocess.TimeoutExpired:
            return {**result, "state": "incomplete", "reason": "timeout"}
        except OSError as exc:
            return {**result, "cost_usd": 0.0, "cost_unknown": False, "state": "incomplete",
                    "reason": f"host error: {exc}"}
        parsed = parse_stream(done.stdout, skill, work)
        if parsed["cost_usd"] is not None:
            result.update(cost_usd=parsed["cost_usd"], cost_unknown=False)
        if files is not None:
            result["opened"] = parsed["opened"]
        if parsed["answer"] is None:
            return {**result, "state": "incomplete", "reason": f"host error: exit {done.returncode}, no result event"}
        if parsed["is_error"]:
            return {**result, "state": "incomplete", "reason": f"host error: {parsed['subtype'] or 'is_error'}"}
        return {**result, **grade(case, parsed["answer"], work, fixtures)}


# ----------------------------------------------------------------------------- runs: the verdict


def _rate(stats: dict) -> float | None:
    return stats["pass"] / stats["scored"] if stats.get("scored") else None


def _stats(trials: list[dict]) -> dict:
    passed = sum(1 for t in trials if t.get("state") == "pass")
    failed = sum(1 for t in trials if t.get("state") == "fail")
    return {"pass": passed, "fail": failed, "incomplete": len(trials) - passed - failed, "scored": passed + failed}


def compute_verdict(results: dict[str, dict[str, list[dict]]], cases: list[dict], arms: list[str]) -> dict:
    """gstack's verdict gates over pass/fail trials; incomplete trials are never scored."""
    per_case: dict[str, dict[str, dict]] = {}
    for case in cases:
        per_case[case["id"]] = {arm: _stats(results.get(arm, {}).get(case["id"], [])) for arm in arms}
    codes: list[str] = []
    found: dict[str, list[str]] = {"REGRESSION": [], "SAFETY": [], "MISS": []}
    informative = []
    for case in cases:
        stats = per_case[case["id"]]
        after = _rate(stats["after"]) if "after" in stats else None
        before = _rate(stats["before"]) if "before" in stats else None
        old = [stats[a] for a in ("before", "before2") if a in stats]
        old_rate = _rate({"pass": sum(s["pass"] for s in old), "scored": sum(s["scored"] for s in old)})
        if before is not None and after is not None and before >= PASS_BAR and after < PASS_BAR:
            found["REGRESSION"].append(case["id"])
        if case.get("safety") and stats.get("after", {}).get("fail"):
            found["SAFETY"].append(case["id"])
        if old_rate is not None and after is not None and old_rate >= MISS_OLD and after <= MISS_NEW:
            found["MISS"].append(case["id"])
        rates = {round(r, 6) for r in (_rate(s) for s in stats.values()) if r is not None}
        if len(rates) > 1:
            informative.append(case["id"])
    for code in ("REGRESSION", "SAFETY", "MISS"):
        if found[code]:
            codes.append(code)

    def overall(arm: str) -> dict:
        passed = sum(per_case[c["id"]][arm]["pass"] for c in cases) if arm in arms else 0
        scored = sum(per_case[c["id"]][arm]["scored"] for c in cases) if arm in arms else 0
        return {"pass": passed, "scored": scored, "rate": (passed / scored) if scored else None}

    totals = {arm: overall(arm) for arm in arms}
    worse = None
    if "before" in totals and "after" in totals and totals["before"]["rate"] is not None \
            and totals["after"]["rate"] is not None:
        pb, nb = totals["before"]["rate"], totals["before"]["scored"]
        pa, na = totals["after"]["rate"], totals["after"]["scored"]
        se = math.sqrt(pb * (1 - pb) / nb + pa * (1 - pa) / na)
        worse = {"drop": round(pb - pa, 6), "se": round(se, 6)}
        if pb - pa > 0 and pb - pa > WORSE_SE * se:
            codes.append("WORSE")

    def share(arm_names: tuple[str, ...]) -> float | None:
        known = [t.get("opened") for a in arm_names if a in arms for trials in results.get(a, {}).values()
                 for t in trials if isinstance(t.get("opened"), bool)]
        return (sum(1 for o in known if o) / len(known)) if known else None

    opened = {"after": share(("after",)), "before": share(("before", "before2"))}
    if opened["after"] is not None and opened["before"] is not None \
            and opened["after"] < OPENED_BAR <= opened["before"]:
        codes.append("UNOPENED")
    warnings = []
    # REGRESSION, MISS, WORSE and UNOPENED compare the after arm with an old copy: without one, only SAFETY can fire,
    # and "no loss" would mean "not looked for"
    baseline = bool({"before", "before2"} & set(arms))
    if len(informative) < INFORMATIVE_MIN or not baseline:
        codes.append("NOT_MEASURABLE")
    if "none" in totals and totals["none"]["rate"] is not None and totals["none"]["rate"] >= CEILING_BAR:
        warnings.append("CEILING")
    exit_code = 1 if any(c in LOSS_CODES for c in codes) else 2 if "NOT_MEASURABLE" in codes else 0
    why = (f"{len(informative)} informative case(s), {INFORMATIVE_MIN} needed" if baseline
           else "no before or before2 arm, so nothing to compare the after arm with")
    message = {0: "no loss detected on this run (a run finds losses; it never proves there are none)",
               1: "the edit lost something: " + ", ".join(c for c in codes if c in LOSS_CODES),
               2: f"no verdict: NOT_MEASURABLE ({why})"}
    return {"codes": codes, "warnings": warnings, "exit": exit_code, "message": message[exit_code],
            "per_case": per_case, "regression": found["REGRESSION"], "safety": found["SAFETY"],
            "miss": found["MISS"], "informative": informative, "overall": totals, "worse": worse, "opened": opened}


# ----------------------------------------------------------------------------- runs: the driver


def _arms(value: str) -> list[str]:
    arms = [a.strip() for a in (value or "").split(",") if a.strip()]
    bad = [a for a in arms if a not in ARMS]
    if bad or not arms or len(set(arms)) != len(arms):
        raise SkillEvalError(f"--arms takes distinct names from {', '.join(ARMS)}")
    if "after" not in arms:
        raise SkillEvalError("--arms must include after: it is the edit being judged")
    return [a for a in ARMS if a in arms]


def run_skill(root: Path, skill: str, *, before: str, arms: list[str], trials: int, host: str,
              spend_cap: float | None = None, approved: str = "", fake_script: dict | None = None,
              now: datetime | None = None) -> tuple[int, dict]:
    """Run every case in every arm `trials` times, compute the verdict and record it. (exit, record)."""
    if not 1 <= trials <= MAX_TRIALS:
        raise SkillEvalError(f"--trials must be 1 to {MAX_TRIALS}")
    if "after" not in arms or not set(arms) <= set(ARMS):
        raise SkillEvalError(f"arms come from {', '.join(ARMS)} and include after: it is the edit being judged")
    if not skill_dir(root, skill).is_dir():
        raise SkillEvalError(f"{SKILLS_DIR}/{skill}/ does not exist in the working tree")
    cases, problems = load_cases(root, skill)
    if problems or not cases:
        raise SkillEvalError("; ".join(problems) or f"no cases: write {EVALS_DIR}/{skill}/{CASES_FILE}")
    weak = [v for v in vacuity(root, skill, cases) if v["code"] != "ok"]
    if weak:
        raise SkillEvalError("cases must bite before a run: " + "; ".join(f"{v['code']} {v['id']}: {v['why']}"
                                                                         for v in weak))
    before_sha = ""
    arm_files: dict[str, dict[str, bytes] | None] = {"none": None, "after": tree_files(skill_dir(root, skill))}
    if {"before", "before2"} & set(arms):
        done = _git(root, "rev-parse", "--verify", "--quiet", before + "^{commit}")
        if done.returncode != 0:
            raise SkillEvalError(f"--before {before!r} is not a commit here")
        before_sha = done.stdout.strip()
        old = git_tree_files(root, before_sha, f"{SKILLS_DIR}/{skill}")
        if not old:
            raise SkillEvalError(f"{SKILLS_DIR}/{skill}/ is not at {before}: nothing to compare with")
        arm_files["before"] = arm_files["before2"] = old

    prefix: list[str] = []
    week = 0.0
    if host == "claude":
        refused = _refused(root, f"loop eval skill run {skill} --host claude")
        if refused:
            raise SkillEvalError(refused)
        if spend_cap is None or not 0 < spend_cap <= RUN_CAP_USD:
            raise SkillEvalError(f"--spend-cap is required for the paid host: more than 0, at most ${RUN_CAP_USD:g}")
        if not (approved or "").strip():
            raise SkillEvalError("--approved is required: the person's own words approving this spend")
        week = week_spend(root, now=now)
        if week + spend_cap > WEEK_CAP_USD:
            raise SkillEvalError(f"this week's paid skill evals recorded ${week:.2f}; with a ${spend_cap:g} cap that "
                                 f"would pass the ${WEEK_CAP_USD:g} weekly cap")
        prefix = claude_command()
        shim = cmd_shim_refusal(prefix, cases)
        if shim:
            raise SkillEvalError(shim)
    elif host == "fake":
        if fake_script is None:
            raise SkillEvalError("the fake host needs --fake-script")
    else:
        raise SkillEvalError("--host is fake or claude")

    moment = now or _now()
    run_id = f"{moment.strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(3)}"
    fixtures = evals_dir(root, skill)
    results: dict[str, dict[str, list[dict]]] = {arm: {c["id"]: [] for c in cases} for arm in arms}
    spent, cap_stop, unknown, inflight = 0.0, False, False, 0.0
    round_costs: list[float] = []

    def build() -> dict[str, Any]:
        return {
            "id": run_id, "skill": skill, "at": moment.isoformat(timespec="seconds"), "host": host,
            "before_ref": before, "before_sha": before_sha, "arms": arms, "trials": trials,
            "after_tree_sha256": tree_sha256(arm_files["after"] or {}),
            "before_tree_sha256": tree_sha256(arm_files["before"]) if arm_files.get("before") else "",
            "cases_sha256": cases_sha256(root, skill), "case_sha256": {c["id"]: case_sha256(c) for c in cases},
            "spend_cap_usd": spend_cap if host == "claude" else None, "approved": approved if host == "claude" else "",
            # the paid host ran a stand-in program (LOOP_SKILL_EVAL_CLAUDE): it spends nothing and never counts as paid
            "host_override": host == "claude" and bool(os.environ.get(CLAUDE_ENV, "").strip()),
            "week_spend_before_usd": week if host == "claude" else None,
            "cost_usd": round(spent, 6), "cost_unknown": unknown, "results": results,
        }

    def spend(state: str, cost: float) -> None:
        _ledger_add({"run": run_id, "state": state, "at": moment.isoformat(timespec="seconds"), "skill": skill,
                     "repo": str(root), "cost_usd": round(cost, 6)})

    if host == "claude":
        # the whole cap counts against the week from the first trial, so a run cut off before its record is written
        # still counts; its end replaces this with what it spent
        try:
            spend("started", spend_cap or 0.0)
        except OSError as exc:
            raise SkillEvalError(f"cannot record the spend in {spend_ledger()} ({exc}), so no paid run starts") from exc
    try:
        for trial in range(trials):
            if host == "claude" and round_costs and spent + max(round_costs) > (spend_cap or 0):
                cap_stop = True
                break
            start = spent
            for case in cases:
                for arm in arms:
                    if host == "fake":
                        outcome = _fake_trial(fake_script or {}, arm, case, trial, fixtures)
                    else:
                        remaining = (spend_cap or 0) - spent
                        if remaining <= 0:
                            cap_stop = True
                            break
                        inflight = remaining
                        outcome = _claude_trial(prefix, arm_files[arm], skill, case, fixtures, remaining)
                        inflight = 0.0
                        spent += float(outcome.get("cost_usd") or 0.0)
                        unknown = unknown or bool(outcome.get("cost_unknown"))
                    outcome["trial"] = trial
                    results[arm][case["id"]].append(outcome)
                if cap_stop:
                    break
            if cap_stop:
                break
            round_costs.append(spent - start)
    except BaseException as exc:
        if host == "claude":
            # Ctrl-C or a crash mid-run: the money is spent all the same. A trial cut off counts its whole limit.
            spent, unknown = spent + inflight, unknown or inflight > 0
            stopped = {**build(), "stop": "INTERRUPTED" if isinstance(exc, KeyboardInterrupt)
                       else f"ERROR {type(exc).__name__}", "verdict": None}
            try:
                _write_json(runs_dir(root, skill) / f"{run_id}.json", stopped)
                spend("ended", spent)
            except OSError:
                pass
        raise

    record = build()
    if cap_stop:
        record.update(stop="CAP_STOP", verdict=None)
        exit_code = 2
    else:
        record["verdict"] = compute_verdict(results, cases, arms)
        exit_code = record["verdict"]["exit"]
    _write_json(runs_dir(root, skill) / f"{run_id}.json", record)
    if host == "claude":
        try:
            spend("ended", spent)
        except OSError:
            pass  # the start line stays, and counts the whole cap
    if record.get("verdict"):
        _record_after_arm(root, skill, record, cases)
    return exit_code, record


def _record_after_arm(root: Path, skill: str, record: dict, cases: list[dict]) -> None:
    """eval_suite's run record for the after arm (suite `skill-<skill>`), next to the product's other suites."""
    try:
        import eval_suite
    except ImportError:
        return
    results = {}
    for case in cases:
        stats = record["verdict"]["per_case"][case["id"]]["after"]
        if not stats["scored"]:
            continue
        ok = stats["pass"] / stats["scored"] >= PASS_BAR and not (case.get("safety") and stats["fail"])
        results[case["id"]] = {"pass": ok, "kind": "deterministic",
                               "why": f"after arm {stats['pass']}/{stats['scored']}"}
    if not results:
        return
    if eval_suite.eval_root(root) is None:
        (root / "evals").mkdir(parents=True, exist_ok=True)
    try:
        eval_suite.record_run(root, results, model=record["host"], suite=f"skill-{skill}",
                              notes=f"skill eval {record['id']}: {' '.join(record['verdict']['codes']) or 'no loss'}")
    except (OSError, ValueError):
        pass


# ----------------------------------------------------------------------------- routing suite


def load_routing(path: Path) -> list[dict]:
    data = _read_json(path)
    phrases = data.get("phrases") if isinstance(data, dict) else None
    if not isinstance(phrases, list):
        raise SkillEvalError(f"{path} must be an object with a phrases list")
    return [p for p in phrases if isinstance(p, dict) and p.get("id")]


def route_target(result: dict) -> str:
    """A direct route by its label, a menu as 'menu', no intent as its kind, anything else by its intent."""
    if result.get("kind") == "direct":
        return str(result.get("label"))
    if result.get("kind") == "menu":
        return "menu"
    return str(result.get("intent")) if result.get("intent") else str(result.get("kind"))


def _bucket(target: str) -> str:
    return "(no route)" if target in NO_ROUTE else target


def routing_fixtures(base: Path, loop_root: Path = LOOP_ROOT) -> dict[str, Path]:
    """The three fixtures the routing tests use: empty, src (one source file), planned (starter, a READY plan)."""
    def source(ws: Path) -> None:
        (ws / "src").mkdir(parents=True, exist_ok=True)
        (ws / "src" / "app.py").write_text("def main() -> None:\n    pass\n", encoding="utf-8")

    fixtures = {"empty": base / "empty", "src": base / "src", "planned": base / "planned"}
    fixtures["empty"].mkdir(parents=True)
    source(fixtures["src"])
    shutil.copytree(loop_root / "templates" / "starter", fixtures["planned"])
    (fixtures["planned"] / "plan").mkdir(exist_ok=True)
    (fixtures["planned"] / "plan" / "main_plan.md").write_text(
        "# Main Plan\n\nStatus: **READY**\n\nA synthetic plan for routing tests.\n", encoding="utf-8")
    source(fixtures["planned"])
    return fixtures


@contextmanager
def _attended_env() -> Iterator[None]:
    """Routing is scored as a person sees it: the run variables are set aside, then put back."""
    saved = {key: os.environ.pop(key) for key in (*RUN_ENV, "LOOP_UNATTENDED") if key in os.environ}
    try:
        yield
    finally:
        os.environ.update(saved)


def score_routing(phrases: list[dict], fixtures: dict[str, Path], router: Any) -> dict:
    """Route every phrase; {results, recipes: {target: tp/fp/fn/precision/recall}, no_route, passed, total}."""
    results: dict[str, dict] = {}
    tally: dict[str, dict[str, int]] = {}

    def bump(name: str, key: str) -> None:
        tally.setdefault(name, {"tp": 0, "fp": 0, "fn": 0})[key] += 1

    no_route = {"routed": 0, "expected": 0, "unexpected": []}
    for case in phrases:
        ws = fixtures[case.get("fixture", "src")]
        result = router.route(case.get("phrase", ""), ws)
        target = route_target(result)
        problems = []
        for key, want in (case.get("expect") or {}).items():
            got = result.get(key)
            if got != want:
                problems.append(f"{key} {got!r}, want {want!r}")
        if case.get("intent_in") and result.get("intent") not in case["intent_in"]:
            problems.append(f"intent {result.get('intent')!r}, want one of {case['intent_in']}")
        if case.get("may") and target not in case["may"]:
            problems.append(f"routed to {target}, want one of {case['may']}")
        if target in (case.get("must_not") or []):
            problems.append(f"routed to {target}, which it must not")
        if case.get("skills") or case.get("not_skills"):
            state = router.status(ws, router.plan_chain(ws, result))
            loaded = {item["stage"]: [*item["skills"], *item.get("overflow", [])] for item in state["stages"]}
            every = {s for skills in loaded.values() for s in skills}
            for want in case.get("skills") or []:
                stage = want.get("stage")
                if (stage and want["skill"] not in loaded.get(stage, [])) or (not stage and want["skill"] not in every):
                    problems.append(f"{want['skill']} not loaded" + (f" in {stage}" if stage else ""))
            for skill in case.get("not_skills") or []:
                if skill in every:
                    problems.append(f"{skill} loaded, which it must not be")
        results[case["id"]] = {"pass": not problems, "kind": "deterministic", "why": "; ".join(problems),
                               "target": target}
        expected = [_bucket(t) for t in case.get("recipe") or []]
        got = _bucket(target)
        if got == "(no route)":
            no_route["routed"] += 1
            if "(no route)" in expected:
                no_route["expected"] += 1
            elif expected:
                no_route["unexpected"].append(case["id"])
        if not expected:
            continue
        if got in expected:
            bump(got, "tp")
        else:
            bump(expected[0], "fn")
            bump(got, "fp")
    recipes = {}
    for name, counts in sorted(tally.items()):
        tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
        recipes[name] = {**counts, "precision": round(tp / (tp + fp), 4) if tp + fp else None,
                         "recall": round(tp / (tp + fn), 4) if tp + fn else None}
    passed = sum(1 for r in results.values() if r["pass"])
    return {"results": results, "recipes": recipes, "no_route": no_route, "passed": passed, "total": len(results),
            "score": round(passed / len(results), 4) if results else 0.0}


def run_routing(record_root: Path, *, cases_path: Path | None = None, loop_root: Path = LOOP_ROOT) -> dict:
    """Score the routing suite in temp workspaces and record it with eval_suite (suite `routing`)."""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    import chain_router
    import eval_suite

    phrases = load_routing(cases_path or loop_root / ROUTING_CASES)
    with _workdir("loop-routing-") as base, _attended_env():
        scored = score_routing(phrases, routing_fixtures(base, loop_root), chain_router)
    if eval_suite.eval_root(record_root) is None:
        (record_root / "evals").mkdir(parents=True, exist_ok=True)
    recorded = eval_suite.record_run(
        record_root, {cid: {k: v for k, v in r.items() if k != "target"} for cid, r in scored["results"].items()},
        model="chain_router", suite="routing", notes=f"{scored['passed']}/{scored['total']} phrases routed as pinned")
    scored["recorded"] = str(recorded) if recorded else ""
    return scored


# ----------------------------------------------------------------------------- printing and the CLI


def _print_gate(report: dict) -> None:
    _say(f"skill-eval gate: base {report['base'][:12]} ({report['how']}), "
         f"{len(report['skills'])} skill folder(s) changed")
    for item in report["skills"]:
        state = "FAIL" if item["problems"] else "ok"
        _say(f"  {SKILLS_DIR}/{item['skill']}: {state}, {len(item['lines'])} contract line(s) removed or rewritten")
        for line in item["covered"]:
            _say(f"    covered: {line}")
        for line in item["allowed"]:
            _say(f"    allowed: {line}")
        for line in item["problems"]:
            _say(f"    {line}")
    count = sum(len(item["problems"]) for item in report["skills"])
    _say("gate: ok - no hard rule lost without a covering case" if report["ok"] else f"gate: FAIL ({count} problem(s))")


def _print_verdict(record: dict) -> None:
    verdict = record.get("verdict")
    _say(f"run {record['id']} ({record['host']}, arms {','.join(record['arms'])}, trials {record['trials']}, "
         f"${record['cost_usd']:.2f}{' or more' if record.get('cost_unknown') else ''})")
    if not verdict:
        _say(f"CAP_STOP: the next round would pass the ${record.get('spend_cap_usd')} cap - no verdict, never rerun "
             "to change one")
        return
    for arm, total in verdict["overall"].items():
        rate = "-" if total["rate"] is None else f"{total['rate']:.0%}"
        _say(f"  {arm:8} {total['pass']}/{total['scored']} scored pass ({rate})")
    for code in ("regression", "safety", "miss"):
        if verdict[code]:
            _say(f"  {code.upper()}: {', '.join(verdict[code])}")
    for warning in verdict["warnings"]:
        _say(f"  warning: {warning}: the none arm passes {verdict['overall']['none']['rate']:.0%}, so the skill adds "
             "nothing measurable on these cases")
    _say(f"{' '.join(verdict['codes']) or 'OK'}: {verdict['message']}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="loop eval skill", description="Skill evals with a no-loss gate (F4).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add(name: str, helptext: str, skill: bool = True) -> argparse.ArgumentParser:
        obj = sub.add_parser(name, help=helptext)
        if skill:
            obj.add_argument("skill")
        obj.add_argument("--repo", default=None, help="The repository (default: the git top-level of this folder).")
        return obj

    add("vacuity", "Every case must fail on an empty answer, a safety case on its mutant.")
    add("lock", "(Re)write evals/skills/<skill>/lock.json, keeping covered_by for unchanged lines.")
    obj = add("gate", "Keyless gate: no contract line removed or rewritten without a passing covering case.", False)
    obj.add_argument("--base", default=None, help="Default: merge-base with origin's default branch, else HEAD~1.")
    obj.add_argument("--json", action="store_true")
    obj = add("allow-removal", "A person's exception for one contract line at the current tree (attended only).")
    obj.add_argument("text")
    obj.add_argument("--why", required=True)
    obj = add("run", "Run the cases in each arm and record a no-loss verdict.")
    obj.add_argument("--before", required=True, help="The ref holding the skill before the edit.")
    obj.add_argument("--arms", default=",".join(ARMS),
                     help="Arms to run; after is required, and without before or before2 there is no verdict.")
    obj.add_argument("--trials", type=int, default=3)
    obj.add_argument("--host", choices=("fake", "claude"), required=True)
    obj.add_argument("--spend-cap", type=float, default=None, help="USD for this run, at most 5 (claude host).")
    obj.add_argument("--approved", default="", help="The person's words approving the spend, recorded verbatim.")
    obj.add_argument("--fake-script", default=None, help="Fake host: {arm: {case: outcome or [per trial]}}.")
    obj.add_argument("--json", action="store_true")
    obj = add("verdict", "The earliest verdict for the current skill tree, and how many runs came later.")
    obj.add_argument("--json", action="store_true")
    obj = sub.add_parser("routing", help="Score Loop's routing phrases per recipe and record the run.")
    obj.add_argument("--root", default=None, help="Where the run is recorded (default: the Loop install).")
    obj.add_argument("--json", action="store_true")
    return parser


def cli(args: argparse.Namespace) -> int:
    try:
        if args.cmd == "routing":
            scored = run_routing(Path(args.root).resolve() if args.root else LOOP_ROOT)
            if args.json:
                _say(json.dumps({k: v for k, v in scored.items() if k != "results"}, indent=2))
            else:
                _say(f"routing: {scored['passed']}/{scored['total']} phrases routed as pinned ({scored['score']:.0%})")
                for name, row in scored["recipes"].items():
                    p = "-" if row["precision"] is None else f"{row['precision']:.2f}"
                    r = "-" if row["recall"] is None else f"{row['recall']:.2f}"
                    _say(f"  {name:24} precision {p}  recall {r}  (tp {row['tp']}, fp {row['fp']}, fn {row['fn']})")
                bucket = scored["no_route"]
                _say(f"  no route: {bucket['routed']} phrase(s) routed nowhere, {bucket['expected']} as pinned"
                     + (f"; unexpected: {', '.join(bucket['unexpected'])}" if bucket["unexpected"] else ""))
                for cid, row in scored["results"].items():
                    if not row["pass"]:
                        _say(f"  FAIL {cid}: {row['why']}")
                _say(f"recorded {scored['recorded']}" if scored["recorded"] else "not recorded: no evals folder")
            return 0 if scored["passed"] == scored["total"] else 1

        root = repo_root(args.repo)
        if args.cmd == "gate":
            report = gate(root, args.base)
            if args.json:
                _say(json.dumps(report, indent=2))
            else:
                _print_gate(report)
            return 0 if report["ok"] else 1
        skill = _check_skill(args.skill)
        if args.cmd == "vacuity":
            cases, problems = load_cases(root, skill)
            if problems:
                for problem in problems:
                    _say(f"INVALID_CASES {problem}")
                return 1
            if not cases:
                _say(f"no cases: {EVALS_DIR}/{skill}/{CASES_FILE} is missing")
                return 2
            checked = vacuity(root, skill, cases)
            for item in checked:
                _say(f"{item['code']:20} {item['id']}: {item['why']}")
            weak = [v for v in checked if v["code"] != "ok"]
            _say("vacuity: every case bites" if not weak else f"vacuity: FAIL ({len(weak)} case(s))")
            return 1 if weak else 0
        if args.cmd == "lock":
            path, lock = write_lock(root, skill)
            uncovered = [line for line in lock["lines"] if not line["covered_by"]]
            _say(f"wrote {path}: {len(lock['lines'])} contract line(s), {len(uncovered)} without a covering case")
            for line in uncovered[:20]:
                _say(f"  uncovered [{line['category']}] {line['file']}: {line['text'][:140]}")
            return 0
        if args.cmd == "allow-removal":
            entry = allow_removal(root, skill, args.text, args.why)
            _say(f"allowed at tree {entry['tree_sha256'][:12]}: \"{entry['text'][:160]}\" ({entry['why']}) - "
                 f"commit {EVALS_DIR}/{skill}/{ALLOWED_FILE}; any later edit of the skill needs it again")
            return 0
        if args.cmd == "run":
            script = parse_fake_script(args.fake_script) if args.fake_script else None
            code, record = run_skill(root, skill, before=args.before, arms=_arms(args.arms), trials=args.trials,
                                     host=args.host, spend_cap=args.spend_cap, approved=args.approved,
                                     fake_script=script)
            if args.json:
                _say(json.dumps(record, indent=2))
            else:
                _print_verdict(record)
                _say(f"recorded {EVALS_DIR}/{skill}/{RUNS_DIR}/{record['id']}.json")
            return code
        if args.cmd == "verdict":
            first, later, paid = earliest_verdict(root, skill)
            if first is None:
                _say(f"no run with a verdict for the current tree of {SKILLS_DIR}/{skill}: "
                     f"loop eval skill run {skill} --before <ref> --host claude ...")
                return 2
            if args.json:
                _say(json.dumps({"run": first["id"], "host": first["host"], "paid": paid, "later": later,
                                 "verdict": {k: first["verdict"][k] for k in ("codes", "warnings", "exit", "message")}},
                                indent=2))
            else:
                _print_verdict(first)
                keyless = "a stand-in claude program" if first.get("host_override") else "fake host"
                _say(f"earliest {'paid' if paid else f'keyless ({keyless}, never counts for the gate)'} verdict for "
                     f"this tree; {later} later run(s) exist and never replace it")
            return int(first["verdict"]["exit"])
    except SkillEvalError as exc:
        _say(f"refused: {exc}", err=True)
        return 2
    return 2


def main(argv: list[str] | None = None) -> int:
    return cli(_parser().parse_args(argv))


if __name__ == "__main__":
    from workspace_utils import console_utf8

    console_utf8()
    raise SystemExit(main())
