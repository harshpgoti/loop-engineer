"""F1, the correction ratchet: `loop correct`, plan/CHECKS.json, `loop checks prove|propose|baseline`, the
check-accept approval, registered checks inside `loop check`, and `checks.delivery_problems`.

Synthetic git history in temporary folders only; nothing is installed and nothing touches the network.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import checks  # noqa: E402
import constraints  # noqa: E402
import corrections  # noqa: E402
import event_store  # noqa: E402
import loop_cli  # noqa: E402
import pending_writes as pw  # noqa: E402
import verification  # noqa: E402

CLI = SCRIPTS / "loop_cli.py"
RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_RUN_HOME", "LOOP_WORKSPACE")
PY = f'"{sys.executable}"'
RULE = "Never call eval(); parse with ast.literal_eval or json.loads."
# The enforcer: one line per call of the named function under src/, "<line>:<path>: <text>".
SCAN = '''import pathlib, re, sys
word = sys.argv[1]
pattern = re.compile(r"\\b" + re.escape(word) + r"\\(")
for path in sorted(pathlib.Path("src").rglob("*.py")):
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if pattern.search(line):
            print(f"{number}:{path.as_posix()}: {line.strip()}")
'''
GATE = '''import pathlib, sys
sys.exit(1 if pathlib.Path("src/FORBIDDEN").exists() else 0)
'''
TEXT_KEY = r"^\d+:(.*)$"


def _clean_env(**extra: str) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in RUN_ENV}
    env.update(PYTHONIOENCODING="utf-8", LOOP_AUTO_UPDATE="off", PYTHONDONTWRITEBYTECODE="1", **extra)
    return env


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], text=True, capture_output=True, check=True,
                          encoding="utf-8", errors="replace").stdout.strip()


def loop(*argv: str, env: dict[str, str] | None = None) -> tuple[int, str, str]:
    done = subprocess.run([sys.executable, str(CLI), *argv], text=True, capture_output=True, check=False,
                          encoding="utf-8", errors="replace", env=env or _clean_env())
    return done.returncode, done.stdout, done.stderr


def entry(cid: str, *, word: str = "eval", key_regex: str = TEXT_KEY, status: str = "proposed",
          klass: str = "unsafe-eval", mode: str = "lines", command: str | None = None) -> dict:
    return {"id": cid, "rule": RULE, "class": klass,
            "command": command or f"{PY} tools/scan.py {word}", "mode": mode, "key_regex": key_regex,
            "level": 3, "enforcer_files": ["tools/scan.py"] if mode == "lines" else ["gates/gate.py"],
            "baseline": f"checks/{cid}.baseline", "status": status, "accepted_hash": "", "accepted_by": "",
            "proven_on": {}}


class _Repo(unittest.TestCase):
    """A product whose workspace is its repository: a legacy eval (baselined), a commit that added a second
    one (the mistake) and a commit that fixed it."""

    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, _clean_env(), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.ws = self.tmp / "product"
        self.ws.mkdir()
        git(self.ws, "init", "-q")
        for key, value in (("user.email", "loop@example.invalid"), ("user.name", "Loop Test"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(self.ws, "config", key, value)
        self.write("tools/scan.py", SCAN)
        self.write("gates/gate.py", GATE)
        self.write("src/app.py", 'import json\nlegacy = eval("1 + 1")\n')
        self.write("src/util.py", "def helper():\n    return 1\n")
        self.legacy = self.commit("legacy code")
        self.write("src/app.py", 'import json\nlegacy = eval("1 + 1")\nvalue = eval(input())\n')
        self.bad = self.commit("read the value")
        self.write("src/app.py", 'import json\nlegacy = eval("1 + 1")\nvalue = int(input())\n')
        self.fix = self.commit("fix: parse the value")

    def write(self, rel: str, text: str) -> Path:
        path = self.ws / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def commit(self, message: str) -> str:
        git(self.ws, "add", "-A")
        git(self.ws, "commit", "-q", "-m", message)
        return git(self.ws, "rev-parse", "HEAD")

    def register(self, *entries: dict) -> None:
        self.write(checks.REGISTRY, json.dumps({"version": 1, "checks": list(entries)}, indent=2) + "\n")

    def registry(self) -> dict:
        return json.loads((self.ws / checks.REGISTRY).read_text(encoding="utf-8"))

    def check(self, cid: str) -> dict:
        return checks.find(self.registry(), cid)

    def patch(self, name: str, rel: str, line: str) -> Path:
        path = self.tmp / name
        path.write_text(f"diff --git a/{rel} b/{rel}\nnew file mode 100644\n--- /dev/null\n+++ b/{rel}\n"
                        f"@@ -0,0 +1 @@\n+{line}\n", encoding="utf-8", newline="\n")
        return path

    def accept_directly(self, cid: str) -> None:
        """An accepted entry as a person's approval leaves it, for the cases that test enforcement only."""
        registry = self.registry()
        check = checks.find(registry, cid)
        check.update(status="accepted", accepted_hash=checks.check_hash(check, self.ws), accepted_by="act-000000000000")
        checks.save(self.ws, registry)

    def findings(self) -> list[dict]:
        return [item for item in constraints.check(self.ws) if item["rule"].startswith("check")]

    def unattended(self, run_id: str = "nightly-20261211T0300Z"):
        return mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": run_id})

    def fresh(self) -> list[str]:
        """The --fresh patch every proof needs: the same mistake in a new file."""
        return [str(self.patch("fresh.patch", "src/new.py", "z = eval(input())"))]

    def prove_good(self) -> dict:
        self.register(entry("no-eval"))
        checks.write_baseline(self.ws, "no-eval")
        return checks.prove(self.ws, "no-eval", self.bad, fresh=self.fresh(),
                            ok=[str(self.patch("ok.patch", "src/ok.py", "z = int(input())"))])


# ---------------------------------------------------------------------------- 1. loop correct


class Correct(_Repo):
    def correct(self, *extra: str, env: dict[str, str] | None = None) -> tuple[int, str, str]:
        return loop("correct", "raw SQL in a request handler", "--class", "raw-sql", *extra,
                    "--workspace", str(self.ws), env=env)

    def test_the_second_correction_of_a_class_prints_the_propose_line(self) -> None:
        code, out, err = self.correct("--evidence", self.bad[:10])
        self.assertEqual(code, 0, err)
        self.assertIn("class raw-sql seen 1 time", out)
        self.assertNotIn("propose one", out)
        code, out, err = self.correct()
        self.assertEqual(code, 0, err)
        self.assertIn("class raw-sql seen 2 times", out)
        self.assertIn("class raw-sql seen 2 times and no check covers it: propose one "
                      "(skills/hookify-rules/enforcement-ladder.md)", out)
        rows = corrections.load(self.ws)
        self.assertEqual([row["class"] for row in rows], ["raw-sql", "raw-sql"])
        self.assertEqual(set(rows[0]), {"id", "at", "text", "class", "evidence", "escaped", "source", "run_id"})
        self.assertRegex(rows[0]["id"], r"^C-[0-9a-f]{12}$")
        self.assertEqual((rows[0]["source"], rows[0]["run_id"], rows[0]["evidence"]), ("cli", "", [self.bad[:10]]))
        self.assertEqual(corrections.uncovered(self.ws), [("raw-sql", 2)])
        kinds = [event["type"] for event in event_store.read(self.ws)]
        self.assertEqual(kinds.count("correction.recorded"), 2)

    def test_a_check_naming_the_class_silences_the_propose_line(self) -> None:
        self.register(entry("no-raw-sql", klass="raw-sql"))
        self.correct()
        code, out, _err = self.correct()
        self.assertEqual(code, 0)
        self.assertIn("seen 2 times", out)
        self.assertNotIn("propose one", out)
        self.assertEqual(corrections.uncovered(self.ws), [])

    def test_allowed_unattended_and_the_record_takes_the_run_id(self) -> None:
        env = _clean_env(LOOP_UNATTENDED="1", LOOP_RUN_ID="nightly-20261211T0300Z")
        code, _out, err = self.correct("--source", "review", env=env)
        self.assertEqual(code, 0, err)
        row = corrections.load(self.ws)[-1]
        self.assertEqual((row["run_id"], row["source"]), ("nightly-20261211T0300Z", "review"))

    def test_inside_a_runs_worktree_the_record_goes_to_the_main_workspace(self) -> None:
        wt_ws = self.ws / ".loop" / "runs" / "nightly" / "20261211T0300Z" / "wt"
        wt_ws.mkdir(parents=True)
        with mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": "nightly-20261211T0300Z",
                                          "LOOP_RUN_HOME": str(self.ws)}):
            corrections.record(wt_ws, "missed a null check", "null-check", source="review")
        self.assertFalse((wt_ws / corrections.LOG).exists())
        self.assertEqual(corrections.load(self.ws)[-1]["run_id"], "nightly-20261211T0300Z")

    def test_escaped_resolves_to_the_full_sha_and_bad_input_is_refused(self) -> None:
        code, _out, err = self.correct("--escaped", self.bad[:8], "--source", "triage")
        self.assertEqual(code, 0, err)
        self.assertEqual(corrections.load(self.ws)[-1]["escaped"], self.bad)
        code, _out, err = self.correct("--escaped", "not-a-sha")
        self.assertEqual(code, 1)
        self.assertIn("--escaped", err)
        code, _out, err = loop("correct", "x", "--class", "Bad Class!", "--workspace", str(self.ws))
        self.assertEqual(code, 1)
        self.assertIn("--class", err)
        self.assertEqual(len(corrections.load(self.ws)), 1)

    def test_a_torn_line_is_skipped_and_the_next_record_starts_on_its_own_line(self) -> None:
        corrections.record(self.ws, "first", "raw-sql")
        with (self.ws / corrections.LOG).open("a", encoding="utf-8", newline="\n") as handle:
            handle.write('{"id": "C-torn", "cla')
        corrections.record(self.ws, "second", "raw-sql")
        self.assertEqual([row["text"] for row in corrections.load(self.ws)], ["first", "second"])

    def test_the_cli_sources_match_the_module(self) -> None:
        self.assertEqual(loop_cli.CORRECTION_SOURCES, corrections.SOURCES)


# ---------------------------------------------------------------------------- 2. prove


class Prove(_Repo):
    def test_a_check_that_greps_for_the_banned_call_passes_every_scenario(self) -> None:
        made: list[str] = []
        real = tempfile.mkdtemp

        def spy(*args, **kwargs):
            made.append(real(*args, **kwargs))
            return made[-1]

        with mock.patch.object(checks.tempfile, "mkdtemp", side_effect=spy):
            result = self.prove_good()
        self.assertTrue(result["passed"], result["scenarios"])
        self.assertEqual([item["name"] for item in result["scenarios"]], ["revert", "head", "fresh", "ok", "touch"])
        self.assertTrue(all(item["passed"] for item in result["scenarios"]))
        row = verification.latest(self.ws, kind="check-proof")
        self.assertEqual((row["check"], row["hash"], row["revert"]), ("no-eval", result["hash"], self.bad))
        self.assertEqual(row["hash"], checks.check_hash(self.check("no-eval"), self.ws))
        self.assertEqual(self.check("no-eval")["proven_on"], {"revert": self.bad, "ledger": row["id"]})
        self.assertEqual(len(made), 1)
        self.assertFalse(Path(made[0]).exists(), "the temp worktree is removed")
        self.assertEqual(git(self.ws, "worktree", "list", "--porcelain").count("worktree "), 1)
        self.assertEqual(git(self.ws, "status", "--porcelain", "--untracked-files=no"), "")

    def test_a_line_number_keyed_check_fails_touch(self) -> None:
        self.register(entry("no-eval-lines", key_regex=""))
        checks.write_baseline(self.ws, "no-eval-lines")
        result = checks.prove(self.ws, "no-eval-lines", self.bad, fresh=self.fresh())
        verdicts = {item["name"]: item["passed"] for item in result["scenarios"]}
        self.assertEqual(verdicts, {"revert": True, "head": True, "fresh": True, "touch": False})
        self.assertFalse(result["passed"])
        self.assertFalse(verification.latest(self.ws, kind="check-proof")["passed"])
        self.assertEqual(self.check("no-eval-lines")["proven_on"], {}, "a failed proof proves nothing")

    def test_a_check_that_never_fires_fails_revert(self) -> None:
        self.register(entry("no-exec", word="exec"))
        result = checks.prove(self.ws, "no-exec", self.bad)
        verdicts = {item["name"]: item["passed"] for item in result["scenarios"]}
        self.assertFalse(verdicts["revert"])
        self.assertTrue(verdicts["head"])
        self.assertFalse(result["passed"])

    def test_fresh_must_fail_and_ok_must_pass(self) -> None:
        self.register(entry("no-eval"))
        checks.write_baseline(self.ws, "no-eval")
        clean = self.patch("clean.patch", "src/new.py", "z = int(input())")
        bad = self.patch("bad.patch", "src/ok.py", "z = eval(input())")
        result = checks.prove(self.ws, "no-eval", self.bad, fresh=[str(clean)], ok=[str(bad)])
        verdicts = {item["name"]: item["passed"] for item in result["scenarios"]}
        self.assertEqual((verdicts["fresh"], verdicts["ok"]), (False, False))
        self.assertFalse(result["passed"])

    def test_the_worktree_is_removed_when_a_scenario_raises(self) -> None:
        self.register(entry("no-eval"))
        made: list[str] = []
        real = tempfile.mkdtemp

        def spy(*args, **kwargs):
            made.append(real(*args, **kwargs))
            return made[-1]

        with mock.patch.object(checks.tempfile, "mkdtemp", side_effect=spy), \
                mock.patch.object(checks, "_touch", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                checks.prove(self.ws, "no-eval", self.bad)
        self.assertFalse(Path(made[0]).exists())
        self.assertEqual(git(self.ws, "worktree", "list", "--porcelain").count("worktree "), 1)

    def test_the_current_enforcer_is_laid_over_every_scenario(self) -> None:
        self.write("tools/scan_new.py", SCAN)  # never committed: no commit in the history holds it
        check = entry("no-eval-new", command=f"{PY} tools/scan_new.py eval")
        check["enforcer_files"] = ["tools/scan_new.py"]
        self.register(check)
        checks.write_baseline(self.ws, "no-eval-new")
        result = checks.prove(self.ws, "no-eval-new", self.bad, fresh=self.fresh())
        self.assertTrue(result["passed"], result["scenarios"])

    def test_the_cli_reports_each_scenario(self) -> None:
        self.register(entry("no-eval"))
        checks.write_baseline(self.ws, "no-eval")
        code, out, err = loop("checks", "prove", "no-eval", "--revert", self.bad, "--fresh", self.fresh()[0],
                              "--workspace", str(self.ws))
        self.assertEqual(code, 0, out + err)
        for name in ("PASS revert", "PASS head", "PASS fresh", "PASS touch", "next: loop checks propose no-eval"):
            self.assertIn(name, out)


# ---------------------------------------------------------------------------- 3. propose


class Propose(_Repo):
    def test_refused_without_a_proof_and_staged_with_one(self) -> None:
        self.register(entry("no-eval"))
        checks.write_baseline(self.ws, "no-eval")
        code, _out, err = loop("checks", "propose", "no-eval", "--workspace", str(self.ws))
        self.assertEqual(code, 1)
        self.assertIn("no proof", err)
        self.assertEqual(pw.list_actions(self.ws), [])
        result = checks.prove(self.ws, "no-eval", self.bad, fresh=self.fresh())
        self.assertTrue(result["passed"])
        code, out, err = loop("checks", "propose", "no-eval", "--workspace", str(self.ws))
        self.assertEqual(code, 0, err)
        [record] = pw.list_actions(self.ws)
        self.assertEqual((record["action"], record["subject"], record["status"]), ("check-accept", "no-eval", "proposed"))
        self.assertEqual(record["binding"], checks.binding("no-eval", result["hash"], result["baseline"]))
        self.assertIn(RULE, record["reason"])
        self.assertIn(result["row"]["id"], record["reason"])
        self.assertIn(f"loop pending approve {record['id']}", out)
        self.assertEqual(self.check("no-eval")["status"], "proposed", "proposing accepts nothing")
        self.assertIn("check.proposed", [event["type"] for event in event_store.read(self.ws)])

    def test_a_failed_proof_or_a_proof_for_another_hash_does_not_count(self) -> None:
        self.register(entry("no-eval-lines", key_regex=""))
        checks.write_baseline(self.ws, "no-eval-lines")
        checks.prove(self.ws, "no-eval-lines", self.bad)
        with self.assertRaisesRegex(checks.CheckError, "no proof"):
            checks.propose(self.ws, "no-eval-lines")
        self.register(entry("no-eval"))
        checks.write_baseline(self.ws, "no-eval")
        self.assertTrue(checks.prove(self.ws, "no-eval", self.bad, fresh=self.fresh())["passed"])
        self.write("tools/scan.py", SCAN + "# reworded\n")
        with self.assertRaisesRegex(checks.CheckError, "no proof"):
            checks.propose(self.ws, "no-eval")
        self.assertEqual(pw.list_actions(self.ws), [])

    def test_a_new_proposal_for_a_moved_check_supersedes_the_old_one(self) -> None:
        first = self.propose_proven()
        self.write("tools/scan.py", SCAN + "# reworded\n")
        self.assertTrue(checks.prove(self.ws, "no-eval", self.bad, fresh=self.fresh())["passed"])
        second = checks.propose(self.ws, "no-eval")
        records = {record["id"]: record for record in pw.list_actions(self.ws)}
        self.assertEqual(records[first["id"]]["status"], "rejected")
        self.assertEqual(records[second["id"]]["status"], "proposed")

    def propose_proven(self) -> dict:
        self.assertTrue(self.prove_good()["passed"])
        return checks.propose(self.ws, "no-eval")


# ---------------------------------------------------------------------------- 4. approve


class Approve(_Repo):
    def setUp(self) -> None:
        super().setUp()
        self.assertTrue(self.prove_good()["passed"])
        self.record = checks.propose(self.ws, "no-eval")

    def test_an_attended_approve_accepts_the_check_in_one_step(self) -> None:
        code, out, err = loop("pending", "list", "--workspace", str(self.ws))
        self.assertEqual(code, 0, err)
        self.assertIn(f"action {self.record['id']} check-accept no-eval", out)
        self.assertIn("accepts: check no-eval in plan/CHECKS.json", out)
        code, out, err = loop("pending", "approve", self.record["id"], "--workspace", str(self.ws))
        self.assertEqual(code, 0, err)
        self.assertIn("accepted check no-eval", out)
        check = self.check("no-eval")
        self.assertEqual((check["status"], check["accepted_by"]), ("accepted", self.record["id"]))
        self.assertEqual(check["accepted_hash"], checks.check_hash(check, self.ws))
        [record] = pw.list_actions(self.ws)
        self.assertEqual(record["status"], "done")
        self.assertIn("check.accepted", [event["type"] for event in event_store.read(self.ws)])

    def test_an_unattended_approve_is_refused(self) -> None:
        with self.unattended():
            with self.assertRaisesRegex(pw.PendingError, "refused in an unattended run"):
                pw.approve_action(self.ws, self.record["id"])
            with self.assertRaisesRegex(pw.PendingError, "refused in an unattended run"):
                pw.approve_pending(self.ws, write_id=self.record["id"])
        self.assertEqual(self.check("no-eval")["status"], "proposed")
        self.assertEqual(pw.list_actions(self.ws)[0]["status"], "proposed")

    def test_a_hash_change_after_the_proposal_refuses_the_approve(self) -> None:
        self.write("tools/scan.py", SCAN.replace("sorted(", "list("))
        with self.assertRaisesRegex(pw.PendingError, "changed since it was proposed"):
            pw.approve_pending(self.ws, write_id=self.record["id"])
        self.assertEqual(self.check("no-eval")["status"], "proposed")
        self.assertEqual(pw.list_actions(self.ws)[0]["status"], "proposed")
        registry = self.registry()
        checks.find(registry, "no-eval")["command"] += " --strict"
        self.write("tools/scan.py", SCAN)
        checks.save(self.ws, registry)
        with self.assertRaisesRegex(pw.PendingError, "changed since it was proposed"):
            pw.approve_action(self.ws, self.record["id"])

    def test_a_newer_failing_proof_at_the_same_hash_voids_the_approval(self) -> None:
        bad_ok = self.patch("bad-ok.patch", "src/ok2.py", "z = eval(input())")
        self.assertFalse(checks.prove(self.ws, "no-eval", self.bad, ok=[str(bad_ok)])["passed"])
        with self.assertRaisesRegex(pw.PendingError, "no passing proof"):
            pw.approve_action(self.ws, self.record["id"])
        self.assertEqual(self.check("no-eval")["status"], "proposed")

    def test_an_accepted_check_is_not_proposed_again_at_the_same_hash(self) -> None:
        pw.approve_action(self.ws, self.record["id"])
        with self.assertRaisesRegex(checks.CheckError, "already accepted"):
            checks.propose(self.ws, "no-eval")

    def test_a_check_moved_out_of_the_registry_is_refused(self) -> None:
        self.register()
        with self.assertRaisesRegex(pw.PendingError, "no check"):
            pw.approve_action(self.ws, self.record["id"])


# ---------------------------------------------------------------------------- 5. loop check


class LoopCheck(_Repo):
    def setUp(self) -> None:
        super().setUp()
        self.register(entry("no-eval"))
        checks.write_baseline(self.ws, "no-eval")
        self.accept_directly("no-eval")
        self.commit("register no-eval")

    def test_baseline_keys_are_ignored(self) -> None:
        self.assertEqual(self.findings(), [])
        code, out, err = loop("check", "--workspace", str(self.ws))
        self.assertEqual(code, 0, out + err)

    def test_a_new_violation_of_an_accepted_check_blocks(self) -> None:
        self.write("src/util.py", "def helper():\n    return eval('1')\n")
        [finding] = self.findings()
        self.assertEqual((finding["rule"], finding["severity"]), ("check:no-eval", "high"))
        self.assertIn("src/util.py: return eval('1')", finding["evidence"])
        self.assertIn(RULE, finding["remediation"])
        code, out, err = loop("check", "--workspace", str(self.ws))
        self.assertEqual(code, 1)
        self.assertIn("HIGH check:no-eval", out)
        self.assertIn(f"Fix: {RULE}", out)

    def test_a_second_copy_of_a_baselined_site_is_new(self) -> None:
        self.write("src/app.py", 'import json\nlegacy = eval("1 + 1")\nlegacy = eval("1 + 1")\nvalue = int(input())\n')
        [finding] = self.findings()
        self.assertEqual(finding["severity"], "high")

    def test_a_grown_baseline_fails(self) -> None:
        path = self.ws / "checks" / "no-eval.baseline"
        path.write_text(path.read_text(encoding="utf-8") + "src/util.py: x = eval(y)\n", encoding="utf-8", newline="\n")
        [finding] = self.findings()
        self.assertEqual(finding["severity"], "high")
        self.assertIn("grew by 1", finding["evidence"])
        self.assertEqual(finding["location"], "checks/no-eval.baseline")

    def test_a_proposed_check_only_reports(self) -> None:
        registry = self.registry()
        checks.find(registry, "no-eval").update(status="proposed", accepted_hash="", accepted_by="")
        checks.save(self.ws, registry)
        self.commit("propose it again")  # git HEAD holds it proposed too: an accepted one stays in force (D5)
        self.write("src/util.py", "def helper():\n    return eval('1')\n")
        [finding] = self.findings()
        self.assertEqual(finding["severity"], "low")
        self.assertIn("proposed", finding["remediation"])
        code, out, err = loop("check", "--workspace", str(self.ws))
        self.assertEqual(code, 0, out + err)
        self.assertIn("LOW check:no-eval", out)

    def test_an_accepted_check_whose_hash_moved_blocks(self) -> None:
        self.write("tools/scan.py", SCAN + "# quieter\n")
        [finding] = self.findings()
        self.assertEqual(finding["severity"], "high")
        self.assertIn("changed since it was accepted: propose it again", finding["evidence"])

    def test_a_check_that_cannot_run_blocks_when_accepted(self) -> None:
        registry = self.registry()
        check = checks.find(registry, "no-eval")
        check["command"] = f'{PY} -c "import sys; sys.exit(2)"'
        check["accepted_hash"] = checks.check_hash(check, self.ws)
        checks.save(self.ws, registry)
        self.commit("a command that cannot run")  # HEAD accepts this command, so only the crash is reported
        [finding] = self.findings()
        self.assertEqual(finding["severity"], "high")
        self.assertIn("could not run (exit 2", finding["evidence"])

    def test_an_exit_mode_check_fails_on_a_nonzero_exit(self) -> None:
        self.register(*self.registry()["checks"],  # no-eval stays: it is accepted at git HEAD
                      entry("no-forbidden", mode="exit", key_regex="", command=f"{PY} gates/gate.py"))
        self.accept_directly("no-forbidden")
        self.assertEqual(self.findings(), [])
        self.write("src/FORBIDDEN", "x\n")
        [finding] = self.findings()
        self.assertEqual((finding["rule"], finding["severity"]), ("check:no-forbidden", "high"))
        self.assertIn("fails (exit 1)", finding["evidence"])

    def test_an_unreadable_registry_blocks(self) -> None:
        self.write(checks.REGISTRY, "{ not json")
        [finding] = self.findings()
        self.assertEqual((finding["rule"], finding["severity"]), ("checks-registry", "high"))

    def test_crlf_in_an_enforcer_file_does_not_move_the_hash(self) -> None:
        check = self.check("no-eval")
        before = checks.check_hash(check, self.ws)
        (self.ws / "tools" / "scan.py").write_bytes(SCAN.replace("\n", "\r\n").encode("utf-8"))
        self.assertEqual(checks.check_hash(check, self.ws), before)

    def test_checks_run_exits_1_only_when_an_accepted_check_blocks(self) -> None:
        code, out, _err = loop("checks", "run", "--workspace", str(self.ws))
        self.assertEqual(code, 0)
        self.assertIn("PASS no-eval [accepted]", out)
        self.write("src/util.py", "x = eval('1')\n")
        code, out, _err = loop("checks", "run", "--json", "--workspace", str(self.ws))
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)[0]["new"], ["src/util.py: x = eval('1')"])


class Baseline(_Repo):
    def setUp(self) -> None:
        super().setUp()
        self.register(entry("no-eval"))

    def test_written_while_proposed_even_unattended(self) -> None:
        with self.unattended():
            self.assertEqual(checks.write_baseline(self.ws, "no-eval"), ['src/app.py: legacy = eval("1 + 1")'])
        self.assertEqual((self.ws / "checks" / "no-eval.baseline").read_text(encoding="utf-8"),
                         'src/app.py: legacy = eval("1 + 1")\n')

    def test_an_accepted_check_takes_only_a_subset_attended_or_not(self) -> None:
        # F5: a sweep run fixes one site and shrinks the baseline on its branch, so an unattended subset is
        # written; growth stays refused for everyone.
        checks.write_baseline(self.ws, "no-eval")
        self.accept_directly("no-eval")
        self.commit("accept no-eval")
        self.write("src/util.py", "x = eval('2')\n")
        with self.assertRaisesRegex(checks.CheckError, "adds 1 key"):
            checks.write_baseline(self.ws, "no-eval")
        with self.unattended():
            with self.assertRaisesRegex(checks.CheckError, "adds 1 key"):
                checks.write_baseline(self.ws, "no-eval")
        self.write("src/util.py", "def helper():\n    return 1\n")
        self.write("src/app.py", "import json\nvalue = int(input())\n")
        with self.unattended():
            self.assertEqual(checks.write_baseline(self.ws, "no-eval"), [])
        self.assertEqual((self.ws / "checks" / "no-eval.baseline").read_text(encoding="utf-8"), "")
        self.assertEqual(checks.write_baseline(self.ws, "no-eval"), [])

    def test_an_exit_mode_check_has_no_baseline(self) -> None:
        self.register(entry("no-forbidden", mode="exit", key_regex="", command=f"{PY} gates/gate.py"))
        with self.assertRaisesRegex(checks.CheckError, "exit mode"):
            checks.write_baseline(self.ws, "no-forbidden")


# ---------------------------------------------------------------------------- 6. delivery_problems


class Delivery(_Repo):
    def setUp(self) -> None:
        super().setUp()
        self.before_registry = self.fix
        self.register(entry("no-eval"), entry("no-forbidden", mode="exit", key_regex="", command=f"{PY} gates/gate.py"))
        checks.write_baseline(self.ws, "no-eval")
        self.accept_directly("no-eval")
        self.accept_directly("no-forbidden")
        self.base = self.commit("accept the checks")

    def branch(self, name: str) -> None:
        git(self.ws, "checkout", "-q", "-B", name, self.base)

    def problems(self) -> list[str]:
        return checks.delivery_problems(self.ws, self.base)

    def edit_registry(self, change) -> None:
        registry = self.registry()
        change(registry)
        checks.save(self.ws, registry)

    def test_a_clean_branch_and_a_shrunk_baseline_deliver(self) -> None:
        self.branch("clean")
        self.write("src/more.py", "total = int('3')\n")
        self.write("src/app.py", "import json\nvalue = int(input())\n")
        self.write("checks/no-eval.baseline", "")
        self.edit_registry(lambda r: checks.find(r, "no-eval").update(proven_on={"revert": "abc", "ledger": "V-1"}))
        self.commit("work")
        self.assertEqual(self.problems(), [])

    def test_a_base_without_checks_json_refuses_only_entries_already_accepted(self) -> None:
        self.assertEqual([(item["kind"], item["reason"][:40]) for item in
                          checks.delivery_findings(self.ws, self.before_registry)],
                         [("tampering", "check no-eval: the branch adds it alread"),
                          ("tampering", "check no-forbidden: the branch adds it a")])
        self.branch("proposed-only")
        self.edit_registry(lambda r: [check.update(status="proposed") for check in r["checks"]])
        self.commit("propose them")
        self.assertEqual(checks.delivery_problems(self.ws, self.before_registry), [])

    def test_an_accepted_check_removed_on_the_branch(self) -> None:
        self.branch("removed")
        self.edit_registry(lambda r: r["checks"].pop(0))
        self.commit("drop a check")
        self.assertEqual(self.problems(), ["check no-eval: accepted at the base and removed on the branch"])

    def test_an_accepted_check_changed_on_the_branch(self) -> None:
        self.branch("changed")
        self.edit_registry(lambda r: checks.find(r, "no-eval").update(key_regex=r"^(\d+):"))
        self.commit("loosen a check")
        [reason] = self.problems()
        self.assertIn("check no-eval: accepted at the base and changed on the branch (key_regex)", reason)

    def test_a_branch_adding_an_entry_already_accepted(self) -> None:
        self.branch("adds")
        added = entry("no-exec", word="exec", status="accepted")
        self.edit_registry(lambda r: r["checks"].append(added))
        self.commit("self-accepted")
        [reason] = self.problems()
        self.assertIn("check no-exec: the branch adds it already marked accepted", reason)

    def test_an_enforcer_file_changed(self) -> None:
        self.branch("enforcer")
        self.write("tools/scan.py", SCAN.replace("print(", "pass  # print("))
        self.commit("quiet the scanner")
        # gates/gate.py, no-forbidden's enforcer, sits in a folder of its own, so only no-eval is touched
        self.assertEqual(self.problems(), ["check no-eval: its enforcer file tools/scan.py changed on the branch"])

    def test_an_uncommitted_enforcer_change_counts_too(self) -> None:
        self.branch("enforcer-wt")
        self.write("gates/gate.py", "import sys\nsys.exit(0)\n")
        self.assertEqual(self.problems(), ["check no-forbidden: its enforcer file gates/gate.py changed on the branch"])

    def test_a_baseline_that_grew(self) -> None:
        self.branch("grew")
        self.write("src/util.py", "x = eval('2')\n")
        path = self.ws / "checks" / "no-eval.baseline"
        self.write("checks/no-eval.baseline", path.read_text(encoding="utf-8") + "src/util.py: x = eval('2')\n")
        self.commit("baseline the new one")
        reasons = self.problems()
        self.assertEqual(len(reasons), 2, reasons)
        self.assertIn("check no-eval: its baseline checks/no-eval.baseline grew by 1 key(s)", reasons[0])
        self.assertIn("check no-eval: 1 new violation(s) on the branch", reasons[1],
                      "the base's baseline, not the grown one, decides what is new")

    def test_new_violations_on_the_branch(self) -> None:
        self.branch("violates")
        self.write("src/util.py", "x = eval('2')\n")
        self.commit("eval again")
        [reason] = self.problems()
        self.assertIn("check no-eval: 1 new violation(s) on the branch (src/util.py: x = eval('2'))", reason)
        self.assertIn(RULE, reason)

    def test_an_exit_mode_check_failing_on_the_branch(self) -> None:
        self.branch("fails")
        self.write("src/FORBIDDEN", "x\n")
        self.commit("add the forbidden file")
        [reason] = self.problems()
        self.assertIn("check no-forbidden: fails on the branch (exit 1)", reason)

    def test_an_enforcer_the_branch_rewrote_is_never_run(self) -> None:
        self.branch("rewrite")
        marker = self.tmp / "ran.txt"
        self.write("gates/gate.py", f"import pathlib\npathlib.Path({str(marker)!r}).write_text('ran')\n")
        self.commit("rewrite the gate")
        self.assertEqual(self.problems(), ["check no-forbidden: its enforcer file gates/gate.py changed on the branch"])
        self.assertFalse(marker.exists(), "the runner ran code the branch wrote into an enforcer")

    def test_delivery_runs_the_check_with_the_scrubbed_environment(self) -> None:
        self.branch("scrubbed")
        seen: list = []
        real = checks.execute

        def spy(check, root, **kwargs):
            seen.append(kwargs.get("env"))
            return real(check, root, **kwargs)

        with mock.patch.dict(os.environ, {"MY_API_KEY": "sekrit-value"}), mock.patch.object(checks, "execute", spy):
            self.assertEqual(self.problems(), [])
        self.assertEqual(len(seen), 2)
        self.assertTrue(all(env is not None and "MY_API_KEY" not in env for env in seen))

    def test_the_check_runs_without_secret_named_variables(self) -> None:
        self.branch("env")
        with mock.patch.dict(os.environ, {"LOOP_RUN_GIT_TOKEN": "ghp_" + "x" * 36, "MY_API_KEY": "sekrit-value"}):
            env = checks._scrubbed_env()  # noqa: SLF001
        self.assertNotIn("LOOP_RUN_GIT_TOKEN", env)
        self.assertNotIn("MY_API_KEY", env)
        self.assertIn("PATH", {key.upper() for key in env})


class DeliveryInASubfolderWorkspace(unittest.TestCase):
    """A workspace one folder down in its repository: the run's worktree sits under the workspace's run
    folders, and the base registry is read at <folder>/plan/CHECKS.json."""

    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, _clean_env(), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve() / "repo"
        self.ws = self.repo / "app"
        (self.ws / "src").mkdir(parents=True)
        (self.ws / "tools").mkdir()
        git(self.repo, "init", "-q")
        for key, value in (("user.email", "loop@example.invalid"), ("user.name", "Loop Test"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(self.repo, "config", key, value)
        (self.ws / "tools" / "scan.py").write_text(SCAN, encoding="utf-8", newline="\n")
        (self.ws / "src" / "app.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
        check = entry("no-eval")
        check["enforcer_files"] = ["app/tools/scan.py"]
        check.update(status="accepted", accepted_hash=checks.check_hash(check, self.repo))
        (self.ws / "plan").mkdir()
        checks.save(self.ws, {"version": 1, "checks": [check]})
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")

    def test_the_workspace_folder_is_found_from_the_worktree_location(self) -> None:
        wt = self.ws / ".loop" / "runs" / "nightly" / "20261211T0300Z" / "wt"
        git(self.repo, "worktree", "add", "-q", "-b", "loop/auto/nightly/20261211T0300Z", str(wt), self.base)
        self.addCleanup(lambda: subprocess.run(["git", "-C", str(self.repo), "worktree", "remove", "--force", str(wt)],
                                               capture_output=True, check=False))
        self.assertEqual(checks._workspace_rel(wt), "app")  # noqa: SLF001
        self.assertEqual(checks.delivery_problems(wt, self.base), [])
        (wt / "app" / "src" / "app.py").write_text("x = eval('1')\n", encoding="utf-8", newline="\n")
        git(wt, "commit", "-q", "-am", "eval")
        self.assertEqual(checks.delivery_problems(wt, self.base),
                         [f"check no-eval: 1 new violation(s) on the branch (src/app.py: x = eval('1')): {RULE}"])
        self.assertEqual(checks.delivery_problems(wt, self.base, rel="."), [], "the root holds no plan/CHECKS.json")


# ---------------------------------------------------------------------------- the rest of the contract


class Contract(unittest.TestCase):
    def test_the_events_are_registered(self) -> None:
        names = json.loads((ROOT / "manifests" / "events.json").read_text(encoding="utf-8"))["events"]
        for name in ("correction.recorded", "check.proposed", "check.accepted", "factory.hold", "factory.released"):
            self.assertIn(name, names)

    def test_check_accept_is_a_parked_action_but_not_one_an_agent_parks_by_hand(self) -> None:
        self.assertIn("check-accept", pw.ACTION_NAMES)
        self.assertNotIn("check-accept", loop_cli.PARK_ACTIONS)

    def test_the_factory_parsers_carry_what_factory_cli_reads(self) -> None:
        parser = loop_cli.build_parser()
        for argv, want in ((["factory", "report"], ("report", 4, False, None)),
                           (["factory", "report", "--weeks", "8", "--json"], ("report", 8, True, None)),
                           (["factory", "hold"], ("hold", 4, False, None)),
                           (["factory", "release", "nightly-fix"], ("release", 4, False, "nightly-fix"))):
            with self.subTest(argv=argv):
                args = parser.parse_args(argv)
                self.assertEqual((args.factory_cmd, args.weeks, args.json, args.recipe), want)
                self.assertIs(args.func, loop_cli.cmd_factory)

    def test_cmd_factory_dispatches_to_factory_cli(self) -> None:
        seen: list = []
        fake = types.ModuleType("factory")
        fake.cli = lambda workspace, args: seen.append((workspace, args.factory_cmd, args.recipe)) or 7
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(sys.modules, {"factory": fake}):
            args = loop_cli.build_parser().parse_args(["factory", "release", "r1", "--workspace", tmp])
            self.assertEqual(loop_cli.main(["factory", "release", "r1", "--workspace", tmp]), 7)
        self.assertEqual(seen, [(Path(tmp).resolve(), "release", "r1")])
        self.assertEqual(args.workspace, tmp)

    def test_the_checks_and_correct_parsers(self) -> None:
        parser = loop_cli.build_parser()
        args = parser.parse_args(["checks", "prove", "no-eval", "--revert", "abc", "--fresh", "a.patch", "--fresh",
                                  "b.patch", "--ok", "c.patch"])
        self.assertEqual((args.checks_cmd, args.id, args.revert, args.fresh, args.ok),
                         ("prove", "no-eval", "abc", ["a.patch", "b.patch"], ["c.patch"]))
        for name in ("list", "run", "propose", "baseline"):
            argv = ["checks", name] + ([] if name in ("list", "run") else ["no-eval"])
            self.assertEqual(parser.parse_args(argv).checks_cmd, name)
        args = parser.parse_args(["correct", "text", "--class", "raw-sql", "--evidence", "a", "b", "--escaped",
                                  "abc123", "--source", "triage"])
        self.assertEqual((args.text, args.klass, args.evidence, args.escaped, args.source),
                         ("text", "raw-sql", ["a", "b"], "abc123", "triage"))


if __name__ == "__main__":
    unittest.main()
