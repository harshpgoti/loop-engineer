#!/usr/bin/env python3
"""Repair double-encoded text (mojibake) in place.

`â†’` is what happens to `→` when its UTF-8 bytes are read as cp1252 and saved back
as UTF-8. The repo carried 84 of them and the product workspace 463 across eight
sequences, some encoded twice over (`Ã‚Â§` is `§` through the cycle two times).

The repair is the inverse of the damage: take the mojibake run, encode it back to the
cp1252 bytes it was misread from, and decode those bytes as the UTF-8 they always
were. A run that does not survive that round trip is left alone, so text that merely
*looks* like mojibake - a real `Ã` in a name, a stray `Â` - is never touched.

Two guards keep it from breaking correct text:

- **Round-trip or nothing.** If `encode('cp1252')` or `decode('utf-8')` raises, the
  run is not mojibake and is skipped.
- **The result must be sane.** A repair that yields a control character, or that does
  not shorten the run, is rejected - real mojibake is always longer than what it
  encodes.

Run it repeatedly and it converges: the second pass finds nothing.

    python scripts/fix_mojibake.py --dry-run
    python scripts/fix_mojibake.py --apply
    python scripts/fix_mojibake.py --apply --root <path>
"""

from __future__ import annotations

import argparse
import re
import shutil
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SUFFIXES = {".md", ".py", ".json", ".yml", ".yaml", ".txt", ".html", ".sh", ".ps1", ".jsonl"}

# `backups` is not incidental: a backup exists to hold the file exactly as it was, so
# repairing one would destroy the only record of what was repaired - and the sweep
# would report the same count forever, because every run would re-find the damage it
# had just archived.
SKIP_PARTS = {".git", "__pycache__", "node_modules", ".venv", "backups"}

# A mojibake run begins with the cp1252 reading of a UTF-8 lead byte and continues
# with the readings of its continuation bytes.
#
# The bound has to cover text that went through the cycle twice: `â†’` is
# already the damaged form of a 3-byte character, and damaging *that* again yields
# eight characters. A bound of six cut such a run in half and "repaired" it to
# `â†` - still mojibake, and now unrecoverable, because the tail it needed had been
# left behind. Over-matching is safe; the guards in `repair_run` reject anything that
# does not resolve cleanly.
RUN = re.compile(r"[ÂÃâãðÅ][-ÿŒ-Ÿ–-™ˆ˜]{1,12}")

# Encodings a UTF-8 byte stream is most often misread as. cp1252 first: it is the
# Windows default and the source of every sequence found here.
LEGACY = ("cp1252", "latin-1")

MAX_PASSES = 3


def _to_legacy_bytes(run: str) -> bytes | None:
    """The bytes this run was misread from, character by character.

    Neither pure encoding recovers the common case. cp1252 leaves five byte values
    undefined (0x81, 0x8D, 0x8F, 0x90, 0x9D), so a run containing one of them - and
    `â€\x9d`, the damaged form of a right double quote, contains 0x9D - cannot be
    encoded as cp1252 at all. latin-1 has no holes but also no `€` or `‚`, which are
    exactly the characters cp1252 contributes to mojibake.

    Real damage mixes both: the decoder that produced it mapped what cp1252 defines
    and passed the undefined bytes through. So this maps each character the same way,
    cp1252 first and latin-1 for the holes. 65 em dashes in the product workspace were
    unrepairable until this stopped being an all-or-nothing choice per run.
    """
    out = bytearray()
    for char in run:
        for encoding in LEGACY:
            try:
                out += char.encode(encoding)
                break
            except UnicodeEncodeError:
                continue
        else:
            return None
    return bytes(out)


def _repair_once(run: str) -> str | None:
    raw = _to_legacy_bytes(run)
    if raw is None:
        return None
    try:
        candidate = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return candidate if candidate != run else None


def repair_run(run: str) -> str | None:
    """The original text behind a mojibake run, or None if it is not mojibake."""
    current = run
    for _ in range(MAX_PASSES):
        candidate = _repair_once(current)
        if candidate is None:
            break
        current = candidate
    if current == run:
        return None
    # Mojibake is an expansion, so undoing it must contract. A "repair" that grows
    # the text is a misread, not a fix.
    if len(current) >= len(run):
        return None
    # Control characters (other than the whitespace that legitimately appears) mean
    # the bytes were never text in the first place.
    if any(unicodedata.category(ch) == "Cc" and ch not in "\t\n\r" for ch in current):
        return None
    # The result must not still be mojibake. A run cut at the wrong boundary decodes
    # only partway - `Ã¢â€` becomes `â†`, which needs a tail that is no longer in the
    # match. Writing that back destroys the only text that could have completed it,
    # so a partial repair is strictly worse than leaving the original alone.
    if RUN.search(current):
        return None
    return current


def repair_text(text: str) -> tuple[str, Counter]:
    found: Counter = Counter()

    def substitute(match: re.Match) -> str:
        run = match.group(0)
        fixed = repair_run(run)
        if fixed is None:
            return run
        found[f"{run} -> {fixed}"] += 1
        return fixed

    return RUN.sub(substitute, text), found


# This file quotes mojibake on purpose - its docstring and tests name the exact
# sequences it repairs. Sweeping itself would "fix" the documentation into examples
# that no longer show the problem.
SELF = {Path(__file__).name, "test_fix_mojibake.py"}


def candidates(root: Path) -> list[Path]:
    out = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUFFIXES:
            continue
        if SKIP_PARTS & set(path.parts) or path.name in SELF:
            continue
        out.append(path)
    return out


def main(argv: list[str] | None = None) -> int:
    # The report prints the sequences it repairs (`→`, `§`); on a Windows console or a
    # redirected stream Python encodes stdout as cp1252 and the report itself crashed.
    from workspace_utils import console_utf8

    console_utf8()
    parser = argparse.ArgumentParser(description="Repair double-encoded text in place.")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--backup", action="store_true", help="Copy each changed file before writing.")
    args = parser.parse_args(argv)
    apply = args.apply and not args.dry_run
    root = Path(args.root).resolve()

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    totals: Counter = Counter()
    changed = 0

    for path in candidates(root):
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        fixed, found = repair_text(text)
        if not found:
            continue
        changed += 1
        totals.update(found)
        rel = path.relative_to(root)
        print(f"  {sum(found.values()):>4}  {rel}")
        if apply:
            if args.backup:
                dest = root / ".loop" / "backups" / "mojibake" / stamp / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)
            path.write_text(fixed, encoding="utf-8")

    print(f"\n{changed} file(s), {sum(totals.values())} run(s)" + ("" if apply else "  (dry run - nothing written)"))
    for seq, n in totals.most_common():
        print(f"  {n:>5}  {seq}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
