# Phase: Council

> Loaded by `skills/plan-loop/SKILL.md` when `PHASE: council` - a recorded decision has
> two or more live options (`- **Options:** A | B` on an open doubt). Also invoked
> directly with `/council` before a pivot or an irreversible architecture lock.

## Purpose

Surface the real disagreement on a contested decision before choosing - and only then.

This used to run as an eight-role panel on every plan after grill. The evidence does
not support that default: role personas in system prompts did not improve accuracy
(arXiv:2311.10054), same-model multi-agent debate does not reliably beat simpler
self-consistency (Smit et al., ICML 2024), and a judge favours output from its own
model (Panickssery et al., NeurIPS 2024). What does help is model heterogeneity
(arXiv:2502.08788). So council is routed by a contested decision, and uses a second
provider whenever one is configured.

## Required Reads

- The contested doubt: `loop doubts list --verbose` (its question, options, default)
- `plan/main_plan.md`, the active `plan/step_*.md`
- The decisions and evidence the options depend on, by id (`loop entry <ID>`)
- `skills/council/SKILL.md` - the four-voice procedure

## Process

1. **State the one decision** and its options exactly as the doubt records them. A
   vague question gets one clarifying question before anything else.
2. **Run `skills/council/SKILL.md`**: the host voice first, then Skeptic, Pragmatist
   and Critic as independent voices that receive only the question and the compact
   context - never the conversation.
3. **Use a second provider when configured.** When `loop.config.yml` sets
   `council.command`, run `loop review --role council --question "<the decision>"`
   (see `skills/council-multi-model/SKILL.md`) and label the provider relationship honestly.
   With no second provider, say the council was same-model.
4. **Pick the stance.** A choice between recorded options gets the adversarial council.
   A feature design with no options yet gets the constructive mode
   (`skills/dev-team/SKILL.md`) - same rules, collaborative voices.
5. **Keep the disagreement visible.** The verdict names the strongest dissent and what
   would change the recommendation.
6. **Record the outcome where the chain reads it:**
   - `loop doubts resolve <id> "<chosen option>" --decision <D-id>` - this is what
     stops the phase from routing here again
   - `loop record decision` for the decision and its rationale; an ADR through
     `skills/architecture-decision-records/SKILL.md` when it is long-lived
   - new questions the council raised: `loop doubts add`

## Output (summary only)

- Verdict: proceed / proceed with constraints / block and ask the user / kill or rethink
- The chosen option, the strongest dissent, and what would reverse it
- Provider relationship (cross-provider, same-provider)
- Doubts resolved and raised; the decision id

Detail lives in the decision's entry, not chat (`docs/shared/concise-output.md`).

## Continue automatically

Recompute the phase and keep going. Stop only when the verdict is **block and ask the
user** or **kill or rethink** - those are the user's decisions. See `docs/CONTINUATION.md`.
