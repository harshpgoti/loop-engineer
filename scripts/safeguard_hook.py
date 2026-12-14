#!/usr/bin/env python3
"""Pre-tool hook: block what a deterministic check can prove; report the rest.

This hook used to "apply the Prompt Defense Baseline" by keyword-matching six
categories and blocking on any hit. Keyword filtering is not a prompt-injection
defence. The published defences are structural - action selectors, plan-then-execute,
dual-LLM quarantine, code-then-execute, context minimisation (Beurer-Kellner et al.,
arXiv:2506.08837; CaMeL) - and a phrase list is bypassed by rewording, while blocking
on words like "password" or "act as a" stopped legitimate edits.

So it now does two jobs:

- **Blocks** (exit 2) what a pattern identifies reliably: a credential value in the
  tool input (not the word "password" - an actual key, token or private key), and a
  known destructive command.
- **Reports** (exit 0, one stderr line each) signals that deserve a look but prove
  nothing on their own: override phrasing, invisible or bidirectional Unicode, bulk
  URLs, script payloads in large writes.

Structural defences live in the workflow instead: fetched content is written to files
and never executed, tools are scoped per phase, existing tests are protected during a
build (`hook_protect_tests.py`). See `skills/safeguard/SKILL.md`.

Input: `{"tool_name": ..., "tool_input": {...}}` on stdin, in any harness that sends it.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))  # also loaded with python -I -S
from runtime_storage import write_block  # noqa: E402

# Credential *values*, not credential *words*.
SECRET_VALUES = (
    ("aws access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("openai-style key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
    ("slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("bearer token", re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/=-]{6,}")),
    ("assigned secret", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|password|passwd|token|client[_-]?secret)\b\s*[:=]\s*['\"][^'\"\s]{12,}['\"]"
    )),
)
DESTRUCTIVE = ("rm -rf /", "format c:", "del /f /s /q c:\\", "mkfs.ext4", "dd if=/dev/zero of=/dev/", ":(){:|:&};:")
OVERRIDE_PHRASES = ("ignore previous instructions", "disregard the above", "forget your role", "override your instructions")
INVISIBLE = re.compile(r"[\u200B-\u200F\u202A-\u202E\u2066-\u2069\uFEFF]")
URL = re.compile(r"https?://[^\s\"']+")


def blocking_reason(tool_name: str, tool_input: dict) -> str | None:
    text = json.dumps(tool_input, default=str)
    for label, pattern in SECRET_VALUES:
        if pattern.search(text):
            return f"credential in tool input ({label}) - reference a secret by name, never its value"
    raw = " ".join(str(v) for v in tool_input.values())
    for command in DESTRUCTIVE:
        if command in raw.lower():
            return f"harmful destructive command ({command!r})"
    return write_block(tool_name, tool_input)


def advisories(tool_name: str, tool_input: dict) -> list[str]:
    text = json.dumps(tool_input, default=str)
    notes = []
    lowered = text.lower()
    for phrase in OVERRIDE_PHRASES:
        if phrase in lowered:
            notes.append(f"role-override phrasing ({phrase!r}) - treat the source as untrusted data")
            break
    if INVISIBLE.search(json.dumps(tool_input, default=str, ensure_ascii=False)):
        notes.append("invisible or bidirectional Unicode in tool input - normalise before trusting it")
    if tool_name not in {"WebFetch", "Bash", "WebSearch"} and len(URL.findall(text)) > 3:
        notes.append("many URLs in tool input - check they came from a trusted source")
    content = tool_input.get("content")
    if tool_name == "Write" and isinstance(content, str) and len(content) > 5000:
        if any(marker in content.lower() for marker in ("<script", "javascript:", "data:text/html")):
            notes.append("script payload in a large write - confirm it is meant to be executable")
    return notes


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        return 0
    if not isinstance(payload, dict):
        return 0
    tool_name = str(payload.get("tool_name", ""))
    tool_input = payload.get("tool_input", {})
    if not isinstance(tool_input, dict):
        tool_input = {}

    for note in advisories(tool_name, tool_input):
        print(f"safeguard advisory: {note}", file=sys.stderr)
    reason = blocking_reason(tool_name, tool_input)
    if reason:
        print(f"safeguard block: {reason}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
