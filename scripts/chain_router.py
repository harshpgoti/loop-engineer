#!/usr/bin/env python3
"""Work chains for /loop-engine: the user's words become an ordered chain of stages.

`/loop-engine` used to route on workspace state alone, so "fix: checkout returns 500"
and "build the login feature and ship it" got the same plan-or-build answer, and every
other request got an unordered bag of library skills. Here the words pick one recipe
from `manifests/chains.json` - an ordered list of stages such as implement -> test ->
review -> security -> deploy-prep -> deploy - and each stage later loads at most three
skills. Gains halve past about three skills per step, and two routers that disagree
confuse the agent, so routing is deterministic (`AGENTS.md` #4): word-boundary phrase
hits, fixed rule order, ties broken by manifest order, never a model judgement.

This part is the routing layer. It is pure: it reads the manifest and a few workspace
facts and writes nothing, so a dry run and the real session route identically. The
rules run in the order of the spec's routing rules and the first that decides wins:

    1 normalize   2 empty      3 continuation   4 explicit pipeline   5 modifiers
    6 direct      7 named      8 scoring        9 question guard      10 unmatched
    11 mode       12 empty product              13 decision-only trim

The state layer after it freezes a routed chain, derives every stage's state from
evidence (the ledger, verdict files, TASKS.yml, the cloud inventory and the source
fingerprint - no stage status is ever stored), verifies one stage at a time, renders
the `## Chain` manifest block, runs the coverage check, and serves `loop skills chain`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "manifests/chains.json"
KINDS = ("empty", "continue", "pipeline", "direct", "named", "recipe", "menu")

_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
# `-->` and `==>` count as one arrow; a bare `>` is an arrow too (spec rule 1).
_ARROWS = re.compile(r"[-=]+>|\u2192|\u21d2|\u27f6|>")
_THEN = re.compile(r"(?<![\w-])then(?![\w-])")
_SLASH_NAME = re.compile(r"(?<![\w/])/([a-z0-9][a-z0-9-]*)")
_LOOP_PREFIX = "loop-"  # installed router folders carry it (install_skills.DIR_PREFIX)


def load(root: Path = ROOT) -> dict[str, Any]:
    """The chains manifest. Recipes and vocabulary are data, so a misroute is fixed there."""
    return json.loads((Path(root) / MANIFEST).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------- matching


def _alternation(phrases: Iterable[str]) -> str:
    """Longest first, so 'security review' wins over 'security' at the same position."""
    unique = sorted({p.lower() for p in phrases if p}, key=lambda p: (-len(p), p))
    return "|".join(re.escape(p) for p in unique) or r"(?!x)x"


def _bounded(phrases: Iterable[str]) -> re.Pattern[str]:
    """The skill_triggers.hits boundary: a hyphen counts as part of a word."""
    return re.compile(rf"(?<![\w-])(?:{_alternation(phrases)})(?![\w-])")


def _mask(text: str, spans: Iterable[tuple[int, int]]) -> str:
    """Blank spans out with spaces of the same length, so later positions still line up.

    A masked word can neither score nor join its neighbours into a multi-word phrase:
    phrases match single spaces only, and a mask leaves a run of them.
    """
    chars = list(text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)


def _hits(phrases: list[str], text: str) -> list[str]:
    from skill_triggers import hits

    return hits(phrases, text)


# ---------------------------------------------------------------------------- rule 1


@lru_cache(maxsize=8)
def _skill_names(root: str) -> frozenset[str]:
    from skill_triggers import skill_names

    return frozenset(skill_names(Path(root)))


def _aliases() -> dict[str, str]:
    try:
        from skill_meta import COMMAND_TO_SKILL
    except Exception as _degraded_exc:  # noqa: BLE001 - aliases are an extra, '/name' still resolves
        _degraded_note("chain_router._aliases", _degraded_exc)
        return {}
    return dict(COMMAND_TO_SKILL)


def _command_skill(token: str, names: frozenset[str] | set[str]) -> str | None:
    """The skill a typed `/token` names: an alias, a folder name, or an installed `loop-` router."""
    token = token.lower()
    aliases = _aliases()
    for candidate in (token, token[len(_LOOP_PREFIX):] if token.startswith(_LOOP_PREFIX) else ""):
        if not candidate:
            continue
        skill = aliases.get(candidate, candidate)
        if skill in names:
            return skill
    return None


def _unmangle(text: str) -> str:
    """Undo Git Bash turning `/diagnose-loop ...` into `C:/Program Files/Git/diagnose-loop ...`.

    workspace_utils.normalize_command keeps only what follows the last `/` of the whole
    string, which would also eat request text such as 'ci/cd'. So it is applied only to
    the converted path up to the first segment that is a known command; the rest of the
    request is kept as typed.
    """
    try:
        from workspace_utils import _DRIVE_PATH, normalize_command
    except Exception as _degraded_exc:  # noqa: BLE001 - unmangling is best effort
        _degraded_note("chain_router.normalize_text", _degraded_exc)
        return text
    candidate = text.replace("\\", "/")
    if not _DRIVE_PATH.match(candidate):
        return text
    names = _skill_names(str(ROOT))
    for slash in re.finditer("/", candidate):
        head = re.match(r"[A-Za-z0-9][\w-]*", candidate[slash.end():])
        if not head:
            continue
        end = slash.end() + head.end()
        if (end == len(candidate) or candidate[end].isspace()) and _command_skill(head.group(), names):
            return (normalize_command(candidate[:end]) or "") + candidate[end:]
    # No segment is a known command: a real path typed at the start ('C:/Users/me/app.py
    # breaks the ci/cd pipeline') is request text, kept whole.
    return text


def normalize_text(text: str | None) -> tuple[str, bool]:
    """(normalized text, whether arrows were typed). Spec rule 1.

    A Git Bash path conversion is undone, curly quotes are straightened so a typed
    "don't" still negates, arrows (->, =>, a Unicode arrow, >) become ' then ', and
    whitespace collapses.
    """
    raw = _unmangle(str(text or "").translate(_QUOTES).strip())
    had_arrows = bool(_ARROWS.search(raw))
    return re.sub(r"\s+", " ", _ARROWS.sub(" then ", raw)).strip(), had_arrows


# ---------------------------------------------------------------------------- rule 5


def _empty_modifiers() -> dict[str, Any]:
    return {
        "ship_requested": False, "ship_words": [], "conditional_deploy": False, "prelaunch": False,
        "no_tail": False, "light": False, "planless": False, "commit_requested": False,
        "env_hint": "", "security_relevant": False, "skipped": {}, "ignored": [], "vetoed": [], "until": "",
    }


ALWAYS_RUNS = " always runs"  # the ignored-skip note for a never_skip stage the chain has
UNATTENDED_NEVER = "automation"  # the intent an unattended run never routes to: a run never schedules runs


def _negations(low: str, data: dict[str, Any], mods: dict[str, Any],
               negated_envs: list[str] | None = None) -> list[tuple[int, int]]:
    """'don't deploy' skips deploy; 'don't run tests' is recorded and ignored.

    implement, test and review can never be skipped, so a request to skip them is kept
    in `ignored` for the report instead of silently dropped. Veto-only targets (commit)
    only cancel their own word. The ship negators ('not', 'never', 'hold off on') also
    negate a deploy target ('not shipping it'), and a negated deploy keeps its
    environment ('don't deploy to prod'), so that environment is never read as the target.
    """
    neg = data["modifiers"]["negation"]
    gap = int(neg.get("max_gap_words", 2))
    targets = _alternation(neg["targets"])
    patterns = [re.compile(rf"(?<![\w-])(?:{_alternation(neg['words'])})\s+(?:[\w']+\s+){{0,{gap}}}?({targets})(?![\w-])")]
    ship_negators = data["modifiers"]["ship"].get("negated_by", [])
    if ship_negators:
        deploy_targets = _alternation(t for t, stage in neg["targets"].items() if stage == "deploy")
        patterns.append(re.compile(
            rf"(?<![\w-])(?:{_alternation(ship_negators)})\s+(?:[\w']+\s+){{0,{gap}}}?({deploy_targets})(?![\w-])"
        ))
    env = data["modifiers"]["env"]
    env_tail = re.compile(rf"\s+(?:{_alternation(env['prepositions'])})\s+(?:the\s+)?({_alternation(env['words'])})(?![\w-])")
    spans: list[tuple[int, int]] = []
    for pattern in patterns:
        for match in pattern.finditer(low):
            if any(start < match.end() and match.start() < end for start, end in spans):
                continue
            stage = neg["targets"][match.group(1)]
            said = match.group(0)
            end = match.end()
            if stage == "deploy":
                tail = env_tail.match(low, end)
                if tail:
                    end = tail.end()
                if negated_envs is not None:
                    # '' marks a deploy refused outright ("don't deploy"), not only in one environment.
                    negated_envs.append(env["words"][tail.group(1)] if tail else "")
            if stage in neg.get("veto_only", []):
                mods["vetoed"].append(stage)
            elif stage in data.get("never_skip", []):
                mods["ignored"].append(f"{said}: {stage}{ALWAYS_RUNS}")
            else:
                mods["skipped"].setdefault(stage, f"user: {said}")
            spans.append((match.start(), end))
    quiet = neg.get("mask_only") or []
    if quiet:
        # 'triage these issues but don't fix anything', "don't put it on autopilot", 'never turn off
        # automation': the negated words are blanked, so neither a score, a direct phrase nor an
        # unless word reads them. Nothing is skipped or recorded: these are not stages.
        negators = _alternation([*neg["words"], *ship_negators])
        masked_only = re.compile(rf"(?<![\w-])(?:{negators})\s+(?:[\w']+\s+){{0,{gap}}}?(?:{_alternation(quiet)})(?![\w-])")
        for match in masked_only.finditer(low):
            if not any(start < match.end() and match.start() < end for start, end in spans):
                spans.append(match.span())
    return sorted(spans)


_CLAUSE_END = re.compile(r"[,;:.!?]")


def _clause(text: str, at: int) -> tuple[int, int]:
    """(start, end) of the clause around position `at`: punctuation ends a clause."""
    start = max((m.end() for m in _CLAUSE_END.finditer(text, 0, at)), default=0)
    after = _CLAUSE_END.search(text, at)
    return start, after.start() if after else len(text)


def _deferred(text: str, span: tuple[int, int], deferrals: re.Pattern[str]) -> bool:
    """'deploy to prod later', 'roll it out next week' and 'ship it, but not now' ship nothing now.

    The ship word's own clause counts, and so does a short clause right after it.
    """
    start, end = _clause(text, span[0])
    if deferrals.search(text, start, end):
        return True
    following = _CLAUSE_END.match(text, end)
    if following is None:
        return False
    nxt_start, nxt_end = _clause(text, following.end())
    tail = text[nxt_start:nxt_end]
    return len(tail.split()) <= 3 and bool(deferrals.search(tail))


def _ship(text: str, data: dict[str, Any], mods: dict[str, Any],
          held: list[tuple[int, int]] | None = None, refused: list[str] | None = None) -> list[tuple[int, int]]:
    """Ship verbs, not ship nouns: 'after the last deploy', 'a ship date' and 'deploy logs' ask for nothing.

    Deploy-prep phrases are blanked first so 'deploy preparation' is never a ship request,
    and a `/deploy` token is left for named-skill matching (naming it ships, see route).
    A ship verb right after a negator ('never deploy', "don't release it") skips deploy,
    and one in a deferred clause ('deploy to prod later') asks for nothing now: both
    spans go to `held`, so their words neither score nor name an environment.
    """
    vocab = data["modifiers"]
    ship = vocab["ship"]
    env_words = vocab["env"]["words"]
    objects = ship.get("objects", [])
    obj = rf"(?:\s+(?:{_alternation(objects)}))?" if objects else ""
    patterns = [re.compile(
        rf"(?<![\w/-])(?:{_alternation(ship['verbs'])}){obj}"
        rf"(?:\s+to\s+(?P<to>[\w-]+)|\s+(?P<env>{_alternation(env_words)}))?(?![\w-])"
    )]
    patterns += [re.compile(rf"(?<![\w/-])(?:{extra})") for extra in ship.get("patterns", [])]
    negators = ship.get("negated_by", [])
    negated = re.compile(rf"(?<![\w-])(?:{_alternation(negators)})\s+(?:[\w']+\s+){{0,2}}$") if negators else None
    # R20: Hindi negates right next to the verb, before or after it ('deploy mat karo',
    # 'mat deploy karo'). Only adjacent: 'kar do na' asks, and 'na ho to deploy' is a condition.
    adjacent = _alternation(ship.get("negated_adjacent", [])) or "(?!)"
    adjacent_before = re.compile(rf"(?<![\w'-])(?:{adjacent})\s+$")
    adjacent_after = re.compile(rf"\s+(?:{adjacent})(?![\w'-])")
    deferrals = _bounded(ship.get("deferred_by", []))
    prepless = _mask(text, [m.span() for m in _bounded(vocab["deploy_prep"]).finditer(text)])
    guards = set(ship.get("noun_guards", []))
    follows = set(ship.get("noun_follow", []))
    found = sorted((m for p in patterns for m in p.finditer(prepless)), key=lambda m: (m.start(), -m.end()))
    spans: list[tuple[int, int]] = []
    held = held if held is not None else []
    refused = refused if refused is not None else []
    for match in found:
        if any(start < match.end() and match.start() < end for start, end in spans + held):
            continue
        before = re.search(r"([\w']+)\s+$", prepless[: match.start()])
        aux = _alternation(ship.get("noun_follow_aux", [])) or "(?!)"
        after = re.match(rf"\s+(?:(?:{aux})\s+)?([\w']+)", prepless[match.end():])
        if (before and before.group(1) in guards) or (after and after.group(1) in follows):
            continue
        negator = negated.search(prepless[: match.start()]) if negated else None
        before_verb = adjacent_before.search(prepless[: match.start()])
        after_verb = adjacent_after.match(prepless, match.end())
        if negator or before_verb or after_verb:
            start = min(m.start() for m in (negator, before_verb) if m) if negator or before_verb else match.start()
            end = after_verb.end() if after_verb else match.end()
            held.append((start, end))
            refused.append(prepless[start:end])
            mods["skipped"].setdefault("deploy", f"user: {prepless[start:end].strip()}")
            continue
        if _deferred(prepless, match.span(), deferrals):
            held.append(match.span())
            mods["ignored"].append(f"{match.group(0)}: deferred - deploy is not requested now")
            continue
        spans.append(match.span())
        mods["ship_words"].append(match.group(0))
        groups = match.groupdict()
        env = groups.get("env") or groups.get("to") or ""
        if env in env_words and not mods["env_hint"]:
            mods["env_hint"] = env_words[env]
    return spans


def _env_hint(text: str, data: dict[str, Any], anchors: Iterable[int] = ()) -> str:
    """The environment the request names as the deploy target, or ''.

    'to/on/in/into <env>' counts only after a ship verb or `/deploy` in the same clause
    ('deploy the hotfix to prod'), or right after a deploy noun ('deployment to staging').
    'the bug in production' names where a bug is, not where to deploy. `/deploy prod`
    names it with no preposition.
    """
    env = data["modifiers"]["env"]
    words = _alternation(env["words"])
    slash = re.search(rf"(?<![\w-])/deploy\s+(?:(?:to|on|into)\s+)?(?:the\s+)?({words})(?![\w-])", text)
    if slash:
        return env["words"][slash.group(1)]
    anchors = sorted(set(anchors) | {m.start() for m in re.finditer(r"(?<![\w-])/deploy(?![\w-])", text)})
    pattern = re.compile(rf"(?<![\w-])(?:{_alternation(env['prepositions'])})\s+(?:the\s+)?({words})(?![\w-])")
    noun = re.compile(r"(?<![\w-])(?:deployment|deployments|deploy|release|rollout)\s+$")
    follows = set(data["modifiers"]["ship"].get("noun_follow", []))
    for match in pattern.finditer(text):
        start, _ = _clause(text, match.start())
        if any(start <= at < match.start() for at in anchors):
            return env["words"][match.group(1)]
        after = re.match(r"\s+([\w']+)", text[match.end():])
        if noun.search(text, start, match.start()) and not (after and after.group(1) in follows):
            # 'the rollout to staging' names a target; 'deploy to prod failed' names where it broke.
            return env["words"][match.group(1)]
    return ""


def _conditional_deploy(text: str, data: dict[str, Any], shipped: bool) -> bool:
    """'if env available then ask for deployment': deploy waits for a target, nobody is asked to ship."""
    cond = data["modifiers"]["conditional_deploy"]
    pattern = re.compile(
        rf"(?<![\w-])(?:{_alternation(cond['words'])})(?![\w-])[^.!?;]{{0,{int(cond.get('within', 40))}}}?"
        rf"(?<![\w-])(?:{_alternation(cond['targets'])})(?![\w-])"
    )
    if not pattern.search(text):
        return False
    return shipped or bool(_bounded(cond.get("deploy_words", [])).search(text))


def security_relevant(text: str, data: dict[str, Any]) -> bool:
    """The request (or, in the state layer, a changed path) touches auth, money, data or secrets."""
    vocab = data["modifiers"]["security_relevant"]
    pattern = rf"(?<![\w-])(?:{_alternation(vocab['prefixes'])})"
    if vocab.get("anywhere"):
        pattern += rf"|{_alternation(vocab['anywhere'])}"
    return bool(re.search(pattern, text.lower()))


def modifiers(text: str, data: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """(modifiers, masked lower-case text). Spec rule 5.

    Negations, ship verbs, prelaunch and planless phrases are blanked out of the text
    that is scored, so 'build the login feature and ship it' scores build-feature, not
    deploy, and 'security review before launch' does not score release-prep.
    Deploy-prep phrases stay: they are release-prep triggers.
    """
    vocab = data["modifiers"]
    mods = _empty_modifiers()
    low = text.lower()
    negated_envs: list[str] = []
    unnegated = _mask(low, _negations(low, data, mods, negated_envs))
    held: list[tuple[int, int]] = []
    refused: list[str] = []
    ship_spans = _ship(unnegated, data, mods, held, refused)
    spans = list(ship_spans)
    unnegated = _mask(unnegated, held)
    for key in ("prelaunch", "planless"):
        found = [m.span() for m in _bounded(vocab[key]).finditer(unnegated)]
        mods[key] = bool(found)
        spans += found
    mods["no_tail"] = bool(_bounded(vocab["no_tail"]).search(unnegated))
    mods["light"] = bool(_bounded(vocab["light"]).search(unnegated))
    mods["env_hint"] = mods["env_hint"] or _env_hint(unnegated, data, [start for start, _ in ship_spans])
    excluded = [env for env in negated_envs if env]
    if excluded and len(excluded) == len(negated_envs) and not refused and mods["ship_words"] \
            and mods["env_hint"] not in excluded:
        # "don't deploy to prod, deploy to staging instead" and "ship it, just don't deploy to
        # prod": the deploy stays, and prod is excluded. A plain "don't deploy" still skips it.
        if str(mods["skipped"].get("deploy", "")).startswith("user: "):
            del mods["skipped"]["deploy"]
        mods["env_excluded"] = sorted(set(excluded))
    mods["conditional_deploy"] = _conditional_deploy(unnegated, data, bool(mods["ship_words"]))
    mods["ship_requested"] = bool(mods["ship_words"]) and not mods["conditional_deploy"]
    commit = vocab["commit"]
    mods["commit_requested"] = "commit" not in mods["vetoed"] and (
        bool(_bounded(commit["words"]).search(unnegated))
        or (bool(commit.get("implied_by_ship")) and mods["ship_requested"])
    )
    mods["security_relevant"] = security_relevant(low, data)
    until = _until_span(low, data)
    mods["until"] = _until_text(low, until)
    if until is not None:
        spans.append(until)  # the predicate scores nothing: 'until there are no errors' is no bug
    return mods, _mask(unnegated, spans)


def _until_span(low: str, data: dict[str, Any]) -> tuple[int, int] | None:
    """The first until pattern's match, with any 'and no errors' that joins it (until.joined)."""
    vocab = data["modifiers"].get("until") or {}
    for pattern in vocab.get("patterns", []):
        found = re.search(pattern, low)
        if found:
            start, end = found.span()
            joined = [re.compile(p) for p in vocab.get("joined", [])]
            more = True
            while more:
                more = False
                for join in joined:
                    nxt = join.match(low, end)
                    if nxt and nxt.end() > end:
                        end, more = nxt.end(), True
            return start, end
    return None


def _until_text(low: str, span: tuple[int, int] | None) -> str:
    return re.sub(r"^until\s+", "", low[span[0]:span[1]]).strip()[:SHOWN_TEXT] if span else ""


def _until(low: str, data: dict[str, Any]) -> str:
    """The done predicate the request names ('until it passes', 'until p95 < 200ms'), or ''.

    The chain spec's `## Done when` takes it (see manifest_block); it scores nothing, so
    modifiers() blanks its span before scoring. 'until monday' and 'until the worker gets
    oom-killed' name no predicate.
    """
    return _until_text(low, _until_span(low, data))


def _request_ship(mods: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """A copy of the modifiers with ship-requested on: the deploy recipe, a typed deploy
    segment or a named `/deploy`. A conditional ('if an environment is available') still
    waits for a target, and 'don't commit' still holds.
    """
    mods = dict(mods)
    if mods.get("conditional_deploy") or "deploy" in (mods.get("skipped") or {}):
        return mods  # '-> no deploy' and "don't deploy" never ship, and so never commit
    mods["ship_requested"] = True
    if data["modifiers"]["commit"].get("implied_by_ship") and "commit" not in mods.get("vetoed", []):
        mods["commit_requested"] = True
    return mods


# ---------------------------------------------------------------------------- rule 7


def named_skills(text: str, data: dict[str, Any], names: Iterable[str]) -> tuple[list[str], str]:
    """(skills the request names, in order of mention; masked lower-case text). Spec rule 7.

    `/name` always counts (aliases resolve through skill_meta.COMMAND_TO_SKILL). A
    multi-word name counts spaced or hyphenated ('deployment plan'), but a one-word name
    only as `/name`: 'deploy', 'docs' and 'test' are everyday words. The orchestrator's
    own name is masked and ignored.
    """
    names = frozenset(names)
    low = text.lower()
    orchestrator = data.get("orchestrator", "loop-engine")
    found: list[tuple[int, str]] = []
    spans: list[tuple[int, int]] = []
    for match in _SLASH_NAME.finditer(low):
        skill = _command_skill(match.group(1), names)
        if skill is None:
            continue
        spans.append(match.span())
        if skill != orchestrator:
            found.append((match.start(), skill))
    masked = _mask(low, spans)
    for skill in sorted((n for n in names if "-" in n), key=lambda n: (-len(n), n)):
        pattern = _bounded({skill, skill.replace("-", " ")})
        hits = [m.span() for m in pattern.finditer(masked)]
        if not hits:
            continue
        masked = _mask(masked, hits)
        if skill != orchestrator:
            found.append((hits[0][0], skill))
    ordered: list[str] = []
    for _, skill in sorted(found):
        if skill not in ordered:
            ordered.append(skill)
    return ordered, masked


def _named_except(masked: str, passed: list[tuple[int, int]], data: dict[str, Any],
                  names: Iterable[str]) -> tuple[list[str], str]:
    """named_skills, except that a direct phrase passed on to scoring names no skill: 'the fact check
    button crashes on save' is a bug report, not a request for the fact-check skill. The phrase
    itself still scores."""
    if not passed:
        return named_skills(masked, data, names)
    hidden = _mask(masked, passed)
    named, blanked = named_skills(hidden, data, names)
    return named, "".join(" " if b == " " and h != " " else m for m, h, b in zip(masked, hidden, blanked))


def _strip_orchestrator(text: str, data: dict[str, Any], names: frozenset[str]) -> str:
    """'/loop-engine build X' is 'build X': the entry command itself routes nowhere."""
    match = re.match(r"\s*/([A-Za-z0-9][\w-]*)\s*", text)
    if match and _command_skill(match.group(1), names) == data.get("orchestrator", "loop-engine"):
        return text[match.end():]
    return text


# ---------------------------------------------------------------------------- rule 4


def _segment_stage(segment: str, aliases: dict[str, list[str]]) -> tuple[str, str] | None:
    """(stage, alias) for the longest stage alias a pipeline segment contains."""
    best: tuple[str, str] | None = None
    for stage, words in aliases.items():
        for word in words:
            if _bounded([word]).search(segment) and (best is None or len(word) > len(best[1])):
                best = (stage, word.lower())
    return best


def pipeline(text: str, data: dict[str, Any], *, arrows: bool | None = None) -> dict[str, Any] | None:
    """The chain typed as a pipeline ('develop -> QE -> security'), or None. Spec rule 4.

    Applies with arrows and at least two stage segments, or 'then' and at least three.
    Unknown segments are dropped and repeats removed. Test and review are inserted after
    a code stage because code is never shipped unreviewed, and deploy-prep before deploy.
    Pass `arrows` when `text` was already normalized (the arrows are gone by then).
    """
    if arrows is None:
        text, arrows = normalize_text(text)
    rules = data.get("pipeline", {})
    segments = [seg.strip(" ,;.!?") for seg in _THEN.split(text.lower())]
    found = [(seg, _segment_stage(seg, data["stage_aliases"])) for seg in segments if seg]
    mapped = [hit for _, hit in found if hit]
    needed = rules.get("min_segments_arrows", 2) if arrows else rules.get("min_segments_then", 3)
    if len(mapped) < needed:
        return None
    # A segment that names no stage is dropped, and said so ('dev': not a stage), unless it
    # is the condition of a conditional deploy ('if env available then ask for deployment').
    cond = data["modifiers"].get("conditional_deploy", {})
    condition = _bounded(cond.get("words", []))
    dropped = [f"'{seg}': not a stage" for seg, hit in found if hit is None and not condition.match(seg)]
    stages: list[str] = []
    for stage, _ in mapped:
        if stage not in stages:
            stages.append(stage)
    inserted: dict[str, str] = {}
    code = [i for i, stage in enumerate(stages) if stage in data.get("code_stages", ["implement"])]
    if code:
        at = code[-1]
        for required in data.get("required_after_change", ["test", "review"]):
            if required in stages:
                at = max(at, stages.index(required))
                continue
            stages.insert(at + 1, required)
            inserted[required] = "required after a code change"
            at += 1
    if "deploy" in stages and "deploy-prep" not in stages[: stages.index("deploy")]:
        if "deploy-prep" in stages:
            stages.remove("deploy-prep")
        else:
            inserted["deploy-prep"] = "precedes deploy"
        stages.insert(stages.index("deploy"), "deploy-prep")
    if code and "deploy" in stages:
        # 'implement -> deploy -> test': code is never offered for deploy untested and
        # unreviewed, so the checks typed after deploy move ahead of deploy-prep.
        gate = stages.index("deploy-prep")
        late = [s for s in stages[gate:] if s in ("test", "review", "security")]
        first_code = next(i for i, stage in enumerate(stages) if stage in data.get("code_stages", ["implement"]))
        if first_code < gate and late:
            stages = [s for s in stages if s not in late]
            gate = stages.index("deploy-prep")
            stages[gate:gate] = late
            dropped += [f"'{stage}' after deploy: test, review and security run before deploy" for stage in late]
    label = rules.get("code_label", "build-feature") if stages[0] == "implement" else rules.get("other_label", "custom")
    return {"stages": stages, "label": label, "inserted": inserted, "matched": [alias for _, alias in mapped],
            "ignored": dropped}


# ---------------------------------------------------------------------------- rule 8


def score(masked: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    """Every recipe with a trigger hit, best first. Spec rule 8.

    A trigger with a space scores 2 and any other 1; a recipe's except phrases are
    blanked for that recipe only ('fix a typo' is not a bug). A held trigger counts
    only while its group holds (_group_holds). Ties go to the recipe listed first in
    the manifest.
    """
    ranked = []
    for index, recipe in enumerate(data["recipes"]):
        text = masked
        if recipe.get("except"):
            text = _mask(text, [m.span() for m in _bounded(recipe["except"]).finditer(text.lower())])
        matched = _hits(recipe["triggers"], text)
        for group in recipe.get("held") or []:
            held = set(matched) & set(group.get("triggers") or [])
            if held and not _group_holds(group, text, data):
                matched = [trigger for trigger in matched if trigger not in held]
        points = sum(2 if " " in trigger else 1 for trigger in matched)
        if points:
            ranked.append({"intent": recipe["intent"], "score": points, "matched": matched, "index": index})
    ranked.sort(key=lambda item: (-item["score"], item["index"]))
    return ranked


def _group_holds(group: dict[str, Any], text: str, data: dict[str, Any]) -> bool:
    """A held trigger group counts only with one of its `needs` words outside the trigger (with
    `needs_after_work`, only after a work verb), none of its `unless` words, and, when `questions`
    is false, not in a question.

    'every night' schedules a run only when the request names something a run does ('run the
    tests every night'); 'send a digest email to users every week' is product work, 'the tests
    fail every night' is a bug, and 'why does the build fail every night?' is a question.
    """
    needs = group.get("needs") or []
    triggers = _bounded(group.get("triggers") or [])
    if needs and group.get("needs_after_work"):
        # 'add a "schedule a nightly" option to the export dialog' is product work: a setup phrase after a
        # work verb needs a run's object too ('create a nightly run of the evals').
        first = triggers.search(text)
        if first is None or not _bounded(data.get("work_verbs", [])).search(text, 0, first.start()):
            needs = []
    if needs and not _names_object(data, needs, _mask(text, [m.span() for m in triggers.finditer(text)])):
        return False  # the trigger's own words ('schedule a run') hold nothing
    if _hits(group.get("unless") or [], text):
        return False
    return group.get("questions", True) or not _question(text, data)


def _names_object(data: dict[str, Any], needs: Any, text: str) -> bool:
    """One of `needs` in the text: its own word list, or the name of a shared list such as
    loop_objects (words, plus patterns like 'review the open prs')."""
    if isinstance(needs, str):
        shared = data.get(needs) or {}
        return bool(_hits(list(shared.get("words") or []), text)) or any(
            re.search(pattern, text) for pattern in shared.get("patterns") or [])
    return bool(_hits(list(needs or []), text))


def _recurrence(data: dict[str, Any], masked: str) -> dict[str, set[str]]:
    """{intent: recurrence phrases heard}: the triggers of each recipe's recurrence groups in the text."""
    heard: dict[str, set[str]] = {}
    for recipe in data.get("recipes", []):
        for group in recipe.get("held") or []:
            found = _hits(group.get("triggers") or [], masked) if group.get("recurrence") else []
            if found:
                heard.setdefault(recipe["intent"], set()).update(found)
    return heard


def _recurring(data: dict[str, Any], low: str, masked: str, ranked: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The ranked recipe a held recurrence phrase sets up, when it outranks single work; else None.

    'every night review the code' and 'every night fix ci' name a Loop object, so their
    recurrence group holds and the recipe with recurrence_wins (automation) wins over the
    code-review or fix-bug that scores higher. A group that does not hold left its phrase out
    of `matched` ('add a feature that emails users every morning' stays a feature), and a
    negated schedule word keeps the plain ranking ("don't schedule it, just review the code
    every night"). An unattended run has no automation in `ranked`.
    """
    heard = _recurrence(data, masked)
    for item in ranked:
        wins = _recipe_by_intent(data, item["intent"]).get("recurrence_wins")
        if not isinstance(wins, dict) or not set(item["matched"]) & heard.get(item["intent"], set()):
            continue
        return None if _negated(low, data, list(wins.get("unless_negated") or [])) else item
    return None


def _negated(low: str, data: dict[str, Any], words: list[str]) -> bool:
    """One of `words` within negation.max_gap_words after a negator ("don't schedule it", 'never automate')."""
    if not words:
        return False
    neg = data["modifiers"]["negation"]
    negators = _alternation([*neg["words"], *data["modifiers"]["ship"].get("negated_by", [])])
    gap = int(neg.get("max_gap_words", 2))
    return bool(re.search(rf"(?<![\w-])(?:{negators})\s+(?:[\w']+\s+){{0,{gap}}}?(?:{_alternation(words)})(?![\w-])",
                          low))


# ---------------------------------------------------------------------------- workspace facts


class _Facts:
    """Workspace facts, each read once and only if a rule asks.

    `None` means an empty, uninitialized folder with no source tree - what a dry run
    without a workspace and a brand-new product folder look like.
    """

    def __init__(self, workspace: Path | None) -> None:
        self.workspace = workspace
        self._cache: dict[str, bool] = {}

    def _get(self, key: str, read: Callable[[Path], bool]) -> bool:
        if key not in self._cache:
            self._cache[key] = bool(self.workspace is not None and read(self.workspace))
        return self._cache[key]

    @property
    def plan_initialized(self) -> bool:
        return self._get("plan_initialized", _plan_initialized)

    @property
    def tasks_exist(self) -> bool:
        return self._get("tasks_exist", lambda ws: (ws / "TASKS.yml").is_file())

    @property
    def source_tree(self) -> bool:
        return self._get("source_tree", _source_tree)

    @property
    def unattended(self) -> bool:
        if "unattended" not in self._cache:
            self._cache["unattended"] = _unattended(self.workspace)
        return self._cache["unattended"]


def _unattended(workspace: Path | None) -> bool:
    """Nobody is watching (scripts/unattended.py): the runner's env flag, or the workspace session says so."""
    import unattended

    return unattended.is_unattended(workspace)


def _plan_initialized(workspace: Path) -> bool:
    """`not session_lifecycle._plan_needs_bootstrap(workspace)`, same logic.

    Not imported: session_lifecycle pulls in the session store and every router, and
    routing must stay a cheap, write-free read.
    """
    main_plan = workspace / "plan" / "main_plan.md"
    if not main_plan.exists():
        return False
    try:
        text = main_plan.read_text(encoding="utf-8", errors="ignore")
    except OSError as _degraded_exc:
        _degraded_note("chain_router._plan_initialized", _degraded_exc)
        return False
    return bool(text.strip()) and "UNINITIALIZED" not in text.upper()


def _source_tree(workspace: Path) -> bool:
    try:
        from build_phase import _has_source_tree
    except Exception as _degraded_exc:  # noqa: BLE001 - reported, then treated as no tree
        _degraded_note("chain_router._source_tree", _degraded_exc)
        return False
    return _has_source_tree(workspace)


# ---------------------------------------------------------------------------- gates


def _gate(expr: str | None, known: Callable[[str], bool | None]) -> tuple[bool | None, str]:
    """Evaluate a `when` with what route time knows: True, False, or None plus the residual.

    Evidence predicates (deploy-target, not-verified, code-changed, ...) are unknown
    until the state layer reads the ledger, so they survive in the residual and the
    stage stays in the chain; a term that is already false drops out.
    """
    residual = []
    for term in str(expr or "always").split("|"):
        open_atoms: list[str] = []
        value: bool | None = True
        for atom in (a.strip() for a in term.split("+")):
            truth = known(atom.lstrip("!"))
            if truth is not None and atom.startswith("!"):
                truth = not truth
            if truth is False:
                value = False
                break
            if truth is None:
                value = None
                open_atoms.append(atom)
        if value is True:
            return True, ""
        if value is None:
            residual.append("+".join(open_atoms))
    return (None, "|".join(residual)) if residual else (False, "")


def _known(mods: dict[str, Any], mode: str, facts: _Facts, flags: dict[str, bool]) -> Callable[[str], bool | None]:
    secure = bool(mods.get("security_relevant"))
    fixed: dict[str, Callable[[], bool | None]] = {
        "always": lambda: True,
        "ship-requested": lambda: bool(mods.get("ship_requested")),
        "prelaunch": lambda: bool(mods.get("prelaunch")),
        "no-tail": lambda: bool(mods.get("no_tail")),
        "commit-requested": lambda: bool(mods.get("commit_requested")),
        "plan-mode": lambda: mode == "plan",
        "plan-free": lambda: mode == "plan-free",
        "plan-initialized": lambda: facts.plan_initialized,
        "no-source-tree": lambda: not facts.source_tree,
        "decision-only": lambda: flags.get("decision_only", False),
        "workspace-question": lambda: flags.get("workspace_question", False),
        # A changed path can still make work security-relevant, so only 'yes' is known now,
        # and a small diff is never small when it is security-relevant.
        "security-relevant": lambda: True if secure else None,
        "small-diff": lambda: False if secure else None,
    }
    return lambda name: fixed[name]() if name in fixed else None


def stage_when(data: dict[str, Any], entry: dict[str, Any]) -> str:
    """A recipe stage's gate: tail rule, its own when, the library stage's when, or always."""
    name = entry["stage"]
    if entry.get("tail"):
        return data["tail_rules"][name]
    return entry.get("when") or data["stages"].get(name, {}).get("when") or "always"


def resolve_stage(data: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    """The library stage with one recipe's overrides applied: what the stage picks from.

    Specialist order is the library stage's 'always' entries, then the recipe's `add`,
    then the rest of the library list, so tdd stays right behind the primary skills and
    a recipe's own specialists come before the generic ones. A skill listed twice keeps
    its first position.
    """
    name = entry["stage"]
    named = data.get("named_chain", {})
    if name == named.get("stage", "named"):
        return {"stage": name, "exit": named.get("exit", "evidence-or-change"), "approval": False,
                "when": entry.get("when", "always"), "primary": list(entry.get("skills", [])), "specialists": []}
    library = data["stages"][name]
    primary = list(entry.get("primary", library.get("primary", [])))
    base = [dict(item) for item in library.get("specialists", [])]
    ordered = [s for s in base if s.get("when") == "always"]
    ordered += [dict(item) for item in entry.get("add", [])]
    ordered += [s for s in base if s.get("when") != "always"]
    seen = set(primary)
    specialists = []
    for item in ordered:
        if item["skill"] not in seen:
            seen.add(item["skill"])
            specialists.append(item)
    resolved = {"stage": name, "exit": library["exit"], "when": stage_when(data, entry),
                "approval": entry.get("approval", library.get("approval", False)),
                "primary": primary, "specialists": specialists}
    for key in ("default", "plan_file", "plan_file_no_source"):
        if key in library:
            resolved[key] = library[key]
    if entry.get("forced"):
        resolved["forced"] = list(entry["forced"])
    return resolved


def _lists(data: dict[str, Any], entry: dict[str, Any], skill: str) -> bool:
    resolved = resolve_stage(data, entry)
    return skill in resolved["primary"] or skill == resolved.get("default") or any(
        s["skill"] == skill for s in resolved["specialists"]
    )


# ---------------------------------------------------------------------------- route


def _result(kind: str, text: str, mods: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    mods = mods if mods is not None else _empty_modifiers()
    result: dict[str, Any] = {
        "kind": kind, "intent": None, "label": None, "matched": [], "stages": [], "stage_defs": [],
        "gates": {}, "inserted": {}, "mode": "plan-free", "modifiers": mods,
        "ignored": list(mods.get("ignored", [])), "skipped": dict(mods.get("skipped", {})),
        "forced": [], "forced_stages": {}, "named": [], "menu": [], "recommended": None,
        "bootstrap_plan": False, "question": False, "workspace_question": False, "decision_only": False,
        "resumed": False, "scores": [], "ambiguous_with": "", "reply": "", "rule": 0, "text": text, "original": "",
    }
    result.update(extra)
    return result


def _previous_defs(previous: dict[str, Any]) -> list[dict[str, Any]]:
    """The stored chain's stage list; plain names are accepted too."""
    return [dict(s) if isinstance(s, dict) else {"stage": str(s)} for s in previous.get("stages") or [] if s]


SHIP_TAIL_ADDED = "ship asked mid-chain"


def _resume(kind: str, text: str, previous: dict[str, Any], mods: dict[str, Any], rule: int,
            data: dict[str, Any], *, unattended: bool = False) -> dict[str, Any]:
    """Keep the active chain as stored. Ship words ship it, adding the deploy tail if it has none.

    Nothing is re-routed: the definition was frozen when the chain started, so an edit
    to chains.json never changes a running chain. 'ship it' on a chain that changes code
    but has no deploy appends deploy-prep and deploy (CR-03), keeping the chain and its
    evidence. A chain that only reviews, writes docs, decides or answers ships nothing,
    and neither does one whose deploy the user declined, nor an unattended run.
    """
    defs = _previous_defs(previous)
    stages = [d["stage"] for d in defs]
    kept = {**_empty_modifiers(), **dict(previous.get("modifiers") or {})}
    declined = "deploy" in dict(previous.get("skipped") or {})
    tail: list[str] = []
    if mods.get("ship_requested") and "deploy" not in stages and _ships(previous, data) and not unattended:
        tail = [name for name in ("deploy-prep", "deploy") if name not in stages]
        defs += [{"stage": name, "when": "ship-requested", "inserted": SHIP_TAIL_ADDED} for name in tail]
        stages += tail
    if mods.get("ship_requested") and "deploy" in stages and not declined:
        kept["ship_requested"] = True
        kept["commit_requested"] = kept.get("commit_requested") or mods.get("commit_requested", False)
    if mods.get("env_hint"):
        kept["env_hint"] = mods["env_hint"]
    result = _result(kind, text, kept, stages=stages, stage_defs=defs, resumed=True, rule=rule)
    for key in ("intent", "label", "matched", "mode", "skipped", "ignored", "inserted", "forced", "forced_stages",
                "named", "bootstrap_plan", "question", "workspace_question", "decision_only", "reply", "gates"):
        if previous.get(key) is not None:
            result[key] = json.loads(json.dumps(previous[key]))
    if tail:
        result["inserted"] = {**dict(result.get("inserted") or {}), **{name: SHIP_TAIL_ADDED for name in tail}}
    return result


def _ships(previous: dict[str, Any], data: dict[str, Any]) -> bool:
    """The active chain can ship: it has a deploy stage, or it changes code and can gain one.

    A chain whose deploy the user declined, or one that only decides or answers, cannot.
    """
    stages = [d["stage"] for d in _previous_defs(previous)]
    if "deploy" in dict(previous.get("skipped") or {}):
        return False
    if any(previous.get(key) for key in ("decision_only", "question", "workspace_question")):
        return False
    return "deploy" in stages or any(name in data.get("code_stages", []) for name in stages)


def _is_continuation(low: str, data: dict[str, Any], mods: dict[str, Any]) -> bool:
    """A continuation phrase, alone or with ship words and filler ('yes, ship it')."""
    phrases = _bounded(data.get("continuation", []))
    if not phrases.search(low):
        return False
    rest = phrases.sub(" ", low)
    for words in mods.get("ship_words", []):
        rest = rest.replace(words, " ")
    rest = _bounded(data.get("continuation_fillers", [])).sub(" ", rest)
    return not re.sub(r"[\W_]+", "", rest)


def _ship_only(low: str, data: dict[str, Any], mods: dict[str, Any]) -> bool:
    """'ship it' or 'deploy it to staging' alone: a ship request with nothing else to do."""
    if not mods.get("ship_requested"):
        return False
    rest = low
    for words in mods.get("ship_words", []):
        rest = rest.replace(words, " ")
    env = data["modifiers"]["env"]
    filler = [*data.get("continuation", []), *data.get("continuation_fillers", []), *env["prepositions"], *env["words"]]
    rest = _bounded(filler).sub(" ", rest)
    return not re.sub(r"[\W_]+", "", rest)


def _chain(defs: list[dict[str, Any]], known: Callable[[str], bool | None]) -> tuple[list[str], dict[str, str]]:
    """(stages offered at route time, residual gate per stage the evidence decides later)."""
    stages, gates = [], {}
    for entry in defs:
        value, residual = _gate(entry.get("when"), known)
        if entry.get("forced"):
            value, residual = True, ""  # a skill the user named runs, whatever its stage's gate says
        if value is False:
            continue
        stages.append(entry["stage"])
        if value is None:
            gates[entry["stage"]] = residual
    return stages, gates


def _recipe_defs(data: dict[str, Any], recipe: dict[str, Any], mods: dict[str, Any]) -> list[dict[str, Any]]:
    defs = []
    for entry in recipe["stages"]:
        item = {"stage": entry["stage"], "when": stage_when(data, entry)}
        for key in ("primary", "add", "approval"):
            if key in entry:
                item[key] = json.loads(json.dumps(entry[key]))
        defs.append(item)
    if mods.get("conditional_deploy") and any(d["stage"] == "deploy" for d in defs):
        # 'deploy it if an environment is available': deploy waits for a target alone,
        # and deploy-prep comes along with it so deploy is never offered unprepared.
        for item in defs:
            if item["stage"] == "deploy":
                item["when"] = "deploy-target"
            elif item["stage"] == "deploy-prep" and "deploy-target" not in item["when"].split("|"):
                item["when"] = f"{item['when']}|deploy-target"
    return defs


def _force(data: dict[str, Any], defs: list[dict[str, Any]], skills: list[str],
           unattended: bool = False) -> dict[str, str]:
    """A named non-anchor skill joins the first stage that lists it, else the first stage.

    In an unattended run a forced deploy joins only a stage that lists it: on any other stage
    it would park that stage for a person, and a review must run (F-O).
    """
    placed: dict[str, str] = {}
    for skill in skills:
        listing = (d for d in defs if d["stage"] in data["stages"] and _lists(data, d, skill))
        target = next(listing, None if unattended and skill == "deploy" else defs[0] if defs else None)
        if target is None:
            continue
        target.setdefault("forced", []).append(skill)
        placed[skill] = target["stage"]
    return placed


def _empty_product(data: dict[str, Any], defs: list[dict[str, Any]], intent: str | None,
                   mods: dict[str, Any], facts: _Facts, decision_only: bool) -> tuple[bool, dict[str, str]]:
    """Rule 12: an idea typed into an empty folder plans first, and only then is a plan bootstrapped."""
    builds = any(d["stage"] == "implement" for d in defs) or intent == "plan-product"
    if not builds or decision_only or mods.get("planless"):
        return False, {}
    if facts.plan_initialized or facts.source_tree:
        return False, {}
    if defs and defs[0]["stage"] == "plan":
        return True, {}
    defs.insert(0, {"stage": "plan", "when": "always", "inserted": "empty product"})
    return True, {"plan": "empty product"}


def _mode(mods: dict[str, Any], facts: _Facts) -> str:
    """Rule 11: plan mode needs an initialized plan and TASKS.yml; 'no plan' forces plan-free."""
    if mods.get("planless"):
        return "plan-free"
    return "plan" if facts.plan_initialized and facts.tasks_exist else "plan-free"


def _not_in_chain(ignored: list[str], defs: list[dict[str, Any]]) -> list[str]:
    """SAF-11: 'review always runs' only for a stage the chain has; otherwise say what does happen."""
    names = {d["stage"] for d in defs}
    ships = bool(names & {"deploy-prep", "deploy"})
    notes = []
    for note in ignored:
        said, _, tail = str(note).rpartition(": ")
        stage = tail[: -len(ALWAYS_RUNS)] if tail.endswith(ALWAYS_RUNS) else ""
        if not said or not stage or stage in names:
            notes.append(note)
        elif stage == "review" and ships:
            notes.append(f"{said}: review runs before deploy unless an Approve already covers this source")
        else:
            notes.append(f"{said}: {stage} is not a stage of this chain")
    return notes


def _finish(data: dict[str, Any], result: dict[str, Any], defs: list[dict[str, Any]], facts: _Facts) -> dict[str, Any]:
    mods = result["modifiers"]
    if mods.get("ship_requested") and not any(d["stage"] == "deploy" for d in defs):
        # A chain with no deploy stage cannot ship: like a continuation (see _resume), the
        # ship words are kept for the report but ask for nothing, and an implied commit goes.
        mods = dict(mods)
        mods["ship_requested"] = False
        mods["commit_requested"] = "commit" not in mods.get("vetoed", []) and bool(
            _bounded(data["modifiers"]["commit"]["words"]).search(str(result.get("text") or "").lower()))
        if _recipe_by_intent(data, str(result.get("intent") or "")).get("ships") is False:
            # F-J: 'triage and fix the open bugs, then ship it to prod' - issue-triage never deploys, and
            # the route record says so in modifiers.ignored. The manifest says it once, on its Request
            # line ('ship asked - ... run /deploy after'), so it stays off the printed Ignored line.
            words = ", ".join(str(word) for word in mods.get("ship_words") or []) or "ship"
            note = f"{words}: {result.get('label') or result.get('intent')} has no deploy stage, run /deploy after"
            mods["ignored"] = [*(mods.get("ignored") or []), note]
        result["modifiers"] = mods
    result["ignored"] = _not_in_chain(result.get("ignored") or [], defs)
    bootstrap, inserted = _empty_product(data, defs, result["intent"], mods, facts, result["decision_only"])
    flags = {"decision_only": result["decision_only"], "workspace_question": result.get("workspace_question", False)}
    stages, gates = _chain(defs, _known(mods, result["mode"], facts, flags))
    result.update(stage_defs=defs, stages=stages, gates=gates, bootstrap_plan=bootstrap,
                  inserted={**result["inserted"], **inserted})
    return result


def _menu(data: dict[str, Any], low: str, mode: str) -> tuple[list[dict[str, str]], str | None]:
    """Rule 10: no guess. The top three candidates plus a recommended default; nothing is written."""
    by_intent = {r["intent"]: r for r in data["recipes"]}
    ranked = [item["intent"] for item in score(low, data)]
    options = [i for i in ranked + list(data.get("menu", {}).get("options", [])) if i in by_intent]
    chosen = list(dict.fromkeys(options))[:3]
    menu = [{"intent": i, "example": by_intent[i]["example"], "reply": by_intent[i].get("reply", "")} for i in chosen]
    return menu, data.get("menu", {}).get("recommended", {}).get(mode)


def route(text: str | None, workspace: Path | str | None = None, *, previous: dict[str, Any] | None = None,
          data: dict[str, Any] | None = None, root: Path = ROOT) -> dict[str, Any]:
    """Route one request to a chain. Pure: reads the manifest and workspace facts, writes nothing.

    `previous` is the active chain definition (resumed by empty text and continuation
    phrases). `data` and `root` let a coverage check route against another manifest.
    `original` is the text as typed, for display; the state layer redacts it before storing.
    """
    result = _route(text, Path(workspace) if workspace is not None else None, previous,
                    data if data is not None else load(root), root)
    # As typed, minus a Git Bash path conversion: the stored request, the plan-mode focus
    # tasks and the same-words resume all read it.
    result["original"] = _unmangle(str(text or "").strip())
    return result


_PICK = re.compile(r"\s*([a-z][a-z-]*[a-z])\s*:\s+\S")


def _picked_recipe(low: str, data: dict[str, Any]) -> dict[str, Any] | None:
    """The recipe a request names in front of itself ('<recipe>: <the words>'), or None."""
    found = _PICK.match(low)
    name = found.group(1) if found else ""
    return next((r for r in data["recipes"] if r["intent"] == name and name not in PICK_NEVER), None)


def _route(text: str | None, workspace: Path | None, previous: dict[str, Any] | None, data: dict[str, Any],
           root: Path) -> dict[str, Any]:
    facts = _Facts(workspace)
    names = _skill_names(str(root))
    normalized, arrows = normalize_text(text)
    normalized = _strip_orchestrator(normalized, data, names)
    low = normalized.lower()

    if not low.strip():
        if previous:
            return _resume("empty", normalized, previous, _empty_modifiers(), rule=2, data=data)
        return _result("empty", normalized, rule=2)

    mods, masked = modifiers(normalized, data)
    if _is_continuation(low, data, mods):
        if previous:
            return _resume("continue", normalized, previous, mods, rule=3, data=data, unattended=facts.unattended)
        if not mods["ship_words"]:
            # Nothing to continue: like empty text, today's /loop-engine routing applies.
            return _result("continue", normalized, mods, rule=3)
        # 'yes, ship it' with no active chain is a ship request: rules 4-10 decide.
    elif previous and _ship_only(low, data, mods) and _ships(previous, data):
        # A bare 'ship it' mid-chain ships that chain, so its review is never dropped by a
        # swap to the deploy recipe. A chain that cannot ship routes as before.
        return _resume("continue", normalized, previous, mods, rule=3, data=data, unattended=facts.unattended)

    mode = _mode(mods, facts)
    asked = _question(low, data)
    question = bool(asked)
    if question and _one_clause(low):
        # 'can we ship it today?' and 'how does the pipeline deploy to staging?' ask about
        # shipping; they request nothing, so they neither ship nor commit.
        mods = _unship(mods, low, data)
    base = {"mode": mode, "question": question}
    recipes = {r["intent"]: r for r in data["recipes"]}

    pinned = _job_recipe(workspace, data) if facts.unattended else ""
    if pinned:
        # F-K: a scheduled run works its job's recipe, whatever the request's words score.
        return _recipe_route(data, recipes[pinned], normalized, mods, facts, base, masked, matched=[pinned], rule=7,
                             ranked=score(masked, data))

    picked = None if facts.unattended else _picked_recipe(low, data)
    if picked is not None:
        # 'fix-bug: the total is wrong with a discount' - a recipe named in front of the request, as the
        # menu asks for it. The words stay in the chain, so its stages still match their signals on them.
        # Never unattended: there the words may be someone else's, and nothing in them picks the route.
        return _recipe_route(data, picked, normalized, mods, facts, base, masked, matched=[picked["intent"]], rule=7)

    piped = pipeline(normalized, data, arrows=arrows)
    if piped:
        return _pipeline_route(data, piped, normalized, mods, facts, base)

    passed: list[tuple[int, int]] = []  # direct phrases passed on: they name no skill either
    for target in data.get("direct", []):
        if target.get("when") == "plan-initialized" and not facts.plan_initialized:
            continue
        if facts.unattended and target.get("intent") == UNATTENDED_NEVER:
            continue  # a run never schedules runs, nor turns them off
        spans = [m.span() for m in _bounded(target.get("phrases", [])).finditer(masked)]
        spans += [m.span() for p in target.get("patterns", []) for m in re.finditer(p, masked)]
        matched = _hits(target.get("phrases", []), masked)
        matched += [p for p in target.get("patterns", []) if re.search(p, masked)]
        first = min((start for start, _ in spans), default=None)
        if matched and target.get("needs") and not _names_object(data, target["needs"], _mask(masked, spans)):
            # 'overnight, run the evals' sets up a job; 'overnight, refactor the parser' names no run's object.
            passed += spans
            continue
        if matched and (_hits(target.get("unless", []), masked)
                        # 'the triage screen crashes when nurses triage new reports' is a bug report
                        or (first is not None and _hits(target.get("unless_before", []), masked[:first]))
                        # 'how should we triage new bugs?' asks; 'is this a duplicate issue?' is the request
                        or (question and target.get("skip_questions") and not _starts_sentence(masked, spans))):
            # 'triage these reports and fix the ones that reproduce' asks for more than triage
            passed += spans
            continue
        if matched and target.get("yields_to_work"):
            if first is not None and _bounded(data.get("work_verbs", [])).search(masked, 0, first):
                # 'add a search bar and run the tests': the tests are a stage of that work.
                masked = _mask(masked, spans)
                continue
        if matched:
            defs = [{"stage": stage, "when": "always"} for stage in target["stages"]]
            result = _result("direct", normalized, mods, intent=target.get("intent", target["name"]),
                             label=target.get("label") or target["name"], direct=target["name"], matched=matched,
                             reply=target.get("reply", ""), rule=6, **base)
            return _finish(data, result, defs, facts)
    typed = re.sub(r"[\W_]+", " ", low).strip()
    exact = next((r for r in data["recipes"] if typed in (r["intent"], r["intent"].replace("-", " "))), None)
    if exact is not None:
        # A recipe named as the whole reply, as the menu shows it ('fix-bug').
        return _recipe_route(data, exact, normalized, mods, facts, base, masked, matched=[exact["intent"]], rule=7,
                             ranked=score(masked, data))

    named, masked = _named_except(masked, passed, data, names)
    if "deploy" in named:
        mods = _request_ship(mods, data)  # typing /deploy is the plainest ship request there is
    ranked = score(masked, data)
    if facts.unattended:
        ranked = [item for item in ranked if item["intent"] != UNATTENDED_NEVER]
    if named:
        # 'every morning /blast-radius the main branch': the named chain runs now. A recurrence phrase
        # alone does not make a schedule of it; the Request line shows the recipe as also matched.
        recurring = {} if facts.unattended else _recurrence(data, masked)
        ranked = [item for item in ranked if not set(item["matched"]) <= recurring.get(item["intent"], set())]
        routed = _named_branch(data, recipes, named, normalized, mods, facts, base, masked, ranked)
        also = next((intent for intent in recurring if intent != routed.get("intent")), "")
        if also and not routed.get("ambiguous_with"):
            routed["ambiguous_with"] = also
        return routed

    if not question and _ship_led(low, mods, data):
        # 'deploy the api to staging': a deploy of what exists, not a build of the api.
        return _recipe_route(data, recipes["deploy"], normalized, mods, facts, base, masked,
                             matched=list(mods["ship_words"][:1]), rule=8, ranked=ranked)

    research = recipes.get("research")
    if question and (not ranked or ranked[0]["score"] <= 1 or ranked[0]["intent"] in ("research", "onboarding")):
        if research is not None:
            matched = _hits(research["triggers"], masked) or [asked]
            return _recipe_route(data, research, normalized, mods, facts, base, masked,
                                 matched=matched, rule=9, ranked=ranked)

    if ranked:
        best = _recurring(data, low, masked, ranked) or _work_first(data, recipes, masked, ranked) or ranked[0]
        return _recipe_route(data, recipes[best["intent"]], normalized, mods, facts, base, masked,
                             matched=best["matched"], rule=8, ranked=ranked)

    fallback = _fallback(data, low, mods, facts, masked)
    if fallback:
        intent, matched = fallback
        return _recipe_route(data, recipes[intent], normalized, mods, facts, base, masked, matched=matched, rule=10)

    menu, recommended = _menu(data, low, mode)
    return _result("menu", normalized, mods, menu=menu, recommended=recommended, rule=10, **base)


def _named_branch(data: dict[str, Any], recipes: dict[str, dict[str, Any]], named: list[str], normalized: str,
                  mods: dict[str, Any], facts: _Facts, base: dict[str, Any], masked: str,
                  ranked: list[dict[str, Any]]) -> dict[str, Any]:
    """Rule 7: an anchor picks its recipe, a real recipe match takes the named skills, else they are the chain."""
    anchors = data.get("anchors", {})
    anchor = next((skill for skill in named if skill in anchors), None)
    if anchor:
        return _recipe_route(data, recipes[anchors[anchor]], normalized, mods, facts, base, masked,
                             matched=[anchor], named=named, forced=[s for s in named if s != anchor], rule=7,
                             ranked=ranked)
    if ranked and _takes_named(data, recipes[ranked[0]["intent"]], ranked[0], named):
        best = ranked[0]
        return _recipe_route(data, recipes[best["intent"]], normalized, mods, facts, base, masked,
                             matched=best["matched"], named=named, forced=list(named), rule=7, ranked=ranked)
    return _named_route(data, named, normalized, mods, facts, base)


def _starts_sentence(text: str, spans: Iterable[tuple[int, int]]) -> bool:
    """A match that opens the request or a sentence of it ('... hallucinating? check the claims')."""
    return any(re.fullmatch(r"(?:.*[.?!:;])?\W*", text[:start], re.S) for start, _ in spans)


def _job_recipe(workspace: Path | None, data: dict[str, Any]) -> str:
    """F-K: the recipe of the scheduled job this unattended run works, or ''.

    The run's session meta names it when the runner wrote it there; else the job's entry
    in plan/SCHEDULES.json, read in the run's worktree and then in the main workspace. A
    recipe the manifest does not know, or automation, pins nothing.
    """
    if workspace is None:
        return ""
    try:
        import unattended

        context = unattended.run_context(workspace)
        run = unattended._meta(workspace).get("run")
    except Exception as _degraded_exc:  # noqa: BLE001 - no run context: the request routes as typed
        _degraded_note("chain_router._job_recipe", _degraded_exc)
        return ""
    recipe = str(run.get("recipe") or "") if isinstance(run, dict) else ""
    job = str(context.get("job") or "")
    if not recipe and job:
        try:
            import schedules
            from scheduled_run import home_workspace

            places = [Path(workspace).resolve(), home_workspace(workspace)]
        except Exception as _degraded_exc:  # noqa: BLE001 - the worktree's own spec still counts
            _degraded_note("chain_router._job_recipe", _degraded_exc)
            return ""
        for place in dict.fromkeys(places):
            try:
                found = schedules.find_job(schedules.read_spec(place), job)
            except Exception:  # noqa: BLE001 - a missing or unreadable spec names no job here
                found = None
            if found and found.get("recipe"):
                recipe = str(found["recipe"])
                break
    known = {str(r.get("intent")) for r in data.get("recipes", [])}
    return recipe if recipe in known and recipe != UNATTENDED_NEVER else ""


def _question(low: str, data: dict[str, Any]) -> str:
    """The word that makes the request a question (rule 9), or ''.

    'why', 'how', 'explain' ... always ask. 'do', 'is', 'when' ... ask only before a
    subject or auxiliary ('do we', 'when will') or with a '?', because 'do the
    migration' and 'when ready, ship it' are requests that must not become research.
    """
    vocab = data["modifiers"]["question"]
    match = re.match(rf"\s*({_alternation([*vocab['words'], *vocab.get('aux', [])])})(?![\w-])", low)
    if not match:
        return ""
    word = match.group(1)
    if word in vocab["words"] or low.rstrip().endswith("?"):
        return word
    following = re.match(r"\W*([\w']+)", low[match.end():])
    return word if following and following.group(1) in vocab.get("aux_next", []) else ""


def _one_clause(low: str) -> bool:
    """No sentence after the first: 'why does checkout 500? fix it' asks, then instructs."""
    return len([part for part in re.split(r"[?!.](?=\s|$)", low) if part.strip()]) <= 1


def _unship(mods: dict[str, Any], low: str, data: dict[str, Any]) -> dict[str, Any]:
    """The modifiers with the ship words of a question dropped; an explicit 'commit' still counts."""
    if not mods.get("ship_words"):
        return mods
    mods = dict(mods)
    mods.update(ship_words=[], ship_requested=False, env_hint="")
    mods["commit_requested"] = "commit" not in mods.get("vetoed", []) and bool(
        _bounded(data["modifiers"]["commit"]["words"]).search(low))
    return mods


def _takes_named(data: dict[str, Any], recipe: dict[str, Any], best: dict[str, Any], named: list[str]) -> bool:
    """A named skill joins the best-scoring recipe only when that recipe is a real match.

    One generic word must not turn 'fix the deployment plan' into a bug hunt: the recipe
    needs a score of 2, or a first stage that lists the named skill. Otherwise the named
    skills are the chain.
    """
    if best["score"] >= 2:
        return True
    first = dict(recipe["stages"][0]) if recipe.get("stages") else None
    return first is not None and first["stage"] in data["stages"] and any(_lists(data, first, s) for s in named)


def _ship_led(low: str, mods: dict[str, Any], data: dict[str, Any]) -> bool:
    """'deploy the api to staging' or 'redeploy the api': the request opens with its ship verb.

    It must start with redeploy, or name an environment for a definite object, and ask
    for no new work ('deploy the fix for the login bug', 'ship the new flow' build first).
    """
    words = list(mods.get("ship_words") or [])
    if not words or not mods.get("ship_requested") or mods.get("conditional_deploy"):
        return False
    cfg = data.get("ship_led") or {}
    lead = _alternation(cfg.get("lead_in", []))
    rest = low[re.match(rf"[\s,]*(?:(?:{lead})(?![\w-])[\s,]*)*", low).end():]
    if not rest.startswith(words[0]):
        return False
    after = rest[len(words[0]):]
    if _bounded(data.get("work_verbs", [])).search(after):
        return False
    if _bounded(cfg.get("new_work_words", [])).search(words[0] + after):
        return False
    tokens = re.findall(r"[\w']+", words[0] + after)
    if tokens and tokens[0] == "redeploy":
        return True
    if len(tokens) > 1 and tokens[1] == "it":
        return True  # 'ship it once the tests pass': ship what exists, nothing new to build
    return bool(mods.get("env_hint")) and len(tokens) > 1 and tokens[1] in cfg.get("definite", [])


_CLAUSE_JOIN = re.compile(r"[,;]|(?<![\w-])(?:and|then|with|plus)(?![\w-])")


def _work_first(data: dict[str, Any], recipes: dict[str, dict[str, Any]], masked: str,
                ranked: list[dict[str, Any]]) -> dict[str, Any] | None:
    """'implement sso login and get a security review': the work wins over its own stage.

    A stage recipe (add-tests, code-review, security-review) gives way when a work verb
    with its own object comes first, in an earlier clause; the best recipe whose first
    stage is work runs instead, and its own test, review and security stages cover the
    stage words. 'add unit tests for the endpoint' and 'review my changes and make the
    fixes' keep their stage recipe: there the verb governs the stage noun, or comes after it.
    """
    best = ranked[0]
    if best["intent"] not in data.get("stage_recipes", []):
        return None
    trigger = _bounded(best["matched"]).search(masked)
    if trigger is None:
        return None
    verb = _bounded(data.get("work_verbs", [])).search(masked, 0, trigger.start())
    if verb is None:
        return None
    between = masked[verb.end():trigger.start()]
    join = _CLAUSE_JOIN.search(between)
    if join is None or not re.search(r"\w", between[: join.start()]):
        return None
    work = set(data.get("work_stages", []))
    for item in ranked[1:]:
        recipe = recipes[item["intent"]]
        if item["intent"] not in data.get("stage_recipes", []) and recipe["stages"][0]["stage"] in work:
            return item
    return None


def _fallback(data: dict[str, Any], low: str, mods: dict[str, Any], facts: _Facts,
              masked: str = "") -> tuple[str, list[str]] | None:
    """Rule 10 before the menu: a held trigger with nothing to hold it names its own recipe ('send a
    digest email to users every week' builds a feature), ship words deploy, prelaunch words prepare,
    an empty folder plans an idea.

    The idea is read from the masked text, so a refused or deferred ship ('deploy mat karo') is no idea.
    A held trigger names its recipe only when the rest of the request still asks for something: a bare
    'every night' or 'hi every morning' gets the menu. A request that names only a done predicate
    ("don't stop until the tests pass") works toward it in until.else's recipe.
    """
    text = masked or low
    for recipe in data.get("recipes", []):
        for group in recipe.get("held") or []:
            found = _hits(group.get("triggers") or [], text) if group.get("else") else []
            if found and not _hits(group.get("unless") or [], text) \
                    and _idea(_mask(text, [m.span() for m in _bounded(found).finditer(text)]), data):
                return str(group["else"]), found
    otherwise = (data["modifiers"].get("until") or {}).get("else") or {}
    if mods.get("until") and otherwise.get("recipe") and not _hits(otherwise.get("unless") or [], mods["until"]):
        return str(otherwise["recipe"]), [f"until {mods['until']}"]
    if mods.get("ship_words"):
        return "deploy", list(mods["ship_words"])
    if mods.get("prelaunch"):
        return "release-prep", _hits(data["modifiers"]["prelaunch"], low)
    if not facts.plan_initialized and not facts.source_tree and _idea(masked or low, data):
        return "plan-product", []
    return None


def _idea(low: str, data: dict[str, Any]) -> bool:
    """R17: enough words to plan from once greetings, thanks and filler go ('hi' is not a product)."""
    stop = set(data.get("idea_stoplist", []))
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9'-]*", low) if w not in stop]
    return len(words) >= int(data.get("idea_min_words", 2))


def _recipe_route(data: dict[str, Any], recipe: dict[str, Any], text: str, mods: dict[str, Any], facts: _Facts,
                  base: dict[str, Any], masked: str, *, matched: list[str], rule: int, named: list[str] | None = None,
                  forced: list[str] | None = None, ranked: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if "ship-requested" in recipe.get("sets", []):
        mods = _request_ship(mods, data)
    defs = _recipe_defs(data, recipe, mods)
    # Rule 13: 'council: postgres or dynamo?' asks for a decision, not a build. Judged on
    # the recipe's own scored triggers, so an anchor such as /plan-loop does not hide it.
    scored = next((r["matched"] for r in ranked or [] if r["intent"] == recipe["intent"]), [])
    decision_only = bool(scored) and set(scored) <= set(recipe.get("decision_only") or [])
    if decision_only:
        defs = defs[:1]
    research_words = _hits(_recipe_by_intent(data, "research").get("triggers", []), masked) if base["question"] else []
    placed = _force(data, defs, list(forced or []), unattended=facts.unattended)
    result = _result("recipe", text, mods, intent=recipe["intent"], label=recipe["intent"], matched=list(matched),
                     named=list(named or []), forced=list(forced or []), forced_stages=placed,
                     decision_only=decision_only, reply=recipe.get("reply", ""), rule=rule,
                     workspace_question=bool(base["question"]) and not research_words,
                     scores=[{"intent": r["intent"], "score": r["score"]} for r in (ranked or [])[:3]], **base)
    result["ambiguous_with"] = _runner_up(recipe["intent"], ranked, rule)
    return _finish(data, result, defs, facts)


def _runner_up(intent: str, ranked: list[dict[str, Any]] | None, rule: int) -> str:
    """R12: a scored tie between two specialist recipes, broken silently by tie order, is shown.

    build-feature is left out: it ties with a specialist by design, and the specialist wins.
    """
    top = list(ranked or [])[:2]
    if rule != 8 or len(top) < 2 or top[0]["score"] != top[1]["score"] or "build-feature" in (top[0]["intent"], top[1]["intent"]):
        return ""
    pair = [top[0]["intent"], top[1]["intent"]]
    return pair[1] if pair[0] == intent else pair[0] if pair[1] == intent else ""


def _recipe_by_intent(data: dict[str, Any], intent: str) -> dict[str, Any]:
    return next((r for r in data["recipes"] if r["intent"] == intent), {})


def _named_route(data: dict[str, Any], named: list[str], text: str, mods: dict[str, Any], facts: _Facts,
                 base: dict[str, Any]) -> dict[str, Any]:
    """No recipe matched the rest of the words: the named skills are the chain (at most three)."""
    chain = data.get("named_chain", {})
    cap = int(data.get("max_stage_skills", 3))
    defs = [{"stage": chain.get("stage", "named"), "when": "always", "skills": named[:cap]}]
    defs += [dict(item) for item in chain.get("then", [])]
    if mods.get("ship_requested") and "deploy" not in named and not facts.unattended:
        # '/cicd-release ship it to prod': the ship goes through deploy-prep and the deploy
        # stage's single approval ask, never through the named skill alone. Nobody is there
        # to answer that ask in an unattended run, so its ship words add nothing.
        defs += [{"stage": "deploy-prep", "when": "ship-requested"}, {"stage": "deploy", "when": "ship-requested"}]
    result = _result("named", text, mods, intent="named", label="named: " + ", ".join(named[:cap]),
                     matched=list(named), named=list(named), reply=chain.get("reply", ""), rule=7, **base)
    return _finish(data, result, defs, facts)


def _pipeline_route(data: dict[str, Any], piped: dict[str, Any], text: str, mods: dict[str, Any], facts: _Facts,
                    base: dict[str, Any]) -> dict[str, Any]:
    """Rule 4: the stages as typed. An explicit deploy segment asks to ship unless a conditional gates it."""
    stages = piped["stages"]
    conditional = bool(mods.get("conditional_deploy"))
    if "deploy" in stages:
        mods = _request_ship(mods, data)
    deploy_when = "deploy-target" if conditional else "ship-requested"
    defs = []
    for stage in stages:
        when = "always"
        if stage == "deploy" or (stage == "deploy-prep" and stage in piped["inserted"]):
            when = deploy_when
        item = {"stage": stage, "when": when}
        if stage in piped["inserted"]:
            item["inserted"] = piped["inserted"][stage]
        defs.append(item)
    label = piped["label"]
    reply = _recipe_by_intent(data, label).get("reply") or data.get("pipeline", {}).get("reply", "")
    result = _result("pipeline", text, mods, intent=label, label=label, matched=piped["matched"],
                     inserted=dict(piped["inserted"]), reply=reply, rule=4, **base)
    result["ignored"] += list(piped.get("ignored") or [])
    return _finish(data, result, defs, facts)


# ---------------------------------------------------------------------------- state: vocabulary
#
# Everything below reads evidence: the ledger, verdict files, TASKS.yml, the cloud
# inventory and the source fingerprint. Only `verify_stage` and the CLI write, and
# only the ledger, the event log and .loop/session.json. No stage status is ever
# stored: it is derived again on every call, so a chain resumes from whatever the
# evidence says, in any tool, after any context reset.

INTENTS = (
    "security-review", "performance", "fix-bug", "refactor", "add-tests", "code-review", "docs", "frontend",
    "data-ml", "agent-product", "ops-reliability", "deploy", "release-prep", "build-feature", "automation",
    "issue-triage", "plan-product", "research", "onboarding", "loop-meta", "workspace-admin",
)
PREDICATES = frozenset({
    "always", "plan-mode", "plan-free", "plan-mode-uncovered", "plan-initialized", "no-source-tree",
    "blocking-doubts", "decision-only", "signal", "words", "workspace-question", "no-test-command",
    "lint-configured", "format-configured", "eval-cases", "agent-product", "frontend-signals", "ship-requested",
    "prelaunch", "commit-requested", "no-tail", "provider-undecided", "deploy-target", "small-diff",
    "source-changed", "code-changed", "docs-changed", "not-verified", "no-security-verdict", "security-relevant",
    "unreviewed",
})
EXITS = frozenset({
    "build-ready", "decision-recorded", "reconciled", "red-then-changed", "source-changed", "tests-changed",
    "evidence", "evals-current", "verified", "review-verdict", "security-verdict", "release-ready", "deployed",
    "evidence-or-change", "noted", "schedule-ready",
})
STATES = ("done", "current", "pending", "skipped", "not-offered", "blocked")
SESSION_KEY = "chain"
RUNNER = "skills/loop-engine/chain.md"
CHAIN_SPEC = "plan/CHAIN_SPEC.md"
CODE_REVIEW = "plan/CODE_REVIEW.md"
EXTERNAL_REVIEW = "plan/REVIEW.md"
SECURITY_REVIEW = "plan/SECURITY_REVIEW.md"
SECURITY_FINDINGS = "plan/SECURITY_FINDINGS.json"
RECONCILE_REPORT = "plan/RECONCILE_REPORT.md"
DECISION_FILES = ("DECISIONS.md", "plan/DECISIONS.md")
PLAN_FREE_BLOCKER = "Product plan is uninitialized."
RECIPE_NOTE = "chains.json changed since this chain started; the frozen stages still apply"
TEXT_CAP = 500
SHOWN_TEXT = 160
TASK_BUILT = ("review", "verifying", "done", "completed", "complete")
TASK_DONE = ("done", "completed", "complete")
DOC_SUFFIXES = (".md", ".mdx", ".rst", ".txt", ".adoc")
VERDICTS = ("Approve", "Warning", "Block")
_VERDICT = re.compile(r"(?:(?:final\s+|overall\s+)?verdict\s*[:=-]?\s*)?(approved?|warning|block(?:ed)?)", re.I)
# A last line that starts with Block reads as Block, whatever follows ("Block - the retry never ends"):
# a review that blocks must never close the stage. Approve and Warning stay exact.
_BLOCK_LEAD = re.compile(r"(?:(?:final\s+|overall\s+)?verdict\s*[:=-]?\s*)?block(?:ed)?\b(?!\s*[:=]?\s*(?:no|none)\b)", re.I)
_ACCEPTANCE_HEAD = re.compile(r"\s{0,3}#{1,6}\s*acceptance\b|\s*(?:\*\*|__)?acceptance(?:\s+criteria)?\s*:?\s*(?:\*\*|__)?\s*:?\s*$",
                              re.I)
_ACCEPTANCE_ITEM = re.compile(r"\s*(?:[-*+]\s+|\d+[.)]\s+|AC-\d+\b\s*[:.)-]?\s*)\S", re.I)
_HEADING = re.compile(r"\s{0,3}#{1,6}\s")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git's empty tree: the base of a repo with no commit
SNAPSHOT_CAP = 300  # start-snapshot paths kept in session.json; a path past the cap counts as changed
LOOP_CREATED = ("skills/README.md",)  # memory_paths.ensure_memory_layout writes it at every session start
# Files the loop writes itself: never the evidence that a stage's work happened.
LOOP_WRITTEN = frozenset({"plan/SESSION_MANIFEST.md", CODE_REVIEW, EXTERNAL_REVIEW, SECURITY_REVIEW, SECURITY_FINDINGS,
                          "RELEASE_CHECK.md", "DEPLOYMENT_PLAN.md", "plan/CLOUD_INVENTORY.md"})
LOOP_DIRS = (".loop", ".loop-engineer")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _epoch(stamp: Any) -> float | None:
    """An ISO time as epoch seconds; None when it is absent or unreadable."""
    if not stamp:
        return None
    try:
        parsed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _short(fingerprint: Any) -> str:
    return str(fingerprint or "")[:12]


# What a request may carry that safeguard_hook.SECRET_VALUES does not match. Kept here, not in the
# shared list, which also blocks tool calls: an unquoted password=..., an email address, a URL's
# user:password part.
_URL_CREDENTIALS = re.compile(r"(\w+://)([^/\s:@]+:[^@\s/]+)@")
_KEYED_SECRET = re.compile(
    r"(?i)\b((?:password|passwd|pwd|secret|token|api[_-]?key|client[_-]?secret)\s*[:=]\s*)(?!\[redacted)([^\s,;]+)")
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _secret_patterns() -> list[tuple[str, Any]] | None:
    try:
        from safeguard_hook import SECRET_VALUES
    except Exception as _degraded_exc:  # noqa: BLE001 - reported; the caller then stores nothing
        _degraded_note("chain_router.redact", _degraded_exc)
        return None
    return [(label, pattern if hasattr(pattern, "sub") else re.compile(str(pattern))) for label, pattern in SECRET_VALUES]


def redact(text: str | None, cap: int = TEXT_CAP) -> str:
    """The request as it may be stored: secrets replaced, then capped.

    safeguard_hook.SECRET_VALUES first, then an unquoted key=value secret, a URL's
    credentials and email addresses. Without the patterns nothing is kept - an
    unredacted request must never reach session.json just because an import failed.
    """
    patterns = _secret_patterns()
    if patterns is None:
        return ""
    clean = str(text or "")
    for label, pattern in patterns:
        clean = pattern.sub(lambda _match, label=label: f"[redacted {label}]", clean)
    clean = _URL_CREDENTIALS.sub(r"\1[redacted credentials]@", clean)
    clean = _KEYED_SECRET.sub(r"\1[redacted credential]", clean)
    clean = _EMAIL.sub("[redacted email]", clean)
    return clean[:cap]


def _secret_values(text: str) -> list[str]:
    """The secret strings redact() replaces in `text`, longest first."""
    found: set[str] = set()
    for _label, pattern in _secret_patterns() or []:
        found.update(match.group(0) for match in pattern.finditer(text))
    found.update(match.group(2) for match in _URL_CREDENTIALS.finditer(text))
    found.update(match.group(2) for match in _KEYED_SECRET.finditer(text))
    found.update(match.group(0) for match in _EMAIL.finditer(text))
    return sorted((value for value in found if value), key=len, reverse=True)


def _scrub(value: Any, secrets_found: list[str]) -> Any:
    """Every string in `value` redacted, and each secret found in the request removed in any case.

    Routing lowercases the request, so a span it keeps (a skip reason, a ship phrase, a
    matched segment) can hold a key that the case-sensitive patterns no longer match.
    """
    if isinstance(value, dict):
        return {key: _scrub(item, secrets_found) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item, secrets_found) for item in value]
    if not isinstance(value, str):
        return value
    clean = value
    for secret in secrets_found:
        clean = re.sub(re.escape(secret), "[redacted]", clean, flags=re.I)
    return redact(clean, cap=max(TEXT_CAP, len(clean)))


# ---------------------------------------------------------------------------- state: workspace reads


def _fingerprint(workspace: Path | None) -> str:
    if workspace is None:
        return ""
    try:
        from verification import source_fingerprint
    except Exception as _degraded_exc:  # noqa: BLE001 - no fingerprint: nothing can be proven to have changed
        _degraded_note("chain_router._fingerprint", _degraded_exc)
        return ""
    return source_fingerprint(workspace)


def _records(workspace: Path | None) -> list[dict[str, Any]]:
    if workspace is None:
        return []
    try:
        from verification import records
    except Exception as _degraded_exc:  # noqa: BLE001 - an unreadable ledger proves nothing
        _degraded_note("chain_router._records", _degraded_exc)
        return []
    return records(workspace)


def _tasks(workspace: Path | None) -> list[dict[str, Any]]:
    """build_phase._tasks: scope-filtered, so a sub-product chain focuses on its own tasks."""
    if workspace is None:
        return []
    try:
        from build_phase import _tasks as phase_tasks

        return [dict(t) for t in phase_tasks(workspace) if t.get("id")]
    except Exception as _degraded_exc:  # noqa: BLE001 - a malformed TASKS.yml reads as no tasks
        _degraded_note("chain_router._tasks", _degraded_exc)
        return []


def _dev_command(workspace: Path | None, key: str) -> str:
    if workspace is None:
        return ""
    try:
        from verification import _dev_config
    except Exception as _degraded_exc:  # noqa: BLE001 - reads as not configured
        _degraded_note("chain_router._dev_command", _degraded_exc)
        return ""
    entry = _dev_config(workspace).get(key)
    return str(entry.get("command") or "") if isinstance(entry, dict) else ""


def _deploy_target(workspace: Path | None, env_hint: str = "") -> dict[str, Any] | None:
    if workspace is None:
        return None
    try:
        from build_phase import deploy_target
    except Exception as _degraded_exc:  # noqa: BLE001 - no target: deploy is offered only on request
        _degraded_note("chain_router._deploy_target", _degraded_exc)
        return None
    return deploy_target(workspace, env_hint=env_hint)


def _live_envs(workspace: Path | None) -> list[str]:
    if workspace is None:
        return []
    try:
        from build_phase import _live_environments

        return sorted(_live_environments(workspace))
    except Exception as _degraded_exc:  # noqa: BLE001 - no inventory reads as nothing live
        _degraded_note("chain_router._live_envs", _degraded_exc)
        return []


def _scope_slug(workspace: Path | None) -> str:
    """The active sub-product. Read only when plan/products exists, the one place scopes live."""
    if workspace is None or not (workspace / "plan" / "products").is_dir():
        return ""
    try:
        import scope_paths

        found = scope_paths.resolve(workspace).scope
    except Exception as _degraded_exc:  # noqa: BLE001 - unresolved reads as the platform
        _degraded_note("chain_router._scope_slug", _degraded_exc)
        return ""
    return str(getattr(found, "slug", "") or "") if found is not None else ""


def _verification(workspace: Path | None) -> dict[str, Any]:
    if workspace is None:
        return {"verified": False, "reason": "no workspace", "record": None}
    try:
        from verification import status as ledger_status
    except Exception as _degraded_exc:  # noqa: BLE001 - an unreadable ledger reads as unverified
        _degraded_note("chain_router._verification", _degraded_exc)
        return {"verified": False, "reason": "verification ledger unreadable", "record": None}
    return ledger_status(workspace)


def _blob_hashes(top: Path, paths: list[str]) -> dict[str, str | None]:
    """Each path's git blob id (short), '' for a path that is gone, None where git could not hash it."""
    hashes: dict[str, str | None] = {rel: "" for rel in paths}
    present = [rel for rel in paths if (top / rel).is_file()]
    if not present:
        return hashes
    result = subprocess.run(["git", "-C", str(top), "hash-object", "--stdin-paths"],
                            input="\n".join(present) + "\n", capture_output=True, text=True, check=False,
                            encoding="utf-8", errors="replace")
    hashed = result.stdout.split()
    ok = result.returncode == 0 and len(hashed) == len(present)
    hashes.update({rel: (hashed[i][:12] if ok else None) for i, rel in enumerate(present)})
    return hashes


def _start_snapshot(workspace: Path | None) -> dict[str, Any]:
    """Git only: HEAD at the chain start, and the blob of each source path already changed then.

    A path counts as a chain change only when its content differs from the start, so
    work in progress before the chain, a commit made during it and Loop's own files at
    session start are all read the same way. At most SNAPSHOT_CAP paths are kept; one
    past the cap counts as changed, which keeps the gates on.
    """
    if workspace is None:
        return {}
    try:
        import verification

        root = verification.code_root(workspace)
        top = verification._git_top(root)
        if top is None:
            return {}
        head = verification._git(top, "rev-parse", "--verify", "--quiet", "HEAD")
        hashes = _blob_hashes(top, verification.changed_files(workspace)[:SNAPSHOT_CAP])
        return {"start_head": head.stdout.strip() if head.returncode == 0 else "",
                "start_dirty": {rel: sha for rel, sha in hashes.items() if sha is not None}}
    except Exception as _degraded_exc:  # noqa: BLE001 - no snapshot: changes read against HEAD, as before
        _degraded_note("chain_router._start_snapshot", _degraded_exc)
        return {}


def _diff_base(chain: dict[str, Any]) -> str:
    """What this chain's changes are measured against: its start commit (the empty tree before any), else HEAD."""
    if "start_head" not in chain:
        return "HEAD"
    return str(chain.get("start_head") or "") or EMPTY_TREE


def _git_changes(verification: Any, workspace: Path, root: Path, top: Path, chain: dict[str, Any]) -> list[str]:
    """Paths whose content differs from the chain start: diffed against the start commit, so a commit keeps them."""
    current = set(verification.changed_files(workspace))
    if "start_head" not in chain:
        return sorted(current)  # a chain stored before start snapshots: changes against HEAD, as before
    diff = verification._git(top, "diff", "--name-only", "--no-renames", "-z", _diff_base(chain), "--")
    if diff.returncode != 0:
        return sorted(current)  # the start commit is gone (a rebase or a gc): changes against HEAD
    since = {rel for rel in diff.stdout.split("\0")
             if rel and not verification.is_state_path(rel) and verification._scoped(rel, top, root)}
    snapshot = {str(rel): str(sha) for rel, sha in dict(chain.get("start_dirty") or {}).items()}
    candidates = since | current | set(snapshot)
    now = _blob_hashes(top, sorted(rel for rel in candidates if rel in snapshot))
    return sorted(rel for rel in candidates if rel not in snapshot or now.get(rel) != snapshot[rel])


def _walk_changes(verification: Any, root: Path, start: float | None) -> list[str]:
    """Outside git: non-state files modified since the start."""
    if start is None:
        return []
    found = []
    for count, path in enumerate(sorted(root.rglob("*"))):
        if count > 20_000:
            break
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if verification.is_state_path(rel) or any(part in verification.SKIP_DIRS for part in path.parts):
            continue
        if (_mtime(path) or 0.0) >= start:
            found.append(rel)
    return found


def _changed_since(workspace: Path | None, start: float | None, chain: dict[str, Any] | None = None) -> list[str]:
    """Source files changed in this chain, against its start rather than HEAD.

    Git: the diff against the chain's start commit plus today's changed and untracked
    paths, less every path whose content equals its start snapshot. Elsewhere: files
    modified since the start. Both skip state paths and the files session start
    creates itself (LOOP_CREATED), so the plan, the ledger and skills/README.md never
    count as a change.
    """
    if workspace is None:
        return []
    try:
        import verification

        root = verification.code_root(workspace)
        top = verification._git_top(root)
        if top is not None:
            found, base = _git_changes(verification, workspace, root, top, chain or {}), top
        else:
            found, base = _walk_changes(verification, root, start), root
        created = {(workspace / rel).resolve() for rel in LOOP_CREATED}
        return [rel for rel in found if (base / rel).resolve() not in created]
    except Exception as _degraded_exc:  # noqa: BLE001 - unknown changes read as none
        _degraded_note("chain_router._changed_since", _degraded_exc)
        return []


def _line_count(path: Path) -> int:
    try:
        return len(path.read_text(encoding="utf-8", errors="ignore").splitlines())
    except OSError:
        return 0


def _changed_lines(workspace: Path | None, files: list[str], base: str = "HEAD") -> int:
    """Changed lines in `files`: git numstat against `base` (the chain's start), else every line of a touched file.

    The fallback over-counts on purpose: when the diff cannot be measured, the change is
    not small, and security and deploy preparation stay in the chain.
    """
    if workspace is None or not files:
        return 0
    try:
        import verification

        root = verification.code_root(workspace)
        top = verification._git_top(root)
        if top is None:
            return sum(_line_count(root / rel) for rel in files)
        result = subprocess.run(["git", "-C", str(top), "diff", "--numstat", base or "HEAD", "--", *files],
                                capture_output=True, text=True, check=False, encoding="utf-8", errors="replace")
        total, seen = 0, False
        for line in result.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            if not (parts[0].isdigit() and parts[1].isdigit()):
                return 10**6  # a binary file is never a small diff
            total += int(parts[0]) + int(parts[1])
            seen = True
        return total if seen else sum(_line_count(top / rel) for rel in files)
    except Exception as _degraded_exc:  # noqa: BLE001 - unmeasured reads as large
        _degraded_note("chain_router._changed_lines", _degraded_exc)
        return 10**6


@lru_cache(maxsize=8)
def _signals(root: str) -> dict[str, tuple[str, ...]]:
    try:
        from skill_triggers import load as load_triggers
    except Exception as _degraded_exc:  # noqa: BLE001 - no signals: signal predicates stay false
        _degraded_note("chain_router._signals", _degraded_exc)
        return {}
    library = load_triggers(Path(root)).get("library", {})
    return {name: tuple(entry.get("signals") or ()) for name, entry in library.items() if isinstance(entry, dict)}


@lru_cache(maxsize=8)
def _hints(root: str) -> dict[str, str]:
    """What each library skill is for, in a few words: shown beside a specialist no signal brought in."""
    try:
        from skill_triggers import load as load_triggers
    except Exception as _degraded_exc:  # noqa: BLE001 - no hints: the names are still listed
        _degraded_note("chain_router._hints", _degraded_exc)
        return {}
    library = load_triggers(Path(root)).get("library", {})
    return {name: str(entry.get("hint") or "") for name, entry in library.items() if isinstance(entry, dict)}


@lru_cache(maxsize=8)
def _unless(root: str) -> dict[str, tuple[str, ...]]:
    """Each library skill's `unless` phrases: a signal word in another sense, blanked before matching."""
    try:
        from skill_triggers import load as load_triggers
    except Exception as _degraded_exc:  # noqa: BLE001 - no guards: the signals still match
        _degraded_note("chain_router._unless", _degraded_exc)
        return {}
    library = load_triggers(Path(root)).get("library", {})
    return {name: tuple(entry.get("unless") or ()) for name, entry in library.items() if isinstance(entry, dict)}


# ---------------------------------------------------------------------------- state: context


class _Ctx:
    """What predicates and exits read: one chain in one workspace, each fact read once.

    `used` holds the skills earlier stages already load, so a specialist runs at most
    once per chain. `truth` is the single seam a test overrides to build a synthetic
    context in which a given specialist is picked.
    """

    def __init__(self, workspace: Path | str | None, chain: dict[str, Any] | None = None, *,
                 data: dict[str, Any] | None = None, root: Path = ROOT) -> None:
        self.ws = Path(workspace) if workspace is not None else None
        self.chain = chain if chain is not None else {}
        self.root = Path(root)
        self.data = data if data is not None else load(self.root)
        self.used: set[str] = set()
        self._memo: dict[str, Any] = {}

    def memo(self, key: str, compute: Callable[[], Any]) -> Any:
        if key not in self._memo:
            self._memo[key] = compute()
        return self._memo[key]

    def truth(self, name: str, entry: dict[str, Any] | None = None) -> bool:
        """One predicate. signal and words depend on the specialist; the rest on the chain and workspace."""
        if name == "signal":
            return self._signal(entry)
        if name == "words" or name.startswith("words:"):
            return self._words(name, entry)
        return bool(self.memo("p:" + name, lambda: _PREDICATE_FUNCS[name](self)))

    @property
    def mods(self) -> dict[str, Any]:
        return dict(self.chain.get("modifiers") or {})

    @property
    def unattended(self) -> bool:
        return self.memo("unattended", lambda: _unattended(self.ws))

    @property
    def stop_at(self) -> str:
        """The run's stop_at (run.stop_at in .loop/session.json); attended, it is never read."""
        return self.memo("stop_at", lambda: _stop_at(self.ws) if self.unattended else "")

    @property
    def text(self) -> str:
        return str(self.chain.get("text") or "")

    @property
    def mode(self) -> str:
        return self.memo("mode", self._mode)

    def _mode(self) -> str:
        """The frozen mode, except that a chain opened by a plan stage builds in plan mode once it exits."""
        mode = str(self.chain.get("mode") or "plan-free")
        stages = self.chain.get("stages") or []
        first = stages[0] if stages else {}
        first = first.get("stage") if isinstance(first, dict) else str(first)
        if mode != "plan" and first == "plan" and self.ws is not None and not self.mods.get("planless"):
            if _plan_initialized(self.ws) and (self.ws / "TASKS.yml").is_file():
                return "plan"
        return mode

    @property
    def tasks(self) -> list[dict[str, Any]]:
        return self.memo("tasks", lambda: _tasks(self.ws))

    @property
    def focus(self) -> list[str]:
        """Rule 13: the stored focus plus every task compiled after the chain started."""
        def compute() -> list[str]:
            if self.mode != "plan":
                return []
            stored = [str(t) for t in self.chain.get("focus_tasks") or []]
            known = set(self.chain.get("start_tasks") or {})
            fresh = [str(t["id"]) for t in self.tasks if str(t["id"]) not in known]
            return list(dict.fromkeys(stored + fresh))
        return self.memo("focus", compute)

    def task_status(self, task_id: str) -> str:
        found = next((t for t in self.tasks if str(t.get("id")) == task_id), None)
        return str((found or {}).get("status") or "missing").lower()

    @property
    def fingerprint(self) -> str:
        return self.memo("fingerprint", lambda: _fingerprint(self.ws))

    @property
    def moved(self) -> bool:
        start = str(self.chain.get("start_fingerprint") or "")
        return bool(start) and bool(self.fingerprint) and self.fingerprint != start

    @property
    def start(self) -> float | None:
        return _epoch(self.chain.get("started_at"))

    @property
    def start_exact(self) -> float | None:
        """The start to the sub-second: start_epoch when it falls inside started_at's second, else started_at."""
        start, exact = self.start, self.chain.get("start_epoch")
        if start is not None and isinstance(exact, (int, float)) and start <= float(exact) < start + 1:
            return float(exact)
        return start

    def limit(self, key: str, default: int) -> int:
        """max_rounds or max_stage_skills as frozen at the chain start; chains.json for a chain stored before."""
        frozen = dict(self.chain.get("limits") or {})
        try:
            return int(frozen[key] if key in frozen else self.data.get(key, default))
        except (TypeError, ValueError):
            return default

    @property
    def rows(self) -> list[dict[str, Any]]:
        return self.memo("rows", lambda: _records(self.ws))

    @property
    def changes(self) -> list[str]:
        return self.memo("changes", lambda: _changed_since(self.ws, self.start_exact, self.chain) if self.moved else [])

    @property
    def diff_base(self) -> str:
        return _diff_base(self.chain)

    @property
    def target(self) -> dict[str, Any] | None:
        hint = str(self.chain.get("env_hint") or self.mods.get("env_hint") or "")
        return self.memo("target", lambda: _deploy_target(self.ws, hint))

    @property
    def verification(self) -> dict[str, Any]:
        """verification.status, read once: the test exit, not-verified and the manifest line agree."""
        return self.memo("verification", lambda: _verification(self.ws))

    @property
    def verified_at(self) -> float | None:
        """When the current source was first verified.

        Green runs and this chain's test waivers, newest first, back to the last one for
        another source: the earliest of those for this source. A same-source re-run does
        not move it, and a waiver after an edit does. With none for this source, the
        newest green run of any source.
        """
        chain_id = self.chain.get("id")
        rows = sorted((r for r in self.rows
                       if (r.get("kind") == "test" and r.get("passed"))
                       or (r.get("kind") == "waiver" and chain_id and r.get("chain") == chain_id)),
                      key=lambda r: _epoch(r.get("recorded_at")) or 0.0)
        found = None
        for row in reversed(rows):
            if row.get("fingerprint") != self.fingerprint:
                break
            found = _epoch(row.get("recorded_at")) or found
        if found is not None:
            return found
        stamps = [_epoch(r.get("recorded_at")) for r in rows if r.get("kind") == "test"]
        return max((s for s in stamps if s is not None), default=None)

    @property
    def fresh_after(self) -> float:
        """max(chain start, when this source was verified): a verdict written before either says nothing about it."""
        return max((s for s in (self.start, self.verified_at) if s is not None), default=0.0)

    def after_start(self, row: dict[str, Any]) -> bool:
        stamp, start = _epoch(row.get("recorded_at")), self.start
        return start is None or (stamp is not None and stamp >= start)

    def file_since(self, rel: str, since: float | None = None) -> bool:
        if self.ws is None:
            return False
        mtime = _mtime(self.ws / rel)
        limit = self.start if since is None else since
        return mtime is not None and (limit is None or mtime >= limit)

    def stage_rows(self, stage: str) -> list[dict[str, Any]]:
        chain_id = self.chain.get("id")
        return [r for r in self.rows
                if r.get("kind") == "stage" and r.get("chain") == chain_id and r.get("stage") == stage]

    def passed_row(self, stage: str, *, fingerprint: str | None = None, env: str | None = None) -> dict[str, Any] | None:
        for row in reversed(self.stage_rows(stage)):
            if not row.get("passed"):
                continue
            if fingerprint is not None and row.get("fingerprint") != fingerprint:
                continue
            if env is not None and row.get("env") != env:
                continue
            return row
        return None

    def _haystack(self) -> str:
        focus = set(self.focus)
        titles = [str(t.get("title") or "") for t in self.tasks if str(t.get("id")) in focus]
        return "\n".join([self.text, *titles]).lower()  # one line each: a signal's `+` terms share a sentence

    def _signal(self, entry: dict[str, Any] | None) -> bool:
        """skill_triggers.signal_hits over the skill's library signals, the request and the focus task titles."""
        from skill_triggers import signal_hits

        skill = str((entry or {}).get("skill") or "")
        signals = list(_signals(str(self.root)).get(skill, ()))
        unless = list(_unless(str(self.root)).get(skill, ()))
        return bool(signals) and bool(signal_hits(signals, self.memo("haystack", self._haystack), unless))

    def _words(self, name: str, entry: dict[str, Any] | None) -> bool:
        if ":" in name:
            words = [w.strip() for w in name.split(":", 1)[1].split(",") if w.strip()]
        else:
            words = [str(w) for w in (entry or {}).get("words") or []]
        return bool(words) and bool(_hits(words, self.text.lower()))


# ---------------------------------------------------------------------------- state: predicates


def _is_doc(rel: str) -> bool:
    path = Path(rel)
    return path.suffix.lower() in DOC_SUFFIXES or "docs" in path.parts[:-1]


def _code_suffixes() -> frozenset[str]:
    try:
        from constraints import CODE_SUFFIXES
    except Exception as _degraded_exc:  # noqa: BLE001 - the common suffixes still count
        _degraded_note("chain_router._code_suffixes", _degraded_exc)
        return frozenset({".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java"})
    return frozenset(CODE_SUFFIXES)


def _blocking(workspace: Path | None) -> list[str]:
    if workspace is None:
        return []
    try:
        from build_phase import _blocking_doubts
    except Exception as _degraded_exc:  # noqa: BLE001 - reads as no blocking doubt
        _degraded_note("chain_router._blocking", _degraded_exc)
        return []
    return list(_blocking_doubts(workspace))


def _eval_cases(workspace: Path | None) -> bool:
    if workspace is None:
        return False
    try:
        from eval_suite import discover_cases
    except Exception as _degraded_exc:  # noqa: BLE001 - reads as no cases
        _degraded_note("chain_router._eval_cases", _degraded_exc)
        return False
    return bool(discover_cases(workspace))


def _evals_needed(workspace: Path | None) -> str:
    if workspace is None:
        return ""
    try:
        from build_phase import _evals_needed as needed
    except Exception as _degraded_exc:  # noqa: BLE001 - reads as current
        _degraded_note("chain_router._evals_needed", _degraded_exc)
        return ""
    return needed(workspace)


def _p_small_diff(ctx: _Ctx) -> bool:
    """After implement: one changed file and at most five changed lines, or light words.

    Never small when security-relevant. A moved fingerprint with no changed file listed
    (the work was committed) is not small either: an unknown diff keeps security and
    deploy preparation in the chain.
    """
    if ctx.truth("security-relevant"):
        return False
    if ctx.mods.get("light"):
        return True
    if not ctx.moved:
        return False
    files = ctx.changes
    return len(files) == 1 and _changed_lines(ctx.ws, files, ctx.diff_base) <= 5


def _p_deploy_target(ctx: _Ctx) -> bool:
    target = ctx.target
    return target is not None and bool(target.get("named") or target.get("existing"))


def _p_unreviewed(ctx: _Ctx) -> bool:
    """No Approve or Warning review, recorded by any chain, covers the current source."""
    return not any(row.get("kind") == "stage" and row.get("stage") == "review" and row.get("fingerprint") == ctx.fingerprint
                   and int(row.get("exit_code") or 0) == 0 and row.get("verdict") in ("Approve", "Warning")
                   for row in ctx.rows)


def _p_security_relevant(ctx: _Ctx) -> bool:
    return bool(ctx.mods.get("security_relevant")) or any(security_relevant(rel, ctx.data) for rel in ctx.changes)


_PREDICATE_FUNCS: dict[str, Callable[[_Ctx], bool]] = {
    "always": lambda ctx: True,
    "plan-mode": lambda ctx: ctx.mode == "plan",
    "plan-free": lambda ctx: ctx.mode != "plan",
    "plan-mode-uncovered": lambda ctx: ctx.mode == "plan" and not ctx.focus,
    "plan-initialized": lambda ctx: ctx.ws is not None and _plan_initialized(ctx.ws),
    "no-source-tree": lambda ctx: not (ctx.ws is not None and _source_tree(ctx.ws)),
    "blocking-doubts": lambda ctx: bool(_blocking(ctx.ws)),
    "decision-only": lambda ctx: bool(ctx.chain.get("decision_only")),
    "workspace-question": lambda ctx: bool(ctx.chain.get("workspace_question")),
    "no-test-command": lambda ctx: not _dev_command(ctx.ws, "test"),
    "lint-configured": lambda ctx: bool(_dev_command(ctx.ws, "lint")),
    "format-configured": lambda ctx: bool(_dev_command(ctx.ws, "format")),
    "eval-cases": lambda ctx: _eval_cases(ctx.ws),
    "agent-product": lambda ctx: ctx.chain.get("intent") == "agent-product" or ctx._signal({"skill": "agent-builder"}),
    "frontend-signals": lambda ctx: ctx._signal({"skill": "frontend-animation"}),
    "ship-requested": lambda ctx: bool(ctx.mods.get("ship_requested")),
    "prelaunch": lambda ctx: bool(ctx.mods.get("prelaunch")),
    "commit-requested": lambda ctx: bool(ctx.mods.get("commit_requested")),
    "no-tail": lambda ctx: bool(ctx.mods.get("no_tail")),
    "provider-undecided": lambda ctx: ctx.target is None,
    "deploy-target": _p_deploy_target,
    "small-diff": _p_small_diff,
    "source-changed": lambda ctx: ctx.moved,
    "code-changed": lambda ctx: ctx.moved and any(Path(rel).suffix.lower() in _code_suffixes() for rel in ctx.changes),
    "docs-changed": lambda ctx: ctx.moved and any(_is_doc(rel) for rel in ctx.changes),
    "not-verified": lambda ctx: not ctx.verification["verified"],
    "no-security-verdict": lambda ctx: _security_file(ctx)[0] is None,
    "security-relevant": _p_security_relevant,
    "unreviewed": _p_unreviewed,
}


def predicate(name: str, ctx: _Ctx, entry: dict[str, Any] | None = None) -> bool:
    """One predicate of the closed vocabulary (routing rule 15). An unknown name raises: never a silent False."""
    if name.split(":", 1)[0] not in PREDICATES:
        raise ValueError(f"unknown predicate: {name}")
    return ctx.truth(name, entry)


def _atoms(expr: Any) -> list[str]:
    return [atom.strip() for term in str(expr or "always").split("|") for atom in term.split("+") if atom.strip()]


def holds(expr: str | None, ctx: _Ctx, entry: dict[str, Any] | None = None) -> bool:
    """A `when`: an OR ('|') of AND-terms ('+'), each atom a predicate, '!' negating it."""
    for term in str(expr or "always").split("|"):
        atoms = [a.strip() for a in term.split("+") if a.strip()] or ["always"]
        if all(_atom_holds(atom, ctx, entry) for atom in atoms):
            return True
    return False


def _atom_holds(atom: str, ctx: _Ctx, entry: dict[str, Any] | None) -> bool:
    if atom.startswith("!"):
        return not predicate(atom[1:].strip(), ctx, entry)
    return bool(predicate(atom, ctx, entry))


# ---------------------------------------------------------------------------- state: stage skills


def stage_skills(stage: dict[str, Any], ctx: _Ctx) -> tuple[list[str], list[str], bool]:
    """(picks, overflow, approval) for one frozen stage. Routing rule 14.

    Primary skills first, then the skills the user named, then each specialist in
    listed order whose predicate holds. At most max_stage_skills load; the rest are
    'also available'. A specialist an earlier stage already loads (ctx.used) is not
    picked again. The default (skill-list, status) loads only when nothing else does.
    A CONSENT_REQUIRED pick asks before its stage runs, whatever the schema says; an
    unattended run never picks one, since nobody is there to consent (spend, paid models).
    """
    try:
        from agent_skill_router import CONSENT_REQUIRED
    except Exception as _degraded_exc:  # noqa: BLE001 - the consent skills are known
        _degraded_note("chain_router.stage_skills", _degraded_exc)
        CONSENT_REQUIRED = {"agent-payment-x402", "arena", "council-multi-model"}
    barred = set(CONSENT_REQUIRED) if ctx.unattended else set()
    if ctx.unattended and stage.get("exit") != "deployed":
        barred.add("deploy")  # a chain frozen attended keeps its forced deploy off a stage that must run (F-O)
    cap = ctx.limit("max_stage_skills", 3)
    chosen: list[str] = []
    for skill in [*stage.get("primary", []), *stage.get("forced", [])]:
        if skill not in chosen and skill not in barred:
            chosen.append(skill)
    for item in stage.get("specialists", []):
        skill = item["skill"]
        if skill in chosen or skill in ctx.used or skill in barred:
            continue
        if holds(item.get("when"), ctx, item):
            chosen.append(skill)
    if not chosen and stage.get("default"):
        chosen.append(str(stage["default"]))
    picks, overflow = chosen[:cap], chosen[cap:]
    approval = stage.get("approval") is True or any(skill in CONSENT_REQUIRED for skill in picks)
    return picks, overflow, approval


def stage_library(stage: dict[str, Any], ctx: _Ctx, loaded: Iterable[str]) -> list[str]:
    """The stage's specialists that only a signal can bring in, and none did.

    Words cannot cover every way a person says a thing ("takes 8 seconds to open" names no
    signal of performance-optimizer), so the block lists these by name and the orchestrator,
    which has the request, judges. A consent skill is left out: it is never a quiet pick.
    """
    try:
        from agent_skill_router import CONSENT_REQUIRED
    except Exception as _degraded_exc:  # noqa: BLE001 - the consent skills are known
        _degraded_note("chain_router.stage_library", _degraded_exc)
        CONSENT_REQUIRED = {"agent-payment-x402", "arena", "council-multi-model"}
    library, held = _signals(str(ctx.root)), set(loaded)
    names = []
    for item in stage.get("specialists", []):
        skill = item["skill"]
        gated = "signal" in [a.lstrip("!") for a in _atoms(str(item.get("when") or "always"))]
        if gated and skill in library and skill not in held and skill not in CONSENT_REQUIRED and skill not in names:
            names.append(skill)
    return names


# ---------------------------------------------------------------------------- state: the frozen chain


def _freeze(data: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    """One stage resolved against today's manifest and copied, so a later edit cannot change it."""
    frozen = json.loads(json.dumps(resolve_stage(data, entry)))
    if entry.get("inserted"):
        frozen["inserted"] = entry["inserted"]
    return frozen


def _frozen(chain: dict[str, Any], data: dict[str, Any]) -> list[dict[str, Any]]:
    """The chain's stage list as stored; plain names (an older or hand-written chain) resolve now."""
    named = data.get("named_chain", {}).get("stage", "named")
    stages = []
    for item in chain.get("stages") or []:
        if isinstance(item, dict) and "exit" in item:
            stages.append(dict(item))
            continue
        entry = dict(item) if isinstance(item, dict) else {"stage": str(item)}
        if entry.get("stage") in data.get("stages", {}) or entry.get("stage") == named:
            stages.append(_freeze(data, entry))
    return stages


def recipe_hash(chain: dict[str, Any], data: dict[str, Any]) -> str:
    """A digest of the manifest parts this chain was frozen from, so a later edit is noticed, never applied."""
    names = sorted({s.get("stage") if isinstance(s, dict) else str(s) for s in chain.get("stages") or []})
    kind = chain.get("kind")
    source: dict[str, Any] = {
        "kind": kind, "limits": [data.get("max_stage_skills"), data.get("max_rounds")],
        "stages": {name: data.get("stages", {}).get(name) for name in names},
    }
    if kind == "recipe":
        source["recipe"] = _recipe_by_intent(data, str(chain.get("intent") or ""))
        source["tail_rules"] = data.get("tail_rules")
    elif kind == "direct":
        # By the target's own name (two targets may share a label); a chain from before names it by label.
        name = chain.get("direct") or chain.get("label")
        source["direct"] = next((t for t in data.get("direct", []) if t.get("name") == name), {})
    elif kind == "pipeline":
        source["pipeline"] = [data.get("pipeline"), data.get("stage_aliases")]
    elif kind == "named":
        source["named"] = data.get("named_chain")
    blob = json.dumps(source, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def _vocabulary(data: dict[str, Any]) -> set[str]:
    """Every word the router itself reacts to. What is left of a request is its subject.

    subject_words are words a route phrase carries that still name what a request is about
    ('build the reports page', 'build the compare page'), so they stay subject. The until
    predicate and the negation's mask_only words route nothing of their own, so their words
    stay subject too: a word is a router word only through a trigger, phrase or modifier.
    """
    from skill_triggers import _words

    modifiers = {k: v for k, v in data.get("modifiers", {}).items() if k not in ("security_relevant", "until")}
    if isinstance(modifiers.get("negation"), dict):
        modifiers["negation"] = {k: v for k, v in modifiers["negation"].items() if k != "mask_only"}
    sources: list[Any] = [data.get("continuation", []), data.get("continuation_fillers", []),
                          data.get("stage_aliases", {}), [r.get("triggers", []) for r in data.get("recipes", [])],
                          [t.get("phrases", []) for t in data.get("direct", [])], modifiers]
    words: set[str] = set()
    pending: list[Any] = list(sources)
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            words |= _words(value)
        elif isinstance(value, dict):
            pending.extend(value.keys())
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
    return words - {str(word).lower() for word in data.get("subject_words") or []}


def _focus_tasks(workspace: Path | None, text: str, data: dict[str, Any], tasks: list[dict[str, Any]]) -> list[str]:
    """Rule 13: the tasks a plan-mode chain builds.

    Not-done tasks whose id is named; else tasks sharing content words with the request
    (two, or one when the request has only one); a request with no words of its own
    takes build_phase._active(). An empty list means no task covers the request.
    """
    from skill_triggers import _words

    open_tasks = [t for t in tasks if str(t.get("status") or "").lower() not in TASK_DONE]
    low = text.lower()
    named = [str(t["id"]) for t in open_tasks
             if re.search(rf"(?<![\w-]){re.escape(str(t['id']).lower())}(?![\w-])", low)]
    if named:
        return named
    content = _words(low) - _vocabulary(data)
    if content:
        need = min(2, len(content))
        return [str(t["id"]) for t in open_tasks if len(content & _words(str(t.get("title") or ""))) >= need]
    try:
        from build_phase import _active

        active = _active(workspace, tasks) if workspace is not None else None
    except Exception as _degraded_exc:  # noqa: BLE001 - no active task reads as uncovered
        _degraded_note("chain_router._focus_tasks", _degraded_exc)
        active = None
    return [str(active["id"])] if active and active.get("id") else []


def plan_chain(workspace: Path | str | None, routed: dict[str, Any], *, data: dict[str, Any] | None = None,
               root: Path = ROOT, command: str | None = None) -> dict[str, Any]:
    """Freeze a routed request into the chain definition session.json stores. Writes nothing.

    Every stage the route listed is kept, including those whose gate is false today,
    so 'ship it' later can still open the tail. The text is redacted and capped here,
    the only place it is stored.
    """
    data = data if data is not None else load(root)
    ws = Path(workspace) if workspace is not None else None
    exact = datetime.now(timezone.utc)
    now = exact.replace(microsecond=0)
    original = str(routed.get("original") or routed.get("text") or "")
    found = _secret_values(original)
    mods = _scrub({**_empty_modifiers(), **json.loads(json.dumps(routed.get("modifiers") or {}))}, found)
    mode = str(routed.get("mode") or "plan-free")
    tasks = _tasks(ws)
    text = redact(original)
    chain: dict[str, Any] = {
        "version": 1,
        "id": f"C-{now.strftime('%Y%m%dT%H%M%S')}-{secrets.token_hex(3)}",
        "kind": routed.get("kind"),
        "intent": routed.get("intent"),
        "label": routed.get("label"),
        "matched": _scrub(list(routed.get("matched") or []), found),
        "mode": mode,
        "scope": _scope_slug(ws),
        "text": text,
        "stages": [_freeze(data, entry) for entry in routed.get("stage_defs") or []],
        "gates": dict(routed.get("gates") or {}),
        "inserted": _scrub(dict(routed.get("inserted") or {}), found),
        "skipped": _scrub(dict(routed.get("skipped") or {}), found),
        "ignored": _scrub(list(routed.get("ignored") or []), found),
        "modifiers": mods,
        "forced": list(routed.get("forced") or []),
        "forced_stages": dict(routed.get("forced_stages") or {}),
        "ambiguous_with": str(routed.get("ambiguous_with") or ""),
        "named": list(routed.get("named") or []),
        "decision_only": bool(routed.get("decision_only")),
        "question": bool(routed.get("question")),
        "workspace_question": bool(routed.get("workspace_question")),
        "bootstrap_plan": bool(routed.get("bootstrap_plan")),
        "env_hint": str(mods.get("env_hint") or ""),
        "reply": str(routed.get("reply") or ""),
        "start_fingerprint": _fingerprint(ws),
        **_start_snapshot(ws),
        "start_tasks": {str(t["id"]): str(t.get("status") or "") for t in tasks},
        "focus_tasks": _focus_tasks(ws, text, data, tasks) if mode == "plan" else [],
        "start_envs": _live_envs(ws),
        "started_at": now.isoformat(),
        "start_epoch": exact.timestamp(),
        # Frozen like the stages, so a later chains.json edit is noted (RECIPE_NOTE), never applied.
        "limits": {"max_rounds": int(data.get("max_rounds", 2)), "max_stage_skills": int(data.get("max_stage_skills", 3))},
    }
    decided = _decisions(ws)
    if decided is not None:
        chain["start_decisions"] = len(decided)
    if command:
        chain["command"] = str(command)
    if routed.get("kind") == "direct" and routed.get("direct"):
        chain["direct"] = str(routed["direct"])
    chain["recipe_hash"] = recipe_hash(chain, data)
    return chain


# ---------------------------------------------------------------------------- state: verdicts


def _read_text(path: Path) -> str:
    """A report as text, whatever Windows saved it as: UTF-16 by its byte-order mark, else UTF-8 (BOM dropped)."""
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def _verdict(path: Path) -> str | None:
    """Approve, Warning or Block from a report's last non-empty line, else None.

    Only the last line counts, so a report that quotes 'Block' in its findings is not
    read as blocking, and a report without a verdict line closes nothing. Approve and
    Warning must be the whole line; a line that starts with Block ("Block - the retry
    never ends") is Block, so a blocking review never closes the stage.
    """
    try:
        text = _read_text(path)
    except (OSError, UnicodeError):
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    cleaned = re.sub(r"[*_`]", "", lines[-1]).strip(" \t#>-:.")
    match = _VERDICT.fullmatch(cleaned)
    if not match:
        return "Block" if _BLOCK_LEAD.match(cleaned) else None
    return {"a": "Approve", "w": "Warning", "b": "Block"}[match.group(1)[0].lower()]


FINDINGS_FORMAT = "write the findings list assurance_findings.py reads (a JSON list, or {\"findings\": [...]})"


def _findings_verdict(path: Path) -> tuple[str, str]:
    """(verdict, why) for plan/SECURITY_FINDINGS.json: pass, warn, fail or error, via assurance_findings.evaluate.

    A findings list, or {"findings": [...]}. An assurance report (it carries a verdict)
    reads as the worse of its own verdict and a re-evaluation, and as error when it lists
    errors. SARIF, and any other shape, is an error rather than a silent pass. `why`
    says what made it an error.
    """
    order = ("pass", "warn", "fail", "error")
    try:
        from assurance_findings import evaluate

        raw = json.loads(_read_text(path))
        if isinstance(raw, list):
            found = evaluate(list(raw), threshold="high")
            return str(found["verdict"]), "; ".join(found.get("errors") or [])[:200]
        if not isinstance(raw, dict):
            return "error", f"a JSON {type(raw).__name__}: {FINDINGS_FORMAT}"
        if "verdict" in raw or "errors" in raw:
            if raw.get("errors"):
                return "error", "the report lists errors: " + "; ".join(str(e) for e in raw["errors"])[:200]
            own = str(raw.get("verdict") or "").lower()
            found = evaluate(list(raw.get("findings") or []), threshold="high")
            worst = max((own if own in order else "error", str(found["verdict"])), key=order.index)
            return worst, ("" if worst != "error" else f"report verdict {own or 'missing'}")
        if "runs" in raw:
            return "error", f"SARIF: {FINDINGS_FORMAT}"
        if "findings" not in raw:
            return "error", f"no findings key: {FINDINGS_FORMAT}"
        found = evaluate(list(raw["findings"]), threshold="high")
        return str(found["verdict"]), "; ".join(found.get("errors") or [])[:200]
    except Exception as exc:  # noqa: BLE001 - an unreadable findings file is an error verdict, with its reason
        _degraded_note("chain_router._findings_verdict", exc)
        return "error", f"{exc.__class__.__name__}: {exc}"[:200]


def _high_findings(workspace: Path | None) -> int:
    """`loop check` findings of high or critical severity: any one forces Block."""
    if workspace is None:
        return 0
    try:
        from constraints import check as constraints_check

        found = constraints_check(workspace)
    except Exception as _degraded_exc:  # noqa: BLE001 - reported; the review file still decides
        _degraded_note("chain_router._high_findings", _degraded_exc)
        return 0
    return sum(1 for item in found if str(item.get("severity") or "").lower() in ("high", "critical"))


VERDICT_LINE = ("a last line that is Approve, Warning or Block (a 'Verdict:' label is fine), outside any code fence"
                " - 'Approve with comments' or 'LGTM' is not a verdict")


def _security_file(ctx: _Ctx) -> tuple[str | None, str]:
    """(verdict, evidence) of plan/SECURITY_REVIEW.md written after max(chain start, latest green run)."""
    if ctx.ws is None or not ctx.file_since(SECURITY_REVIEW, ctx.fresh_after):
        return None, (f"a security review writes {SECURITY_REVIEW} "
                      "(newer than the chain start and the latest green run)")
    verdict = _verdict(ctx.ws / SECURITY_REVIEW)
    if verdict is None:
        return None, f"{SECURITY_REVIEW} ends in {VERDICT_LINE}"
    return verdict, f"{SECURITY_REVIEW}: {verdict}"


def _review_provider(workspace: Path | None) -> str:
    """The configured second reviewer, or ''.

    LOOP_REVIEW_PROVIDER, LOOP_REVIEW_COMMAND or a review block in loop.config.yml: any
    of them means a reviewer other than the builder exists, so the builder's own
    plan/CODE_REVIEW.md no longer closes the review stage.
    """
    if workspace is None:
        return ""
    try:
        from providers import provider
    except Exception as _degraded_exc:  # noqa: BLE001 - reads as no provider: the verdict file decides
        _degraded_note("chain_router._review_provider", _degraded_exc)
        return ""
    found = provider(workspace, "review")
    if found.get("provider"):
        return str(found["provider"])
    if os.environ.get("LOOP_REVIEW_COMMAND", "").strip():
        return "LOOP_REVIEW_COMMAND"
    return "review.command" if str(found.get("command") or "").strip() else ""


def _release_blockers(ctx: _Ctx) -> list[str]:
    """release_check.assess blockers, read once per context; plan-free drops only the uninitialized-plan one."""
    return ctx.memo("release_blockers", lambda: _assess_blockers(ctx))


def _assess_blockers(ctx: _Ctx) -> list[str]:
    if ctx.ws is None:
        return ["no workspace"]
    try:
        from release_check import assess

        blockers = [str(b) for b in assess(ctx.ws).get("blockers") or []]
    except Exception as exc:  # noqa: BLE001 - a crashed assessment is itself a blocker
        _degraded_note("chain_router._release_blockers", exc)
        return [f"release_check.assess failed ({exc.__class__.__name__})"]
    if ctx.mode != "plan":
        blockers = [b for b in blockers if b != PLAN_FREE_BLOCKER]
    return blockers


def _has_acceptance(path: Path) -> bool:
    """plan/CHAIN_SPEC.md has an Acceptance section (a heading or an 'Acceptance:' label) listing an item.

    Only that section counts, up to the next heading: a bullet, a numbered line, or
    chain.md's `AC-1` form. A section with no item, or a list under a later heading,
    does not.
    """
    try:
        lines = _read_text(path).splitlines()
    except (OSError, UnicodeError):
        return False
    marker = next((i for i, line in enumerate(lines) if _ACCEPTANCE_HEAD.match(line)), None)
    if marker is None:
        return False
    for line in lines[marker + 1:]:
        if _HEADING.match(line):
            return False
        if _ACCEPTANCE_ITEM.match(line):
            return True
    return False


# ---------------------------------------------------------------------------- state: exits


def _done(evidence: str) -> dict[str, Any]:
    return {"done": True, "block": False, "evidence": evidence, "reason": ""}


def _open(reason: str) -> dict[str, Any]:
    return {"done": False, "block": False, "evidence": "", "reason": reason}


def _blocked(reason: str, evidence: str = "") -> dict[str, Any]:
    return {"done": False, "block": True, "evidence": evidence, "reason": reason}


def _row_done(ctx: _Ctx, name: str, reason: str, *, fingerprint: str | None = None) -> dict[str, Any]:
    row = ctx.passed_row(name, fingerprint=fingerprint)
    return _done(str(row["id"])) if row else _open(reason)


def _x_build_ready(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    if ctx.chain.get("decision_only"):
        return _x_decision(stage, ctx, explain)
    if ctx.ws is None or not _plan_initialized(ctx.ws):
        return _open("plan/main_plan.md is not initialized yet")
    if not (ctx.ws / "TASKS.yml").is_file():
        return _open("TASKS.yml is not compiled yet")
    doubts = _blocking(ctx.ws)
    if doubts:
        return _open("blocking doubts open: " + ", ".join(doubts[:3]))
    return _done("plan initialized, TASKS.yml compiled")


def _decisions(ws: Path | None) -> list[str] | None:
    """The day of every decision a workspace holds in its one record, across its scopes. None for a workspace that
    keeps `DECISIONS.md`: there the file's own time says whether one was recorded."""
    import loop_write

    if ws is None or not loop_write.in_record(ws / "TASKS.yml"):
        return None
    return [note.date for path in loop_write.ledgers(ws) if path.name == "DECISIONS.md"
            for note in loop_write.notes(path) if note.id]


def _x_decision(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    row = ctx.passed_row(stage["stage"])
    if row:
        return _done(str(row["id"]))
    decided = _decisions(ctx.ws)
    if decided is not None:
        # One record: a decision is a line in it, so the chain counts them. A chain that began before the count was
        # kept (its workspace was converted under it) has only the day to go by, and a line says no hour: one dated
        # on the chain's first day may be older than the chain, so only a later day counts.
        before = ctx.chain.get("start_decisions")
        if isinstance(before, int):
            if len(decided) > before:
                return _done("a decision recorded in TASKS.yml")
            return _open("record the decision with `loop record decision`")
        day = str(ctx.chain.get("started_at") or "")[:10]
        if day and any(d > day for d in decided):
            return _done("a decision recorded in TASKS.yml")
        return _open("record the decision with `loop record decision`. This chain began before decisions were "
                     f"counted: name the one it made with `loop verify stage {stage['stage']} --evidence <its id>`")
    for rel in DECISION_FILES:
        if ctx.file_since(rel):
            return _done(rel)
    return _open("record the decision in DECISIONS.md")


def _x_reconciled(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    if ctx.file_since(RECONCILE_REPORT):
        return _done(RECONCILE_REPORT)
    return _row_done(ctx, stage["stage"], f"{RECONCILE_REPORT} not written since the chain started")


def _x_red(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    """A failing test run in this chain, then a source change: the bug was reproduced, then fixed."""
    for row in reversed(ctx.rows):
        if row.get("kind") == "test" and not row.get("passed") and ctx.after_start(row) \
                and row.get("fingerprint") != ctx.fingerprint:
            return _done(str(row["id"]))
    return _row_done(ctx, stage["stage"], "reproduce it first: a failing `loop test` run, then the fix "
                     f"(or `loop verify stage {stage['stage']} --evidence <repro log>`)")


def _x_source(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    """The fingerprint moved. Plan-mode implement closes on its focus tasks instead.

    Plan mode: every focus task is in review, verifying or done - the task file is the
    spec, and a task finished before the chain started still counts. Plan-free: the
    fingerprint moved and plan/CHAIN_SPEC.md, written in this chain, lists acceptance.
    """
    if stage["stage"] == "implement":
        if ctx.mode == "plan":
            focus = ctx.focus
            if not focus:
                return _open("a task covers this request: `loop feature new`, then compile its tasks (none does yet)")
            waiting = [t for t in focus if ctx.task_status(t) not in TASK_BUILT]
            if waiting:
                return _open(f"focus task {waiting[0]} reaches review or later (now {ctx.task_status(waiting[0])})")
            return _done("focus tasks built: " + ", ".join(focus))
        if ctx.ws is None or not ctx.file_since(CHAIN_SPEC) or not _has_acceptance(ctx.ws / CHAIN_SPEC):
            return _open(f"write {CHAIN_SPEC} with an acceptance list, then build against it")
    if not ctx.moved:
        return _open("a source change (the source has not changed since the chain started)")
    return _done(f"source {_short(ctx.fingerprint)}")


def _x_tests_changed(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    if not ctx.moved:
        return _open("a changed test file (no test changed since the chain started)")
    try:
        from verification import is_test_path
    except Exception as _degraded_exc:  # noqa: BLE001 - reads as no test path
        _degraded_note("chain_router._x_tests_changed", _degraded_exc)
        return _open("test paths unreadable")
    tests = [rel for rel in ctx.changes if is_test_path(rel)]
    if tests:
        return _done("tests changed: " + ", ".join(tests[:3]))
    return _open("a changed test file (no test file changed since the chain started)")


def _x_evidence(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    return _row_done(ctx, stage["stage"], f"`loop verify stage {stage['stage']} --evidence <file>`")


def _x_evals(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    if not _eval_cases(ctx.ws):
        return _open("no eval cases yet")
    reason = _evals_needed(ctx.ws)
    return _open(reason) if reason else _done("evals current")


def _red_run(ctx: _Ctx) -> dict[str, Any] | None:
    """The newest test run for the current source, when it failed; None when it passed or none ran."""
    for row in reversed(ctx.rows):
        if row.get("kind") == "test" and row.get("fingerprint") == ctx.fingerprint:
            return None if row.get("passed") else row
    return None


def _waiver_row(ctx: _Ctx, stage: str) -> dict[str, Any] | None:
    """This chain's waiver for the stage and current source that still holds.

    A waiver says why tests could not run. Over a failed run for the same source it
    holds only with the user's override (CR-09): a red run is not a run that could not happen.
    """
    red = _red_run(ctx)
    for row in reversed(ctx.rows):
        if row.get("kind") == "waiver" and row.get("chain") == ctx.chain.get("id") \
                and row.get("stage") == stage and row.get("fingerprint") == ctx.fingerprint:
            if red is None or row.get("override_red"):
                return row
    return None


def _x_verified(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    """Green for the current fingerprint (plan mode: and `loop verify done` per focus task), or a waiver."""
    state = ctx.verification
    evidence = str((state.get("record") or {}).get("id") or "") if state["verified"] else ""
    if not evidence:
        waiver = _waiver_row(ctx, stage["stage"])
        if waiver is None:
            return _open(str(state.get("reason") or "no green run for the current source - run `loop test`"))
        evidence = f"{waiver['id']} (waiver" + (f" over red run {waiver.get('red_run')})" if waiver.get("override_red") else ")")
    if ctx.mode == "plan":
        undone = [t for t in ctx.focus if ctx.task_status(t) not in TASK_DONE]
        if undone:
            return _open(f"`loop verify done {undone[0]}`")
    return _done(evidence)


EVIDENCE_UNREADABLE = "run loop bundle write, then the fresh review (the evidence could not be read: {why})"


def _evidence_gap(ctx: _Ctx) -> tuple[str, float | None]:
    """(what review needs before a verdict counts, the bundle's mtime): F2, review reads evidence first.

    A UI change needs visual proof for this source - a `visual` row per touched UI feature
    of plan/FEATURE_MAP.md, or for the change as a whole without a map - or an attended
    `visual-waiver` row. Then .loop/evidence/<chain>/BUNDLE.md for this source, written
    after every shot and waiver taken for it. Unreadable evidence is a gap, never a pass.
    The diff is the one review reads: the chain's changes plus what differs from its start
    commit, so work already in the tree at the start (a code-review chain's) counts too.
    """
    if ctx.ws is None:
        return EVIDENCE_UNREADABLE.format(why="no workspace"), None
    try:
        import bundle
        import feature_map

        changes = ctx.memo("review_changes", lambda: feature_map.changed(ctx.ws, chain=ctx.chain, own=ctx.changes))
        missing = ctx.memo("visual_gap", lambda: bundle.visual_gap(ctx.ws, ctx.fingerprint, changes, ctx.rows))
        if missing:
            return f"{bundle.VISUAL_NEEDED} - missing: {', '.join(missing)}", None
        problem, made = ctx.memo("bundle", lambda: bundle.bundle_problem(ctx.ws, ctx.chain, ctx.fingerprint, ctx.rows))
    except Exception as _degraded_exc:  # noqa: BLE001 - reported; the stage stays open
        _degraded_note("chain_router._evidence_gap", _degraded_exc)
        return EVIDENCE_UNREADABLE.format(why=type(_degraded_exc).__name__), None
    if problem or made is None:
        return f"{bundle.BUNDLE_NEEDED} ({problem})", None
    return "", made


def _after_gap(ctx: _Ctx, reason: str) -> str:
    """`reason`, led by the evidence review still needs, so the first step comes first."""
    gap = _evidence_gap(ctx)[0] if ctx.ws is not None else ""
    return f"{gap}; {reason}" if gap else reason


def _x_review(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    """A fresh-context verdict newer than the chain start, the latest green run and the evidence bundle.

    With a review provider configured the builder's own file does not count: only a
    kind=review, role=review ledger row for the current source does, with plan/REVIEW.md.
    Either way a verdict short of Block counts only with the evidence _evidence_gap asks
    for, and only when the verdict file is newer than the bundle (F2).
    """
    provider = ctx.memo("review_provider", lambda: _review_provider(ctx.ws))
    if provider:
        rows = [r for r in ctx.rows if r.get("kind") == "review" and r.get("role") == "review"
                and r.get("fingerprint") == ctx.fingerprint and ctx.after_start(r)]
        if not rows:
            return _open(_after_gap(ctx, f"run `loop review` (review provider {provider} is configured)"))
        row = rows[-1]
        if not row.get("passed"):
            return _open(f"`loop review` {row['id']} exited {row.get('exit_code')} - run it again")
        verdict = _verdict(ctx.ws / EXTERNAL_REVIEW) if ctx.ws is not None else None
        if verdict == "Block":
            return _blocked(f"{EXTERNAL_REVIEW}: Block - fix the findings", str(row["id"]))
        if verdict is None:
            return _open(f"{EXTERNAL_REVIEW} ends in {VERDICT_LINE} (it has none after {row['id']}) - re-run `loop review`")
        gap, made = _evidence_gap(ctx)
        if gap:
            return _open(gap)
        if not ((_mtime(ctx.ws / EXTERNAL_REVIEW) or 0.0) > made and (_epoch(row.get("recorded_at")) or 0.0) >= int(made)):
            return _open(f"{EXTERNAL_REVIEW} ({row['id']}) is older than the evidence bundle - re-run `loop review`, "
                         "which reads the bundle first")
        return _done(f"{row['id']} ({verdict})")
    if ctx.ws is None or not ctx.file_since(CODE_REVIEW, ctx.fresh_after):
        return _open(_after_gap(ctx, f"a fresh-context review writes {CODE_REVIEW} "
                                     "(newer than the chain start and the latest green run)"))
    verdict = _verdict(ctx.ws / CODE_REVIEW)
    if verdict is None:
        return _open(f"{CODE_REVIEW} ends in {VERDICT_LINE}")
    if verdict == "Block":
        return _blocked(f"{CODE_REVIEW}: Block - fix the findings", CODE_REVIEW)
    gap, made = _evidence_gap(ctx)
    if gap:
        return _open(gap)
    if not (_mtime(ctx.ws / CODE_REVIEW) or 0.0) > made:
        return _open(f"{CODE_REVIEW} is older than the evidence bundle - the fresh review reads the bundle first, "
                     "then writes its verdict")
    return _done(f"{CODE_REVIEW}: {verdict}")


def _x_security(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    """The worst of plan/SECURITY_REVIEW.md, plan/SECURITY_FINDINGS.json and `loop check` (high = Block)."""
    verdict, evidence = _security_file(ctx)
    if verdict is None:
        return _open(evidence)
    worst, parts = VERDICTS.index(verdict), [evidence]
    if ctx.file_since(SECURITY_FINDINGS) and ctx.ws is not None:
        found, why = _findings_verdict(ctx.ws / SECURITY_FINDINGS)
        worst = max(worst, {"pass": 0, "warn": 1}.get(found, 2))
        parts.append(f"{SECURITY_FINDINGS}: {found}" + (f" ({why})" if why and found == "error" else ""))
    if worst < 2:
        high = _high_findings(ctx.ws)
        if high:
            worst = 2
            parts.append(f"loop check: {high} high finding(s)")
    if worst == 2:
        return _blocked("Block - " + "; ".join(parts), SECURITY_REVIEW)
    if len(parts) == 1:
        return _done(evidence)
    return _done(f"{VERDICTS[worst]} - " + "; ".join(parts))


def _x_release(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    row = ctx.passed_row(stage["stage"], fingerprint=ctx.fingerprint)
    if row:
        return _done(str(row["id"]))
    if not explain:
        return _open("")
    blockers = _release_blockers(ctx)
    if blockers:
        return _open(f"release-check: {len(blockers)} blocker(s) - {blockers[0]}")
    return _open(f"release-check passes - record it: `loop verify stage {stage['stage']}`")


def _x_deployed(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    row = ctx.passed_row(stage["stage"], fingerprint=ctx.fingerprint)
    if row:
        return _done(f"{row['id']}, {row.get('env') or 'env'}")
    return _open(f"the deploy skill asks approval for source {_short(ctx.fingerprint)}, "
                 "then `loop verify stage deploy --env <env>`")


def _x_change(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    if ctx.moved:
        return _done(f"source {_short(ctx.fingerprint)}")
    return _row_done(ctx, stage["stage"], f"change the source, or `loop verify stage {stage['stage']} --evidence <file>`")


def _x_noted(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    return _row_done(ctx, stage["stage"], f"report, then `loop verify stage {stage['stage']}`")


def _x_schedule_ready(stage: dict[str, Any], ctx: _Ctx, explain: bool) -> dict[str, Any]:
    """`loop schedule check` passes and a job of plan/SCHEDULES.json has a dry-run report since the chain start.

    The automate stage sets a schedule up and turns nothing on: the dry run is its evidence.
    """
    if ctx.ws is None:
        return _open("a workspace with plan/SCHEDULES.json")
    try:
        import schedules

        spec = schedules.read_spec(ctx.ws)
        problems = schedules.check(spec, ctx.data)
    except Exception as exc:  # noqa: BLE001 - a missing or unreadable spec is not ready
        return _open(f"`loop schedule check` passes ({exc})")
    if problems:
        return _open(f"`loop schedule check`: {len(problems)} problem(s) - {problems[0]}")
    for job in spec.get("jobs") or []:
        report = schedules.dry_run_report(ctx.ws, str(job.get("id") or "")) if isinstance(job, dict) else None
        if report is not None and (ctx.start is None or (_mtime(report) or 0) >= ctx.start):
            return _done(f"schedule check green; dry run {report.relative_to(ctx.ws).as_posix()}")
    return _open("a dry run since the chain start: `loop run <job> --dry-run`")


_EXIT_FUNCS: dict[str, Callable[[dict[str, Any], _Ctx, bool], dict[str, Any]]] = {
    "build-ready": _x_build_ready, "decision-recorded": _x_decision, "reconciled": _x_reconciled,
    "red-then-changed": _x_red, "source-changed": _x_source, "tests-changed": _x_tests_changed,
    "evidence": _x_evidence, "evals-current": _x_evals, "verified": _x_verified, "review-verdict": _x_review,
    "security-verdict": _x_security, "release-ready": _x_release, "deployed": _x_deployed,
    "evidence-or-change": _x_change, "noted": _x_noted, "schedule-ready": _x_schedule_ready,
}


def _exit(stage: dict[str, Any], ctx: _Ctx, *, explain: bool = True) -> dict[str, Any]:
    """One stage's exit, computed once per context: status and verify_stage read the same answer."""
    check = _EXIT_FUNCS.get(str(stage.get("exit") or ""))
    if check is None:
        return _open(f"unknown exit kind {stage.get('exit')!r}")
    return ctx.memo(f"exit:{stage.get('stage')}:{int(explain)}", lambda: check(stage, ctx, explain))


# ---------------------------------------------------------------------------- state: derived status


def _stage_file(stage: dict[str, Any], ctx: _Ctx) -> str:
    """The procedure the stage follows: a develop-product phase file in plan mode, the chain spec plan-free."""
    if ctx.mode == "plan" and stage.get("plan_file"):
        if stage.get("plan_file_no_source") and ctx.truth("no-source-tree"):
            return str(stage["plan_file_no_source"])
        return str(stage["plan_file"])
    if stage.get("stage") == "implement":
        return CHAIN_SPEC
    return ""


def _failed_rounds(ctx: _Ctx, names: list[str]) -> dict[str, set[str]]:
    """Stop Condition 5 counts failures only: per stage, the distinct sources it failed on in this chain.

    A stage fails on a Block (a kind=stage row with a non-zero exit or a Block verdict);
    test also fails on a red `loop test` run since the chain started. A passing round
    never counts, so a stage re-opened by ordinary edits is never stopped. The rows
    stay in the ledger, so the stop holds until --clear or a new request starts a new chain.
    """
    chain_id = ctx.chain.get("id")
    failed: dict[str, set[str]] = {}
    for row in ctx.rows:
        source = str(row.get("fingerprint") or "")
        stage = str(row.get("stage") or "")
        if not source:
            continue
        if row.get("kind") == "stage" and row.get("chain") == chain_id and stage in names \
                and (int(row.get("exit_code") or 0) != 0 or row.get("verdict") == "Block"):
            failed.setdefault(stage, set()).add(source)
        elif row.get("kind") == "test" and "test" in names and not row.get("passed") and ctx.after_start(row):
            failed.setdefault("test", set()).add(source)
    return failed


def _stopped(ctx: _Ctx, names: list[str], max_rounds: int) -> str:
    """The Stop Condition 5 reason naming the stage that failed more than max_rounds times, or ''."""
    failed = _failed_rounds(ctx, names)
    over = [(name, len(failed[name])) for name in names if len(failed.get(name, ())) > max_rounds]
    if not over:
        return ""
    name, count = over[0]
    return (f"Stop Condition 5: {name} failed on {count} sources (a Block or a red run each; max_rounds {max_rounds})"
            " - ask the user how to proceed; `loop skills chain --clear` or a new request starts over")


def _evals_item(ctx: _Ctx, names: list[str]) -> dict[str, Any] | None:
    """Plan mode: stale evals pre-empt the current stage of a building chain (build_phase._evals_needed)."""
    building = set(ctx.data.get("code_stages", [])) | {"test"}
    if ctx.mode != "plan" or "evaluate" in names or not building & set(names) or "evaluate" not in ctx.data["stages"]:
        return None
    reason = ctx.memo("evals_needed", lambda: _evals_needed(ctx.ws))
    if not reason:
        return None
    stage = _freeze(ctx.data, {"stage": "evaluate", "when": "always"})
    picks, overflow, approval = stage_skills(stage, ctx)
    ctx.used.update(picks)
    return {"stage": "evaluate", "state": "current", "skills": picks, "overflow": overflow, "approval": approval,
            "file": "", "evidence": "", "reason": reason, "when": "always", "inserted": f"evals: {reason}"}


SHIP_TAIL = ("security", "deploy-prep", "deploy")
CHANGED_BEFORE_DEPLOY = "the source changed: test and review run before deploy"
UNREVIEWED_BEFORE_DEPLOY = "no Approve covers this source: review runs before deploy"
REVIEW_BEFORE_SHIP = ("deploy", "release-prep")  # the recipes that ship what exists, with no review stage
UNATTENDED_SKIP = "unattended run: parked for a person"
STOP_AT_SKIP = "stop_at {stage}: a person carries on from here"  # a run's stage after its job's stop_at


def _stop_at(workspace: Path | None) -> str:
    """The job's last stage, as the runner wrote it into the run's session meta (run.stop_at), or ''."""
    if workspace is None:
        return ""
    import unattended

    run = unattended._meta(workspace).get("run")
    stop = run.get("stop_at") if isinstance(run, dict) else None
    return stop.strip() if isinstance(stop, str) else ""


def _stop_skip(ctx: _Ctx) -> str:
    """The skip reason of the stages after the run's stop_at, or '' (attended, or no stop_at)."""
    return STOP_AT_SKIP.format(stage=ctx.stop_at) if ctx.stop_at else ""


def _offered(stage: dict[str, Any] | None, ctx: _Ctx) -> bool:
    return stage is not None and (bool(stage.get("forced")) or holds(stage.get("when"), ctx))


def _needs_person(stage: dict[str, Any]) -> bool:
    """A stage only a person can let run: it always asks (approval true), it deploys, or it sets
    up a schedule (a run never schedules runs; only a person turns a job on)."""
    loads = [*(stage.get("primary") or []), *(stage.get("forced") or [])]
    return (stage.get("approval") is True or stage.get("exit") in ("deployed", "schedule-ready")
            or "deploy" in loads)


def _skipped(ctx: _Ctx, stages: list[dict[str, Any]]) -> dict[str, str]:
    """Stage -> why it is skipped: the user's skips (never implement, test or review), then, while
    nobody is watching, every stage after the job's stop_at in the chain's stage order (STOP_AT_SKIP,
    whatever the stage is) and every stage that needs a person. One answer for status, verify and the
    block. A stop_at that is not a stage of this chain ends nothing; the stages that need a person
    are still skipped."""
    never = set(ctx.data.get("never_skip") or [])
    skipped = {name: str(why) for name, why in dict(ctx.chain.get("skipped") or {}).items() if name not in never}
    if ctx.unattended:
        names = [stage["stage"] for stage in stages]
        if ctx.stop_at in names:
            for name in names[names.index(ctx.stop_at) + 1:]:
                skipped[name] = _stop_skip(ctx)
        for stage in stages:
            # A never_skip stage runs even with a forced deploy on it; stage_skills leaves the deploy out (F-O).
            if _needs_person(stage) and stage["stage"] not in never:
                skipped.setdefault(stage["stage"], UNATTENDED_SKIP)
    return skipped


def _review_before_ship(ctx: _Ctx, stages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """SAF-11: the deploy and release-prep recipes review a source no Approve covers.

    They ship what exists and have no review stage. Only while deploy or deploy-prep is
    offered and not skipped, and no Approve or Warning (from any chain) covers the current
    source; a review this chain recorded keeps the stage listed, as done. Other chains
    that deploy get test and review once the source changes (CHANGED_BEFORE_DEPLOY).
    """
    names = [s["stage"] for s in stages]
    if ctx.chain.get("kind") != "recipe" or ctx.chain.get("intent") not in REVIEW_BEFORE_SHIP:
        return stages
    if "review" in names or "review" not in ctx.data.get("stages", {}):
        return stages
    skipped = _skipped(ctx, stages)
    shipping = [s for s in stages if s["stage"] in ("deploy-prep", "deploy") and s["stage"] not in skipped]
    if not any(_offered(s, ctx) for s in shipping):
        return stages
    if not (predicate("unreviewed", ctx) or ctx.stage_rows("review")):
        return stages
    at = next(i for i, s in enumerate(stages) if s["stage"] in SHIP_TAIL)
    review = _freeze(ctx.data, {"stage": "review", "when": "always", "inserted": UNREVIEWED_BEFORE_DEPLOY})
    return stages[:at] + [review] + stages[at:]


def _stages_now(ctx: _Ctx) -> list[dict[str, Any]]:
    """The frozen stages, plus test and review once the source changed under a chain that deploys without them.

    A security review that fixes what it found, or a deploy recipe that patched a
    failing test, would otherwise reach the deploy ask with code no test or review saw.
    A pipeline typed deploy-first ("deploy -> implement") holds test and review only
    after deploy, so they count as missing too. The missing required_after_change
    stages go in ahead of security, deploy-prep or deploy, whichever comes first, while
    deploy is offered and not skipped. A copy shares the original's evidence, because
    stage evidence binds to the source, and verify_stage acts on the first copy.
    Derived on every call like the states, so it never needs storing.
    """
    data, chain = ctx.data, ctx.chain
    stages = _frozen(chain, data)
    names = [s["stage"] for s in stages]
    deploy = next((s for s in stages if s["stage"] == "deploy"), None)
    if deploy is None or "deploy" in _skipped(ctx, stages) or not ctx.moved:
        return _review_before_ship(ctx, stages)
    before_deploy = names[:names.index("deploy")]
    missing = [name for name in data.get("required_after_change", [])
               if name not in before_deploy and name in data.get("stages", {})]
    if not missing:
        return _review_before_ship(ctx, stages)
    if not deploy.get("forced") and not holds(deploy.get("when"), ctx):
        return _review_before_ship(ctx, stages)
    at = next(i for i, s in enumerate(stages) if s["stage"] in SHIP_TAIL)
    added = [_freeze(data, {"stage": name, "when": "always", "inserted": CHANGED_BEFORE_DEPLOY}) for name in missing]
    return stages[:at] + added + stages[at:]


def status(workspace: Path | str | None, chain: dict[str, Any], *, data: dict[str, Any] | None = None,
           root: Path = ROOT) -> dict[str, Any]:
    """Every stage's state, derived now from evidence. Nothing about a stage is stored.

    States: done (with an evidence id), current (the first unsatisfied offered stage),
    pending, skipped (by the user, or in an unattended run every stage after the job's
    stop_at, STOP_AT_SKIP, and every stage that needs a person, UNATTENDED_SKIP),
    not-offered (its gate is false now - re-evaluated
    every call, so a provider added later makes deploy appear) and blocked (a Block
    verdict, or a stage that failed more than max_rounds times: Stop Condition 5). A source change
    re-opens the fingerprint-bound stages by itself: their evidence names an older
    fingerprint, or is older than the new green run.
    """
    data = data if data is not None else load(root)
    return _status(_Ctx(workspace, chain, data=data, root=root))


def _status(ctx: _Ctx) -> dict[str, Any]:
    """status() on a context the caller keeps, so verify_stage and manifest_block read each fact once."""
    data, chain = ctx.data, ctx.chain
    max_rounds = ctx.limit("max_rounds", 2)
    stages = _stages_now(ctx)
    skipped = _skipped(ctx, stages)
    names = [s["stage"] for s in stages]
    stop = _stopped(ctx, names, max_rounds)
    items: list[dict[str, Any]] = []
    current: str | None = None
    blocked = False
    for stage in stages:
        name = stage["stage"]
        picks, overflow, approval = stage_skills(stage, ctx)
        when = str(stage.get("when") or "always")
        item: dict[str, Any] = {"stage": name, "state": "pending", "skills": picks, "overflow": overflow,
                                "approval": approval, "file": _stage_file(stage, ctx), "evidence": "", "reason": "",
                                "when": when, "library": stage_library(stage, ctx, [*picks, *overflow])}
        if stage.get("inserted"):
            item["inserted"] = stage["inserted"]
        items.append(item)
        if name in skipped:
            item.update(state="skipped", reason=skipped[name])
            continue
        if not stage.get("forced") and not holds(when, ctx):
            result = _exit(stage, ctx, explain=False)
            if result["done"]:  # its gate closed because its own evidence exists (not-verified, ...)
                item.update(state="done", evidence=result["evidence"])
            else:
                item.update(state="not-offered", reason=f"when {when} is false now")
            continue
        ctx.used.update(picks)
        if current is not None:
            continue
        result = _exit(stage, ctx)
        if result["done"]:
            item.update(state="done", evidence=result["evidence"])
            continue
        evals = _evals_item(ctx, names)
        if evals is not None:
            items.insert(len(items) - 1, evals)
            current = "evaluate"
            continue
        current = name
        if stop:
            # Sticky: the chain halts where it is, whichever stage failed.
            item.update(state="blocked", reason=stop, evidence=result["evidence"] if result["block"] else "")
            blocked = True
        elif result["block"]:
            item.update(state="blocked", reason=result["reason"], evidence=result["evidence"])
            blocked = True
        else:
            item.update(state="current", reason=result["reason"])
    notes = []
    stored = str(chain.get("recipe_hash") or "")
    if stored and stored != recipe_hash(chain, data):
        notes.append(RECIPE_NOTE)
    scope_now = _scope_slug(ctx.ws)
    suspended = str(chain.get("scope") or "") != scope_now
    if suspended:
        notes.append(f"Scope switched from {chain.get('scope') or 'the platform'} to {scope_now or 'the platform'}: "
                     "this chain is suspended - switch back, or type a new request")
    focus = ctx.focus
    titles = {str(t["id"]): str(t.get("title") or "") for t in ctx.tasks}
    return {
        "chain": chain.get("id"), "intent": chain.get("intent"), "label": chain.get("label"), "mode": ctx.mode,
        "fingerprint": ctx.fingerprint, "moved": ctx.moved, "current": current, "blocked": blocked,
        "complete": current is None, "suspended": suspended, "stages": items, "notes": notes,
        "focus": [{"id": t, "title": titles.get(t, ""), "status": ctx.task_status(t)} for t in focus],
    }


# ---------------------------------------------------------------------------- state: verify a stage


def _result_of(ok: bool, blocked: bool, evidence_id: str, reason: str) -> dict[str, Any]:
    return {"ok": ok, "blocked": blocked, "evidence_id": evidence_id, "reason": reason}


def _refused(reason: str) -> dict[str, Any]:
    return _result_of(False, True, "", reason)


def _not_yet(reason: str) -> dict[str, Any]:
    return _result_of(False, False, "", reason)


def _stored_chain(workspace: Path) -> dict[str, Any] | None:
    from session_lifecycle import read_meta

    chain = read_meta(workspace).get(SESSION_KEY)
    return chain if isinstance(chain, dict) and chain.get("id") else None


def _inside(path: Path, folder: Path) -> str | None:
    """`path` relative to `folder` (posix), or None when it lies outside."""
    try:
        return path.relative_to(folder.resolve()).as_posix()
    except (ValueError, OSError):
        return None


def _loop_written(rel: str) -> bool:
    """A path the loop writes itself (case folded: Windows paths are case-insensitive)."""
    parts = Path(rel.lower()).parts
    return bool(parts) and (parts[0] in LOOP_DIRS or rel.lower() in {name.lower() for name in LOOP_WRITTEN})


def _evidence_file(ctx: _Ctx, evidence: str) -> tuple[Path | None, str]:
    """(path, problem) for an --evidence file.

    It must be a non-empty file inside the workspace (or the code root), newer than the
    chain start, and not one the loop writes itself: .loop/, .loop-engineer/, the
    session manifest, the verdict files, the release check, the deployment plan and the
    cloud inventory prove nothing about the stage's own work.
    """
    if ctx.ws is None:
        return None, "no workspace"
    path = Path(evidence).expanduser()
    path = (path if path.is_absolute() else ctx.ws / path).resolve()
    mtime = _mtime(path)
    if mtime is None:
        return None, f"evidence file {evidence} not found"
    if not path.is_file():
        return None, f"evidence file {evidence} is not a file"
    rel = _inside(path, ctx.ws)
    if rel is None:
        try:
            import verification

            inside_code = _inside(path, verification.code_root(ctx.ws))
        except Exception as _degraded_exc:  # noqa: BLE001 - no code root: the workspace alone counts
            _degraded_note("chain_router._evidence_file", _degraded_exc)
            inside_code = None
        if inside_code is None:
            return None, f"evidence file {evidence} is outside the workspace"
    elif _loop_written(rel):
        return None, f"{rel} is a Loop state file - name the log or report the stage itself produced"
    try:
        with path.open("rb") as handle:
            head = handle.read(4097)
    except OSError as exc:
        return None, f"evidence file {evidence} is unreadable ({exc.__class__.__name__})"
    if len(head) <= 4096 and not head.strip(b" \t\r\n\x00\xef\xbb\xbf\xff\xfe"):
        return None, f"evidence file {evidence} is empty"
    if ctx.start is not None and mtime < ctx.start:
        return None, f"evidence file {evidence} is older than the chain start"
    return path, ""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def _write_row(ctx: _Ctx, stage: dict[str, Any], *, exit_code: int, summary: str, env: str = "",
               evidence: str = "", verdict: str = "", sha256: str = "") -> dict[str, Any]:
    """One kind=stage ledger row, once per chain, stage, fingerprint, env, outcome and verdict.

    A verdict that changes on the same source (Approve, then Warning) gets a new row:
    the ledger is append-only, so the old row keeps the old verdict and the new one wins.
    """
    from verification import record

    name = stage["stage"]
    for row in reversed(ctx.stage_rows(name)):
        if row.get("fingerprint") == ctx.fingerprint and (row.get("env") or "") == env:
            if int(row.get("exit_code", 0)) == exit_code and (row.get("verdict") or "") == verdict:
                return row
            break  # the latest row for this source says something else: record the new outcome
    extra = {"chain": ctx.chain.get("id"), "stage": name, "exit": stage.get("exit", "")}
    extra.update({key: value for key, value in (("env", env), ("evidence", evidence), ("verdict", verdict),
                                                ("evidence_sha256", sha256)) if value})
    command = f"loop verify stage {name}" + (f" --env {env}" if env else "")
    row = record(ctx.ws, kind="stage", command=command, exit_code=exit_code, fingerprint=ctx.fingerprint,
                 output_tail=summary[:300], extra=extra)
    ctx._memo.pop("rows", None)
    return row


def _deployment_event(ctx: _Ctx, env: str, evidence_id: str) -> None:
    """deployment.completed, once per chain, environment and source: ids only, never request text.

    The ledger row is the evidence; the event is the audit trail. A failing event store
    is reported, and does not undo a deploy that already happened.
    """
    try:
        import event_store

        event_store.append(ctx.ws, "deployment.completed",
                           {"chain": ctx.chain.get("id"), "stage": "deploy", "env": env,
                            "fingerprint": ctx.fingerprint, "evidence_id": evidence_id},
                           idempotency_key=f"chain:{ctx.chain.get('id')}:{env}:{ctx.fingerprint}")
    except Exception as _degraded_exc:  # noqa: BLE001 - the ledger row already holds the evidence
        _degraded_note("chain_router._deployment_event", _degraded_exc)


def _created_since(created: str, start: float | None) -> bool:
    """An inventory row's created stamp is on or after the chain start (a date compares by local day)."""
    if start is None:
        return True
    stamp = str(created or "").strip()
    if len(stamp) <= 10:
        try:
            return date.fromisoformat(stamp) >= datetime.fromtimestamp(start).date()
        except ValueError:
            return False
    value = _epoch(stamp)
    return value is not None and value >= start


def _prod_unnamed(ctx: _Ctx, env: str) -> str:
    """Why a deploy to prod cannot close here, or ''. Prod is never proposed by elimination."""
    from build_phase import _is_prod, _normalize_env

    named = _normalize_env(str(ctx.chain.get("env_hint") or ctx.mods.get("env_hint") or ""))
    if not _is_prod(env) or _is_prod(named):
        return ""
    return (f"prod was not named in this chain (env {named or 'none named'}) - when the user asks for prod, "
            "start a session with words that name it (\"continue and deploy to prod\"), then verify again")


def _deploy_binding(ctx: _Ctx, env: str) -> str:
    """SAF-06: one approval covers one chain, one environment and one source; a source edit needs a new one."""
    from pending_writes import action_binding

    return action_binding(str(ctx.chain.get("id") or ""), env, ctx.fingerprint)


def _park_deploy(ctx: _Ctx, env: str, binding: str) -> dict[str, Any]:
    """The proposed deploy action for this chain, environment and source; an open one is reused, never queued twice."""
    import unattended
    from pending_writes import stage_action

    verified = ctx.verification
    tested = verified.get("record") if verified.get("verified") else None
    return stage_action(ctx.ws, action="deploy", subject=env, binding=binding,
                        command=f"loop verify stage deploy --env {env}",
                        reason=f"chain {ctx.chain.get('id')} deploys source {_short(ctx.fingerprint)} to {env}",
                        evidence=[str(tested["id"])] if tested else [], run_id=unattended.run_id(ctx.ws))


def _deploy_approval(ctx: _Ctx, env: str) -> tuple[dict[str, Any] | None, str]:
    """(the person's approval for this deploy, '') or (None, the not-yet reason naming the id to approve).

    A done record for the same binding counts too: that deploy already ran under its
    approval, so verifying the same source again stays idempotent.
    """
    import pending_writes

    binding = _deploy_binding(ctx, env)
    found = pending_writes.approved_action(ctx.ws, action="deploy", subject=env, binding=binding)
    if found is None:
        found = next((r for r in pending_writes.list_actions(ctx.ws, status="done")
                      if (r.get("action"), r.get("subject"), r.get("binding")) == ("deploy", env, binding)), None)
    if found is not None:
        return found, ""
    record = _park_deploy(ctx, env, binding)
    return None, (f"deploy to {env} needs the user's approval: ask them, then `loop pending approve {record['id']}`; "
                  "it holds for this source only")


def _complete_deploy(ctx: _Ctx, approved: dict[str, Any], evidence_id: str) -> None:
    """Close the approval the deploy used, so it cannot cover another. The ledger row already holds the evidence."""
    from pending_writes import PendingError, complete_action

    try:
        complete_action(ctx.ws, str(approved["id"]), evidence=evidence_id)
    except PendingError as _degraded_exc:
        _degraded_note("chain_router._complete_deploy", _degraded_exc)


def _refuse_unattended(ctx: _Ctx, stage: str, env: str, current: str | None = None) -> dict[str, Any]:
    """A stage that needs a person, asked for while nobody is watching: refused, and no ledger row.

    A deploy is handed to a person as a note, never as a deploy approval. A run's chain, and
    usually its worktree, is not the one a person verifies in, so an approval bound to the
    run's chain could never be used (SAF-06), and a deploy record would supersede the
    person's own open proposal for that environment. The note (action 'other') names the
    run's branch and the command that, run attended, parks the approval to give. Nothing is
    parked while an earlier stage is open or there is no deploy target.
    """
    import unattended
    from build_phase import _normalize_env
    from pending_writes import action_binding, stage_action

    if stage != "deploy" or not env.strip():
        return _refused(f"{stage}: {UNATTENDED_SKIP} - nothing was recorded")
    env = _normalize_env(env)
    nothing = f"deploy to {env} is refused in an unattended run, and nothing was parked"
    unnamed = _prod_unnamed(ctx, env)
    if unnamed:
        return _refused(f"{nothing}: {unnamed}")
    if current is not None:
        return _refused(f"{nothing}: {current} comes first")
    if _deploy_target(ctx.ws, env) is None:
        return _refused(f"{nothing}: no deploy target for {env} in DEPLOYMENT_PLAN.md or the cloud inventory")
    context = unattended.run_context(ctx.ws)
    run = context.get("id", "")
    branch = f"loop/auto/{context['job']}/{context['slot']}" if context.get("job") and context.get("slot") else ""
    where = f"merge or check out {branch}, then " if branch else ""
    command = f"loop verify stage deploy --env {env}"
    tested = ctx.verification.get("record") if ctx.verification.get("verified") else None
    record = stage_action(
        ctx.ws, action="other", subject=f"deploy {env}",
        binding=action_binding("deploy", str(ctx.chain.get("id") or ""), env, ctx.fingerprint),
        command=command,
        reason=(f"run {run or 'unattended'} reached deploy to {env} for source {_short(ctx.fingerprint)}: {where}run "
                f"`{command}` in an attended session and approve the deploy id it gives; this note approves nothing"),
        evidence=[str(tested["id"])] if tested else [], run_id=run)
    return _refused(f"deploy to {env} is refused in an unattended run{f' (run {run})' if run else ''}: left for a "
                    f"person as {record['id']} - {where}they run `{command}` attended, which asks for the approval")


def _verify_deploy(ctx: _Ctx, stage: dict[str, Any], env: str, evidence: str) -> dict[str, Any]:
    """A new environment needs live inventory rows created in this chain; an update deploy needs evidence.

    Prod closes only in a chain whose words named it: prod is never proposed by
    elimination, so a prod deploy nobody asked for must not read as done. SAF-06: the
    user's yes is a recorded approval (`loop pending approve <id>`) bound to this chain,
    environment and source, checked before any evidence, and used up by the deploy.
    """
    from build_phase import _normalize_env

    env = _normalize_env(env)
    unnamed = _prod_unnamed(ctx, env)
    if unnamed:
        return _not_yet(unnamed)
    target = _deploy_target(ctx.ws, env)
    if target is None:
        return _not_yet("the provider is undecided - deployment-plan asks first (Stop Condition 1)")
    provider = str(target.get("provider") or "")
    approved, waiting = _deploy_approval(ctx, env)
    if approved is None:
        return _not_yet(waiting)
    sha = ""
    if env in set(ctx.chain.get("start_envs") or []):
        if not evidence:
            return _not_yet(f"{env} was already live when the chain started: an update deploy needs "
                            "--evidence <file> newer than the chain start")
        path, problem = _evidence_file(ctx, evidence)
        if path is None:
            return _not_yet(problem)
        proof, sha = f"update deploy to {env}: evidence {evidence}", _sha256(path)
    else:
        import cloud_inventory

        rows = [r for r in cloud_inventory.parse(ctx.ws)
                if r.live and _normalize_env(r.env) == env and r.provider.strip().lower() == provider.lower()
                and _created_since(r.created, ctx.start)]
        if rows:
            proof = (f"{len(rows)} inventory row(s) for {env} on {provider}: "
                     + ", ".join(sorted(r.id or r.resource for r in rows)[:3]))
        elif not evidence:
            # A re-deploy into an environment torn down earlier reactivates its old row, created long ago.
            return _not_yet(f"no live plan/CLOUD_INVENTORY.md row for {env} on {provider} created since the chain "
                            "started - a re-deploy into an existing row needs --evidence <deploy log>")
        else:
            path, problem = _evidence_file(ctx, evidence)
            if path is None:
                return _not_yet(problem)
            proof, sha = f"re-deploy to {env}: evidence {evidence}", _sha256(path)
    row = _write_row(ctx, stage, exit_code=0, summary=proof, env=env, evidence=evidence if sha else "", sha256=sha)
    _deployment_event(ctx, env, str(row["id"]))
    _complete_deploy(ctx, approved, str(row["id"]))
    return _result_of(True, False, str(row["id"]), proof)


def _verify_exit(ctx: _Ctx, stage: dict[str, Any], evidence: str) -> dict[str, Any]:
    """The stage's exit, checked for real. Row-closed exits get their actual evidence test here."""
    result = _exit(stage, ctx)
    if result["done"] or result["block"]:
        return result
    kind = stage.get("exit")
    if kind == "release-ready":
        blockers = _release_blockers(ctx)
        if blockers:
            return _open(f"release-check: {len(blockers)} blocker(s) - {blockers[0]}")
        return _done("release_check.assess: no blockers")
    if kind == "noted" and not evidence:
        return _done("noted")
    if kind in ("evidence", "evidence-or-change", "red-then-changed", "decision-recorded", "reconciled", "noted"):
        if not evidence:
            return result
        path, problem = _evidence_file(ctx, evidence)
        return {**_done(f"evidence {evidence}"), "sha256": _sha256(path)} if path is not None else _open(problem)
    return result


def verify_stage(workspace: Path | str, stage: str, *, env: str = "", evidence: str = "", waiver: str = "",
                 override_red: str = "", chain: dict[str, Any] | None = None, data: dict[str, Any] | None = None,
                 root: Path = ROOT) -> dict[str, Any]:
    """`loop skills chain verify <stage>`: check one stage's exit and record it in the ledger.

    {ok, blocked, evidence_id, reason}. There is no verdict flag: the stage closes on
    its evidence or not at all. Refused (blocked): no chain, an unknown, skipped or
    unoffered stage, deploy without --env, a waiver for any stage but test, a waiver
    over a failed run for this source without override_red (the user's words), and in
    an unattended run any stage that needs a person (a deploy is parked for one). Not
    yet: an earlier stage is open, the evidence is missing, a deploy has no recorded
    approval, or, in an unattended run, the stage comes after the job's stop_at (nothing is
    recorded or parked: a person carries on from there). A Block verdict is recorded too,
    because fix rounds are counted from these rows.
    """
    ws = Path(workspace)
    data = data if data is not None else load(root)
    chain = chain if chain is not None else _stored_chain(ws)
    if not chain:
        return _refused("no active chain - start one by routing a request (loop session-start --text ...)")
    if waiver and stage != "test":
        return _refused("--waiver is accepted only for the test stage")
    if override_red.strip() and not waiver.strip():
        return _refused("--override-red goes with --waiver, over a failed run for this source")
    if stage == "deploy" and not env.strip():
        return _refused("deploy needs --env: the environment that was deployed")
    ctx = _Ctx(ws, chain, data=data, root=root)
    stages = _stages_now(ctx)
    names = [s["stage"] for s in stages]
    not_a_stage = _refused(f"{stage} is not a stage of chain {chain.get('id')} ({', '.join(names)})")
    if stage not in names and stage != "evaluate":
        return not_a_stage
    state = _status(ctx)
    item = next((i for i in state["stages"] if i["stage"] == stage), None)
    if item is None:
        # Plan mode inserts evaluate ahead of a building stage while the evals are stale; once
        # they are current it is no longer listed, and its exit still records the run.
        if ctx.mode != "plan" or not (set(data.get("code_stages", [])) | {"test"}) & set(names):
            return not_a_stage
        item = {"stage": stage, "state": "current", "reason": ""}
    if item["state"] == "skipped" and item["reason"] and item["reason"] == _stop_skip(ctx):
        return _not_yet(item["reason"])  # the run ends at its job's stop_at: nothing is recorded or parked
    if item["state"] == "skipped" and item["reason"] == UNATTENDED_SKIP:
        return _refuse_unattended(ctx, stage, env, state["current"])
    if item["state"] == "skipped":
        return _refused(f"{stage} was skipped by the user ({item['reason']})")
    if item["state"] == "not-offered":
        return _refused(f"{stage} is not offered now ({item['reason']})")
    if item["state"] == "pending":
        return _not_yet(f"{state['current']} comes first")
    frozen = stages[names.index(stage)] if stage in names else _freeze(data, {"stage": stage, "when": "always"})
    if item["state"] == "blocked" and not str(item["reason"]).startswith("Stop Condition 5"):
        row = _write_row(ctx, frozen, exit_code=2, summary=item["reason"], verdict="Block")
        return _result_of(False, True, str(row["id"]), item["reason"])
    if item["state"] == "blocked":
        return _refused(item["reason"])
    if stage == "deploy":
        return _verify_deploy(ctx, frozen, env, evidence)
    if waiver and item["state"] != "done":
        return _record_waiver(ctx, frozen, waiver, override_red)
    outcome = _verify_exit(ctx, frozen, evidence)
    if outcome["block"]:
        row = _write_row(ctx, frozen, exit_code=2, summary=outcome["reason"], verdict="Block")
        return _result_of(False, True, str(row["id"]), outcome["reason"])
    if not outcome["done"]:
        return _not_yet(outcome["reason"])
    found = re.search(r"\b(Approve|Warning|Block)\b", outcome["evidence"])  # the first one named is the verdict
    sha = str(outcome.get("sha256") or "")
    row = _write_row(ctx, frozen, exit_code=0, summary=outcome["evidence"], evidence=evidence if sha else "",
                     verdict=found.group(1) if found else "", sha256=sha)
    return _result_of(True, False, str(row["id"]), outcome["evidence"])


def _record_waiver(ctx: _Ctx, stage: dict[str, Any], waiver: str, override_red: str = "") -> dict[str, Any]:
    """A written reason the tests could not run, bound to this source like a green run would be.

    Refused over a failed run for this source unless override_red carries the user's
    reason to accept it; the override is stored and the deploy ask quotes it.
    """
    from verification import record

    reason = redact(waiver, 300).strip()
    if not reason:
        return _refused("a waiver needs a reason")
    held = _waiver_row(ctx, stage["stage"])
    if held is not None:
        return _result_of(True, False, str(held["id"]), "waiver already recorded for this source")
    red = _red_run(ctx)
    override = redact(override_red, 300).strip()
    if red is not None and not override:
        return _refused(f"the newest test run for this source ({red['id']}) failed: fix it and re-run. A waiver is "
                        "for tests that could not run; if the user accepts the red run, add --override-red \"<their reason>\"")
    extra = {"chain": ctx.chain.get("id"), "stage": stage["stage"]}
    if red is not None:
        extra.update(override_red=override, red_run=str(red["id"]))
    row = record(ctx.ws, kind="waiver", command=f"loop verify stage {stage['stage']} --waiver", exit_code=0,
                 fingerprint=ctx.fingerprint, output_tail=reason, extra=extra)
    said = f"waived: {reason}" + (f" (over red run {red['id']}; override: {override})" if red is not None else "")
    return _result_of(True, False, str(row["id"]), said)


# ---------------------------------------------------------------------------- state: manifest block


def _cell(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "-")).replace("|", "/").strip() or "-"


def _state_cell(item: dict[str, Any], fingerprint: str) -> str:
    text = item["state"]
    if item["stage"] == "deploy" and item["state"] != "skipped":
        if item["state"] in ("current", "pending"):
            text += " - asks approval"
        text += f" - source {_short(fingerprint)}"
    elif item["approval"] and item["state"] in ("current", "pending"):
        text += " - asks approval"
    if item["state"] in ("skipped", "blocked") and item["reason"]:
        text += f" - {item['reason']}"
    if item["state"] == "done" and item["evidence"]:
        text += f" ({item['evidence']})"
    if item.get("inserted"):
        text += f" (inserted: {item['inserted']})"
    return _cell(text)


def _restart_line(chain: dict[str, Any]) -> list[str]:
    """CR-10: the same words started over; name the chain they did not resume."""
    restarted = chain.get("restarted")
    if not isinstance(restarted, dict) or not restarted.get("from"):
        return []
    return [f"- New chain: the same words started over - {restarted['from']} {restarted.get('why') or 'was not resumed'}."]


def _request_line(chain: dict[str, Any], workspace: Path | None = None) -> str:
    text = str(chain.get("text") or "")
    shown = text if len(text) <= SHOWN_TEXT else text[: SHOWN_TEXT - 3] + "..."
    line = f'- Request: "{shown}"'
    if workspace and text:
        idea = workspace / "plan/IDEA.md"
        if idea.is_file() and idea.read_text(encoding="utf-8", errors="replace").split("\n", 4)[-1].strip() == text:
            line = "- Request: `plan/IDEA.md`"
    if chain.get("matched"):
        line += " - matched: " + ", ".join(str(m) for m in chain["matched"])
    mods = chain.get("modifiers") or {}
    if mods.get("ship_requested"):
        line += "; ship requested"
    elif mods.get("conditional_deploy"):
        line += "; deploy only if an environment is available"
    elif mods.get("ship_words") and "deploy" not in [s.get("stage") if isinstance(s, dict) else s for s in chain.get("stages") or []]:
        line += f"; ship asked - {_chain_name(chain)} has no deploy stage, run /deploy after"
    if chain.get("forced"):
        line += "; named: " + ", ".join(chain["forced"])
    if chain.get("ambiguous_with"):
        line += f"; also matched: {chain['ambiguous_with']}"
    return line


def _mode_line(chain: dict[str, Any], state: dict[str, Any]) -> str:
    if state["mode"] == "plan":
        focus = state["focus"]
        if focus:
            shown = ", ".join(f"{t['id']} ({t['title']})" if t["title"] else t["id"] for t in focus[:3])
            what = ("focus task " if len(focus) == 1 else "focus tasks ") + shown + (" ..." if len(focus) > 3 else "")
        else:
            what = "no task covers this request yet (plan-mode-uncovered)"
    elif any(item["stage"] == "implement" for item in state["stages"]):
        what = f"spec {CHAIN_SPEC} (plan plus acceptance list)"
    else:
        what = "no product plan needed"
    return f"- Mode: {state['mode']} - {what}; runner {RUNNER}; chain {chain.get('id')}"


def _deploy_line(ctx: _Ctx) -> str:
    target = ctx.target
    if target is None:
        return "- Deploy target: provider undecided - deployment-plan asks first (Stop Condition 1)."
    proposed = target.get("proposed")
    excluded = [str(env) for env in ctx.mods.get("env_excluded") or []]
    if proposed in excluded:
        proposed = None
    live = list(target.get("existing") or [])
    where = f"proposed env: {proposed}" if proposed else "no environment to propose - ask which one (Stop Condition 4)"
    if live:
        where += f" ({', '.join(live)} already live)"
    if excluded:
        where += f"; never {', '.join(excluded)} (the request excluded it)"
    return f"- Deploy target: {target.get('provider')}; {where}. Prod only when you name it."


def chain_skills(chain: dict[str, Any]) -> set[str]:
    """Every skill the chain's frozen stages can load: primary, specialists, default and named."""
    names: set[str] = set(str(n) for n in chain.get("forced") or [])
    for stage in chain.get("stages") or []:
        if isinstance(stage, dict):
            names.update(_listed(stage))
            names.update(str(n) for n in stage.get("forced") or [])
    return names


def _chain_name(chain: dict[str, Any]) -> str:
    """The CHAIN header: a direct chain by its target ('run-tests', 'revise'), any other by its intent."""
    if chain.get("kind") == "direct" and chain.get("label"):
        return str(chain["label"])
    return str(chain.get("intent") or chain.get("label") or "chain")


MENU_REPLY = ("- Then re-run session start with `<recipe>: <the user's own words>`: the stages match their skills "
              "on those words.")
# The one case where the orchestrator answers the menu itself. Printed only while a person is watching
# (manifest_block): an unattended run's menu never offers it, and its words never pick a route (_route).
MENU_PICK = ("- Except when the words plainly say which recipe (a new capability: build-feature; something wrong: "
             "fix-bug; or one named here): choose it, say so in one line, and re-run the same way. In doubt, ask.")
# Recipes a request cannot pick by naming one in front of itself, and that the menu does not list among the
# others: a deploy and a schedule start from the user's own words for them, through their own gates.
PICK_NEVER = ("deploy", "automation")


def _menu_block(menu: list[dict[str, Any]], recommended: str | None, others: list[str] | None = None, *,
                pick: bool = False) -> list[str]:
    lines = ["", "## Chain", "", "- No recipe matched - Stop Condition 4: ask which one; nothing is written until then."]
    for number, option in enumerate(menu[:3], 1):
        lines.append(f'- {number}. {option.get("intent")} - e.g. "{option.get("example", "")}"')
    lines.append("- Reply with a recipe name as shown (e.g. fix-bug), or describe the work in other words.")
    lines.append(MENU_REPLY)
    if pick:
        lines.append(MENU_PICK)
    shown = {str(option.get("intent")) for option in menu[:3]}
    others = [name for name in others or [] if name not in shown and name not in PICK_NEVER]
    if others:
        lines.append("- Other recipes: " + ", ".join(others))
    if recommended:
        lines.append(f"- Recommended: {recommended}")
    return lines


def manifest_block(workspace: Path | str | None, result: dict[str, Any] | None, *,
                   data: dict[str, Any] | None = None, root: Path = ROOT) -> list[str]:
    """The `## Chain` section of the session manifest: the stage now, its skills, and what closes it.

    `result` is a session_chain() result, a stored chain, or a menu route. About fifteen
    lines; empty when there is no chain, so a plain `/loop-engine` manifest is unchanged.
    """
    if not result:
        return []
    if result.get("menu"):
        recipes = [str(r["intent"]) for r in (data if data is not None else load(root)).get("recipes", [])]
        return _menu_block(list(result["menu"]), result.get("recommended"), recipes,
                           pick=not _unattended(Path(workspace) if workspace else None))
    chain = result if "stages" in result and "id" in result else result.get("chain")
    if not chain:
        return []
    data = data if data is not None else load(root)
    ctx = _Ctx(workspace, chain, data=data, root=root)
    state = _status(ctx)
    current = next((i for i in state["stages"] if i["stage"] == state["current"]), None)
    lines = ["", "## Chain", "", f"CHAIN: {_chain_name(chain)}",
             f"STAGE: {state['current'] or 'complete'}", "", _request_line(chain, ctx.ws), *_restart_line(chain),
             _mode_line(chain, state), "",
             "| # | Stage | State | Skills | File |", "|---|---|---|---|---|"]
    for number, item in enumerate(state["stages"], 1):
        lines.append(f"| {number} | {item['stage']} | {_state_cell(item, state['fingerprint'])} | "
                     f"{_cell(', '.join(item['skills']))} | {_cell(item['file'])} |")
    lines.append("")
    if current is not None and current["reason"]:
        lines.append(f"- Closes when: {current['reason']}")
    until = str(ctx.mods.get("until") or "")
    if until:
        lines.append(f"- Done when: {_cell(until)} (the request's own predicate) - write it under "
                     f"`## Done when` in {CHAIN_SPEC}; the chain is not done before it holds.")
    run_skips = {UNATTENDED_SKIP, _stop_skip(ctx)} - {""}
    deploys = any(item["stage"] == "deploy" and item["reason"] not in run_skips for item in state["stages"])
    if deploys and not state["complete"]:
        # DOC-23: a finished chain proposes no next environment.
        lines.append(_deploy_line(ctx))
    accepted = _waiver_row(ctx, "test")
    if accepted is not None and accepted.get("override_red"):
        lines.append(f"- Red run accepted: tests failed on this source ({accepted.get('red_run')}); the user said "
                     f"\"{_cell(accepted['override_red'])}\" (waiver {accepted['id']})"
                     + ("; the deploy ask quotes it." if deploys else "."))
    verified = ctx.verification
    line = f"- Verification: {'verified' if verified['verified'] else 'NOT verified'} - {verified.get('reason', '')}."
    also = [f"{skill} ({item['stage']})" for item in state["stages"] for skill in item["overflow"]]
    if also:
        line += " Also available: " + ", ".join(also) + "."
    lines.append(line)
    lines += _library_line(state, ctx)
    if chain.get("ignored"):
        lines.append("- Ignored: " + "; ".join(str(i) for i in chain["ignored"]))
    lines += [f"- {note}" for note in state["notes"]]
    if chain.get("reply"):
        lines.append(f"- Report at the end: {chain['reply']}")
    return lines


LIBRARY_LEAD = "- Library, not loaded (judge from the request; name one in a stage's brief only when the work plainly needs it): "


def _library_line(state: dict[str, Any], ctx: _Ctx) -> list[str]:
    """One line: each open stage's specialists that no signal brought in, with what each is for.

    A skill shows once, under the first open stage that lists it, and never when any stage
    of the chain already loads it. No open stage has one: no line.
    """
    hints = _hints(str(ctx.root))
    loaded = {skill for item in state["stages"] for skill in [*item["skills"], *item["overflow"]]}
    seen: set[str] = set()
    groups = []
    for item in state["stages"]:
        if item["state"] not in ("current", "pending"):
            continue
        names = [n for n in item.get("library") or [] if n not in loaded and n not in seen]
        seen.update(names)
        if names:
            groups.append(f"{item['stage']}: " + ", ".join(f"{n} ({hints[n]})" if hints.get(n) else n for n in names))
    if any(item["state"] in ("current", "pending") for item in state["stages"]):
        other = _other_library(ctx, loaded | seen)
        if other:
            groups.append("other: " + ", ".join(f"{n} ({hints[n]})" if hints.get(n) else n for n in other))
    return [LIBRARY_LEAD + "; ".join(groups)] if groups else []


OTHER_LIBRARY_MAX = 3
OTHER_LIBRARY_SCORE = 2


def _other_library(ctx: _Ctx, held: set[str]) -> list[str]:
    """Library skills outside the chain's stages whose description shares words with the request, best first.

    A request can need a skill its chain has no stage for (a feature that adds a table is
    still data-engineering's). Signal matches are left out: the on-demand line names those.
    """
    try:
        from agent_skill_router import CONSENT_REQUIRED
        from skill_triggers import find
    except Exception as _degraded_exc:  # noqa: BLE001 - no ranking: the stage groups still show
        _degraded_note("chain_router._other_library", _degraded_exc)
        return []
    names = []
    for row in find(ctx.text, limit=12, root=ctx.root):
        name = row["name"]
        if row["tier"] != "library" or row["score"] < OTHER_LIBRARY_SCORE or name in held or name in CONSENT_REQUIRED:
            continue
        if not ctx._signal({"skill": name}):
            names.append(name)
        if len(names) == OTHER_LIBRARY_MAX:
            break
    return names


# ---------------------------------------------------------------------------- state: session


def _add_ship_tail(chain: dict[str, Any], routed: dict[str, Any], data: dict[str, Any]) -> None:
    """Freeze the deploy tail a mid-chain 'ship it' added (see _resume) into the stored chain.

    The recipe hash is re-taken only when the manifest is unchanged since the chain
    started, so the tail itself never raises the edited-manifest note, and a real edit still does.
    """
    stored = {s.get("stage") if isinstance(s, dict) else str(s) for s in chain.get("stages") or []}
    added = [d for d in routed.get("stage_defs") or []
             if d.get("inserted") == SHIP_TAIL_ADDED and d["stage"] not in stored]
    if not added:
        return
    unchanged = str(chain.get("recipe_hash") or "") == recipe_hash(chain, data)
    chain["stages"] = list(chain.get("stages") or []) + [_freeze(data, d) for d in added]
    chain["inserted"] = {**dict(chain.get("inserted") or {}), **{d["stage"]: SHIP_TAIL_ADDED for d in added}}
    if unchanged:
        chain["recipe_hash"] = recipe_hash(chain, data)


def session_chain(workspace: Path | str | None, *, text: str | None, previous: dict[str, Any] | None = None,
                  command: str | None = None, data: dict[str, Any] | None = None,
                  root: Path = ROOT) -> dict[str, Any]:
    """What session start stores: {chain, menu, recommended, bootstrap_plan, previous_chain}.

    Empty text resumes the stored chain (or none: today's routing). A continuation keeps
    it, with ship words opening the deploy tail when the chain has one. The same words
    again resume too, so a restarted session does not reset its progress. A new request
    replaces the chain and hands the old one back as previous_chain. A menu stores
    nothing: the caller leaves meta['chain'] as it is.
    """
    data = data if data is not None else load(root)
    routed = route(text, workspace, previous=previous, data=data, root=root)
    out: dict[str, Any] = {"chain": None, "menu": None, "recommended": None, "bootstrap_plan": False,
                           "previous_chain": None, "kind": routed["kind"], "rule": routed.get("rule", 0)}
    if routed["kind"] == "menu":
        out.update(menu=list(routed["menu"]), recommended=routed.get("recommended"))
        return out
    if routed["kind"] in ("empty", "continue"):
        if previous and routed.get("resumed"):
            chain = json.loads(json.dumps(previous))
            if routed["kind"] == "continue":
                chain["modifiers"] = routed["modifiers"]
                chain["env_hint"] = str(routed["modifiers"].get("env_hint") or chain.get("env_hint") or "")
                _add_ship_tail(chain, routed, data)
            out["chain"] = chain
        return out
    words = redact(routed.get("original") or routed.get("text") or "")
    stale = ""
    if previous and previous.get("intent") == routed.get("intent") and _same_words(previous.get("text"), words):
        stale = _stale(workspace, previous, data, root)
        if not stale:
            out["chain"] = previous
            return out
    chain = plan_chain(workspace, routed, data=data, root=root, command=command)
    if stale:
        chain["restarted"] = {"from": str(previous.get("id") or ""), "why": stale}
    out.update(chain=chain, bootstrap_plan=bool(routed.get("bootstrap_plan")), previous_chain=previous or None)
    return out


def _same_words(stored: Any, words: str) -> bool:
    """The same request typed again: case, runs of spaces and trailing punctuation do not count."""
    def norm(text: Any) -> str:
        return re.sub(r"[\s.!?,;:]+$", "", re.sub(r"\s+", " ", str(text or "").strip().lower()))
    return bool(norm(words)) and norm(stored) == norm(words)


def _stale(workspace: Path | str | None, chain: dict[str, Any], data: dict[str, Any], root: Path) -> str:
    """Why the same words start a new chain instead of resuming this one, or '' to resume.

    A complete chain has nothing left to resume, and one older than resume_max_days
    was frozen against a workspace that has moved on (CR-10).
    """
    limit = int(data.get("resume_max_days", 7))
    started = _epoch(chain.get("started_at"))
    if started is not None:
        days = (datetime.now(timezone.utc).timestamp() - started) / 86400
        if days > limit:
            return f"is {int(days)} days old (resume_max_days {limit})"
    try:
        if status(workspace, chain, data=data, root=root)["complete"]:
            return "is complete"
    except Exception as _degraded_exc:  # noqa: BLE001 - an unreadable chain is not resumed by words alone
        _degraded_note("chain_router._stale", _degraded_exc)
        return "could not be read"
    return ""


# ---------------------------------------------------------------------------- coverage check


BUILD_FEATURE = ["implement", "test", "review", "security", "deploy-prep", "deploy"]
NEVER_SKIP_WHENS = {"always", "not-verified", "code-changed", "source-changed"}


def _skill_of(path: str) -> str:
    """'skills/<name>/SKILL.md' -> '<name>'."""
    return Path(path).parent.name


def _listed(stage: dict[str, Any]) -> list[str]:
    names = list(stage.get("primary", [])) + [s["skill"] for s in stage.get("specialists", [])]
    return names + ([str(stage["default"])] if stage.get("default") else [])


def _whens(data: dict[str, Any]) -> list[tuple[str, str, dict[str, Any] | None]]:
    """(where, expression, specialist entry) for every gate the manifest declares."""
    found: list[tuple[str, str, dict[str, Any] | None]] = []
    for name, stage in data.get("stages", {}).items():
        found.append((f"stage {name}", str(stage.get("when") or "always"), None))
        found += [(f"stage {name} specialist {s['skill']}", str(s.get("when") or "always"), s)
                  for s in stage.get("specialists", [])]
    for recipe in data.get("recipes", []):
        for entry in recipe.get("stages", []):
            where = f"recipe {recipe.get('intent')} stage {entry.get('stage')}"
            if "when" in entry:
                found.append((where, str(entry["when"]), None))
            found += [(f"{where} add {s['skill']}", str(s.get("when") or "always"), s) for s in entry.get("add", [])]
    found += [(f"tail_rules {name}", str(expr), None) for name, expr in data.get("tail_rules", {}).items()]
    found += [(f"named_chain then {e.get('stage')}", str(e.get("when") or "always"), None)
              for e in data.get("named_chain", {}).get("then", [])]
    found += [(f"direct {t.get('name')}", str(t["when"]), None) for t in data.get("direct", []) if t.get("when")]
    return found


def _gated(expr: str) -> bool:
    """Every OR-term needs deploy-target or ship-requested: deploy is never offered on anything else."""
    return all({a.strip() for a in term.split("+")} & {"deploy-target", "ship-requested"}
               for term in str(expr or "always").split("|"))


def _rule_reachability(data: dict[str, Any], root: Path) -> list[str]:
    from skill_triggers import skill_names

    names = set(skill_names(root))
    listed: dict[str, str] = {}
    for name, stage in data.get("stages", {}).items():
        for skill in _listed(stage):
            listed.setdefault(skill, f"stage {name}")
    for recipe in data.get("recipes", []):
        for entry in recipe.get("stages", []):
            for skill in list(entry.get("primary", [])) + [s["skill"] for s in entry.get("add", [])]:
                listed.setdefault(skill, f"recipe {recipe.get('intent')} stage {entry.get('stage')}")
    errors = [f"rule 1: {where} lists unknown skill '{skill}'" for skill, where in sorted(listed.items())
              if skill not in names]
    errors += [f"rule 1: anchors name unknown skill '{skill}'" for skill in sorted(data.get("anchors", {}))
               if skill not in names]
    exempt = set(data.get("reachability_exempt") or [])
    errors += [f"rule 1: skill '{skill}' is not listed in any stage or recipe" for skill in sorted(names - set(listed) - exempt)]
    return errors


def _rule_intents(data: dict[str, Any], root: Path) -> list[str]:
    intents = [str(r.get("intent")) for r in data.get("recipes", [])]
    errors = [f"rule 2: intent '{i}' has no recipe" for i in INTENTS if i not in intents]
    errors += [f"rule 2: recipe '{i}' is not one of the {len(INTENTS)} intents" for i in intents if i not in INTENTS]
    errors += [f"rule 2: intent '{i}' has two recipes" for i in sorted({i for i in intents if intents.count(i) > 1})]
    with tempfile.TemporaryDirectory(prefix="chain-check-") as tmp:
        ws = Path(tmp)
        (ws / "src").mkdir()
        (ws / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
        for recipe in data.get("recipes", []):
            example = str(recipe.get("example") or "")
            if not example:
                errors.append(f"rule 2: recipe '{recipe.get('intent')}' has no example")
                continue
            routed = route(example, ws, data=data, root=root)
            if routed["kind"] == "menu" or routed.get("intent") != recipe.get("intent"):
                errors.append(f"rule 2: recipe '{recipe.get('intent')}' example \"{example}\" routes to "
                              f"{routed['kind']} {routed.get('intent')}")
    return errors


def _rule_build_feature(data: dict[str, Any], root: Path) -> list[str]:
    stages = [e.get("stage") for e in _recipe_by_intent(data, "build-feature").get("stages", [])]
    if stages != BUILD_FEATURE:
        return [f"rule 3: build-feature stages are {stages}, not {BUILD_FEATURE}"]
    return []


def _rule_deploy(data: dict[str, Any], root: Path) -> list[str]:
    errors = []
    library = data.get("stages", {}).get("deploy")
    if library is not None:
        if library.get("approval") is not True:
            errors.append("rule 4: stage deploy must declare approval true")
        if not _gated(str(library.get("when") or "always")):
            errors.append("rule 4: stage deploy 'when' must be gated by deploy-target or ship-requested")
    if "deploy" in data.get("tail_rules", {}) and not _gated(data["tail_rules"]["deploy"]):
        errors.append("rule 4: tail_rules deploy must be gated by deploy-target or ship-requested")
    lists = [(f"recipe {r.get('intent')}", r.get("stages", [])) for r in data.get("recipes", [])]
    lists += [(f"direct {t.get('name')}", [{"stage": s} for s in t.get("stages", [])]) for t in data.get("direct", [])]
    for where, entries in lists:
        names = [e.get("stage") for e in entries]
        for index, entry in enumerate(entries):
            if entry.get("stage") != "deploy":
                continue
            if "approval" in entry and entry["approval"] is not True:
                errors.append(f"rule 4: {where} deploy must keep approval true")
            if "when" in entry and not entry.get("tail") and not _gated(str(entry["when"])):
                errors.append(f"rule 4: {where} deploy 'when' {entry['when']!r} is not gated by deploy-target or ship-requested")
            if "deploy-prep" not in names[:index]:
                errors.append(f"rule 4: {where} deploy is not preceded by deploy-prep")
    return errors


def _rule_never_skip(data: dict[str, Any], root: Path) -> list[str]:
    never = list(data.get("never_skip") or [])
    errors = [f"rule 5: never_skip must list {s}" for s in ("implement", "test", "review") if s not in never]
    guarded = set(never) | {"implement", "test", "review"}

    def bad(expr: str) -> bool:
        return any(atom not in NEVER_SKIP_WHENS for atom in _atoms(expr))

    for name in sorted(guarded & set(data.get("stages", {}))):
        if bad(str(data["stages"][name].get("when") or "always")):
            errors.append(f"rule 5: stage {name} 'when' may only be {', '.join(sorted(NEVER_SKIP_WHENS))}")
    code = set(data.get("code_stages") or ["implement", "diagnose", "simplify", "cover"])
    for recipe in data.get("recipes", []):
        entries = recipe.get("stages", [])
        names = [e.get("stage") for e in entries]
        for index, entry in enumerate(entries):
            if entry.get("stage") in guarded and bad(stage_when(data, entry)):
                errors.append(f"rule 5: recipe {recipe.get('intent')} stage {entry.get('stage')} 'when' "
                              f"{stage_when(data, entry)!r} may skip it")
            if entry.get("stage") in code and "review" not in names[index + 1:]:
                errors.append(f"rule 5: recipe {recipe.get('intent')} has no review after {entry.get('stage')}")
    for entry in data.get("named_chain", {}).get("then", []):
        if entry.get("stage") in guarded and bad(str(entry.get("when") or "always")):
            errors.append(f"rule 5: named_chain then {entry.get('stage')} 'when' may skip it")
    return errors


def _rule_stage_size(data: dict[str, Any], root: Path) -> list[str]:
    errors = [] if data.get("max_stage_skills") == 3 else [f"rule 6: max_stage_skills is {data.get('max_stage_skills')}, not 3"]
    for name, stage in data.get("stages", {}).items():
        primary = list(stage.get("primary", []))
        if len(primary) > 3 or (not primary and not stage.get("default")):
            errors.append(f"rule 6: stage {name} needs 1-3 primary skills or a default")
    for recipe in data.get("recipes", []):
        for entry in recipe.get("stages", []):
            if "primary" in entry and not 1 <= len(entry["primary"]) <= 3:
                errors.append(f"rule 6: recipe {recipe.get('intent')} stage {entry.get('stage')} primary needs 1-3 skills")
    return errors


def _rule_vocabulary(data: dict[str, Any], root: Path) -> list[str]:
    errors = []
    for where, expr, entry in _whens(data):
        for atom in _atoms(expr):
            name = atom.lstrip("!").strip()
            if name.split(":", 1)[0] not in PREDICATES:
                errors.append(f"rule 7: {where} uses unknown predicate '{name}'")
            elif name == "words" and not (entry or {}).get("words"):
                errors.append(f"rule 7: {where} uses 'words' without a words list")
    exits = [(f"stage {name}", stage.get("exit")) for name, stage in data.get("stages", {}).items()]
    exits.append(("named_chain", data.get("named_chain", {}).get("exit", "evidence-or-change")))
    errors += [f"rule 7: {where} uses unknown exit kind '{kind}'" for where, kind in exits if kind not in EXITS]
    return errors


def _rule_triggers(data: dict[str, Any], root: Path) -> list[str]:
    errors, seen = [], {}
    for recipe in data.get("recipes", []):
        intent = recipe.get("intent")
        for trigger in recipe.get("triggers", []):
            if trigger != trigger.lower():
                errors.append(f"rule 8: recipe {intent} trigger '{trigger}' is not lowercase")
            if trigger in seen and seen[trigger] != intent:
                errors.append(f"rule 8: trigger '{trigger}' appears in recipes {seen[trigger]} and {intent}")
            seen.setdefault(trigger, intent)
    for stage, phrases in data.get("stage_aliases", {}).items():
        errors += [f"rule 8: stage_aliases {stage} alias '{p}' is not lowercase" for p in phrases if p != p.lower()]
    return errors


def _rule_signals(data: dict[str, Any], root: Path) -> list[str]:
    from skill_triggers import load as load_triggers

    manifest = load_triggers(root)
    core, library = set(manifest.get("core", [])), manifest.get("library", {})
    errors = []
    for where, expr, entry in _whens(data):
        if entry is None or "signal" not in [a.lstrip("!") for a in _atoms(expr)]:
            continue
        skill = entry["skill"]
        if skill in core or not (library.get(skill) or {}).get("signals"):
            errors.append(f"rule 9: {where} uses 'signal', but {skill} has no library signals - use words or a state predicate")
    return errors


def _rule_consent(data: dict[str, Any], root: Path) -> list[str]:
    from agent_skill_router import CONSENT_REQUIRED

    errors = []
    for name, stage in data.get("stages", {}).items():
        if set(_listed(stage)) & CONSENT_REQUIRED and stage.get("approval") not in ("consent", True):
            errors.append(f"rule 10: stage {name} lists a consent skill and must declare approval 'consent' or true")
    for recipe in data.get("recipes", []):
        for entry in recipe.get("stages", []):
            adds = {s["skill"] for s in entry.get("add", [])} | set(entry.get("primary", []))
            if entry.get("stage") not in data.get("stages", {}) or not ("approval" in entry or adds & CONSENT_REQUIRED):
                continue
            resolved = resolve_stage(data, entry)
            if set(_listed(resolved)) & CONSENT_REQUIRED and resolved.get("approval") not in ("consent", True):
                errors.append(f"rule 10: recipe {recipe.get('intent')} stage {entry.get('stage')} lists a consent skill "
                              "and must declare approval 'consent' or true")
    return errors


def _rule_drift(data: dict[str, Any], root: Path) -> list[str]:
    from build_phase import PHASE_FILES, PHASE_SKILLS
    from plan_phase import CONDITIONAL_SKILLS
    from plan_phase import PHASE_SKILLS as PLAN_SKILLS

    by_file = {path: phase for phase, path in PHASE_FILES.items()}
    errors = []
    for name, stage in data.get("stages", {}).items():
        listed = set(_listed(stage))
        for key in ("plan_file", "plan_file_no_source"):
            phase = by_file.get(str(stage.get(key) or ""))
            if phase is None:
                continue
            errors += [f"rule 11: stage {name} does not list {_skill_of(p)} (build_phase.PHASE_SKILLS['{phase}'])"
                       for p in PHASE_SKILLS.get(phase, []) if _skill_of(p) not in listed]
    plan = data.get("stages", {}).get("plan")
    if plan is not None:
        required = {_skill_of(p) for paths in PLAN_SKILLS.values() for p in paths}
        required |= {_skill_of(path) for _, path in CONDITIONAL_SKILLS}
        errors += [f"rule 11: stage plan does not list {skill} (plan_phase)" for skill in sorted(required - set(_listed(plan)))]
    return errors


def _rule_selectable(data: dict[str, Any], root: Path) -> list[str]:
    """Each specialist must fit under the cap behind the skills that always load before it."""
    cap = int(data.get("max_stage_skills", 3))
    errors = []
    stages = [(f"stage {name}", resolve_stage(data, {"stage": name})) for name in data.get("stages", {})]
    for recipe in data.get("recipes", []):
        stages += [(f"recipe {recipe.get('intent')} stage {e.get('stage')}", resolve_stage(data, e))
                   for e in recipe.get("stages", []) if e.get("stage") in data.get("stages", {})]
    for where, stage in stages:
        ahead = len(stage.get("primary", []))
        for item in stage.get("specialists", []):
            if ahead >= cap:
                errors.append(f"rule 12: {where} can never pick {item['skill']}: {ahead} skills always load before it")
            if str(item.get("when") or "") == "always":
                ahead += 1
    return errors


def _rule_replies(data: dict[str, Any], root: Path) -> list[str]:
    return [f"recipe {r.get('intent')} has an empty reply" for r in data.get("recipes", []) if not str(r.get("reply") or "").strip()]


def _rule_deploys_ask(data: dict[str, Any], root: Path) -> list[str]:
    """Any other stage that deploys must ask too, so an unattended run parks it. Rule 4 holds deploy itself."""
    library = data.get("stages", {})
    stages = [(f"stage {name}", resolve_stage(data, {"stage": name})) for name in library if name != "deploy"]
    stages += [(f"recipe {r.get('intent')} stage {e.get('stage')}", resolve_stage(data, e))
               for r in data.get("recipes", []) for e in r.get("stages", [])
               if e.get("stage") in library and e.get("stage") != "deploy" and ("approval" in e or "primary" in e)]
    return [f"rule 13: {where} deploys (exit deployed or the deploy skill), so it must declare approval true"
            for where, stage in stages
            if (stage.get("exit") == "deployed" or "deploy" in stage.get("primary", [])) and stage.get("approval") is not True]


_RULES = (_rule_reachability, _rule_intents, _rule_build_feature, _rule_deploy, _rule_never_skip, _rule_stage_size,
          _rule_vocabulary, _rule_triggers, _rule_signals, _rule_consent, _rule_drift, _rule_selectable, _rule_replies,
          _rule_deploys_ask)


def check(root: Path = ROOT) -> list[str]:
    """The coverage rule: every way chains.json can drift from the skills and the build phases. [] = clean."""
    root = Path(root)
    try:
        data = load(root)
    except (OSError, ValueError) as exc:
        return [f"{MANIFEST}: unreadable ({exc.__class__.__name__}: {exc})"]
    errors: list[str] = []
    for rule in _RULES:
        try:
            errors += rule(data, root)
        except (KeyError, TypeError, AttributeError) as exc:
            errors.append(f"{rule.__name__}: malformed manifest ({exc.__class__.__name__}: {exc})")
    return errors


# ---------------------------------------------------------------------------- CLI


COMMANDS = ("show", "verify", "check")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="loop skills chain", description="Work chains for /loop-engine.")
    parser.add_argument("--workspace", default=None)
    sub = parser.add_subparsers(dest="command")
    show = sub.add_parser("show", help="the active chain, or a dry run of --text (writes nothing)")
    show.add_argument("--workspace", default=argparse.SUPPRESS)
    action = show.add_mutually_exclusive_group()
    action.add_argument("--text", default=None, help="route these words and show the chain; nothing is written")
    action.add_argument("--skip", default=None, metavar="STAGE", help="skip a stage of the active chain (needs --reason)")
    action.add_argument("--clear", action="store_true", help="abandon the active chain")
    show.add_argument("--reason", default="")
    show.add_argument("--json", action="store_true")
    verify = sub.add_parser("verify", help="check one stage's exit and record it")
    verify.add_argument("stage")
    verify.add_argument("--workspace", default=argparse.SUPPRESS)
    verify.add_argument("--env", default="")
    verify.add_argument("--evidence", default="")
    verify.add_argument("--waiver", default="")
    verify.add_argument("--override-red", default="", help="with --waiver over a failed run: the user's reason")
    verify.add_argument("--json", action="store_true")
    check_cmd = sub.add_parser("check", help="the chains.json coverage check")
    check_cmd.add_argument("--workspace", default=argparse.SUPPRESS)
    return parser


def _with_command(argv: list[str]) -> list[str]:
    """`show` is the default subcommand: `loop skills chain --text ...` means `show --text ...`."""
    index = 0
    while index < len(argv):
        token = argv[index]
        if token == "--workspace":
            index += 2
        elif token.startswith("--workspace="):
            index += 1
        elif token in COMMANDS or token in ("-h", "--help"):
            return argv
        else:
            break
    return argv[:index] + ["show"] + argv[index:]


def _print(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def _show(ws: Path, args: argparse.Namespace) -> int:
    from session_lifecycle import read_meta, write_meta

    meta = read_meta(ws)
    stored = meta.get(SESSION_KEY) if isinstance(meta.get(SESSION_KEY), dict) else None
    if args.text is not None:
        return _dry_run(ws, args.text, stored, args.json)
    if args.skip is not None:
        data = load()
        if args.skip in set(data.get("never_skip") or []):
            print(f"Refused: {args.skip} can never be skipped (implement, test and review always run).")
            return 2
        if stored is None:
            print("Refused: no active chain - nothing to skip.")
            return 2
        names = [s["stage"] for s in _frozen(stored, data)]
        if args.skip not in names:
            print(f"Refused: {args.skip} is not a stage of chain {stored.get('id')} ({', '.join(names)}).")
            return 2
        reason = redact(args.reason, 200).strip()
        if not reason:
            print("Refused: --skip needs --reason, the user's words for skipping it.")
            return 2
        stored.setdefault("skipped", {})[args.skip] = f"user: {reason}"
        meta[SESSION_KEY] = stored
        write_meta(ws, meta)
        print(f"Skipped {args.skip} in chain {stored.get('id')}: {reason}")
        return 0
    if args.clear:
        if stored is None:
            print("No active chain.")
            return 0
        meta["previous_chain"] = stored
        meta.pop(SESSION_KEY, None)
        write_meta(ws, meta)
        print(f"Cleared chain {stored.get('id')} ({stored.get('intent')}); kept as previous_chain.")
        return 0
    if stored is None:
        print("No active chain. Route a request with `loop session-start --command /loop-engine --text \"...\"`.")
        return 0
    if args.json:
        state = status(ws, stored)
        _print({"chain": stored, "status": state, "source": _short(state["fingerprint"])})
    else:
        print("\n".join(manifest_block(ws, stored)).strip("\n"))
    return 0


def _dry_run(ws: Path, text: str, stored: dict[str, Any] | None, as_json: bool) -> int:
    """Route and pick without writing anything: the chain this text would start, and its skills now."""
    data = load()
    routed = route(text, ws, previous=stored, data=data)
    # Redacted like the stored chain: a skip reason or a matched span can carry a secret from the request.
    summary = _scrub({key: routed.get(key) for key in ("kind", "rule", "intent", "label", "matched", "stages", "gates",
                                                       "mode", "inserted", "skipped", "ignored", "forced", "named",
                                                       "bootstrap_plan", "menu", "recommended")},
                     _secret_values(text))
    chain = None
    if routed["kind"] in ("empty", "continue"):
        chain = stored if routed.get("resumed") else None
    elif routed["kind"] != "menu":
        chain = plan_chain(ws, routed, data=data)
    state = status(ws, chain, data=data) if chain else None
    if as_json:
        _print({"dry_run": True, "route": summary, "chain": chain, "status": state,
                "fingerprint": _short(state["fingerprint"] if state else _fingerprint(ws))})
        return 0
    if routed["kind"] == "menu":
        print("\n".join(_menu_block(routed["menu"], routed.get("recommended"))).strip("\n"))
    elif chain is None:
        print("No chain: empty text with no active chain keeps today's /loop-engine routing.")
    else:
        print(f"Route: {routed['kind']} {routed.get('intent')} (rule {routed.get('rule')})")
        print("\n".join(manifest_block(ws, chain, data=data)).strip("\n"))
    print(f"Source: {_short(state['fingerprint'] if state else _fingerprint(ws))}. Dry run: nothing was written.")
    return 0


def _verify(ws: Path, args: argparse.Namespace) -> int:
    result = verify_stage(ws, args.stage, env=args.env, evidence=args.evidence, waiver=args.waiver,
                          override_red=args.override_red)
    if args.json:
        _print(result)
    else:
        word = "ok" if result["ok"] else ("blocked" if result["blocked"] else "not yet")
        tail = f" [{result['evidence_id']}]" if result["evidence_id"] else ""
        print(f"{args.stage}: {word}{tail} - {result['reason']}")
        if args.stage == "deploy" and result["ok"]:
            import explore  # F6: a closed deploy suggests walking the release (never for prod)

            hint = explore.after_deploy_line(args.env)
            if hint:
                print(hint)
    return 0 if result["ok"] else (2 if result["blocked"] else 1)


def main(argv: list[str] | None = None) -> int:
    """`loop skills chain`: 0 ok, 1 not yet (or check errors), 2 blocked or refused."""
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    args = _parser().parse_args(_with_command(list(sys.argv[1:] if argv is None else argv)))
    if args.command == "check":
        errors = check()
        for error in errors:
            print(error)
        if not errors:
            print(f"{MANIFEST}: coverage check passed")
        return 1 if errors else 0
    ws = resolve_workspace(args.workspace)
    if args.command == "verify":
        return _verify(ws, args)
    return _show(ws, args)


if __name__ == "__main__":
    raise SystemExit(main())
