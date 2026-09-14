#!/usr/bin/env python3
"""Which model provider reviews and councils run on, and whether that is a second opinion.

A reviewer from the same model as the builder is not independent: LLM judges recognise
and favour their own generations (Panickssery et al., NeurIPS 2024). Same-model debate
does not reliably beat self-consistency, while model heterogeneity consistently improves
it (arXiv:2502.08788), and a cross-model critic was one of the mechanisms that killed
79-83% of false defect reports (arXiv:2604.19049).

So review and council can name their own provider, in `loop.local.yml` or
`loop.config.yml` at the workspace or app root:

```yaml
review:
  provider: openai
  command: codex exec --sandbox read-only
council:
  provider: google
```

or with `LOOP_REVIEW_PROVIDER` / `LOOP_COUNCIL_PROVIDER`. The relationship to the host
agent is reported honestly: `cross-provider`, `same-provider`, or `unverified` when the
host's provider cannot be known. Nothing here calls a model.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_NAMES = ("loop.local.yml", "loop.config.yml")
ROLES = ("review", "council")
# The provider behind each harness's default model. Harnesses that route to many
# providers (Cursor, OpenCode, Cline, ...) are deliberately absent: unverified.
TOOL_PROVIDER = {"claude": "anthropic", "codex": "openai", "gemini": "google", "grok": "xai", "kimi": "moonshot"}


def _scalar(value: str) -> str:
    """Unquote a value only when it is one quoted scalar.

    A command like `"C:/py/python.exe" -c "print(1)"` starts and ends with a quote but is
    not a quoted scalar; stripping its outer quotes corrupts it.
    """
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'" and value.count(value[0]) == 2:
        return value[1:-1]
    return value


def _parse(text: str) -> dict:
    """Two-level `section: {key: value}` YAML - all this file needs, no dependency."""
    data: dict = {}
    section = None
    for raw in text.splitlines():
        line = raw.split(" #", 1)[0].rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith((" ", "\t")):
            key, _, value = line.partition(":")
            key, value = key.strip(), _scalar(value)
            if value:
                data[key] = value
                section = None
            else:
                data[key] = {}
                section = key
            continue
        if section is not None and ":" in line:
            key, _, value = line.strip().partition(":")
            data[section][key.strip()] = _scalar(value)
    return data


def load(workspace: Path) -> tuple[dict, str]:
    for base in (workspace, ROOT):
        for name in CONFIG_NAMES:
            path = base / name
            if path.is_file():
                try:
                    return _parse(path.read_text(encoding="utf-8")), str(path)
                except OSError:
                    continue
    return {}, ""


def provider(workspace: Path, role: str) -> dict:
    env = os.environ.get(f"LOOP_{role.upper()}_PROVIDER", "").strip()
    if env:
        return {"provider": env.lower(), "command": os.environ.get(f"LOOP_{role.upper()}_COMMAND", ""), "source": "env"}
    data, source = load(workspace)
    block = data.get(role) if isinstance(data.get(role), dict) else {}
    return {"provider": str(block.get("provider", "")).lower(), "command": str(block.get("command", "")), "source": source if block else ""}


def relationship(workspace: Path, role: str, tool: str | None = None) -> str:
    configured = provider(workspace, role)["provider"]
    if not configured:
        return "not configured"
    host = TOOL_PROVIDER.get((tool or "").lower())
    if not host:
        return "unverified"
    return "same-provider" if host == configured else "cross-provider"


def manifest_lines(workspace: Path, tool: str | None = None) -> list[str]:
    rows = []
    for role in ROLES:
        found = provider(workspace, role)
        if found["provider"]:
            rows.append(f"- **{role}:** `{found['provider']}` ({relationship(workspace, role, tool)})"
                        + (f" - run with `{found['command']}`" if found["command"] else ""))
    if not rows:
        return []
    return ["", "## Second provider (independent review and council)", "", *rows]


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from workspace_utils import resolve_workspace

    parser = argparse.ArgumentParser(description="Which provider review and council run on.")
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--tool", default=None, help="Host harness, to judge cross- vs same-provider.")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    workspace = resolve_workspace(args.workspace)
    result = {role: {**provider(workspace, role), "relationship": relationship(workspace, role, args.tool)} for role in ROLES}
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        for role, info in result.items():
            print(f"{role}: {info['provider'] or '-'} ({info['relationship']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
