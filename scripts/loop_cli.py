#!/usr/bin/env python3
"""Unified loop CLI for Loop Engineering OS."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def run_script(script: str, args: list[str]) -> int:
    """Run a loop script, with a console that can print what a product actually says.

    Windows consoles default to cp1252, so any product text containing a character
    outside it - a `>=`, an em dash, an accented name - raised UnicodeEncodeError and
    took the whole command down mid-output. A findings listing died on a single
    U+2265 in a real workspace. This is the one chokepoint every script goes through.
    """
    import os

    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8:replace")
    cmd = [sys.executable, str(SCRIPTS / script), *args]
    result = subprocess.run(cmd, check=False, env=env)
    return int(result.returncode)


def cmd_setup(args: argparse.Namespace) -> int:
    extra = _workspace_args(args)
    if getattr(args, "name", None):
        extra.extend(["--name", args.name])
    if getattr(args, "memory_mode", None):
        extra.extend(["--memory-mode", args.memory_mode])
    if getattr(args, "role", None):
        extra.extend(["--role", args.role])
    if getattr(args, "parent", None):
        extra.extend(["--parent", args.parent])
    if getattr(args, "interactive", False):
        extra.append("--interactive")
    if getattr(args, "use_cwd", False):
        extra.append("--use-cwd")
    if getattr(args, "source", None):
        extra.extend(["--source", args.source])
    if getattr(args, "dry_run", False):
        extra.append("--dry-run")
    if getattr(args, "overwrite", False):
        extra.append("--overwrite")
    if getattr(args, "scan", False):
        extra.append("--scan")
    if getattr(args, "skip_native_commands", False):
        extra.append("--skip-native-commands")
    return run_script("setup_loop_engine.py", extra)


def cmd_update(args: argparse.Namespace) -> int:
    extra: list[str] = []
    if getattr(args, "skip_validate", False):
        extra.append("--skip-validate")
    if getattr(args, "skip_native_commands", False):
        extra.append("--skip-native-commands")
    return run_script("loop_update.py", extra)


def cmd_doctor(args: argparse.Namespace) -> int:
    return run_script("doctor.py", _report_args(args))


def cmd_capabilities(args: argparse.Namespace) -> int:
    extra = [args.capability_action]
    if getattr(args, "name", None):
        extra.append(args.name)
    return run_script("capabilities.py", extra)


def cmd_status(args: argparse.Namespace) -> int:
    return run_script("status.py", _report_args(args))


def cmd_sync(args: argparse.Namespace) -> int:
    return run_script("sync_loop_state.py", _report_args(args))


def cmd_release_check(args: argparse.Namespace) -> int:
    return run_script("release_check.py", _report_args(args))


def cmd_deployment_plan(args: argparse.Namespace) -> int:
    extra = []
    if getattr(args, "source", None):
        extra.extend(["--source", args.source])
    return run_script("deployment_plan.py", _workspace_args(args) + extra)


def cmd_prod_gap(args: argparse.Namespace) -> int:
    return run_script("prod_gap.py", _workspace_args(args))


def cmd_team_init(args: argparse.Namespace) -> int:
    extra: list[str] = [args.mode]
    if getattr(args, "workspace", None):
        extra.extend(["--workspace", args.workspace])
    if getattr(args, "commit", False):
        extra.append("--commit")
    if getattr(args, "dry_run", False):
        extra.append("--dry-run")
    return run_script("team_init.py", extra)


def cmd_home(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(SCRIPTS))
    from loop_home import describe_layout, ensure_loop_home, loop_home

    ensure_loop_home()
    print(describe_layout())
    print(f"Resolved home: {loop_home()}")
    return 0


def cmd_session(args: argparse.Namespace) -> int:
    extra: list[str] = _workspace_args(args)
    query = getattr(args, "query_option", None) or args.query
    if query:
        extra.extend(["--query", query])
    if args.recent:
        extra.extend(["--recent", str(args.recent)])
    if getattr(args, "since", None):
        extra.extend(["--since", args.since])
    if getattr(args, "id", None) is not None:
        extra.extend(["--id", str(args.id)])
    return run_script("session_search.py", extra)


def cmd_recall(args: argparse.Namespace) -> int:
    extra = _workspace_args(args)
    if args.query:
        extra.extend(["--query", args.query])
    if args.limit:
        extra.extend(["--limit", str(args.limit)])
    if getattr(args, "since", None):
        extra.extend(["--since", args.since])
    return run_script("session_recall.py", extra)


def cmd_memory(args: argparse.Namespace) -> int:
    if args.memory_cmd == "review":
        extra = _workspace_args(args)
        if args.apply:
            extra.append("--apply")
        if args.stage:
            extra.append("--stage")
        return run_script("memory_curator.py", extra)
    print(f"unknown memory subcommand: {args.memory_cmd}", file=sys.stderr)
    return 2


def cmd_migrate(args: argparse.Namespace) -> int:
    if args.target == "workspace":
        extra = _workspace_args(args)
        # `loop migrate workspace` by itself is the dry run. The script run with no flag keeps what an updater from
        # before the one record expects of it: the steps an update may run, and never the conversion.
        if args.dry_run or not (args.apply or args.list or args.restore or args.plan_moves):
            extra.append("--dry-run")
        if args.list:
            extra.append("--list")
        if args.apply:
            extra.append("--apply")
        for flag, value in (("--restore", args.restore), ("--plan-moves", args.plan_moves),
                            ("--backup-dir", args.backup_dir)):
            if value:
                extra += [flag, value]
        for flag, wanted in (("--discard-changes", args.discard_changes), ("--loop-scan", args.loop_scan),
                             ("--full", args.full)):
            if wanted:
                extra.append(flag)
        return run_script("migrate_workspace.py", extra)
    if args.target == "import":
        extra = _workspace_args(args)
        if args.dry_run:
            extra.append("--dry-run")
        if args.source:
            extra.extend(["--source", args.source])
        if not args.source:
            print("--source is required for migrate import", file=sys.stderr)
            return 2
        if getattr(args, "scan", False):
            extra.append("--scan")
        return run_script("migrate_import.py", extra)
    if args.target == "legacy-layout":
        extra = _workspace_args(args)
        if args.apply:
            extra.append("--apply")
        return run_script("migrate_legacy_layout.py", extra)
    print(f"unknown migrate target: {args.target}", file=sys.stderr)
    return 2


def cmd_pending(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(SCRIPTS))
    from pending_writes import PendingError, approve_pending, dedupe_pending, list_pending, reject_pending
    from unattended import refusal
    from workspace_utils import resolve_workspace

    workspace = resolve_workspace(args.workspace)
    if args.pending_cmd == "list":
        items = list_pending(workspace)
        if not items:
            print("No pending writes.")
            return 0
        for item in items:
            if item["kind"] == "action":
                print(f"action {item['id']} {item.get('action')} {item.get('subject')} [{item['status']}, expires {item.get('expires_at')}]")
                if item.get("action") == "check-accept":
                    print(f"  accepts: check {item.get('subject')} in plan/CHECKS.json - approving is the whole step, "
                          "and it then blocks `loop check`")
                    for value in item.get("evidence") or []:
                        parts = str(value).split(":", 3)
                        if parts[0] == "baseline" and len(parts) == 4 and parts[1].isdigit():
                            print(f"  baseline: {parts[1]} existing site(s) excepted ({parts[3]})")
                else:
                    print(f"  command: {item.get('command', '')}")
                print(f"  reason: {item.get('reason', '')}")
                if item.get("run_id"):
                    print(f"  parked by run: {item['run_id']}")
                if item["status"] == "proposed":
                    print(f"  approve: loop pending approve {item['id']}")
                continue
            print(f"{item['kind']} {item['id']} -> {item.get('target') or item.get('relative_path')}")
            print(f"  reason: {item.get('reason', '')}")
        return 0
    if args.pending_cmd == "dedupe":
        results = dedupe_pending(workspace, dry_run=args.dry_run)
        for line in results:
            print(line)
        print(f"{len(results)} duplicate(s); {len(list_pending(workspace))} write(s) remain.")
        return 0
    if args.pending_cmd == "approve":
        refused = refusal(workspace, "loop pending approve")
        if refused:
            print(refused, file=sys.stderr)
            return 2
        try:
            results = approve_pending(workspace, write_id=args.id, approve_all=args.all, kind=args.kind)
        except PendingError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        for line in results:
            print(line)
        return 0 if results else 1
    if args.pending_cmd == "park":
        return _pending_park(workspace, args)
    if args.pending_cmd == "reject":
        refused = refusal(workspace, "loop pending reject")
        if refused:
            print(refused, file=sys.stderr)
            return 2
        try:
            results = reject_pending(workspace, write_id=args.id, reject_all=args.all, kind=args.kind)
        except PendingError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        for line in results:
            print(line)
        return 0 if results else 1
    return 2


PARK_ACTIONS = ("comment", "pr-ready", "ticket-create", "ticket-close", "push", "other")


def _pending_park(workspace: Path, args: argparse.Namespace) -> int:
    """Hand one step to a person: allowed unattended, and it never runs the step. Inside a scheduled run the
    record lands in the main workspace, where the person approves it with a plain `loop pending approve`."""
    from pending_writes import PendingError, action_binding, stage_action
    from scheduled_run import home_workspace
    from unattended import is_unattended, run_id

    if not args.command.strip() or not args.reason.strip():
        print("error: --command (the exact command a person runs) and --reason must not be empty", file=sys.stderr)
        return 1
    try:
        record = stage_action(workspace, action=args.action, subject=args.subject,
                              binding=action_binding(args.action, args.subject, args.command), command=args.command,
                              reason=args.reason, evidence=args.evidence, run_id=run_id(workspace))
    except PendingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    stayed = is_unattended(workspace) and home_workspace(workspace) == workspace.resolve()
    prefix = f'loop --workspace "{workspace}"' if stayed else "loop"
    print(f"parked {record['id']} ({record['action']} {record['subject']}); nothing ran")
    print(f"  approve: {prefix} pending approve {record['id']}")
    return 0


CORRECTION_SOURCES = ("cli", "review", "revise-plan", "triage")


def cmd_correct(args: argparse.Namespace) -> int:
    """`loop correct`: one line in .loop/corrections.jsonl; allowed unattended (the record takes the run id)."""
    sys.path.insert(0, str(SCRIPTS))
    import corrections
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    return corrections.cli(resolve_workspace(args.workspace), args)


def cmd_checks(args: argparse.Namespace) -> int:
    """`loop checks`: the registered checks in plan/CHECKS.json (scripts/checks.py)."""
    sys.path.insert(0, str(SCRIPTS))
    import checks
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    return checks.cli(resolve_workspace(args.workspace), args)


def cmd_factory(args: argparse.Namespace) -> int:
    """`loop factory report | hold | release <recipe>`: factory.cli reads factory_cmd, weeks, json and recipe."""
    sys.path.insert(0, str(SCRIPTS))
    import factory
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    return int(factory.cli(resolve_workspace(args.workspace), args))


def cmd_features(args: argparse.Namespace) -> int:
    """`loop features draft [--write] | check | touched [--base <ref>]`: plan/FEATURE_MAP.md (scripts/feature_map.py)."""
    sys.path.insert(0, str(SCRIPTS))
    import feature_map
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    return feature_map.cli(resolve_workspace(args.workspace), args)


def cmd_bundle(args: argparse.Namespace) -> int:
    """`loop bundle shot | waive-visual | write [--catch]`: the evidence bundle review reads first (scripts/bundle.py)."""
    sys.path.insert(0, str(SCRIPTS))
    import bundle
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    return bundle.cli(resolve_workspace(args.workspace), args)


def cmd_queue(args: argparse.Namespace) -> int:
    """`loop queue ...`: the intake queue in .loop/queue.jsonl (scripts/intake.py); close and drop refused unattended."""
    sys.path.insert(0, str(SCRIPTS))
    import intake
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    return intake.cli(resolve_workspace(args.workspace), args)


def cmd_explore(args: argparse.Namespace) -> int:
    """`loop explore --url <url> [--walks] [--steps] [--seed] [--env]`: seeded walks over the feature map (explore.py)."""
    sys.path.insert(0, str(SCRIPTS))
    import explore
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    return explore.cli(resolve_workspace(args.workspace), args)


def cmd_skills(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(SCRIPTS))
    from skill_resolver import list_skills, resolve_skill
    from workspace_utils import resolve_workspace

    if args.skills_cmd in ("install", "uninstall", "installed"):
        extra: list[str] = _workspace_args(args)
        if getattr(args, "user", False):
            extra.append("--user")
        if getattr(args, "project", False):
            extra.append("--project")
        for host in getattr(args, "hosts", None) or []:
            extra.extend(["--host", host])
        if getattr(args, "detected_only", False):
            extra.append("--detected-only")
        if getattr(args, "dry_run", False):
            extra.append("--dry-run")
        if args.skills_cmd == "uninstall":
            extra.append("--uninstall")
        elif args.skills_cmd == "installed":
            extra.append("--list")
        return run_script("install_skills.py", extra)

    if args.skills_cmd in ("find", "match", "check"):
        tail = [args.skills_cmd]
        if args.skills_cmd == "find":
            tail += [*args.query, "--limit", str(args.limit), *(["--json"] if args.json else [])]
        elif args.skills_cmd == "match" and args.text:
            tail += ["--text", args.text]
        return run_script("skill_triggers.py", [*_workspace_args(args), *tail])

    if args.skills_cmd == "chain":
        # Free text travels as --opt=value: a request or reason that starts with "-"
        # would otherwise be read by the router's parser as a flag of its own.
        tail = ["show"]
        if args.text is not None:
            tail.append(f"--text={args.text}")
        if args.skip:
            tail.append(f"--skip={args.skip}")
        if args.reason:
            tail.append(f"--reason={args.reason}")
        if args.clear:
            tail.append("--clear")
        if args.json:
            tail.append("--json")
        return run_script("chain_router.py", [*_workspace_args(args), *tail])

    workspace = resolve_workspace(getattr(args, "workspace", None))
    if args.skills_cmd == "list":
        for item in list_skills(workspace):
            print(f"{item['name']}\t{item['source']}\t{item['path']}")
        return 0
    if args.skills_cmd == "resolve":
        if not args.name:
            print("skill name required")
            return 2
        path = resolve_skill(args.name, workspace)
        if path is None:
            print(f"Skill not found: {args.name}")
            return 1
        print(path)
        return 0
    return 2


def cmd_auto_skills(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(SCRIPTS))
    from frontend_skill_router import run_router
    from workspace_utils import resolve_workspace

    workspace = resolve_workspace(args.workspace)
    picks = run_router(
        workspace,
        extra=getattr(args, "text", "") or "",
        write=args.write,
    )
    if not picks:
        print("No frontend motion/3D signals detected.")
        return 0
    for name, reason in picks:
        print(f"{name}: {reason}")
    if args.write:
        print(f"Wrote {workspace / 'plan' / 'AUTO_SKILLS.md'}")
    return 0


def cmd_auto_agent_skills(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(SCRIPTS))
    from agent_skill_router import run_router
    from workspace_utils import resolve_workspace

    workspace = resolve_workspace(args.workspace)
    picks = run_router(workspace, extra=getattr(args, "text", "") or "", write=args.write)
    if not picks:
        print("No AI-agent-development signals detected.")
        return 0
    for name, reason in picks:
        print(f"{name}: {reason}")
    if args.write:
        print(f"Wrote {workspace / 'plan' / 'AUTO_AGENT_SKILLS.md'}")
    return 0


def cmd_session_lifecycle(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(SCRIPTS))
    extra: list[str] = [args.phase]
    extra.extend(_workspace_args(args))
    if getattr(args, "command", None):
        from workspace_utils import normalize_command

        # Normalized here as well as in the script: `run_script` passes argv to a new
        # process, and on Git Bash the value is already a Windows path by this point.
        extra.extend(["--command", normalize_command(args.command)])
    if getattr(args, "tool", None):
        extra.extend(["--tool", args.tool])
    if getattr(args, "text", None):
        extra.extend(["--text", args.text])
    if getattr(args, "skip_recall", False):
        extra.append("--skip-recall")
    if getattr(args, "apply", False):
        extra.append("--apply")
    if getattr(args, "stage", False):
        extra.append("--stage")
    if getattr(args, "summary", None):
        extra.extend(["--summary", args.summary])
    return run_script("session_lifecycle.py", extra)


def cmd_verify(args: argparse.Namespace) -> int:
    extra = _workspace_args(args)
    sub = args.verify_cmd
    if sub == "stage":
        # A chain stage's exit lives in the chain router, not the task ledger: it knows
        # which evidence closes each stage. Exit 0 ok, 1 not yet, 2 blocked or refused.
        tail = ["verify", args.stage]
        tail += [f"--env={args.env}"] if args.env else []
        tail += [f"--evidence={args.evidence}"] if args.evidence else []
        tail += [f"--waiver={args.waiver}"] if args.waiver else []
        tail += [f"--override-red={args.override_red}"] if args.override_red else []
        return run_script("chain_router.py", [*extra, *tail])
    if sub == "status":
        tail = ["status", *(["--task", args.task] if args.task else []), *(["--json"] if args.json else [])]
    elif sub == "done":
        tail = ["done", args.task, *(["--waiver", args.waiver] if args.waiver else []),
                *([f"--override-red={args.override_red}"] if args.override_red else [])]
    else:
        tail = [sub]
    return run_script("verification.py", [*extra, *tail])


def cmd_test(args: argparse.Namespace) -> int:
    tail = ["run"]
    if args.task:
        tail += ["--task", args.task]
    if args.coverage:
        tail.append("--coverage")
    if args.impacted:
        tail.append("--impacted")
    if args.full:
        tail.append("--full")
    return run_script("verification.py", [*_workspace_args(args), *tail])


def cmd_tests(args: argparse.Namespace) -> int:
    return run_script("verification.py", [*_workspace_args(args), "impacted", *args.files])


def cmd_hooks(args: argparse.Namespace) -> int:
    tail = [args.hooks_cmd, "--project", args.project]
    for host in args.hosts or []:
        tail += ["--host", host]
    if args.dry_run:
        tail.append("--dry-run")
    return run_script("install_hooks.py", tail)


def cmd_review(args: argparse.Namespace) -> int:
    tail = [*_workspace_args(args), "--role", args.role]
    if args.question:
        tail += ["--question", args.question]
    if args.dry_run:
        tail.append("--dry-run")
    return run_script("external_review.py", tail)


def cmd_trace(args: argparse.Namespace) -> int:
    tail = [*_workspace_args(args), *(["--trace-id", args.trace_id] if args.trace_id is not None else [])]
    return run_script("trace_log.py", [*tail, *(["--json"] if args.json else [])])


def cmd_probe(args: argparse.Namespace) -> int:
    return run_script("probe.py", [*_workspace_args(args), *(["--json"] if args.json else [])])


def cmd_check(args: argparse.Namespace) -> int:
    return run_script("constraints.py", [*_workspace_args(args), *(["--json"] if args.json else [])])


def cmd_providers(args: argparse.Namespace) -> int:
    tail = [*_workspace_args(args), *(["--tool", args.tool] if args.tool else []), *(["--json"] if args.json else [])]
    return run_script("providers.py", tail)


def cmd_plan_check(args: argparse.Namespace) -> int:
    tail = [*(["--plan", args.plan] if args.plan else []), *(["--text", args.text] if args.text else [])]
    if args.json:
        tail.append("--json")
    return run_script("plan_check.py", [*_workspace_args(args), *tail])


def cmd_mutation(args: argparse.Namespace) -> int:
    return run_script("mutation.py", [*_workspace_args(args), "run", *(["--task", args.task] if args.task else [])])


def cmd_eval(args: argparse.Namespace) -> int:
    cmd = getattr(args, 'eval_cmd', None) or 'status'
    extra = _workspace_args(args)
    if getattr(args, 'threshold', None) is not None:
        extra.extend(['--threshold', str(args.threshold)])
    if cmd == 'record':
        tail = ['record', args.results]
        if args.model:
            tail.extend(['--model', args.model])
        if args.notes:
            tail.extend(['--notes', args.notes])
    else:
        tail = [cmd]
    return run_script('eval_suite.py', extra + tail)


def cmd_eval_skill(args: argparse.Namespace) -> int:
    """`loop eval skill <vacuity|lock|gate|allow-removal|run|verdict> ...` and `loop eval routing` (skill_evals.py)."""
    sys.path.insert(0, str(SCRIPTS))
    import skill_evals
    from workspace_utils import console_utf8

    console_utf8()
    rest = list(getattr(args, 'rest', None) or [])
    if getattr(args, 'skill_help', False):
        rest.append('--help')
    if args.eval_cmd == 'routing':
        root = getattr(args, 'routing_root', None)
        named = [*(['--root', root] if root else []), *(['--json'] if getattr(args, 'routing_json', False) else [])]
        return int(skill_evals.main(['routing', *named, *rest]))
    return int(skill_evals.main(rest))


def cmd_cloud(args: argparse.Namespace) -> int:
    """The record of what a deploy actually created - see `cloud_inventory.py`."""
    cmd = getattr(args, "cloud_cmd", None) or "list"
    tail = [cmd]
    if cmd == "add":
        for flag in ("env", "provider", "service", "resource", "purpose", "scope", "region", "teardown"):
            value = getattr(args, flag, None)
            if value:
                tail += [f"--{flag}", value]
    elif cmd == "mark":
        tail += [args.id, args.status]
    elif cmd == "teardown" and getattr(args, "stale_days", None):
        tail += ["--stale-days", str(args.stale_days)]
    elif cmd == "list" and getattr(args, "env", None):
        tail += ["--env", args.env]
    return run_script("cloud_inventory.py", _workspace_args(args) + tail)


def cmd_scope(args: argparse.Namespace) -> int:
    """Scopes in a unified workspace, and folding a federated sub-product into one.

    Two scripts back this: `scope_cli.py` for everything about scopes that exist, and
    `scope_absorb.py` for the migration. Splitting them keeps the migration - the one
    part that rewrites another workspace - out of the path every ordinary command runs.
    """
    cmd = getattr(args, "scope_cmd", None) or "list"
    ws = _workspace_args(args)

    if cmd in {"absorb", "discover"}:
        tail = [cmd]
        if cmd != "discover" and getattr(args, "target", None):
            tail.append(args.target)
        for flag, value in (("--map-id", getattr(args, "map_id", None)), ("--slug", getattr(args, "slug", None))):
            if value:
                tail += [flag, value]
        for flag in ("all", "merge", "dry_run", "accept_conflicts"):
            if getattr(args, flag, False):
                tail.append("--" + flag.replace("_", "-"))
        return run_script("scope_absorb.py", tail + ws)

    tail = [cmd]
    if cmd in {"show", "use"}:
        tail.append(args.slug)
    elif cmd == "match":
        tail.append(args.text)
    elif cmd == "impact":
        tail.append(args.contract)
    elif cmd == "rename":
        tail += [args.old, args.new]
    elif cmd == "new":
        tail.append(args.slug)
        for flag, value in (
            ("--name", args.name),
            ("--map-id", args.map_id),
            ("--code-dir", args.code_dir),
            ("--code-layout", args.code_layout),
            ("--type", args.type),
        ):
            if value:
                tail += [flag, value]
    elif cmd == "resolve":
        for flag, value in (("--text", args.text), ("--scope", args.scope), ("--session", args.session)):
            if value:
                tail += [flag, value]
        if getattr(args, "remember", False):
            tail.append("--remember")
    if cmd == "use" and getattr(args, "session", None):
        tail += ["--session", args.session]
    # `--workspace` is a top-level option on scope_cli.py, so it precedes the subcommand.
    return run_script("scope_cli.py", ws + tail)


def cmd_fog(args: argparse.Namespace) -> int:
    cmd = getattr(args, "fog_cmd", None) or "list"
    tail = [cmd]
    if cmd == "promote":
        tail.append(str(args.index))
        if args.non_blocking:
            tail.append("--non-blocking")
    return run_script("fog.py", _workspace_args(args) + tail)


def cmd_glossary(args: argparse.Namespace) -> int:
    cmd = getattr(args, "glossary_cmd", None) or "list"
    return run_script("glossary.py", _workspace_args(args) + [cmd])


def cmd_evidence(args: argparse.Namespace) -> int:
    extra = _workspace_args(args)
    if getattr(args, 'verbose', False):
        extra.append('--verbose')
    if getattr(args, 'today', None):
        extra.extend(['--today', args.today])
    return run_script('evidence_review.py', extra)


def cmd_fresh(args: argparse.Namespace) -> int:
    return run_script("freshness.py", _workspace_args(args) + (["--all"] if args.all else []))


def cmd_graph(args: argparse.Namespace) -> int:
    cmd = getattr(args, "graph_cmd", None) or "stats"
    workspace = _workspace_args(args)
    if cmd == "check":
        return run_script("graph_schema.py", workspace + (["--verbose"] if getattr(args, "verbose", False) else []))
    if cmd == "show":
        tail = ["show", args.node_id, "--depth", str(args.depth)]
    elif cmd == "as-of":
        tail = ["as-of", args.date]
    else:
        tail = [cmd]
    # `--workspace` is a top-level option in graph_index, so it has to precede the
    # subcommand. Appending it put the flag where argparse could not see it and every
    # `loop graph <cmd> --workspace ...` failed.
    return run_script("graph_index.py", workspace + tail)


def cmd_archive(args: argparse.Namespace) -> int:
    extra = _workspace_args(args)
    if args.search:
        extra = ["--search", args.search] + extra
    elif args.dry_run:
        extra = ["--dry-run"] + extra
    return run_script("state_archive.py", extra)


def cmd_write(args: argparse.Namespace) -> int:
    lead = args.rest if args.command != "entry" else [
        "entry", *args.ids, *(["--find", args.find] if args.find else []), *(["--kind", args.kind] if args.kind else []),
        *(["--open"] if args.open else []), *(["--scope", args.scope] if args.scope else [])]
    return run_script("loop_write.py", [*_workspace_args(args), *lead])


def cmd_worktree(args: argparse.Namespace) -> int:
    return run_script("worktrees.py", [*_workspace_args(args), *args.rest])


def _where(args: argparse.Namespace) -> list[str]:
    """The task, the product or the sub-product a line is about, as the writers take it."""
    extra = ["--product"] if getattr(args, "product", False) else []
    for flag, value in (("--task", getattr(args, "task", None)), ("--scope", getattr(args, "scope", None))):
        if value:
            extra += [flag, value]
    return extra


def cmd_record(args: argparse.Namespace) -> int:
    if args.record_cmd == "memory":
        extra = ["memory", "--claim", args.note]
        if args.on:
            extra += ["--date", args.on]
        return run_script("records.py", extra + _workspace_args(args))
    if args.record_cmd == "handoff":
        extra = ["handoff", "--claim", args.changed]
        for flag, value in (("--blocks", args.blocks), ("--next", args.next_action),
                            ("--command", args.command), ("--date", args.on)):
            if value:
                extra += [flag, value]
        return run_script("records.py", extra + _where(args) + _workspace_args(args))
    extra = ["decision" if args.record_cmd == "decision" else "evidence", "--claim", args.claim]
    for flag, value in (("--id", args.id), ("--title", args.title),
                        ("--detail", args.detail), ("--supersedes", getattr(args, "supersedes", "")),
                        ("--type", getattr(args, "source_type", "")), ("--confidence", getattr(args, "confidence", "")),
                        ("--source", getattr(args, "source", "")), ("--date", getattr(args, "on", None))):
        if value:
            extra += [flag, value]
    return run_script("records.py", extra + _where(args) + _workspace_args(args))


def cmd_budget(args: argparse.Namespace) -> int:
    extra = _workspace_args(args)
    if args.enforce:
        extra = ["--enforce"] + extra
        if args.dry_run:
            extra = ["--dry-run"] + extra
    return run_script("state_budget.py", extra)


def cmd_plan_reconcile(args: argparse.Namespace) -> int:
    cmd = getattr(args, "reconcile_cmd", None) or "check"
    extra = _workspace_args(args)
    tail: list[str] = [cmd]
    if cmd == "fanout":
        tail += ["--decision", args.decision]
        if getattr(args, "scope", None):
            tail += ["--scope", args.scope]
    elif cmd == "check":
        if getattr(args, "scope", None):
            tail += ["--scope", args.scope]
        if getattr(args, "write", False):
            tail.append("--write")
    elif cmd == "retire":
        tail += ["--id", args.rid, "--by", args.by, "--reason", args.reason, "--type", args.rtype]
    # `--workspace` lives on plan_reconcile's main parser, so it must precede
    # the subcommand (same ordering rule as `loop graph` / `loop doubts`).
    return run_script("plan_reconcile.py", extra + tail)


def cmd_doubts(args: argparse.Namespace) -> int:
    cmd = getattr(args, "doubts_cmd", None) or "list"
    # `--workspace` is a top-level option on doubts.py, so it has to precede the
    # subcommand. Appending it produced "unrecognized arguments: --workspace" for every
    # doubts call that named a workspace - the same ordering bug `loop graph` had.
    view: list[str] = []
    if getattr(args, "scope", None):
        view += ["--scope", args.scope]
    if getattr(args, "all_scopes", False):
        view.append("--all-scopes")
    tail: list[str] = [cmd]
    if cmd == "resolve":
        tail += [args.doubt_id, args.answer] + (["--decision", args.decision] if args.decision else [])
    elif cmd == "defer":
        tail += [args.doubt_id, args.reason]
    elif cmd == "list":
        tail += ["--verbose"] if getattr(args, "verbose", False) else []
    elif cmd == "add":
        tail += [args.title, args.question]
        for flag, value in (
            ("--why", args.why),
            ("--default", args.default_answer),
            ("--depends-on", args.depends_on),
            ("--ask", args.ask),
            ("--options", args.options),
        ):
            if value:
                tail += [flag, value]
        if args.non_blocking:
            tail.append("--non-blocking")
        if getattr(args, "task", None):
            tail += ["--task", args.task]
        if getattr(args, "product", False):
            tail.append("--product")
    elif cmd == "questionnaire":
        tail += [args.recipient] if getattr(args, "recipient", "") else []
    return run_script("doubts.py", _workspace_args(args) + view + tail)


def cmd_workspace(args: argparse.Namespace) -> int:
    """Workspace shape. Sub-products are scopes here - see `loop scope`."""
    sys.path.insert(0, str(SCRIPTS))
    from workspace_tree import describe_tree
    from workspace_utils import resolve_workspace

    print(describe_tree(resolve_workspace(getattr(args, "workspace", None))))
    return 0

def cmd_feature(args: argparse.Namespace) -> int:
    extra: list[str] = []
    if args.feature_cmd == "new":
        extra.append(args.title)
        extra.extend(_workspace_args(args))
        if args.id:
            extra.extend(["--id", args.id])
        if args.step:
            extra.extend(["--step", args.step])
        if args.force:
            extra.append("--force")
        return run_script("new_feature.py", extra)
    if args.feature_cmd == "list":
        return run_script("new_feature.py", ["--list", *_workspace_args(args)])
    if args.feature_cmd == "converge":
        return run_script("feature_converge.py", _workspace_args(args))
    print(f"unknown feature subcommand: {args.feature_cmd}", file=sys.stderr)
    return 2


PLAN_SUBCMDS = frozenset({"scale", "modules", "decompose", "ultraplan"})


def cmd_research(args: argparse.Namespace) -> int:
    extra = [args.query]
    for source in args.sources or []:
        extra.extend(["--source", source])
    if args.limit:
        extra.extend(["--limit", str(args.limit)])
    return run_script("research_search.py", extra)


def cmd_agent_scaffold(args: argparse.Namespace) -> int:
    extra = _workspace_args(args)
    if args.force:
        extra.append("--force")
    return run_script("agent_scaffold.py", extra)


def cmd_worker(args: argparse.Namespace) -> int:
    extra = _workspace_args(args) + [args.worker_cmd]
    for name in ("task_id", "run_id", "message", "name", "action_id"):
        value = getattr(args, name, None)
        if value:
            extra.append(value)
    for flag in ("kind", "repository", "scope", "delivery_mode", "executor", "generation", "summary", "wedge_after", "validator", "verdict", "spec", "standards", "report", "citations_json", "decisions_json", "evidence_log", "pr", "target", "approval", "tasks", "gates", "output", "title", "acceptance_json", "priority", "depends_on_json"):
        value = getattr(args, flag, None)
        if value not in (None, ""):
            extra.extend(["--" + flag.replace("_", "-"), str(value)])
    if getattr(args, "command_json", None):
        extra.extend(["--command-json", args.command_json])
    return run_script("execution_cli.py", extra)


def cmd_run(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(SCRIPTS))
    import scheduled_run

    tail = [*_workspace_args(args), args.job, *(["--dry-run"] if args.dry_run else []),
            *(["--once"] if args.once else []), *(["--host", args.host] if args.host else [])]
    return scheduled_run.main_run(tail)


def cmd_run_stop(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(SCRIPTS))
    import scheduled_run

    return scheduled_run.main_stop([*_workspace_args(args), "--reason", args.reason, "--note", args.note])


def cmd_runs(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(SCRIPTS))
    import scheduled_run

    tail = [*_workspace_args(args), *(["--since", args.since] if args.since else []), *(["--json"] if args.json else [])]
    return scheduled_run.main_runs(tail)


def cmd_schedule(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(SCRIPTS))
    import schedules

    tail = [*_workspace_args(args), args.schedule_cmd]
    tail += ["--json"] if getattr(args, "json", False) else []
    tail += ["--host", args.host] if getattr(args, "host", None) else []
    tail += [args.job] if getattr(args, "job", None) else []
    return schedules.main(tail)


def cmd_plan(args: argparse.Namespace) -> int:
    extra = _workspace_args(args)
    tokens: list[str] = getattr(args, "tokens", None) or []

    if not tokens:
        print("Use `/plan-loop <product idea>` in your coding agent.", file=sys.stderr)
        print(
            "Internal compatibility: loop plan-loop scale|modules|decompose|ultraplan ...",
            file=sys.stderr,
        )
        return 2

    head = tokens[0]
    if head not in PLAN_SUBCMDS:
        idea = " ".join(tokens).strip()
        print(
            "Deprecated compatibility-only entry point: use `/plan-loop <idea>` in your coding agent. "
            "The deterministic runtime remains available internally.",
            file=sys.stderr,
        )
        return run_script("plan_idea.py", ["--text", idea, *extra])

    if head == "scale":
        scale_extra = list(extra)
        i = 1
        while i < len(tokens):
            if tokens[i] == "--text" and i + 1 < len(tokens):
                scale_extra.extend(["--text", tokens[i + 1]])
                i += 2
            elif tokens[i] == "--set" and i + 1 < len(tokens):
                scale_extra.extend(["--set", tokens[i + 1]])
                i += 2
            elif tokens[i] == "--write":
                scale_extra.append("--write")
                i += 1
            else:
                i += 1
        return run_script("plan_scale.py", scale_extra)

    if head == "modules":
        rest = tokens[1:]
        types: list[str] = []
        titles: list[str] = []
        i = 0
        while i < len(rest):
            if rest[i] == "--types":
                i += 1
                while i < len(rest) and not rest[i].startswith("--"):
                    types.append(rest[i])
                    i += 1
            else:
                titles.append(rest[i])
                i += 1
        return run_script("ultraplan_harness.py", ["modules", *titles, *(["--types", *types] if types else []), *extra])

    if head == "decompose":
        decomp = ["decompose"]
        if "--force" in tokens:
            decomp.append("--force")
        decomp.extend(extra)
        return run_script("ultraplan_harness.py", decomp)

    if head == "ultraplan":
        if len(tokens) < 2 or tokens[1] not in ("status", "next"):
            print("usage: loop plan-loop ultraplan status|next", file=sys.stderr)
            return 2
        tail = [tokens[1], *tokens[2:]]
        if getattr(args, "step", None):
            tail.extend(["--step", args.step])
        return run_script("ultraplan_harness.py", [*extra, *tail])

    return 2


def cmd_bootstrap(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(SCRIPTS))
    from loop_write import new_layout
    from memory_paths import bootstrap_tiers, ensure_memory_layout
    from skill_resolver import bootstrap_skill_paths
    from workspace_utils import resolve_workspace

    workspace = resolve_workspace(args.workspace)
    ensure_memory_layout(workspace, minimal=True)
    print(f"Using product workspace `{workspace}` (the folder you run in).")
    print()

    def shown(path: Path) -> str:
        try:
            return path.relative_to(workspace).as_posix()
        except ValueError:
            return str(path)

    # The same two tiers a session start gives: what is read first, and what waits for its trigger.
    core, on_demand = bootstrap_tiers(workspace)
    print("Session bootstrap read order:")
    for path in core:
        print(f"  - {shown(path)}")
    if new_layout(workspace):
        print("  - the page `loop session-start` prints: where the work stands, what blocks it, what needs a decision")
    if on_demand:
        print()
        print("On demand:")
        for path, trigger in on_demand:
            print(f"  - {shown(path)}: {trigger}")
    print()
    for line in bootstrap_skill_paths(workspace):
        print(line)
    return 0


def _workspace_args(args: argparse.Namespace) -> list[str]:
    if getattr(args, "workspace", None):
        return ["--workspace", args.workspace]
    return []


OUTPUT_HELP = "Also write the whole report to this file. Without it the report is printed, and an older workspace " \
              "keeps the report file it always had."


def _report_args(args: argparse.Namespace) -> list[str]:
    """What a report command is given: the workspace, and the file somebody named for the whole report."""
    named = getattr(args, "output", None)
    return _workspace_args(args) + (["--output", named] if named else [])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="loop",
        description=(
            "Internal deterministic runtime for Loop Engineering skills. "
            "End users invoke `/plan-loop`, `/develop-product`, and other skills in a coding agent."
        ),
        epilog=(
            "This shell surface is retained for coding-agent execution, installers, diagnostics, "
            "and backward compatibility; it is not the product's public user interface."
        ),
    )
    parser.add_argument("--workspace", default=None, help="Product workspace path.")
    sub = parser.add_subparsers(dest="command", required=True)

    setup = sub.add_parser("setup", help="First-time setup and workspace registration.")
    setup.add_argument("--name", default=None)
    setup.add_argument("--memory-mode", choices=("local", "global"), default=None)
    setup.add_argument(
        "--role",
        choices=("main", "sub", "standalone"),
        default=None,
        help="Product hierarchy role (default: auto-detect).",
    )
    setup.add_argument("--parent", default=None, help="With --role sub: the main product folder.")
    setup.add_argument("--interactive", action="store_true")
    setup.add_argument("--use-cwd", action="store_true", help="Use current directory as local product workspace.")
    setup.add_argument(
        "--source", default=None, help="Import memory/skills from this external tool's workspace during setup."
    )
    setup.add_argument("--dry-run", action="store_true", help="Preview --source import without writing.")
    setup.add_argument("--overwrite", action="store_true", help="Overwrite existing imported files from --source.")
    setup.add_argument("--scan", action="store_true", help="With --source: classify arbitrary files by content and route them.")
    setup.add_argument("--skip-native-commands", action="store_true", help="Do not install the skills pack into .agents/skills.")
    setup.set_defaults(func=cmd_setup)
    update = sub.add_parser("update", help="Update loop-engineer runtime safely (also refreshes the .agents/skills pack).")
    update.add_argument("--skip-validate", action="store_true", help="Skip template validation after pull.")
    update.add_argument("--skip-native-commands", action="store_true", help="Do not refresh the skills pack in .agents/skills.")
    update.set_defaults(func=cmd_update)
    doctor_p = sub.add_parser("doctor", help="Health-check runtime and product workspace.")
    doctor_p.add_argument("--workspace", default=argparse.SUPPRESS)
    doctor_p.add_argument("--output", default=None, help=OUTPUT_HELP)
    doctor_p.set_defaults(func=cmd_doctor)
    capabilities = sub.add_parser("capabilities", help="Inspect and validate the internal capability registry.")
    capabilities_sub = capabilities.add_subparsers(dest="capability_action", required=True)
    capabilities_sub.add_parser("list", help="List registered capabilities.").set_defaults(func=cmd_capabilities)
    capability_explain = capabilities_sub.add_parser("explain", help="Explain a capability, command, or skill.")
    capability_explain.add_argument("name")
    capability_explain.set_defaults(func=cmd_capabilities)
    capability_plan = capabilities_sub.add_parser("plan", help="Resolve an install profile.")
    capability_plan.add_argument("name", choices=("minimal", "product", "full"))
    capability_plan.set_defaults(func=cmd_capabilities)
    capabilities_sub.add_parser("map", help="Render the ownership map.").set_defaults(func=cmd_capabilities)
    capabilities_sub.add_parser("agents", help="List governed canonical agent roles.").set_defaults(func=cmd_capabilities)
    capabilities_sub.add_parser("doctor", help="Validate registry invariants.").set_defaults(func=cmd_capabilities)
    status_p = sub.add_parser("status", help="Quick workspace snapshot.")
    status_p.add_argument("--workspace", default=argparse.SUPPRESS)
    status_p.add_argument("--output", default=None, help=OUTPUT_HELP)
    status_p.set_defaults(func=cmd_status)
    sync_p = sub.add_parser("sync", help="Reconcile memory/handoff/task drift.")
    sync_p.add_argument("--workspace", default=argparse.SUPPRESS)
    sync_p.add_argument("--output", default=None, help=OUTPUT_HELP)
    sync_p.set_defaults(func=cmd_sync)
    sub.add_parser("home", help="Show ~/.loop-engineer layout.").set_defaults(func=cmd_home)
    bootstrap_p = sub.add_parser("bootstrap", help="Show session bootstrap paths and skill resolution.")
    bootstrap_p.add_argument("--workspace", default=argparse.SUPPRESS)
    bootstrap_p.set_defaults(func=cmd_bootstrap)

    from runtime_storage import run_scratch

    scratch = sub.add_parser("scratch", help="Run a command with a disposable LOOP_SCRATCH directory.")
    scratch.add_argument("--workspace", default=argparse.SUPPRESS)
    scratch.add_argument("argv", nargs=argparse.REMAINDER)
    scratch.set_defaults(func=run_scratch)

    auto_skills = sub.add_parser("auto-skills", help="Auto-select frontend design/motion/3D skills and write plan/AUTO_SKILLS.md.")
    auto_skills.add_argument("--text", default="", help="Extra context (e.g. user message).")
    auto_skills.add_argument("--write", action="store_true", help="Write plan/AUTO_SKILLS.md.")
    auto_skills.set_defaults(func=cmd_auto_skills)

    prod_gap_p = sub.add_parser("prod-gap", help="Analyze production readiness gaps.")
    prod_gap_p.add_argument("--workspace", default=argparse.SUPPRESS)
    prod_gap_p.set_defaults(func=cmd_prod_gap)

    team = sub.add_parser("team-init", help="Commit a bootstrap so teammates auto-get Loop when they open any agent.")
    team.add_argument("mode", nargs="?", choices=("required", "optional"), default="required")
    team.add_argument("--workspace", default=None, help="Repo root (default: cwd).")
    team.add_argument("--commit", action="store_true", help="git add + commit the bootstrap.")
    team.add_argument("--dry-run", action="store_true", help="Preview without writing.")
    team.set_defaults(func=cmd_team_init)

    release = sub.add_parser("release-check", help="Pre-production release readiness check.")
    release.add_argument("--workspace", default=argparse.SUPPRESS)
    release.add_argument("--output", default=None, help=OUTPUT_HELP)
    release.set_defaults(func=cmd_release_check)

    deploy = sub.add_parser("deployment-plan", help="Write or refresh DEPLOYMENT_PLAN.md.")
    deploy.add_argument("--source", default=None, choices=["plan", "develop", "auto"])
    deploy.set_defaults(func=cmd_deployment_plan)

    session = sub.add_parser("session", help="Search past sessions (closeout events and exported state.db rows).")
    session.add_argument("query", nargs="?", default=None, help="Words to search for.")
    session.add_argument("--query", "-q", dest="query_option", default=None, help="Words to search for (same as the positional query).")
    session.add_argument("--recent", type=int, default=10)
    session.add_argument("--since", default=None, help="Only sessions on or after this date (YYYY-MM-DD).")
    session.add_argument("--id", default=None, help="Print one session in full: its id, start time, or old state.db row number.")
    session.set_defaults(func=cmd_session)

    recall = sub.add_parser("recall", help="Print the past sessions relevant to this workspace.")
    recall.add_argument("--query", default=None)
    recall.add_argument("--limit", type=int, default=5)
    recall.add_argument("--since", default=None, help="Only sessions on or after this date (YYYY-MM-DD).")
    recall.set_defaults(func=cmd_recall)

    for phase in ("session-start", "session-end"):
        p = sub.add_parser(phase, help=f"Always-on memory lifecycle ({phase.split('-')[1]}).")
        p.add_argument("--workspace", default=argparse.SUPPRESS, help="Product workspace path.")
        p.add_argument("--command", default=None, help="Active loop command e.g. /develop-product")
        p.add_argument("--tool", default=None, help="Tool hint: cursor, claude, codex, opencode, grok, cline, api")
        p.add_argument("--text", default="", help="Extra context (user message).")
        if phase == "session-start":
            p.add_argument("--skip-recall", action="store_true")
        if phase == "session-end":
            p.add_argument("--apply", action="store_true", help="Apply memory directly (default).")
            p.add_argument("--stage", action="store_true", help="Stage this workspace's memory writes for approval instead of applying.")
            p.add_argument("--summary", default="", help="Closeout summary, kept in the session history")
        p.set_defaults(func=cmd_session_lifecycle, phase="start" if phase == "session-start" else "end")

    memory = sub.add_parser("memory", help="Memory curation commands.")
    memory_sub = memory.add_subparsers(dest="memory_cmd", required=True)
    review = memory_sub.add_parser("review", help="Curate bounded memory and write plan/MEMORY_REVIEW.md.")
    review.add_argument("--apply", action="store_true", help="Apply curation directly.")
    review.add_argument("--stage", action="store_true", help="Stage writes for approval.")
    review.set_defaults(func=cmd_memory)

    migrate = sub.add_parser("migrate", help="Run workspace, external memory, or legacy-layout migration.")
    migrate.add_argument("target", choices=["workspace", "import", "legacy-layout"])
    migrate.add_argument("--dry-run", action="store_true")
    migrate.add_argument("--list", action="store_true")
    migrate.add_argument("--source", default=None, help="Source directory for migrate import.")
    migrate.add_argument("--apply", action="store_true", help="Actually change files for workspace and legacy-layout (default: dry-run).")
    migrate.add_argument("--scan", action="store_true", help="With import: classify arbitrary files by content and route them.")
    migrate.add_argument("--restore", default=None, metavar="ZIP",
                         help="With workspace: put the files of one conversion back from its zip.")
    migrate.add_argument("--discard-changes", action="store_true",
                         help="With --restore: also over files written again since the zip was made.")
    migrate.add_argument("--plan-moves", default=None, metavar="FILE",
                         help="With workspace: move plan documents, one `plan/NAME.md -> plan/products/<product>/NAME.md` per line.")
    migrate.add_argument("--backup-dir", default=None,
                         help="With workspace: where the zip of the originals goes (outside the workspace).")
    migrate.add_argument("--loop-scan", action="store_true", help="With workspace: also list what .loop holds, by kind and size.")
    migrate.add_argument("--full", action="store_true", help="With --loop-scan: list every entry, not the largest.")
    migrate.set_defaults(func=cmd_migrate)

    pending = sub.add_parser("pending", help="Manage staged writes and parked actions.")
    pending_sub = pending.add_subparsers(dest="pending_cmd", required=True)
    pending_list = pending_sub.add_parser("list", help="List pending writes and parked actions.")
    pending_list.add_argument("--workspace", default=argparse.SUPPRESS)
    pending_list.set_defaults(func=cmd_pending)
    approve = pending_sub.add_parser("approve", help="Approve a pending write, or one parked action by its act- id.")
    approve.add_argument("id", nargs="?", default=None)
    approve.add_argument("--all", action="store_true", help="Approve every write; parked actions are skipped (one id at a time).")
    approve.add_argument("--kind", choices=("memory", "file", "skill", "action"), default=None, help="Limit to one class, e.g. --kind memory.")
    approve.add_argument("--workspace", default=argparse.SUPPRESS)
    approve.set_defaults(func=cmd_pending)
    reject = pending_sub.add_parser("reject", help="Reject a pending write or a parked action.")
    reject.add_argument("id", nargs="?", default=None)
    reject.add_argument("--all", action="store_true")
    reject.add_argument("--kind", choices=("memory", "file", "skill", "action"), default=None, help="Limit to one class.")
    reject.add_argument("--workspace", default=argparse.SUPPRESS)
    reject.set_defaults(func=cmd_pending)
    park = pending_sub.add_parser("park", help="Park a step for a person to approve; allowed unattended, never runs it.")
    park.add_argument("--action", required=True, choices=PARK_ACTIONS)
    park.add_argument("--subject", required=True, help="What it acts on: a PR number, an issue, a branch.")
    park.add_argument("--command", required=True, help="The exact command a person runs once they approve it.")
    park.add_argument("--reason", required=True, help="Why the step is needed.")
    park.add_argument("--evidence", nargs="+", action="extend", default=[], help="Ids that back it: verify rows, run ids.")
    park.add_argument("--workspace", default=argparse.SUPPRESS)
    park.set_defaults(func=cmd_pending)
    dedupe = pending_sub.add_parser("dedupe", help="Drop queued writes proposing identical content.")
    dedupe.add_argument("--dry-run", action="store_true", help="Show what would be dropped.")
    dedupe.set_defaults(func=cmd_pending)

    correct = sub.add_parser("correct", help="Record a correction; a class seen twice with no check prompts one.")
    correct.add_argument("text", help="What went wrong, in one line.")
    correct.add_argument("--class", dest="klass", required=True, help="The mistake's class, a slug (e.g. raw-sql).")
    correct.add_argument("--evidence", nargs="+", action="extend", default=[],
                         help="What shows it: a sha, a ledger id, a transcript.")
    correct.add_argument("--escaped", default="", help="The commit that let a bug reach a person (triage).")
    correct.add_argument("--source", choices=CORRECTION_SOURCES, default="cli")
    correct.add_argument("--workspace", default=argparse.SUPPRESS)
    correct.set_defaults(func=cmd_correct)

    checks_p = sub.add_parser("checks", help="Registered checks in plan/CHECKS.json: list, run, prove, propose, baseline.")
    checks_sub = checks_p.add_subparsers(dest="checks_cmd", required=True)
    obj = checks_sub.add_parser("list", help="Each check, its status, baseline size and hash state.")
    obj.add_argument("--workspace", default=argparse.SUPPRESS)
    obj.set_defaults(func=cmd_checks)
    obj = checks_sub.add_parser("run", help="Run every registered check (exit 1 when an accepted one blocks).")
    obj.add_argument("--json", action="store_true")
    obj.add_argument("--workspace", default=argparse.SUPPRESS)
    obj.set_defaults(func=cmd_checks)
    obj = checks_sub.add_parser("prove", help="Prove a check in a temp worktree and record a check-proof ledger row.")
    obj.add_argument("id")
    obj.add_argument("--revert", required=True, help="The commit that held the mistake: the check must fail there.")
    obj.add_argument("--fresh", action="append", default=[],
                     help="A patch with the same mistake somewhere new: must fail. At least one is required.")
    obj.add_argument("--ok", action="append", default=[], help="A patch with correct new code: must pass.")
    obj.add_argument("--workspace", default=argparse.SUPPRESS)
    obj.set_defaults(func=cmd_checks)
    for name, helptext in (("propose", "Park a check-accept action bound to the check's hash and its proof's baseline "
                                       "(needs a passing proof)."),
                           ("baseline", "Write the check's current keys to its baseline (proposed, or a subset).")):
        obj = checks_sub.add_parser(name, help=helptext)
        obj.add_argument("id")
        obj.add_argument("--workspace", default=argparse.SUPPRESS)
        obj.set_defaults(func=cmd_checks)
    obj = checks_sub.add_parser("sweep", help="One shrink-baseline queue item per accepted check with a baseline "
                                              "(its oldest key); --write queues them.")
    obj.add_argument("--write", action="store_true")
    obj.add_argument("--workspace", default=argparse.SUPPRESS)
    obj.set_defaults(func=cmd_checks)

    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    import intake

    queue_p = sub.add_parser("queue", help="The intake queue: add, list, next, claim, release, deliver, close, drop, "
                                           "sync-tasks.")
    intake.add_parser(queue_p)
    queue_p.set_defaults(func=cmd_queue)

    import bundle
    import feature_map

    features_p = sub.add_parser("features", help="The feature map plan/FEATURE_MAP.md: draft, check, touched.")
    feature_map.add_parser(features_p.add_subparsers(dest="features_cmd", required=True))
    features_p.set_defaults(func=cmd_features)
    bundle_p = sub.add_parser("bundle", help="The evidence bundle review reads first: shot, waive-visual, write.")
    bundle.add_parser(bundle_p.add_subparsers(dest="bundle_cmd", required=True))
    bundle_p.set_defaults(func=cmd_bundle)

    import explore

    explore_p = sub.add_parser("explore", help="Seeded random walks over the feature map against a URL a person "
                                               "names; each failure parks an issue draft and queues a bug.")
    explore.add_parser(explore_p)
    explore_p.set_defaults(func=cmd_explore)

    factory_p = sub.add_parser("factory", help="Factory metrics and the HOLD: report, hold, release <recipe>.")
    factory_sub = factory_p.add_subparsers(dest="factory_cmd", required=True)
    for name, helptext in (("report", "Product changes first: merged, reverts, escaped bugs, checks, cost, waits."),
                           ("hold", "Evaluate the HOLD triggers for every recipe and show what is held.")):
        obj = factory_sub.add_parser(name, help=helptext)
        obj.add_argument("--weeks", type=int, default=4, help="The window, in weeks (default 4).")
        obj.add_argument("--json", action="store_true")
        obj.add_argument("--workspace", default=argparse.SUPPRESS)
        obj.set_defaults(func=cmd_factory, recipe=None)
    obj = factory_sub.add_parser("release", help="Clear a recipe's HOLD; refused unattended.")
    obj.add_argument("recipe")
    obj.add_argument("--workspace", default=argparse.SUPPRESS)
    obj.set_defaults(func=cmd_factory, weeks=4, json=False)

    skills = sub.add_parser("skills", help="List, resolve, or install skills for coding agents.")
    skills_sub = skills.add_subparsers(dest="skills_cmd", required=True)
    skills_sub.add_parser("list", help="List resolved skills.").set_defaults(func=cmd_skills)
    find_p = skills_sub.add_parser("find", help="Find the skill for a need stated in plain words (core and library).")
    find_p.add_argument("query", nargs="+")
    find_p.add_argument("--limit", type=int, default=5)
    find_p.add_argument("--json", action="store_true")
    find_p.set_defaults(func=cmd_skills)
    match_p = skills_sub.add_parser("match", help="Library skills the current workspace and text would load.")
    match_p.add_argument("--text", default="")
    match_p.set_defaults(func=cmd_skills)
    skills_sub.add_parser("check", help="Every skill has a tier; descriptions fit the cap.").set_defaults(func=cmd_skills)
    chain_p = skills_sub.add_parser("chain", help="The /loop-engine work chain: derived stage states, or a dry run of --text.")
    chain_p.add_argument("--text", default=None, help="Route these words and show the chain; nothing is written.")
    chain_p.add_argument("--skip", default=None, metavar="STAGE", help="Skip a stage of the active chain (needs --reason).")
    chain_p.add_argument("--reason", default="")
    chain_p.add_argument("--clear", action="store_true", help="Abandon the active chain (kept as previous_chain).")
    chain_p.add_argument("--json", action="store_true")
    chain_p.add_argument("--workspace", default=argparse.SUPPRESS)
    chain_p.set_defaults(func=cmd_skills)
    resolve = skills_sub.add_parser("resolve", help="Resolve one skill path.")
    resolve.add_argument("name")
    resolve.set_defaults(func=cmd_skills)
    skill_install = skills_sub.add_parser(
        "install",
        help="Install router skills into every coding agent (Claude, Codex, Cursor, Grok, OpenCode, ...), pointing at the installed app.",
    )
    skill_install.add_argument("--workspace", default=None, help="Project root for --project (default: cwd).")
    skill_install.add_argument("--user", action="store_true", help="Global scope: each agent's ~/... skills dir (default).")
    skill_install.add_argument("--project", action="store_true", help="Project scope: per-repo skills dirs under the workspace.")
    skill_install.add_argument("--host", action="append", dest="hosts", help="Limit to one agent (repeatable). Default: all.")
    skill_install.add_argument("--detected-only", action="store_true", help="Only agents whose config dir exists (plus universal).")
    skill_install.add_argument("--dry-run", action="store_true", help="Preview without writing.")
    skill_install.set_defaults(func=cmd_skills)
    skill_uninstall = skills_sub.add_parser("uninstall", help="Remove Loop-installed routers from all agents.")
    skill_uninstall.add_argument("--workspace", default=None)
    skill_uninstall.add_argument("--user", action="store_true")
    skill_uninstall.add_argument("--project", action="store_true")
    skill_uninstall.add_argument("--host", action="append", dest="hosts")
    skill_uninstall.add_argument("--dry-run", action="store_true")
    skill_uninstall.set_defaults(func=cmd_skills)
    skill_installed = skills_sub.add_parser("installed", help="Show which routers Loop installed, per agent.")
    skill_installed.add_argument("--workspace", default=None)
    skill_installed.add_argument("--user", action="store_true")
    skill_installed.add_argument("--project", action="store_true")
    skill_installed.add_argument("--host", action="append", dest="hosts")
    skill_installed.set_defaults(func=cmd_skills)

    workspace_p = sub.add_parser(
        "workspace",
        help="Workspace shape and the scopes it holds.",
    )
    workspace_sub = workspace_p.add_subparsers(dest="workspace_cmd", required=True)
    ws_tree = workspace_sub.add_parser("tree", help="Show this workspace and the sub-product scopes it holds.")
    ws_tree.add_argument("--workspace", default=argparse.SUPPRESS)
    ws_tree.set_defaults(func=cmd_workspace)
    cl = sub.add_parser(
        "cloud",
        help="Cloud resources this product created: what they serve, and what can be removed.",
    )
    cl.add_argument("--workspace", default=argparse.SUPPRESS)
    cl_sub = cl.add_subparsers(dest="cloud_cmd")
    cl_list = cl_sub.add_parser("list", help="Everything recorded, by environment.")
    cl_list.add_argument("--env", default=None, choices=["dev", "staging", "prod"])
    cl_list.add_argument("--workspace", default=argparse.SUPPRESS)
    cl_list.set_defaults(func=cmd_cloud)
    cl_add = cl_sub.add_parser("add", help="Record a resource at the moment it is created.")
    cl_add.add_argument("--env", required=True, choices=["dev", "staging", "prod"])
    cl_add.add_argument("--provider", required=True)
    cl_add.add_argument("--service", required=True)
    cl_add.add_argument("--resource", required=True)
    cl_add.add_argument("--purpose", required=True)
    cl_add.add_argument("--scope", default=None)
    cl_add.add_argument("--region", default=None)
    cl_add.add_argument("--teardown", default=None)
    cl_add.add_argument("--workspace", default=argparse.SUPPRESS)
    cl_add.set_defaults(func=cmd_cloud)
    cl_mark = cl_sub.add_parser("mark", help="Mark a resource deleted or failed.")
    cl_mark.add_argument("id")
    cl_mark.add_argument("status", choices=["active", "deleted", "failed"])
    cl_mark.add_argument("--workspace", default=argparse.SUPPRESS)
    cl_mark.set_defaults(func=cmd_cloud)
    cl_td = cl_sub.add_parser("teardown", help="Dev resources that have outlived their reason.")
    cl_td.add_argument("--stale-days", type=int, default=None)
    cl_td.add_argument("--workspace", default=argparse.SUPPRESS)
    cl_td.set_defaults(func=cmd_cloud)
    cl_orph = cl_sub.add_parser("orphans", help="Live resources with no purpose recorded.")
    cl_orph.add_argument("--workspace", default=argparse.SUPPRESS)
    cl_orph.set_defaults(func=cmd_cloud)
    cl_sum = cl_sub.add_parser("summary", help="Counts per environment, and what needs attention.")
    cl_sum.add_argument("--workspace", default=argparse.SUPPRESS)
    cl_sum.set_defaults(func=cmd_cloud)
    cl.set_defaults(func=cmd_cloud)

    sc = sub.add_parser(
        "scope",
        help="Sub-products planned and built inside this workspace (plan/products/<slug>/).",
    )
    sc.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_sub = sc.add_subparsers(dest="scope_cmd")
    sc_list = sc_sub.add_parser("list", help="Scopes in dependency order, with task counts.")
    sc_list.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_list.set_defaults(func=cmd_scope)
    sc_show = sc_sub.add_parser("show", help="One scope in detail.")
    sc_show.add_argument("slug")
    sc_show.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_show.set_defaults(func=cmd_scope)
    sc_match = sc_sub.add_parser("match", help="Which scope a command's text names.")
    sc_match.add_argument("text")
    sc_match.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_match.set_defaults(func=cmd_scope)
    sc_resolve = sc_sub.add_parser("resolve", help="Full scope resolution for one command, as JSON.")
    sc_resolve.add_argument("--text", default=None)
    sc_resolve.add_argument("--scope", default=None)
    sc_resolve.add_argument("--session", default=None)
    sc_resolve.add_argument("--remember", action="store_true")
    sc_resolve.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_resolve.set_defaults(func=cmd_scope)
    sc_use = sc_sub.add_parser("use", help="Remember a scope for subsequent commands.")
    sc_use.add_argument("slug")
    sc_use.add_argument("--session", default=None)
    sc_use.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_use.set_defaults(func=cmd_scope)
    sc_clear = sc_sub.add_parser("clear", help="Forget the remembered scope.")
    sc_clear.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_clear.set_defaults(func=cmd_scope)
    sc_new = sc_sub.add_parser("new", help="Create a scope folder.")
    sc_new.add_argument("slug")
    sc_new.add_argument("--name", default=None)
    sc_new.add_argument("--map-id", default=None)
    sc_new.add_argument("--code-dir", default=None)
    sc_new.add_argument("--code-layout", default=None)
    sc_new.add_argument("--type", default=None)
    sc_new.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_new.set_defaults(func=cmd_scope)
    sc_rename = sc_sub.add_parser("rename", help="Rename a scope and every reference to it.")
    sc_rename.add_argument("old")
    sc_rename.add_argument("new")
    sc_rename.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_rename.set_defaults(func=cmd_scope)
    sc_check = sc_sub.add_parser("check", help="Contract, dependency and gate findings across scopes.")
    sc_check.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_check.set_defaults(func=cmd_scope)
    sc_impact = sc_sub.add_parser("impact", help="Who is affected by a change to one contract.")
    sc_impact.add_argument("contract")
    sc_impact.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_impact.set_defaults(func=cmd_scope)
    sc_lock = sc_sub.add_parser("lock", help="Record agreed contract surfaces so a later edit is visible.")
    sc_lock.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_lock.set_defaults(func=cmd_scope)
    sc_discover = sc_sub.add_parser("discover", help="Sub-product workspaces that could be absorbed.")
    sc_discover.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_discover.set_defaults(func=cmd_scope)
    sc_absorb = sc_sub.add_parser("absorb", help="Fold a sub-product workspace into this one as a scope.")
    sc_absorb.add_argument("target", nargs="?")
    sc_absorb.add_argument("--map-id", default=None)
    sc_absorb.add_argument("--slug", default=None)
    sc_absorb.add_argument("--all", action="store_true")
    sc_absorb.add_argument("--merge", action="store_true")
    sc_absorb.add_argument("--dry-run", action="store_true")
    sc_absorb.add_argument("--accept-conflicts", action="store_true")
    sc_absorb.add_argument("--workspace", default=argparse.SUPPRESS)
    sc_absorb.set_defaults(func=cmd_scope)
    sc.set_defaults(func=cmd_scope)

    fg = sub.add_parser("fog", help="Decisions the plan can see coming but cannot yet state.")
    fg.add_argument("--workspace", default=argparse.SUPPRESS)
    fg_sub = fg.add_subparsers(dest="fog_cmd")
    fg_list = fg_sub.add_parser("list", help="Fog and out-of-scope items, with how long each has sat.")
    fg_list.add_argument("--workspace", default=argparse.SUPPRESS)
    fg_list.set_defaults(func=cmd_fog)
    fg_promote = fg_sub.add_parser("promote", help="State a patch of fog as a doubt and clear it.")
    fg_promote.add_argument("index", type=int)
    fg_promote.add_argument("--non-blocking", action="store_true")
    fg_promote.add_argument("--workspace", default=argparse.SUPPRESS)
    fg_promote.set_defaults(func=cmd_fog)
    fg.set_defaults(func=cmd_fog)

    gl = sub.add_parser("glossary", help="The product's own words, and where the plan drifts from them.")
    gl.add_argument("--workspace", default=argparse.SUPPRESS)
    gl_sub = gl.add_subparsers(dest="glossary_cmd")
    for name, helptext in (
        ("list", "Defined terms and any displaced synonyms still in use."),
        ("lint", "Non-zero exit when a displaced synonym is still in use."),
    ):
        gl_obj = gl_sub.add_parser(name, help=helptext)
        gl_obj.add_argument("--workspace", default=argparse.SUPPRESS)
        gl_obj.set_defaults(func=cmd_glossary)
    gl.set_defaults(func=cmd_glossary)

    test_p = sub.add_parser("test", help="Run the configured tests and record the run in the verification ledger.")
    test_p.add_argument("--task", default=None)
    test_p.add_argument("--coverage", action="store_true")
    test_p.add_argument("--impacted", action="store_true", help="Only tests impacted by changed files (needs test.impacted_command).")
    test_p.add_argument("--full", action="store_true", help="Print the whole output, not the summary (counts, first failures, last lines).")
    test_p.add_argument("--workspace", default=argparse.SUPPRESS)
    test_p.set_defaults(func=cmd_test)

    tests_p = sub.add_parser("tests", help="Test selection helpers.")
    tests_sub = tests_p.add_subparsers(dest="tests_cmd", required=True)
    impacted_p = tests_sub.add_parser("impacted", help="Tests that exercise the changed (or given) files.")
    impacted_p.add_argument("files", nargs="*")
    impacted_p.add_argument("--workspace", default=argparse.SUPPRESS)
    impacted_p.set_defaults(func=cmd_tests)

    verify_p = sub.add_parser("verify", help="Verification ledger: is the current source verified, mark a task done.")
    verify_sub = verify_p.add_subparsers(dest="verify_cmd", required=True)
    v_status = verify_sub.add_parser("status", help="Is there a green run for the current source?")
    v_status.add_argument("--task", default=None)
    v_status.add_argument("--json", action="store_true")
    v_status.add_argument("--workspace", default=argparse.SUPPRESS)
    v_status.set_defaults(func=cmd_verify)
    v_done = verify_sub.add_parser("done", help="Mark a task done, citing the green run (or --waiver).")
    v_done.add_argument("task")
    v_done.add_argument("--waiver", default="")
    v_done.add_argument("--override-red", default="", help="With --waiver over a failed run: the user's reason to accept it.")
    v_done.add_argument("--workspace", default=argparse.SUPPRESS)
    v_done.set_defaults(func=cmd_verify)
    v_changed = verify_sub.add_parser("changed", help="Source files changed against HEAD.")
    v_changed.add_argument("--workspace", default=argparse.SUPPRESS)
    v_changed.set_defaults(func=cmd_verify)
    v_stage = verify_sub.add_parser("stage", help="Check one work-chain stage's exit and record it (0 ok, 1 not yet, 2 blocked).")
    v_stage.add_argument("stage")
    v_stage.add_argument("--env", default="", help="deploy: the environment that was deployed.")
    v_stage.add_argument("--evidence", default="", help="A file that proves the stage, newer than the chain start.")
    v_stage.add_argument("--waiver", default="", help="test only: why the tests could not run.")
    v_stage.add_argument("--override-red", default="", help="With --waiver over a failed run: the user's reason to accept it.")
    v_stage.add_argument("--workspace", default=argparse.SUPPRESS)
    v_stage.set_defaults(func=cmd_verify)

    hooks_p = sub.add_parser("hooks", help="Wire Loop hooks into agents with a verified hook format (claude, cursor).")
    hooks_p.add_argument("hooks_cmd", choices=("install", "uninstall", "status"))
    hooks_p.add_argument("--project", default=".")
    hooks_p.add_argument("--host", action="append", dest="hosts")
    hooks_p.add_argument("--dry-run", action="store_true")
    hooks_p.set_defaults(func=cmd_hooks)

    review_p = sub.add_parser("review", help="Send the diff (or a decision) to the configured second provider.")
    review_p.add_argument("--role", choices=("review", "council"), default="review")
    review_p.add_argument("--question", default="")
    review_p.add_argument("--dry-run", action="store_true")
    review_p.add_argument("--workspace", default=argparse.SUPPRESS)
    review_p.set_defaults(func=cmd_review)

    trace_p = sub.add_parser("trace", help="What the current session did and cost: spans, files, tokens, duration.")
    trace_p.add_argument("--trace-id", default=None)
    trace_p.add_argument("--json", action="store_true")
    trace_p.add_argument("--workspace", default=argparse.SUPPRESS)
    trace_p.set_defaults(func=cmd_trace)

    check_p = sub.add_parser("check", help="Executable constraints on the working tree: secrets, tenant scope, diff caps, tests.")
    check_p.add_argument("--json", action="store_true")
    check_p.add_argument("--workspace", default=argparse.SUPPRESS)
    check_p.set_defaults(func=cmd_check)

    probe_p = sub.add_parser("probe", help="Which context-file lines agents actually use, from the trace.")
    probe_p.add_argument("--json", action="store_true")
    probe_p.add_argument("--workspace", default=argparse.SUPPRESS)
    probe_p.set_defaults(func=cmd_probe)

    providers_p = sub.add_parser("providers", help="Which provider review and council run on, and whether it is a second opinion.")
    providers_p.add_argument("--tool", default=None)
    providers_p.add_argument("--json", action="store_true")
    providers_p.add_argument("--workspace", default=argparse.SUPPRESS)
    providers_p.set_defaults(func=cmd_providers)


    plan_check_p = sub.add_parser("plan-check", help="What an implementation plan names that the spec and task never do.")
    plan_check_p.add_argument("--plan", default="", help="File holding the implementation plan.")
    plan_check_p.add_argument("--text", default="", help="The plan as text.")
    plan_check_p.add_argument("--json", action="store_true")
    plan_check_p.add_argument("--workspace", default=argparse.SUPPRESS)
    plan_check_p.set_defaults(func=cmd_plan_check)

    mutation_p = sub.add_parser("mutation", help="Run the configured mutation tool and record the score.")
    mutation_p.add_argument("--task", default=None)
    mutation_p.add_argument("--workspace", default=argparse.SUPPRESS)
    mutation_p.set_defaults(func=cmd_mutation)

    ev = sub.add_parser("eval", help="Eval cases, recorded runs, regressions, error analysis.")
    ev.add_argument("--workspace", default=argparse.SUPPRESS)
    ev.add_argument("--threshold", type=float, default=None)
    ev_sub = ev.add_subparsers(dest="eval_cmd")
    for name, helptext in (("status", "Cases, last score, gate, regressions."),
                           ("cases", "Discovered case ids by suite."),
                           ("analyse", "Write plan/EVAL_ANALYSIS.md from the last run.")):
        obj = ev_sub.add_parser(name, help=helptext)
        obj.add_argument("--workspace", default=argparse.SUPPRESS)
        obj.add_argument("--threshold", type=float, default=None)
        obj.set_defaults(func=cmd_eval)
    ev_rec = ev_sub.add_parser("record", help="Persist a scored run from a JSON results file.")
    ev_rec.add_argument("results")
    ev_rec.add_argument("--model", default="")
    ev_rec.add_argument("--notes", default="")
    ev_rec.add_argument("--workspace", default=argparse.SUPPRESS)
    ev_rec.set_defaults(func=cmd_eval)
    for name, helptext in (("skill", "Skill evals with a no-loss gate: vacuity, lock, gate, allow-removal, run, verdict."),
                           ("routing", "Score Loop's golden routing phrases per recipe and record the run.")):
        obj = ev_sub.add_parser(name, help=helptext, add_help=False)
        obj.add_argument("-h", "--help", action="store_true", dest="skill_help")  # skill_evals prints the help
        obj.add_argument("rest", nargs=argparse.REMAINDER)
        if name == "routing":  # REMAINDER never takes a leading option, so routing's own options are named here
            obj.add_argument("--root", default=None, dest="routing_root")
            obj.add_argument("--json", action="store_true", dest="routing_json")
        obj.set_defaults(func=cmd_eval_skill)
    ev.set_defaults(func=cmd_eval)

    evidence = sub.add_parser("evidence", help="Evidence past its validity window - uncertain, not disproved.")
    evidence.add_argument("--workspace", default=argparse.SUPPRESS)
    evidence.add_argument("--verbose", action="store_true", help="Include undated entries.")
    evidence.add_argument("--today", default=None, help="Evaluate as of a date (YYYY-MM-DD).")
    evidence.set_defaults(func=cmd_evidence)

    fresh = sub.add_parser("fresh", help="Which generated files no longer match their sources.")
    fresh.add_argument("--workspace", default=argparse.SUPPRESS)
    fresh.add_argument("--all", action="store_true", help="List fresh views too.")
    fresh.set_defaults(func=cmd_fresh)

    graph = sub.add_parser("graph", help="How this workspace's records reference each other.")
    graph_sub = graph.add_subparsers(dest="graph_cmd")
    g_check = graph_sub.add_parser("check", help="Validate the graph against the reference model.")
    g_check.add_argument("--verbose", action="store_true")
    g_check.add_argument("--workspace", default=argparse.SUPPRESS)
    g_check.set_defaults(func=cmd_graph)
    for name, helptext in (
        ("stats", "Node and edge counts."),
        ("build", "Rebuild .loop/graph.json and fold this parse into the edge log."),
        ("orphans", "Records nothing references - compaction candidates."),
        ("dangling", "References to IDs no file anywhere defines."),
        ("closed", "Edges no longer asserted, and how they closed."),
    ):
        obj = graph_sub.add_parser(name, help=helptext)
        obj.add_argument("--workspace", default=argparse.SUPPRESS)
        obj.set_defaults(func=cmd_graph)
    g_show = graph_sub.add_parser("show", help="One record and what it links to.")
    g_show.add_argument("node_id")
    g_show.add_argument("--depth", type=int, default=1)
    g_show.add_argument("--workspace", default=argparse.SUPPRESS)
    g_show.set_defaults(func=cmd_graph)
    g_asof = graph_sub.add_parser("as-of", help="What this plan believed on a date (YYYY-MM-DD).")
    g_asof.add_argument("date")
    g_asof.add_argument("--workspace", default=argparse.SUPPRESS)
    g_asof.set_defaults(func=cmd_graph)

    archive = sub.add_parser(
        "archive", help="Compact finished tasks/doubts in place; full detail to plan/archive/."
    )
    archive.add_argument("--workspace", default=argparse.SUPPRESS)
    archive.add_argument("--dry-run", action="store_true", help="Report what would compact.")
    archive.add_argument("--search", default=None, help="Find an archived answer without loading the file.")
    archive.set_defaults(func=cmd_archive)

    # Writing a record in its final shape is what keeps these files bounded. The
    # alternative - free-form prose plus a compactor - is what let DECISIONS.md reach
    # 225KB. `DOUBTS.md` has had `loop doubts add/resolve` from the start and did not.
    write = sub.add_parser("write", help="Add tasks or gates, or change a status: loop write task|gate|status --help.",
                           add_help=False)
    write.add_argument("rest", nargs=argparse.REMAINDER)
    write.set_defaults(func=cmd_write)
    entry = sub.add_parser("entry", help="Print entries by id, find them by their words (--find WORDS), or list "
                                         "what is open (--open).")
    entry.add_argument("ids", nargs="*")
    entry.add_argument("--find", default="", metavar="WORDS",
                       help="List the entries that hold every one of these words, one line each.")
    entry.add_argument("--open", action="store_true",
                       help="What is open: every task not done, gate not passed and question not resolved, one line "
                            "each. With --find: leave out the archive and what a status has finished.")
    entry.add_argument("--kind", default="", choices=["", "decisions", "evidence", "doubts", "tasks", "gates"],
                       help="With --find or --open: only this kind of entry.")
    entry.add_argument("--scope", default="", help="With --find or --open: only this sub-product (`platform`: only "
                                                   "the workspace's own level).")
    entry.add_argument("--workspace", default=argparse.SUPPRESS)
    entry.set_defaults(func=cmd_write)
    worktree = sub.add_parser("worktree", help="A worktree per task at the product's home: loop worktree add|list|remove.",
                              add_help=False)
    worktree.add_argument("rest", nargs=argparse.REMAINDER)
    worktree.set_defaults(func=cmd_worktree)

    def about(parser_obj: argparse.ArgumentParser) -> None:
        parser_obj.add_argument("--task", default=None, help="The open task it is about. Left out: the one task in progress.")
        parser_obj.add_argument("--product", action="store_true", help="It is about the product, not one task.")
        parser_obj.add_argument("--scope", default=None, help="A sub-product, when no task says which.")
    record = sub.add_parser("record", help="Record a decision or evidence finding in its final shape.")
    record_sub = record.add_subparsers(dest="record_cmd", required=True)
    mp = record_sub.add_parser("memory", help="Write a bounded memory bullet; push the overflow now.")
    mp.add_argument("--note", required=True, help="What a future session must know. One sentence.")
    mp.add_argument("--date", dest="on", default=None)
    mp.add_argument("--workspace", default=argparse.SUPPRESS)
    mp.set_defaults(func=cmd_record)

    hp = record_sub.add_parser("handoff", help="Write a bounded handoff entry; push the overflow now.")
    hp.add_argument("--changed", required=True, help="What changed. One or two sentences.")
    hp.add_argument("--blocks", default="", help="What it blocks.")
    hp.add_argument("--next", dest="next_action", default="", help="The next concrete action.")
    hp.add_argument("--command", default="", help="The command that produced it, e.g. /develop-product.")
    hp.add_argument("--date", dest="on", default=None)
    about(hp)
    hp.add_argument("--workspace", default=argparse.SUPPRESS)
    hp.set_defaults(func=cmd_record)

    for kind in ("decision", "evidence"):
        rp = record_sub.add_parser(kind, help=f"Append a schema-shaped {kind}.")
        rp.add_argument("--id", default="", help="Needed where each ledger is its own file; else the next free id.")
        rp.add_argument("--title", default="", help="Needed where each ledger is its own file.")
        rp.add_argument("--claim", required=True, help=f"The {kind} itself. One paragraph.")
        rp.add_argument("--detail", default="", help="Rationale or sourcing. Not kept where the record is one line.")
        rp.add_argument("--date", dest="on", default=None)
        if kind == "decision":
            rp.add_argument("--supersedes", default="")
        else:
            rp.add_argument("--type", dest="source_type", default="")
            rp.add_argument("--confidence", default="")
            rp.add_argument("--source", default="", help="The link or the citation behind the finding.")
        about(rp)
        rp.add_argument("--workspace", default=argparse.SUPPRESS)
        rp.set_defaults(func=cmd_record)

    budget = sub.add_parser(
        "budget", help="Check every canonical state file against its size ceiling."
    )
    budget.add_argument("--workspace", default=argparse.SUPPRESS)
    budget.add_argument("--enforce", action="store_true", help="Rotate dated ledgers back under ceiling.")
    budget.add_argument("--dry-run", action="store_true", help="With --enforce, report without writing.")
    budget.set_defaults(func=cmd_budget)

    reconcile = sub.add_parser(
        "plan-reconcile", help="Reconcile a planning reform across every file it touches."
    )
    rec_sub = reconcile.add_subparsers(dest="reconcile_cmd")
    r_fanout = rec_sub.add_parser("fanout", help="Files a reform of one decision can affect.")
    r_fanout.add_argument("--decision", required=True)
    r_fanout.add_argument("--scope", default=None)
    r_fanout.add_argument("--workspace", default=argparse.SUPPRESS)
    r_fanout.set_defaults(func=cmd_plan_reconcile)
    r_check = rec_sub.add_parser("check", help="Deterministic drift across the plan surface.")
    r_check.add_argument("--scope", default=None)
    r_check.add_argument("--write", action="store_true", help="Also write plan/RECONCILE_REPORT.md.")
    r_check.add_argument("--workspace", default=argparse.SUPPRESS)
    r_check.set_defaults(func=cmd_plan_reconcile)
    r_retire = rec_sub.add_parser("retire", help="Record a dead planning item in plan/RETIRED.md.")
    r_retire.add_argument("--id", dest="rid", required=True)
    r_retire.add_argument("--by", required=True)
    r_retire.add_argument("--reason", required=True)
    r_retire.add_argument("--type", dest="rtype", default="decision")
    r_retire.add_argument("--workspace", default=argparse.SUPPRESS)
    r_retire.set_defaults(func=cmd_plan_reconcile)

    doubts_p = sub.add_parser("doubts", help="Read and update DOUBTS.md deterministically.")
    doubts_sub = doubts_p.add_subparsers(dest="doubts_cmd")

    def doubt_view(parser_obj: argparse.ArgumentParser) -> None:
        parser_obj.add_argument("--scope", default=None, help="Platform plus one sub-product scope.")
        parser_obj.add_argument(
            "--all-scopes", action="store_true", help="Platform plus every sub-product scope."
        )

    d_list = doubts_sub.add_parser("list", help="Open doubts, blocking first.")
    doubt_view(d_list)
    d_list.add_argument("--verbose", action="store_true")
    d_list.add_argument("--workspace", default=argparse.SUPPRESS)
    d_list.set_defaults(func=cmd_doubts)
    for name, helptext in (
        ("ask", "This round of questions: the ones whose prerequisites are settled."),
        ("lint", "Entries whose status contradicts their content."),
        ("counts", "One authoritative count for every command to use."),
    ):
        parser_obj = doubts_sub.add_parser(name, help=helptext)
        doubt_view(parser_obj)
        parser_obj.add_argument("--workspace", default=argparse.SUPPRESS)
        parser_obj.set_defaults(func=cmd_doubts)
    d_quest = doubts_sub.add_parser(
        "questionnaire", help="Write out questions somebody other than the user must answer."
    )
    d_quest.add_argument("recipient", nargs="?", default="")
    doubt_view(d_quest)
    d_quest.add_argument("--workspace", default=argparse.SUPPRESS)
    d_quest.set_defaults(func=cmd_doubts)
    d_resolve = doubts_sub.add_parser("resolve", help="Mark a doubt resolved, recording the answer.")
    d_resolve.add_argument("doubt_id")
    d_resolve.add_argument("answer")
    doubt_view(d_resolve)
    d_resolve.add_argument("--decision", default="", help="DECISIONS.md id to cross-link, e.g. D-014")
    d_resolve.add_argument("--workspace", default=argparse.SUPPRESS)
    d_resolve.set_defaults(func=cmd_doubts)
    d_add = doubts_sub.add_parser("add", help="Record a new question so the next session inherits it.")
    d_add.add_argument("title")
    d_add.add_argument("question")
    doubt_view(d_add)
    d_add.add_argument("--why", default="")
    d_add.add_argument("--default", dest="default_answer", default="")
    d_add.add_argument("--depends-on", default="")
    d_add.add_argument("--ask", default="")
    d_add.add_argument("--non-blocking", action="store_true")
    d_add.add_argument("--options", default="", help="Live options separated by |.")
    d_add.add_argument("--task", default=None, help="The open task it is about. Left out: the one task in progress.")
    d_add.add_argument("--product", action="store_true", help="It is about the product, not one task.")
    d_add.add_argument("--workspace", default=argparse.SUPPRESS)
    d_add.set_defaults(func=cmd_doubts)
    d_defer = doubts_sub.add_parser("defer", help="Mark a doubt deferred, recording why.")
    d_defer.add_argument("doubt_id")
    d_defer.add_argument("reason")
    doubt_view(d_defer)
    d_defer.add_argument("--workspace", default=argparse.SUPPRESS)
    d_defer.set_defaults(func=cmd_doubts)

    feature = sub.add_parser("feature", help="Feature spec folders under plan/features/.")
    feature_sub = feature.add_subparsers(dest="feature_cmd", required=True)
    feat_new = feature_sub.add_parser("new", help="Create numbered feature folder and set active.")
    feat_new.add_argument("title", help='Feature title e.g. "auth login"')
    feat_new.add_argument("--id", default=None)
    feat_new.add_argument("--step", default=None)
    feat_new.add_argument("--force", action="store_true")
    feat_new.set_defaults(func=cmd_feature)
    feat_list_p = feature_sub.add_parser("list", help="List feature folders.")
    feat_list_p.add_argument("--workspace", default=argparse.SUPPRESS)
    feat_list_p.set_defaults(func=cmd_feature)
    feat_converge_p = feature_sub.add_parser("converge", help="Drift check for active feature.")
    feat_converge_p.add_argument("--workspace", default=argparse.SUPPRESS)
    feat_converge_p.set_defaults(func=cmd_feature)

    plan = sub.add_parser(
        "plan-loop",
        help="Compatibility-only plan bootstrap and internal deterministic planning operations.",
    )
    plan.add_argument(
        "tokens",
        nargs="*",
        help='Product idea text, or subcommand: scale, modules, decompose, ultraplan status|next',
    )
    plan.add_argument("--step", default=None, help="Explicit ultraplan step id or exact title.")
    plan.set_defaults(func=cmd_plan)


    research = sub.add_parser("research", help="Search arXiv, Research Square, PubMed, and SSRN.")
    research.add_argument("query", help="Search terms")
    research.add_argument(
        "--source", action="append", dest="sources", choices=("arxiv", "researchsquare", "pubmed", "ssrn")
    )
    research.add_argument("--limit", type=int, default=None)
    research.set_defaults(func=cmd_research)

    auto_agent = sub.add_parser(
        "auto-agent-skills", help="Auto-detect AI-agent-development signals from plan context."
    )
    auto_agent.add_argument("--text", default="", help="Extra context (e.g. user message).")
    auto_agent.add_argument("--write", action="store_true", help="Write plan/AUTO_AGENT_SKILLS.md.")
    auto_agent.set_defaults(func=cmd_auto_agent_skills)

    agent = sub.add_parser("agent", help="AI agent development scaffolding.")
    agent_sub = agent.add_subparsers(dest="agent_cmd", required=True)
    scaffold = agent_sub.add_parser("scaffold", help="Scaffold agent/ skill+tool+eval structure in the workspace.")
    scaffold.add_argument("--force", action="store_true", help="Overwrite existing scaffold files.")
    scaffold.set_defaults(func=cmd_agent_scaffold)

    worker = sub.add_parser("worker", help="Durable, worktree-isolated execution runs.")
    worker_sub = worker.add_subparsers(dest="worker_cmd", required=True)
    worker_spawn = worker_sub.add_parser("spawn", help="Compile a brief, allocate a worktree, and launch one local worker.")
    worker_spawn.add_argument("task_id")
    worker_spawn.add_argument("--kind", choices=("delivery", "research"), default="delivery")
    worker_spawn.add_argument("--repository", required=True)
    worker_spawn.add_argument("--scope", default="")
    worker_spawn.add_argument("--delivery-mode", default="manual")
    worker_spawn.add_argument("--executor", default="unassigned")
    worker_spawn.add_argument("--command-json", required=True, help="JSON array containing the exact process argv.")
    worker_spawn.add_argument("--workspace", default=argparse.SUPPRESS)
    worker_spawn.set_defaults(func=cmd_worker)
    worker_status = worker_sub.add_parser("status", help="Show one run or the registry.")
    worker_status.add_argument("run_id", nargs="?")
    worker_status.add_argument("--workspace", default=argparse.SUPPRESS)
    worker_status.set_defaults(func=cmd_worker)
    for name, helptext in (("events", "Read a run's durable events."), ("stop", "Stop a run and preserve its evidence."), ("teardown", "Release a safely stopped and landed run.")):
        obj = worker_sub.add_parser(name, help=helptext)
        obj.add_argument("run_id")
        obj.add_argument("--workspace", default=argparse.SUPPRESS)
        obj.set_defaults(func=cmd_worker)
    worker_send = worker_sub.add_parser("send", help="Queue a durable steering message."); worker_send.add_argument("run_id"); worker_send.add_argument("message"); worker_send.add_argument("--generation", type=int); worker_send.add_argument("--workspace", default=argparse.SUPPRESS); worker_send.set_defaults(func=cmd_worker)
    worker_ack = worker_sub.add_parser("ack", help="Acknowledge a handled steering message."); worker_ack.add_argument("run_id"); worker_ack.add_argument("name"); worker_ack.add_argument("--generation", type=int, required=True); worker_ack.add_argument("--workspace", default=argparse.SUPPRESS); worker_ack.set_defaults(func=cmd_worker)
    worker_actions = worker_sub.add_parser("actions", help="List durable supervisor actions."); worker_actions.add_argument("--workspace", default=argparse.SUPPRESS); worker_actions.set_defaults(func=cmd_worker)
    worker_ack_action = worker_sub.add_parser("ack-action"); worker_ack_action.add_argument("action_id"); worker_ack_action.add_argument("--workspace", default=argparse.SUPPRESS); worker_ack_action.set_defaults(func=cmd_worker)
    worker_heartbeat = worker_sub.add_parser("heartbeat"); worker_heartbeat.add_argument("run_id"); worker_heartbeat.add_argument("--generation", type=int, required=True); worker_heartbeat.add_argument("--summary", default="alive"); worker_heartbeat.add_argument("--workspace", default=argparse.SUPPRESS); worker_heartbeat.set_defaults(func=cmd_worker)
    worker_liveness = worker_sub.add_parser("liveness"); worker_liveness.add_argument("run_id"); worker_liveness.add_argument("--wedge-after", type=int, default=900); worker_liveness.add_argument("--workspace", default=argparse.SUPPRESS); worker_liveness.set_defaults(func=cmd_worker)
    worker_relaunch = worker_sub.add_parser("relaunch"); worker_relaunch.add_argument("run_id"); worker_relaunch.add_argument("--workspace", default=argparse.SUPPRESS); worker_relaunch.set_defaults(func=cmd_worker)
    validation_start = worker_sub.add_parser("validation-start"); validation_start.add_argument("run_id"); validation_start.add_argument("--validator", required=True); validation_start.add_argument("--workspace", default=argparse.SUPPRESS); validation_start.set_defaults(func=cmd_worker)
    validation_submit = worker_sub.add_parser("validation-submit"); validation_submit.add_argument("run_id"); validation_submit.add_argument("--verdict", choices=("pass", "fail"), required=True); validation_submit.add_argument("--spec", required=True); validation_submit.add_argument("--standards", required=True); validation_submit.add_argument("--workspace", default=argparse.SUPPRESS); validation_submit.set_defaults(func=cmd_worker)
    research_record = worker_sub.add_parser("research-record"); research_record.add_argument("run_id"); research_record.add_argument("--report", required=True); research_record.add_argument("--citations-json", required=True); research_record.add_argument("--decisions-json", default="[]"); research_record.add_argument("--workspace", default=argparse.SUPPRESS); research_record.set_defaults(func=cmd_worker)
    research_reconcile = worker_sub.add_parser("research-reconcile"); research_reconcile.add_argument("run_id"); research_reconcile.add_argument("--evidence-log", required=True); research_reconcile.add_argument("--workspace", default=argparse.SUPPRESS); research_reconcile.set_defaults(func=cmd_worker)
    github_evidence = worker_sub.add_parser("github-evidence"); github_evidence.add_argument("run_id"); github_evidence.add_argument("--pr", required=True); github_evidence.add_argument("--workspace", default=argparse.SUPPRESS); github_evidence.set_defaults(func=cmd_worker)
    merge_ready = worker_sub.add_parser("merge-ready"); merge_ready.add_argument("run_id"); merge_ready.add_argument("--workspace", default=argparse.SUPPRESS); merge_ready.set_defaults(func=cmd_worker)
    approval_help = "Optional: the act- id of the approved parked merge (the first run parks one; loop pending approve <id>)."
    merge_local = worker_sub.add_parser("merge-local"); merge_local.add_argument("run_id"); merge_local.add_argument("--target", required=True); merge_local.add_argument("--approval", default="", help=approval_help); merge_local.add_argument("--workspace", default=argparse.SUPPRESS); merge_local.set_defaults(func=cmd_worker)
    merge_github = worker_sub.add_parser("merge-github"); merge_github.add_argument("run_id"); merge_github.add_argument("--pr", required=True); merge_github.add_argument("--approval", default="", help=approval_help); merge_github.add_argument("--workspace", default=argparse.SUPPRESS); merge_github.set_defaults(func=cmd_worker)
    reconcile_product = worker_sub.add_parser("reconcile-product"); reconcile_product.add_argument("run_id"); reconcile_product.add_argument("--tasks", required=True); reconcile_product.add_argument("--gates", required=True); reconcile_product.add_argument("--workspace", default=argparse.SUPPRESS); reconcile_product.set_defaults(func=cmd_worker)
    compatibility = worker_sub.add_parser("compatibility"); compatibility.add_argument("--output", required=True); compatibility.add_argument("--workspace", default=argparse.SUPPRESS); compatibility.set_defaults(func=cmd_worker)
    enqueue = worker_sub.add_parser("enqueue", help="Queue a compiled task for quota-aware dispatch."); enqueue.add_argument("task_id"); enqueue.add_argument("--repository", required=True); enqueue.add_argument("--command-json", required=True); enqueue.add_argument("--kind", choices=("delivery", "research"), default="delivery"); enqueue.add_argument("--title", default=""); enqueue.add_argument("--acceptance-json", default="[]"); enqueue.add_argument("--scope", default=""); enqueue.add_argument("--delivery-mode", default="local-only"); enqueue.add_argument("--executor", default="unassigned"); enqueue.add_argument("--priority", type=int, default=100); enqueue.add_argument("--depends-on-json", default="[]"); enqueue.add_argument("--workspace", default=argparse.SUPPRESS); enqueue.set_defaults(func=cmd_worker)
    for name, helptext in (("queue", "Show durable queued dispatch requests."), ("dispatch", "Run one reconcile and dispatch tick."), ("supervisor-start", "Start the persistent local supervisor."), ("supervisor-status", "Show persistent supervisor state."), ("supervisor-stop", "Stop the persistent local supervisor."), ("supervisor-tick", "Run one supervisor tick without a daemon.")):
        obj = worker_sub.add_parser(name, help=helptext); obj.add_argument("--workspace", default=argparse.SUPPRESS); obj.set_defaults(func=cmd_worker)

    run_p = sub.add_parser("run", help="Start one scheduled job unattended (exit 0 done, 1 not yet, 2 parked or blocked, 3 refused).")
    run_p.add_argument("job")
    run_p.add_argument("--dry-run", action="store_true", help="Check everything and write the report; start nothing.")
    run_p.add_argument("--once", action="store_true", help="Run a job that is still off, with someone watching (the supervised first run).")
    run_p.add_argument("--host", default=None, help="What fired the run (github-actions, cron, ...); recorded only.")
    run_p.add_argument("--workspace", default=argparse.SUPPRESS)
    run_p.set_defaults(func=cmd_run)
    run_stop = sub.add_parser("run-stop", help="Inside an unattended run: record why the agent stopped.")
    run_stop.add_argument("--reason", required=True, help="terminus, or the Stop Condition: SC1 ... SC6.")
    run_stop.add_argument("--note", default="", help="One line.")
    run_stop.add_argument("--workspace", default=argparse.SUPPRESS)
    run_stop.set_defaults(func=cmd_run_stop)
    runs_p = sub.add_parser("runs", help="Scheduled runs: ended, running, and lost (started, never reported).")
    runs_p.add_argument("--since", default=None, help="YYYY-MM-DD")
    runs_p.add_argument("--json", action="store_true")
    runs_p.add_argument("--workspace", default=argparse.SUPPRESS)
    runs_p.set_defaults(func=cmd_runs)
    schedule = sub.add_parser("schedule", help="plan/SCHEDULES.json: check, list, init, render a host's setup, off|on [job], reset <job>.")
    schedule_sub = schedule.add_subparsers(dest="schedule_cmd", required=True)
    for name, helptext in (("check", "Validate plan/SCHEDULES.json (exit 2 on problems)."), ("list", "Jobs, next fire and breaker state.")):
        obj = schedule_sub.add_parser(name, help=helptext); obj.add_argument("--json", action="store_true"); obj.add_argument("--workspace", default=argparse.SUPPRESS); obj.set_defaults(func=cmd_schedule)
    obj = schedule_sub.add_parser("init", help="Write plan/SCHEDULES.json from the template, every job off."); obj.add_argument("--workspace", default=argparse.SUPPRESS); obj.set_defaults(func=cmd_schedule)
    obj = schedule_sub.add_parser("render", help="Print a host's setup for one job; installs nothing."); obj.add_argument("--host", default=None); obj.add_argument("job"); obj.add_argument("--workspace", default=argparse.SUPPRESS); obj.set_defaults(func=cmd_schedule)
    for name, helptext in (("off", "No job: the kill switch. A job: turn it off."), ("on", "No job: clear the kill switch. A job: turn it on after a dry run.")):
        obj = schedule_sub.add_parser(name, help=helptext); obj.add_argument("job", nargs="?"); obj.add_argument("--workspace", default=argparse.SUPPRESS); obj.set_defaults(func=cmd_schedule)
    obj = schedule_sub.add_parser("reset", help="Zero a job's breaker."); obj.add_argument("job"); obj.add_argument("--workspace", default=argparse.SUPPRESS); obj.set_defaults(func=cmd_schedule)

    return parser


EVAL_SKILL_FORM = ("refused: name the subcommand first: loop eval skill <vacuity|lock|gate|allow-removal|run|verdict> "
                   "[options], e.g. loop eval skill gate --repo <repo>")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args, extra = parser.parse_known_args(argv)
    if extra:
        # `loop eval skill --repo . gate`: an option before the subcommand never reaches skill_evals, whose options
        # follow its subcommand, so say the right form instead of "unrecognized arguments: --repo"
        if getattr(args, 'func', None) is cmd_eval_skill and getattr(args, 'eval_cmd', None) == 'skill':
            print(EVAL_SKILL_FORM, file=sys.stderr)
            return 2
        parser.error(f"unrecognized arguments: {' '.join(extra)}")
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
