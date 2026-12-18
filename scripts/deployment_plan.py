#!/usr/bin/env python3
"""Create or refresh DEPLOYMENT_PLAN.md from product decisions and open deployment questions."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from deployment_topics import TOPICS, find_topic_value
from workspace_utils import (
    append_session_log,
    bullet,
    extract_line,
    load_template,
    read_text,
    render_template as render,
    resolve_workspace,
)


STATE_FILES = [
    "main_plan.md",
    "DECISIONS.md",
    "DOUBTS.md",
    "MEMORY.md",
    "GATES.yml",
    "plan/PROD-GAP.md",
    "RELEASE_CHECK.md",
]


FULL_FILE = 2_000_000


def collect_corpus(workspace: Path) -> dict[str, str]:
    from memory_paths import main_plan_file, memory_file

    corpus: dict[str, str] = {}
    corpus["main_plan.md"] = read_text(main_plan_file(workspace))
    corpus["MEMORY.md"] = read_text(memory_file(workspace))
    for rel in ("DECISIONS.md", "DOUBTS.md", "EVIDENCE_LOG.md", "HANDOFF.md"):
        corpus[rel] = read_text(workspace / rel)
    step_text: list[str] = []
    plan_dir = workspace / "plan"
    if plan_dir.exists():
        for step in sorted(plan_dir.glob("step_*.md")):
            step_text.append(read_text(step, 4000))
    corpus["plan/step_*.md"] = "\n\n".join(step_text)
    return corpus


def doubt_exists(doubt_id: str, doubts_text: str) -> bool:
    return doubt_id.lower() in doubts_text.lower()


def append_open_doubts(workspace: Path, open_topics: list) -> None:
    if not open_topics:
        return
    doubts_path = workspace / "DOUBTS.md"
    from loop_write import uses_record

    if uses_record(doubts_path):
        # One record: each question is one line in the scope's own list. `add` leaves out one that is there already.
        from doubts import add

        for topic in open_topics:
            add(workspace, title=topic.label, question=topic.question, doubt_id=topic.doubt_id, task="-",
                why="Production deployment, infrastructure, and release planning depend on it.",
                default="Record as TBD in `main_plan.md`, `DEPLOYMENT_PLAN.md`, and do not assume a cloud or LLM vendor.")
        return
    # The whole file, because this is a dedupe decision. Reading 8,000 chars of a
    # 25,959-char DOUBTS.md meant any DQ-DEP entry past the cut looked absent and got
    # re-asked and re-appended - the file grows, the cut stays, and it repeats.
    existing = read_text(doubts_path, FULL_FILE)
    additions: list[str] = []
    for topic in open_topics:
        if doubt_exists(topic.doubt_id, existing):
            continue
        additions.append(
            f"\n### {topic.doubt_id}: {topic.label}\n"
            f"- **Status:** open\n"
            f"- **Question:** {topic.question}\n"
            f"- **Why it matters:** Production deployment, infrastructure, and release planning depend on it.\n"
            f"- **Default if unavailable:** Record as TBD in `main_plan.md`, `DEPLOYMENT_PLAN.md`, and do not assume a cloud or LLM vendor.\n"
        )
    if additions:
        from loop_write import append

        append(doubts_path, "\n## Deployment Questions\n" + "".join(additions))


def append_handoff_note(workspace: Path, open_count: int, source: str = "loop") -> None:
    """Hand the questions only the user can answer to the next session, once. With none open there is no news."""
    news = "Deployment questions still need user input"
    from loop_write import new_layout

    # One record: the questions are lines in it, and session start shows what is open. A note would only repeat them.
    if not open_count or new_layout(workspace) or news in read_text(workspace / "HANDOFF.md"):
        return
    from records import add_handoff

    add_handoff(
        workspace,
        changed=news,
        blocks=f"{open_count} question(s): **Open Questions For User** in `DEPLOYMENT_PLAN.md`, and `DOUBTS.md`",
        next_action="Ask the user directly for unresolved cloud, LLM, and deployment choices",
        command=source,
    )


def analyze(workspace: Path, source: str = "loop") -> str:
    corpus = collect_corpus(workspace)
    main_plan = corpus.get("main_plan.md", "")

    product_name = extract_line(main_plan, "- **Name", "Uninitialized")
    confirmed: list[str] = []
    open_questions: list[str] = []
    values: dict[str, str] = {}

    for topic in TOPICS:
        value, value_source = find_topic_value(topic, corpus)
        if value:
            values[topic.key] = value
            values[f"{topic.key}_source"] = f"`{value_source}`"
            confirmed.append(f"**{topic.label}:** {value} (from `{value_source}`)")
        else:
            values[topic.key] = "TBD"
            values[f"{topic.key}_source"] = "Unresolved"
            open_questions.append(f"**{topic.label}:** {topic.question}")

    open_topics = [topic for topic in TOPICS if values[topic.key] == "TBD"]
    append_open_doubts(workspace, open_topics)

    plan_status = "READY FOR REVIEW" if not open_topics else "NEEDS USER INPUT"
    summary = (
        "Generated deployment plan draft from existing product decisions and planning files. "
        f"Reused {len(confirmed)} decision(s). "
        f"{len(open_topics)} question(s) still need user confirmation."
        if open_topics
        else "Generated deployment plan draft. All tracked deployment questions currently have a recorded answer."
    )

    user_actions = open_questions.copy()
    if confirmed:
        user_actions.insert(
            0,
            "Review reused decisions below and confirm they are still correct. Tell the agent if any should change.",
        )

    content = render(
        load_template("deployment_plan.template.md"),
        {
            "UPDATED_DATE": date.today().isoformat(),
            "PRODUCT_NAME": product_name,
            "PLAN_STATUS": plan_status,
            "EXECUTIVE_SUMMARY": summary,
            "CONFIRMED_DECISIONS": bullet(confirmed) if confirmed else "- None yet. Ask the user for cloud, LLM, and deployment choices.",
            "CLOUD_PROVIDER": values.get("cloud_provider", "TBD"),
            "CLOUD_PROVIDER_SOURCE": values.get("cloud_provider_source", "Unresolved"),
            "CLOUD_STRATEGY": values.get("cloud_strategy", "TBD"),
            "CLOUD_STRATEGY_SOURCE": values.get("cloud_strategy_source", "Unresolved"),
            "REGIONS": values.get("regions", "TBD"),
            "REGIONS_SOURCE": values.get("regions_source", "Unresolved"),
            "COMPUTE_MODEL": values.get("compute_model", "TBD"),
            "COMPUTE_MODEL_SOURCE": values.get("compute_model_source", "Unresolved"),
            "DATABASE_HOSTING": values.get("database_hosting", "TBD"),
            "DATABASE_HOSTING_SOURCE": values.get("database_hosting_source", "Unresolved"),
            "LLM_PROVIDER": values.get("llm_provider", "TBD"),
            "LLM_PROVIDER_SOURCE": values.get("llm_provider_source", "Unresolved"),
            "LLM_MODELS": values.get("llm_models", "TBD"),
            "LLM_MODELS_SOURCE": values.get("llm_models_source", "Unresolved"),
            "EMBEDDING_MODEL": values.get("embedding_model", "TBD"),
            "EMBEDDING_MODEL_SOURCE": values.get("embedding_model_source", "Unresolved"),
            "AGENT_RUNTIME": values.get("agent_runtime", "TBD"),
            "AGENT_RUNTIME_SOURCE": values.get("agent_runtime_source", "Unresolved"),
            "ENVIRONMENTS": bullet(
                [
                    "Development: local or shared dev environment",
                    "Staging: required before production; use synthetic data until sensitive-data gates pass",
                    "Production: gated by `G-RELEASE-01` and `loop release-check`",
                ]
            ),
            "CICD_PLAN": bullet(
                [
                    f"CI/CD platform: {values.get('cicd_platform', 'TBD')}",
                    "Run tests, lint, typecheck, security scans before deploy",
                    "Deploy to staging first, then production with smoke tests",
                ]
            ),
            "SECRETS_AND_CONFIG": bullet(
                [
                    f"Secrets management: {values.get('secrets_management', 'TBD')}",
                    "Use `.env.example` for non-secret config documentation",
                    "Never commit real credentials or customer secrets",
                ]
            ),
            "OBSERVABILITY": bullet(
                [
                    "Add health checks and basic request/error metrics",
                    "Log deployment version and rollback target",
                    "Define on-call or alert path before production launch",
                ]
            ),
            "ROLLBACK_PLAN": bullet(
                [
                    "Keep previous release artifact available",
                    "Document rollback command and database migration rollback rules",
                    "Run smoke tests after rollback",
                ]
            ),
            "PRE_DEPLOY_CHECKLIST": bullet(
                [
                    "`loop release-check` has no unresolved blockers",
                    "`plan/PROD-GAP.md` has no unresolved P0 launch blockers",
                    "Production secrets and cloud accounts are provisioned",
                    "Monitoring and rollback steps are documented",
                ]
            ),
            "OPEN_QUESTIONS": bullet(open_questions) if open_questions else "- None. Confirm reused decisions with the user.",
            "USER_ACTIONS": bullet(user_actions),
            "SOURCE_FILES": bullet([f"`{item}`" for item in STATE_FILES]),
        },
    )

    append_handoff_note(workspace, len(open_topics), source=source)
    return content


def main() -> int:
    parser = argparse.ArgumentParser(description="Write DEPLOYMENT_PLAN.md for a product workspace.")
    parser.add_argument("--workspace", default=None, help="Product workspace path.")
    parser.add_argument("--source", default="loop", help="Source label for handoff/session notes.")
    args = parser.parse_args()

    workspace = resolve_workspace(args.workspace)
    output = workspace / "DEPLOYMENT_PLAN.md"
    output.write_text(analyze(workspace, source=args.source), encoding="utf-8")
    append_session_log(
        workspace,
        f"Deployment plan updated ({args.source})",
        ["Updated `DEPLOYMENT_PLAN.md`."],
    )
    print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
