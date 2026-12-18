# Needs a decision (shared)

Single copy. It stood in three near-identical tables inside `plan-loop`,
`develop-product` and `loop-engine`, all loaded on every run although the block it
answers is absent on most.

The session manifest - the page `loop session-start` prints, or `plan/SESSION_MANIFEST.md`
in a workspace from before the record - carries a `## Needs a decision` block when something
in the workspace has gone out of date. It is absent when there is nothing to do. When it is
present, work it before planning or building on top of it:

| Condition | Response |
|---|---|
| Generated file no longer matches its sources | `loop fresh`, then re-run whatever generates it - the report names the changed input |
| Evidence past its validity window | `loop evidence` - re-check the claim or record a fresh `Date checked`. Uncertain, not disproved: it still supports whatever cited it |
| Reference to an id nothing defines | `loop graph dangling` - fix the id or add the record |
| Reference-graph rule violation | `loop graph check` - each finding names its own fix |
| A runtime step degraded (`## Degraded`) | the block names the step and the error; fix it, or say why the result it fed still holds |

Run these and report what changed. Never hand them to the user as a list of commands
(`docs/CONTINUATION.md`).
