#!/usr/bin/env python3
"""Install thin router skills into every coding agent, pointing at the installed app.

Requirement: whether the user works globally or inside a project, any coding
agent must be able to run every Loop command (`/plan-loop`, `/develop-product`,
...) **from the single installed app** — and switching agents mid-task must need
no manual setup. So Loop installs routers into **all known agent skill dirs at
once**, not just the one the user picked.

Loop's canonical skills are not self-contained documents: they read `AGENTS.md`
and `templates/`, and run `scripts/` from the app root. Copying them into a
user's project or a tool's config dir would break those references and create
drift. So this installer never copies content — it generates one ~15-line router
`SKILL.md` per command. Each router carries the skill's own `description` as its
trigger and a pointer back to the app, so agents load the real skill from the
single installed runtime. Editing a canonical skill's body needs no reinstall.
Its `description` is copied into the router, so a description edit needs
`loop update` (or setup) to reach the tool, as adding or renaming a skill does;
auto-update in pull mode refreshes the routers after a fast-forward.

A command *is* a skill. There was a `commands/<name>.md` beside every
`skills/<name>/SKILL.md`, and the router named both — two documents describing one
capability, which drifted (plan-loop ended up with two steps numbered `9a`). The
set of commands is now the set of skills that do not declare
`user-invocable: false`.

Directory name is prefixed `loop-<command>` for collision-safety and clear
ownership; the `name:` frontmatter stays the clean command name so `/plan-loop`
still resolves. Ownership is tracked per destination via a
`.loop-engineer-manifest.json` plus a `loop-engineer:generated` marker inside
each router — install/update/uninstall never touch a directory Loop didn't
create, and re-installs clean up older full-copy (v1/v2) installs automatically.

Claude Code needs no plugin: its skills and slash commands are unified, so the
router in `~/.claude/skills/` is directly invokable as `/plan-loop`. See
`docs/DISTRIBUTION.md`.

Exactly one router per command must be visible to each agent, or every command
shows up twice in its menu. Three sources of doubles are handled at install time:
- The universal `~/.agents/skills` beside an agent's own global dir, for the
  agents that read both. Codex deprecated `~/.codex/skills` for it, so at user
  scope it is live: every agent that also reads it shares that one copy, and
  Loop's routers are swept out of the agent's own dir (`destinations`). With no
  agent living there it is skipped, as before.
- A deprecated dir the agent still reads, such as Codex's `~/.codex/skills`:
  Loop's routers there are pruned on every install (`legacy_skill_paths`).
- The flat command wrappers written by Loop <= v2, pruned unless
  `--keep-legacy-commands` is passed. That prune is the migration path off the
  old generator (removed in v3) and must outlive it - installs from before the
  switch still have those files.

Standard library only, so it runs in fresh clones and direct-agent environments.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import sys
import time
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

from harness_adapters import ADAPTERS, library_mode, path_table

ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = ROOT / "skills"
MANIFEST_NAME = ".loop-engineer-manifest.json"
GENERATOR = "loop-engineer"
MARKER = "loop-engineer:generated"
DIR_PREFIX = "loop-"


def _core_names() -> set[str] | None:
    """Core-tier skills, or None when there is no trigger index (then everything is core)."""
    path = ROOT / "manifests" / "skill_triggers.json"
    if not path.is_file():
        return None
    try:
        return set(json.loads(path.read_text(encoding="utf-8")).get("core", []))
    except (OSError, json.JSONDecodeError):
        return None


def is_core(name: str) -> bool:
    core = _core_names()
    return core is None or name in core


def combined_mode(hosts: list[str]) -> str:
    """One skills directory can serve several hosts; use a mode every one of them can read."""
    modes = {library_mode(h) for h in hosts}
    if modes == {"hidden"}:
        return "hidden"
    if modes == {"index"}:
        return "index"
    return "short"

# Loaded from one declarative file per supported agent. `user` is the global
# skills dir; `project` is the optional per-repo skills dir.
# Several agents read the universal `.agents/skills` at project scope, so those
# project paths intentionally collapse and are de-duplicated at install time. At
# user scope they share `~/.agents/skills` once it is live - see `destinations`.
HOSTS: dict[str, dict[str, str]] = path_table("skill_paths")
UNIVERSAL = "universal"

# A skills dir an agent deprecated but still reads. Codex scans `$CODEX_HOME/skills`
# (kept for backward compatibility) as well as `~/.agents/skills`, and does not
# merge two skills with one name - both appear in its picker. So the routers an
# older Loop wrote there are pruned on every install and uninstall, including the
# bare-name v1/v2 wrappers, which carry the same marker.
LEGACY_SKILL_DIRS: dict[str, dict[str, str]] = path_table("legacy_skill_paths")

# Loop <= v2 also generated flat command wrappers via a per-tool generator that
# v3 removed. Claude Code unifies slash commands and skills in
# one namespace, so a leftover `~/.claude/commands/plan-loop.md` next to the
# `loop-plan-loop` router lists `/plan-loop` twice; for the others the wrappers
# are dead weight pointing at the same app. Install prunes any file carrying our
# marker, and never touches hand-written commands. Codex's went to
# `~/.codex/skills/<name>/SKILL.md` (bare, unprefixed); `LEGACY_SKILL_DIRS` covers them.
LEGACY_COMMAND_DIRS: dict[str, dict[str, str]] = path_table("legacy_command_paths")

# Agents Loop no longer supports. Earlier versions wrote routers to these user dirs, and Pi's
# slash commands to its prompts dir; nothing updates them now, so they would keep pointing at
# this app. An install or uninstall that names no agent removes Loop's own files there -
# marker-carrying ones only; the agent's own and hand-made skills stay.
RETIRED_SKILL_DIRS: dict[str, str] = {
    "factory": "~/.factory/skills", "gemini": "~/.gemini/skills", "hermes": "~/.hermes/skills",
    "kimi": "~/.kimi-code/skills", "kiro": "~/.kiro/skills", "pi": "~/.pi/agent/skills",
    "slate": "~/.slate/skills",
}
RETIRED_COMMAND_DIRS: dict[str, str] = {"pi": "~/.pi/agent/prompts"}


# Documented aliases from AGENTS.md. Each gets its own router so
# skills-only tools resolve the alias too, not just the canonical command.
# The table lives once, in `skill_meta.COMMAND_TO_SKILL`; this is a name for it, not a copy.
from skill_meta import COMMAND_TO_SKILL as ALIASES  # noqa: E402


# Some agents unify slash commands and skills in one namespace; opencode does not.
# There, a skill is model-invoked - the agent chooses it from its description - and
# `/name` reads a separate command directory. Installing only skills left `opencode
# debug skill` listing all 36 routers while `/plan-loop` matched nothing, because the
# user was typing into the namespace we had not populated.
#
# Paths are opencode's own documented layout (`opencode debug skill` -> the built-in
# `customize-opencode` skill): `~/.config/opencode/command/<name>.md`, singular.
# Cline splits the namespace another way: its skills are on-demand and reachable from the
# `/` picker only under their folder name (`/loop-plan-loop`), while a user typing
# `/plan-loop` is addressing Cline's *workflows* - `~/Documents/Cline/Workflows/<name>.md`
# globally, `.clinerules/workflows/<name>.md` per repo, invoked with the extension
# (`/plan-loop.md`). Cline also requires a skill's `name` to equal its directory, which
# the `loop-` prefixed routers already satisfy.
SLASH_COMMAND_HOSTS: dict[str, dict[str, str]] = path_table("command_paths")


# A router points at the installed app, which by construction sits outside whatever
# product folder the user is working in. opencode guards reads outside the project with
# its `external_directory` permission, so without a rule it asks on the first loop
# command in every new workspace - and the answer is always yes, which makes it a prompt
# that teaches people to click through prompts.
#
# Config lives at `~/.config/opencode/opencode.json[c]`. opencode hard-fails on invalid
# config, so this only ever writes a file it could parse, and never edits a value the
# user already set.
PERMISSION_HOSTS: dict[str, dict[str, str]] = path_table("permission_paths")
CONFIG_NAMES = ("opencode.jsonc", "opencode.json")
SCHEMA_URL = "https://opencode.ai/config.json"


def app_globs() -> list[str]:
    """Paths a router may send an agent to read, as permission globs."""
    globs = ["~/.loop-engineer/**"]
    try:
        from loop_home import loop_home

        home = loop_home().resolve().as_posix()
        if not home.startswith(str(Path.home().as_posix()) + "/.loop-engineer"):
            globs.append(f"{home}/**")
    except Exception as _degraded_exc:  # noqa: BLE001 - a missing home must not stop the install
        _degraded_note("install_skills.app_globs", _degraded_exc)
        pass
    app = APP_ROOT.resolve().as_posix()
    if not any(app.startswith(g.rstrip("*").rstrip("/").replace("~", Path.home().as_posix())) for g in globs):
        globs.append(f"{app}/**")
    return globs


def _config_path(folder: Path) -> Path:
    for name in CONFIG_NAMES:
        if (folder / name).is_file():
            return folder / name
    return folder / CONFIG_NAMES[1]


def ensure_permissions(folder: Path, *, dry_run: bool) -> tuple[Path, list[str], str]:
    """Grant read access to the app root. Returns (path, globs added, note)."""
    path = _config_path(folder)
    config: dict = {}
    if path.is_file():
        raw = path.read_text(encoding="utf-8", errors="ignore")
        try:
            config = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            # Comments, trailing commas, or a hand-rolled JSONC file. Rewriting it
            # would drop whatever the author wrote there, and a broken opencode config
            # stops opencode starting - so say what to add and change nothing.
            return path, [], "not plain JSON - left alone"
    if not isinstance(config, dict):
        return path, [], "not an object - left alone"

    permission = config.setdefault("permission", {})
    if not isinstance(permission, dict):
        return path, [], "`permission` is not an object - left alone"
    external = permission.setdefault("external_directory", {})
    if isinstance(external, str):
        return path, [], f"`external_directory` is already {external!r} - left alone"
    if not isinstance(external, dict):
        return path, [], "`external_directory` is not an object - left alone"

    added: list[str] = []
    # opencode evaluates the LAST matching rule, so the broad default goes in first and
    # every allow is appended after it.
    if not external:
        external["*"] = "ask"
        added.append("*")
    for glob in app_globs():
        if glob in external:
            continue
        external[glob] = "allow"
        added.append(glob)

    if not added:
        return path, [], "already granted"
    config.setdefault("$schema", SCHEMA_URL)
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return path, added, ""


def render_command(name: str, target: str | None = None, mode: str = "core") -> str:
    """A slash command for a host that keeps commands separate from skills.

    The filename is the command, so the frontmatter carries no `name`; the body is
    the template opencode runs when the user types `/<name>`.
    """
    target = target or name
    desc = short_description(name, target) if mode != "core" and not is_core(target) else command_description(target)
    body = render_router(name, target).split("---\n", 2)[-1].lstrip()
    return "---\n" + f'description: "{desc}"\n' + "---\n\n" + body


def install_commands(dest: Path, names: list[str], *, dry_run: bool, mode: str = "core") -> tuple[int, int]:
    """Write slash commands into one directory. Returns (written, pruned)."""
    want: dict[str, str] = {n: n for n in names}
    for alias, target in ALIASES.items():
        if target in names:
            want[alias] = target

    if not dry_run:
        dest.mkdir(parents=True, exist_ok=True)

    written = 0
    for name, target in want.items():
        path = dest / f"{name}.md"
        # Never clobber a command the user wrote themselves.
        if path.exists() and MARKER not in path.read_text(encoding="utf-8", errors="ignore"):
            continue
        if not dry_run:
            path.write_text(render_command(name, target, mode), encoding="utf-8")
        written += 1

    pruned = 0
    if dest.exists():
        for entry in dest.glob("*.md"):
            if entry.stem in want:
                continue
            if MARKER in entry.read_text(encoding="utf-8", errors="ignore"):
                if not dry_run:
                    entry.unlink()
                pruned += 1
    return written, pruned


def uninstall_commands(dest: Path, *, dry_run: bool) -> int:
    """Remove Loop-written slash commands from one directory. Returns how many.

    `install_commands` prunes stale ones, but uninstall used to skip these dirs
    entirely - so `loop skills uninstall` left `/plan-loop` completing in opencode
    long after the routers were gone, pointing at an app root that may no
    longer exist. Only files carrying our marker are touched.
    """
    if not dest.exists():
        return 0
    removed = 0
    for entry in dest.glob("*.md"):
        try:
            text = entry.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if MARKER not in text:
            continue
        if not dry_run:
            entry.unlink()
        removed += 1
    return removed


def _check_aliases() -> None:
    """An alias pointing at itself would install a router shadowing the real command.

    The rename of `product-develop` to `develop-product` produced exactly that for one
    commit: the old alias key and its new target became the same string.
    """
    for alias, target in ALIASES.items():
        if alias == target:
            raise SystemExit(f"ALIASES: `{alias}` points at itself - drop the row or fix the target.")


def command_names() -> list[str]:
    if not SKILLS_DIR.exists():
        return []
    return sorted(
        p.parent.name
        for p in SKILLS_DIR.glob("*/SKILL.md")
        if p.is_file() and user_invocable(p)
    )


# Where the routers send agents. Running install from a working checkout used to point
# every router at that checkout - so a user who happened to have the repo cloned had
# their routers silently repointed at it, and `/loop-engine` in an unrelated product
# started reading `<checkout>/AGENTS.md`. The installed runtime is the default target
# whenever it exists; `--from-here` is how a contributor aims at their checkout, and the
# summary always prints which one was used so it can never move without saying so.
def router_app_root(from_here: bool = False) -> Path:
    if from_here:
        return ROOT
    try:
        from loop_home import app_path

        installed = app_path()
    except Exception as _degraded_exc:  # noqa: BLE001 - no loop home yet; this checkout is the runtime
        _degraded_note("install_skills.router_app_root", _degraded_exc)
        return ROOT
    if installed.resolve() == ROOT.resolve():
        return ROOT
    if (installed / "AGENTS.md").is_file():
        return installed
    return ROOT


APP_ROOT = ROOT


def set_app_root(path: Path) -> None:
    global APP_ROOT
    APP_ROOT = path


# `skill_meta` owns the frontmatter predicate; six modules had their own copy of it
# and the copy decides what the command catalog contains.
from skill_meta import field as _fm_field  # noqa: E402
from skill_meta import is_user_invocable as user_invocable  # noqa: E402,F401


def command_description(name: str) -> str:
    """The skill's own frontmatter description, cleaned for YAML.

    This is the routing signal: the description is what a host matches a request
    against, so the router must carry the skill's, not a paraphrase of it."""
    value = _fm_field(SKILLS_DIR / name / "SKILL.md", "description")
    if not value:
        return f"Loop Engineering command /{name}"
    return re.sub(r'[`*"]', "", value).strip()


def short_description(name: str, target: str) -> str:
    """A library router's one-line description: enough to recognise, cheap to list."""
    words = command_description(target).split()
    head = " ".join(words[:10]).rstrip(".,;:")
    return f"Loop library skill /{name}: {head}" + ("..." if len(words) > 10 else ".")


def render_router(name: str, target: str | None = None, mode: str = "core") -> str:
    """Router for command `name`. When `target` differs, `name` is an alias that
    executes the `target` command's files.

    `mode` applies to library-tier skills only: `hidden` adds the host flag that keeps
    the description out of context, `short` writes a one-line description. A core skill
    always carries its full description - and no stock "invoke when the user types"
    suffix, which added eleven words to every listing and told a host nothing the
    command name did not.
    """
    target = target or name
    library = mode in ("hidden", "short") and not is_core(target)
    if library:
        desc = short_description(name, target)
    else:
        desc = command_description(target)
        if target != name:
            desc += f" Alias for /{target}."
    hidden = "disable-model-invocation: true\n" if library and mode == "hidden" else ""
    app = APP_ROOT.as_posix()
    # One hop. This used to name `commands/<target>.md` and then the skill - two
    # documents describing one capability, which drifted: `commands/plan-loop.md`
    # carried two steps numbered `9a` and two read entries numbered `9.` because the
    # lists were edited independently. The command layer is gone; the skill is it.
    return (
        "---\n"
        # opencode documents that a skill's `name` must match its folder, and the
        # folder carries DIR_PREFIX. Claude Code already addresses these by folder
        # name, so matching is right everywhere and wrong nowhere.
        f"name: {DIR_PREFIX}{name}\n"
        f'description: "{desc}"\n'
        f"{hidden}"
        "---\n"
        f"<!-- {MARKER} name={name} -->\n\n"
        f"Loop Engineering OS - execute the `/{target}` command from the installed app.\n\n"
        f"**App root:** `{app}`\n"
        "(If that path is missing, run `loop home` - the app lives at `<home>/app`.)\n\n"
        "Read and execute these files from the app root, in order:\n\n"
        f"1. `{app}/AGENTS.md` (non-negotiable rules)\n"
        f"2. `{app}/skills/{target}/SKILL.md`\n"
        "\nRun the command against the **active product workspace**: the folder "
        "you run in. Do not ask the user to paste "
        "boot prompts.\n"
    )


def _project_root(raw: str | None) -> Path:
    """Normalize a workspace/data-dir path to the product root."""
    base = Path(raw).expanduser().resolve() if raw else Path.cwd()
    if base.name == ".loop-engineer":
        return base.parent
    if base.name == "data" and base.parent.name == ".loop-engineer":
        # global data home has no product root; caller should use --user
        return Path.cwd()
    return base


def host_selection(hosts: list[str] | None, detected_only: bool, project_root: Path, user_scope: bool) -> list[str]:
    names = hosts if hosts else list(HOSTS)
    names = [h for h in names if h in HOSTS]
    if not detected_only:
        return names
    picked = [UNIVERSAL]
    for h in names:
        if h == UNIVERSAL:
            continue
        if _detect_dir(h, "user" if user_scope else "project", project_root).exists():
            picked.append(h)
    # dedupe, keep order
    seen: set[str] = set()
    return [h for h in picked if h in names and not (h in seen or seen.add(h))]


def _resolve(raw: str, project_root: Path) -> Path:
    if raw.startswith("~"):
        return Path(raw).expanduser().resolve()
    return (project_root / raw).resolve()


def _dest_for(host: str, scope: str, project_root: Path) -> Path:
    return _resolve(HOSTS[host][scope], project_root)


def _detect_dir(host: str, scope: str, project_root: Path) -> Path:
    """The dir whose presence says the agent is installed.

    Usually the parent of its skills dir. Codex keeps its config in `~/.codex` but
    its skills in the shared `~/.agents/skills`, whose parent says nothing about
    Codex, so its registry row names a `config_dir`.
    """
    config = ADAPTERS.get(host, {}).get("config_dir")
    if scope == "user" and isinstance(config, str) and config:
        return _resolve(config, project_root)
    return _dest_for(host, scope, project_root).parent


def install_hosts(hosts: list[str], scope: str) -> list[str]:
    """Drop the `universal` row itself at user scope.

    It is no agent: `~/.agents/skills` is written when an agent lives there (Codex)
    and is then shared by every agent that also reads it (`destinations`). Writing
    it otherwise lists every command twice in the agents that read both it and a
    global dir of their own. At project scope the paths already collapse in
    `iter_destinations`, so nothing changes there; `--host universal` still
    installs it when asked for explicitly.
    """
    if scope != "user" or UNIVERSAL not in hosts or hosts == [UNIVERSAL]:
        return hosts
    return [h for h in hosts if h != UNIVERSAL]


def _reads_universal(host: str) -> bool:
    """True for an agent that scans the universal skills dirs beside any of its own.

    The registry marks those agents with the universal project path: they read
    `.agents/skills` in the repo and `~/.agents/skills` at home. Today that is Codex.
    """
    if host == UNIVERSAL or UNIVERSAL not in HOSTS or host not in HOSTS:
        return False
    return HOSTS[host]["project"] == HOSTS[UNIVERSAL]["project"]


def universal_readers() -> list[str]:
    return [h for h in HOSTS if _reads_universal(h)]


def destinations(hosts: list[str], scope: str, project_root: Path) -> dict[str, Path]:
    """Map each host to the dir its routers are written to.

    That is the host's own registry dir, except at user scope once the universal
    dir is live: a selected agent keeps its routers there (Codex, whose own
    `~/.codex/skills` is deprecated), or an earlier install left Loop's manifest
    there. Every agent that also reads it then shares that one copy instead of
    getting a second in its own dir, which an agent scanning both would list twice.
    """
    dests = {h: _dest_for(h, scope, project_root) for h in hosts}
    if scope != "user" or UNIVERSAL not in HOSTS:
        return dests
    shared = _dest_for(UNIVERSAL, scope, project_root)
    live = any(dest == shared for host, dest in dests.items() if host != UNIVERSAL)
    if not live and read_manifest(shared).get("generator") != GENERATOR:
        return dests
    for host in dests:
        if _reads_universal(host):
            dests[host] = shared
    return dests


def _mode_for(dest: Path, members: list[str], scope: str, project_root: Path) -> str:
    """The library mode for one destination.

    The shared user dir serves every reader whether or not this run selected it, so
    its mode covers them all: reinstalling one index-mode reader must not prune the
    library routers a Codex user types as `$name`.
    """
    if scope == "user" and UNIVERSAL in HOSTS and dest == _dest_for(UNIVERSAL, scope, project_root):
        return combined_mode(list(dict.fromkeys([*universal_readers(), *members])))
    return combined_mode(members)


def iter_destinations(hosts: list[str], scope: str, project_root: Path):
    """Yield (host, dest_dir) for each host, de-duplicated by resolved path."""
    seen: set[Path] = set()
    for host in hosts:
        dest = _dest_for(host, scope, project_root)
        if dest in seen:
            continue
        seen.add(dest)
        yield host, dest


def read_manifest(dest: Path) -> dict:
    path = dest / MANIFEST_NAME
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def write_manifest(dest: Path, installed_dirs: list[str]) -> None:
    payload = {
        "generator": GENERATOR,
        "version": 3,
        "kind": "router",
        "app_root": APP_ROOT.as_posix(),
        "installed": sorted(installed_dirs),
    }
    (dest / MANIFEST_NAME).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _remove(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path, ignore_errors=True)


def _replace_with_retry(src: Path, dst: Path, attempts: int = 5) -> bool:
    """`os.replace`, tolerant of a destination another process is holding.

    On Windows the swap is `MoveFileEx(MOVEFILE_REPLACE_EXISTING)`, which returns
    ERROR_ACCESS_DENIED (WinError 5) when either file is open without share-delete -
    a real-time virus scanner reading the file we just wrote is enough, and an install
    writes 1,890 of them. The condition clears in milliseconds, so retry briefly.
    """
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return True
        except PermissionError:
            if attempt == attempts - 1:
                return False
            # A read-only destination denies the swap permanently, not transiently.
            try:
                if dst.exists():
                    os.chmod(dst, dst.stat().st_mode | stat.S_IWRITE | stat.S_IREAD)
            except OSError:
                pass
            time.sleep(0.05 * (attempt + 1))
        except OSError:
            return False
    return False


def _write_router(dst: Path, body: str) -> None:
    """Refresh one router without its `SKILL.md` ever going missing.

    This used to `rmtree` the directory and recreate it, so across an install every one
    of ~1,890 routers had a window with no `SKILL.md` on disk. A coding agent holds those
    skills registered and reads the file lazily, when one is invoked - land in that
    window and the agent reports `skills/loop-<name>/SKILL.md: failed to read file`, for
    a router that is perfectly fine a second later.

    Three things keep that from being traded for a worse failure:

    * **Unchanged routers are left alone.** A `loop update` that changes no command
      rewrites nothing, which is the common case and removes the risk entirely.
    * The swap retries, because Windows denies it while any process holds either file.
    * If it still cannot swap, the file is overwritten in place. That is not atomic,
      but it never leaves the router missing and never aborts the install - which is
      what a raised `PermissionError` did, halfway through the third harness.
    """
    if dst.exists() and not dst.is_dir():
        _remove(dst)
    dst.mkdir(parents=True, exist_ok=True)
    target = dst / "SKILL.md"

    try:
        unchanged = target.read_text(encoding="utf-8") == body
    except OSError:
        unchanged = False
    if unchanged:
        _clear_extras(dst)
        return

    tmp = dst / "SKILL.md.tmp"
    tmp.write_text(body, encoding="utf-8")
    if not _replace_with_retry(tmp, target):
        try:
            os.chmod(target, target.stat().st_mode | stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
        try:
            target.write_text(body, encoding="utf-8")
        finally:
            tmp.unlink(missing_ok=True)
    _clear_extras(dst)


def _clear_extras(dst: Path) -> None:
    """Drop anything beside `SKILL.md` - stale files from older installs, and any
    `SKILL.md.tmp` left behind by an install that was interrupted mid-swap."""
    for entry in dst.iterdir():
        if entry.name != "SKILL.md":
            _remove(entry)


def _is_bootstrap(skill_dir: Path) -> bool:
    """`loop team-init` writes a `loop-engineer` bootstrap skill that carries the
    same generated marker but is not a router - it is a committed team artifact
    describing how to install Loop. It must survive install and uninstall."""
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return False
    try:
        return "kind=bootstrap" in skill_md.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False


def _owned_by_loop(skill_dir: Path) -> bool:
    """A dir is ours if its SKILL.md carries the generated marker."""
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return False
    try:
        return MARKER in skill_md.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False


def install_dest(dest: Path, names: list[str], *, dry_run: bool, mode: str = "core") -> tuple[int, int, int]:
    """Write routers into one destination. Returns (written, skipped, pruned)."""
    manifest = read_manifest(dest)
    owned = set(manifest.get("installed", [])) if manifest.get("generator") == GENERATOR else set()

    if not dry_run:
        dest.mkdir(parents=True, exist_ok=True)

    # dir name -> (skill name, target command). Aliases point at their target.
    # `index` hosts get core routers only; the prune below then removes library routers
    # an earlier install left there.
    selected = [n for n in names if mode != "index" or is_core(n)]
    want: dict[str, tuple[str, str]] = {f"{DIR_PREFIX}{n}": (n, n) for n in selected}
    for alias, target in ALIASES.items():
        if target in selected:
            want[f"{DIR_PREFIX}{alias}"] = (alias, target)
    want_dirs = want
    written = 0
    skipped = 0
    for dir_name, (name, target) in want_dirs.items():
        dst = dest / dir_name
        if dst.exists() and dir_name not in owned and not _owned_by_loop(dst):
            skipped += 1
            continue
        if not dry_run:
            _write_router(dst, render_router(name, target, mode))
        written += 1

    # Prune routers we own that no longer map to a command (renamed/removed), and
    # bare-name dirs from older prefix-less installs (v1/v2) that carry our marker.
    pruned = 0
    if dest.exists():
        for entry in list(dest.iterdir()):
            if not entry.is_dir() or entry.name in want_dirs:
                continue
            stale = (entry.name in owned or _owned_by_loop(entry)) and not _is_bootstrap(entry)
            if stale:
                if not dry_run:
                    _remove(entry)
                pruned += 1

    if not dry_run:
        write_manifest(dest, list(want_dirs))
    return written, skipped, pruned


def prune_legacy_commands(host: str, scope: str, project_root: Path, *, dry_run: bool) -> tuple[Path | None, int]:
    """Delete this host's marker-carrying wrappers from the deprecated generator."""
    cfg = LEGACY_COMMAND_DIRS.get(host)
    if cfg is None:
        return None, 0
    dest = _resolve(cfg[scope], project_root)
    if not dest.is_dir():
        return None, 0
    removed = 0
    for path in sorted(dest.glob("*.md")):
        try:
            body = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if MARKER not in body:
            continue  # never touch hand-written commands
        if not dry_run:
            path.unlink()
        removed += 1
    return dest, removed


def prune_legacy_skills(host: str, scope: str, project_root: Path, *, dry_run: bool) -> tuple[Path | None, int]:
    """Remove Loop's routers from a skills dir this host deprecated but still reads.

    Only dirs Loop created go: the manifest's list and marker-carrying SKILL.md
    files. Anything else there - Codex's own `.system` skills, hand-made ones - stays.
    """
    cfg = LEGACY_SKILL_DIRS.get(host)
    if cfg is None:
        return None, 0
    dest = _resolve(cfg[scope], project_root)
    if not dest.is_dir() or dest == _dest_for(host, scope, project_root):
        return None, 0
    return dest, uninstall_dest(dest, dry_run=dry_run)


def uninstall_dest(dest: Path, *, dry_run: bool) -> int:
    manifest = read_manifest(dest)
    owned = set(manifest.get("installed", [])) if manifest.get("generator") == GENERATOR else set()
    removed = 0
    if dest.exists():
        for entry in list(dest.iterdir()):
            if entry.is_dir() and (entry.name in owned or _owned_by_loop(entry)) and not _is_bootstrap(entry):
                if not dry_run:
                    _remove(entry)
                removed += 1
        if not dry_run:
            _remove(dest / MANIFEST_NAME)
    return removed


def prune_retired(*, dry_run: bool) -> tuple[int, int]:
    """Remove what Loop left in the user dirs of agents it no longer supports.

    Returns (files removed, dirs they were in). Only Loop's routers and marked slash
    commands go; the agent's own and hand-made skills stay.
    """
    total = places = 0
    dirs = [(name, raw, "router") for name, raw in RETIRED_SKILL_DIRS.items()]
    dirs += [(name, raw, "slash command") for name, raw in RETIRED_COMMAND_DIRS.items()]
    for name, raw, kind in dirs:
        dest = _resolve(raw, Path.home())
        if not dest.is_dir():
            continue
        if kind == "router":
            n = uninstall_dest(dest, dry_run=dry_run)
        else:
            n = uninstall_commands(dest, dry_run=dry_run)
        if n:
            total += n
            places += 1
            print(f"  [{name}] removed {n} {kind}(s) -> {dest}  (Loop no longer supports {name})")
    return total, places


def cmd_install(
    hosts: list[str],
    scope: str,
    project_root: Path,
    *,
    dry_run: bool,
    keep_legacy: bool = False,
    from_here: bool = False,
    retired: bool = False,
) -> int:
    set_app_root(router_app_root(from_here))
    from loop_home import is_plugin_copy

    if is_plugin_copy(APP_ROOT):
        # A plugin host replaces this copy on every update; routers pointing here would break. The plugin
        # already gives that host every skill, so there is nothing to install.
        print(f"Routers not installed: {APP_ROOT} is a plugin copy, and the plugin already provides the skills.")
        return 0
    print(f"Routers will point at: {APP_ROOT}")
    _check_aliases()
    names = command_names()
    if not names:
        print(f"No user-invocable skills found in {SKILLS_DIR}", file=sys.stderr)
        return 1
    selected = install_hosts(hosts, scope)
    total_w = total_s = total_p = dests = 0
    dest_of = destinations(selected, scope, project_root)
    groups: dict[Path, list[str]] = {}
    for host in selected:
        groups.setdefault(dest_of[host], []).append(host)
    for dest, members in groups.items():
        mode = _mode_for(dest, members, scope, project_root)
        w, s, p = install_dest(dest, names, dry_run=dry_run, mode=mode)
        dests += 1
        total_w += w
        total_s += s
        total_p += p
        flag = " (skipped some pre-existing)" if s else ""
        print(f"  [{', '.join(members)}] {w} router(s) -> {dest} (library skills: {mode}){flag}")

    # Any other skills dir of a selected agent would hold a second copy: the
    # universal dir at user scope while no agent lives there, or an agent's own dir
    # once it shares the universal one. Sweep Loop's routers out; hand-made skills stay.
    for host in hosts:
        own = _dest_for(host, scope, project_root)
        if own in groups:
            continue
        n = uninstall_dest(own, dry_run=dry_run)
        total_p += n
        if n:
            why = f"served from {dest_of[host]}" if host in dest_of else "covered by each agent's own dir"
            print(f"  [{host}] removed {n} duplicate router(s) -> {own}  ({why})")

    for host in hosts:
        legacy_dest, n = prune_legacy_skills(host, scope, project_root, dry_run=dry_run)
        total_p += n
        if n:
            print(f"  [{host}] removed {n} router(s) from the deprecated {legacy_dest}  (it would list each command twice)")

    for host in selected:
        cfg = SLASH_COMMAND_HOSTS.get(host)
        if not cfg:
            continue
        cmd_dest = _resolve(cfg[scope], project_root)
        w, n = install_commands(cmd_dest, names, dry_run=dry_run, mode=library_mode(host))
        total_w += w
        total_p += n
        print(f"  [{host}] {w} slash command(s) -> {cmd_dest}")

    for host in selected:
        cfg = PERMISSION_HOSTS.get(host)
        if not cfg:
            continue
        path, added, note = ensure_permissions(_resolve(cfg[scope], project_root), dry_run=dry_run)
        if added:
            print(f"  [{host}] granted read access to the app in {path}: {', '.join(added)}")
        elif note not in ("", "already granted"):
            print(f"  [{host}] {path}: {note} - add this yourself:")
            print('           "permission": {"external_directory": {"*": "ask", "~/.loop-engineer/**": "allow"}}')

    if not keep_legacy:
        for host in hosts:
            legacy_dest, n = prune_legacy_commands(host, scope, project_root, dry_run=dry_run)
            total_p += n
            if n:
                print(f"  [{host}] removed {n} legacy command wrapper(s) -> {legacy_dest}  (superseded by routers)")

    if retired and scope == "user":
        total_p += prune_retired(dry_run=dry_run)[0]

    verb = "Would install" if dry_run else "Installed"
    print(f"{verb} routers to {dests} location(s); {total_w} written, {total_p} pruned, {total_s} skipped.")
    print(f"Routers point at {APP_ROOT}; skill body edits need no reinstall, "
          "description edits need `loop update` (or setup).")
    if dry_run:
        print("Dry run only - re-run without --dry-run to apply.")
    return 0


def cmd_uninstall(hosts: list[str], scope: str, project_root: Path, *, dry_run: bool, retired: bool = False) -> int:
    total = dests = 0
    shared = _dest_for(UNIVERSAL, scope, project_root) if scope == "user" and UNIVERSAL in HOSTS else None
    targets = list(iter_destinations(hosts, scope, project_root))
    readers = [h for h in hosts if _reads_universal(h)]
    if shared is not None and readers and all(dest != shared for _, dest in targets):
        targets.append((readers[0], shared))
    for host, dest in targets:
        still = [h for h in universal_readers() if h not in hosts] if dest == shared else []
        if still:
            # One copy serves every reader: removing it for one agent would leave
            # the others with no routers at all.
            if read_manifest(dest).get("generator") == GENERATOR:
                print(f"  [{host}] kept {dest}: it also serves {', '.join(still)}. "
                      "Run `loop skills uninstall` without --host to remove it for every agent.")
            continue
        n = uninstall_dest(dest, dry_run=dry_run)
        if n:
            dests += 1
            total += n
            print(f"  [{host}] removed {n} -> {dest}")
    for host in hosts:
        cfg = SLASH_COMMAND_HOSTS.get(host)
        if not cfg:
            continue
        cmd_dest = _resolve(cfg[scope], project_root)
        n = uninstall_commands(cmd_dest, dry_run=dry_run)
        if n:
            dests += 1
            total += n
            print(f"  [{host}] removed {n} slash command(s) -> {cmd_dest}")
    for host in hosts:
        legacy_dest, n = prune_legacy_commands(host, scope, project_root, dry_run=dry_run)
        if n:
            dests += 1
            total += n
            print(f"  [{host}] removed {n} legacy command wrapper(s) -> {legacy_dest}")
    for host in hosts:
        legacy_dest, n = prune_legacy_skills(host, scope, project_root, dry_run=dry_run)
        if n:
            dests += 1
            total += n
            print(f"  [{host}] removed {n} router(s) from the deprecated {legacy_dest}")
    if retired and scope == "user":
        n, places = prune_retired(dry_run=dry_run)
        total += n
        dests += places
    verb = "Would remove" if dry_run else "Removed"
    print(f"{verb} {total} router(s) from {dests} location(s).")
    return 0


def cmd_list(hosts: list[str], scope: str, project_root: Path) -> int:
    found = False
    groups: dict[Path, list[str]] = {}
    for host, dest in destinations(hosts, scope, project_root).items():
        groups.setdefault(dest, []).append(host)
    # Copies outside the live destinations are the doubles `install` removes: an
    # agent's own dir once it shares the universal one, or a deprecated dir.
    stale: dict[Path, list[str]] = {}
    for host in hosts:
        own = _dest_for(host, scope, project_root)
        legacy = LEGACY_SKILL_DIRS.get(host)
        for path in (own, _resolve(legacy[scope], project_root) if legacy else None):
            if path is not None and path not in groups:
                stale.setdefault(path, []).append(host)
    for dest, members in [*groups.items(), *stale.items()]:
        manifest = read_manifest(dest)
        if manifest.get("generator") != GENERATOR:
            continue
        found = True
        installed = manifest.get("installed", [])
        note = "  - stale: `loop skills install` removes it" if dest in stale else ""
        print(f"[{', '.join(members)}] {dest}  ({len(installed)} routers, app: {manifest.get('app_root', '?')}){note}")
    if not found:
        print("No Loop-installed routers found for the selected hosts/scope.")
    return 0


REMOVED_FILE = "routers_removed.json"


def _removed_path() -> Path:
    from loop_home import data_home

    return data_home() / REMOVED_FILE


def removed_hosts() -> set[str]:
    """Agents whose user-scope routers the person removed with `loop skills uninstall`.

    An install that names no agent (auto-update, `loop update`, an upgrade, `loop setup`) leaves these out, so a
    removal sticks - for example when the Loop plugin gives that agent the skills instead. Naming the agent again
    (`loop skills install --host <agent>`) adds its routers back and forgets the removal.
    """
    try:
        data = json.loads(_removed_path().read_text(encoding="utf-8"))
        return {h for h in data.get("hosts", []) if h in HOSTS}
    except (OSError, ValueError, AttributeError):
        return set()


def _write_removed(hosts: set[str]) -> None:
    path = _removed_path()
    try:
        if hosts:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"hosts": sorted(hosts)}, indent=2) + "\n", encoding="utf-8")
        elif path.exists():
            path.unlink()
    except OSError as exc:
        _degraded_note("install_skills.routers_removed", exc)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--workspace", default=None, help="Project root for project scope (default: cwd).")
    parser.add_argument("--user", action="store_true", help="Install to each agent's global skills dir (default when neither --user nor --project).")
    parser.add_argument("--project", action="store_true", help="Install to per-repo skills dirs under the workspace.")
    parser.add_argument("--host", action="append", dest="hosts", choices=list(HOSTS), help="Limit to one agent (repeatable). Default: all.")
    parser.add_argument("--detected-only", action="store_true", help="Only agents whose config dir already exists (plus universal).")
    parser.add_argument("--uninstall", action="store_true", help="Remove Loop-installed routers.")
    parser.add_argument("--list", action="store_true", help="Show what Loop installed.")
    parser.add_argument("--dry-run", action="store_true", help="Show what would change; write nothing.")
    parser.add_argument(
        "--from-here",
        action="store_true",
        help="Point routers at this checkout instead of the installed runtime.",
    )
    parser.add_argument("--keep-legacy-commands", action="store_true", help="Keep pre-router command wrappers left by Loop <= v2 instead of pruning them.")
    args = parser.parse_args()

    scope = "project" if args.project else "user"
    project_root = _project_root(args.workspace)
    hosts = host_selection(args.hosts, args.detected_only, project_root, scope == "user")

    if args.list:
        return cmd_list(hosts, scope, project_root)
    if args.uninstall:
        code = cmd_uninstall(hosts, scope, project_root, dry_run=args.dry_run, retired=not args.hosts)
        if scope == "user" and not args.dry_run:
            _write_removed(removed_hosts() | set(hosts))
        return code
    removed = removed_hosts() if scope == "user" and not args.hosts else set()
    skipped = [h for h in hosts if h in removed]
    if skipped:
        hosts = [h for h in hosts if h not in removed]
        print(f"Skipped {', '.join(skipped)}: routers removed with `loop skills uninstall`. "
              f"Add them back with `loop skills install --host {skipped[0]}`.")
    code = cmd_install(
        hosts, scope, project_root, dry_run=args.dry_run, keep_legacy=args.keep_legacy_commands,
        from_here=args.from_here, retired=not args.hosts,
    )
    if code == 0 and scope == "user" and args.hosts and not args.dry_run:
        _write_removed(removed_hosts() - set(hosts))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
