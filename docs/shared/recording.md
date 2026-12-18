# Recording a decision or a finding (shared)

Single copy. `architecture-decision-records`, `develop-product`, `plan-loop` and
`research-search` reference this file instead of pasting the block.

How the record is read and written is `docs/SKILL_CONTRACT.md` -> Ledgers. These are the two
commands for a decision and a finding (`DECISIONS.md` and `EVIDENCE_LOG.md` in a skill's
words). Never hand-append to the record:

```bash
loop record decision --title "<the topic>" --claim "<what was decided, one sentence or two>" \
  [--supersedes D-M-042] [--task <TASK-ID> | --product]

loop record evidence --title "<what was looked at>" --claim "<what was found>" \
  --type "<source>" --confidence "<high|medium|low>" --source "<link or citation>" \
  [--task <TASK-ID> | --product]
```

Each is one line in the record, `Topic: what was decided`, on the task it is about: the task
`--task` names, or the one task in progress when that is left out. `--product` puts it in the
scope's own list, for what belongs to no single task. The id is the next free one unless
`--id` gives it. `loop entry <ID>` prints the line.

The line takes 600 characters and is all that is kept: say what was decided or found, and
leave the argument out. A longer one is **refused**, never cut. Do not work around the refusal
by editing the file directly. A line that says the same as an open one is refused too: cite
that one. `--detail` is accepted and not kept.

A line that depends on, replaces, contradicts or builds on another names its id in its own
words (`... as E-M-118 measured`, `extends D-M-042`). Pass `--supersedes` for a replaced
decision, so the old one leaves the open record and stops binding. To find what a reversed
decision still holds up: `loop entry --find D-M-042`.

In a workspace from before the record, `--id` and `--title` are required, the claim (at most
700 characters) stays in `DECISIONS.md` or `EVIDENCE_LOG.md`, and `--detail` goes to
`plan/archive/` in full. Relations (`relies_on`, `supersedes`, `refutes`, `extends`, each with
a quoted basis) are the first lines of `--detail` there.

Adapted from gbrain/skills/citation-graph-ingest/SKILL.md (gbrain, MIT); see THIRD_PARTY_NOTICES.md.
