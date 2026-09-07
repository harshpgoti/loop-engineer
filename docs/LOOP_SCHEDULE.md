# Loop schedule - mixed runtime handoffs

## Fixed loops (Cursor)

```text
/loop 2h /plan-loop - Step 1 task from HANDOFF.md
/loop 1h /develop-product - Step 2 task from HANDOFF.md (after G-ARCH-01)
/loop 30m Check GitHub Actions + update HANDOFF if red
/loop 4h /session-start - refresh plan/SESSION_MANIFEST.md during long sessions
```

## Dynamic self-pace

Agent picks delay based on work:

| Situation | Next wake |
|-----------|-----------|
| Waiting on CI | 10-15 min |
| Long test suite | After CI completes (watch workflow) |
| Customer outreach | 24h - check for replies |
| Research sprint | End of session only |
| Overnight build | 2h heartbeat + git diff watcher |
| Tool switch / context pressure | run `/session-start` first |

## Tool switch protocol

1. Commit or stash WIP.
2. Update `HANDOFF.md` with exact file paths and next command.
3. In the new tool, type `/plan-loop`, `/develop-product`, or `/loop-engine`.
4. The adapter should read `AGENTS.md`, `skills/`, memory files, and `HANDOFF.md` automatically.

## Optional sandboxed runs

For long isolated build loops, use your team's approved sandbox or CI runner. Apply network egress policy for external services only after approval.

## Optional overnight consolidation

Schedule a job to refresh `plan/SESSION_MANIFEST.md`, run `/memory-review`, and reconcile `DOUBTS.md` against `DECISIONS.md` - only if your workflow needs it. Do not schedule it with `--stage`: staged writes pile up unapproved and go stale.
