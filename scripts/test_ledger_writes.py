"""Nobody writes a ledger around loop_write.py: no skill or doc says to, and no script does."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEDGER = r"(?:TASKS\.yml|GATES\.yml|DOUBTS\.md|DECISIONS\.md|EVIDENCE_LOG\.md)"
HELPER = re.compile(r"\bloop (?:write|record|doubts|verify|entry|archive)\b")

# An instruction to write into a ledger, or to read one whole. A citation ("recorded in `DECISIONS.md`") is neither.
WRITES = re.compile(rf"(?:^|[\s(*>-])(?:append|add|write|update|(?<!git )log|paste|put|mark|insert|populate|edit)\b[^.|]{{0,70}}`?{LEDGER}", re.I)
READS = re.compile(rf"\bread\b[^.|]{{0,40}}\b(?:whole|all of|entire|in full)\b[^.|]{{0,40}}{LEDGER}", re.I)
NOT_AN_INSTRUCTION = re.compile(r"\b(?:never|not|no need to|nobody|instead of|without|does|writes|updates|adds|would|reached|grew)\b", re.I)

# A protected hard rule keeps its words (loop eval skill gate); the line right below it names the command.
DOCS = [p for base in ("skills", "docs", "templates", "agents") for p in sorted((ROOT / base).rglob("*.md"))]
DOCS += [ROOT / name for name in ("AGENTS.md", "CLAUDE.md", "README.md")]

# Scripts that open a ledger file for writing themselves, and why that is right.
OWN_WRITERS = {
    "loop_write.py": "the helper",
    "state_archive.py": "compacts plain ledgers only; in the index layout it calls upkeep",
    "state_budget.py": "rotates plain ledgers only",
    "records.py": "the plain-layout half of the record writers",
    "merge_packs.py": "merges a scope's loose plan files, not its ledgers",
    "migrate_legacy_layout.py": "moves files of a workspace older than the layout",
}


def instructions(text: str) -> list[str]:
    """Lines that tell a reader to write or read a ledger by hand, with no command named in the same step."""
    lines, out = text.replace("\r\n", "\n").split("\n"), []
    for i, line in enumerate(lines):
        near = " ".join(lines[max(0, i - 2):i + 7])
        if (WRITES.search(line) or READS.search(line)) and not HELPER.search(near) and not NOT_AN_INSTRUCTION.search(line):
            out.append(line.strip())
    return out


class LedgerWrites(unittest.TestCase):
    def test_no_document_tells_anyone_to_write_a_ledger_by_hand(self):
        found = [f"{p.relative_to(ROOT).as_posix()}: {line}" for p in DOCS for line in instructions(p.read_text(encoding="utf-8"))]
        self.assertEqual([], found)

    def test_the_pattern_bites(self):
        for bad in ("3. Append the decision to `DECISIONS.md`.", "- Update `TASKS.yml` and `GATES.yml`.",
                    "Then add a question to DOUBTS.md for the user", "Read the whole of `EVIDENCE_LOG.md` first."):
            self.assertEqual([bad.strip()], instructions(bad), bad)
        for good in ("Recorded in `DECISIONS.md` as D-014.", "Never append to `DECISIONS.md`.",
                     "Add the task to `TASKS.yml` with `loop write task`."):
            self.assertEqual([], instructions(good), good)

    def test_no_script_writes_a_ledger_around_the_helper(self):
        named = re.compile(rf"(\w+) = [^\n]*/ \"{LEDGER}\"")
        raw = r"(?:\.write_text\(|\.write_bytes\(|\.open\(\s*[\"'][aw])"
        found = []
        for path in sorted((ROOT / "scripts").glob("*.py")):
            if path.name.startswith("test_") or path.name in OWN_WRITERS:
                continue
            text = path.read_text(encoding="utf-8")
            for body in re.split(r"(?m)^(?=def |class |    def )", text):
                # The path written to was made from a ledger's name in the same function.
                if any(re.search(rf"\b{v}{raw}", body) for v in named.findall(body)) or re.search(rf"\"{LEDGER}\"\){raw}", body):
                    found.append(f"{path.name}: {body.splitlines()[0].strip()}")
        self.assertEqual([], found)
        sample = 'doubts = ws / "DOUBTS.md"\nwith doubts.open("a") as f:\n'
        self.assertTrue(re.search(rf"\b{named.findall(sample)[0]}{raw}", sample), "the pattern bites")


if __name__ == "__main__":
    unittest.main()
