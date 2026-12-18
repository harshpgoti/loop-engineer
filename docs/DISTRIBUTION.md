# Distributing Loop Engineer to coding agents

**Design goal:** whether the user works globally or inside a project, every coding
agent can invoke Loop's skills **from the single installed app** - one runtime,
updated in one place, never copied.

The public interface is the slash-command/natural-language skill pack. The installed
`bin/loop` executable is an internal deterministic runtime bridge used by those skills,
installers, diagnostics, and compatibility paths; it is not a second end-user product.
See `docs/INTERNAL_RUNTIME.md`.

Loop's canonical skills are not self-contained documents: they read `AGENTS.md`
and `templates/`, and run `scripts/` from the app root. Copying them into a
user's project would break those references and create per-project drift. So
Loop distributes **thin routers, never content** — one SKILL.md per command,
written into every coding agent's skills dir, each pointing back at the single
installed app. The old per-tool command-wrapper spray is opt-in legacy.

## 1. Router skills in every agent's skills dir

Loop generates one ~15-line **router skill per command**. Frontmatter carries the
command's clean `name:` and the skill's own description (at most 25 words, with no
stock "invoke when the user types" suffix); the body points the agent at the
installed app (`AGENTS.md` → `skills/<name>/SKILL.md` → `skills/<name>/SKILL.md`) and
at the active workspace. The directory is prefixed `loop-<command>` for
collision-safety; `name:` stays clean so `/plan-loop` still resolves.

**Installed into every agent at once — not just the one you picked.** Switching
agents mid-task must need no setup, so `loop skills install` writes routers to
the universal `.agents/skills` **and** each agent's own global skills dir, so that
each agent sees every command exactly once.
- **Codex** moved its user skills to `~/.agents/skills`. It still reads the
  deprecated `~/.codex/skills`, and both copies of a same-named skill appear in
  its picker. The install therefore writes Codex's routers to `~/.agents/skills`
  and prunes Loop's routers (only those) from `~/.codex/skills`.
- **Agents that also scan `~/.agents/skills`** share that one copy at user scope,
  and Loop's routers are swept out of their own dirs. These are the registry rows
  whose project path is `.agents/skills`; today that is Codex alone. The shared
  copy uses the library mode every one of them can read.
- **Uninstall** keeps the shared dir if a `--host` subset would strand the others.

Adding a new agent is one declarative file in `harnesses/`; the installer derives
its destinations from that registry instead of maintaining parallel host tables.

The canonical commands and skills remain only in the globally installed app at
`~/.loop-engineer/app/`. Harness adapters contain discovery paths, invocation
syntax, trust, hooks, and permissions—not copies of Loop behavior. Project-scope
installation is optional for team bootstrap or harnesses that explicitly require
trusted project-local integration.

| Agent | Global (`--user`) | Project (`--project`) |
|---|---|---|
| universal | `~/.agents/skills` | `.agents/skills` |
| Claude Code | `~/.claude/skills` | `.claude/skills` |
| Codex | `~/.agents/skills` (the deprecated `~/.codex/skills` is pruned) | `.agents/skills` |
| Cursor | `~/.cursor/skills` | `.cursor/skills` |
| ZCode | `~/.zcode/skills` | `.zcode/skills` |
| (this repo does not name or recommend external agents) | `~/.<adapter>/skills`, or the shared `~/.agents/skills` | `.agents/skills` |

**A second namespace for slash commands may exist on some adapters**, so the install
step writes the command file as well:

| Adapter family | Command namespace | Why |
|---|---|---|
| OpenCode | `~/.config/opencode/command/<name>.md` | Skills there are model-invoked only |
| Cline | `~/Documents/Cline/Workflows/<name>.md` | Cline answers skills at `/loop-<name>`; `/<name>.md` is a workflow |
| ZCode | `~/.zcode/commands/<name>.md` | `.zcode/commands/<name>.md` |

Cline reads `.claude/skills` as well as
its own dirs, so a project carrying Claude Code routers is covered twice - see `CLINE.md`.

Because routers are pointers, **editing canonical commands/skills never requires
a reinstall** — only adding or renaming a command does, and `loop setup` /
`loop update` regenerate automatically (skip with `--skip-native-commands`).

```bash
loop skills install              # global: every agent's skills dir (default)
loop skills install --project    # project scope, under the current repo
loop skills install --detected-only   # only agents already present (+ universal)
loop skills install --host codex --host cursor   # limit to specific agents
loop skills installed            # show what Loop installed, per agent
loop skills uninstall            # remove only Loop-owned routers, everywhere
loop skills uninstall --host claude   # one agent; updates leave it out from then on
```

A removal sticks: updates, upgrades and `loop setup` reinstall routers only for
agents you have not removed them from (recorded in
`~/.loop-engineer/data/routers_removed.json`). `loop skills install --host <agent>`
adds them back.

Loop no longer supports Factory, Gemini, Hermes, Kimi, Kiro, Pi or Slate. An install
or uninstall that names no agent (so every update) removes the routers an earlier
version left in their folders, and Pi's Loop prompts; their own skills stay.

Ownership is tracked per destination in `.loop-engineer-manifest.json` plus a
`loop-engineer:generated` marker inside each router — install, update, and
uninstall never touch a directory Loop didn't create, and re-installs clean up
older full-copy installs automatically.

**Skills vs. slash commands.** In the open standard a tool loads a skill when the
conversation matches its `description`, and many tools have no `/`-autocomplete
for skills. The routers name their command triggers, so typing `/plan-loop` (or
describing the task) routes to the right command in the app. In Claude Code,
skills and slash commands are unified — a router in `~/.claude/skills/` is
directly invokable as `/plan-loop` *and* auto-activates by description, so no
plugin is needed. A plugin is offered as well, for hosts where it is the simpler
install - see [Plugins](#plugins-claude-code-codex-cursor-and-grok-build).

## Core and library skills

`manifests/skill_triggers.json` puts each skill in one of two tiers. **Core** routers carry
their full description everywhere. **Library** skills are never removed; how their routers
are installed is declared per harness as `library_mode` in `harnesses/<name>.json`:

| Mode | Harnesses | What is installed |
|---|---|---|
| `hidden` | Claude Code | Every router; library ones carry `disable-model-invocation: true`, which keeps the description out of context while `/name` still works (verified against the Claude Code docs) |
| `short` | Codex, Cursor, Cline, Grok, OpenCode, ZCode | Every router; library ones carry a one-line description |
| `index` | universal, when installed on its own | Core routers only; library skills are reached through the session manifest and `loop skills find` |

A plugin host lists each `SKILL.md` as it is, with no router between. So every library
skill carries `disable-model-invocation: true` itself: in Claude Code its description costs
no context, `/name` still works (unless the skill is `user-invocable: false`), and the
agent reaches it by path from the manifest or `loop skills find`. `loop skills check`
fails when a skill's flag and tier disagree. Chat and Projects have no `loop`, so there a
library skill loads only when you name it.

A directory shared by several harnesses gets the mode all of them can read. Slash-command
namespaces (OpenCode, Cline, ZCode) always receive every command. A mode is only marked
`hidden` for a harness whose flag has been checked against its documentation.

## Hooks

`loop hooks install` wires three hooks where the wire format is verified - Claude Code
(`.claude/settings.json`) and Cursor (`.cursor/hooks.json`): protect existing tests during a
build task, keep a build turn from ending on unverified source changes, and trace tool
calls. Other harnesses are reported as "runtime gates only": `loop verify done`, the build
router and closeout enforce the same rules without a hook.

## Auto-update at session-start

`loop session-start` runs in every agent at every session, so it is where Loop
keeps the app current's "no version drift, no manual upgrades" property,
but Loop has one app to update instead of one clone per tool. The check is
silent, throttled to once per hour, and failure-safe (any error skips and retries
next hour). Modes (`LOOP_AUTO_UPDATE` env → `~/.loop-engineer/data/auto_update.txt`
→ default `pull`):

- `pull` — fast-forward the app when its checkout is clean; refresh routers if
  commands changed. If the checkout is dirty or can't fast-forward, it leaves a
  one-line notice in the session manifest instead of touching anything.
- `check` — only notice available updates; never modify files.
- `off` — never touch the app.

## Team mode

`loop team-init [required|optional]` commits a **path-free bootstrap** into the
product repo — a `loop-engineer` bootstrap skill (in each project skills dir) plus
a marker-guarded "Loop Engineering OS" section in `CLAUDE.md`. A teammate clones
the repo, opens any agent, and is walked through installing Loop on first session;
`required` blocks AI-assisted product work until it's installed, `optional`
nudges. No vendored tool files, no version drift — the committed artifact is an
instruction, not the runtime. Add `--commit` to stage and commit in one step.

## Plugins: Claude Code, Codex, Cursor and Grok Build

The repository is also one plugin, `loop-engineer`, for hosts with a plugin
manager. A plugin needs no install script: the host copies the whole repository,
loads every skill from `skills/`, and runs one session-start hook.

| Host | Manifest | Marketplace | Install |
|---|---|---|---|
| Claude Code | `.claude-plugin/plugin.json` | `.claude-plugin/marketplace.json` | `/plugin marketplace add harshpgoti/loop-engineer`, then `/plugin install loop-engineer@loop-engineer` |
| Codex | `.codex-plugin/plugin.json` | `.agents/plugins/marketplace.json` | `codex plugin marketplace add harshpgoti/loop-engineer`, then `codex plugin add loop-engineer@loop-engineer` (or Plugins in the app) |
| Cursor | `.cursor-plugin/plugin.json` | `.cursor-plugin/marketplace.json` | A team marketplace imported from the repository URL (Teams and Enterprise), or a clone in `~/.cursor/plugins/local/loop-engineer` |
| Grok Build | the Cursor manifest (desktop); Claude Code plugins (CLI) | either file above | Desktop: like Cursor. CLI: reads the marketplaces and plugins added in Claude Code, with no step of its own |
| claude.ai account (chat, Projects, Cowork, and Claude Code everywhere you sign in) | `.claude-plugin/plugin.json` | `.claude-plugin/marketplace.json` | Customize > Plugins > Add > Add marketplace, enter `harshpgoti/loop-engineer`, turn on Sync automatically, then install `loop-engineer` |

**Account or command line.** A plugin installed with `claude plugin install` (or
from the desktop app's Code tab) lives only in `~/.claude` on that computer, and
the desktop app shows it as installed locally: Claude Code sessions there load
it, but chat, Projects and Cowork never see it. A plugin added from claude.ai
(Customize > Plugins) is saved to the account: chat, Projects and Cowork use it,
and Claude Code loads it as `loop-engineer@synced` wherever you sign in. Keep one
of the two. A synced plugin with the same name as a local one is not loaded.

What each surface runs from the plugin:

| Surface | Skills | Session-start hook | `loop` commands |
|---|---|---|---|
| Claude Code (terminal, desktop Code tab) | yes | yes | yes, on this computer's files |
| Cowork | yes | yes | in the folders you give the session, when it has Python 3.10 or newer (not yet tested) |
| Chat and Projects | yes | no (chat ignores hooks) | no: chat has no product workspace, so use the skills there for planning talk, and the Code tab or Cowork for work that writes files |

What the plugin carries besides the skills:

- `hooks/session_start.py`, started by `hooks/run-hook.cmd` (one file that both
  cmd.exe and sh run), tells the agent where the plugin's copy of Loop lives:
  skills name files relative to it, and `AGENTS.md` is read from it. Claude Code,
  Codex and the Grok CLI read `hooks/hooks.json`; Cursor and Grok Build read
  `hooks/hooks-cursor.json`. With no Python the hook prints nothing and the
  session goes on.
- `agents/<stage>.md`: one subagent per work-chain stage (implement, diagnose, test,
  review, security, deploy-prep), with its own tools and effort. The main thread only
  briefs them and keeps their result (`skills/loop-engine/chain.md`). A host that does not
  load plugin agents starts a general subagent with the same file as its brief.
- No `bin/` folder: claude.ai and Cowork refuse to install a plugin that has one.
  The hook names the full command instead (`loop` if it is on PATH, otherwise
  this copy's `scripts/loop_cli.py` run by the session's Python).
- Global data stays in `~/.loop-engineer/data`, as with the installer.

A plugin host replaces its copy on every update, so Loop never updates a copy
under `plugins/cache/` or `plugins/marketplaces/` itself (auto-update skips it)
and never points routers at it (`loop skills install` and `loop setup` skip the
router step there). Use either the plugin or the installer's routers in one
agent, not both, or each command is listed twice; `loop skills uninstall --host
claude` removes the routers from Claude Code only, and later updates do not put
them back.

**Releasing:** hosts keep users on a version until it changes. Bump `version` in
all three `plugin.json` files together (`scripts/test_plugin_manifests.py` checks
they match, and that claude.ai can still install the plugin: no `bin/`, valid
skill names, descriptions without `<tags>`), then push.

## 2. Removed: per-tool command wrappers

Loop <= v2 generated a thin `/command` wrapper file inside each tool's private
command directory (`~/.claude/commands/`, `~/.cursor/commands/`,
`~/.config/opencode/commands/`, `~/.codex/skills/`). Every supported tool reads
SKILL.md now, so v3 removed the generator along with `loop commands install` and
the `--legacy-commands` flags.

Where slash commands and skills share one namespace (Claude Code), a leftover
wrapper listed every command **twice**. So `loop skills install` prunes any
wrapper carrying the `loop-engineer:generated` marker - hand-written commands are
never touched. Keep them with `loop skills install --keep-legacy-commands`.

## What about MCP?

An MCP server exposing loop commands as prompts is elegant (one registration per
host) but prompt-as-slash-command support is uneven across hosts, and the skills
pack already covers discovery for >90% of tools. Revisit only if a target tool
supports MCP but not the SKILL.md standard.
