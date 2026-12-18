---
name: frontend-animation
description: "Route frontend motion, animation, and 3D work through core guidance plus installed design skills. Read plan/AUTO_SKILLS.md rather than asking the user to pick a library."
disable-model-invocation: true
---

# Frontend Design, Animation & 3D (Auto)

Inherits `docs/SKILL_CONTRACT.md`.

One core skill with optional external layers. Loop Engineer **automatically** selects the
right built-in references and compatible available external packs from `TASKS.yml`, `plan/`,
`HANDOFF.md`, `DECISIONS.md`, installed skill locations, project `DESIGN.md`, and package
metadata. The user never runs skill CLI commands or picks a library.

## Failure modes

### Common false positives

Patterns an LLM reviewer reaches for by habit and is almost always wrong about here.
Skip each unless the UI shows otherwise.

- "Add `prefers-reduced-motion` handling" on a UI that has no animation, transition,
  or transform. The reviewer should cite the actual motion before flagging.
- "Animate transform/opacity only" on a non-animated element. Layout-property animation
  is only a smell when the element is actually animated.
- "Use GSAP timeline" on a CSS transition that is one-shot and <200ms. Timelines pay
  back for sequenced motion; a single-property transition does not need one.
- "Add 60fps target" on a static element. Frame rate is an animation concern.
- "Use Motion.dev for gestures" on a hover state. Hover is CSS; gestures (drag, swipe,
  pinch) are where Motion.dev pays off.
- "Add scroll-linked animation" on a non-scrolling surface. Cite the scroll container
  first.
- "Use Web Workers for animation" on a non-CPU-bound animation. Workers fix
  computation, not paint; cite the profiler before flagging.
- "Use `will-change` for everything" on a static element. `will-change` is a hint for
  the compositor; over-application costs memory.
- "Replace the SVG with an icon font" on a single-color decorative icon. The
  trade-off only flips at scale.
- "Add a loading state" on an action that completes in <100ms. Spinners for
  imperceptible latencies are UX noise.
- "Lazy-load the 3D scene" on a scene with one mesh and <5KB of geometry. Lazy-load is
  for assets whose download dominates render time.
- "Reduce motion on iOS Safari" when the design already uses transform/opacity and the
  browser handles it. The reviewer should cite the actual jank before flagging.

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
### Agent steps (automatic - user does nothing)

1. Run `python scripts/frontend_skill_router.py --write` with the user's message as `--text`
   if helpful. This writes `plan/AUTO_SKILLS.md` with the core references plus every
   external layer it detects (third-party MIT packs credited in
   `skills/frontend-animation/references/external-skill-chain.md`).
2. Read `plan/AUTO_SKILLS.md`.
3. Read every built-in topic reference and each **available** external file listed there.
   Follow `external-skill-chain.md`; use only `available` layers. A `candidate` layer is
   not installed - surface its catalog entry in the handoff instead of inventing its guidance.
4. Implement. Do not ask which library unless **Ambiguous** in AUTO_SKILLS and `DECISIONS.md` is empty.

## Required Reads

1. `AGENTS.md`
2. `plan/AUTO_SKILLS.md` when the manifest lists it, plus the topic and external
   references it names

## Output

- Auto-selected topic references used
- Implementation summary
- Motion acceptance checklist
- External layers selected, available, and actually used
- a decision if stack was new

## Loop

1. RUN `python scripts/frontend_skill_router.py --write`
2. READ the resulting `plan/AUTO_SKILLS.md`
3. READ every reference the router listed
4. IMPLEMENT the animation, motion, or 3D work

### Auto activation

During `/develop-product`, after selecting a task, the agent **must** run:

```bash
python scripts/frontend_skill_router.py --write
```

This writes `plan/AUTO_SKILLS.md` with the core references plus every
compatible external layer it detected. Then read the file and every
available reference listed there **before** coding.

Equivalent: `loop auto-skills --write`

### When it triggers

Signals include: animation, motion, parallax, hero, scroll effects, GSAP, Motion.dev,
Three.js, WebGL, R3F, landing page UI, dashboards, typography, redesign, micro-interactions,
3D, and design systems.

No signals → router writes nothing; skip this skill.

### Topics (selected for you)

All under `skills/frontend-animation/references/`:

| Reference | Covers | Typical auto-match |
|-----------|--------|--------------------|
| `ui-motion.md` | Motion library (React/Next) | UI motion, springs, gestures |
| `gsap-animation.md` | GSAP: tweens, timelines, ScrollTrigger, React, performance | Scroll pin/scrub, parallax, sequenced motion, 60fps |
| `3d-rendering.md` | Three.js/WebGL + React Three Fiber | 3D scenes, vanilla or React |
| `modern-web-design.md` | Design systems, a11y, Core Web Vitals | Landing page design, design system |

Deep-dive references in the same folder: `motion-reference.md` (Motion API +
spring physics), `3d-reference.md` (Three.js/R3F/Drei API, materials,
optimization), `design-patterns.md` (trends + interaction patterns),
`quality-checklists.md` (accessibility + performance).

Supporting material: `examples/motion-patterns.md` (copy-paste motion patterns),
`templates/` (component library, Next.js page), `assets/` (Three.js + R3F starter
scaffolds), `schema/` + `scripts/` (motion config validation, scene/component
generators, design audit).

### Optional external chain

When the router lists external layers, read
`references/external-skill-chain.md` and the exact available path printed in
`AUTO_SKILLS.md`. The router treats the integrations by role:

- project `DESIGN.md` - product-specific design language;
- one design-direction layer, chosen by task signals;
- a reusable component layer for suitable React 3D work, when one is locally available.

External layers are third-party MIT-licensed packs credited in
`references/external-skill-chain.md` (author, repository, license per pack).
The chain **detects and selects** them; it never downloads, executes, or
modifies a pack. A selected-but-missing pack appears as `candidate` in
`AUTO_SKILLS.md` with the catalog entry naming what to fetch. Install/update
failures retain the built-in fallback and must not be claimed as successful
external use.

`DECISIONS.md` stack choice overrides scoring when present.

### Agent rules

1. **Never ask** "GSAP or Motion?" unless `plan/AUTO_SKILLS.md` marks **Ambiguous** and `DECISIONS.md` is silent.
2. **Default:** React/Next motion → `ui-motion`; scroll pin/scrub → `scroll-animation`; 3D in React → `react-3d`.
3. Read the listed topic reference + one example file from `AUTO_SKILLS.md`.
4. Confirm each selected external layer is **available** before use; a pack marked
   `candidate` is not installed - surface its catalog entry from
   `references/external-skill-chain.md` in the handoff instead of inventing its
   guidance. Never use `not-applicable` layers.
5. On first use of a library: `loop record decision`.
6. Verify: `prefers-reduced-motion`, transform/opacity only, 60fps target.

### Verify before done

- `prefers-reduced-motion` respected
- Animate **transform, opacity, filter** only
- Cleanup on unmount (GSAP `context.revert`, ScrollTrigger.kill)

### Pre-Report Gate (for review and audit passes)

`docs/shared/pre-report-gate.md` - the four questions every HIGH or CRITICAL
clears before it ships. Here, "cite it exactly" means **the exact file, line, and animation target**.

