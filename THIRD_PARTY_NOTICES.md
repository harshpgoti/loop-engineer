# Third-Party Notices

Loop Engineering OS adapted methods from three MIT-licensed projects, pstack, gbrain and gstack-evals. The adapted
text was rewritten in Loop's voice: Loop took method steps and short rules, not whole files. No source scripts,
hooks or install steps are shipped. All three MIT notices follow in full, as the licence requires.

Each adapted `SKILL.md` names its source in `metadata.origin`. A reference file that reuses substantial source
text ends with a credit line that points here. Rule-sized merges written in Loop's own words are covered by this
file alone.

## pstack

- Source: `cursor/plugins` (https://github.com/cursor/plugins) at commit `e8c120c`, path `pstack/`.
- Copyright (c) 2026 Lauren Tan
- Licence: MIT, full text below.

```text
MIT License

Copyright (c) 2026 Lauren Tan

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## gbrain

- Source: `garrytan/gbrain` (https://github.com/garrytan/gbrain) at commit `fed2c62b`.
- Copyright (c) 2026 Garry Tan
- Licence: MIT, full text below.

```text
MIT License

Copyright (c) 2026 Garry Tan

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## gstack-evals

- Source: `garrytan/gstack-evals` (https://github.com/garrytan/gstack-evals) at commit `61f88c16`.
- Copyright (c) 2026 Garry Tan
- Licence: MIT, full text below.
- Adapted in `scripts/skill_evals.py` (`loop eval skill`, F4 in `docs/FACTORY.md`): cases that must fail on an
  empty answer, the keyless no-loss gate over a skill's hard-rule lines, and the arms, trials and verdict codes
  of a paid run, rewritten in Loop's own code.

```text
MIT License

Copyright (c) 2026 Garry Tan

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Adapted source paths

Each row names a source file Loop read and the Loop files that adapted it. "Pattern only" means the source skill
itself was not imported (Section 6 of the import plan skipped it); Loop took one idea and rewrote it.

### pstack

Paths are relative to the root of `cursor/plugins` at `e8c120c`.

| Source path | Adapted in | Note |
|---|---|---|
| `pstack/agents/comment-sicko.md` | `skills/comment-analyzer/SKILL.md` |  |
| `pstack/automations/benny/skills/reproduce-and-fix-issues/SKILL.md` | `skills/issue-triage/SKILL.md`, `skills/diagnose-loop/repro-and-verify.md`, `skills/safeguard/SKILL.md`, `skills/qa-validation/SKILL.md`, `skills/autonomous-agent-harness/durable-execution.md`, `skills/autonomous-agent-harness/SKILL.md`, `skills/diagnose-loop/SKILL.md` |  |
| `pstack/automations/benny/skills/reproduce-and-fix-issues/references/control-adapter.md` | `skills/app-driver/SKILL.md` |  |
| `pstack/automations/benny/skills/reproduce-and-fix-issues/references/verify-existing-fix.md` | `skills/diagnose-loop/repro-and-verify.md` |  |
| `pstack/automations/benny/skills/setup-benny/SKILL.md` | `skills/autonomous-agent-harness/durable-execution.md`, `skills/autonomous-agent-harness/SKILL.md`, `skills/upgrade-loop-engineer/SKILL.md` | pattern only; the source is not imported |
| `pstack/automations/benny/skills/triage-issue-reports/SKILL.md` | `skills/issue-triage/SKILL.md`, `skills/safeguard/SKILL.md`, `skills/autonomous-agent-harness/durable-execution.md`, `skills/autonomous-agent-harness/SKILL.md` |  |
| `pstack/automations/benny/templates/configuration.example.yaml` | `skills/issue-triage/SKILL.md` | run budgets (repro 60 minutes, fix 90) |
| `pstack/docs/guide/07-overnight.md` | `skills/loop-engine/unattended.md`, `skills/continuous-agent-loop/SKILL.md`, `skills/status/SKILL.md`, `skills/loop-engine/SKILL.md` |  |
| `pstack/skills/architect/SKILL.md` | `skills/implementation-planner/SKILL.md` |  |
| `pstack/skills/arena/SKILL.md` | `skills/arena/SKILL.md` |  |
| `pstack/skills/automate-me/SKILL.md` | `skills/conversation-analyzer/mining-and-filters.md`, `skills/conversation-analyzer/SKILL.md` |  |
| `pstack/skills/benchmark-checklist/SKILL.md` | `skills/performance-optimizer/benchmark-checklist.md`, `skills/latency-critical-systems/SKILL.md`, `skills/performance-optimizer/SKILL.md` | latency-critical-systems points to the checklist |
| `pstack/skills/blast-radius/SKILL.md` | `skills/blast-radius/SKILL.md`, `skills/code-reviewer/SKILL.md`, `docs/shared/pre-report-gate.md` |  |
| `pstack/skills/correct/SKILL.md` | `skills/hookify-rules/enforcement-ladder.md`, `skills/hookify-rules/SKILL.md` |  |
| `pstack/skills/create-formal-verification-skill/SKILL.md` | `skills/tdd/SKILL.md`, `skills/loop-design-check/SKILL.md` |  |
| `pstack/skills/create-verification-skill/SKILL.md` | `skills/app-driver/SKILL.md` |  |
| `pstack/skills/figure-it-out/SKILL.md` | `docs/shared/keep-or-revert-loop.md`, `skills/agentic-engineering/SKILL.md`, `skills/plan-loop/phases/task-compiler.md` |  |
| `pstack/skills/how/SKILL.md` | `skills/ask-loop/answer-modes.md`, `skills/ask-loop/SKILL.md` |  |
| `pstack/skills/interrogate/SKILL.md` | `skills/blast-radius/SKILL.md` |  |
| `pstack/skills/ketchup/SKILL.md` | `skills/status/SKILL.md` |  |
| `pstack/skills/maintain-formal-verification-skill/SKILL.md` | `skills/living-docs-governance/verification-drift.md`, `skills/living-docs-governance/SKILL.md` |  |
| `pstack/skills/maintain-verification-skill/SKILL.md` | `skills/living-docs-governance/verification-drift.md`, `skills/app-driver/SKILL.md`, `skills/living-docs-governance/SKILL.md` |  |
| `pstack/skills/no-comments/SKILL.md` | `skills/comment-analyzer/SKILL.md`, `skills/code-simplifier/SKILL.md`, `skills/code-simplifier/refactor-protocol.md` |  |
| `pstack/skills/no-prose/SKILL.md` | `skills/hookify-rules/enforcement-ladder.md`, `skills/agent-eval/eval-design.md`, `skills/revise-skill/skill-quality.md`, `skills/agent-eval/SKILL.md`, `skills/hookify-rules/SKILL.md`, `skills/revise-skill/SKILL.md` |  |
| `pstack/skills/poteto-help/references/prompting.md` | `docs/LE_ONBOARDING.md` |  |
| `pstack/skills/poteto-mode/SKILL.md` | `docs/shared/concise-output.md` |  |
| `pstack/skills/poteto-mode/playbooks/authoring-a-skill.md` | `skills/revise-skill/skill-quality.md`, `skills/revise-skill/SKILL.md`, `skills/skill-scout/SKILL.md`, `skills/skill-scout/build-gate.md` |  |
| `pstack/skills/poteto-mode/playbooks/autonomous-run.md` | `skills/loop-engine/unattended.md`, `skills/continuous-agent-loop/SKILL.md`, `docs/shared/keep-or-revert-loop.md`, `skills/loop-engine/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/autopilot-full.md` | `skills/cicd-release/SKILL.md` | one line; pattern only; the source is not imported |
| `pstack/skills/poteto-mode/playbooks/autopilot-stack.md` | `skills/develop-product/SKILL.md` | one line; pattern only; the source is not imported |
| `pstack/skills/poteto-mode/playbooks/babysit.md` | `skills/loop-engine/unattended.md`, `skills/cicd-release/SKILL.md`, `skills/code-reviewer/SKILL.md`, `skills/loop-engine/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/bug-fix.md` | `skills/diagnose-loop/fix-discipline.md`, `skills/diagnose-loop/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/eval.md` | `docs/shared/keep-or-revert-loop.md`, `skills/agent-eval/eval-design.md`, `skills/harness-optimizer/SKILL.md`, `skills/eval-loop/SKILL.md`, `skills/agent-eval/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/feature.md` | `skills/implementation-planner/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/hillclimb.md` | `docs/shared/keep-or-revert-loop.md`, `skills/performance-optimizer/benchmark-checklist.md`, `skills/harness-optimizer/SKILL.md`, `skills/performance-optimizer/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/investigation.md` | `skills/ask-loop/answer-modes.md`, `skills/ask-loop/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/multi-phase-plan.md` | `skills/plan-loop/phases/task-compiler.md`, `skills/agentic-engineering/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/opening-a-pr.md` | `skills/cicd-release/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/pause-safely.md` | `skills/handoff/SKILL.md`, `skills/session-end/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/perf-issue.md` | `skills/performance-optimizer/benchmark-checklist.md`, `skills/performance-optimizer/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/prototype.md` | `skills/arena/SKILL.md`, `skills/plan-loop/phases/grill.md`, `skills/frontend-animation/references/ui-motion.md` |  |
| `pstack/skills/poteto-mode/playbooks/refactoring.md` | `skills/code-simplifier/refactor-protocol.md`, `skills/code-simplifier/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/runtime-forensics.md` | `skills/diagnose-loop/fix-discipline.md`, `skills/diagnose-loop/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/session-pickup.md` | `skills/handoff/SKILL.md`, `skills/session-start/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/shipping.md` | `skills/cicd-release/SKILL.md`, `skills/release-check/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/trace-forensics.md` | `skills/performance-optimizer/benchmark-checklist.md`, `skills/performance-optimizer/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/visual-parity.md` | `skills/qa-validation/SKILL.md` |  |
| `pstack/skills/poteto-mode/playbooks/worktree-cleanup.md` | `skills/config-gc/SKILL.md` | pattern only; the source is not imported |
| `pstack/skills/poteto-mode/references/bugbot-triage.md` | `skills/cicd-release/SKILL.md`, `skills/learn-curator/promotion-rules.md`, `skills/learn-curator/SKILL.md` |  |
| `pstack/skills/poteto-mode/worker.md` | `skills/loop-engine/unattended.md`, `skills/cicd-release/SKILL.md`, `skills/parallel-execution-optimizer/fan-out.md`, `skills/loop-engine/SKILL.md`, `skills/parallel-execution-optimizer/SKILL.md` |  |
| `pstack/skills/principle-attack-the-premise/SKILL.md` | `skills/diagnose-loop/fix-discipline.md`, `skills/diagnose-loop/SKILL.md` |  |
| `pstack/skills/principle-boundary-discipline/SKILL.md` | `skills/codebase-design/SKILL.md` |  |
| `pstack/skills/principle-build-the-lever/SKILL.md` | `skills/implementation-planner/SKILL.md`, `skills/parallel-execution-optimizer/fan-out.md`, `skills/parallel-execution-optimizer/SKILL.md` |  |
| `pstack/skills/principle-encode-lessons-in-structure/SKILL.md` | `skills/hookify-rules/enforcement-ladder.md`, `skills/hookify-rules/SKILL.md` |  |
| `pstack/skills/principle-exhaust-the-design-space/SKILL.md` | `skills/arena/SKILL.md`, `skills/council/SKILL.md`, `skills/frontend-animation/references/ui-motion.md` |  |
| `pstack/skills/principle-experience-first/SKILL.md` | `templates/feature_spec_checklist.template.md` | three checklist lines; rule-sized, so the template has no credit line |
| `pstack/skills/principle-explain-the-number/SKILL.md` | `skills/performance-optimizer/benchmark-checklist.md`, `skills/performance-optimizer/SKILL.md`, `skills/harness-optimizer/SKILL.md`, `skills/eval-loop/SKILL.md` |  |
| `pstack/skills/principle-fix-root-causes/SKILL.md` | `skills/diagnose-loop/fix-discipline.md`, `skills/diagnose-loop/SKILL.md` |  |
| `pstack/skills/principle-foundational-thinking/SKILL.md` | `skills/implementation-planner/SKILL.md` |  |
| `pstack/skills/principle-guard-the-context-window/SKILL.md` | `skills/strategic-compact/SKILL.md` |  |
| `pstack/skills/principle-laziness-protocol/SKILL.md` | `skills/code-simplifier/SKILL.md` | one phrase |
| `pstack/skills/principle-make-operations-idempotent/SKILL.md` | `skills/loop-engine/unattended.md`, `skills/implementation-planner/SKILL.md`, `skills/code-reviewer/smells.md`, `skills/code-reviewer/SKILL.md`, `skills/loop-engine/SKILL.md` |  |
| `pstack/skills/principle-migrate-callers-then-delete-legacy-apis/SKILL.md` | `skills/code-simplifier/refactor-protocol.md`, `skills/plan-loop/phases/task-compiler.md`, `skills/code-simplifier/SKILL.md` |  |
| `pstack/skills/principle-minimize-reader-load/SKILL.md` | `skills/code-simplifier/SKILL.md`, `skills/code-simplifier/refactor-protocol.md` |  |
| `pstack/skills/principle-model-the-domain/SKILL.md` | `skills/implementation-planner/SKILL.md`, `skills/code-reviewer/smells.md`, `skills/code-reviewer/SKILL.md` |  |
| `pstack/skills/principle-never-block-on-the-human/SKILL.md` | `skills/loop-engine/unattended.md`, `skills/loop-engine/SKILL.md` |  |
| `pstack/skills/principle-prove-it-works/SKILL.md` | `skills/qa-validation/SKILL.md` |  |
| `pstack/skills/principle-redesign-from-first-principles/SKILL.md` | `skills/implementation-planner/SKILL.md` |  |
| `pstack/skills/principle-separate-before-serializing-shared-state/SKILL.md` | `skills/parallel-execution-optimizer/SKILL.md`, `skills/parallel-execution-optimizer/fan-out.md`, `skills/team-agent-orchestration/SKILL.md` |  |
| `pstack/skills/principle-sequence-verifiable-units/SKILL.md` | `skills/implementation-planner/SKILL.md` |  |
| `pstack/skills/principle-subtract-before-you-add/SKILL.md` | `skills/implementation-planner/SKILL.md` |  |
| `pstack/skills/principle-test-behavior-not-implementation/SKILL.md` | `skills/tdd/SKILL.md` |  |
| `pstack/skills/principle-type-system-discipline/SKILL.md` | `skills/type-design-analyzer/SKILL.md` |  |
| `pstack/skills/recall/SKILL.md` | `skills/session-recall/SKILL.md` |  |
| `pstack/skills/reflect/SKILL.md` | `skills/conversation-analyzer/mining-and-filters.md`, `skills/learn-curator/promotion-rules.md`, `skills/conversation-analyzer/SKILL.md`, `skills/learn-curator/SKILL.md` |  |
| `pstack/skills/reframe/SKILL.md` | `skills/reframe/SKILL.md` |  |
| `pstack/skills/sharpen/SKILL.md` | `skills/reframe/SKILL.md`, `skills/plan-loop/phases/grill.md` |  |
| `pstack/skills/show-me-your-work/SKILL.md` | `skills/continuous-agent-loop/SKILL.md`, `docs/shared/keep-or-revert-loop.md` |  |
| `pstack/skills/statechart/SKILL.md` | `skills/loop-design-check/SKILL.md` |  |
| `pstack/skills/swarm/SKILL.md` | `skills/parallel-execution-optimizer/fan-out.md`, `skills/team-agent-orchestration/SKILL.md`, `skills/parallel-execution-optimizer/SKILL.md` |  |
| `pstack/skills/tdd/SKILL.md` | `skills/tdd/SKILL.md` |  |
| `pstack/skills/teach/SKILL.md` | `skills/ask-loop/answer-modes.md`, `skills/ask-loop/SKILL.md` |  |
| `pstack/skills/technical-writing/SKILL.md` | `docs/shared/writing-standard.md`, `skills/docs/SKILL.md` |  |
| `pstack/skills/typescript-best-practices/SKILL.md` | `skills/type-design-analyzer/typescript-patterns.md`, `skills/type-design-analyzer/SKILL.md` |  |
| `pstack/skills/typescript-best-practices/references/patterns.md` | `skills/type-design-analyzer/typescript-patterns.md` |  |
| `pstack/skills/unslop/SKILL.md` | `docs/shared/writing-standard.md`, `skills/docs/SKILL.md` |  |
| `pstack/skills/why/SKILL.md` | `skills/ask-loop/answer-modes.md`, `skills/ask-loop/SKILL.md` |  |

### gbrain

Paths are relative to the root of `garrytan/gbrain` at `fed2c62b`.

| Source path | Adapted in | Note |
|---|---|---|
| `docs/architecture/key-files/core-cycle.md` | `skills/loop-engine/unattended.md`, `skills/loop-engine/SKILL.md` | the failure breaker; pattern only; the source is not imported |
| `docs/guides/cron-schedule.md` | `skills/automation-audit-ops/SKILL.md`, `skills/continuous-agent-loop/references/hosts.md` |  |
| `recipes/agent-voice/skills/voice-persona-mars/SKILL.md` | `skills/security-compliance/SKILL.md` | one line; pattern only; the source is not imported |
| `recipes/agent-voice/skills/voice-post-call/SKILL.md` | `skills/revise-plan/meeting-input.md`, `skills/revise-plan/SKILL.md` |  |
| `recipes/retrieval-reflex.md` | `skills/ask-loop/answer-modes.md`, `skills/ask-loop/SKILL.md` |  |
| `skills/academic-verify/SKILL.md` | `skills/fact-check/verify-claim.md`, `skills/fact-check/SKILL.md` |  |
| `skills/academic-verify/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/archive-crawler/SKILL.md` | `skills/migrate-import/SKILL.md` | pattern only; the source is not imported |
| `skills/ask-user/SKILL.md` | `docs/shared/choice-gate.md`, `skills/resolve-doubts/SKILL.md`, `skills/plan-loop/phases/spec-clarify.md`, `skills/plan-loop/phases/task-compiler.md` |  |
| `skills/blog-ingest/SKILL.md` | `skills/safeguard/SKILL.md` |  |
| `skills/brain-ingest-gate/SKILL.md` | `skills/memory-review/SKILL.md` |  |
| `skills/brain-link-discipline/SKILL.md` | `skills/handoff/SKILL.md`, `skills/session-end/SKILL.md`, `skills/session-start/SKILL.md` |  |
| `skills/briefing/SKILL.md` | `skills/status/SKILL.md` |  |
| `skills/briefing/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/bulk-ingestion/MANIFEST-PATTERN.md` | `skills/data-engineering/agentic-batch.md` |  |
| `skills/bulk-ingestion/SKILL.md` | `skills/data-engineering/agentic-batch.md`, `skills/data-engineering/SKILL.md` |  |
| `skills/citation-graph-ingest/SKILL.md` | `docs/shared/recording.md` |  |
| `skills/cold-start/SKILL.md` | `skills/migrate-import/SKILL.md` | pattern only; the source is not imported |
| `skills/company-brainify/HISTORY-PURGE.md` | `skills/security-compliance/pre-publish.md` |  |
| `skills/company-brainify/SKILL.md` | `skills/security-compliance/pre-publish.md`, `skills/security-compliance/SKILL.md` |  |
| `skills/concept-synthesis/SKILL.md` | `skills/learn-curator/promotion-rules.md`, `skills/memory-review/SKILL.md`, `skills/learn-curator/SKILL.md` |  |
| `skills/context-audit/SKILL.md` | `skills/context-budget/context-audit.md`, `skills/context-budget/SKILL.md` |  |
| `skills/context-audit/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/conventions/cron-via-minions.md` | `skills/continuous-agent-loop/SKILL.md`, `skills/automation-audit-ops/SKILL.md` |  |
| `skills/conventions/test-before-bulk.md` | `skills/continuous-agent-loop/SKILL.md`, `skills/data-engineering/agentic-batch.md` |  |
| `skills/conventions/untrusted-content.md` | `skills/loop-engine/unattended.md`, `skills/safeguard/SKILL.md`, `skills/loop-engine/SKILL.md` |  |
| `skills/correction-pipeline/SKILL.md` | `skills/revise-plan/wrong-claim.md`, `skills/ask-loop/SKILL.md`, `skills/revise-plan/SKILL.md` |  |
| `skills/correction-pipeline/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/cron-scheduler/SKILL.md` | `skills/continuous-agent-loop/SKILL.md`, `skills/continuous-agent-loop/references/hosts.md`, `skills/automation-audit-ops/SKILL.md` |  |
| `skills/cross-modal-review/SKILL.md` | `skills/code-reviewer/second-review.md`, `skills/council-multi-model/SKILL.md`, `skills/code-reviewer/SKILL.md` |  |
| `skills/daily-task-manager/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/daily-task-prep/SKILL.md` | `skills/status/SKILL.md` | pattern only; the source is not imported |
| `skills/data-loss-gate/SKILL.md` | `docs/shared/stop-rollback.md` |  |
| `skills/data-loss-gate/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/data-research/SKILL.md` | `skills/data-engineering/agentic-batch.md`, `skills/data-engineering/SKILL.md` |  |
| `skills/db-repair/SKILL.md` | `skills/safeguard/SKILL.md`, `skills/operations/SKILL.md` |  |
| `skills/eiirp/SKILL.md` | `skills/handoff/SKILL.md`, `skills/session-end/SKILL.md`, `skills/conversation-analyzer/mining-and-filters.md`, `skills/conversation-analyzer/SKILL.md` |  |
| `skills/enrich/SKILL.md` | `skills/competitive-platform-analysis/SKILL.md` |  |
| `skills/fact-check/SKILL.md` | `skills/fact-check/SKILL.md` |  |
| `skills/fact-check/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/frontmatter-guard/SKILL.md` | `skills/revise-skill/skill-quality.md`, `skills/revise-skill/SKILL.md` | pattern only; the source is not imported |
| `skills/functional-area-resolver/SKILL.md` | `skills/context-budget/context-audit.md`, `skills/context-budget/SKILL.md` |  |
| `skills/gbrain-advisor/SKILL.md` | `skills/doctor/SKILL.md` | pattern only; the source is not imported |
| `skills/gbrain-upgrade/SKILL.md` | `skills/upgrade-loop-engineer/SKILL.md` | pattern only; the source is not imported |
| `skills/google-loops/SKILL.md` | `skills/agent-harness-construction/SKILL.md` | pattern only; the source is not imported |
| `skills/idea-ingest/SKILL.md` | `skills/market-research/SKILL.md` | pattern only; the source is not imported |
| `skills/idea-lineage/SKILL.md` | `skills/ask-loop/answer-modes.md`, `skills/ask-loop/SKILL.md` |  |
| `skills/ingest/SKILL.md` | `skills/data-engineering/agentic-batch.md` | pattern only; the source is not imported |
| `skills/maintain/SKILL.md` | `skills/loop-engine/unattended.md`, `skills/learn-curator/promotion-rules.md`, `skills/memory-review/SKILL.md`, `skills/deploy/approval-and-secrets.md`, `skills/deploy/SKILL.md`, `skills/learn-curator/SKILL.md`, `skills/loop-engine/SKILL.md` | pattern only; the source is not imported |
| `skills/mcp-access/SKILL.md` | `skills/error-handling/SKILL.md`, `skills/security-compliance/SKILL.md` | pattern only; the source is not imported |
| `skills/measure-before-you-fix/SKILL.md` | `skills/diagnose-loop/fix-discipline.md`, `skills/operations/SKILL.md`, `skills/diagnose-loop/SKILL.md` |  |
| `skills/measure-before-you-fix/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/media-ingest/SKILL.md` | `skills/revise-plan/meeting-input.md`, `skills/revise-plan/SKILL.md` | pattern only; the source is not imported |
| `skills/meeting-ingestion/SKILL.md` | `skills/revise-plan/meeting-input.md`, `skills/revise-plan/SKILL.md` |  |
| `skills/meeting-ingestion/hardening.md` | `skills/revise-plan/meeting-input.md` |  |
| `skills/meeting-ingestion/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/migrate/SKILL.md` | `skills/migrate-import/SKILL.md` |  |
| `skills/minion-orchestrator/SKILL.md` | `skills/loop-engine/unattended.md`, `skills/autonomous-agent-harness/durable-execution.md`, `skills/autonomous-agent-harness/SKILL.md`, `skills/data-engineering/agentic-batch.md`, `skills/data-engineering/SKILL.md`, `skills/loop-engine/SKILL.md` |  |
| `skills/minion-orchestrator/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/perplexity-research/SKILL.md` | `skills/market-research/SKILL.md`, `skills/competitive-platform-analysis/SKILL.md` |  |
| `skills/perplexity-research/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/postgres-adopt/SKILL.md` | `skills/deploy/approval-and-secrets.md`, `skills/deploy/SKILL.md` | pattern only; the source is not imported |
| `skills/publish/SKILL.md` | `skills/security-compliance/pre-publish.md`, `skills/security-compliance/SKILL.md` |  |
| `skills/query/SKILL.md` | `skills/ask-loop/answer-modes.md`, `skills/ask-loop/SKILL.md` |  |
| `skills/reports/SKILL.md` | `docs/shared/writing-standard.md`, `skills/docs/SKILL.md` |  |
| `skills/research-compendium/SKILL.md` | `skills/research-search/compendium.md`, `skills/research-search/SKILL.md` |  |
| `skills/research-compendium/hardening.md` | `skills/research-search/compendium.md` |  |
| `skills/research-compendium/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/resolve-before-asking/SKILL.md` | `docs/shared/choice-gate.md`, `skills/resolve-doubts/SKILL.md`, `skills/plan-loop/phases/spec-clarify.md`, `skills/plan-loop/phases/task-compiler.md` |  |
| `skills/schema-unify/SKILL.md` | `skills/data-engineering/agentic-batch.md`, `skills/data-engineering/SKILL.md` |  |
| `skills/setup/SKILL.md` | `skills/setup-loop-engine/SKILL.md` | pattern only; the source is not imported |
| `skills/signal-detector/SKILL.md` | `skills/continuous-learning-v2/SKILL.md` | pattern only; the source is not imported |
| `skills/skill-autobench/SKILL.md` | `skills/council-multi-model/SKILL.md`, `skills/conversation-analyzer/mining-and-filters.md`, `skills/eval-harness/case-mining.md`, `skills/conversation-analyzer/SKILL.md`, `skills/eval-harness/SKILL.md` |  |
| `skills/skill-creator/SKILL.md` | `skills/skill-scout/build-gate.md`, `skills/skill-scout/SKILL.md` |  |
| `skills/skill-optimizer/SKILL.md` | `skills/revise-skill/skill-quality.md`, `skills/harness-optimizer/SKILL.md`, `skills/revise-skill/SKILL.md` |  |
| `skills/skill-optimizer/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/skillify/SKILL.md` | `skills/revise-skill/skill-quality.md`, `skills/revise-skill/SKILL.md`, `skills/skill-scout/SKILL.md`, `skills/skill-scout/build-gate.md` |  |
| `skills/skillpack-check/SKILL.md` | `skills/doctor/SKILL.md` |  |
| `skills/skillpack-harvest/SKILL.md` | `skills/learn-curator/promotion-rules.md`, `skills/learn-curator/SKILL.md` |  |
| `skills/smoke-test/SKILL.md` | `skills/doctor/SKILL.md` | pattern only; the source is not imported |
| `skills/soul-audit/SKILL.md` | `skills/plan-loop/phases/grill.md` | pattern only; the source is not imported |
| `skills/storage-manifest/SKILL.md` | `skills/operations/SKILL.md` | pattern only; the source is not imported |
| `skills/strategic-reading/SKILL.md` | `skills/competitive-platform-analysis/lens-reading.md`, `skills/competitive-platform-analysis/SKILL.md` |  |
| `skills/strategic-reading/routing-eval.jsonl` | `scripts/test_import_routing.py` | prompts reworded as test data; the test's docstring cites this file |
| `skills/testing/SKILL.md` | `skills/qa-validation/SKILL.md` |  |
| `skills/two-tier-extraction/SKILL.md` | `skills/data-engineering/agentic-batch.md`, `skills/data-engineering/SKILL.md` |  |
| `skills/two-tier-extraction/hardening.md` | `skills/data-engineering/agentic-batch.md` |  |
| `skills/voice-note-ingest/SKILL.md` | `skills/revise-plan/meeting-input.md`, `skills/revise-plan/SKILL.md` |  |
| `skills/voice-note-ingest/hardening.md` | `skills/revise-plan/meeting-input.md` |  |
| `skills/webhook-transforms/SKILL.md` | `skills/api-design/SKILL.md`, `skills/error-handling/SKILL.md`, `skills/security-compliance/SKILL.md` |  |
