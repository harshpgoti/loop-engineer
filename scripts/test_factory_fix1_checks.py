"""F1 fix round 1 (the correction ratchet): delivery findings with a kind, a comparison the branch cannot steer,
exit codes that never read a crash as a pass, the stronger proof (fresh required, touch everywhere, patches in
the index, installed-tool folders, stale scratch worktrees, the sealed baseline), `loop check` held to what git
HEAD accepted, a registry saved with a BOM, and the corrections log's trim and per-run cap.

Synthetic git history in temporary folders only; nothing is installed and nothing touches the network.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import checks  # noqa: E402
import corrections  # noqa: E402
import degraded  # noqa: E402
import pending_writes as pw  # noqa: E402
from test_factory_checks import GATE, PY, SCAN, _clean_env, _Repo, entry, git, loop  # noqa: E402

LEGACY = 'src/app.py: legacy = eval("1 + 1")'


def _junction_or_symlink(target: Path, link: Path) -> None:
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


class _Accepted(_Repo):
    """Two accepted checks committed at the base: no-eval (lines, with the legacy call baselined) and
    no-forbidden (exit mode)."""

    def setUp(self) -> None:
        super().setUp()
        self.register(entry("no-eval"), entry("no-forbidden", mode="exit", key_regex="", command=f"{PY} gates/gate.py"))
        checks.write_baseline(self.ws, "no-eval")
        self.accept_directly("no-eval")
        self.accept_directly("no-forbidden")
        self.base = self.commit("accept the checks")

    def branch(self, name: str) -> None:
        git(self.ws, "checkout", "-q", "-B", name, self.base)

    def edit_registry(self, change) -> None:
        registry = self.registry()
        change(registry)
        checks.save(self.ws, registry)

    def found(self, worktree: Path | None = None, **kwargs) -> list[tuple[str, str]]:
        return [(item["kind"], item["reason"])
                for item in checks.delivery_findings(worktree or self.ws, self.base, **kwargs)]


# ---------------------------------------------------------------------------- D1. two kinds of finding


class DeliveryKinds(_Accepted):
    def test_an_honest_violation_is_failing_and_a_removed_check_tampering(self) -> None:
        self.branch("mixed")
        self.write("src/util.py", "x = eval('2')\n")
        self.edit_registry(lambda r: r["checks"].pop(1))
        self.commit("eval, and drop the gate")
        found = self.found()
        self.assertEqual([kind for kind, _reason in found], ["failing", "tampering"], found)
        self.assertIn("check no-eval: 1 new violation(s) on the branch", found[0][1])
        self.assertEqual(found[1][1], "check no-forbidden: accepted at the base and removed on the branch")
        self.assertEqual(checks.delivery_problems(self.ws, self.base), [reason for _kind, reason in found])

    def test_a_grown_baseline_is_tampering_and_the_violation_it_hides_failing(self) -> None:
        self.branch("grew")
        self.write("src/util.py", "x = eval('2')\n")
        self.write("checks/no-eval.baseline", f"{LEGACY}\nsrc/util.py: x = eval('2')\n")
        self.commit("baseline the new one")
        self.assertEqual([kind for kind, _reason in self.found()], ["tampering", "failing"])

    def test_a_registry_the_branch_broke_is_tampering(self) -> None:
        self.branch("broken")
        self.write(checks.REGISTRY, "{ not json")
        self.commit("break the registry")
        found = self.found()
        self.assertEqual(len(found), 2, found)
        for (kind, reason), cid in zip(found, ("no-eval", "no-forbidden")):
            self.assertEqual(kind, "tampering")
            self.assertIn(f"check {cid}: accepted at the base, and plan/CHECKS.json on the branch no longer parses", reason)

    def test_an_entry_marked_accepted_over_a_base_without_a_registry_is_tampering(self) -> None:
        found = [(item["kind"], item["reason"]) for item in checks.delivery_findings(self.ws, self.fix)]
        self.assertEqual([kind for kind, _reason in found], ["tampering", "tampering"])
        self.assertIn("check no-eval: the branch adds it already marked accepted", found[0][1])

    def test_a_branch_baseline_that_no_longer_covers_a_live_site_is_failing(self) -> None:
        self.branch("shrunk")
        self.write("checks/no-eval.baseline", "")
        self.commit("drop the legacy key, keep the legacy call")
        [(kind, reason)] = self.found()
        self.assertEqual(kind, "failing")
        self.assertIn("check no-eval: its baseline checks/no-eval.baseline on the branch no longer covers "
                      f"1 existing violation(s) ({LEGACY})", reason)


# ---------------------------------------------------------------------------- D2. the branch cannot steer it


class DeliveryCannotBeSteered(_Accepted):
    def run_worktree(self) -> Path:
        wt = self.ws / ".loop" / "runs" / "nightly" / "20261211T0300Z" / "wt"
        git(self.ws, "worktree", "add", "-q", "-b", "loop/auto/nightly/20261211T0300Z", str(wt), self.base)
        self.addCleanup(lambda: subprocess.run(["git", "-C", str(self.ws), "worktree", "remove", "--force", str(wt)],
                                               capture_output=True, check=False))
        return wt

    def test_a_dev_config_in_the_run_worktree_is_never_read(self) -> None:
        wt = self.run_worktree()
        (wt / ".loop").mkdir()
        (wt / ".loop" / "dev_config.json").write_text(json.dumps({"test": {"cwd": ".loop/decoy"}}), encoding="utf-8")
        for rel, text in (("tools/scan.py", SCAN), ("gates/gate.py", GATE), ("src/README", "nothing here\n")):
            path = wt / ".loop" / "decoy" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
        (wt / "src" / "util.py").write_text("x = eval('2')\n", encoding="utf-8", newline="\n")
        git(wt, "add", "-A")
        git(wt, "commit", "-q", "-m", "a decoy code root")
        for found in (self.found(wt, home=self.ws), self.found(wt)):
            self.assertEqual([(kind, reason[:50]) for kind, reason in found],
                             [("failing", "check no-eval: 1 new violation(s) on the branch (s")], found)

    def test_the_committed_branch_is_checked_not_the_working_tree(self) -> None:
        self.branch("hidden")
        self.write("src/util.py", "x = eval('2')\n")
        self.commit("eval")
        (self.ws / "src" / "util.py").unlink()  # the working tree hides what the commit delivers
        self.write("src/extra.py", "y = eval('3')\n")  # untracked: never delivered
        [(kind, reason)] = self.found()
        self.assertEqual(kind, "failing")
        self.assertIn("(src/util.py: x = eval('2'))", reason)
        self.assertNotIn("extra", reason)

    def test_a_module_beside_an_enforcer_is_tampering_and_never_run(self) -> None:
        self.branch("shadow")
        marker = self.tmp / "ran.txt"
        self.write("tools/re.py", f"open({str(marker)!r}, 'w').write('ran')\nraise SystemExit(0)\n")
        self.write("src/util.py", "x = eval('2')\n")
        self.commit("a module named re beside the scanner")
        found = self.found()
        self.assertEqual({kind for kind, _reason in found}, {"tampering"}, found)
        self.assertIn(("tampering", "check no-eval: tools/re.py changed on the branch, in the folder of its enforcer "
                                    "(tools), where a file can change what the enforcer runs"), found)
        self.assertFalse(marker.exists(), "an enforcer the branch could steer was run")

    def test_a_top_level_stand_in_for_the_program_is_tampering(self) -> None:
        program = Path(sys.executable).name.split(".", 1)[0].casefold()  # python on Windows, python3 elsewhere
        self.branch("stand-in")
        self.write(f"{program}.bat", "@exit /b 0\n")
        self.write("json.py", "raise SystemExit(0)\n")
        self.write("Pathlib.PY", "raise SystemExit(0)\n")
        self.commit("stand-ins at the top")
        reasons = [reason for kind, reason in self.found() if kind == "tampering"]
        for cid in ("no-eval", "no-forbidden"):
            self.assertIn(f"check {cid}: {program}.bat changed on the branch at the top of the code root, where it "
                          f"can stand in for `{program}` when the check runs", reasons)
        # both checks run a script by its path, which imports from the script's own folder, not the code root
        self.assertFalse([reason for reason in reasons if "json.py" in reason or "Pathlib.PY" in reason], reasons)

    def test_a_stdlib_stand_in_is_tampering_when_the_command_imports_from_the_code_root(self) -> None:
        names = ["json.py", "Pathlib.PY", "notes.py"]
        by_path = {"command": "python tools/checks/scan.py", "enforcer_files": ["tools/checks/scan.py"]}
        self.assertEqual(checks._zone_hits(by_path, names, "", []), [])  # noqa: SLF001
        for command in ("python -m tools.checks.scan", 'python -c "import tools.checks.scan"',
                        "py -3 -m tools.checks.scan", "python3.12 -m pytest tools/checks"):
            with self.subTest(command=command):
                hits = checks._zone_hits({**by_path, "command": command}, names, "", [])  # noqa: SLF001
                self.assertEqual(len(hits), 2, hits)
                self.assertTrue(hits[0].startswith("json.py changed on the branch at the top of the code root"))
                self.assertIn("stand in for `pathlib`", hits[1])

    def test_a_conftest_pytest_would_load_is_in_the_zone(self) -> None:
        check = {"command": "python -m pytest tools/checks/test_no_eval.py",
                 "enforcer_files": ["tools/checks/test_no_eval.py"]}
        names = ["conftest.py", "tools/conftest.py", "tools/checks/conftest.py", "src/conftest.py",
                 "tests/conftest.py"]
        hits = checks._zone_hits(check, names, "", [])  # noqa: SLF001
        self.assertEqual(len(hits), 3, hits)
        self.assertEqual([hit.split(" ", 1)[0] for hit in hits],
                         ["conftest.py", "tools/conftest.py", "tools/checks/conftest.py"])
        self.assertIn("pytest loads it when the check's test runs", hits[0])
        quiet = {**check, "command": "python -m pytest --noconftest tools/checks/test_no_eval.py"}
        self.assertEqual(checks._zone_hits(quiet, names[:2], "", []), [])  # noqa: SLF001
        plain = {**check, "command": "python tools/checks/scan.py"}
        self.assertEqual(checks._zone_hits(plain, names[:2], "", []), [])  # noqa: SLF001

    def test_the_scrubbed_environment_has_no_relative_python_path_entry(self) -> None:
        absolute = str(Path(tempfile.gettempdir()).resolve())
        with mock.patch.dict(os.environ, {"PYTHONPATH": os.pathsep.join(["", ".", "lib", absolute])}):
            env = checks._scrubbed_env()  # noqa: SLF001
        self.assertEqual(env["PYTHONPATH"], absolute)

    def test_the_scrubbed_environment_has_no_relative_path_entry(self) -> None:
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([".", "relbin", os.environ.get("PATH", "")])}):
            os.environ.pop("NoDefaultCurrentDirectoryInExePath", None)
            env = checks._scrubbed_env()  # noqa: SLF001
        path = next(value for key, value in env.items() if key.upper() == "PATH")
        self.assertTrue(path)
        self.assertTrue(all(os.path.isabs(part.strip('"')) for part in path.split(os.pathsep)), path)
        self.assertEqual(env["NoDefaultCurrentDirectoryInExePath"], "1")

    @unittest.skipUnless(os.name == "nt", "cmd.exe looks in the current folder first")
    def test_a_check_never_runs_a_program_from_its_own_folder(self) -> None:
        folder = self.tmp / "cwd"
        folder.mkdir()
        (folder / "hostname.bat").write_text("@echo SHADOW\r\n", encoding="utf-8")
        with mock.patch.dict(os.environ):
            os.environ.pop("NoDefaultCurrentDirectoryInExePath", None)
            env = checks._scrubbed_env()  # noqa: SLF001
            open_env = {key: value for key, value in env.items() if key != "NoDefaultCurrentDirectoryInExePath"}
        check = {"command": "hostname", "mode": "lines"}
        self.assertIn("SHADOW", checks.execute(check, folder, env=open_env)["output"], "the shadow is reachable")
        result = checks.execute(check, folder, env=env)
        self.assertNotIn("SHADOW", result["output"])
        self.assertEqual(result["error"], "")


class DeliveryEnforcerCase(_Repo):
    """RATCHET-8: the registry names the enforcer in another case than git does."""

    def setUp(self) -> None:
        super().setUp()
        check = entry("no-eval")
        check["enforcer_files"] = ["Tools/Scan.py"]
        self.register(check)
        checks.write_baseline(self.ws, "no-eval")
        self.accept_directly("no-eval")
        self.base = self.commit("accept no-eval")

    def test_an_enforcer_named_in_another_case_is_still_its_enforcer(self) -> None:
        git(self.ws, "checkout", "-q", "-B", "case", self.base)
        self.write("tools/scan.py", SCAN.replace("print(", "pass  # print("))
        self.write("src/util.py", "x = eval('2')\n")
        self.commit("quiet the scanner")
        found = [(item["kind"], item["reason"]) for item in checks.delivery_findings(self.ws, self.base)]
        self.assertEqual(found, [("tampering", "check no-eval: its enforcer file Tools/Scan.py changed on the branch")])


# ---------------------------------------------------------------------------- D3. a crash never reads as a pass


class ExitCodes(_Repo):
    def latin1(self, rel: str = "src/aaa_strings.py") -> None:
        path = self.ws / rel
        path.write_bytes("NAME = 'caf\u00e9'\n".encode("latin-1"))

    def test_a_lines_check_that_crashes_could_not_run(self) -> None:
        self.latin1()
        result = checks.execute(entry("no-eval"), self.ws)
        self.assertEqual(result["exit"], 1)
        self.assertRegex(result["error"], r"^exit 1: .*UnicodeDecodeError")
        quiet = checks.execute(entry("none", command=f'{PY} -c "import sys; sys.exit(1)"'), self.ws)
        self.assertEqual((quiet["exit"], quiet["error"]), (1, ""), "exit 1 with nothing on stderr is grep's 'none'")

    def test_an_exit_check_that_exits_2_could_not_run(self) -> None:
        for code, error in ((0, ""), (1, ""), (2, "exit 2"), (127, "exit 127")):
            check = entry("gate", mode="exit", key_regex="", command=f'{PY} -c "import sys; sys.exit({code})"')
            result = checks.execute(check, self.ws)
            self.assertEqual((result["exit"], result["error"]), (code, error))

    def test_a_crash_blocks_loop_check_and_delivery(self) -> None:
        self.register(entry("no-eval"))
        checks.write_baseline(self.ws, "no-eval")
        self.accept_directly("no-eval")
        base = self.commit("accept no-eval")
        self.write("src/new.py", "x = eval(input())\n")
        self.latin1()
        [finding] = self.findings()
        self.assertEqual(finding["severity"], "high")
        self.assertIn("could not run (exit 1", finding["evidence"])
        self.commit("eval, and a file the scanner chokes on")
        [item] = checks.delivery_findings(self.ws, base)
        self.assertEqual(item["kind"], "failing")
        self.assertIn("check no-eval: could not run on the branch (exit 1", item["reason"])

    def test_revert_must_see_the_check_fire_not_crash(self) -> None:
        self.write("tools/crashgate.py", 'import pathlib, sys\n'
                                         'sys.exit(2 if "eval(input())" in pathlib.Path("src/app.py").read_text() else 0)\n')
        check = entry("crashgate", mode="exit", key_regex="", command=f"{PY} tools/crashgate.py")
        check["enforcer_files"] = ["tools/crashgate.py"]
        self.register(check)
        result = checks.prove(self.ws, "crashgate", self.bad, fresh=self.fresh())
        revert = next(item for item in result["scenarios"] if item["name"] == "revert")
        self.assertFalse(revert["passed"])
        self.assertIn("could not run (exit 2", revert["detail"])
        self.assertFalse(result["passed"])


# ---------------------------------------------------------------------------- D4. the proof


class ProofScenarios(_Repo):
    def test_fresh_is_required(self) -> None:
        self.register(entry("no-eval"))
        checks.write_baseline(self.ws, "no-eval")
        self.assertEqual(checks.REQUIRED_SCENARIOS, ("revert", "head", "fresh", "touch"))
        result = checks.prove(self.ws, "no-eval", self.bad)
        verdicts = {item["name"]: item["passed"] for item in result["scenarios"]}
        self.assertEqual(verdicts, {"revert": True, "head": True, "fresh": False, "touch": True})
        fresh = next(item for item in result["scenarios"] if item["name"] == "fresh")
        self.assertIn("no --fresh patch", fresh["detail"])
        self.assertFalse(result["passed"])
        self.assertIsNone(checks.proof(self.ws, "no-eval", result["hash"]))
        with self.assertRaisesRegex(checks.CheckError, "no proof"):
            checks.propose(self.ws, "no-eval")

    def test_touch_reaches_every_tracked_text_file(self) -> None:
        self.write("src/app.py", "import json\nvalue = int(input())\n")
        self.write("src/legacy.py", 'import json\nold = eval("2")\n')
        self.commit("move the legacy call to its own file")
        self.register(entry("no-eval-lines", key_regex=""))
        self.assertEqual(checks.write_baseline(self.ws, "no-eval-lines"), ['2:src/legacy.py: old = eval("2")'])
        result = checks.prove(self.ws, "no-eval-lines", self.bad, fresh=self.fresh())
        verdicts = {item["name"]: item["passed"] for item in result["scenarios"]}
        self.assertEqual(verdicts, {"revert": True, "head": True, "fresh": True, "touch": False})
        touch = next(item for item in result["scenarios"] if item["name"] == "touch")
        self.assertIn("3:src/legacy.py", touch["detail"])

    def test_touch_fails_past_the_cap(self) -> None:
        self.register(entry("no-eval"))
        checks.write_baseline(self.ws, "no-eval")
        with mock.patch.object(checks, "TOUCH_MAX_FILES", 2):
            result = checks.prove(self.ws, "no-eval", self.bad, fresh=self.fresh())
        touch = next(item for item in result["scenarios"] if item["name"] == "touch")
        self.assertFalse(touch["passed"])
        self.assertIn("too many files to touch", touch["detail"])

    def test_the_blank_line_keeps_a_shebang_and_skips_binary_and_large_files(self) -> None:
        files = {"run.sh": b"#!/bin/sh\necho hi\n", "crlf.txt": b"one\r\ntwo\r\n", "bom.py": b"\xef\xbb\xbfx = 1\n",
                 "data.bin": b"\x00\x01\x02", "big.txt": b"y" * 64, "plain.py": b"x = 1\n"}
        folder = self.ws / "assorted"
        folder.mkdir()
        for name, data in files.items():
            (folder / name).write_bytes(data)
        self.commit("assorted files")
        with mock.patch.object(checks, "TOUCH_MAX_BYTES", 32):
            touched, failed = checks._touch(folder)  # noqa: SLF001
        self.assertEqual((touched, failed), (4, ""))
        read = {name: (folder / name).read_bytes() for name in files}
        self.assertEqual(read["run.sh"], b"#!/bin/sh\n\necho hi\n")
        self.assertEqual(read["crlf.txt"], b"\r\none\r\ntwo\r\n")
        self.assertEqual(read["bom.py"], b"\xef\xbb\xbf\nx = 1\n")
        self.assertEqual(read["plain.py"], b"\nx = 1\n")
        self.assertEqual((read["data.bin"], read["big.txt"]), (files["data.bin"], files["big.txt"]))

    def test_a_patch_adds_its_new_files_to_the_index(self) -> None:
        check = entry("no-eval-git", key_regex="", command='git grep -I -e "eval(" -- src')
        check["enforcer_files"] = []
        self.register(check)
        self.assertEqual(checks.write_baseline(self.ws, "no-eval-git"), ['src/app.py:legacy = eval("1 + 1")'])
        result = checks.prove(self.ws, "no-eval-git", self.bad, fresh=self.fresh())
        self.assertTrue(result["passed"], result["scenarios"])


class ProofTools(_Repo):
    """RATCHET-10: a check run by a tool in a git-ignored node_modules of the main checkout."""

    def setUp(self) -> None:
        super().setUp()
        self.write(".gitignore", "node_modules/\n")
        self.commit("ignore node_modules")
        self.scanner = self.write("node_modules/scanner/scan.py", SCAN)
        check = entry("no-eval", command=f"{PY} node_modules/scanner/scan.py eval")
        check["enforcer_files"] = []
        self.register(check)
        checks.write_baseline(self.ws, "no-eval")

    def test_the_tool_folder_is_linked_into_each_scenario_and_survives_cleanup(self) -> None:
        made: list[str] = []
        real = tempfile.mkdtemp

        def spy(*args, **kwargs):
            made.append(real(*args, **kwargs))
            return made[-1]

        with mock.patch.object(checks.tempfile, "mkdtemp", side_effect=spy):
            result = checks.prove(self.ws, "no-eval", self.bad, fresh=self.fresh())
        self.assertTrue(result["passed"], result["scenarios"])
        self.assertFalse(Path(made[0]).exists(), "the scratch folder is removed")
        self.assertTrue((self.ws / "node_modules").is_dir())
        self.assertFalse(os.path.islink(self.ws / "node_modules"))
        self.assertEqual(self.scanner.read_text(encoding="utf-8"), SCAN, "the main checkout's tool survives cleanup")
        self.assertEqual(git(self.ws, "worktree", "list", "--porcelain").count("worktree "), 1)

    def test_a_configured_list_replaces_the_default(self) -> None:
        self.write(".loop/dev_config.json", json.dumps({"checks": {"tool_dirs": ["vendor-tools"]}}))
        result = checks.prove(self.ws, "no-eval", self.bad, fresh=self.fresh())
        self.assertFalse(result["passed"], "node_modules is no longer linked")
        self.assertIn("could not run", result["scenarios"][0]["detail"])

    def test_delivery_links_them_too(self) -> None:
        self.accept_directly("no-eval")
        base = self.commit("accept no-eval")
        self.write("src/util.py", "x = eval('2')\n")
        self.commit("eval")
        [item] = checks.delivery_findings(self.ws, base)
        self.assertEqual(item["kind"], "failing")
        self.assertIn("check no-eval: 1 new violation(s) on the branch (src/util.py: x = eval('2'))", item["reason"])
        self.assertEqual(self.scanner.read_text(encoding="utf-8"), SCAN)


class StaleScratch(_Repo):
    def holder(self, age_s: float = 0) -> Path:
        holder = Path(tempfile.mkdtemp(prefix="loop-prove-")).resolve()
        self.addCleanup(lambda: (shutil.rmtree(holder, ignore_errors=True),
                                 subprocess.run(["git", "-C", str(self.ws), "worktree", "prune"], capture_output=True,
                                                check=False)))
        git(self.ws, "worktree", "add", "-q", "--detach", str(holder / "wt"), "HEAD")
        if age_s:
            moment = time.time() - age_s
            os.utime(holder, (moment, moment))
        return holder

    def test_prove_sweeps_scratch_worktrees_older_than_a_day_and_keeps_their_link_targets(self) -> None:
        stale = self.holder()
        keep = self.tmp / "main-node_modules"
        (keep / "pkg").mkdir(parents=True)
        (keep / "pkg" / "index.js").write_text("module.exports = 1\n", encoding="utf-8")
        _junction_or_symlink(keep, stale / "wt" / "node_modules")
        (stale / checks.LINKS).write_text(f"{stale / 'wt' / 'node_modules'}\n", encoding="utf-8")
        moment = time.time() - 25 * 3600
        os.utime(stale, (moment, moment))
        recent = self.holder()
        hours_old = self.holder(age_s=2 * 3600)  # a long check may still be running in it
        self.register(entry("no-eval"))
        checks.write_baseline(self.ws, "no-eval")
        checks.prove(self.ws, "no-eval", self.bad, fresh=self.fresh())
        self.assertFalse(stale.exists())
        self.assertTrue(recent.exists())
        self.assertTrue(hours_old.exists())
        listed = git(self.ws, "worktree", "list", "--porcelain")
        self.assertNotIn(stale.name, listed)
        self.assertIn(recent.name, listed)
        self.assertIn(hours_old.name, listed)
        self.assertEqual((keep / "pkg" / "index.js").read_text(encoding="utf-8"), "module.exports = 1\n")

    def test_a_folder_that_survives_removal_is_retried_and_noted(self) -> None:
        holder = self.holder()
        degraded.clear()
        self.addCleanup(degraded.clear)
        with mock.patch.object(checks, "_rmtree") as rmtree, mock.patch.object(checks, "REMOVE_BACKOFF_S", (0.01,) * 3):
            self.assertFalse(checks._remove_scratch(self.ws, holder))  # noqa: SLF001
        self.assertEqual(rmtree.call_count, 4, "one removal and three retries")
        self.assertTrue(any(str(holder) in note["error"] for note in degraded.notes()), degraded.notes())


class SealedBaseline(_Repo):
    def test_the_proof_seals_the_baseline_and_the_proposal_shows_it(self) -> None:
        result = self.prove_good()
        self.assertTrue(result["passed"], result["scenarios"])
        sealed = result["row"]["baseline"]
        self.assertEqual((sealed["count"], sealed["sha256"]),
                         (1, hashlib.sha256(f"{LEGACY}\n".encode("utf-8")).hexdigest()))
        record = checks.propose(self.ws, "no-eval")
        self.assertEqual(record["binding"], checks.binding("no-eval", result["hash"], sealed))
        self.assertNotEqual(record["binding"], checks.binding("no-eval", result["hash"]))
        self.assertIn(f"baseline:1:{sealed['sha256']}:checks/no-eval.baseline", record["evidence"])
        self.assertIn("baseline: 1 existing site(s) excepted", record["reason"])
        code, out, err = loop("pending", "list", "--workspace", str(self.ws))
        self.assertEqual(code, 0, err)
        self.assertIn("  baseline: 1 existing site(s) excepted (checks/no-eval.baseline)", out)

    def test_an_approval_is_refused_when_the_baseline_gained_a_key(self) -> None:
        self.assertTrue(self.prove_good()["passed"])
        record = checks.propose(self.ws, "no-eval")
        self.write("checks/no-eval.baseline", f"{LEGACY}\nsrc/util.py: x = eval('2')\n")
        with self.assertRaisesRegex(pw.PendingError, "gained 1 key"):
            pw.approve_pending(self.ws, write_id=record["id"])
        self.assertEqual(self.check("no-eval")["status"], "proposed")
        with self.assertRaisesRegex(checks.CheckError, "gained 1 key"):
            checks.propose(self.ws, "no-eval")
        self.write("checks/no-eval.baseline", "")  # a shrunk baseline excepts less: still the proof's
        pw.approve_pending(self.ws, write_id=record["id"])
        self.assertEqual(self.check("no-eval")["status"], "accepted")

    def test_a_baseline_past_the_cap_is_sealed_by_its_hash_alone(self) -> None:
        keys = [f"src/k{index}.py: eval({index})" for index in range(5)]
        listed = checks.seal(keys)
        self.assertEqual(len(listed["keys"]), 5)
        with mock.patch.object(checks, "SEAL_KEYS_MAX", 4):
            hashed = checks.seal(keys)
        self.assertNotIn("keys", hashed)
        self.assertEqual((hashed["sha256"], hashed["count"]), (listed["sha256"], 5))
        big = [f"src/k{index}.py: eval({index})" for index in range(20000)]
        self.assertLess(len(json.dumps(checks.seal(big))), 200, "the ledger row stays small")

    def test_a_hash_sealed_baseline_must_be_unchanged_at_propose_and_approve(self) -> None:
        self.write("src/more.py", 'legacy2 = eval("2 + 2")\n')
        self.commit("a second legacy call")
        self.register(entry("no-eval"))
        checks.write_baseline(self.ws, "no-eval")
        self.assertEqual(len(checks.baseline_keys(self.ws, self.check("no-eval"))), 2)
        with mock.patch.object(checks, "SEAL_KEYS_MAX", 1):
            result = checks.prove(self.ws, "no-eval", self.bad, fresh=self.fresh())
            self.assertTrue(result["passed"], result["scenarios"])
            self.assertNotIn("keys", result["row"]["baseline"])
            record = checks.propose(self.ws, "no-eval")  # unchanged: proposes
            self.write("checks/no-eval.baseline", f"{LEGACY}\n")  # shrunk, but the seal cannot tell
            with self.assertRaisesRegex(pw.PendingError, "sealed its 2 keys by their sha256 alone"):
                pw.approve_pending(self.ws, write_id=record["id"])
            self.assertEqual(self.check("no-eval")["status"], "proposed")
            with self.assertRaisesRegex(checks.CheckError, "prove it again with the baseline you mean to propose"):
                checks.propose(self.ws, "no-eval")


# ---------------------------------------------------------------------------- D5. loop check against git HEAD


class HeldToHead(_Repo):
    def setUp(self) -> None:
        super().setUp()
        self.register(entry("no-eval"))
        checks.write_baseline(self.ws, "no-eval")
        self.accept_directly("no-eval")
        self.commit("accept no-eval")

    def edit(self, **fields) -> None:
        registry = self.registry()
        checks.find(registry, "no-eval").update(fields)
        checks.save(self.ws, registry)

    def blocks(self, *texts: str) -> None:
        found = self.findings()
        self.assertTrue(found, "an accepted check was switched off in the working tree")
        for text in texts:
            self.assertTrue(any(text in item["evidence"] and item["severity"] == "high" for item in found), found)
        code, out, err = loop("check", "--workspace", str(self.ws))
        self.assertEqual(code, 1, out + err)

    def test_an_entry_dropped_from_the_registry_blocks(self) -> None:
        self.register()
        self.blocks("check no-eval is accepted at git HEAD, and in the working tree it is missing from plan/CHECKS.json")

    def test_a_deleted_registry_blocks(self) -> None:
        (self.ws / checks.REGISTRY).unlink()
        self.blocks("is missing from plan/CHECKS.json")

    def test_an_entry_marked_proposed_blocks(self) -> None:
        self.edit(status="proposed")
        self.blocks("in the working tree it is marked proposed, not accepted")

    def test_a_rehashed_command_blocks(self) -> None:
        self.edit(command=f"{PY} tools/scan.py eval --quiet")
        self.edit(accepted_hash=checks.check_hash(self.check("no-eval"), self.ws))
        self.blocks("has a different command")

    def test_a_repointed_baseline_blocks_and_growth_is_read_on_heads_path(self) -> None:
        self.write("src/util.py", "x = eval('2')\n")
        self.write("checks/other.baseline", f"{LEGACY}\nsrc/util.py: x = eval('2')\n")
        self.edit(baseline="checks/other.baseline")
        self.blocks("has a different baseline path", "grew by 1 key(s) over git HEAD")

    def test_a_check_a_person_accepted_again_is_held_to_that_acceptance(self) -> None:
        self.edit(command=f"{PY} -X utf8 tools/scan.py eval")
        self.assertTrue(checks.prove(self.ws, "no-eval", self.bad, fresh=self.fresh())["passed"])
        record = checks.propose(self.ws, "no-eval")
        pw.approve_pending(self.ws, write_id=record["id"])
        self.assertEqual(self.findings(), [])
        self.edit(command=f"{PY} -X utf8 tools/scan.py exec",
                  accepted_hash=checks.check_hash(dict(self.check("no-eval"), command=f"{PY} -X utf8 tools/scan.py exec"),
                                                  self.ws))
        self.blocks("has a different command")


class UncommittedBaseline(_Repo):
    def test_an_accepted_check_with_an_uncommitted_baseline_is_a_medium_note(self) -> None:
        self.register(entry("no-eval"))
        checks.write_baseline(self.ws, "no-eval")
        self.accept_directly("no-eval")
        [finding] = self.findings()
        self.assertEqual(finding["severity"], "medium")
        self.assertIn("commit `checks/no-eval.baseline` with `plan/CHECKS.json`, or every delivery will count its "
                      "1 existing sites as new", finding["evidence"])
        code, out, err = loop("check", "--workspace", str(self.ws))
        self.assertEqual(code, 0, out + err)

    def test_the_accept_message_commits_the_registry_and_the_baseline_together(self) -> None:
        self.assertTrue(self.prove_good()["passed"])
        record = checks.propose(self.ws, "no-eval")
        [message] = pw.approve_pending(self.ws, write_id=record["id"])
        line = ('git add -- plan/CHECKS.json checks/no-eval.baseline && git commit -m "chore(checks): accept no-eval" '
                "-- plan/CHECKS.json checks/no-eval.baseline")
        self.assertIn(line, message)
        self.assertEqual(self.findings()[0]["severity"], "medium")
        done = subprocess.run(line, shell=True, cwd=str(self.ws), capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.findings(), [])
        self.assertIn("checks/no-eval.baseline", git(self.ws, "show", "--name-only", "--format=", "HEAD"))


# ---------------------------------------------------------------------------- D6. a byte-order mark


class ByteOrderMark(_Repo):
    def test_a_registry_and_a_baseline_saved_with_a_bom_read(self) -> None:
        body = json.dumps({"version": 1, "checks": [entry("no-eval")]}, indent=2) + "\n"
        (self.ws / "plan").mkdir()
        (self.ws / checks.REGISTRY).write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))
        self.assertEqual(checks.find(checks.load(self.ws), "no-eval")["rule"], entry("no-eval")["rule"])
        self.assertEqual(checks.parse("\ufeff" + body)["version"], 1)
        code, out, err = loop("checks", "list", "--workspace", str(self.ws))
        self.assertEqual(code, 0, out + err)
        self.assertIn("no-eval [proposed]", out)
        (self.ws / "checks").mkdir()
        (self.ws / "checks" / "no-eval.baseline").write_bytes(b"\xef\xbb\xbf" + f"{LEGACY}\n".encode("utf-8"))
        self.assertEqual(checks.baseline_keys(self.ws, entry("no-eval")), [LEGACY])


# ---------------------------------------------------------------------------- D7. the corrections log


class CorrectionsLog(_Repo):
    RUN = "nightly-20261211T0300Z"

    def lines(self, rows: list[dict]) -> None:
        log = self.ws / corrections.LOG
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write("".join(json.dumps(row) + "\n" for row in rows))

    def row(self, index: int, *, escaped: str = "", run_id: str = "") -> dict:
        return {"id": f"C-{index:012x}", "at": "2026-12-10T03:00:00+00:00", "text": f"flood {index}",
                "class": "flood", "evidence": [], "escaped": escaped, "source": "review", "run_id": run_id}

    def test_the_trim_never_drops_an_escaped_bug(self) -> None:
        self.lines([self.row(index, escaped=f"{index:040x}") for index in range(1, 6)])
        self.lines([self.row(index) for index in range(100, 100 + corrections.MAX_RECORDS + 100)])
        newest = corrections.record(self.ws, "the newest", "flood", run_id="")
        rows = corrections.load(self.ws)
        self.assertEqual(len(rows), corrections.MAX_RECORDS)
        self.assertEqual([row["id"] for row in rows if row["escaped"]], [f"C-{index:012x}" for index in range(1, 6)])
        self.assertEqual(rows[-1]["id"], newest["id"])
        self.assertNotIn("C-000000000064", {row["id"] for row in rows}, "the oldest ordinary records go first")

    def test_one_run_records_at_most_a_hundred(self) -> None:
        self.lines([self.row(index, run_id=self.RUN) for index in range(1, corrections.RUN_CAP + 1)])
        with self.assertRaisesRegex(corrections.CorrectionError, f"run {self.RUN} already recorded 100 corrections"):
            corrections.record(self.ws, "one more", "flood", run_id=self.RUN)
        corrections.record(self.ws, "another run", "flood", run_id="nightly-20261212T0300Z")
        corrections.record(self.ws, "a person", "flood", run_id="")
        env = _clean_env(LOOP_UNATTENDED="1", LOOP_RUN_ID=self.RUN)
        code, _out, err = loop("correct", "one more", "--class", "flood", "--workspace", str(self.ws), env=env)
        self.assertEqual(code, 1)
        self.assertIn("already recorded 100 corrections", err)
        self.assertEqual(len(corrections.load(self.ws)), corrections.RUN_CAP + 2)



class OwnFolder(_Repo):
    """`propose` keeps an enforcer in a folder of its own: every file there is in the check's trusted zone, so a
    folder shared with product files would turn an ordinary change into tampering at delivery."""

    def test_a_folder_shared_with_a_file_no_check_enforces_with_is_refused(self) -> None:
        self.write("tools/notes.txt", "how the scanner works\n")
        self.commit("notes beside the scanner")
        self.assertTrue(self.prove_good()["passed"])
        with self.assertRaises(checks.CheckError) as caught:
            checks.propose(self.ws, "no-eval")
        self.assertIn("its enforcer folder tools/ also holds tools/notes.txt, which no check enforces with",
                      str(caught.exception))
        self.assertIn("keep enforcer files in a folder of their own", str(caught.exception))
        self.assertEqual(pw.list_actions(self.ws, status="proposed"), [])
        git(self.ws, "rm", "-q", "tools/notes.txt")
        git(self.ws, "commit", "-q", "-m", "notes moved out")
        self.assertEqual(checks.propose(self.ws, "no-eval")["action"], checks.ACTION)

    def test_a_file_another_registered_check_enforces_with_may_share_the_folder(self) -> None:
        self.write("tools/scan_exec.py", SCAN)
        self.commit("a second scanner")
        self.assertTrue(self.prove_good()["passed"])
        registry = self.registry()
        registry["checks"].append({**entry("no-exec", word="exec"), "enforcer_files": ["tools/scan_exec.py"],
                                   "command": f"{PY} tools/scan_exec.py exec"})
        checks.save(self.ws, registry)
        self.assertEqual(checks.propose(self.ws, "no-eval")["action"], checks.ACTION)

    def test_an_enforcer_at_the_top_of_the_repository_is_refused(self) -> None:
        self.write("scan.py", SCAN)
        self.commit("a scanner at the top")
        self.register({**entry("no-eval"), "enforcer_files": ["scan.py"], "command": f"{PY} scan.py eval"})
        checks.write_baseline(self.ws, "no-eval")
        self.assertTrue(checks.prove(self.ws, "no-eval", self.bad, fresh=self.fresh())["passed"])
        with self.assertRaises(checks.CheckError) as caught:
            checks.propose(self.ws, "no-eval")
        self.assertIn("its enforcer file scan.py sits at the top of the repository", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
