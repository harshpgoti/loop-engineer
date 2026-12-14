#!/usr/bin/env python3
"""The evidence bundle review reads first: `.loop/evidence/<chain>/BUNDLE.md`, one per source (F2).

`<chain>` is the active chain's id, or `adhoc-<fingerprint[:8]>` outside a chain. Commands (`loop bundle ...`):

- `shot <feature-id> <image-file>` takes visual proof: a PNG, JPEG or WebP (told by its first bytes, not its
  name) of at most 10 MB, copied to `.loop/evidence/<chain>/shots/<feature-id>-<sha8>.<ext>` and recorded in
  the verification ledger as kind `visual` with the feature id, the image's sha256, the chain and the current
  source fingerprint. With a feature map the id must be one of its rows. Redaction is the harness's job:
  app-driver redacts credentials and personal data before it saves a shot; this copies the image as given.
- `waive-visual "<why>"` records kind `visual-waiver` for the current source with the words (redacted, at most
  500 characters), e.g. "no browser driver installed". Attended only: an unattended run is refused (exit 2),
  since a run must never excuse its own missing proof.
- `write [--catch]` writes BUNDLE.md for the current source, deterministically and with no model: acceptance
  lines and their proof, the new tests and what they catch, the checks that ran, the blast radius, the
  screenshots, and a footer naming the chain, the fingerprint, the base and the time. Each write replaces the
  file. `--catch` runs the configured test command in a scratch worktree at the base with the added or changed
  test files laid over it (under the OS temp folder, removed after) and records a `catch` row: red means the
  new tests fail without the change, green that they pass without it, so they may not test it.

The review stage (chain_router `_x_review`) reads the footer: a verdict counts only when BUNDLE.md exists for
the current fingerprint, names every shot and waiver row recorded for it (its `Proof rows:` line), and the
verdict is newer than it; and a UI change needs a `visual` row or an attended `visual-waiver` row for the
current source (`visual_gap`). A waiver row written inside an unattended run never counts, and a feature map
that does not parse asks for proof of any change until it is fixed. The diff is review's: the chain's own
changes plus, in git, everything that differs from the chain's start commit (`feature_map.changed`).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

EVIDENCE = ".loop/evidence"
BUNDLE = "BUNDLE.md"
SHOTS = "shots"
VISUAL = "visual"
VISUAL_WAIVER = "visual-waiver"
CATCH = "catch"
MAX_SHOT_BYTES = 10 * 1024 * 1024
WHY_CAP = 500
TEXT_CAP = 300
LIST_CAP = 50
CATCH_TIMEOUT = 1800
CATCH_PREFIX = "loop-catch-"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
FOOTER = re.compile(r"^Bundle: chain (?P<chain>\S+) \| fingerprint (?P<fingerprint>\S+) \| base (?P<base>\S+)"
                    r" \| generated (?P<generated>\S+)\s*$", re.M)
# The line above the footer naming every shot and waiver row the bundle saw for its source: a row recorded after
# the write is missing from it, whatever the clocks say (a ledger stamp has whole seconds, a file time does not).
PROOF_ROWS = "Proof rows: "
FORMATS = (("png", b"\x89PNG\r\n\x1a\n"), ("jpg", b"\xff\xd8\xff"))
# What the review stage says when the evidence is not there yet: the commands, verbatim.
BUNDLE_NEEDED = "run loop bundle write, then the fresh review"
VISUAL_NEEDED = ("a UI change without visual proof: loop bundle shot <feature> <png> (app-driver), "
                 "or an attended loop bundle waive-visual \"<why>\"")
REDACTION_NOTE = ("Redaction is the harness's job: app-driver redacts credentials and personal data before it "
                  "saves a shot; `loop bundle shot` copies the image as given.")


class BundleError(ValueError):
    """A shot, waiver or bundle that cannot be taken, with the reason."""


class Refused(BundleError):
    """Refused in an unattended run: exit 2."""


# ---------------------------------------------------------------------------- where


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _safe(text: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", str(text or "")).strip(".-")
    return clean[:96] or "chain"


def fingerprint(workspace: Path | str) -> str:
    import verification

    return verification.source_fingerprint(Path(workspace))


def chain_id(workspace: Path | str, chain: dict | None = None, fp: str | None = None) -> str:
    """The evidence folder's name: the chain's id (None: the active chain), else adhoc-<fingerprint[:8]>."""
    import feature_map

    chain = feature_map.active_chain(workspace) if chain is None else chain
    if chain and chain.get("id"):
        return _safe(str(chain["id"]))
    return f"adhoc-{(fp if fp is not None else fingerprint(workspace))[:8] or 'nosource'}"


def evidence_dir(workspace: Path | str, cid: str) -> Path:
    return Path(workspace) / EVIDENCE / _safe(cid)


def bundle_path(workspace: Path | str, cid: str) -> Path:
    return evidence_dir(workspace, cid) / BUNDLE


def read_footer(path: Path) -> dict | None:
    """The last footer line of a BUNDLE.md as {chain, fingerprint, base, generated}, or None."""
    try:
        text = path.read_bytes()[-4096:].decode("utf-8", errors="replace")
    except OSError:
        return None
    found = list(FOOTER.finditer(text.replace("\r\n", "\n")))
    return found[-1].groupdict() if found else None


def _redact(text: str, cap: int = TEXT_CAP) -> str:
    import chain_router

    return chain_router.redact(str(text or "").replace("\n", " ").strip(), cap)


def _rows(workspace: Path) -> list[dict]:
    import verification

    return verification.records(workspace)


def _for_source(rows: list[dict], kind: str, fp: str) -> list[dict]:
    return [row for row in rows if row.get("kind") == kind and row.get("fingerprint") == fp]


def _waivers(rows: list[dict], fp: str) -> list[dict]:
    """The `visual-waiver` rows for this source a person wrote. A row written inside an unattended run carries
    its run_id (`verification._run_tag`, set last, whoever writes it), and never counts: a run must never excuse
    its own missing proof, through `loop bundle` or around it."""
    return [row for row in _for_source(rows, VISUAL_WAIVER, fp) if "run_id" not in row]


def _proof(rows: list[dict], fp: str) -> list[dict]:
    """What the visual rule reads for this source: its shots and its attended waivers, in ledger order."""
    keep = {id(row) for row in _for_source(rows, VISUAL, fp) + _waivers(rows, fp)}
    return [row for row in rows if id(row) in keep]


# ---------------------------------------------------------------------------- visual proof


def image_kind(head: bytes) -> str | None:
    """png, jpg or webp by the file's first bytes; None for anything else."""
    for ext, magic in FORMATS:
        if head.startswith(magic):
            return ext
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def shot(workspace: Path | str, feature_id: str, image: Path | str, *, chain: dict | None = None) -> dict:
    """Copy one screenshot into the evidence folder and record a `visual` row. The row."""
    import feature_map
    import verification

    workspace = Path(workspace)
    feature_id = str(feature_id or "").strip()
    if not feature_map.ID.fullmatch(feature_id):
        raise BundleError(f"feature id {feature_id!r} is not a slug (a-z, 0-9 and -)")
    mapped = feature_map.load(workspace)["rows"]
    if mapped and feature_id not in {row["id"] for row in mapped}:
        known = ", ".join(sorted({row["id"] for row in mapped})[:20])
        raise BundleError(f"{feature_id} is not in {feature_map.FEATURE_MAP} (ids: {known})")
    source = Path(image)
    try:
        size = source.stat().st_size if source.is_file() else -1
    except OSError:
        size = -1
    if size < 0:
        raise BundleError(f"{image} is not a file")
    if size == 0:
        raise BundleError(f"{image} is empty")
    if size > MAX_SHOT_BYTES:
        raise BundleError(f"{image} is {size:,} bytes; a shot is at most {MAX_SHOT_BYTES:,} (10 MB)")
    with source.open("rb") as handle:
        data = handle.read(MAX_SHOT_BYTES + 1)
    if len(data) > MAX_SHOT_BYTES:
        raise BundleError(f"{image} is over {MAX_SHOT_BYTES:,} bytes (10 MB)")
    ext = image_kind(data[:16])
    if ext is None:
        raise BundleError(f"{image} is not a PNG, JPEG or WebP image (told by its first bytes, not its name)")
    digest = hashlib.sha256(data).hexdigest()
    fp = verification.source_fingerprint(workspace)
    cid = chain_id(workspace, chain, fp)
    target = evidence_dir(workspace, cid) / SHOTS / f"{feature_id}-{digest[:8]}.{ext}"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not (target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == digest):
        temp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        temp.write_bytes(data)
        os.replace(temp, target)
    rel = target.relative_to(workspace).as_posix()
    return verification.record(workspace, kind=VISUAL, command=f"loop bundle shot {feature_id}", exit_code=0,
                               output_tail=rel, fingerprint=fp,
                               extra={"feature": feature_id, "sha256": digest, "chain": cid, "path": rel,
                                      "bytes": len(data), "format": ext})


def waive_visual(workspace: Path | str, why: str, *, chain: dict | None = None) -> dict:
    """Record that this source has no visual proof, and why. Refused unattended. The row."""
    import unattended
    import verification

    workspace = Path(workspace)
    refused = unattended.refusal(workspace, "loop bundle waive-visual")
    if refused:
        raise Refused(refused)
    words = _redact(why, WHY_CAP)
    if not words:
        raise BundleError('say why there is no visual proof: loop bundle waive-visual "<why>"')
    fp = verification.source_fingerprint(workspace)
    cid = chain_id(workspace, chain, fp)
    return verification.record(workspace, kind=VISUAL_WAIVER, command="loop bundle waive-visual", exit_code=0,
                               output_tail=words, fingerprint=fp, extra={"why": words, "chain": cid})


def map_problem(found: dict) -> str:
    """Why a feature map that exists cannot tell which features a change touches ('' when it can): a table that
    does not parse drops rows, and a dropped UI row would otherwise skip its shot."""
    import feature_map

    if not found.get("exists") or not found.get("problems"):
        return ""
    return (f"`{feature_map.FEATURE_MAP}` does not parse ({_redact(found['problems'][0], 160)}; "
            "`loop features check` lists every problem), so the touched features are unknown")


def ui_subjects(workspace: Path | str, changes: list[str]) -> tuple[list[str], bool]:
    """(what needs visual proof, mapped). With a feature map: the touched features whose UI is not `no` (a typo
    asks for proof rather than skipping it). A map that does not parse asks for proof of every change until it is
    fixed. Without one: ['the change'] when a changed file has a UI suffix."""
    import feature_map

    found = feature_map.load(workspace)
    broken = map_problem(found)
    if broken:
        return ([f"every touched feature ({broken}: fix it)"] if changes else []), True
    rows = found["rows"]
    if rows:
        return [row["id"] for row in feature_map.touched_rows(rows, changes) if feature_map.is_ui(row)], True
    ui = [rel for rel in changes if rel.lower().endswith(feature_map.UI_SUFFIXES)]
    return (["the change"] if ui else []), False


def visual_gap(workspace: Path | str, fp: str, changes: list[str], rows: list[dict]) -> list[str]:
    """What still lacks visual proof for this source: [] when nothing needs it, every subject has a `visual` row
    for the fingerprint, or an attended `visual-waiver` row covers the source."""
    subjects, mapped = ui_subjects(workspace, changes)
    if not subjects or _waivers(rows, fp):
        return []
    shots = _for_source(rows, VISUAL, fp)
    if not mapped:
        return [] if shots else subjects
    have = {str(row.get("feature") or "") for row in shots}
    return [subject for subject in subjects if subject not in have]


def read_proof(path: Path) -> set[str] | None:
    """The shot and waiver row ids a BUNDLE.md names on its `Proof rows:` line, or None without one."""
    try:
        text = path.read_bytes()[:4 * 1024 * 1024].decode("utf-8", errors="replace")
    except OSError:
        return None
    found = [line for line in text.replace("\r\n", "\n").split("\n") if line.startswith(PROOF_ROWS)]
    if not found:
        return None
    named = found[-1][len(PROOF_ROWS):].strip()
    return set() if named == "none" else {item.strip() for item in named.split(",") if item.strip()}


def bundle_problem(workspace: Path | str, chain: dict | None, fp: str, rows: list[dict]) -> tuple[str, float | None]:
    """('', the bundle's mtime) when BUNDLE.md is there for this source and names every shot and attended waiver
    recorded for it; else (what is wrong, None)."""
    import chain_router

    path = bundle_path(workspace, chain_id(workspace, chain, fp))
    footer = read_footer(path)
    if footer is None:
        return f"no {BUNDLE} for this chain", None
    if footer["fingerprint"] != fp:
        return f"{BUNDLE} is for source {footer['fingerprint'][:12]}, not {fp[:12]}", None
    made = chain_router._mtime(path)  # noqa: SLF001 - the router's own clock reader
    seen = read_proof(path)
    if made is None or seen is None or any(str(row.get("id")) not in seen for row in _proof(rows, fp)):
        return f"a screenshot or waiver is newer than {BUNDLE}", None
    return "", made


# ---------------------------------------------------------------------------- catch


def _sweep_catch(top: Path) -> None:
    """Scratch worktrees a killed `--catch` left: removed once a day old, as prove's are."""
    import checks

    checks._git(top, "worktree", "prune")  # noqa: SLF001
    temp = os.path.normcase(str(Path(tempfile.gettempdir()).resolve()))
    for line in checks._git(top, "worktree", "list", "--porcelain").stdout.splitlines():  # noqa: SLF001
        if not line.startswith("worktree "):
            continue
        with contextlib.suppress(OSError):
            holder = Path(line[len("worktree "):].strip()).resolve().parent
            if holder.name.startswith(CATCH_PREFIX) and os.path.normcase(str(holder.parent)) == temp \
                    and time.time() - holder.stat().st_mtime >= checks.STALE_AFTER_S:
                checks._remove_scratch(top, holder)  # noqa: SLF001


def run_catch(workspace: Path | str, tests: list[str], base: str, *, fp: str, cid: str,
              timeout: int = CATCH_TIMEOUT) -> dict:
    """Run the configured test command at `base` with `tests` (repo-relative) laid over it, and record a
    `catch` row: red (the tests fail without the change), green (they pass without it) or timeout."""
    import checks
    import verification
    from runtime_storage import scratch_env

    workspace = Path(workspace)
    root = verification.code_root(workspace)
    top = verification._git_top(root)  # noqa: SLF001
    if top is None:
        raise BundleError("--catch needs git: the base is a commit")
    if not base or base == EMPTY_TREE:
        raise BundleError("--catch needs a base commit, and this change has none (it started before the first commit)")
    command = (verification._dev_config(workspace).get("test") or {}).get("command")  # noqa: SLF001
    if not command:
        raise BundleError('no test command configured: .loop/dev_config.json {"test": {"command": "..."}}')
    present = [rel for rel in tests if (top / rel).is_file()]
    if not present:
        raise BundleError("no added or changed test file to run without the change")
    _sweep_catch(top)
    notes: list[str] = []
    started = time.monotonic()
    try:
        with checks._scratch(top, base, prefix=CATCH_PREFIX) as scratch:  # noqa: SLF001
            for rel in present:
                target = scratch.wt / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(top / rel, target)
            here = scratch.wt / root.relative_to(top)
            here.mkdir(parents=True, exist_ok=True)
            names = checks.tool_dirs(root, verification.config_home(workspace))
            with checks._linked(scratch, root, here, names, notes.append), scratch_env(workspace) as env:  # noqa: SLF001
                try:
                    proc = subprocess.run(command, shell=True, cwd=here, capture_output=True, text=True,
                                          encoding="utf-8", errors="replace", timeout=timeout,
                                          stdin=subprocess.DEVNULL, env={**os.environ, **env})
                    code, output = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
                except subprocess.TimeoutExpired:
                    code, output = 124, f"timeout after {timeout}s"
    except checks.CheckError as exc:
        raise BundleError(str(exc)) from exc
    verdict = "timeout" if code == 124 else ("red" if code else "green")
    tail = "\n".join([*notes, output])
    return verification.record(workspace, kind=CATCH, command=command, exit_code=code,
                               duration_s=time.monotonic() - started, output_tail=tail, fingerprint=fp,
                               extra={"chain": cid, "base": base, "tests": present, "verdict": verdict,
                                      "caught": verdict == "red"})


def _catch_line(row: dict) -> str:
    verdict = row.get("verdict")
    if verdict == "red":
        what = "red: the new tests fail without the change, so they catch it"
    elif verdict == "green":
        what = "green: they pass without the change, so they may not test it"
    else:
        what = f"{verdict or 'unknown'}: no answer (exit {row.get('exit_code')})"
    return f"Catch run {row.get('id')} at base {str(row.get('base') or '')[:12]}: {what}."


# ---------------------------------------------------------------------------- the sections


ITEM_PREFIX = re.compile(r"^\s*(?:[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)")
TOKEN = re.compile(r"(?<![A-Za-z0-9_-])AC-\d+(?!\d)", re.I)
LEAD_TOKEN = re.compile(r"^AC-\d+\s*[:.)-]?\s*", re.I)


def _spec_items(workspace: Path) -> list[str]:
    import chain_router as cr

    try:
        lines = cr._read_text(workspace / cr.CHAIN_SPEC).splitlines()  # noqa: SLF001
    except (OSError, UnicodeError):
        return []
    marker = next((i for i, line in enumerate(lines) if cr._ACCEPTANCE_HEAD.match(line)), None)  # noqa: SLF001
    items: list[str] = []
    for line in lines[(marker + 1) if marker is not None else len(lines):]:
        if cr._HEADING.match(line):  # noqa: SLF001
            break
        if cr._ACCEPTANCE_ITEM.match(line):  # noqa: SLF001
            items.append(ITEM_PREFIX.sub("", line).strip())
    return items


def acceptance_items(workspace: Path, chain: dict) -> tuple[str, list[str]]:
    """(where they come from, the acceptance lines). Plan mode: the focus tasks' acceptance; else the
    `## Acceptance` section of plan/CHAIN_SPEC.md."""
    import chain_router as cr

    if chain:
        ctx = cr._Ctx(workspace, chain)  # noqa: SLF001
        if ctx.mode == "plan" and ctx.focus:
            focus = set(ctx.focus)
            items = [f"{task['id']}: {item}" for task in ctx.tasks if str(task.get("id")) in focus
                     for item in (task.get("acceptance") or [])]
            return f"the focus tasks' acceptance ({', '.join(ctx.focus)})", items
    return f"the Acceptance section of {cr.CHAIN_SPEC}", _spec_items(workspace)


def _token(item: str, index: int) -> str:
    found = TOKEN.search(item)
    return found.group(0).upper() if found else f"AC-{index}"


def _text_of(path: Path) -> str:
    try:
        if path.is_file() and path.stat().st_size <= 1024 * 1024:
            return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    return ""


def _section_acceptance(workspace: Path, chain: dict, tests: list[str], top: Path, green: dict | None) -> list[str]:
    where, items = acceptance_items(workspace, chain)
    out = ["## Acceptance", ""]
    if not items:
        return out + [f"No acceptance lines found in {where}: every claim below is unproved against the spec.", ""]
    out.append(f"From {where}. Proof: a changed test file that names the line's token, with a green "
               "`loop test` for this source.")
    out.append("")
    texts = {rel: _text_of(top / rel) for rel in tests}
    for index, item in enumerate(items, start=1):
        token = _token(item, index)
        pattern = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(token)}(?!\d)", re.I)
        naming = [rel for rel in tests if pattern.search(texts.get(rel, ""))]
        line = f"- {token} {_redact(LEAD_TOKEN.sub('', item, count=1) if TOKEN.match(item) else item)}: "
        if naming and green:
            line += f"proof {', '.join(f'`{rel}`' for rel in naming)}, green {green['id']}"
        elif naming:
            line += f"no proof ({', '.join(naming)} names {token}, but no green `loop test` for this source)"
        else:
            line += f"no proof (no changed test file names {token})"
        out.append(line)
    return out + [""]


def _section_tests(tests: list[str], top: Path, catch_row: dict | None, catch_note: str) -> list[str]:
    out = ["## New tests and what they catch", ""]
    if not tests:
        return out + ["No test file added or changed in this diff.", ""]
    for rel in tests[:LIST_CAP]:
        out.append(f"- `{rel}`" + ("" if (top / rel).is_file() else " (deleted)"))
    if len(tests) > LIST_CAP:
        out.append(f"- ... and {len(tests) - LIST_CAP} more")
    out.append("")
    if catch_row is not None:
        out.append(_catch_line(catch_row))
    else:
        out.append(catch_note or "Not run: `loop bundle write --catch` runs them at the base, without the change.")
    return out + [""]


def _section_checks(workspace: Path, rows: list[dict], fp: str) -> list[str]:
    out = ["## Checks that ran", ""]
    try:
        import constraints

        findings = constraints.check(workspace)
    except Exception as exc:  # noqa: BLE001 - shown, never a silent pass
        return out + [f"`loop check` could not run: {type(exc).__name__}: {_redact(str(exc))}", ""]
    statuses: dict[str, str] = {}
    with contextlib.suppress(Exception):
        import checks

        statuses = {str(c.get("id")): str(c.get("status") or "") for c in checks.load(workspace).get("checks") or []
                    if isinstance(c, dict) and c.get("id")}
    groups: dict[str, list[dict]] = {}
    for finding in findings:
        groups.setdefault(str(finding.get("rule") or "?"), []).append(finding)
    for cid in sorted(statuses):
        groups.setdefault(f"check:{cid}", [])
    ledger = next((row for row in reversed(rows) if row.get("kind") == "check" and row.get("fingerprint") == fp), None)
    # `loop check` records no ledger row today, so only a row that exists is named: its absence proves nothing.
    out.append(f"`constraints.check` on the current source, run as this bundle was written: {len(findings)} finding(s)."
               + (f" `loop check` ledger row {ledger['id']}." if ledger else ""))
    out.append("")
    if not groups:
        return out + ["No findings and no registered check.", ""]
    for rule in sorted(groups):
        found = groups[rule]
        cid = rule[len("check:"):] if rule.startswith("check:") else ""
        status = statuses.get(cid, "")
        role = {"accepted": " (accepted: blocks)", "proposed": " (proposed: reports)"}.get(status, "")
        if not found:
            out.append(f"- `{rule}`{role}: clean")
            continue
        worst = "high" if any(f.get("severity") == "high" for f in found) else str(found[0].get("severity") or "")
        out.append(f"- `{rule}`{role}: {len(found)} finding(s), worst {worst}")
        for finding in found[:3]:
            out.append(f"  - {_redact(finding.get('location'), 120)}: {_redact(finding.get('evidence'), 200)}")
    return out + [""]


def _since(workspace: Path, chain: dict, base: str) -> float | None:
    """The start the blast radius is measured from: the chain's, else the base commit's time."""
    import chain_router as cr
    import verification

    if chain:
        return cr._Ctx(workspace, chain).start_exact  # noqa: SLF001
    top = verification._git_top(verification.code_root(workspace))  # noqa: SLF001
    if top is None or not base or base == EMPTY_TREE:
        return None
    shown = verification._git(top, "show", "-s", "--format=%ct", base)  # noqa: SLF001
    return float(shown.stdout.strip()) if shown.returncode == 0 and shown.stdout.strip().isdigit() else None


def _dependents(workspace: Path, changed: list[str]) -> list[str]:
    """Graph records that name a changed file (as their id, source or label), and what points at them."""
    import json

    import graph_index

    path = graph_index.graph_path(workspace)
    if not path.is_file():
        return ["No graph index (`.loop/graph.json`): `loop graph build` writes one."]
    try:
        graph = json.loads(path.read_text(encoding="utf-8"))
        nodes = graph.get("nodes") or {}
        graph.setdefault("edges", [])
    except (OSError, ValueError, AttributeError) as exc:
        return [f"The graph index could not be read: {type(exc).__name__}."]
    out: list[str] = []
    for rel in changed:
        named = [nid for nid, node in nodes.items() if nid == rel or (isinstance(node, dict) and (
            node.get("source") == rel or rel in str(node.get("label") or "")))]
        for nid in named:
            users = sorted({edge[0] for edge in graph_index.in_edges(graph, nid)})
            out.append(f"- `{rel}`: {nid}" + (f", pointed at by {', '.join(users[:10])}" if users else ""))
    return out or ["No graph record names a changed file (the graph holds plan records, not source files)."]


def _last_paragraph(text: str) -> str:
    blocks = [block.strip() for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n")) if block.strip()]
    return blocks[-1] if blocks else ""


def _section_blast(workspace: Path, chain: dict, base: str, changed: list[str]) -> list[str]:
    import chain_router as cr

    out = ["## Blast radius", "", f"Changed files ({len(changed)}):"]
    out += [f"- `{rel}`" for rel in changed[:LIST_CAP]] or ["- none"]
    if len(changed) > LIST_CAP:
        out.append(f"- ... and {len(changed) - LIST_CAP} more")
    out += ["", "Dependents:"]
    try:
        out += _dependents(workspace, changed)
    except Exception as exc:  # noqa: BLE001 - shown, never silent
        out.append(f"The graph index could not be read: {type(exc).__name__}.")
    since = _since(workspace, chain, base)
    folder = workspace / "plan" / "contracts"
    out += ["", "Contracts touched (`plan/contracts/`):"]
    if since is None:
        out.append("- unknown: no chain start or base commit to measure from")
    else:
        touched = sorted(path.relative_to(workspace).as_posix() for path in folder.rglob("*")
                         if path.is_file() and (cr._mtime(path) or 0.0) >= since) if folder.is_dir() else []  # noqa: SLF001
        out += [f"- `{rel}`" for rel in touched] or ["- none"]
    radius = workspace / "plan" / "BLAST_RADIUS.md"
    stamp = cr._mtime(radius)  # noqa: SLF001
    if stamp is not None and since is not None and stamp > since:
        with contextlib.suppress(OSError, UnicodeError):
            out += ["", "From `plan/BLAST_RADIUS.md` (its last paragraph):", "",
                    "> " + _redact(_last_paragraph(cr._read_text(radius)), 1500)]  # noqa: SLF001
    return out + [""]


def _section_shots(workspace: Path, changed: list[str], rows: list[dict], fp: str) -> list[str]:
    import feature_map

    out = ["## Screenshots", ""]
    shots = _for_source(rows, VISUAL, fp)
    waivers = _waivers(rows, fp)
    loaded = feature_map.load(workspace)
    mapped = loaded["rows"]
    broken = map_problem(loaded) if changed else ""

    def where(found: list[dict]) -> str:
        return ", ".join(f"`{row.get('path')}` ({row.get('id')})" for row in found)

    if broken:
        out.append(f"- {broken}: missing")
    if mapped:
        touched = feature_map.touched_rows(mapped, changed)
        if not touched:
            out.append(f"No feature in {feature_map.FEATURE_MAP} is touched by this diff.")
        lines: list[tuple[int, str]] = []
        for row in touched:
            found = [shot for shot in shots if shot.get("feature") == row["id"]]
            ui = feature_map.is_ui(row)
            label = f"- `{row['id']}` (UI {'yes' if ui else 'no'}): "
            if found:
                lines.append((2, label + where(found)))
            elif ui:
                lines.append((0, label + "missing"))
            else:
                lines.append((3, label + "no shot needed"))
        out += [text for _rank, text in sorted(lines, key=lambda item: item[0])]
    elif not broken:
        ui = [rel for rel in changed if rel.lower().endswith(feature_map.UI_SUFFIXES)]
        if not ui:
            out.append("No feature map and no UI file changed: no screenshot needed.")
        else:
            out.append(f"No feature map; UI files changed ({', '.join(ui[:10])}). The change as a whole: "
                       + (where(shots) if shots else "missing"))
    for row in waivers[-1:]:
        out += ["", f"> Visual proof waived ({row.get('id')}): \"{row.get('why') or ''}\""]
    ignored = [str(row.get("id")) for row in _for_source(rows, VISUAL_WAIVER, fp) if "run_id" in row]
    if ignored:
        out += ["", f"Waiver rows written inside an unattended run do not count: {', '.join(ignored[:10])}."]
    return out + ["", REDACTION_NOTE, ""]


# ---------------------------------------------------------------------------- write


def write(workspace: Path | str, *, chain: dict | None = None, catch: bool = False) -> dict:
    """Write BUNDLE.md for the current source. {"path", "chain", "fingerprint", "base", "gaps", "catch"}."""
    import feature_map
    import verification

    workspace = Path(workspace)
    chain = (feature_map.active_chain(workspace) or {}) if chain is None else chain
    fp = verification.source_fingerprint(workspace)
    cid = chain_id(workspace, chain, fp)
    base = feature_map.review_base(workspace, chain)
    changed = feature_map.changed(workspace, chain=chain)
    top = feature_map.repo_root(workspace)
    tests = [rel for rel in changed if verification.is_test_path(rel)]
    rows = _rows(workspace)
    catch_row, catch_note = None, ""
    if catch:
        try:
            catch_row = run_catch(workspace, tests, base, fp=fp, cid=cid)
        except BundleError as exc:
            catch_note = f"Catch run not possible: {exc}."
        rows = _rows(workspace)
    else:
        catch_row = next((row for row in reversed(rows) if row.get("kind") == CATCH and row.get("fingerprint") == fp), None)
    green = next((row for row in reversed(rows) if row.get("kind") == "test" and row.get("passed")
                  and row.get("fingerprint") == fp), None)
    lines = ["# Evidence bundle", "",
             "Written by `loop bundle write` for one source, with no model. Review reads it first, then the code "
             "where it shows a gap; a missing proof is a finding. Each write replaces it.", ""]
    lines += _section_acceptance(workspace, chain, tests, top, green)
    lines += _section_tests(tests, top, catch_row, catch_note)
    lines += _section_checks(workspace, rows, fp)
    lines += _section_blast(workspace, chain, base, changed)
    lines += _section_shots(workspace, changed, rows, fp)
    proof = [str(row.get("id")) for row in _proof(rows, fp)]
    lines += ["---", "", PROOF_ROWS + (", ".join(proof) or "none"),
              f"Bundle: chain {cid} | fingerprint {fp or 'none'} | base {base or 'none'} | generated {_now()}"]
    path = bundle_path(workspace, cid)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    os.replace(temp, path)
    gaps = [line for line in lines if line.endswith(": missing") or ": no proof" in line]
    return {"path": path, "chain": cid, "fingerprint": fp, "base": base, "gaps": gaps, "catch": catch_row,
            "catch_note": catch_note}


# ---------------------------------------------------------------------------- cli


def cli(workspace: Path, args) -> int:
    """`loop bundle shot <feature-id> <image> | waive-visual "<why>" | write [--catch]`."""
    command = args.bundle_cmd
    try:
        if command == "shot":
            row = shot(workspace, args.feature, args.image)
            print(f"{row['id']}: {row['path']} ({row['format']}, {row['bytes']:,} bytes) for {row['feature']} "
                  f"at source {row['fingerprint'][:12]}")
            return 0
        if command == "waive-visual":
            row = waive_visual(workspace, args.why)
            print(f"{row['id']}: visual proof waived for source {row['fingerprint'][:12]}: \"{row['why']}\"")
            return 0
        if command == "write":
            made = write(workspace, catch=bool(getattr(args, "catch", False)))
            rel = made["path"].relative_to(workspace).as_posix()
            print(f"{rel}: chain {made['chain']}, source {made['fingerprint'][:12]}, base {str(made['base'])[:12] or 'none'}")
            if made["catch"] is not None and getattr(args, "catch", False):
                print(_catch_line(made["catch"]))
            if made["catch_note"]:
                print(made["catch_note"])
            for gap in made["gaps"][:10]:
                print(f"gap: {gap.lstrip('- ')}")
            print("Give the fresh reviewer this file first.")
            return 0
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except BundleError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"unknown bundle command: {command}", file=sys.stderr)
    return 2


def add_parser(sub) -> None:
    """The `bundle` subcommands, for loop_cli and main()."""
    obj = sub.add_parser("shot", help="Record a screenshot (PNG, JPEG or WebP, at most 10 MB) as visual proof.")
    obj.add_argument("feature", help="the feature id in plan/FEATURE_MAP.md")
    obj.add_argument("image", help="the image file")
    obj.add_argument("--workspace", default=argparse.SUPPRESS)
    obj = sub.add_parser("waive-visual", help="Attended only: record why this source has no visual proof.")
    obj.add_argument("why")
    obj.add_argument("--workspace", default=argparse.SUPPRESS)
    obj = sub.add_parser("write", help="Write .loop/evidence/<chain>/BUNDLE.md for the current source.")
    obj.add_argument("--catch", action="store_true", help="Run the new tests at the base, without the change.")
    obj.add_argument("--workspace", default=argparse.SUPPRESS)


def main(argv: list[str] | None = None) -> int:
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(description="The evidence bundle review reads first.")
    parser.add_argument("--workspace", default=None)
    add_parser(parser.add_subparsers(dest="bundle_cmd", required=True))
    args = parser.parse_args(argv)
    return cli(resolve_workspace(getattr(args, "workspace", None)), args)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main())
