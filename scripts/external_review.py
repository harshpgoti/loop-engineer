#!/usr/bin/env python3
"""Run review or council on the second provider `loop.config.yml` names - actually run it.

`providers.py` says which provider; this sends the work there. A reviewer on the builder's
own model favours its own output (Panickssery et al., NeurIPS 2024), and model
heterogeneity is what improves debate and review (arXiv:2502.08788).

- `loop review` sends the diff, the active task's acceptance list and `CONTEXT.md` - never
  the conversation that produced the change - to `review.command`, and writes the reply to
  `plan/REVIEW.md`.
- `loop review --role council --question "<decision>"` sends one decision, its recorded
  options and the plan excerpt to `council.command`, and writes `plan/COUNCIL_EXTERNAL.md`.

Sending code to another provider is an external action, so it runs only when the command
is configured - that configuration is the consent - and never when a credential value is
in what would be sent. The run is recorded in the verification ledger as kind `review`.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

sys.path.insert(0, str(Path(__file__).resolve().parent))

MAX_PROMPT = 200_000

REVIEW_INSTRUCTIONS = """You are an independent code reviewer. You did not write this change.
Review it on two separate axes and never merge them:
- Spec: does the change do what each acceptance line asks? Quote the line.
- Standards: is it built the way CONTEXT.md says this repository builds things?
A HIGH or CRITICAL finding must come with executable evidence - a failing test or a command
whose output shows the problem. Without that, report it as LOW. Try to refute each finding
before you report it. Report gaps that affect correctness or the stated requirements only.
End with one line: Approve, Warning, or Block."""

COUNCIL_INSTRUCTIONS = """You are an outside member of a product council on a different model.
Argue the decision below on its merits: the strongest case for each option, the strongest
dissent, what evidence would change the recommendation. End with one line: the option you
recommend and your confidence (low, medium, high)."""


class ReviewError(RuntimeError):
    pass


def _read(path: Path, limit: int = 40_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")[:limit] if path.is_file() else ""
    except OSError:
        return ""


def review_prompt(workspace: Path) -> str:
    import verification

    root = verification.code_root(workspace)
    top = verification._git_top(root)
    diff = verification._git(top, "diff", "HEAD").stdout if top else ""
    if top:
        tracked = set(verification._git(top, "ls-files").stdout.splitlines())
        for rel in verification.changed_files(workspace):
            if rel not in tracked:
                diff += f"\n--- new file: {rel}\n{_read(top / rel, 20_000)}"
    task_block = ""
    try:
        from task_context import active_task, parse_tasks

        tasks = parse_tasks(workspace)
        task = active_task(tasks) or next((t for t in tasks if str(t.get("status")) in ("review", "verifying")), None)
        if task:
            acceptance = task.get("acceptance") or []
            task_block = f"Task {task['id']}: {task.get('title', '')}\nAcceptance:\n" + "\n".join(f"- {a}" for a in acceptance)
    except Exception as _degraded_exc:  # noqa: BLE001 - review still has the diff
        _degraded_note("external_review.review_prompt", _degraded_exc)
        pass
    return (f"{REVIEW_INSTRUCTIONS}\n\n{_evidence_block(workspace)}\n\n## Task\n{task_block or '(no active task found)'}\n\n"
            f"## CONTEXT.md\n{_read(workspace / 'CONTEXT.md')}\n\n## Diff\n{diff}")[:MAX_PROMPT]


def _evidence_block(workspace: Path) -> str:
    """The evidence bundle for the current source, read first (F2): `loop bundle write` made it, and the
    review stage counts a verdict only once it exists."""
    head = "## Evidence bundle (read it first; a missing proof in it is a finding)\n"
    try:
        import bundle

        fingerprint = bundle.fingerprint(workspace)
        path = bundle.bundle_path(workspace, bundle.chain_id(workspace, None, fingerprint))
        footer = bundle.read_footer(path)
        if footer and footer["fingerprint"] == fingerprint:
            return head + _read(path)
    except Exception as _degraded_exc:  # noqa: BLE001 - review still has the diff
        _degraded_note("external_review.review_prompt", _degraded_exc)
    return head + "(none for this source: `loop bundle write` makes it)"


def council_prompt(workspace: Path, question: str) -> str:
    options = ""
    try:
        import doubts

        contested = [d for d in doubts.parse(workspace) if d.is_open and len(d.options) >= 2]
        options = "\n".join(f"- {d.id}: {d.question or d.title} Options: {' | '.join(d.options)}" for d in contested)
    except Exception as _degraded_exc:  # noqa: BLE001
        _degraded_note("external_review.council_prompt", _degraded_exc)
        pass
    return (f"{COUNCIL_INSTRUCTIONS}\n\n## Decision\n{question}\n\n## Recorded options\n{options or '(none recorded)'}\n\n"
            f"## Plan excerpt\n{_read(workspace / 'plan' / 'main_plan.md', 20_000)}")[:MAX_PROMPT]


def _report_body(stdout: str, stderr: str) -> str:
    """The provider's stderr first, in its own section, then its stdout.

    The verdict is the last line of the provider's stdout, and the work chain reads
    the report's last line, so a provider that logs to stderr must not bury it.
    """
    parts = [f"## Provider stderr\n\n{stderr.strip()}"] if stderr.strip() else []
    if stdout.strip():
        parts.append(stdout.strip())
    return "\n\n".join(parts)


def run(workspace: Path, *, role: str = "review", question: str = "", timeout: int = 900) -> dict:
    import providers
    import verification
    from safeguard_hook import SECRET_VALUES

    configured = providers.provider(workspace, role)
    if not configured["command"]:
        raise ReviewError(f"no `{role}.command` configured - set it in loop.config.yml (see loop.config.example.yml)")
    if role == "council" and not question.strip():
        raise ReviewError("council needs --question \"<the decision>\"")
    prompt = council_prompt(workspace, question) if role == "council" else review_prompt(workspace)
    for label, pattern in SECRET_VALUES:
        if pattern.search(prompt):
            raise ReviewError(f"refusing to send a {label} to an external provider - remove it first")
    started = time.monotonic()
    try:
        proc = subprocess.run(configured["command"], shell=True, cwd=verification.code_root(workspace), input=prompt,
                              capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
        code, output = proc.returncode, _report_body(proc.stdout or "", proc.stderr or "")
    except subprocess.TimeoutExpired:
        code, output = 124, f"timeout after {timeout}s"
    target = workspace / "plan" / ("COUNCIL_EXTERNAL.md" if role == "council" else "REVIEW.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    relationship = providers.relationship(workspace, role)
    target.write_text(f"# {'Council' if role == 'council' else 'Review'} - {configured['provider']} ({relationship})\n\n{output.strip()}\n",
                      encoding="utf-8")
    entry = verification.record(workspace, kind="review", command=configured["command"], exit_code=code,
                                duration_s=time.monotonic() - started, output_tail=output,
                                extra={"role": role, "provider": configured["provider"], "report": str(target)})
    return {"record": entry, "report": str(target), "provider": configured["provider"], "exit_code": code}


def main(argv: list[str] | None = None) -> int:
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(description="Run review or council on the configured second provider.")
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--role", choices=("review", "council"), default="review")
    parser.add_argument("--question", default="")
    parser.add_argument("--dry-run", action="store_true", help="Print the prompt size and stop.")
    args = parser.parse_args(argv)
    workspace = resolve_workspace(args.workspace)
    if args.dry_run:
        prompt = council_prompt(workspace, args.question) if args.role == "council" else review_prompt(workspace)
        print(f"{args.role}: prompt is {len(prompt):,} characters")
        return 0
    try:
        result = run(workspace, role=args.role, question=args.question)
    except ReviewError as exc:
        print(f"review: {exc}", file=sys.stderr)
        return 2
    print(f"{args.role}: {result['provider']} exit {result['exit_code']} -> {result['report']}")
    return 0 if result["exit_code"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
