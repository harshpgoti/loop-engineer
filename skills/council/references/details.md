# council - details

Moved from `skills/council/SKILL.md` to keep the procedure inline and the body under
1,000 words. Read a section when the work reaches it.

### Example

Question:

```text
Should we ship Loop Engineer 2.0 as alpha now, or hold until the control-plane UI is more complete?
```

Likely shape: the Architect defends structural integrity, the Skeptic questions whether
the UI is the gating factor at all, the Pragmatist asks what ships now without harming
trust, the Critic weighs support burden and rollout confusion.

The value is not unanimity - it is making the disagreement legible before choosing.

### Persistence Rule

Never write ad-hoc notes to shadow paths from this skill. When the council materially
changes the recommendation, record it where the chain already looks: `DECISIONS.md` via
`docs/shared/recording.md`, or an ADR through `architecture-decision-records` when the
decision is long-lived. Persist only what changes something real.

### Multi-Round Follow-up

One round by default. For another: keep the question focused, carry the previous verdict
only if necessary, and keep the Skeptic clean to preserve anti-anchoring.
