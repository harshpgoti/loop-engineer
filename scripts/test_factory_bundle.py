"""F2, the verification bundle: the feature map, visual proof, the evidence bundle and the review gate on it.

Every test builds its own temporary workspace (a small git repository where the diff matters) with synthetic
files and ledger rows. Nothing here installs a browser driver or reads the real `.loop-engineer/`.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bundle  # noqa: E402
import chain_router as cr  # noqa: E402
import feature_map as fm  # noqa: E402
from test_chain_router import SMALL, _age, _bundle, _row, _StateCase, _write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 40
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 40
WEBP = b"RIFF\x24\0\0\0WEBPVP8 " + b"\0" * 32
MAP = (
    "# Feature map\n\n"
    "| id | Feature | Reached by | Paths | Journey | UI |\n"
    "|---|---|---|---|---|---|\n"
    "| checkout | Checkout | /checkout | src/ui/**, src/shared/cart.py | buy-one | yes |\n"
    "| orders-api | Orders API | GET /api/orders | src/api/** |  | no |\n"
)
RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_RUN_HOME", "LOOP_WORKSPACE")


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False,
                          encoding="utf-8", errors="replace")
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr}")
    return done.stdout


def _image(folder: Path, name: str, data: bytes) -> Path:
    path = folder / name
    path.write_bytes(data)
    return path


class _Repo(unittest.TestCase):
    """A fresh git repository per test: committed source, then the change under review in the working tree."""

    def setUp(self) -> None:
        import checks

        self.tmp = Path(tempfile.mkdtemp(prefix="bundle-")).resolve()
        # git marks its object files read-only on Windows: a plain rmtree leaves the repository behind
        self.addCleanup(checks._rmtree, self.tmp)  # noqa: SLF001
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for key in RUN_ENV:
            os.environ.pop(key, None)
        self.outside = self.tmp / "outside"
        self.outside.mkdir()

    def repo(self, files: dict[str, str]) -> Path:
        ws = self.tmp / "repo"
        ws.mkdir()
        _git(ws, "init", "-q")
        _git(ws, "config", "user.email", "builder@example.invalid")
        _git(ws, "config", "user.name", "builder")
        _git(ws, "config", "core.autocrlf", "false")
        _write(ws, ".gitignore", ".loop/\nplan/\n")
        for rel, text in files.items():
            _write(ws, rel, text)
        _git(ws, "add", "-A")
        _git(ws, "commit", "-q", "-m", "base")
        return ws

    def ledger(self, ws: Path, kind: str) -> list[dict]:
        import verification

        return [row for row in verification.records(ws) if row.get("kind") == kind]


# ---------------------------------------------------------------------------- the feature map


class FeatureMapTable(_Repo):
    def test_the_table_parses_with_exact_columns_and_escaped_pipes(self) -> None:
        text = MAP + "| a-b | Pipe \\| in it | /a | x/** |  | no |\n"
        found = fm.parse(text)
        self.assertEqual(found["problems"], [])
        self.assertEqual([row["id"] for row in found["rows"]], ["checkout", "orders-api", "a-b"])
        self.assertEqual(found["rows"][0]["paths"], ["src/ui/**", "src/shared/cart.py"])
        self.assertEqual(found["rows"][2]["feature"], "Pipe | in it")
        wrong = fm.parse("| id | Feature | Path | UI |\n|---|---|---|---|\n| a | A | x | yes |\n")
        self.assertEqual(wrong["rows"], [])
        self.assertIn("not exactly", wrong["problems"][0])
        short = fm.parse(MAP + "| broken | B | /b |\n")
        self.assertIn("6 cells expected, found 3", short["problems"][0])

    def test_check_fails_on_duplicate_ids_and_a_bad_ui_but_only_warns_on_an_empty_glob(self) -> None:
        ws = self.repo({"src/ui/page.tsx": "x\n", "src/shared/cart.py": "x\n"})
        _write(ws, fm.FEATURE_MAP, MAP)
        problems, warnings = fm.check(ws)
        self.assertEqual(problems, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("orders-api glob src/api/** matches no file", warnings[0])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(fm.cli(ws, _args(features_cmd="check")), 0)
        _write(ws, fm.FEATURE_MAP, MAP + "| checkout | Again | /c | src/ui/** |  | maybe |\n")
        problems, _ = fm.check(ws)
        self.assertTrue(any("repeats line" in p for p in problems), problems)
        self.assertTrue(any("UI is 'maybe'" in p for p in problems), problems)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(fm.cli(ws, _args(features_cmd="check")), 1)
        (ws / fm.FEATURE_MAP).unlink()
        self.assertIn("no plan/FEATURE_MAP.md", fm.check(ws)[0][0])

    def test_globs(self) -> None:
        cases = [("src/ui/**", "src/ui/a/b.tsx", True), ("src/ui/**", "src/uix/b.tsx", False),
                 ("src/*.py", "src/a.py", True), ("src/*.py", "src/x/a.py", False),
                 ("src/**/*.tsx", "src/a.tsx", True), ("src/**/*.tsx", "src/x/y/a.tsx", True),
                 ("src/api", "src/api/orders.py", True), ("src/api", "src/apiary.py", False),
                 ("src/shared/cart.py", "src/shared/cart.py", True), ("src/ui/", "src/ui/a.tsx", True)]
        for glob, path, expected in cases:
            with self.subTest(glob=glob, path=path):
                self.assertEqual(fm.matches([glob], path), expected)


class FeatureMapDraft(_Repo):
    SOURCES = {
        "app/server.py": ('from flask import Flask\napp = Flask(__name__)\n\n@app.route("/login")\ndef login():\n'
                          '    return "ok"\n\n@router.post("/api/orders")\ndef order():\n    return "ok"\n'),
        "app/urls.py": 'urlpatterns = [path("billing/", views.billing)]\n',
        "app/helpers.py": 'x = path("not-a-route/")\n',
        "web/server.js": 'app.get("/health", (req, res) => res.send("ok"));\nrouter.delete("/api/cart", h);\n',
        "web/routes.jsx": 'import { Route } from "react-router-dom";\nconst r = <Route path="/settings" element={<S/>} />;\n',
        "web/pages/about.tsx": "export default function About() { return null }\n",
        "web/pages/_app.tsx": "export default function App() { return null }\n",
        "web/pages/api/ping.ts": "export default function handler() {}\n",
        "web/app/(shop)/cart/page.tsx": "export default function Cart() { return null }\n",
        "tests/test_server.py": '@app.route("/from-a-test")\ndef t():\n    pass\n',
    }

    def test_draft_finds_each_framework_and_skips_tests(self) -> None:
        ws = self.repo(self.SOURCES)
        rows = {row["id"]: row for row in fm.draft(ws)}
        self.assertEqual(sorted(rows), ["about", "api-cart", "api-orders", "api-ping", "billing", "cart", "health",
                                        "login", "settings"])
        self.assertEqual((rows["login"]["reached_by"], rows["login"]["ui"]), ("/login", "no"))
        self.assertEqual(rows["api-orders"]["reached_by"], "POST /api/orders")
        self.assertEqual(rows["api-cart"]["reached_by"], "DELETE /api/cart")
        self.assertEqual((rows["about"]["ui"], rows["about"]["paths"]), ("yes", ["web/pages/about.tsx"]))
        self.assertEqual(rows["api-ping"]["ui"], "no")
        self.assertEqual((rows["cart"]["reached_by"], rows["cart"]["ui"]), ("/cart", "yes"))
        self.assertEqual(rows["settings"]["ui"], "yes")

    def test_write_appends_new_ids_only_and_never_changes_a_row(self) -> None:
        ws = self.repo(self.SOURCES)
        written = fm.write_draft(ws, fm.draft(ws))
        self.assertEqual(len(written), 9)
        text = (ws / fm.FEATURE_MAP).read_text(encoding="utf-8")
        self.assertIn(fm.DRAFTED, text)
        self.assertEqual(fm.check(ws)[0], [])
        curated = text.replace("| login | Login | /login |", "| login | Sign in | /login |")
        (ws / fm.FEATURE_MAP).write_text(curated, encoding="utf-8")
        _write(ws, "web/pages/pricing.tsx", "export default function P() { return null }\n")
        again = fm.write_draft(ws, fm.draft(ws))
        self.assertEqual([row["id"] for row in again], ["pricing"])
        after = (ws / fm.FEATURE_MAP).read_text(encoding="utf-8")
        self.assertTrue(after.startswith(curated.rstrip("\n")))
        self.assertIn("| login | Sign in | /login |", after)
        self.assertEqual(after.count(fm.DRAFTED), 1)
        self.assertEqual(fm.write_draft(ws, fm.draft(ws)), [])
        self.assertEqual(len(fm.load(ws)["rows"]), 10)
        self.assertEqual(fm.check(ws)[0], [])

    def test_write_under_a_curated_table_adds_the_drafted_section(self) -> None:
        ws = self.repo(self.SOURCES)
        _write(ws, fm.FEATURE_MAP, MAP)
        fm.write_draft(ws, fm.draft(ws))
        text = (ws / fm.FEATURE_MAP).read_text(encoding="utf-8")
        self.assertTrue(text.startswith(MAP))
        self.assertEqual(fm.check(ws)[0], [])
        self.assertEqual(len(fm.load(ws)["rows"]), 11)

    def test_a_map_that_is_not_utf8_is_refused_by_name_and_left_as_it_is(self) -> None:
        ws = self.repo(self.SOURCES)
        raw = MAP.replace("Checkout | /checkout", "Caf\xe9 | /cafe").encode("latin-1")  # a cp1252 editor's save
        (ws / fm.FEATURE_MAP).parent.mkdir(parents=True, exist_ok=True)
        (ws / fm.FEATURE_MAP).write_bytes(raw)
        with self.assertRaisesRegex(fm.FeatureMapError, "plan/FEATURE_MAP.md is not UTF-8.*save it as UTF-8"):
            fm.write_draft(ws, fm.draft(ws))
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertEqual(fm.cli(ws, _args(features_cmd="draft", write=True, json=False)), 1)
        self.assertIn("is not UTF-8", err.getvalue())
        self.assertEqual((ws / fm.FEATURE_MAP).read_bytes(), raw)

    def test_an_unattended_run_never_writes_the_map(self) -> None:
        ws = self.repo(self.SOURCES)
        _write(ws, fm.FEATURE_MAP, MAP)
        os.environ.update({"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": "nightly-1"})
        with self.assertRaisesRegex(fm.Refused, "refused in an unattended run"):
            fm.write_draft(ws, fm.draft(ws))
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertEqual(fm.cli(ws, _args(features_cmd="draft", write=True, json=False)), 2)
            self.assertEqual(fm.cli(ws, _args(features_cmd="draft", write=False, json=False)), 0)  # proposing is fine
        self.assertEqual((ws / fm.FEATURE_MAP).read_text(encoding="utf-8"), MAP)
        (ws / fm.FEATURE_MAP).unlink()
        with self.assertRaises(fm.Refused):  # nor creates one: drafted rows say `UI: no` for server routes
            fm.write_draft(ws, fm.draft(ws))
        self.assertFalse((ws / fm.FEATURE_MAP).exists())


class FeatureMapTouched(_Repo):
    def test_touched_lists_the_ids_whose_paths_changed_against_the_base(self) -> None:
        ws = self.repo({"src/ui/page.tsx": "a\n", "src/api/orders.py": "a\n", "src/shared/cart.py": "a\n"})
        _write(ws, fm.FEATURE_MAP, MAP)
        self.assertEqual(fm.touched(ws), [])
        _write(ws, "src/api/orders.py", "b\n")
        self.assertEqual([row["id"] for row in fm.touched(ws)], ["orders-api"])
        _write(ws, "src/shared/cart.py", "b\n")
        self.assertEqual([row["id"] for row in fm.touched(ws)], ["checkout", "orders-api"])
        _git(ws, "add", "-A")
        _git(ws, "commit", "-q", "-m", "change")
        self.assertEqual(fm.touched(ws), [])  # against HEAD's merge-base: committed is the base now
        self.assertEqual([row["id"] for row in fm.touched(ws, base="HEAD~1")], ["checkout", "orders-api"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(fm.cli(ws, _args(features_cmd="touched", base="HEAD~1", json=False)), 0)
        self.assertEqual(out.getvalue().split(), ["checkout", "orders-api"])

    def test_the_loop_cli_runs_the_feature_and_bundle_commands(self) -> None:
        ws = self.repo({"src/ui/page.tsx": "a\n"})
        _write(ws, fm.FEATURE_MAP, MAP)
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "LOOP_AUTO_UPDATE": "off"}
        cli = str(ROOT / "scripts" / "loop_cli.py")
        done = subprocess.run([sys.executable, cli, "features", "check", "--workspace", str(ws)], capture_output=True,
                              text=True, env=env, encoding="utf-8", errors="replace", check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        image = _image(self.outside, "shot.png", PNG)
        done = subprocess.run([sys.executable, cli, "bundle", "shot", "checkout", str(image), "--workspace", str(ws)],
                              capture_output=True, text=True, env=env, encoding="utf-8", errors="replace", check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        done = subprocess.run([sys.executable, cli, "bundle", "waive-visual", "no browser", "--workspace", str(ws)],
                              capture_output=True, text=True, env={**env, "LOOP_UNATTENDED": "1"}, encoding="utf-8",
                              errors="replace", check=False)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)


# ---------------------------------------------------------------------------- visual proof


class Shots(_Repo):
    def test_png_jpeg_and_webp_are_told_by_their_first_bytes(self) -> None:
        ws = self.repo({"src/app.py": "x\n"})
        for name, data, ext in (("a.png", PNG, "png"), ("b.bin", JPEG, "jpg"), ("c.img", WEBP, "webp")):
            with self.subTest(ext=ext):
                row = bundle.shot(ws, "checkout", _image(self.outside, name, data), chain={})
                digest = hashlib.sha256(data).hexdigest()
                fp = bundle.fingerprint(ws)
                rel = f".loop/evidence/adhoc-{fp[:8]}/shots/checkout-{digest[:8]}.{ext}"
                self.assertEqual((row["kind"], row["feature"], row["sha256"], row["fingerprint"], row["path"]),
                                 ("visual", "checkout", digest, fp, rel))
                self.assertEqual(row["chain"], f"adhoc-{fp[:8]}")
                self.assertEqual((ws / rel).read_bytes(), data)
        for name, data in (("fake.png", b"<html>not an image</html>"), ("gif.png", b"GIF89a" + b"\0" * 20)):
            with self.subTest(refused=name):
                with self.assertRaisesRegex(bundle.BundleError, "not a PNG, JPEG or WebP"):
                    bundle.shot(ws, "checkout", _image(self.outside, name, data), chain={})
        with self.assertRaisesRegex(bundle.BundleError, "empty"):
            bundle.shot(ws, "checkout", _image(self.outside, "empty.png", b""), chain={})
        self.assertEqual(len(self.ledger(ws, "visual")), 3)

    def test_a_shot_is_at_most_10_mb(self) -> None:
        self.assertEqual(bundle.MAX_SHOT_BYTES, 10 * 1024 * 1024)
        ws = self.repo({"src/app.py": "x\n"})
        with mock.patch.object(bundle, "MAX_SHOT_BYTES", len(PNG)):
            bundle.shot(ws, "checkout", _image(self.outside, "fits.png", PNG), chain={})
            with self.assertRaisesRegex(bundle.BundleError, "at most"):
                bundle.shot(ws, "checkout", _image(self.outside, "big.png", PNG + b"\0"), chain={})
        self.assertEqual(len(self.ledger(ws, "visual")), 1)

    def test_with_a_map_the_id_must_be_a_row_and_the_chain_names_the_folder(self) -> None:
        from session_lifecycle import write_meta

        ws = self.repo({"src/app.py": "x\n"})
        image = _image(self.outside, "s.png", PNG)
        with self.assertRaisesRegex(bundle.BundleError, "not a slug"):
            bundle.shot(ws, "Check Out", image, chain={})
        self.assertEqual(bundle.shot(ws, "anything", image, chain={})["feature"], "anything")
        _write(ws, fm.FEATURE_MAP, MAP)
        with self.assertRaisesRegex(bundle.BundleError, "not in plan/FEATURE_MAP.md"):
            bundle.shot(ws, "anything", image, chain={})
        write_meta(ws, {"chain": {"id": "C-20261213T000000-abcdef", "stages": []}})
        row = bundle.shot(ws, "checkout", image)
        self.assertEqual(row["chain"], "C-20261213T000000-abcdef")
        self.assertTrue(row["path"].startswith(".loop/evidence/C-20261213T000000-abcdef/shots/checkout-"))


class Waiver(_Repo):
    def test_an_attended_waiver_records_the_words_redacted(self) -> None:
        ws = self.repo({"src/app.py": "x\n"})
        row = bundle.waive_visual(ws, "no browser driver installed; password=hunter2", chain={})
        self.assertEqual((row["kind"], row["fingerprint"]), ("visual-waiver", bundle.fingerprint(ws)))
        self.assertIn("no browser driver installed", row["why"])
        self.assertNotIn("hunter2", row["why"])
        with self.assertRaisesRegex(bundle.BundleError, "say why"):
            bundle.waive_visual(ws, "   ", chain={})

    def test_an_unattended_run_is_refused_with_exit_2(self) -> None:
        ws = self.repo({"src/app.py": "x\n"})
        os.environ.update({"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": "nightly-1"})
        with self.assertRaisesRegex(bundle.Refused, "refused in an unattended run"):
            bundle.waive_visual(ws, "no browser", chain={})
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(bundle.cli(ws, _args(bundle_cmd="waive-visual", why="no browser")), 2)
        self.assertEqual(self.ledger(ws, "visual-waiver"), [])
        # A shot and a bundle stay allowed: they record evidence, they excuse nothing.
        self.assertEqual(bundle.shot(ws, "x", _image(self.outside, "s.png", PNG), chain={})["kind"], "visual")

    def test_the_guard_and_the_run_deny_list_refuse_it(self) -> None:
        import _unattended_guard_rules as rules
        import scheduled_run

        self.assertEqual(rules.LOOP_GUARDED["bundle"], {"waive-visual"})
        self.assertIn("Bash(loop bundle waive-visual:*)", scheduled_run.DENY)
        ws = self.repo({"src/app.py": "x\n"})
        data = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(ws),
                "tool_input": {"command": 'loop bundle waive-visual "no browser"'}}
        reason = rules.decide(data, unattended_mode=True, workspace=ws)[0]
        self.assertIn("loop bundle waive-visual", reason or "")
        data["tool_input"]["command"] = "python scripts/bundle.py waive-visual why"
        self.assertIsNotNone(rules.decide(data, unattended_mode=True, workspace=ws)[0])
        for allowed in ("loop bundle write", "loop bundle shot checkout shot.png"):
            data["tool_input"]["command"] = allowed
            self.assertIsNone(rules.decide(data, unattended_mode=True, workspace=ws)[0], allowed)


# ---------------------------------------------------------------------------- the bundle


SPEC = "# Spec\n\nSay hi.\n\n## Acceptance\n\n- AC-1: the about page says hi\n- the home page still loads\n\n## Decomposition\n\n- n/a\n"


class BundleFile(_Repo):
    def changed_repo(self) -> Path:
        ws = self.repo({"src/ui/about.tsx": "export const About = () => 'hello'\n", "src/api/orders.py": "x = 1\n",
                        "tests/test_about.py": "def test_about():\n    assert True\n"})
        _write(ws, "src/ui/about.tsx", "export const About = () => 'hi'\n")
        _write(ws, "tests/test_about.py", "# AC-1\ndef test_about():\n    assert 'hi'\n")
        _write(ws, "plan/CHAIN_SPEC.md", SPEC)
        return ws

    def test_sections_in_order_and_a_footer_review_reads(self) -> None:
        ws = self.changed_repo()
        made = bundle.write(ws, chain={})
        text = made["path"].read_text(encoding="utf-8")
        heads = ["## Acceptance", "## New tests and what they catch", "## Checks that ran", "## Blast radius",
                 "## Screenshots"]
        self.assertEqual([text.index(h) for h in heads], sorted(text.index(h) for h in heads))
        footer = bundle.read_footer(made["path"])
        fp = bundle.fingerprint(ws)
        self.assertEqual((footer["chain"], footer["fingerprint"]), (f"adhoc-{fp[:8]}", fp))
        self.assertEqual(footer["base"], _git(ws, "rev-parse", "HEAD").strip())
        self.assertEqual(made["path"], ws / ".loop" / "evidence" / f"adhoc-{fp[:8]}" / "BUNDLE.md")
        self.assertIn("- AC-1 the about page says hi: no proof (tests/test_about.py names AC-1, but no green", text)
        self.assertIn("- AC-2 the home page still loads: no proof (no changed test file names AC-2)", text)
        self.assertIn("- `tests/test_about.py`", text)
        self.assertIn("`constraints.check` on the current source", text)
        self.assertIn("- `src/ui/about.tsx`", text)
        self.assertIn("No feature map; UI files changed (src/ui/about.tsx). The change as a whole: missing", text)
        self.assertIn(bundle.REDACTION_NOTE, text)
        green = _row(ws, "test", fingerprint=fp)
        bundle.write(ws, chain={})
        again = made["path"].read_text(encoding="utf-8")
        self.assertIn(f"- AC-1 the about page says hi: proof `tests/test_about.py`, green {green['id']}", again)
        self.assertEqual(again.count("# Evidence bundle"), 1)
        self.assertEqual(list(made["path"].parent.glob("*.tmp")), [])

    def test_screenshots_list_ui_features_without_a_shot_first_and_quote_a_waiver(self) -> None:
        ws = self.changed_repo()
        _write(ws, fm.FEATURE_MAP, MAP.replace("src/ui/**, src/shared/cart.py", "src/ui/**")
               + "| about | About | /about | src/ui/about.tsx |  | yes |\n")
        _write(ws, "src/api/orders.py", "x = 2\n")
        bundle.shot(ws, "checkout", _image(self.outside, "s.png", PNG), chain={})
        text = bundle.write(ws, chain={})["path"].read_text(encoding="utf-8")
        shots = text[text.index("## Screenshots"):]
        lines = [line for line in shots.splitlines() if line.startswith("- `")]
        self.assertTrue(lines[0].startswith("- `about` (UI yes): missing"), lines)
        self.assertTrue(lines[1].startswith("- `checkout` (UI yes): `.loop/evidence/"), lines)
        self.assertEqual(lines[2], "- `orders-api` (UI no): no shot needed")
        bundle.waive_visual(ws, "no browser driver installed", chain={})
        text = bundle.write(ws, chain={})["path"].read_text(encoding="utf-8")
        self.assertIn('Visual proof waived (', text)
        self.assertIn('"no browser driver installed"', text)

    def test_blast_radius_names_contracts_and_the_blast_radius_note_since_the_start(self) -> None:
        ws = self.changed_repo()
        old = _write(ws, "plan/contracts/old.yml", "id: old\n")
        _age(old, 10 ** 6)
        _write(ws, "plan/contracts/orders.yml", "id: orders\n")
        _write(ws, "plan/BLAST_RADIUS.md", "# Blast radius\n\nFirst paragraph.\n\nOrders API callers: web, mobile.\n")
        text = bundle.write(ws, chain={})["path"].read_text(encoding="utf-8")
        blast = text[text.index("## Blast radius"):text.index("## Screenshots")]
        self.assertIn("- `plan/contracts/orders.yml`", blast)
        self.assertNotIn("old.yml", blast)
        self.assertIn("> Orders API callers: web, mobile.", blast)
        self.assertNotIn("First paragraph", blast)
        self.assertIn("No graph index", blast)

    def test_checks_name_a_loop_check_ledger_row_only_when_one_exists(self) -> None:
        # `loop check` records no ledger row, so the bundle must not read its absence as a check that did not run.
        ws = self.changed_repo()
        made = bundle.write(ws, chain={})
        checks_part = made["path"].read_text(encoding="utf-8").split("## Checks that ran", 1)[1].split("\n## ", 1)[0]
        self.assertIn("`constraints.check` on the current source, run as this bundle was written:", checks_part)
        self.assertNotIn("ledger row", checks_part)
        row = _row(ws, "check", fingerprint=bundle.fingerprint(ws))
        again = bundle.write(ws, chain={})["path"].read_text(encoding="utf-8")
        self.assertIn(f"`loop check` ledger row {row['id']}.", again)

    def test_the_evidence_folder_is_registered_runtime_storage(self) -> None:
        import runtime_storage

        self.assertIn("evidence", runtime_storage.FOLDERS)
        ws = self.changed_repo()
        bundle.write(ws, chain={})
        self.assertEqual(runtime_storage.storage_check(ws, meta={}), "")
        self.assertIsNone(runtime_storage.write_block("Write", {"file_path": str(ws / ".loop/evidence/x/BUNDLE.md")}))


class Catch(_Repo):
    def configured(self, test_body: str) -> Path:
        ws = self.repo({"src/calc.py": "def value():\n    return 1\n",
                        "tests/test_old.py": "import unittest\n\nclass Old(unittest.TestCase):\n"
                                             "    def test_old(self):\n        self.assertTrue(True)\n"})
        command = f'"{sys.executable}" -m unittest discover -s tests -q'
        _write(ws, ".loop/dev_config.json", json.dumps({"test": {"command": command}}))
        _write(ws, "src/calc.py", "def value():\n    return 2\n")
        _write(ws, "tests/test_calc.py", "import sys, unittest\nsys.path.insert(0, 'src')\nimport calc\n\n"
                                         f"class Calc(unittest.TestCase):\n    def test_value(self):\n        {test_body}\n")
        return ws

    def worktrees(self, ws: Path) -> int:
        return _git(ws, "worktree", "list", "--porcelain").count("worktree ")

    def test_red_means_the_new_tests_catch_the_change(self) -> None:
        ws = self.configured("self.assertEqual(calc.value(), 2)")
        made = bundle.write(ws, chain={}, catch=True)
        row = made["catch"]
        self.assertEqual((row["kind"], row["verdict"], row["caught"], row["tests"]),
                         ("catch", "red", True, ["tests/test_calc.py"]))
        self.assertEqual(row["base"], _git(ws, "rev-parse", "HEAD").strip())
        self.assertIn("red: the new tests fail without the change, so they catch it",
                      made["path"].read_text(encoding="utf-8"))
        self.assertEqual(self.worktrees(ws), 1)
        self.assertEqual(_git(ws, "status", "--porcelain").count("src/calc.py"), 1)  # the change itself untouched

    def test_green_means_they_may_not_test_the_change(self) -> None:
        ws = self.configured("self.assertIn(calc.value(), (1, 2))")
        made = bundle.write(ws, chain={}, catch=True)
        self.assertEqual((made["catch"]["verdict"], made["catch"]["passed"]), ("green", True))
        self.assertIn("green: they pass without the change, so they may not test it",
                      made["path"].read_text(encoding="utf-8"))
        # Without --catch the next write shows the last catch row for this source.
        self.assertIn("green: they pass without the change", bundle.write(ws, chain={})["path"].read_text(encoding="utf-8"))
        self.assertEqual(self.worktrees(ws), 1)

    def test_no_base_commit_or_no_test_command_says_why(self) -> None:
        ws = self.configured("self.assertTrue(True)")
        (ws / ".loop" / "dev_config.json").unlink()
        made = bundle.write(ws, chain={}, catch=True)
        self.assertIsNone(made["catch"])
        self.assertIn("Catch run not possible: no test command configured", made["path"].read_text(encoding="utf-8"))
        with self.assertRaisesRegex(bundle.BundleError, "needs a base commit"):
            bundle.run_catch(ws, ["tests/test_calc.py"], bundle.EMPTY_TREE, fp="f", cid="c")


# ---------------------------------------------------------------------------- the review gate


class ReviewGate(_StateCase):
    """The review stage counts a verdict only with the bundle for this source, written before the verdict."""

    def reviewed(self, ws: Path, chain: dict, *, ago: float = 0.0) -> None:
        path = _write(ws, cr.CODE_REVIEW, "# Review\n\nApprove\n")
        if ago:
            _age(path, ago)

    def test_no_bundle_keeps_review_open_and_names_the_command(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        self.reviewed(ws, chain)
        result = cr.verify_stage(ws, "review", chain=chain)
        self.assertNotYet(result, "run loop bundle write, then the fresh review")
        self.assertIn(f"no {bundle.BUNDLE} for this chain", result["reason"])
        # Without a verdict either, the bundle comes first and today's reason follows it.
        (ws / cr.CODE_REVIEW).unlink()
        reason = cr.verify_stage(ws, "review", chain=chain)["reason"]
        self.assertTrue(reason.startswith(bundle.BUNDLE_NEEDED), reason)
        self.assertIn("a fresh-context review writes", reason)
        _bundle(ws, chain)
        self.reviewed(ws, chain)
        self.assertClosed(ws, chain, "review", cr.verify_stage(ws, "review", chain=chain))

    def test_unreadable_evidence_keeps_review_open(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        _bundle(ws, chain)
        self.reviewed(ws, chain)
        with mock.patch("bundle.visual_gap", side_effect=OSError("disk")):
            self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), "the evidence could not be read: OSError")
        with mock.patch("bundle.bundle_problem", side_effect=ValueError("bad footer")):
            self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), "the evidence could not be read: ValueError")
        self.assertClosed(ws, chain, "review", cr.verify_stage(ws, "review", chain=chain))

    def test_a_block_still_blocks_without_a_bundle(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        _write(ws, cr.CODE_REVIEW, "# Review\n\nBlock\n")
        self.assertBlocked(cr.verify_stage(ws, "review", chain=chain), "Block")

    def test_a_bundle_for_another_source_does_not_count(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        _bundle(ws, chain)
        _write(ws, "src/app.py", SMALL + "\n# changed\n")
        self.reviewed(ws, chain)
        result = cr.verify_stage(ws, "review", chain=chain)
        self.assertNotYet(result, bundle.BUNDLE_NEEDED)
        self.assertIn("is for source", result["reason"])

    def test_a_verdict_older_than_the_bundle_does_not_count(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        self.reviewed(ws, chain, ago=120)
        _bundle(ws, chain, ago=30)
        self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), "older than the evidence bundle")
        self.reviewed(ws, chain)
        self.assertClosed(ws, chain, "review", cr.verify_stage(ws, "review", chain=chain))

    def test_a_provider_review_older_than_the_bundle_does_not_count(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        with mock.patch.dict(os.environ, {"LOOP_REVIEW_PROVIDER": "openai"}):
            _row(ws, "review", fingerprint=cr._fingerprint(ws), role="review", provider="openai", ago=120)
            _age(_write(ws, cr.EXTERNAL_REVIEW, "# Review - openai\n\nApprove\n"), 120)
            result = cr.verify_stage(ws, "review", chain=chain)
            self.assertNotYet(result, bundle.BUNDLE_NEEDED)
            _bundle(ws, chain, ago=30)
            self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), "re-run `loop review`")
            row = _row(ws, "review", fingerprint=cr._fingerprint(ws), role="review", provider="openai")
            _write(ws, cr.EXTERNAL_REVIEW, "# Review - openai\n\nApprove\n")
            result = cr.verify_stage(ws, "review", chain=chain)
            self.assertClosed(ws, chain, "review", result)
            self.assertEqual(result["reason"], f"{row['id']} (Approve)")

    def test_a_ui_change_without_a_map_needs_a_shot_or_a_waiver(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        _write(ws, "src/App.tsx", "export const App = () => null\n")
        _bundle(ws, chain)
        self.reviewed(ws, chain)
        result = cr.verify_stage(ws, "review", chain=chain)
        self.assertNotYet(result, bundle.VISUAL_NEEDED)
        self.assertIn("missing: the change", result["reason"])
        image = _write(self.base, "shot.png", "")
        image.write_bytes(PNG)
        bundle.shot(ws, "app", image, chain=chain)
        self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), "newer than BUNDLE.md")
        _bundle(ws, chain, ago=0.0)
        time.sleep(0.05)
        self.reviewed(ws, chain)
        self.assertClosed(ws, chain, "review", cr.verify_stage(ws, "review", chain=chain))

    def test_with_a_map_each_touched_ui_feature_needs_its_own_shot(self) -> None:
        ws = self.workspace({"src/ui/cart.tsx": "a\n", "src/api/orders.py": "a\n"})
        _write(ws, fm.FEATURE_MAP, MAP)
        chain = self.custom(ws, ["review"])
        _write(ws, "src/api/orders.py", "b\n")
        _bundle(ws, chain)
        self.reviewed(ws, chain)
        self.assertClosed(ws, chain, "review", cr.verify_stage(ws, "review", chain=chain))  # UI: no
        _write(ws, "src/ui/cart.tsx", "b\n")
        _bundle(ws, chain)
        self.reviewed(ws, chain)
        result = cr.verify_stage(ws, "review", chain=chain)
        self.assertNotYet(result, bundle.VISUAL_NEEDED)
        self.assertIn("missing: checkout", result["reason"])
        image = _write(self.base, "shot.png", "")
        image.write_bytes(PNG)
        _write(ws, fm.FEATURE_MAP, MAP + "| other | Other | /o | src/other/** |  | yes |\n")
        bundle.shot(ws, "other", image, chain=chain)
        self.assertIn("missing: checkout", cr.verify_stage(ws, "review", chain=chain)["reason"])
        with mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1"}):
            with self.assertRaises(bundle.Refused):
                bundle.waive_visual(ws, "no browser driver installed", chain=chain)
        bundle.waive_visual(ws, "no browser driver installed", chain=chain)
        self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), "newer than BUNDLE.md")
        _bundle(ws, chain, ago=0.0)
        time.sleep(0.05)
        self.reviewed(ws, chain)
        self.assertClosed(ws, chain, "review", cr.verify_stage(ws, "review", chain=chain))

    def test_the_provider_prompt_carries_the_bundle_first(self) -> None:
        import external_review

        ws = self.workspace({"src/app.py": SMALL})
        self.assertIn("(none for this source: `loop bundle write` makes it)", external_review.review_prompt(ws))
        bundle.write(ws, chain={})
        prompt = external_review.review_prompt(ws)
        self.assertLess(prompt.index("## Evidence bundle"), prompt.index("## Task"))
        self.assertIn("# Evidence bundle", prompt)

    def test_the_provider_prompt_leaves_out_a_bundle_for_an_older_source(self) -> None:
        import external_review
        from session_lifecycle import write_meta

        ws = self.workspace({"src/app.py": SMALL})
        write_meta(ws, {"chain": {"id": "C-20261213T000000-abcdef", "stages": []}})  # one folder for both sources
        made = bundle.write(ws)
        self.assertIn("\n# Evidence bundle", external_review.review_prompt(ws))
        _write(ws, "src/app.py", SMALL + "\n# changed after the bundle\n")
        self.assertTrue(made["path"].is_file())
        prompt = external_review.review_prompt(ws)
        self.assertIn("(none for this source: `loop bundle write` makes it)", prompt)
        self.assertNotIn("\n# Evidence bundle", prompt)

    def test_a_provider_row_recorded_before_the_bundle_does_not_count_though_its_file_is_newer(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        with mock.patch.dict(os.environ, {"LOOP_REVIEW_PROVIDER": "openai"}):
            _row(ws, "review", fingerprint=cr._fingerprint(ws), role="review", provider="openai", ago=120)
            _bundle(ws, chain, ago=30)
            _write(ws, cr.EXTERNAL_REVIEW, "# Review - openai\n\nApprove\n")  # touched after the bundle
            self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), "re-run `loop review`")

    def test_a_waiver_row_written_inside_a_run_never_counts(self) -> None:
        import verification

        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        _write(ws, "src/App.tsx", "export const App = () => null\n")
        with mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": "nightly-1"}):
            # What inline code in a run can still write past `loop bundle waive-visual`'s refusal: the ledger
            # stamps the run on every row it records, last, whatever the caller passes.
            forged = verification.record(ws, kind=bundle.VISUAL_WAIVER, command="loop bundle waive-visual",
                                         exit_code=0, fingerprint=cr._fingerprint(ws), extra={"why": "no browser"})
        self.assertEqual(forged["run_id"], "nightly-1")
        self.assertEqual(bundle.visual_gap(ws, cr._fingerprint(ws), ["src/App.tsx"], verification.records(ws)),
                         ["the change"])
        made = _bundle(ws, chain)
        text = made.read_text(encoding="utf-8")
        self.assertIn(f"Waiver rows written inside an unattended run do not count: {forged['id']}.", text)
        self.assertNotIn("Visual proof waived", text)
        self.reviewed(ws, chain)
        result = cr.verify_stage(ws, "review", chain=chain)
        self.assertNotYet(result, bundle.VISUAL_NEEDED)
        self.assertIn("missing: the change", result["reason"])
        person = bundle.waive_visual(ws, "no browser driver installed", chain=chain)
        made = _bundle(ws, chain)
        self.assertIn(f"Visual proof waived ({person['id']})", made.read_text(encoding="utf-8"))
        self.reviewed(ws, chain)
        self.assertClosed(ws, chain, "review", cr.verify_stage(ws, "review", chain=chain))

    def test_a_shot_or_a_waiver_for_an_older_source_does_not_count(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        _write(ws, "src/App.tsx", "export const App = () => 1\n")
        image = _write(self.base, "shot.png", "")
        image.write_bytes(PNG)
        bundle.shot(ws, "app", image, chain=chain)
        _write(ws, "src/App.tsx", "export const App = () => 2\n")  # changed after the shot
        _bundle(ws, chain)
        self.reviewed(ws, chain)
        result = cr.verify_stage(ws, "review", chain=chain)
        self.assertNotYet(result, bundle.VISUAL_NEEDED)
        self.assertIn("missing: the change", result["reason"])
        bundle.waive_visual(ws, "no browser driver installed", chain=chain)
        _write(ws, "src/App.tsx", "export const App = () => 3\n")  # changed after the waiver
        _bundle(ws, chain)
        self.reviewed(ws, chain)
        self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), bundle.VISUAL_NEEDED)

    def test_a_ui_cell_that_is_neither_yes_nor_no_asks_for_a_shot(self) -> None:
        ws = self.workspace({"src/promo/banner.py": "a\n"})
        _write(ws, fm.FEATURE_MAP, MAP + "| promo | Promo | /promo | src/promo/** |  | maybe |\n")
        chain = self.custom(ws, ["review"])
        _write(ws, "src/promo/banner.py", "b\n")
        _bundle(ws, chain)
        self.reviewed(ws, chain)
        result = cr.verify_stage(ws, "review", chain=chain)
        self.assertNotYet(result, bundle.VISUAL_NEEDED)
        self.assertIn("missing: promo", result["reason"])

    def test_a_map_that_does_not_parse_asks_for_proof_of_any_change(self) -> None:
        broken = {"a row short of a cell": MAP + "| promo | Promo | /promo | src/promo/** | yes |\n",
                  "a header typo": MAP.replace("| Reached by |", "| Reached By |")}
        for name, text in broken.items():
            with self.subTest(name):
                ws = self.workspace({"src/promo/banner.py": "a\n"})
                _write(ws, fm.FEATURE_MAP, text)
                chain = self.custom(ws, ["review"])
                _write(ws, "src/promo/banner.py", "b\n")
                made = _bundle(ws, chain)
                self.assertIn("`plan/FEATURE_MAP.md` does not parse (", made.read_text(encoding="utf-8"))
                self.reviewed(ws, chain)
                result = cr.verify_stage(ws, "review", chain=chain)
                self.assertNotYet(result, bundle.VISUAL_NEEDED)
                self.assertIn("missing: every touched feature (`plan/FEATURE_MAP.md` does not parse", result["reason"])
                _write(ws, fm.FEATURE_MAP, MAP)  # fixed: the change touches no UI feature
                _bundle(ws, chain)
                self.reviewed(ws, chain)
                self.assertClosed(ws, chain, "review", cr.verify_stage(ws, "review", chain=chain))

    def test_a_shot_recorded_after_the_bundle_is_told_by_its_id_not_the_clock(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        _write(ws, "src/App.tsx", "export const App = () => null\n")
        made = _bundle(ws, chain, ago=30)
        self.assertIn(f"\n{bundle.PROOF_ROWS}none\n", made.read_text(encoding="utf-8"))
        # Appended after the write but stamped before it, as a shot taken in the second the bundle was written
        # is: a ledger stamp has whole seconds, a file time does not.
        shot = _row(ws, bundle.VISUAL, fingerprint=cr._fingerprint(ws), ago=40, feature="app",
                    path=".loop/evidence/x/shots/app.png")
        self.reviewed(ws, chain)
        result = cr.verify_stage(ws, "review", chain=chain)
        self.assertNotYet(result, bundle.BUNDLE_NEEDED)
        self.assertIn(f"a screenshot or waiver is newer than {bundle.BUNDLE}", result["reason"])
        made = _bundle(ws, chain)
        self.assertIn(f"\n{bundle.PROOF_ROWS}{shot['id']}\n", made.read_text(encoding="utf-8"))
        self.reviewed(ws, chain)
        self.assertClosed(ws, chain, "review", cr.verify_stage(ws, "review", chain=chain))
        # A bundle without the line (an older writer's, or one edited by hand) fails closed.
        made.write_text(made.read_text(encoding="utf-8").replace(f"{bundle.PROOF_ROWS}{shot['id']}\n", ""),
                        encoding="utf-8")
        _age(made, 30)
        self.reviewed(ws, chain)
        self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), f"newer than {bundle.BUNDLE}")


class ReviewGateInGit(_Repo):
    """Review reads the diff from the chain's start commit, so work in the tree before the chain started counts."""

    def setUp(self) -> None:
        super().setUp()
        config = mock.patch("providers.load", return_value=({}, ""))
        config.start()
        self.addCleanup(config.stop)
        for key in ("LOOP_REVIEW_PROVIDER", "LOOP_REVIEW_COMMAND"):
            os.environ.pop(key, None)

    def test_a_code_review_chain_of_uncommitted_ui_work_needs_its_shot(self) -> None:
        ws = self.repo({"src/App.tsx": "export const App = () => 'a'\n", "tests/test_app.py": "def test_a():\n    pass\n"})
        _write(ws, "src/App.tsx", "export const App = () => 'b'\n")  # the work the person asks to have reviewed
        routed = cr.route("review my uncommitted changes to the app", ws)
        self.assertEqual(routed.get("intent"), "code-review")
        chain = cr.plan_chain(ws, routed)
        self.assertEqual(cr._Ctx(ws, chain).changes, [])  # the chain itself changed nothing yet
        self.assertEqual(fm.changed(ws, chain=chain), ["src/App.tsx"])
        made = bundle.write(ws, chain=chain)["path"]
        text = made.read_text(encoding="utf-8")
        self.assertIn("- `src/App.tsx`", text)
        self.assertIn("The change as a whole: missing", text)
        _age(made, 30)
        _write(ws, cr.CODE_REVIEW, "# Review\n\nApprove\n")
        result = cr.verify_stage(ws, "review", chain=chain)
        self.assertEqual((result["ok"], result["blocked"]), (False, False), result)
        self.assertIn(f"{bundle.VISUAL_NEEDED} - missing: the change", result["reason"])
        bundle.shot(ws, "app", _image(self.outside, "s.png", PNG), chain=chain)
        _age(bundle.write(ws, chain=chain)["path"], 30)
        _write(ws, cr.CODE_REVIEW, "# Review\n\nApprove\n")
        result = cr.verify_stage(ws, "review", chain=chain)
        self.assertEqual((result["ok"], result["blocked"]), (True, False), result)

    def test_a_start_commit_that_is_gone_falls_back_to_the_changes_against_head(self) -> None:
        ws = self.repo({"src/App.tsx": "a\n"})
        _write(ws, "src/App.tsx", "b\n")
        chain = {"id": "C-20261213T000000-abcdef", "stages": [], "start_head": "0" * 40}
        self.assertEqual(fm.changed(ws, chain=chain, own=["src/other.py"]), ["src/App.tsx", "src/other.py"])


class Leash(_Repo):
    """A run writes review evidence and exploration only through the CLI, and never the feature map."""

    PATHS = (".loop/evidence/C-1/BUNDLE.md", ".loop/evidence/C-1/shots/app-1.png", ".loop/explore/r1/walks.json",
             "plan/FEATURE_MAP.md")

    def decide(self, ws: Path, tool: str, tool_input: dict) -> str | None:
        import _unattended_guard_rules as rules

        data = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(ws), "tool_input": tool_input}
        return rules.decide(data, unattended_mode=True, workspace=ws)[0]

    def test_a_run_cannot_write_the_evidence_the_exploration_or_the_map_by_hand(self) -> None:
        import _unattended_guard_rules as rules

        ws = self.repo({"src/app.py": "x\n"})
        for rel in self.PATHS:
            with self.subTest(rel=rel):
                self.assertTrue(rules.is_leash_path(rel))
                self.assertIsNotNone(self.decide(ws, "Write", {"file_path": str(ws / rel), "content": "forged"}))
                self.assertIsNotNone(self.decide(ws, "Edit", {"file_path": rel, "old_string": "a", "new_string": "b"}))
                self.assertIsNotNone(self.decide(ws, "Bash", {"command": f"echo forged > {rel}"}))
                self.assertIsNotNone(self.decide(ws, "Bash", {"command": f"cp elsewhere.png {rel}"}))
        self.assertIsNotNone(self.decide(ws, "Bash", {"command": "sed -i 's/| yes |/| no |/' plan/FEATURE_MAP.md"}))
        self.assertIsNone(self.decide(ws, "Read", {"file_path": str(ws / self.PATHS[0])}))

    def test_the_cli_is_still_the_writer_in_a_run(self) -> None:
        ws = self.repo({"src/app.py": "x\n"})
        for command in ("loop bundle write", "loop bundle shot app shot.png", "loop features draft",
                        "loop explore --url https://staging.example.invalid --walks 2 --seed 7"):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(ws, "Bash", {"command": command}))
        os.environ.update({"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": "nightly-1"})
        _write(ws, "src/app.py", "y\n")
        row = bundle.shot(ws, "app", _image(self.outside, "s.png", PNG), chain={})
        self.assertTrue((ws / row["path"]).is_file())
        made = bundle.write(ws, chain={})
        self.assertIn(f"{bundle.PROOF_ROWS}{row['id']}", made["path"].read_text(encoding="utf-8"))


class TemplateAllowsTheBundle(unittest.TestCase):
    def test_every_template_job_that_reaches_review_may_write_the_bundle_and_a_shot(self) -> None:
        import schedules

        spec = json.loads((ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))
        self.assertEqual(schedules.check(spec), [])
        prefixes = {"loop bundle write": "Bash(loop bundle write:*)", "loop bundle shot": "Bash(loop bundle shot:*)"}
        reaching = [job for job in schedules.expand(spec)["jobs"] if job.get("stop_at") in ("review", "security")]
        self.assertTrue(reaching)
        for job in reaching:
            for command, rule in prefixes.items():
                with self.subTest(job=job["id"], command=command):
                    self.assertIn(rule, job["allow"])
        self.assertNotIn("Bash(loop bundle waive-visual:*)", spec["defaults"]["allow"])


class TempFolders(_Repo):
    def test_the_repository_folder_is_gone_after_the_test(self) -> None:
        ws = self.repo({"src/app.py": "x\n"})
        self.assertTrue(any((ws / ".git" / "objects").rglob("*")))
        self.doCleanups()
        self.assertFalse(self.tmp.exists())


class AppDriverIsCore(unittest.TestCase):
    def test_app_driver_moved_from_library_to_core(self) -> None:
        import skill_triggers

        self.assertEqual(skill_triggers.tier("app-driver"), "core")
        self.assertNotIn("app-driver", skill_triggers.load()["library"])
        self.assertEqual(cr.check(), [])

    def test_the_skills_say_what_f2_asks(self) -> None:
        driver = " ".join((ROOT / "skills/app-driver/SKILL.md").read_text(encoding="utf-8").split())
        self.assertIn("Use Playwright only if the project already has it installed; never install it or a browser", driver)
        self.assertIn("visual proof needs a browser driver", driver)
        self.assertIn("`loop bundle shot <feature-id> <png>`", driver)
        reviewer = " ".join((ROOT / "skills/code-reviewer/SKILL.md").read_text(encoding="utf-8").split())
        self.assertIn("READ BUNDLE.md -> READ the diff", reviewer)
        self.assertIn("A bundle line marked `no proof` or `missing` is a finding", reviewer)
        runner = " ".join((ROOT / "skills/loop-engine/chain.md").read_text(encoding="utf-8").split())
        self.assertIn("Then `loop bundle write`", runner)
        self.assertIn("Its reading list starts with `.loop/evidence/<chain>/BUNDLE.md`", runner)


def _args(**values):
    import argparse

    return argparse.Namespace(**values)


if __name__ == "__main__":
    unittest.main()
