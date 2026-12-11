# Recording a decision or a finding (shared)

Single copy. `architecture-decision-records`, `develop-product`, `plan-loop` and
`research-search` reference this file instead of pasting the block, where it stood in
four identical copies.

Never hand-append to `DECISIONS.md` or `EVIDENCE_LOG.md`. Both are written with the
schema-shaped writer, the same discipline `loop doubts resolve` has always had:

```bash
loop record decision --id D-M-071 --title "<short title>" \
  --claim "<the decision, one paragraph>" \
  --detail "<rationale, evidence, consequences - kept in full>" [--supersedes D-M-042]

loop record evidence --id E-M-272 --title "<short title>" \
  --claim "<the finding, one paragraph>" \
  --detail "<citations, method, caveats>" \
  --type "<source>" --confidence "<high|medium|low>"
```

The claim stays inline, capped at 700 characters; the detail goes straight to
`plan/archive/`. That is why these files stay inside their read ceilings without ever
being compacted - a record written this way is already in its final shape.

An over-long claim is **refused**, with the instruction to move the reasoning into
`--detail`. Do not work around the refusal by editing the file directly: a free-form
append is exactly what let `DECISIONS.md` reach 225 KB, while `DOUBTS.md` - which has
had a schema-shaped writer from the start - never did.

A record that depends on, replaces, contradicts or builds on another names the relation:
`relies_on`, `supersedes`, `refutes` or `extends`. Each relation carries a quoted basis,
the words from either record that show the link. Write the relations as the first lines
of `--detail`, one per line, and also pass `--supersedes` for a replaced decision so the
inline `Supersedes:` line is written:

```text
relies_on: D-M-042 "assumes the single-tenant database chosen in D-M-042"
refutes: E-M-118 "the cohort study behind E-M-118 was retracted in 2026"
```

Leave a relation out when you cannot quote its basis. To find what a reversed decision
still holds up, search the archive: `grep -rn "relies_on: D-M-042" plan/archive/`.

Adapted from gbrain/skills/citation-graph-ingest/SKILL.md (gbrain, MIT); see THIRD_PARTY_NOTICES.md.
