# Pre-report gate (shared)

Single copy. Assurance and review skills reference this file instead of pasting the
block, where it stood in seven near-identical copies across `code-reviewer`,
`data-engineering`, `docs`, `frontend-animation`, `ml-engineering`, `operations` and
`qa-validation` - 778 words saying the same four things.

Apply before publishing any finding. Every **HIGH** or **CRITICAL** clears all four
questions or drops to LOW and leaves the actionable set:

1. **Can I cite it exactly?** The skill's own `## Failure modes` names what "exactly"
   means for its domain - a diff line, a column, a doc anchor, a checkpoint, an SLI.
   That is the one part of this gate each skill states for itself.
2. **Can I name the user-visible failure?** What breaks, for whom, in what scenario. A
   finding with no failure mode is a preference.
3. **Does the rule still apply to the current state?** Not to a stale mental model of
   what the code, doc, or system used to look like.
4. **Is the severity defensible?** Would I still ship if this were the only thing wrong?

Optional label: a finding may end with `Evidence stopped at: <rung>`, naming the highest rung
of the evidence ladder in `skills/blast-radius/SKILL.md` that it reached. It tells the reader
how far to trust the finding without re-checking it. The ladder itself lives only there.

A clean report is a valid report. Manufacturing findings to justify the run is the
failure this gate exists to prevent, and it is why the bar sits above the finding rather
than below it.

Adapted from pstack/skills/blast-radius/SKILL.md (pstack, MIT); see THIRD_PARTY_NOTICES.md.
