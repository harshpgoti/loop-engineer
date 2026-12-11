"""Part B review, docs fixer: the docs say what the code and the notices file do.

- Run folders: a rule that forbids writing under `.loop/runs/` names the main workspace, since
  a run's own worktree lives at `.loop/runs/<job>/<slot>/wt` and the agent writes there.
- Library skills typed as `/name`: the READMEs name every one that the router does not run as
  a named chain (fact-check has its own direct route).
- THIRD_PARTY_NOTICES.md: every Loop file a row lists names that row's source, in a credit
  line or in `metadata.origin`, unless the row's note says why it carries none.

Routing is pure (no workspace), so nothing is written anywhere.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain_router as cr  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = ("issue-triage", "blast-radius", "fact-check", "arena", "app-driver", "reframe")
# A row whose note says one of these carries no credit line by design.
UNCREDITED_NOTES = ("rule-sized", "prompts reworded as test data")


def _text(rel: str) -> str:
    return (ROOT / rel).read_bytes().decode("utf-8").replace("\r\n", "\n")


def _doc_files() -> list[Path]:
    files = [ROOT / "README.md", ROOT / "skills" / "README.md"]
    files += sorted((ROOT / "docs").rglob("*.md")) + sorted((ROOT / "skills").rglob("*.md"))
    return files


class RunFolderRule(unittest.TestCase):
    def test_a_ban_on_run_folders_names_the_main_workspace(self) -> None:
        ban = re.compile(r"never\s+write\s+(?:under|into|in|to)\b[^.]*?`\.loop/runs/", re.I)
        found = 0
        for path in _doc_files():
            flat = re.sub(r"\s+", " ", path.read_bytes().decode("utf-8", "replace"))
            for sentence in re.split(r"(?<=[.!?])\s", flat):
                if ban.search(sentence):
                    found += 1
                    with self.subTest(file=path.relative_to(ROOT).as_posix(), sentence=sentence[:120]):
                        self.assertIn("main workspace", sentence.lower())
        self.assertGreater(found, 0, "the keep-or-revert contract states the rule; the scan found none")

    def test_the_decision_log_lives_in_the_worktree(self) -> None:
        body = re.sub(r"\s+", " ", _text("docs/shared/keep-or-revert-loop.md"))
        self.assertIn("<worktree>/.loop/decisions.tsv", body)
        self.assertNotIn("never write under `.loop/runs/` by hand", body)


class SlashLibrarySkills(unittest.TestCase):
    def test_the_readmes_name_each_skill_that_is_not_a_named_chain(self) -> None:
        direct = []
        for skill in LIBRARY:
            routed = cr.route(f"/{skill} the checkout flow")
            with self.subTest(skill=skill):
                if routed["kind"] == "named":
                    self.assertEqual(routed["stages"], ["named", "test", "review"])
                else:
                    self.assertEqual(routed["stages"], [skill])
                    direct.append(skill)
        self.assertEqual(direct, ["fact-check"])
        for rel in ("README.md", "skills/README.md"):
            flat = re.sub(r"\s+", " ", _text(rel))
            for skill in direct:
                with self.subTest(doc=rel, skill=skill):
                    self.assertRegex(flat, rf"{skill}\b[^.]*has its own direct route[^.]*runs only the {skill} stage")


def _short_names(project: str, source: str) -> set[str]:
    """The names a credit line or origin may use for one source path."""
    parts = source.split("/")
    stem = parts[-1].rsplit(".", 1)[0]
    names = {source, parts[-2] if stem in ("SKILL", "README") else stem}
    for name in list(names):
        if name.startswith("principle-"):
            names.add(name[len("principle-"):])
        if re.match(r"\d+-", name):
            names.add(name.split("-", 1)[1])
    if project == "pstack" and source.startswith("pstack/"):
        names.add(source[len("pstack/"):])
    return names


def _credit(rel: str) -> str:
    """The text of a file's credit lines and its metadata.origin."""
    text = _text(rel)
    lines = [ln for ln in text.splitlines() if "THIRD_PARTY_NOTICES" in ln and "dapted from" in ln]
    if rel.endswith("SKILL.md") and text.startswith("---"):
        head = text.split("\n---", 1)[0]
        lines += re.findall(r"^\s*origin:\s*(.+)$", head, re.M)
    return "\n".join(lines)


def _rows() -> list[tuple[str, str, list[str], str]]:
    rows, project = [], ""
    for line in _text("THIRD_PARTY_NOTICES.md").splitlines():
        heading = re.match(r"^### (pstack|gbrain)\s*$", line)
        if heading:
            project = heading.group(1)
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.startswith("| `") else []
        if project and len(cells) == 3:
            rows.append((project, cells[0].strip("`"), re.findall(r"`([^`]+)`", cells[1]), cells[2]))
    return rows


class NoticesCredit(unittest.TestCase):
    def test_every_listed_file_names_its_source(self) -> None:
        rows = _rows()
        self.assertGreater(len(rows), 150)
        for project, source, targets, note in rows:
            if any(mark in note for mark in UNCREDITED_NOTES):
                continue
            names = _short_names(project, source)
            pattern = re.compile("|".join(rf"(?<![\w-]){re.escape(n)}(?![\w-])" for n in sorted(names, key=len,
                                                                                               reverse=True)))
            for target in targets:
                with self.subTest(source=source, target=target):
                    self.assertTrue((ROOT / target).is_file(), "a row names a file that does not exist")
                    credit = _credit(target)
                    self.assertTrue(credit, "no credit line and no metadata.origin")
                    self.assertRegex(credit, pattern)

    def test_an_uncredited_row_says_why(self) -> None:
        for project, source, targets, note in _rows():
            for target in targets:
                if target.startswith(("templates/", "scripts/")):
                    with self.subTest(source=source, target=target):
                        self.assertTrue(_credit(target) or any(mark in note for mark in UNCREDITED_NOTES))


if __name__ == "__main__":
    unittest.main()
