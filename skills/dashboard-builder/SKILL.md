---
name: dashboard-builder
description: "Generate a dependency-free HTML dashboard with inline SVG from a YAML spec. Use for 'render the metrics', a status page, or a release dashboard."
disable-model-invocation: true
---

# Dashboard Builder

Inherits `docs/SKILL_CONTRACT.md`.

A small, deterministic discipline for building a status dashboard
from a YAML spec. The dashboard is a single HTML file with inline
SVG, no external dependencies, and is regenerated on every release.
Useful for the chain (chain health) and the active product
(metric tracker).

## When to use

- The chain needs a status page (`/chain-bench` results over time,
  audit history, drift reports).
- The active product needs a small metric tracker that the user
  checks weekly.
- The user wants a release dashboard without spinning up a
  separate service.
- A new feature ships and needs a small per-feature dashboard.

### When not to use

| Instead of this skill | Use |
|---|---|
| A full observability stack | Datadog, Grafana, or equivalent |
| A real-time dashboard | a streaming pipeline |
| An interactive dashboard | a JS framework, not this skill |

## Output

A single HTML file at the path specified by `--out`. The file is
self-contained: it works offline, in `file://`, on a USB stick.

```html
<!DOCTYPE html>
<html>
<head><title>Chain Health</title></head>
<body>
  <section>
    <h2>Skill count</h2>
    <p>91</p>
  </section>
  ...
</body>
</html>
```

A single self-contained HTML file at the path specified by `--out`. The file
works offline, in `file://`, on a USB stick. No JS frameworks, no CDN.
## Failure modes

### Anti-patterns

- **A dashboard with too many panels.** A dashboard with 30 panels
  is one the user cannot read in 30 seconds. Limit to 6-8 panels.
- **A dashboard that hides the source.** Each panel must show the
  source command (so the user can re-run it). A panel with no
  source is a magic number.
- **A dashboard that is not regenerated.** A dashboard that is
  rebuilt only on a release is the right cadence. A dashboard that
  is rebuilt on every commit is too much.
- **A dashboard that needs a server.** The HTML must work in
  `file://`. A dashboard that needs a server is a different
  product.

### Stop conditions and rollback

## Related Skills

`chain-bench`; `release-check` - the trigger for the dashboard regeneration; `living-docs-governance` - the source of the drift panel.

## Required Reads

1. `AGENTS.md`
2. `scripts/dashboard.py`
3. the dashboard YAML spec (default: `docs/CHAIN_DASHBOARD.yaml`)

## Loop

```text
READ the YAML spec -> RUN each panel's source -> EMIT a single self-contained HTML file
```

### The Dashboard Spec

The dashboard is described by a YAML file:

```yaml
dashboard:
  title: "Chain Health"
  panels:
    - title: "Skill count"
      type: counter
      source: scripts/chain_bench.py
    - title: "Test pass rate"
      type: counter
      source: python -m unittest discover -s scripts -p "test_*.py"
    - title: "Open doubts"
      type: counter
      source: loop doubts counts
    - title: "Drift"
      type: table
      source: scripts/living_docs_audit.py
```

Each panel has a `title`, a `type` (counter, table, or sparkline), and
a `source` (a script or a shell command that emits JSON).

### 1. Write the spec

`docs/CHAIN_DASHBOARD.yaml` (or `<workspace>/plan/DASHBOARD.yaml`).

### 2. Generate the dashboard

```bash
python scripts/dashboard.py --spec docs/CHAIN_DASHBOARD.yaml --out docs/CHAIN_DASHBOARD.html
```

The script reads the spec, runs each `source` to get a JSON value,
and emits a single HTML file with inline SVG.

### 3. Commit and serve

The HTML is committed to the repo. The user opens it from the file
system or serves it via a tiny static server. No JS frameworks, no
CDN, no external dependencies.

### Script

```bash
python scripts/dashboard.py --spec docs/CHAIN_DASHBOARD.yaml --out docs/CHAIN_DASHBOARD.html
```

## Continuation

The HTML is committed to the repo. The next release regenerates it.
`/release-check` verifies the file exists when a dashboard spec is
declared in the manifest.
