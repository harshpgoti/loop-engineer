# Phase: Converge

> Loaded by `skills/develop-product/SKILL.md` when `BUILD PHASE: converge` - the task is
> built and has a green run for the current source. Load only this file.

## Purpose

Confirm what was built is what was planned, have it reviewed by someone other than the
builder, and close the task.

## Read First

1. `plan/BUILD_CONTEXT.md`
2. `skills/feature-converge/SKILL.md`
3. `skills/code-reviewer/SKILL.md`
4. The active feature's Spec, Plan and Tasks sections
5. `skills/docs/SKILL.md` - when the change alters what the docs say

## Process

1. **Run the drift check:** `loop feature converge`. It compares the active feature's
   spec and tasks against `TASKS.yml`, flags a diff larger than the task's size cap,
   and reports open branches or pull requests that already carry the same task.
2. **Get an independent review** with `skills/code-reviewer/SKILL.md`, in a fresh
   context that receives only the diff, the task's acceptance list and `CONTEXT.md` -
   a subagent, a separate session, or the second provider - `loop review` sends the
   diff there and writes `plan/REVIEW.md` when `review.command` is configured.
   The builder does not review its own change.
3. **Reconcile every gap**, in this session:

   | Gap | Action |
   |-----|--------|
   | Spec asks for something the code does not do | Implement it (back to `implement`), or record why the spec changed |
   | Code does something the spec never asked for | Add it to the spec, or remove it |
   | A review finding comes with a failing test | Fix the code, then `loop test` again |
   | Duplicate work found | Stop and reconcile with the other branch before continuing |

4. **Close the task:** `loop verify done <task>`. It refuses without a green run for
   the current source, so any fix above needs its own `loop test` first.
   - In a work chain the test stage already closed it (`skills/loop-engine/chain.md`); a Block
     sends it back through that stage.
5. **Move the gate.** When its criteria are genuinely met, set `status` in `GATES.yml`
   with a one-line `note:` citing the verification record. Never mark a gate passed on
   unmet criteria.
   - The command: `loop write status <gate> passed --note "<verification record id>"`
6. **Hand off** with `loop record handoff`: what changed and what is next.

## Continue automatically

- **Task done, tasks remain** -> pick up the next task rather than ending the turn.
- **Nothing left, and the product has eval cases** -> `skills/eval-loop/SKILL.md`
  first. Agent behaviour changes are invisible to unit tests.
- **Nothing left** -> `phases/release.md`.
- **A gap needs a product decision** -> Stop Condition, named.

## Output

Convergence result, review findings and what was done about each, the verification
record, gate movement, and the next task or phase.
