#!/usr/bin/env python3
"""The feature map: `plan/FEATURE_MAP.md`, the product's features as a user reaches them (F2).

A person curates one Markdown table, columns exactly
`| id | Feature | Reached by | Paths | Journey | UI |`:

- `id`: a slug, unique in the file.
- `Reached by`: the route or entry a user takes.
- `Paths`: comma-separated repo globs of the feature's source (`**` crosses folders, `*` does not; a
  path without a wildcard also covers everything under it).
- `Journey`: the app-driver journey id, may be empty.
- `UI`: `yes` or `no`. Review asks for a screenshot of each touched feature whose UI is yes.

Commands (`loop features ...`):

- `draft [--write]` scans the code root for routes with read-only regexes, never importing anything:
  Flask/FastAPI decorators, Express `app|router.(get|post|put|patch|delete)(`, Django `path(` (in a file
  that defines `urlpatterns`), Next.js `pages/**` and `app/**/page.*`, React Router `path=` / `path:` (in a
  file that names `react-router` or `<Route`). It prints the proposed rows. `--write` appends the rows whose
  id is new under a `## Drafted (curate me)` heading and never changes an existing row; it creates the file
  when it is absent. Server routes are drafted `UI: no`, page routes `UI: yes`: the person curates both.
  `--write` is refused in an unattended run (exit 2), and the file is on the run's leash: the map decides which
  changes need a screenshot, so a run never writes it.
- `check` validates the table: it parses, ids are unique slugs, UI is yes or no. A glob that matches no
  file is a warning, never a failure. Exit 0 ok, 1 problems.
- `touched [--base <ref>]` lists the ids whose Paths match a file changed against the base: by default the
  same base review uses, the active chain's start (its own changes plus the diff against its start commit,
  `chain_router._diff_base`), else the merge-base with the default branch.

Paths are relative to the repository top (the code root's git top), or to the code root outside git.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

FEATURE_MAP = "plan/FEATURE_MAP.md"
COLUMNS = ("id", "Feature", "Reached by", "Paths", "Journey", "UI")
HEADER = "| " + " | ".join(COLUMNS) + " |"
SEPARATOR = "|" + "|".join("---" for _ in COLUMNS) + "|"
DRAFTED = "## Drafted (curate me)"
UI_VALUES = ("yes", "no")
# A UI change without a feature map: review asks for visual proof of the change as a whole.
UI_SUFFIXES = (".tsx", ".jsx", ".vue", ".svelte", ".css", ".scss", ".html", ".astro")
ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
SCAN_MAX_FILES = 20_000
SCAN_MAX_BYTES = 1024 * 1024
INTRO = (
    "Features as a user reaches them, one row each. `loop features check` validates the table,\n"
    "`loop features touched` lists the ids a diff touches, and review asks for a screenshot of each\n"
    "touched feature whose UI is yes (`loop bundle shot <id> <png>`). Columns: id (a unique slug),\n"
    "Feature, Reached by (the route or entry a user takes), Paths (comma-separated repo globs of its\n"
    "source), Journey (the app-driver journey id, may be empty), UI (yes or no).\n"
)

# Route patterns. Read-only regexes over the text: nothing is imported or run.
PY_DECORATOR = re.compile(
    r"^[ \t]*@[ \t]*[A-Za-z_][\w.]*\.(route|get|post|put|patch|delete|api_route|websocket)\(\s*[rRbBuU]?[\"']([^\"'\n]*)[\"']",
    re.M)
EXPRESS = re.compile(r"(?<![\w.$])(?:app|router)\.(get|post|put|patch|delete)\(\s*[\"'`]([^\"'`\n]+)[\"'`]")
DJANGO = re.compile(r"(?<![\w.])(?:re_)?path\(\s*r?[\"']([^\"'\n]*)[\"']")
REACT_ROUTER = re.compile(r"(?<![\w.])path\s*(?:=\s*\{?|:)\s*[\"'`]([^\"'`\n]+)[\"'`]")
JS_SUFFIXES = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
NEXT_SUFFIXES = (".js", ".jsx", ".ts", ".tsx", ".mdx")
NEXT_PAGE = re.compile(r"(?:^|/)app/((?:[^/]+/)*)page\.(?:js|jsx|ts|tsx|mdx)$")


class FeatureMapError(ValueError):
    """A feature map that cannot be read or written, with the reason."""


class Refused(FeatureMapError):
    """Refused in an unattended run: exit 2. The map is a person's: a run that wrote it could drop the visual rule."""


# ---------------------------------------------------------------------------- paths and git


def _git(cwd: Path, *args: str):
    import verification

    return verification._git(cwd, *args)  # noqa: SLF001 - the ledger's own git runner


def repo_root(workspace: Path | str) -> Path:
    """What Paths are relative to: the code root's git top, else the code root."""
    import verification

    root = verification.code_root(Path(workspace))
    return verification._git_top(root) or root.resolve()  # noqa: SLF001


def map_path(workspace: Path | str) -> Path:
    return Path(workspace) / FEATURE_MAP


def _files(workspace: Path | str) -> list[str]:
    """Every file a glob may name: tracked and untracked-not-ignored in git, else a walk of the code root."""
    import verification

    root = verification.code_root(Path(workspace))
    top = verification._git_top(root)  # noqa: SLF001
    if top is not None:
        listed = _git(top, "ls-files", "-co", "--exclude-standard", "-z")
        if listed.returncode == 0:
            return sorted(item for item in listed.stdout.split("\0") if item)
    found: list[str] = []
    for path in sorted(root.rglob("*")):
        if len(found) >= SCAN_MAX_FILES:
            break
        if any(part in verification.SKIP_DIRS or part in (".git", ".loop", ".loop-engineer") for part in
               path.relative_to(root).parts):
            continue
        if path.is_file():
            found.append(path.relative_to(root).as_posix())
    return found


# ---------------------------------------------------------------------------- globs


def _norm(path: str) -> str:
    text = str(path or "").strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def glob_regex(pattern: str) -> re.Pattern:
    """A repo glob as a regex over posix paths: `**` crosses folders, `*` and `?` do not. A pattern with no
    wildcard names a file, or a folder and everything under it."""
    raw = _norm(pattern)
    pat = raw.rstrip("/")
    flags = re.I if os.name == "nt" else 0
    if not any(ch in pat for ch in "*?"):
        return re.compile(re.escape(pat) + r"(?:/.*)?", flags)
    if raw.endswith("/"):
        pat += "/**"
    out, i = [], 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out.append(r"(?:.*/)?")
            i += 3
        elif pat.startswith("**", i):
            out.append(r".*")
            i += 2
        elif pat[i] == "*":
            out.append(r"[^/]*")
            i += 1
        elif pat[i] == "?":
            out.append(r"[^/]")
            i += 1
        else:
            out.append(re.escape(pat[i]))
            i += 1
    return re.compile("".join(out), flags)


def matches(globs: list[str], path: str) -> bool:
    rel = _norm(path)
    return any(glob_regex(glob).fullmatch(rel) for glob in globs if _norm(glob))


# ---------------------------------------------------------------------------- parse


def _cells(line: str) -> list[str]:
    """The cells of one table line, split on unescaped pipes."""
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", body)]


def _separator(cells: list[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


def parse(text: str) -> dict:
    """{"rows": [...], "problems": [...], "tables": n}. Every table in the file must carry the exact columns;
    each row is {id, feature, reached_by, paths, journey, ui, line}."""
    lines = text.replace("\r\n", "\n").split("\n")
    rows: list[dict] = []
    problems: list[str] = []
    tables = 0
    i = 0
    while i < len(lines):
        if not lines[i].lstrip().startswith("|"):
            i += 1
            continue
        start = i
        while i < len(lines) and lines[i].lstrip().startswith("|"):
            i += 1
        block = lines[start:i]
        header = _cells(block[0])
        if tuple(header) != COLUMNS:
            problems.append(f"line {start + 1}: a table whose columns are not exactly {HEADER}")
            continue
        tables += 1
        if len(block) < 2 or not _separator(_cells(block[1])):
            problems.append(f"line {start + 2}: the header needs a separator line ({SEPARATOR})")
            continue
        for offset, line in enumerate(block[2:], start=start + 3):
            cells = _cells(line)
            if len(cells) != len(COLUMNS):
                problems.append(f"line {offset}: {len(COLUMNS)} cells expected, found {len(cells)}")
                continue
            ident, feature, reached, paths, journey, ui = cells
            rows.append({"id": ident, "feature": feature, "reached_by": reached,
                         "paths": [p.strip() for p in paths.split(",") if p.strip()],
                         "journey": journey, "ui": ui.strip().lower(), "line": offset})
    return {"rows": rows, "problems": problems, "tables": tables}


def load(workspace: Path | str) -> dict:
    """The parsed map: parse() plus "exists" and "path". A missing file is an empty map."""
    path = map_path(workspace)
    if not path.is_file():
        return {"rows": [], "problems": [], "tables": 0, "exists": False, "path": FEATURE_MAP}
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeError) as exc:
        return {"rows": [], "problems": [f"{FEATURE_MAP} is unreadable: {exc}"], "tables": 0, "exists": True,
                "path": FEATURE_MAP}
    return {**parse(text), "exists": True, "path": FEATURE_MAP}


def is_ui(row: dict) -> bool:
    """UI for the review rule: anything but an explicit `no` counts as UI, so a typo never skips the shot."""
    return str(row.get("ui") or "").strip().lower() != "no"


def touched_rows(rows: list[dict], changed: list[str]) -> list[dict]:
    """The map rows whose Paths match at least one changed file, in map order."""
    return [row for row in rows if row.get("paths") and any(matches(row["paths"], rel) for rel in changed)]


# ---------------------------------------------------------------------------- check


def check(workspace: Path | str) -> tuple[list[str], list[str]]:
    """(problems, warnings). Problems fail `loop features check`; a glob matching nothing only warns."""
    found = load(workspace)
    if not found["exists"]:
        return [f"no {FEATURE_MAP}: `loop features draft --write` drafts one for you to curate"], []
    problems = list(found["problems"])
    warnings: list[str] = []
    if not found["tables"]:
        problems.append(f"{FEATURE_MAP} has no table with the columns {HEADER}")
    seen: dict[str, int] = {}
    files = _files(workspace) if found["rows"] else []
    for row in found["rows"]:
        where = f"line {row['line']}"
        if not ID.fullmatch(row["id"]):
            problems.append(f"{where}: id {row['id']!r} is not a slug (a-z, 0-9 and -)")
        elif row["id"] in seen:
            problems.append(f"{where}: id {row['id']} repeats line {seen[row['id']]}")
        else:
            seen[row["id"]] = row["line"]
        if row["ui"] not in UI_VALUES:
            problems.append(f"{where}: UI is {row['ui']!r}; write yes or no")
        if not row["paths"]:
            warnings.append(f"{where}: {row['id']} has no Paths, so no diff ever touches it")
        for glob in row["paths"]:
            regex = glob_regex(glob)
            if not any(regex.fullmatch(rel) for rel in files):
                warnings.append(f"{where}: {row['id']} glob {glob} matches no file")
    return problems, warnings


# ---------------------------------------------------------------------------- draft


def _slug(route: str) -> str:
    text = re.sub(r"[\[\]{}<>:*?()^$]", " ", route.lower())
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return (text or "home")[:64].strip("-") or "home"


def _route(path: str) -> str:
    path = path.strip()
    path = path.lstrip("^").rstrip("$")
    return path if path.startswith("/") else "/" + path


def _next_route(parts: list[str]) -> str:
    kept = [p for p in parts if p and not (p.startswith("(") and p.endswith(")")) and not p.startswith("@")]
    if kept and kept[-1] == "index":
        kept = kept[:-1]
    return "/" + "/".join(kept)


def _routes_in(rel: str, text: str) -> list[tuple[str, str, bool]]:
    """(method or '', route, ui) found in one file."""
    found: list[tuple[str, str, bool]] = []
    suffix = Path(rel).suffix.lower()
    parts = rel.split("/")
    if suffix == ".py":
        for verb, route in PY_DECORATOR.findall(text):
            method = "" if verb in ("route", "api_route") else ("WS" if verb == "websocket" else verb.upper())
            found.append((method, _route(route), False))
        if "urlpatterns" in text:
            found.extend(("", _route(route), False) for route in DJANGO.findall(text))
    if suffix in JS_SUFFIXES:
        found.extend((verb.upper(), _route(route), False) for verb, route in EXPRESS.findall(text))
        if "react-router" in text or "<Route" in text:
            found.extend(("", _route(route), True) for route in REACT_ROUTER.findall(text)
                         if route.strip() not in ("", "*", "/*"))
    if suffix in NEXT_SUFFIXES and "pages" in parts[:-1]:
        index = parts.index("pages")
        stem = Path(parts[-1]).stem
        if not stem.startswith("_"):
            inner = parts[index + 1:-1] + [stem]
            route = _next_route(inner)
            found.append(("", route, not route.startswith("/api")))
    page = NEXT_PAGE.search(rel)
    if page:
        found.append(("", _next_route(page.group(1).strip("/").split("/")), True))
    return found


def draft(workspace: Path | str) -> list[dict]:
    """Proposed rows, one per route id (routes of one id merge their entries and files), sorted by id."""
    import verification

    workspace = Path(workspace)
    root = verification.code_root(workspace)
    top = repo_root(workspace)
    merged: dict[str, dict] = {}
    for rel in _files(workspace):
        path = top / rel
        try:
            inside = path.resolve().relative_to(root.resolve()).as_posix()
        except (ValueError, OSError):
            continue
        if verification.is_state_path(inside) or verification.is_test_path(inside):
            continue
        if any(part in verification.SKIP_DIRS for part in Path(inside).parts):
            continue
        suffix = path.suffix.lower()
        if suffix not in (".py", *JS_SUFFIXES, ".mdx"):
            continue
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > SCAN_MAX_BYTES:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for method, route, ui in _routes_in(rel, text):
            ident = _slug(route)
            entry = merged.setdefault(ident, {"id": ident, "entries": [], "paths": [], "ui": False})
            shown = f"{method} {route}" if method else route
            if shown not in entry["entries"]:
                entry["entries"].append(shown)
            if rel not in entry["paths"]:
                entry["paths"].append(rel)
            entry["ui"] = entry["ui"] or ui
    rows = []
    for ident in sorted(merged):
        entry = merged[ident]
        words = ident.replace("-", " ")
        rows.append({"id": ident, "feature": words[:1].upper() + words[1:], "reached_by": ", ".join(entry["entries"]),
                     "paths": sorted(entry["paths"]), "journey": "", "ui": "yes" if entry["ui"] else "no"})
    return rows


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


def row_line(row: dict) -> str:
    cells = [row["id"], row["feature"], row["reached_by"], ", ".join(row["paths"]), row["journey"], row["ui"]]
    return "| " + " | ".join(_cell(c) for c in cells) + " |"


def write_draft(workspace: Path | str, rows: list[dict]) -> list[dict]:
    """Append the rows whose id is new under the Drafted heading. Existing rows are never changed. The rows
    written (empty when every id is already in the map). Refused unattended: a person curates the map, and a run
    that drafted one (rows drafted UI `no`) could turn the suffix rule's ask for a screenshot off."""
    import unattended

    refused = unattended.refusal(workspace, "loop features draft --write")
    if refused:
        raise Refused(refused)
    path = map_path(workspace)
    if path.is_file():
        try:
            path.read_bytes().decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise FeatureMapError(f"{FEATURE_MAP} is not UTF-8 ({exc.reason} at byte {exc.start}): save it as "
                                  "UTF-8, then draft again") from exc
        except OSError as exc:
            raise FeatureMapError(f"{FEATURE_MAP} could not be read: {exc}") from exc
    existing = load(workspace)
    known = {row["id"] for row in existing["rows"]}
    fresh = [row for row in rows if row["id"] not in known]
    if not fresh:
        return []
    lines = [row_line(row) for row in fresh]
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "\n".join(["# Feature map", "", INTRO.rstrip("\n"), "", DRAFTED, "", HEADER, SEPARATOR, *lines]) + "\n"
        path.write_bytes(text.encode("utf-8"))
        return fresh
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    eol = "\r\n" if "\r\n" in text else "\n"
    body = text.replace("\r\n", "\n").split("\n")
    heading = next((i for i, line in enumerate(body) if line.strip() == DRAFTED), None)
    if heading is None:
        while body and not body[-1].strip():
            body.pop()
        body += ["", DRAFTED, "", HEADER, SEPARATOR, *lines, ""]
    else:
        end = heading + 1
        while end < len(body) and not body[end].lstrip().startswith("|") and not re.match(r"\s{0,3}#{1,6}\s", body[end]):
            end += 1
        if end < len(body) and body[end].lstrip().startswith("|"):
            while end < len(body) and body[end].lstrip().startswith("|"):
                end += 1
            body[end:end] = lines
        else:
            body[heading + 1:heading + 1] = ["", HEADER, SEPARATOR, *lines]
    out = eol.join(body)
    if not out.endswith(eol):
        out += eol
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + out.encode("utf-8"))
    return fresh


# ---------------------------------------------------------------------------- the base and the diff


def active_chain(workspace: Path | str) -> dict | None:
    """The chain in the session state, or None."""
    try:
        import chain_router

        return chain_router._stored_chain(Path(workspace))  # noqa: SLF001 - the one reader of the stored chain
    except Exception as _degraded_exc:  # noqa: BLE001 - no session state reads as no chain
        from degraded import note

        note("feature_map.active_chain", _degraded_exc)
        return None


def _default_ref(top: Path) -> str:
    """origin's default branch as git knows it locally, else a local main or master. No network."""
    head = _git(top, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if head.returncode == 0 and head.stdout.strip():
        return head.stdout.strip()
    for ref in ("origin/main", "origin/master", "main", "master"):
        if _git(top, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode == 0:
            return ref
    return ""


def review_base(workspace: Path | str, chain: dict | None = None) -> str:
    """The base review measures a diff against: the chain's start (its start commit, the empty tree before
    any), else the merge-base of HEAD with the default branch, else HEAD. '' outside git."""
    workspace = Path(workspace)
    chain = chain if chain is not None else active_chain(workspace)
    if chain:
        import chain_router

        return chain_router._diff_base(chain)  # noqa: SLF001 - the same base the review stage reads
    import verification

    top = verification._git_top(verification.code_root(workspace))  # noqa: SLF001
    if top is None:
        return ""
    if _git(top, "rev-parse", "--verify", "--quiet", "HEAD").returncode != 0:
        return EMPTY_TREE
    ref = _default_ref(top)
    if ref:
        base = _git(top, "merge-base", "HEAD", ref)
        if base.returncode == 0 and base.stdout.strip():
            return base.stdout.strip()
    return "HEAD"


def changed(workspace: Path | str, *, base: str | None = None, chain: dict | None = None,
            own: list[str] | None = None) -> list[str]:
    """Source files changed against the base, state files left out, repo-relative.

    In a chain with no explicit base: what the review reads. The chain's own changes (`own`, else
    `chain_router._Ctx.changes`, which compare each path with its content at the chain start and work outside
    git too) plus, in git, every file that differs from the chain's start commit and the untracked ones, so work
    already in the tree when the chain started (a `code-review` of uncommitted changes) counts too. Otherwise
    the git diff against `base` (default: review_base) plus untracked files."""
    workspace = Path(workspace)
    if base is None:
        chain = (active_chain(workspace) or {}) if chain is None else chain
        if chain:
            import chain_router

            mine = list(own) if own is not None else list(chain_router._Ctx(workspace, chain).changes)  # noqa: SLF001
            try:
                since = _diffed(workspace, chain_router._diff_base(chain))  # noqa: SLF001
            except FeatureMapError:  # the start commit is gone (a rebase or a gc): the changes against HEAD
                import verification

                since = verification.changed_files(workspace)
            return sorted(set(mine) | set(since))
        base = review_base(workspace, chain)
    return _diffed(workspace, base)


def _diffed(workspace: Path, base: str) -> list[str]:
    """The git diff against `base` plus untracked files, state files left out; [] outside git."""
    import verification

    root = verification.code_root(workspace)
    top = verification._git_top(root)  # noqa: SLF001
    if top is None or not base:
        return []
    diff = _git(top, "diff", "--name-only", "--no-renames", "-z", base, "--")
    if diff.returncode != 0:
        raise FeatureMapError(f"git diff against {base} failed: {diff.stderr.strip()[-200:]}")
    untracked = _git(top, "ls-files", "-o", "--exclude-standard", "-z")
    names = {item for item in diff.stdout.split("\0") + untracked.stdout.split("\0") if item}
    return sorted(rel for rel in names
                  if not verification.is_state_path(rel) and verification._scoped(rel, top, root))  # noqa: SLF001


def touched(workspace: Path | str, *, base: str | None = None, chain: dict | None = None) -> list[dict]:
    return touched_rows(load(workspace)["rows"], changed(workspace, base=base, chain=chain))


# ---------------------------------------------------------------------------- cli


def _print_rows(rows: list[dict]) -> None:
    print(HEADER)
    print(SEPARATOR)
    for row in rows:
        print(row_line(row))


def cli(workspace: Path, args) -> int:
    """`loop features draft [--write] | check | touched [--base <ref>] [--json]`."""
    command = args.features_cmd
    try:
        if command == "draft":
            rows = draft(workspace)
            known = {row["id"] for row in load(workspace)["rows"]}
            fresh = [row for row in rows if row["id"] not in known]
            if not rows:
                print("No routes found in the code root: write plan/FEATURE_MAP.md by hand "
                      f"({HEADER}).")
                return 0
            print(f"{len(rows)} proposed row(s), {len(fresh)} with a new id:")
            _print_rows(rows)
            if getattr(args, "write", False):
                try:
                    written = write_draft(workspace, rows)
                except Refused as exc:
                    print(f"refused: {exc}", file=sys.stderr)
                    return 2
                if written:
                    print(f"appended {len(written)} row(s) under '{DRAFTED}' in {FEATURE_MAP}: curate them")
                else:
                    print(f"{FEATURE_MAP} already has every id; nothing written")
            return 0
        if command == "check":
            problems, warnings = check(workspace)
            for line in warnings:
                print(f"warning: {line}")
            for line in problems:
                print(f"problem: {line}")
            if problems:
                return 1
            rows = load(workspace)["rows"]
            print(f"{FEATURE_MAP}: {len(rows)} feature(s), {sum(1 for r in rows if r['ui'] == 'yes')} with UI")
            return 0
        if command == "touched":
            found = load(workspace)
            if not found["exists"]:
                print(f"no {FEATURE_MAP}: `loop features draft --write` drafts one", file=sys.stderr)
                return 1
            base = getattr(args, "base", None)
            shown = base or review_base(workspace) or "(no git)"
            files = changed(workspace, base=base)
            rows = touched_rows(found["rows"], files)
            if getattr(args, "json", False):
                print(json.dumps({"base": shown, "changed": files,
                                  "touched": [{"id": r["id"], "ui": r["ui"], "journey": r["journey"]} for r in rows]},
                                 indent=2))
                return 0
            for row in rows:
                print(row["id"])
            print(f"{len(rows)} feature(s) touched by {len(files)} changed file(s) against {shown}", file=sys.stderr)
            return 0
    except FeatureMapError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"unknown features command: {command}", file=sys.stderr)
    return 2


def add_parser(sub) -> None:
    """The `features` subcommands, for loop_cli and main()."""
    obj = sub.add_parser("draft", help="Propose feature rows from the routes in the code (read-only regexes).")
    obj.add_argument("--write", action="store_true", help="Append the rows whose id is new under '## Drafted'.")
    obj.add_argument("--workspace", default=argparse.SUPPRESS)
    obj = sub.add_parser("check", help="Validate plan/FEATURE_MAP.md: exit 0 ok, 1 problems.")
    obj.add_argument("--workspace", default=argparse.SUPPRESS)
    obj = sub.add_parser("touched", help="The feature ids whose Paths match a file changed against the base.")
    obj.add_argument("--base", default=None, help="a git ref (default: the chain start, else the merge-base)")
    obj.add_argument("--json", action="store_true")
    obj.add_argument("--workspace", default=argparse.SUPPRESS)


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(description="The feature map: plan/FEATURE_MAP.md.")
    parser.add_argument("--workspace", default=None)
    add_parser(parser.add_subparsers(dest="features_cmd", required=True))
    args = parser.parse_args(argv)
    return cli(resolve_workspace(getattr(args, "workspace", None)), args)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main())
