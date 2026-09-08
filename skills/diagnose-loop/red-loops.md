# Ways to build a red loop

Reference for Phase 1 of `skills/diagnose-loop/SKILL.md`. Read it when the obvious
loop - a failing test at the seam - does not reach the bug. Roughly in order of how
often they are the right answer.

Ways to build one, roughly in order:

1. A failing test at whatever seam reaches the bug.
2. An HTTP script against a running dev server.
3. A CLI invocation on a fixture, diffed against a known-good snapshot.
4. A headless browser script asserting on DOM, console, or network.
5. Replay of a captured trace - save the real payload to disk, push it through the code path
   in isolation.
6. A throwaway harness: the smallest subset of the system that reaches the bug in one call.
7. A property or fuzz loop, when the symptom is "sometimes wrong".
8. A bisection harness, when it appeared between two known states.
9. A differential loop: same input through two versions or two configs, outputs diffed.
10. A scripted human-in-the-loop last resort, when a person genuinely has to click. Structure
    it so their observations still come back as captured output.

A symptom at the network layer (DNS, connectivity, TLS, firewall, ports) starts with the
read-only OSI-layer pass in `skills/network-troubleshooter/SKILL.md` - evidence per layer
before any hypothesis.

## Making the loop good enough

**Tighten it.** The loop is the product: faster (cache setup, narrow scope), sharper
(assert the symptom, not "did not crash"), more deterministic (pin time, seed randomness,
isolate the filesystem, freeze the network). A 2-second deterministic loop is a superpower;
a 30-second flaky one is barely better than none.

**Intermittent bugs** need a higher reproduction rate, not a clean repro: loop the trigger
100 times, parallelise, add stress, inject sleeps to widen the window. A 50% flake is
debuggable; a 1% flake is not.
