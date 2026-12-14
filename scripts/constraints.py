#!/usr/bin/env python3
"""Executable constraints: the non-negotiables a machine can check, checked on the diff.

Prose rules are advisory; checks are not. Deriving executable guardrails from agent
instruction files raised constraint compliance from 67.0% to 88.3% on SWE-bench Lite,
at 3.4x lower feedback cost (ContextCov, arXiv:2603.00822). So the `AGENTS.md` rules
that can be decided from the working tree are decided here:

| Rule | Check |
|---|---|
| #6 no secrets | credential values in changed files (the patterns `safeguard_hook` blocks on) |
| #7 tenant isolation | a configured query pattern in configured paths must carry the tenant key nearby |
| #9 minimal diffs | the active task's `max_files` / `max_loc`, and duplicate work on other branches |
| #10 verified | changed source with no changed or impacted test; no green run for the current source |
| registered checks | each check in `plan/CHECKS.json` (scripts/checks.py): accepted ones block, proposed ones report |

Tenant scoping is product-specific, so it runs only when configured:

```json
{"constraints": {"tenant_scope": {"paths": ["src/**/repositories/*.py"], "query": "select\\\\(|\\\\.filter\\\\(", "required": "tenant_id"}}}
```

`loop check` exits 1 when any `high` finding exists. Judgement rules stay in prose.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

sys.path.insert(0, str(Path(__file__).resolve().parent))

CODE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".go", ".rs", ".java", ".kt", ".rb", ".cs", ".php", ".swift"}


def _finding(rule: str, severity: str, location: str, evidence: str, remediation: str) -> dict:
    return {"rule": rule, "severity": severity, "location": location, "evidence": evidence, "remediation": remediation}


def _text(path: Path) -> str:
    try:
        if path.stat().st_size > 500_000:
            return ""
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def check(workspace: Path) -> list[dict]:
    import verification
    from runtime_storage import GUIDANCE, storage_check
    from safeguard_hook import SECRET_VALUES

    root = verification.code_root(workspace)
    changed = verification.changed_files(workspace)
    top = verification._git_top(root) or root
    findings: list[dict] = []
    storage = storage_check(workspace)
    if storage:
        findings.append(_finding("runtime-storage", "high", ".loop", storage, GUIDANCE))

    for rel in changed:
        text = _text(top / rel)
        for label, pattern in SECRET_VALUES:
            match = pattern.search(text)
            if match:
                line = text[: match.start()].count("\n") + 1
                findings.append(_finding("AGENTS#6-secrets", "high", f"{rel}:{line}", f"{label} in a changed file",
                                         "Remove the value; reference the secret by name from the secret store."))
                break

    config = verification._dev_config(workspace).get("constraints", {}).get("tenant_scope") or {}
    if config.get("paths") and config.get("query") and config.get("required"):
        query = re.compile(config["query"], re.I)
        required = config["required"]
        for rel in changed:
            if not any(fnmatch.fnmatch(rel, glob) for glob in config["paths"]):
                continue
            lines = _text(top / rel).splitlines()
            for index, line in enumerate(lines):
                if query.search(line) and required not in "\n".join(lines[max(0, index - 3): index + 4]):
                    findings.append(_finding("AGENTS#7-tenant-scope", "high", f"{rel}:{index + 1}",
                                             f"query without `{required}` within three lines",
                                             f"Scope the query by `{required}` on the server, and test the cross-tenant case."))

    try:
        import checks

        findings.extend(checks.findings(workspace))
    except Exception as _degraded_exc:  # noqa: BLE001 - a crash here is a bug, reported, never a silent pass
        _degraded_note("constraints.check", _degraded_exc)
        findings.append(_finding("checks-registry", "medium", "plan/CHECKS.json",
                                 f"the registered checks could not run: {type(_degraded_exc).__name__}: {_degraded_exc}",
                                 "Run `loop checks run` to see why."))

    try:
        import feature_converge

        for gap in feature_converge.size_and_duplicate_gaps(workspace):
            findings.append(_finding("AGENTS#9-minimal-diff", "medium", "working tree", gap, "Split the task, reconcile, or record why."))
    except Exception as _degraded_exc:  # noqa: BLE001 - no task model is a normal workspace
        _degraded_note("constraints.check", _degraded_exc)
        pass

    try:
        import plan_check

        for item in plan_check.check_diff(workspace):
            findings.append(_finding("spec-silent", "medium", item["token"], item["question"],
                                     "Raise it as a doubt with a recommended default, or add it to the spec or task."))
    except Exception as _degraded_exc:  # noqa: BLE001 - a plan check that cannot run never blocks a commit
        _degraded_note("constraints.check", _degraded_exc)
        pass

    source = [rel for rel in changed if Path(rel).suffix in CODE_SUFFIXES and not verification.is_test_path(rel)]
    if source:
        tests_changed = [rel for rel in changed if verification.is_test_path(rel)]
        if not tests_changed and not verification.impacted_tests(workspace, changed):
            findings.append(_finding("AGENTS#10-tests", "medium", ", ".join(source[:3]),
                                     "source changed and no test changed or covers it",
                                     "Add a test at the task's seam, or record why none can run."))
        state = verification.status(workspace)
        if not state["verified"]:
            findings.append(_finding("AGENTS#10-verified", "medium", "working tree", state["reason"],
                                     "Run `loop test`; mark the task done only with `loop verify done <task>`."))
    return findings


def main(argv: list[str] | None = None) -> int:
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(description="Check the executable non-negotiables on the working tree.")
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    findings = check(resolve_workspace(args.workspace))
    if args.json:
        print(json.dumps(findings, indent=2))
    elif not findings:
        print("check: every executable constraint holds on the working tree.")
    else:
        for item in findings:
            print(f"{item['severity'].upper()} {item['rule']} {item['location']}: {item['evidence']} - {item['remediation']}")
    return 1 if any(item["severity"] == "high" for item in findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
