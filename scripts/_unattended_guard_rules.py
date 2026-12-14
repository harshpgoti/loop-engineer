#!/usr/bin/env python3
"""The unattended guard's rules: what `hook_unattended_guard.py` checks once a call needs checking.

The hook entry answers the common attended call (an edit, a read, an everyday shell
command) without loading this module; everything else lands here. Keeping the rules in
an imported module lets Python reuse their compiled bytecode instead of compiling the
whole guard on every tool call. See `hook_unattended_guard.py` for what the guard is for.

It reads the shell text, not the intent, so it fails closed: while unattended, a command
it cannot read with confidence, a command whose name is only known at run time, and a
crash of the hook itself are all refusals. With a person watching it refuses only a
force-push, a remote branch delete and a history rewrite, and reports bulk deletes and
bulk rewrites on stderr.

Unattended, writes stay in the run's own checkout: an edit, an output redirect, `tee`, the
files a command copies, moves, links, extracts, downloads or deletes (cp, mv, ln, install,
rsync, rm, touch, mkdir, chmod, `sed -i`, `dd of=`, `curl -o`, `wget -O`, `tar -C`,
`unzip -d`, PowerShell item cmdlets, `git worktree add`, `git clone`, ...), and git pointed
at another folder (`-C`, `--git-dir`, `--work-tree`, `GIT_DIR`, a `cd`) must land inside
it or in the OS temp folder (git: inside it only). A link may not point out of it. The
checkout is the run worktree the runner names in `LOOP_WORKSPACE`
(`<main>/.loop/runs/<job>/<slot>/wt`), else the repository around the session; the main
checkout (`LOOP_RUN_HOME`) never counts as temp, even when it lives there. A path it
cannot resolve is a refusal.
"""

from __future__ import annotations

import functools
import json
import os
import re
import sys
from pathlib import Path

# Appended, not put first: a file planted next to the rules never shadows a standard module.
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

import hook_io  # noqa: E402
import unattended  # noqa: E402
from hook_unattended_guard import EDIT_TOOLS, READ_TOOLS  # noqa: E402 - one list for the entry and the rules

SCRIPTS = Path(__file__).resolve().parent
MAX_DEPTH = 12

# ----------------------------------------------------------------------------- the leash

# CI entry points sit on the leash too: a pushed loop/auto/ branch that changed one would run code the agent chose
# in CI, with that CI's secrets (F11). `.github/actions/` holds the composite actions workflows `uses:`.
LEASH = re.compile(
    r"(?:^|/)plan/schedules\.json$"
    r"|(?:^|/)plan/feature_map\.md$"
    r"|(?:^|/)\.github/(?:workflows|actions)(?:/|$)"
    r"|(?:^|/)\.gitlab-ci\.ya?ml$|(?:^|/)\.circleci(?:/|$)|(?:^|/)azure-pipelines\.ya?ml$|(?:^|/)jenkinsfile$"
    r"|(?:^|/)\.buildkite(?:/|$)"
    r"|(?:^|/)\.claude/settings[^/]*\.json$"
    r"|(?:^|/)\.cursor/hooks\.json$"
    r"|(?:^|/)\.loop/(?:session\.json|automation_off|dev_config\.json|verification\.jsonl)$"
    r"|(?:^|/)\.loop/(?:runs|pending|factory|evidence|explore)(?:/|$)|(?:^|/)\.loop/(?:corrections|queue)\.jsonl$"
    r"|(?:^|/)\.git/(?:config|config\.worktree|worktrees/[^/]+/config\.worktree)$"
    r"|(?:^|/)\.git/hooks(?:/|$)"
    r"|(?:^|/)evals/skills/[^/]+/(?:allowed\.json$|runs(?:/|$))"
    r"|(?:^|/)\.gitconfig$|(?:^|/)\.config/git/config$"
    r"|(?:^|/)\.(?:husky|githooks)(?:/|$)|(?:^|/)\.?lefthook[^/]*\.ya?ml$|(?:^|/)\.pre-commit-config\.ya?ml$"
)
# Public: the runner refuses to deliver a branch whose diff touches one of these (one list for both).
LEASH_PATTERNS = LEASH
LEASH_DIRS = re.compile(r"^(?:\.loop-engineer/)?(?:\.loop|\.github|\.claude|\.cursor|plan|\.git|\.circleci|\.buildkite)/?$")
# Whole leash folders count only for commands that move or delete files: `rm -rf plan`, not `terraform plan`.
DIR_MUTATORS = {"rm", "rmdir", "mv", "cp", "ln", "install", "rsync", "tar", "unzip", "chmod", "chown", "chattr",
                "attrib", "find", "remove-item", "ri", "del", "erase", "rd", "move-item", "mi", "move", "copy-item",
                "cpi", "copy", "rename-item", "ren", "rni", "robocopy", "xcopy", "git", "hub", "shred", "truncate"}
LEASH_MARK = re.compile(r"\.loop|\.github|\.claude|\.cursor|plan|\.git|schedules|hooks|settings|session|automation_off"
                        r"|workflows|runs|pending|husky|lefthook|pre-commit|dev_config|verification|factory|corrections|queue"
                        r"|circleci|buildkite|gitlab-ci|azure-pipelines|jenkinsfile|evals|evidence|explore|feature_map")
LEASH_SAMPLES = [prefix + sample for prefix in ("", ".loop-engineer/") for sample in (
    ".loop", ".loop/session.json", ".loop/runs", ".loop/runs/x", ".loop/automation_off", ".loop/pending",
    ".loop/pending/x", ".github", ".github/workflows", ".github/workflows/x.yml", ".claude", ".claude/settings.json",
    ".claude/settings.local.json", ".cursor", ".cursor/hooks.json", "plan", "plan/schedules.json", ".git",
    ".git/config", ".git/hooks", ".git/hooks/x", ".loop/dev_config.json", ".loop/verification.jsonl",
    ".github/actions", ".github/actions/x/action.yml", ".gitlab-ci.yml", ".circleci", ".circleci/config.yml",
    "azure-pipelines.yml", "jenkinsfile", ".buildkite", ".buildkite/pipeline.yml",
    # the skill-eval gate's trust: a person's removal exceptions and the paid-run records (F4); a run that wrote one
    # by hand would approve its own contract change
    "evals/skills/x/allowed.json", "evals/skills/x/runs", "evals/skills/x/runs/x.json",
    # the factory's HOLD record and the corrections log: inline code in a run could otherwise lift a HOLD or
    # erase an escaped-bug record
    ".loop/factory", ".loop/factory/hold.json", ".loop/factory/released.json", ".loop/corrections.jsonl",
    # the intake queue: only `loop queue` writes it in a run, so a run cannot close or drop an item by hand
    ".loop/queue.jsonl",
    # review evidence and exploration (F2, F6): only `loop bundle` and `loop explore` write them in a run, so a run
    # cannot forge a bundle or a shot; and the feature map, a person's, which decides what needs a screenshot
    ".loop/evidence", ".loop/evidence/x", ".loop/explore", ".loop/explore/x", "plan/feature_map.md")]
LEASH_NAMES = {"session.json", "schedules.json", "hooks.json", "automation_off", "runs", "pending", "workflows",
               "dev_config.json", "verification.jsonl", ".gitlab-ci.yml", "azure-pipelines.yml", "jenkinsfile",
               "factory", "corrections.jsonl", "queue.jsonl", "allowed.json", "evidence", "explore", "feature_map.md"}
GUARD_CODE = ("hook_unattended_guard.py", "_unattended_guard_rules.py", "hook_io.py", "unattended.py",
              "safeguard_hook.py", "runtime_storage.py", "workspace_utils.py", "install_hooks.py")
GLOB = re.compile(r"[*?]|\[[^\]]*\]")
WRITE_REDIRECTS = {">", ">>", ">|", "&>", "&>>", "<>", ">&"}
PATCH_HEADER = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$|^\*\*\* Move to: (.+)$|^\+\+\+ b/(.+)$"
                          r"|^--- a/(.+)$", re.M)

READ_ONLY = {"cat", "head", "tail", "less", "more", "grep", "egrep", "fgrep", "rg", "ag", "ack", "ls", "dir", "stat",
             "wc", "file", "diff", "cmp", "jq", "find", "md5sum", "sha1sum", "sha256sum", "sha512sum", "cksum", "test",
             "[", "[[", "realpath", "readlink", "basename", "dirname", "du", "nl", "od", "hexdump", "strings", "echo",
             "printf", "type", "cut", "tr", "findstr", "get-content", "gc", "select-string", "sls", "get-childitem",
             "gci", "test-path", "get-item", "gi", "resolve-path", "rvpa", "get-filehash", "cd", "pushd", "popd",
             "chdir", "set-location", "sl", "push-location", "pop-location", "pwd", "get-location", "which", "where"}
FIND_WRITES = {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"}
STREAM = re.compile(r"^(?:-|/dev/(?:stdin|fd/\d+)|/proc/self/fd/\d+)$")
NET_REDIRECT = re.compile(r"^/dev/(?:tcp|udp)/")
DELETERS = {"rm", "rmdir", "rd", "del", "erase", "remove-item", "ri", "mv", "move", "move-item", "mi", "shred",
            "rename-item", "ren", "rni"}
FREE_TEXT = {"-m", "--message", "--body", "--title", "--note", "--notes", "--reason", "--summary", "--description",
             "--subject", "--comment"}
CD_KEYS = {"cd", "pushd", "chdir", "set-location", "sl", "push-location", "popd", "pop-location"}

# ----------------------------------------------------------------------------- what runs what

EXE_SUFFIX = re.compile(r"\.(exe|cmd|bat|com|ps1)$")
ASSIGN = re.compile(r"^([A-Za-z_]\w*)(\[[^\]]*\])?\+?=")
INTERP = re.compile(r"^(python[\d.]*|py|pypy[\d.]*|node|nodejs|deno|bun|ts-node|tsx|perl|ruby|php|lua|luajit|"
                    r"osascript|rscript|julia|groovy|awk|gawk|mawk|nawk|sed|gsed)$")
SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "mksh", "fish", "ash", "yash", "tcsh", "csh", "rbash"}
PWSH = {"pwsh", "powershell", "powershell_ise", "pwsh-preview"}
SHIP = {"deploy", "publish", "ship"}
TASK_SHIP = SHIP | {"release", "push", "upload", "rollout", "promote"}
LOOP_SCRIPTS = {"loop_cli": [], "install_hooks": ["hooks"], "execution_cli": ["worker"], "schedules": ["schedule"],
                "scheduled_run": [], "factory": ["factory"], "intake": ["queue"], "skill_evals": ["eval", "skill"],
                "bundle": ["bundle"]}
# Loop's own modules driven from inline code. Common words (schedules, factory, checks, corrections, intake) count only as
# an import, so `print(data['checks'])` still runs.
COMMON_MODULES = r"(?:scripts\.)?(?:schedules|factory|checks|corrections|intake)\b"
LOOP_MODULES = re.compile(r"\b(?:scheduled_run|execution_cli|install_hooks|pending_writes|loop_cli|skill_evals)\b"
                          r"|\bfrom\s+" + COMMON_MODULES + r"|\bimport\s+(?:[\w.]+\s*,\s*)*" + COMMON_MODULES
                          + r"|\b(?:__import__|import_module)\(\s*[\"']" + COMMON_MODULES)
LOOP_GUARDED = {"worker": {"merge-local", "merge-github"}, "pending": {"approve", "reject"},
                "schedule": {"on", "off", "reset", "enable", "disable", "init"}, "hooks": {"install", "uninstall"},
                "factory": {"release"}, "queue": {"close", "drop", "deliver"},
                # `loop eval skill run` (the paid host; the fake host too, fail-closed) and a removal exception
                "eval": {"run", "allow-removal"},
                # a run never excuses its own missing visual proof (F2)
                "bundle": {"waive-visual"}}

CMD_VARS = {"GIT_PAGER", "GIT_EDITOR", "GIT_SEQUENCE_EDITOR", "GIT_SSH_COMMAND", "GIT_SSH", "GIT_ASKPASS",
            "GIT_EXTERNAL_DIFF", "GIT_PROXY_COMMAND", "PAGER", "MANPAGER", "EDITOR", "VISUAL", "PROMPT_COMMAND",
            "SSH_ASKPASS", "LESSOPEN", "LESSCLOSE"}
ENV_REFUSED = {"GIT_EXEC_PATH", "DOCKER_HOST", "DOCKER_CONTEXT"}
BASH_KEYWORDS = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "{", "}", "coproc", "esac"}
PS_KEYWORDS = {"if", "elseif", "else", "try", "catch", "finally", "do", "begin", "process", "end", "return", "throw",
               "param", "trap", "data", "dynamicparam"}
PS_ASSIGN = {"=", "+=", "-=", "*=", "/=", "%=", "??="}

SIMPLE_WRAPPERS: dict[str, tuple[set[str], int]] = {
    "sudo": ({"-u", "-g", "-h", "-p", "-U", "-C", "-D", "-r", "-t", "-T", "--user", "--group", "--host", "--prompt",
              "--chdir", "--role", "--type", "--close-from", "--other-user", "--command-timeout"}, 0),
    "doas": ({"-u", "-C"}, 0), "exec": ({"-a"}, 0), "nohup": (set(), 0), "time": (set(), 0), "builtin": (set(), 0),
    "nice": ({"-n", "--adjustment"}, 0), "setsid": (set(), 0), "unbuffer": (set(), 0), "busybox": (set(), 0),
    "ionice": ({"-c", "-n", "-p", "-P", "-u", "--class", "--classdata", "--pid", "--pgid", "--uid"}, 0),
    "stdbuf": ({"-i", "-o", "-e", "--input", "--output", "--error"}, 0),
    "timeout": ({"-s", "-k", "--signal", "--kill-after"}, 1), "gtimeout": ({"-s", "-k", "--signal", "--kill-after"}, 1),
    "chrt": (set(), 1), "taskset": (set(), 1), "caffeinate": ({"-t", "-w"}, 0), "gosu": (set(), 1),
    "su-exec": (set(), 1), "chroot": ({"--userspec", "--groups"}, 1), "call": (set(), 0), "unshare": (set(), 0),
    "xvfb-run": ({"-n", "-s", "-f", "-e", "-p", "--server-num", "--server-args", "--auth-file", "--error-file"}, 0),
    "chronic": (set(), 0), "ifne": (set(), 0), "nocache": (set(), 0), "eatmydata": (set(), 0), "fakeroot": (set(), 0),
    "winpty": (set(), 0), "torsocks": (set(), 0), "proxychains": (set(), 0), "proxychains4": (set(), 0),
    "firejail": (set(), 0), "catchsegv": (set(), 0), "dbus-run-session": (set(), 0), "ssh-agent": (set(), 0),
    "valgrind": (set(), 0), "nsenter": ({"-t", "--target"}, 0),
    "strace": ({"-o", "-e", "-p", "-s", "-u", "-E", "-P", "-a", "-b", "-I", "-O", "-S", "-X"}, 0),
    "ltrace": ({"-o", "-e", "-p", "-s", "-u", "-a", "-n"}, 0),
    "wsl": ({"-d", "--distribution", "-u", "--user", "--cd", "--shell-type"}, 0),
}
DASHDASH = {"dotenv", "dotenvx", "op", "doppler", "infisical", "aws-vault", "cross-env", "env-cmd", "sops", "direnv",
            "envchain", "teller", "chamber", "berglas", "with-contenv", "dotenv-cli"}

GIT_GLOBAL_VALUES = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix",
                     "--attr-source", "--list-cmds"}
GIT_GLOBAL_FLAGS = {"--bare", "--no-pager", "-p", "-P", "--paginate", "--no-replace-objects", "--literal-pathspecs",
                    "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs", "--no-optional-locks",
                    "--no-advice", "--html-path", "--man-path", "--info-path", "--version", "--help", "-h", "-v",
                    "--exec-path", "--no-lazy-fetch"}
GIT_KNOWN = set("""add am annotate apply archive backfill bisect blame branch bugreport bundle cat-file check-attr
check-ignore check-mailmap check-ref-format checkout checkout-index cherry cherry-pick citool clean clone column commit
commit-graph commit-tree config count-objects describe diagnose diff diff-files diff-index diff-tree difftool fetch
fetch-pack for-each-ref for-each-repo format-patch fsck gc get-tar-commit-id grep gui hash-object help hook index-pack
init interpret-trailers lfs log ls-files ls-remote ls-tree mailinfo mailsplit maintenance merge merge-base merge-file
merge-index merge-tree mergetool mktag mktree multi-pack-index mv name-rev notes pack-objects pack-refs patch-id prune
prune-packed pull range-diff read-tree rebase reflog remote repack replay request-pull rerere reset restore rev-list
rev-parse revert rm shortlog show show-branch show-index show-ref sparse-checkout stage stash status stripspace
submodule switch symbolic-ref tag unpack-file unpack-objects update-index update-server-info var verify-commit
verify-pack verify-tag version whatchanged worktree write-tree""".split())
GIT_NEVER = {"push", "send-pack", "http-push", "receive-pack", "send-email", "imap-send", "svn", "p4",
             "cvsexportcommit", "fast-import", "update-ref", "daemon", "instaweb", "shell", "upload-pack",
             "upload-archive", "credential", "credential-cache", "credential-store", "filter-branch", "filter-repo",
             "replace"}
GIT_READ = {"diff", "log", "show", "status", "blame", "ls-files", "cat-file", "grep", "shortlog", "ls-tree", "rev-parse",
            "check-ignore", "check-attr", "whatchanged", "annotate", "describe", "diff-tree", "diff-index",
            "diff-files", "name-rev", "rev-list", "for-each-ref", "show-ref", "cherry", "range-diff", "help",
            "version", "var"}
SAFE_GIT_KEYS = {"user.name", "user.email", "core.autocrlf", "core.safecrlf", "core.longpaths", "core.filemode",
                 "core.quotepath", "core.ignorecase", "core.whitespace", "safe.directory", "commit.gpgsign",
                 "tag.gpgsign", "init.defaultbranch", "pull.rebase", "pull.ff", "rebase.autosquash",
                 "rebase.autostash", "merge.conflictstyle", "gc.auto", "maintenance.auto", "diff.renames",
                 "diff.algorithm", "protocol.version", "rerere.enabled", "apply.whitespace", "commit.verbose",
                 "fetch.prune"}
SAFE_GIT_PREFIXES = ("color.", "advice.", "log.", "i18n.", "status.", "column.", "format.")
REMOTE_WRITES = {"add", "rename", "remove", "rm", "set-url", "set-head", "set-branches", "prune", "update"}

GH_READ = {
    "pr": {"list", "view", "status", "diff", "checks", "checkout"}, "issue": {"list", "view", "status"},
    "run": {"list", "view", "watch", "download"}, "workflow": {"list", "view"},
    "repo": {"view", "list", "clone", "set-default"}, "release": set(), "secret": set(),
    "variable": {"list", "get"}, "label": {"list"}, "cache": {"list"}, "gist": {"list", "view", "clone"},
    "ruleset": {"list", "view", "check"}, "auth": {"status"}, "project": {"list", "view", "field-list", "item-list"},
    "org": {"list"}, "codespace": {"list", "view"}, "extension": {"list"}, "alias": {"list"},
    "config": {"get", "list"}, "gpg-key": {"list"}, "ssh-key": {"list"}, "attestation": {"verify", "download"},
    "mr": {"list", "view", "diff", "checkout"}, "ci": {"list", "view", "status", "trace", "get"},
}
GH_ANY = {"search", "status", "help", "version", "completion", "browse", "co"}

# Cloud CLIs: the first positional that names an action decides; parts are split on punctuation.
CLOUD = {"terraform", "tofu", "terragrunt", "pulumi", "kubectl", "oc", "helm", "aws", "gcloud", "gsutil", "az",
         "vercel", "netlify", "fly", "flyctl", "heroku", "firebase", "wrangler", "serverless", "sls", "sam", "cdk",
         "doctl", "railway", "supabase", "eksctl", "kamal", "eb", "amplify", "argocd", "skaffold", "goreleaser",
         "rclone", "ansible", "ansible-playbook"}
CLOUD_WRITES = set("""deploy deploys destroy apply import up publish rollback rollout install upgrade uninstall delete
rm remove create replace patch scale set unset update put push sync rsync cp copy mv move invoke exec ssh scp start stop
restart terminate promote release redeploy alias edit label annotate taint untaint drain cordon uncordon expose
autoscale attach detach refresh launch submit execute call enable disable cancel reset restore resize migrate rename
transfer add assign grant revoke login logout trigger upload unlock lock send modify associate disassociate authorize
register deregister reboot tag untag change write run mb rb suspend resume swap purge approve merge fork archive
unarchive link unlink kill signal provision setup""".split())
CLOUD_READS = set("""list ls get describe show status logs log view inspect info version help whoami plan preview diff
validate fmt lint template synth output outputs history explain top tail search check doctor build dev init providers
graph api-resources api-versions can-i events wait render read query head filter lookup scan estimate simulate presign
du cat stat hash completion pull current-context package verify audit outdated""".split())
CLOUD_TWEAKS: dict[str, tuple[set[str], set[str], set[str]]] = {
    "gcloud": (set(), set(), {"run"}), "aws": ({"cloudformation"}, set(), set()), "netlify": ({"api"}, set(), set()),
    "heroku": ({"releases", "deploys", "git"}, set(), set()), "firebase": (set(), {"emulators", "serve"}, {"start"}),
    "sam": (set(), {"local"}, set()), "skaffold": ({"dev", "build"}, set(), set()),
    "wrangler": (set(), {"types"}, set()), "supabase": (set(), {"gen", "types", "start", "stop"}, {"start", "stop"}),
    "az": ({"build"}, set(), set()), "cdk": ({"bootstrap", "watch"}, set(), set()),
    "gsutil": ({"setmeta", "acl"}, set(), set()),
    "rclone": ({"copyto", "moveto", "deletefile", "rmdir", "rmdirs", "mkdir", "rcat", "touch", "dedupe", "settier",
                "copyurl", "bisync", "serve"}, set(), set()),
}
SERVICE_FIRST = {"aws", "gcloud", "az"}
BARE_DEPLOY = {"vercel", "serverless", "sls", "goreleaser"}
VERSION_FLAGS = {"--version", "-v", "-V", "--help", "-h", "version", "help"}
CLOUD_VALUES = set("""-n --namespace --context --cluster --user --kubeconfig -s --server --as --as-group --token
--profile --region -o --output --endpoint-url --query --project --zone --account --configuration --format
--subscription -g --resource-group --location --app -a --config -c --stack --cwd --stage --kube-context --values -f
--filename --set --set-string --org --team --scope --site --dir --selector --field-selector --tenant --name --var
--var-file -var -var-file -target --target --chdir --env -e --environment --message -m --timeout --role --prefix --key
--bucket --file --from-file --from-literal --container --remote --service --type --repo --path --branch -l""".split())
ANSIBLE_SAFE = {"--syntax-check", "--list-hosts", "--list-tasks", "--list-tags", "--check", "-C", "--version", "--help",
                "-h"}

NPM_LIKE = {"npm", "pnpm", "yarn", "bun", "cnpm"}
NPM_SHIP = {"publish", "unpublish", "deprecate", "dist-tag", "owner", "access"}
NPM_BUILTINS = set("""install i ci add remove rm uninstall update up upgrade test t build init create link unlink ls list
outdated audit why info view pack config cache store exec x dlx run run-script start stop restart version help login
logout whoami doctor prune dedupe rebuild fund explain search set get env workspaces workspace import licenses patch
patch-commit node plugin constraints recursive""".split())
PUBLISHERS = {"twine": {"upload", "register"}, "cargo": {"publish", "yank", "owner"}, "gem": {"push", "yank", "owner"},
              "poetry": {"publish"}, "flit": {"publish"}, "hatch": {"publish"}, "uv": {"publish"}, "pdm": {"publish"},
              "rye": {"publish"}, "dotnet": {"push"}, "nuget": {"push", "delete"}, "vsce": {"publish", "unpublish"},
              "ovsx": {"publish", "unpublish"}, "lerna": {"publish", "version"}, "changeset": {"publish"},
              "changesets": {"publish"}, "pipenv": set(), "pipx": set(), "conda": set(), "mamba": set(),
              "micromamba": set(), "pixi": set(), "bundle": set()}
RUNS_REST = {"poetry", "pdm", "hatch", "uv", "rye", "pipx", "conda", "mamba", "micromamba", "pixi", "bundle", "pipenv"}
RELEASE_TOOLS = {"semantic-release", "release-it", "np", "release-please"}
DOCKERS = {"docker", "podman", "nerdctl", "buildah", "docker-compose", "podman-compose"}
REGISTRY_TOOLS = {"crane", "skopeo", "oras", "regctl"}
REGISTRY_WRITES = {"push", "copy", "cp", "append", "mutate", "tag", "delete", "rebase", "flatten", "sync", "attach",
                   "edit"}
RUNNERS = {"make", "gmake", "just", "task", "rake", "invoke", "inv", "nx", "turbo", "mise", "ant", "doit", "poe", "fab",
           "mage", "mvn", "mvnw", "sbt", "lein", "mix", "gradle", "gradlew", "dep", "cap", "mina", "shipit", "earthly",
           "bazel", "bazelisk", "rush", "nps", "moon"}
GRADLE_SHIP = {"publish", "deploy", "upload"}
HTTP_TOOLS = {"curl", "wget", "http", "https", "xh", "xhs", "httpie", "iwr", "irm", "invoke-webrequest",
              "invoke-restmethod"}
REMOTE_TOOLS = {"ssh", "scp", "sftp", "rsync", "nc", "ncat", "netcat", "socat", "telnet"}
MAILERS = {"mail", "mailx", "sendmail", "mutt", "msmtp", "swaks", "ssmtp", "send-mailmessage"}
SCHEDULERS = {"at": None, "batch": None, "crontab": {"-l"}, "schtasks": {"/query"}, "systemd-run": None,
              "launchctl": {"list", "print"}, "register-scheduledtask": None, "new-scheduledtask": None,
              "tmux": {"ls", "list-sessions", "list-windows", "list-panes", "has-session", "-v"},
              "screen": {"-ls", "-list"}}
COPY_TOOLS = {"ln", "cp", "mv", "install", "mklink", "new-item", "ni", "copy-item", "cpi", "copy", "move-item", "mi",
              "move", "link"}
# Other coding agents: one started from inside a run brings settings, hooks and permissions of its own.
AGENT_CLIS = {"claude", "claude-code", "codex", "cursor-agent", "gemini", "aider", "opencode", "amp", "goose", "qwen"}
AGENT_SAFE = {"--version", "-v", "-V", "--help", "-h", "version", "help"}
# Write targets (F2): what each command creates, changes, moves, links or deletes.
WRITE_ALL = {"rm": set(), "rmdir": set(), "unlink": set(), "shred": {"-n", "--iterations", "-s", "--size"},
             "touch": {"-d", "--date", "-r", "--reference", "-t"}, "mkdir": {"-m", "--mode", "--context"},
             "truncate": {"-s", "--size", "-r", "--reference"}, "chmod": set(), "chown": {"--from"},
             "chgrp": set(), "chattr": set()}
OWNER_FIRST = {"chmod", "chown", "chgrp", "chattr"}
COPY_VALUES = {"-t", "--target-directory", "-S", "--suffix"}
INSTALL_VALUES = COPY_VALUES | {"-m", "--mode", "-o", "--owner", "-g", "--group"}
RSYNC_VALUES = {"-e", "--rsh", "-f", "--filter", "-T", "--temp-dir", "-B", "--block-size", "-M", "--remote-option",
                "--exclude", "--include", "--exclude-from", "--include-from", "--files-from", "--log-file",
                "--partial-dir", "--backup-dir", "--compare-dest", "--copy-dest", "--link-dest", "--chmod", "--chown",
                "--suffix", "--timeout", "--bwlimit", "--max-size", "--min-size", "--port", "--password-file",
                "--out-format", "--rsync-path", "--iconv", "--info", "--debug", "--max-delete", "--usermap",
                "--groupmap"}
CURL_FILES = {"--output", "--output-dir", "--dump-header", "--cookie-jar", "--trace", "--trace-ascii", "--stderr",
              "--etag-save", "--libcurl", "--hsts", "--alt-svc"}
PS_ITEMS = {"remove-item", "ri", "rm", "rmdir", "rd", "del", "erase", "new-item", "ni", "md", "mkdir", "set-content",
            "sc", "add-content", "ac", "out-file", "copy-item", "cpi", "cp", "copy", "move-item", "mi", "mv", "move",
            "rename-item", "ren", "rni", "clear-content", "clc", "set-item", "si", "tee-object", "export-csv",
            "epcsv", "export-clixml", "expand-archive", "compress-archive", "clear-item", "cli"}
PS_TWO_PATHS = {"copy-item", "cpi", "cp", "copy", "move-item", "mi", "mv", "move"}
PS_ARCHIVES = {"expand-archive", "compress-archive"}
PS_SWITCHES = {"force", "recurse", "whatif", "confirm", "passthru", "append", "nonewline", "noclobber", "container",
               "asbytestream", "usetransaction", "verbose", "debug", "notypeinformation", "includetypeinformation",
               "useculture", "update", "followsymlink", "directory", "file", "hidden", "readonly", "system", "wait"}
CMD_FILES = {"del", "erase", "rd", "rmdir", "md", "mkdir", "copy", "move", "ren", "rename", "xcopy", "robocopy",
             "mklink"}
PIP_VALUES = {"-r", "--requirement", "-c", "--constraint", "-e", "--editable", "-t", "--target", "--prefix", "--root",
              "-i", "--index-url", "--extra-index-url", "-f", "--find-links", "--platform", "--python-version",
              "--implementation", "--abi", "--src", "--upgrade-strategy", "--progress-bar", "--log", "--proxy",
              "--retries", "--timeout", "--exists-action", "--trusted-host", "--cert", "--client-cert", "--cache-dir",
              "--python", "--no-binary", "--only-binary", "--config-settings", "-C", "--global-option", "--report",
              "--root-user-action", "--global-option", "--install-option"}
GIT_CLONE_VALUES = {"-o", "--origin", "-b", "--branch", "-u", "--upload-pack", "--reference", "--reference-if-able",
                    "--separate-git-dir", "--depth", "--shallow-since", "--shallow-exclude", "-c", "--config", "-j",
                    "--jobs", "--template", "--filter", "--bundle-uri", "--server-option", "--ref-format"}
NEVER_EXEC = READ_ONLY | {"git", "hub", "gh", "glab", "loop", "rm", "rmdir", "mkdir", "touch", "chmod", "chown", "ln",
                          "cp", "mv", "tee", "pip", "pip3", "apt", "apt-get", "brew", "choco", "winget", "scoop", "man",
                          "help", "info", "tldr", "whereis", "write-host", "write-output", "unset", "export",
                          "declare", "typeset", "local", "readonly", "alias", "unalias", "sort", "uniq", "xxd", "tree",
                          "base64"}
HTTP_METHODS = {"GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"}
CURL_SHORT_VALUES = set("AbcCdDeEFHKmoPQrTtuUwxXyYz")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]", "host.docker.internal"}
MCP_READ = {"get", "list", "search", "read", "view", "fetch", "query", "describe", "show", "find", "lookup", "count",
            "check", "status", "whoami", "inspect", "resolve", "explain", "summarize", "analyze", "diff", "compare",
            "validate", "preview"}
MCP_WRITE = CLOUD_WRITES | {"comment", "merge", "close", "reopen", "review", "dispatch", "post", "reply", "navigate",
                            "click", "type", "fill", "press", "upload", "evaluate", "javascript", "submit", "drag",
                            "hover", "select", "scroll", "form", "key"}
PS_TRANSLATE = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u201c": '"',
                              "\u201d": '"', "\u201e": '"', "\u2013": "-", "\u2014": "-", "\u2015": "-"})

# ----------------------------------------------------------------------------- data deletes

SQL_CLIENTS = {"psql", "mysql", "mariadb", "sqlite3", "sqlite", "mongosh", "mongo"}
DB_DROPPERS = {"dropdb", "mysqladmin"}
MONGO = {"mongosh", "mongo"}
SQL_DROP = re.compile(r"\bdrop\s+[\w\"`\[]", re.I)
SQL_TRUNCATE = re.compile(r"\btruncate\s+(?:table\s+)?[\w\"`\[]", re.I)
SQL_DELETE = re.compile(r"\bdelete\s+(?:from\b|[\w\"`\[\].]+\s+from\b)", re.I)
SQL_WHERE = re.compile(r"\bwhere\b", re.I)
MONGO_DELETES = (("`dropDatabase()`", re.compile(r"\bdropDatabase\s*\(")),
                 ("a collection `drop()`", re.compile(r"\.drop\s*\(\s*\)")),
                 ("`deleteMany({})` or `remove({})`", re.compile(r"\.(?:deleteMany|remove)\s*\(\s*\{\s*\}\s*\)")))
# A SQL client that runs a shell command: psql/mysql `\!`, a psql pipe, `COPY ... PROGRAM`, sqlite `.shell`.
SQL_SHELL = re.compile(r"\\!|\\[a-z]+\s*\||\bprogram\s*['\"]|(?:^|;)\s*system\s|^\s*\.(?:shell|system)\b"
                       r"|\brunProgram\b|\bchild_process\b", re.I | re.M)
SQL_FILE_LIMIT = 1_000_000
SQLITE_VALUES = {"-cmd", "-init", "-separator", "-newline", "-nullvalue", "-vfs", "-maxsize", "-mmap", "-heap",
                 "-lookaside", "-pagecache", "-escape"}
DOCKER_VALUES = {"-H", "--host", "-c", "--context", "--config", "-l", "--log-level", "--tlscacert", "--tlscert",
                 "--tlskey", "-f", "--file", "-p", "--project-name", "--env-file", "--profile",
                 "--project-directory", "--ansi", "--progress", "--parallel"}
KUBE_VOLUMES = {"pv", "pvc", "persistentvolume", "persistentvolumes", "persistentvolumeclaim",
                "persistentvolumeclaims", "ns", "namespace", "namespaces"}
BULK = 10

# ----------------------------------------------------------------------------- containment

RUN_WT = re.compile(r"^(.*)[\\/]\.loop[\\/]runs[\\/][^\\/]+[\\/][^\\/]+[\\/]wt(?=[\\/]|$)", re.I)
DEVICES = re.compile(r"^(?:/dev/(?:null|stdout|stderr|tty|fd/\d+)|nul:?|con:?|\$null)$", re.I)
GIT_PLACES = {"-C", "--git-dir", "--work-tree"}
GIT_PLACE_VARS = {"GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR"}


def is_leash_path(path: str | Path, root: str | Path | None = None) -> bool:
    """Whether `path` (repository-relative, or absolute under `root`) is a file that leashes unattended runs."""
    text = str(path).replace("\\", "/")
    if root is not None and os.path.isabs(text):
        try:
            rel = os.path.relpath(os.path.normpath(text), os.path.normpath(str(root)))
        except ValueError:
            rel = ".."
        if not rel.startswith(".."):
            text = rel.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return bool(LEASH.search(text.lower()))


def _key(word: str) -> str:
    """The executable a word names: basename, lower case, without a Windows launcher suffix."""
    return EXE_SUFFIX.sub("", re.split(r"[\\/]", word.strip())[-1].lower())


def _stem(word: str) -> str:
    return re.sub(r"\.[A-Za-z0-9]+$", "", re.split(r"[\\/]", word.strip())[-1]).lower()


def _parts(text: str) -> set[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return {text.lower(), *(p for p in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if p)}


def _loop_script(text: str) -> list[str] | None:
    name = re.split(r"[\\/]", text.strip())[-1].lower()
    if name.endswith(".py") and name[:-3] in LOOP_SCRIPTS:
        return LOOP_SCRIPTS[name[:-3]]
    return None


def _guarded(key: str) -> bool:
    """Whether a word in argument position could be a program this guard has rules for."""
    return (key in GUARDED or key.startswith("git-") or bool(INTERP.match(key))
            or (key.endswith(".py") and key[:-3] in LOOP_SCRIPTS))


GUARDED = ({"git", "hub", "gh", "glab", "loop", "cmd", "eval", "iex", "invoke-expression", "xargs", "parallel",
            "start-process", "saps"} | SHELLS | PWSH | CLOUD | NPM_LIKE | set(PUBLISHERS) | RELEASE_TOOLS | DOCKERS
           | REGISTRY_TOOLS | RUNNERS | HTTP_TOOLS | REMOTE_TOOLS | MAILERS | set(SCHEDULERS) | SQL_CLIENTS
           | DB_DROPPERS | (AGENT_CLIS - {"amp", "goose"}))


# ----------------------------------------------------------------------------- reading shell text


class ParseError(ValueError):
    """The command text cannot be read with confidence."""


class W:
    """One shell word after quote removal; `dyn` when part of it is only known at run time."""

    __slots__ = ("text", "dyn", "quoted")

    def __init__(self, text: str, dyn: bool = False, quoted: bool = False) -> None:
        self.text, self.dyn, self.quoted = text, dyn, quoted


class Cmd:
    """One simple command: its words, redirects, here-doc bodies, and whether a pipe feeds it."""

    __slots__ = ("words", "redirects", "stdin", "piped", "call")

    def __init__(self, piped: bool = False) -> None:
        self.words: list[W] = []
        self.redirects: list[tuple[str, W]] = []
        self.stdin: list[W] = []
        self.piped = piped
        self.call = False


REDIRECT = {
    "bash": re.compile(r"(\d+|\{[A-Za-z_]\w*\})?(&>>|&>|>>|>\||>&|<<<|<<-|<<|<>|<&|>(?!\()|<(?!\())"),
    "ps": re.compile(r"([1-6*])?(>>|>&[12]|>|<)"),
    "cmd": re.compile(r"(\d)?(>>|>&\d|<&\d|>|<)"),
}
SEPARATORS = {
    "bash": (";;&", ";;", ";&", "&&", "||", "|&", ";", "&", "|", "(", ")"),
    "ps": ("&&", "||", ";", "|", "&", "(", ")", "{", "}"),
    "cmd": ("&&", "||", "&", "|", "(", ")"),
}
BREAKS = {"bash": set(";&|()"), "ps": set(";|&(){}"), "cmd": set("&|()")}
ANSI_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "v": "\v",
               "\\": "\\", "'": "'", '"': '"', "?": "?"}


def _ansi_c(body: str) -> str:
    out, i = [], 0
    while i < len(body):
        if body[i] != "\\" or i + 1 >= len(body):
            out.append(body[i])
            i += 1
            continue
        nxt = body[i + 1]
        if nxt in ANSI_SIMPLE:
            out.append(ANSI_SIMPLE[nxt])
            i += 2
            continue
        m = re.match(r"x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|U([0-9a-fA-F]{1,8})|([0-7]{1,3})|c(.)", body[i + 1:])
        if not m:
            out.append(body[i:i + 2])
            i += 2
            continue
        if m.group(5):
            out.append(chr(ord(m.group(5)) & 31))
        elif m.group(4):
            out.append(chr(int(m.group(4), 8)))
        else:
            out.append(chr(min(int(m.group(1) or m.group(2) or m.group(3), 16), 0x10FFFF)))
        i += 1 + m.end()
    return "".join(out)


class _Parser:
    """A shell reader that keeps what decides execution: commands, words, redirects, here-docs.

    It is not a shell. It splits on the operators every shell shares, removes quotes the
    way the shell would, and recurses into command substitutions, so `$(git push)` and a
    here-doc inside `"$(cat <<'EOF' ... EOF)"` both come out as commands to check.
    """

    def __init__(self, text: str, mode: str, depth: int = 0) -> None:
        if depth > MAX_DEPTH:
            raise ParseError("commands nested too deeply")
        self.s, self.mode, self.depth = text, mode, depth
        self.i = 0
        self.out: list[Cmd] = []
        self.pending: list[tuple[str, bool, bool, Cmd]] = []
        self.case_depth = 0
        self.level = 0

    def parse(self) -> list[Cmd]:
        self._list(None)
        self._heredocs()
        return self.out

    def _list(self, stop: str | None) -> None:
        nest = [0]
        piped = False
        while True:
            cmd = Cmd(piped=piped)
            sep = self._command(cmd, stop, nest)
            if cmd.words or cmd.redirects:
                self.out.append(cmd)
            if sep is None:
                return
            piped = sep in ("|", "|&")

    def _continuation(self) -> bool:
        escape = {"bash": "\\", "ps": "`", "cmd": "^"}[self.mode]
        for tail in ("\n", "\r\n"):
            if self.s.startswith(escape + tail, self.i):
                self.i += 1 + len(tail)
                return True
        return False

    def _command(self, cmd: Cmd, stop: str | None, nest: list[int]) -> str | None:
        s = self.s
        while self.i < len(s):
            c = s[self.i]
            if c in " \t\r\f\v":
                self.i += 1
                continue
            if self._continuation():
                continue
            if c == "\n":
                self.i += 1
                self._heredocs()
                return "\n"
            if self.mode == "ps" and s.startswith("<#", self.i):
                end = s.find("#>", self.i + 2)
                if end < 0:
                    raise ParseError("unterminated block comment")
                self.i = end + 2
                continue
            if c == "#" and self.mode != "cmd":
                while self.i < len(s) and s[self.i] != "\n":
                    self.i += 1
                continue
            if self.mode == "ps" and s.startswith("@{", self.i):
                self.i += 1
                continue
            if stop and c == stop and nest[0] == 0 and self.case_depth == 0:
                return None
            m = REDIRECT[self.mode].match(s, self.i)
            if m:
                self.i = m.end()
                self._redirect(cmd, m.group(2))
                continue
            if self.mode == "ps" and c == "(" and cmd.words:
                cmd.words.append(W(self._subst(self.i + 1), dyn=True))
                continue
            sep = next((op for op in SEPARATORS[self.mode] if s.startswith(op, self.i)), None)
            if sep:
                self.i += len(sep)
                if self.mode == "ps" and sep == "&" and not cmd.words and not cmd.call:
                    cmd.call = True
                    continue
                if sep == "(":
                    if cmd.call and not cmd.words:
                        cmd.words.append(W("&(...)", dyn=True))
                    nest[0] += 1
                elif sep == ")":
                    nest[0] = max(0, nest[0] - 1)
                return sep
            if self.mode == "cmd" and not cmd.words and c == "@":
                self.i += 1
                continue
            word = self._word()
            if word is None:
                raise ParseError(f"unexpected {c!r}")
            if not cmd.words and not word.quoted:
                if self.mode == "bash" and word.text in ("{", "}"):
                    continue
                if self.mode == "bash" and word.text == "case":
                    self.case_depth += 1
                elif self.mode == "bash" and word.text == "esac":
                    self.case_depth = max(0, self.case_depth - 1)
                if self.mode == "cmd" and word.text.lower() == "rem":
                    while self.i < len(s) and s[self.i] != "\n":
                        self.i += 1
                    continue
            cmd.words.append(word)
        return None

    def _skip_blanks(self) -> None:
        while self.i < len(self.s) and self.s[self.i] in " \t":
            self.i += 1

    def _redirect(self, cmd: Cmd, op: str) -> None:
        self._skip_blanks()
        if op in ("<<", "<<-") and self.mode == "bash":
            word = self._word()
            if word is None:
                raise ParseError("here-document without a delimiter")
            self.pending.append((word.text, op == "<<-", not word.quoted, cmd))
            cmd.redirects.append((op, word))
            return
        if "&" in op and op not in (">&", "<&", "&>", "&>>"):
            return
        if op in (">&", "<&"):
            m = re.compile(r"\d+-?|-").match(self.s, self.i)
            if m:
                self.i = m.end()
                return
        word = self._word()
        if word is None:
            raise ParseError("redirect without a target")
        if op == "<<<":
            cmd.stdin.append(word)
        cmd.redirects.append((op, word))

    def _heredocs(self) -> None:
        while self.pending:
            delim, strip, expand, cmd = self.pending.pop(0)
            lines = []
            while self.i < len(self.s):
                end = self.s.find("\n", self.i)
                line = self.s[self.i:] if end < 0 else self.s[self.i:end]
                self.i = len(self.s) if end < 0 else end + 1
                line = line.lstrip("\t") if strip else line
                if line.rstrip("\r") == delim:
                    break
                lines.append(line)
            body = "\n".join(lines)
            dyn = False
            if expand and ("$" in body or "`" in body):
                sub = _Parser(body, "bash", self.depth + 1)
                sub._expand_only()
                self.out.extend(sub.out)
                dyn = True
            cmd.stdin.append(W(body, dyn=dyn))

    def _expand_only(self) -> None:
        while self.i < len(self.s):
            c = self.s[self.i]
            if c == "\\":
                self.i += 2
            elif c == "$":
                self._dollar(in_dq=True)
            elif c == "`":
                self._backtick()
            else:
                self.i += 1

    def _word(self) -> W | None:
        s, start = self.s, self.i
        buf: list[str] = []
        unquoted: list[str] = []
        dyn = quoted = False
        reader = {"bash": self._bash_char, "ps": self._ps_char, "cmd": self._cmd_char}[self.mode]
        while self.i < len(s):
            c = s[self.i]
            if c in " \t\r\n\f\v":
                break
            if c in BREAKS[self.mode] or (c in "<>" and not (self.mode == "bash" and s[self.i + 1:self.i + 2] == "(")):
                break
            if self.mode == "ps" and c == "@" and self.i == start and s[self.i + 1:self.i + 2] in ('"', "'"):
                text, d = self._ps_herestring()
                buf.append(text)
                dyn, quoted = dyn or d, True
                continue
            piece, d, q = reader(c)
            if piece is None:
                buf.append(c)
                unquoted.append(c)
                self.i += 1
                continue
            buf.append(piece)
            dyn, quoted = dyn or d, quoted or q
        if self.i == start:
            return None
        bare = "".join(unquoted)
        if GLOB.search(bare) or (self.mode == "bash" and re.search(r"\{[^{}]*(,|\.\.)[^{}]*\}", bare)):
            dyn = True
        return W("".join(buf), dyn, quoted)

    # Each reader returns (text, dyn, quoted) for a construct it consumed, or (None, ...) for a plain char.
    def _bash_char(self, c: str) -> tuple[str | None, bool, bool]:
        s, i = self.s, self.i
        if c == "\\":
            if i + 1 >= len(s):
                self.i += 1
                return "\\", False, False
            self.i += 2
            return ("" if s[i + 1] == "\n" else s[i + 1]), False, True
        if c == "'":
            end = s.find("'", i + 1)
            if end < 0:
                raise ParseError("unterminated single quote")
            self.i = end + 1
            return s[i + 1:end], False, True
        if c == '"':
            text, dyn = self._dquote()
            return text, dyn, True
        if c == "$":
            return self._dollar(in_dq=False)
        if c == "`":
            return self._backtick(), True, False
        if c in "<>":
            return self._subst(self.i + 2), True, False
        return None, False, False

    def _dquote(self) -> tuple[str, bool]:
        s = self.s
        self.i += 1
        buf, dyn = [], False
        while self.i < len(s):
            c = s[self.i]
            if c == '"':
                self.i += 1
                return "".join(buf), dyn
            if c == "\\" and self.i + 1 < len(s):
                nxt = s[self.i + 1]
                self.i += 2 if nxt in '$`"\\\n' else 1
                buf.append(nxt if nxt in '$`"\\' else ("" if nxt == "\n" else c))
                continue
            if c == "$" and s[self.i + 1:self.i + 2] != "'":
                text, d, _ = self._dollar(in_dq=True)
                buf.append(text)
                dyn = dyn or d
                continue
            if c == "`":
                buf.append(self._backtick())
                dyn = True
                continue
            buf.append(c)
            self.i += 1
        raise ParseError("unterminated double quote")

    def _dollar(self, in_dq: bool) -> tuple[str, bool, bool]:
        s, i = self.s, self.i
        nxt = s[i + 1:i + 2]
        if nxt == "(":
            return self._subst(i + 2), True, False
        if nxt == "{":
            return self._braced(), True, False
        if nxt == "'" and not in_dq:
            j = i + 2
            while j < len(s) and s[j] != "'":
                j += 2 if s[j] == "\\" else 1
            if j >= len(s):
                raise ParseError("unterminated $'...'")
            self.i = j + 1
            return _ansi_c(s[i + 2:j]), False, True
        if nxt == '"' and not in_dq:
            self.i += 1
            text, dyn = self._dquote()
            return text, dyn, True
        m = re.compile(r"[A-Za-z_]\w*|[0-9@*#?$!-]").match(s, i + 1)
        if m:
            self.i = m.end()
            return s[i:m.end()], True, False
        self.i += 1
        return "$", False, False

    def _subst(self, body_start: int) -> str:
        start, saved = self.i, self.case_depth
        self.i, self.case_depth = body_start, 0
        self.level += 1
        if self.level > 4 * MAX_DEPTH:
            raise ParseError("substitutions nested too deeply")
        self._list(")")
        self.level -= 1
        if self.i >= len(self.s) or self.s[self.i] != ")":
            raise ParseError("unterminated command substitution")
        self.i += 1
        self.case_depth = saved
        return self.s[start:self.i]

    def _braced(self) -> str:
        s, start = self.s, self.i
        self.i += 2
        while self.i < len(s):
            c = s[self.i]
            if c == "\\":
                self.i += 2
            elif c == "'" and self.mode == "bash":
                end = s.find("'", self.i + 1)
                if end < 0:
                    raise ParseError("unterminated single quote")
                self.i = end + 1
            elif c == '"' and self.mode == "bash":
                self._dquote()
            elif c == "$" and self.mode == "bash":
                self._dollar(in_dq=True)
            elif c == "`" and self.mode == "bash":
                self._backtick()
            elif c == "}":
                self.i += 1
                return s[start:self.i]
            else:
                self.i += 1
        raise ParseError("unterminated ${...}")

    def _backtick(self) -> str:
        s, start = self.s, self.i
        self.i += 1
        buf = []
        while self.i < len(s):
            c = s[self.i]
            if c == "\\" and self.i + 1 < len(s) and s[self.i + 1] in "$`\\":
                buf.append(s[self.i + 1])
                self.i += 2
                continue
            if c == "`":
                self.i += 1
                self.out.extend(_Parser("".join(buf), "bash", self.depth + 1).parse())
                return s[start:self.i]
            buf.append(c)
            self.i += 1
        raise ParseError("unterminated backquote")

    def _ps_char(self, c: str) -> tuple[str | None, bool, bool]:
        s, i = self.s, self.i
        if c == "`":
            if i + 1 >= len(s):
                self.i += 1
                return "`", False, False
            self.i += 2
            nxt = s[i + 1]
            return {"n": "\n", "t": "\t", "0": "\0", "\n": ""}.get(nxt, nxt), False, True
        if c == "'":
            buf, j = [], i + 1
            while j < len(s):
                if s[j] == "'":
                    if s[j + 1:j + 2] == "'":
                        buf.append("'")
                        j += 2
                        continue
                    self.i = j + 1
                    return "".join(buf), False, True
                buf.append(s[j])
                j += 1
            raise ParseError("unterminated single quote")
        if c == '"':
            text, dyn = self._ps_dquote()
            return text, dyn, True
        if c == "$":
            text, dyn = self._ps_dollar()
            return text, dyn, False
        if c == "@" and s[i + 1:i + 2] == "(":
            return self._subst(i + 2), True, False
        return None, False, False

    def _ps_dquote(self) -> tuple[str, bool]:
        s = self.s
        self.i += 1
        buf, dyn = [], False
        while self.i < len(s):
            c = s[self.i]
            if c == "`" and self.i + 1 < len(s):
                nxt = s[self.i + 1]
                buf.append({"n": "\n", "t": "\t", "0": "\0"}.get(nxt, nxt))
                self.i += 2
                continue
            if c == '"':
                if s[self.i + 1:self.i + 2] == '"':
                    buf.append('"')
                    self.i += 2
                    continue
                self.i += 1
                return "".join(buf), dyn
            if c == "$":
                text, d = self._ps_dollar()
                buf.append(text)
                dyn = dyn or d
                continue
            buf.append(c)
            self.i += 1
        raise ParseError("unterminated double quote")

    def _ps_dollar(self) -> tuple[str, bool]:
        s, i = self.s, self.i
        nxt = s[i + 1:i + 2]
        if nxt == "(":
            return self._subst(i + 2), True
        if nxt == "{":
            end = s.find("}", i + 2)
            if end < 0:
                raise ParseError("unterminated ${...}")
            self.i = end + 1
            return s[i:end + 1], True
        m = re.compile(r"[\w:?^$]+").match(s, i + 1)
        if m:
            self.i = m.end()
            return s[i:m.end()], True
        self.i += 1
        return "$", False

    def _ps_herestring(self) -> tuple[str, bool]:
        s, quote = self.s, self.s[self.i + 1]
        end = s.find("\n" + quote + "@", self.i + 2)
        if end < 0:
            raise ParseError("unterminated here-string")
        body = s[self.i + 2:end].lstrip("\r\n")
        self.i = end + 3
        if quote == "'" or "$(" not in body:
            return body, quote == '"' and "$" in body
        sub = _Parser(body, "ps", self.depth + 1)
        while sub.i < len(body):
            if body[sub.i] == "$":
                sub._ps_dollar()
            else:
                sub.i += 1
        self.out.extend(sub.out)
        return body, True

    def _cmd_char(self, c: str) -> tuple[str | None, bool, bool]:
        s, i = self.s, self.i
        if c == "^":
            self.i += 2
            return ("" if s[i + 1:i + 2] == "\n" else s[i + 1:i + 2]), False, True
        if c == '"':
            end = s.find('"', i + 1)
            end = len(s) if end < 0 else end
            body = s[i + 1:end]
            self.i = min(end + 1, len(s))
            return body, bool(re.search(r"%[^%\s]+%|![^!\s]+!", body)), True
        if c in "%!":
            end = s.find(c, i + 1)
            if end > i + 1 and not re.search(r"\s", s[i + 1:end]):
                self.i = end + 1
                return s[i:end + 1], True, False
            if c == "%" and re.match(r"%%?~?[\w]", s[i:]):
                m = re.compile(r"%%?~?\w+").match(s, i)
                self.i = m.end()
                return m.group(0), True, False
        return None, False, False


# ----------------------------------------------------------------------------- paths


def _variants(raw: str, base: Path) -> list[str]:
    """The absolute paths `raw` may name from `base`: as written, and with links resolved."""
    path_text = raw
    if "$" in path_text or "%" in path_text:
        path_text = os.path.expandvars(path_text)
    if path_text.startswith("~"):
        path_text = os.path.expanduser(path_text)
    path_text = path_text.replace("\\", "/")
    if os.name == "nt":
        m = re.match(r"^(?:/cygdrive)?/([a-zA-Z])(/|$)", path_text)
        if m:
            path_text = f"{m.group(1)}:/{path_text[m.end():]}"
    path = Path(path_text)
    if not path.is_absolute():
        path = Path(base) / path_text
    norm = os.path.normpath(str(path))
    variants = [norm]
    try:
        real = os.path.realpath(norm)
        if real != norm:
            variants.append(real)
    except (OSError, ValueError):
        pass
    return variants


def _leash_path(raw: str, base: Path, dirs: bool = True) -> str | None:
    """The leash file `raw` names, relative to its repository, or None."""
    variants = _variants(raw, base)
    glob = bool(GLOB.search(raw))
    # The checkout the command runs in is not a leash file, even when it is a run worktree under `.loop/runs/`
    # (`git add .` there); deleting it is caught as holding the workspace.
    top = _git_top(os.path.abspath(str(base)))
    own = _forms(top) if top else []
    for variant in variants:
        if os.path.normcase(variant) in _guard_code():
            return f"{Path(variant).name} (the guard's own code)"
        if _inside(os.path.normcase(variant), _guard_dirs()):
            return f"{Path(variant).name} (in a folder whose code the guard runs)"
        if own and os.path.normcase(os.path.normpath(variant)) in own:
            continue
        rel = _anchor(variant)
        low = rel.lower()
        if LEASH.search(low) or (dirs and LEASH_DIRS.search(low)) or (glob and _glob_hits(low, dirs)):
            return rel
    return None


@functools.lru_cache(maxsize=1)
def _guard_code() -> frozenset[str]:
    return frozenset(os.path.normcase(os.path.realpath(SCRIPTS / name)) for name in GUARD_CODE)


@functools.lru_cache(maxsize=1)
def _guard_dirs() -> tuple[str, ...]:
    """Folders whose code the guard loads, or that the Python running it loads at start: the runtime's own
    scripts, the standard library, and the site folders (a .pth file there runs at every Python start)."""
    import sysconfig

    raw: list[str | None] = [str(SCRIPTS)]
    try:
        paths = sysconfig.get_paths()
        raw += [paths.get(name) for name in ("stdlib", "platstdlib", "purelib", "platlib")]
    except Exception:  # noqa: BLE001 - a folder the guard cannot name is still contained as a write
        pass
    try:
        import site

        raw.append(site.getusersitepackages())
        raw += list(getattr(site, "getsitepackages", list)())
    except Exception:  # noqa: BLE001 - as above
        pass
    out: list[str] = []
    for item in filter(None, raw):
        out += _forms(os.path.abspath(str(item)))
    return tuple(dict.fromkeys(out))


def _guard_dir_hit(raw: str, base: Path) -> str | None:
    for variant in _variants(raw, base):
        if _inside(os.path.normcase(variant), _guard_dirs()):
            return f"{Path(variant).name} (in a folder whose code the guard runs)"
    return None


def _anchor(norm: str) -> str:
    """The path relative to the repository (or worktree) that holds it; run worktrees nest in `.loop/runs/`."""
    path = Path(norm)
    for parent in path.parents:
        try:
            if (parent / ".git").exists():
                return path.relative_to(parent).as_posix()
        except (OSError, ValueError):
            continue
    return path.as_posix()


def _glob_regex(pattern: str) -> re.Pattern[str]:
    out, i = [], 0
    while i < len(pattern):
        c = pattern[i]
        if c == "*":
            double = pattern[i:i + 2] == "**"
            out.append(".*" if double else "[^/]*")
            i += 2 if double else 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        elif c == "[" and "]" in pattern[i + 1:]:
            end = pattern.index("]", i + 1)
            body = pattern[i + 1:end]
            negate, body = body.startswith(("!", "^")), body.lstrip("!^")
            chars = [c if c == "-" and 0 < k < len(body) - 1 and "-" not in (body[k - 1], body[k + 1])
                     else re.escape(c) for k, c in enumerate(body)]
            out.append("[" + ("^" if negate else "") + "".join(chars) + "]")
            i = end + 1
        else:
            out.append(re.escape(c))
            i += 1
    import warnings

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return re.compile("".join(out))
    except re.error:
        return re.compile(".*")


def _glob_hits(rel: str, dirs: bool) -> bool:
    match = GLOB.search(rel)
    if match is None:
        return False
    first = match.start()
    prefix = rel[:first].rsplit("/", 1)[0] if "/" in rel[:first] else ""
    if prefix and (LEASH.search(prefix) or LEASH_DIRS.search(prefix)):
        return True
    samples = [sample for sample in LEASH_SAMPLES if dirs or not LEASH_DIRS.search(sample)]
    parts = rel.split("/")
    for k in range(1, len(parts) + 1):
        pattern = _glob_regex("/".join(parts[-k:]))
        if any(pattern.fullmatch(sample) for sample in samples):
            return True
    return False


def _holds(cand: str, base: Path, roots: list[Path]) -> bool:
    """Whether removing `cand` takes the workspace, the repository or the working folder with it."""
    for variant in _variants(cand, base):
        target = os.path.normcase(variant).rstrip("\\/")
        for root in roots:
            here = os.path.normcase(os.path.normpath(str(root))).rstrip("\\/")
            if here == target or here.startswith(target + os.sep) or here.startswith(target + "/"):
                return True
    return False


def _forms(path: str) -> list[str]:
    """`path` as written and with links resolved, case-folded the way the OS compares paths."""
    out = [os.path.normcase(os.path.normpath(path))]
    try:
        out.append(os.path.normcase(os.path.realpath(path)))
    except (OSError, ValueError):
        pass
    return list(dict.fromkeys(out))


def _inside(form: str, folders: list[str] | tuple[str, ...]) -> bool:
    return any(form == f or form.startswith(f.rstrip("\\/") + os.sep) for f in folders)


def _git_top(path: str) -> str | None:
    folder = path
    while True:
        if os.path.exists(os.path.join(folder, ".git")):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


@functools.lru_cache(maxsize=1)
def _temp_dirs() -> tuple[str, ...]:
    """The OS temp folder: scratch space an unattended run may write to. Never a drive root or the home folder."""
    import tempfile

    raw = [tempfile.gettempdir(), *(os.environ.get(name) for name in ("TMPDIR", "TEMP", "TMP"))]
    if os.name != "nt":
        raw += ["/tmp", "/var/tmp"]
    home = _forms(str(Path.home()))
    out = []
    for item in filter(None, raw):
        for form in _forms(os.path.abspath(item)):
            if os.path.dirname(form) != form and not any(_inside(h, [form]) for h in home):
                out.append(form)
    return tuple(dict.fromkeys(out))


def _run_root(data: dict, workspace: Path | None) -> tuple[list[str], list[str]]:
    """(forms of the folder the agent may write in, forms of the main workspace a run worktree was cut from).

    The runner's environment names the run's workspace and cannot be changed from inside the run;
    the payload cwd comes after it because the agent's shell can move.
    """
    roots = data.get("workspace_roots") if isinstance(data.get("workspace_roots"), list) else []
    start = next((str(raw) for raw in (os.environ.get("LOOP_WORKSPACE"), os.environ.get("CLAUDE_PROJECT_DIR"),
                                        *roots, data.get("cwd"), workspace, os.getcwd()) if raw), ".")
    start = os.path.normpath(os.path.abspath(start))
    run = RUN_WT.match(start)
    root = run.group(0) if run else (_git_top(start) or start)
    mains: list[str] = []
    for home in (os.environ.get("LOOP_RUN_HOME"), run.group(1) if run else None):
        if home:
            home = os.path.normpath(os.path.abspath(home))
            mains += _forms(_git_top(home) or home)
    return _forms(root), list(dict.fromkeys(mains))


def _shown(word: W) -> str:
    """A written path for a refusal: as typed (never expanded, so no variable's value leaks), one short line."""
    if word.dyn:
        return "a path only known at run time"
    line = " ".join(word.text.split())
    return "`" + (line if len(line) <= 80 else line[:77] + "...") + "`"


def _leash_hit(text: str, base: Path, *, loose: bool = False, dirs: bool = True,
               roots: list[Path] | None = None) -> str | None:
    candidates = [text, *(c for c in re.split(r"[\s'\"`()<>|;&,=]+", text) if c)]
    for cand in dict.fromkeys(candidates):
        if "://" in cand:
            continue
        if roots and _holds(cand, base, roots):
            return f"{cand} (it holds the workspace)"
        if ("/" in cand or "\\" in cand or cand.startswith("~")) and not GLOB.search(cand):
            hit = _guard_dir_hit(cand, base)
            if hit:
                return hit
        low = cand.lower()
        if not (LEASH_MARK.search(low) or GLOB.search(cand) or cand.strip("./") == "" or loose
                or low.endswith(".py")):
            continue
        hit = _leash_path(cand, base, dirs)
        if hit:
            return hit
        name = low.rstrip("/").split("/")[-1]
        if loose and (name in LEASH_NAMES or re.fullmatch(r"settings[^/]*\.json", name)):
            return cand
    return None


def _host(url: str) -> str:
    m = re.match(r"^(?:[a-z][\w+.-]*://)?(?:[^@/]*@)?(\[[^\]]+\]|[^:/?#\s]+)", url.strip(), re.I)
    return m.group(1).lower() if m else ""


def _all_local(urls: list[str]) -> bool:
    hosts = [_host(u) for u in urls]
    return bool(hosts) and all(h in LOCAL_HOSTS or h.endswith(".localhost") for h in hosts)


def _url_like(text: str) -> bool:
    return "://" in text or bool(re.match(r"^(localhost|127\.0\.0\.1|\[::1\]|[\w-]+(\.[\w-]+)+)(:\d+)?(/|$)", text))


# ----------------------------------------------------------------------------- the guard


def _after_options(rest: list[W], values: set[str], positional: int) -> list[W]:
    i = 0
    while i < len(rest):
        t = rest[i].text
        if t == "--":
            i += 1
            break
        if t.startswith("-") and len(t) > 1 and not rest[i].dyn:
            i += 2 if t in values else 1
            continue
        break
    i += positional
    return rest[i:] if i <= len(rest) else []


def _c_option(rest: list[W]) -> list[W] | None:
    """The code word of a `-c CODE` option, also inside a cluster (`-qc`) or as `--command=CODE`."""
    for i, w in enumerate(rest):
        t = w.text
        if t.startswith("--command"):
            return [W(t.split("=", 1)[1], w.dyn)] if "=" in t else rest[i + 1:i + 2]
        if t.startswith("-") and not t.startswith("--") and "c" in t[1:]:
            tail = t[t.index("c", 1) + 1:]
            return [W(tail, w.dyn)] if tail else rest[i + 1:i + 2]
    return None


def _positionals(words: list[W], values: set[str] = frozenset()) -> list[W]:
    out, i = [], 0
    while i < len(words):
        t = words[i].text
        if t.startswith("-") and len(t) > 1:
            i += 2 if (t in values and "=" not in t) else 1
            continue
        out.append(words[i])
        i += 1
    return out


def _operands(rest: list[W], values: set[str]) -> list[W]:
    """The operands of a file command: options and their values left out, everything after `--` kept."""
    out, i = [], 0
    while i < len(rest):
        w = rest[i]
        t = w.text
        if t == "--":
            return out + rest[i + 1:]
        if t.startswith("-") and len(t) > 1 and not w.dyn:
            i += 2 if (t in values and "=" not in t) else 1
            continue
        out.append(w)
        i += 1
    return out


def _option_values(rest: list[W], names: set[str]) -> list[W]:
    """The values of the named options: `-t DIR`, `-tDIR`, `--target-directory DIR` and `--target-directory=DIR`."""
    out, i = [], 0
    while i < len(rest):
        w = rest[i]
        t = w.text
        if t == "--":
            break
        name, eq, val = t.partition("=")
        if name in names and t.startswith("--") and eq:
            out.append(W(val, w.dyn))
        elif t in names:
            if i + 1 < len(rest):
                out.append(rest[i + 1])
            i += 2
            continue
        elif not t.startswith("--") and t[:2] in names and len(t) > 2:
            out.append(W(t[2:], w.dyn))
        i += 1
    return out


def _sed_in_place(rest: list[W]) -> bool:
    for w in rest:
        t = w.text
        if t.startswith("--in-place"):
            return True
        if t.startswith("-") and not t.startswith("--"):
            for ch in t[1:]:
                if ch == "i":
                    return True
                if ch in "efl":
                    break
    return False


def _ps_param(name: str) -> str:
    """A PowerShell parameter name as written (any unambiguous prefix, or an alias) for the ones that name paths."""
    if name in ("lp", "pspath") or (len(name) >= 2 and "literalpath".startswith(name)):
        return "literalpath"
    if name.startswith("pat") or name in ("pa", "fullname") or (len(name) >= 5 and "filepath".startswith(name)):
        return "path"
    if len(name) >= 2 and ("destination".startswith(name) or "destinationpath".startswith(name)):
        return "destination"
    if len(name) >= 2 and "target".startswith(name):
        return "target"
    if len(name) >= 2 and "value".startswith(name):
        return "value"
    if name == "type" or (len(name) >= 2 and "itemtype".startswith(name)):
        return "itemtype"
    if name in ("n", "na", "nam", "name"):
        return "name"
    return name


def _git_split(words: list[W]) -> tuple[str, W | None, list[W], list[str]]:
    """(subcommand, its word, its arguments, unattended problems with git's own options)."""
    key = _key(words[0].text)
    if key.startswith("git-"):
        return key[4:], words[0], words[1:], []
    args, problems, i = words[1:], [], 0
    while i < len(args):
        w = args[i]
        t = w.text
        if not t.startswith("-") or t == "-":
            break
        name, eq, val = t.partition("=")
        if name in GIT_GLOBAL_VALUES:
            value = W(val, w.dyn) if eq else (args[i + 1] if i + 1 < len(args) else W(""))
            i += 1 if eq else 2
            if name in ("-c", "--config-env"):
                config_key = value.text.split("=", 1)[0].lower()
                if value.dyn or not _safe_git_key(config_key):
                    problems.append(f"`git -c {config_key}` (a git setting that can run commands or redirect a push)")
            continue
        if name == "--exec-path" and eq:
            problems.append("`git --exec-path=...`")
        elif name not in GIT_GLOBAL_FLAGS:
            problems.append(f"`git {name}` (a git option this guard does not know)")
        i += 1
    if i >= len(args):
        return "", None, [], problems
    return args[i].text.lower(), args[i], args[i + 1:], problems


def _safe_git_key(key: str) -> bool:
    return key in SAFE_GIT_KEYS or key.startswith(SAFE_GIT_PREFIXES)


def _push_danger(args: list[str]) -> str | None:
    positional, skip = [], False
    for t in args:
        if skip:
            skip = False
            continue
        if t in ("-o", "--push-option", "--repo", "--receive-pack", "--exec"):
            skip = True
            continue
        if t.startswith("--"):
            name = t.split("=", 1)[0]
            if name in ("--force", "--force-with-lease", "--force-if-includes"):
                return "force-push (`git push " + name + "`)"
            if name == "--mirror":
                return "`git push --mirror`"
            if name == "--delete":
                return "deleting a remote branch (`git push --delete`)"
            if name == "--prune":
                return "`git push --prune` (deletes remote branches)"
            continue
        if t.startswith("-") and len(t) > 1:
            for ch in t[1:]:
                if ch == "o":
                    break
                if ch == "f":
                    return "force-push (`git push -f`)"
                if ch == "d":
                    return "deleting a remote branch (`git push -d`)"
            continue
        positional.append(t)
    for ref in positional:
        if ref.startswith("+"):
            return "force-push (a `+refspec`)"
        if ref.startswith(":") and len(ref) > 1:
            return "deleting a remote branch (`:branch`)"
    return None


def _config_write(args: list[str], any_key: bool = False) -> str | None:
    """The git config key a `git config` call writes, or None for a read (and, unless `any_key`, for a write of
    a key that cannot run a command or redirect a push)."""
    found = _config_key(args)
    if found is None:
        return None
    key, safe = found
    return key if any_key or not safe else None


def _config_key(args: list[str]) -> tuple[str, bool] | None:
    """(the key a `git config` call writes, whether that key is harmless), or None for a read."""
    positional, flags, i = [], set(), 0
    while i < len(args):
        t = args[i]
        name = t.split("=", 1)[0]
        if t.startswith("-") and len(t) > 1:
            flags.add(name)
            i += 2 if (name in ("-f", "--file", "--blob", "--type", "--default", "--comment", "--value")
                       and "=" not in t) else 1
            continue
        positional.append(t)
        i += 1
    if positional and positional[0] in ("get", "list"):
        return None
    if positional and positional[0] in ("set", "unset", "rename-section", "remove-section", "edit"):
        key = positional[1].lower() if len(positional) > 1 and positional[0] in ("set", "unset") else positional[0]
        return key, _safe_git_key(key)
    if flags & {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--get-color", "--get-colorbool", "-l",
                "--list"}:
        return None
    if flags & {"-e", "--edit", "--rename-section", "--remove-section"}:
        return "config --edit", False
    if flags & {"--add", "--replace-all", "--unset", "--unset-all"} or len(positional) >= 2:
        key = positional[0].lower() if positional else "config"
        return key, _safe_git_key(key)
    return None


def _path_words(words: list[W]) -> list[W]:
    """Arguments that may name a file: free-text option values (a commit message) are left out."""
    out, skip = [], False
    for w in words[1:]:
        if skip:
            skip = False
            continue
        name = w.text.split("=", 1)[0]
        if name in FREE_TEXT:
            skip = "=" not in w.text
            continue
        if w.text.startswith("-m") and len(w.text) > 2 and not w.text.startswith("--"):
            continue
        out.append(w)
    return out


def _short_flags(args: list[str]) -> str:
    return "".join(t[1:] for t in args if t.startswith("-") and not t.startswith("--") and len(t) > 1)


def _read_only(key: str, words: list[W]) -> bool:
    texts = [w.text for w in words[1:]]
    if key in ("git", "hub") or key.startswith("git-"):
        sub, _, rest, _ = _git_split(words)
        return sub in GIT_READ and not any(w.text.startswith("--output") for w in rest)
    if key not in READ_ONLY:
        return False
    if key == "find":
        return not set(texts) & FIND_WRITES
    if key == "rg":
        return not any(t.startswith("--pre") for t in texts)
    return True


def _git_places(words: list[W]) -> list[tuple[str, W]]:
    """The `-C`, `--git-dir` and `--work-tree` values git gets before its subcommand, in order."""
    if _key(words[0].text).startswith("git-"):
        return []
    out, args, i = [], words[1:], 0
    while i < len(args):
        w = args[i]
        if not w.text.startswith("-") or w.text == "-":
            break
        name, eq, val = w.text.partition("=")
        if name in GIT_GLOBAL_VALUES:
            value = W(val, w.dyn) if eq else (args[i + 1] if i + 1 < len(args) else W(""))
            if name in GIT_PLACES:
                out.append((name, value))
            i += 1 if eq else 2
            continue
        i += 1
    return out


def _stored_data(key: str, words: list[W]) -> tuple[str, str] | None:
    """(what, why) when a cloud or container command deletes stored data: a bucket, objects, a volume."""
    if key == "buildah":
        return None
    if key in DOCKERS:
        pos = [w.text.lower() for w in _positionals(words[1:], DOCKER_VALUES)]
        flags = {w.text.lower().split("=", 1)[0] for w in words[1:] if w.text.startswith("-")}
        if pos[:1] == ["volume"] and pos[1:2] and pos[1] in ("rm", "remove", "prune"):
            return f"`{key} volume {pos[1]}`", "deletes volumes"
        if pos[:2] == ["system", "prune"]:
            return f"`{key} system prune`", "deletes containers, images and volumes"
        compose = key.endswith("-compose") or pos[:1] == ["compose"]
        if compose and "down" in pos[:2] and flags & {"-v", "--volumes"}:
            return f"`{key}{'' if key.endswith('-compose') else ' compose'} down --volumes`", "deletes volumes"
        return None
    pos = [w.text.lower() for w in _positionals(words[1:], {"-h", "-i", "-o", "-u"} if key == "gsutil"
                                                else CLOUD_VALUES)]
    a, b, c = (pos + ["", "", ""])[:3]
    if key == "aws" and ((a == "s3" and b in ("rm", "rb")) or (a == "s3api" and b.startswith("delete-"))):
        return f"`aws {a} {b}`", "deletes stored objects or buckets"
    if key == "gsutil" and a in ("rm", "rb"):
        return f"`gsutil {a}`", "deletes stored objects or buckets"
    if key == "gcloud" and a == "storage" and (b == "rm" or c == "delete"):
        return f"`gcloud storage {b if b == 'rm' else b + ' delete'}`", "deletes stored objects or buckets"
    if key == "az" and a == "storage" and any(p.startswith("delete") for p in pos[1:]):
        return "`az storage ... delete`", "deletes stored data"
    if key in ("kubectl", "oc") and a == "delete" and {
            part for p in pos[1:] for part in re.split(r"[/,]", p) if part} & KUBE_VOLUMES:
        return f"`{key} delete` of a volume or namespace", "deletes stored data"
    return None


def _sql_deletes(texts: list[str], mongo: bool) -> list[tuple[str, str | None]]:
    """(what, effect to note with a person watching, or None) for each data delete the client is sent."""
    found: list[tuple[str, str | None]] = []
    if mongo:
        for label, pattern in MONGO_DELETES:
            if any(pattern.search(t) for t in texts):
                found.append((label, "deletes stored data"))
        return found
    if any(SQL_DROP.search(t) for t in texts):
        found.append(("SQL `DROP`", None))
    if any(SQL_TRUNCATE.search(t) for t in texts):
        found.append(("SQL `TRUNCATE`", None))
    if any(SQL_DELETE.search(s) and not SQL_WHERE.search(s) for t in texts for s in t.split(";")):
        found.append(("SQL `DELETE` without `WHERE`", "deletes every row of its table"))
    return found


class _Guard:
    def __init__(self, unattended_mode: bool, workspace: Path | None, base: Path, data: dict | None = None) -> None:
        self.u = unattended_mode
        self.ws = workspace
        self.base = base
        self.data = data or {}
        self.cwd: Path | None = base
        self.blocks: list[str] = []
        self.notes: list[str] = []
        self.depth = 0
        self.vars: dict[str, str] = {}
        self.dirs: list[Path | None] = []  # pushd's stack, so a popd lands somewhere known
        self.raw = ""
        self.find_roots: list[W] | None = None  # what `{}` stands for inside `find -exec`

    @functools.cached_property
    def where(self) -> tuple[list[str], list[str]]:
        """(the run's own root, the main workspace it was cut from), read once per call when needed."""
        return _run_root(self.data, self.ws)

    # verdicts ---------------------------------------------------------------
    def refuse(self, action: str) -> None:
        """Refused only while unattended."""
        if not self.u or self.blocks:
            return
        message = unattended.refusal(self.ws, action) or (
            f"{action} is refused in an unattended run: a person takes this step - "
            "`loop pending list` shows what waits for one")
        if "loop pending" not in action:  # refusing an approval or a reject: there is nothing to park
            # The guard stops the call before it runs, so nothing was parked: the agent parks the step if the
            # run needs it (.loop/run-brief/unattended.md says how).
            message += "; nothing was parked - if the run needs this step, park it with `loop pending park`"
        self.blocks.append(f"Loop guard: {message}")

    def stop(self, action: str) -> None:
        """Refused with a person watching too: they cannot undo it from their own machine."""
        if self.u:
            self.refuse(action)
        elif not self.blocks:
            self.blocks.append(f"Loop guard: {action} is refused - force-pushes, remote branch deletes and history "
                               "rewrites are left to a person; run it yourself outside the agent if you mean it")

    def note(self, what: str, effect: str = "deletes in bulk") -> None:
        self.notes.append(f"Loop guard: note - {what} {effect}; check the target before relying on the result")

    def contain(self, word: W, what: str, base: Path | None, *, literal: bool = False, temp_ok: bool = True,
                mode: str = "bash") -> None:
        """Unattended: a write lands inside the run's own worktree, or in the OS temp folder."""
        if not self.u or self.blocks:
            return
        target = self._place(word, base, literal=literal, mode=mode)
        if target is None:
            where = "a path" if word.dyn else f"{_shown(word)}, a path"
            self.refuse(f"{what} {where} the guard cannot resolve before it runs")
        elif self._outside(target, temp_ok):
            self.refuse(f"{what} {_shown(word)} outside the run's worktree")

    def _outside(self, target: str, temp_ok: bool) -> bool:
        roots, mains = self.where
        for form in _forms(target):
            if _inside(form, roots):
                continue
            if temp_ok and _inside(form, _temp_dirs()) and not _inside(form, mains):
                continue
            return True
        return False

    def _place(self, word: W, base: Path | None, *, literal: bool = False, mode: str = "bash") -> str | None:
        """The absolute path `word` names from `base`; None when it cannot be known before the command runs."""
        text = word.text
        if not literal:
            if self.cwd:
                text = re.sub(r"\$\(\s*pwd\s*\)|`\s*pwd\s*`", lambda _m: str(self.cwd).replace("\\", "/"), text)
            elif re.search(r"\$\{?pwd\b", text, re.I):
                return None
            known = {"home": str(Path.home()), **({"pwd": str(self.cwd)} if self.cwd else {}), **self.vars}
            if mode == "cmd":
                text = re.sub(r"%(\w+)%", lambda m: os.environ.get(m.group(1), m.group(0)), text)
            else:
                if mode == "ps":
                    text = re.sub(r"(?i)\$env:(\w+)", lambda m: os.environ.get(m.group(1), m.group(0)), text)
                # bash reads the environment; a PowerShell `$name` is its own variable, known only if set here
                env = os.environ if mode == "bash" else {}
                text = re.sub(r"\$\{?(\w+)\}?",
                              lambda m: known.get(m.group(1).lower()) or env.get(m.group(1), m.group(0)), text)
                text = os.path.expanduser(text)
            unknown = r"[$`]|%\w+%" if mode == "cmd" else r"[$`]"
            if re.search(unknown, text) or (word.dyn and GLOB.search(text)):
                return None
        else:
            # an edit tool's path is taken as written; `~` is read as the home folder so it is not a relative path
            text = os.path.expanduser(text)
        text = text.replace("\\", "/")
        if os.name == "nt" and not literal and mode == "bash":
            # what the agent's POSIX shell means by `/c/...` and `/tmp/...`
            drive = re.match(r"^(?:/cygdrive)?/([a-zA-Z])(/|$)", text)
            if drive:
                text = f"{drive.group(1)}:/{text[drive.end():]}"
            elif re.match(r"^/tmp(/|$)", text):
                import tempfile

                text = tempfile.gettempdir().replace("\\", "/") + text[4:]
        path = Path(text)
        if not path.is_absolute():
            if base is None:
                return None
            path = Path(base) / text
        return os.path.normpath(str(path))

    def leash(self, word: W, verb: str, *, dirs: bool = True, deleting: bool = False) -> None:
        if not self.u or self.blocks:
            return
        text = word.text
        known = {"home": str(Path.home()), **({"pwd": str(self.cwd)} if self.cwd else {}), **self.vars}
        if self.cwd:
            text = re.sub(r"\$\(\s*pwd\s*\)|`\s*pwd\s*`", lambda _m: str(self.cwd).replace("\\", "/"), text)
        if "$" in text:
            text = re.sub(r"\$\{?(\w+)\}?", lambda m: known.get(m.group(1).lower(), m.group(0)), text)
        roots = [r for r in (self.base, self.ws, self.cwd) if r] if deleting else None
        hit = _leash_hit(text, self.cwd or self.base, loose=self.cwd is None, dirs=dirs, roots=roots)
        if hit:
            self.refuse(f"{verb} {hit}" + ("" if hit.endswith(")") else " (it leashes unattended runs)"))

    # entry points -----------------------------------------------------------
    def run(self, data: dict) -> None:
        tool = hook_io.tool_name(data)
        low = tool.lower()
        tool_input = _tool_input(data)
        if low.startswith(("mcp__", "mcp:", "mcp_")):
            self.mcp(tool)
            return
        if low in EDIT_TOOLS:
            self.edit(data, tool_input)
            return
        if low in READ_TOOLS:
            return
        argv = tool_input.get("command")
        if isinstance(argv, list):
            self.argv([W(str(x)) for x in argv], "bash")
        else:
            text = hook_io.command_text(data)
            if text.strip():
                if low == "bash":
                    modes = ("bash",)
                elif low in ("powershell", "pwsh"):
                    modes = ("ps",)
                else:
                    modes = ("bash", "ps") if os.name == "nt" else ("bash",)
                self.shell(text, modes)
        if hook_io.file_path(data) and low not in ("bash", "powershell", "pwsh"):
            self.edit(data, tool_input)

    def mcp(self, tool: str) -> None:
        action = tool.split("__")[-1] if "__" in tool else tool.split(":")[-1]
        spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", action)
        words = [p for p in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if p]
        if words and words[0] in MCP_READ and not set(words) & MCP_WRITE:
            return
        self.refuse(f"the MCP tool `{tool}`")

    def edit(self, data: dict, tool_input: dict) -> None:
        if not self.u:
            return
        targets = [hook_io.file_path(data)]
        for text in _strings(tool_input):
            targets += [next(g for g in m.groups() if g).strip() for m in PATCH_HEADER.finditer(text)]
        for target in filter(None, targets):
            self.leash(W(target), "editing")
            self.contain(W(target), "editing", self.base, literal=True)

    def shell(self, text: str, modes: tuple[str, ...]) -> None:
        self.raw = text
        if re.search(r"(?i)\bdrop\s+(table|database|schema)\b", text):
            self.note("DROP TABLE/DATABASE")
        if re.search(r"(?i)\btruncate\s+table\b|\bTRUNCATE\s+[A-Za-z_\"`]", text):
            self.note("TRUNCATE")
        failures = []
        for mode in modes:
            self.cwd, self.dirs = self.base, []
            try:
                self.text(text, mode)
            except ParseError as exc:
                failures.append(exc)
        if len(failures) == len(modes):
            raise failures[0]

    def text(self, text: str, mode: str) -> None:
        if self.depth >= MAX_DEPTH:
            raise ParseError("commands nested too deeply")
        self.depth += 1
        try:
            if mode == "ps":
                text = text.translate(PS_TRANSLATE)
            for cmd in _Parser(text, mode, self.depth).parse():
                self.command(cmd, mode)
        finally:
            self.depth -= 1

    def command(self, cmd: Cmd, mode: str) -> None:
        for op, target in cmd.redirects:
            if NET_REDIRECT.match(target.text):
                self.refuse("a network connection through /dev/tcp")
            if op in WRITE_REDIRECTS and not re.fullmatch(r"\d+|-", target.text):
                self.leash(target, "writing")
                if not DEVICES.match(target.text):
                    self.contain(target, "writing to", self.cwd, mode=mode)
        self.argv(cmd.words, mode, cmd)

    # one command ------------------------------------------------------------
    def argv(self, words: list[W], mode: str, cmd: Cmd | None = None, head: bool = True) -> None:
        words = self._prefix(words, mode)
        if not words:
            return
        first = words[0]
        if first.dyn:
            if mode == "ps" and not (cmd and cmd.call):
                if len(words) > 2 and words[1].text in PS_ASSIGN:
                    self._ps_assign(first, words[2:], mode)
                return
            self.refuse("running a command whose name is only known at run time")
            return
        key = _key(first.text)
        if head and cmd is not None:
            self._cd(key, words)
        inner = self._unwrap(key, words, mode, cmd)
        if inner is not None:
            if inner:
                self.argv(inner, mode, cmd, head)
            return
        self._family(key, words, mode, cmd, head)
        if self.u and head:
            if not _read_only(key, words) and key != "loop":
                dirs = key in DIR_MUTATORS or bool(INTERP.match(key))
                for word in _path_words(words):
                    self.leash(word, "writing to", dirs=dirs, deleting=key in DELETERS)
            if key == "tee":
                for word in _positionals(words[1:]):
                    if not DEVICES.match(word.text):
                        self.contain(word, "writing to", self.cwd, mode=mode)
            self._writes(key, words, mode)
            if key not in NEVER_EXEC and not self._loop_entry(key, words):
                self._suffix(words, mode)

    def _loop_entry(self, key: str, words: list[W]) -> bool:
        """`python .../loop_cli.py` and `./loop_cli.py` are `loop`, which never runs its arguments.

        The mapped `loop` call is still judged (approve, merge, schedule on, a nested run); only the
        scan for commands hidden in arguments is skipped, as for `loop` itself, so the text of a
        parked step (`loop pending park --command "git push ..."`) is not read as run.
        """
        if _loop_script(words[0].text) is not None:
            return not words[0].dyn
        if not (key.startswith(("python", "pypy")) or key == "py"):
            return False
        codes, module, positional = self._interp_args(key, words[1:])
        if codes:
            return False
        if module is not None:
            return not module.dyn and any(part in LOOP_SCRIPTS for part in module.text.lower().split("."))
        return bool(positional) and not positional[0].dyn and _loop_script(positional[0].text) is not None

    def _suffix(self, words: list[W], mode: str) -> None:
        """An unknown program may run its arguments: a guarded command among them is checked as if run."""
        for idx in range(1, len(words)):
            word = words[idx]
            if word.dyn:
                continue
            if _guarded(_key(word.text)):
                self.argv(words[idx:], mode, None, head=False)
            head = word.text.split(None, 1)
            if len(head) == 2 and _guarded(_key(head[0])):
                try:
                    self.text(word.text, "bash")
                except ParseError:
                    pass

    def _prefix(self, words: list[W], mode: str) -> list[W]:
        i = 0
        while i < len(words):
            w = words[i]
            t, low = w.text, w.text.lower()
            if mode == "bash":
                m = ASSIGN.match(t)
                if m:
                    self._assignment(m.group(1), t[m.end():], w.dyn)
                    i += 1
                    continue
                if not w.quoted and t in BASH_KEYWORDS:
                    i += 1
                    continue
                if not w.quoted and t in ("for", "select", "case"):
                    return []
                if not w.quoted and t == "function":
                    i += 2
                    continue
            elif mode == "ps":
                if not w.quoted and low in PS_KEYWORDS:
                    i += 1
                    continue
                if not w.quoted and low in ("function", "filter", "workflow", "configuration"):
                    i += 2
                    continue
                if not w.quoted and low in ("foreach", "for", "while", "switch", "until"):
                    return []
            elif mode == "cmd":
                if low == "for":
                    texts = [x.text.lower() for x in words]
                    return words[texts.index("do") + 1:] if "do" in texts else []
                if low == "if":
                    return self._cmd_if(words[i + 1:])
                if low == "else":
                    i += 1
                    continue
            break
        return words[i:]

    @staticmethod
    def _cmd_if(rest: list[W]) -> list[W]:
        i = 0
        while i < len(rest) and rest[i].text.lower() in ("/i", "not"):
            i += 1
        if i < len(rest) and rest[i].text.lower() in ("exist", "defined", "errorlevel", "cmdextversion"):
            return rest[i + 2:]
        if i + 2 < len(rest) and rest[i + 1].text.lower() in ("equ", "neq", "lss", "leq", "gtr", "geq"):
            return rest[i + 3:]
        return rest[i + 1:]

    def _assignment(self, name: str, value: str, dyn: bool) -> None:
        if not dyn:
            self.vars[name.lower()] = value
        name = name.upper()
        if name in CMD_VARS:
            if dyn:
                self.refuse(f"setting {name} from a value only known at run time")
            self.text(value, "bash")
        elif name in ENV_REFUSED or name.startswith("GIT_CONFIG"):
            self.refuse(f"setting {name}")
        elif name in GIT_PLACE_VARS:
            self.contain(W(value, dyn), f"setting {name} to", self.cwd, temp_ok=False)

    def _ps_assign(self, target: W, rest: list[W], mode: str) -> None:
        m = re.match(r"(?i)^\$env:(\w+)$", target.text)
        if m:
            self._assignment(m.group(1), " ".join(w.text for w in rest), any(w.dyn for w in rest))
            return
        name = re.match(r"^\$(\w+)$", target.text)
        if name and len(rest) == 1 and rest[0].quoted and not rest[0].dyn:
            self.vars[name.group(1).lower()] = rest[0].text
            return
        self.argv(rest, mode, None, head=True)

    def _cd(self, key: str, words: list[W]) -> None:
        if key not in CD_KEYS:
            return
        if key in ("popd", "pop-location"):
            self.cwd = self.dirs.pop() if self.dirs else None
            return
        if key in ("pushd", "push-location"):
            self.dirs.append(self.cwd)
        args = [w for w in words[1:] if not (w.text.startswith("-") and w.text != "-")]
        if not args:
            self.cwd = Path.home()
            return
        target = args[0]
        if target.dyn or target.text == "-":
            self.cwd = None
            return
        text = os.path.expanduser(target.text).replace("\\", "/")
        if os.name == "nt":
            m = re.match(r"^/([a-zA-Z])(/|$)", text)
            if m:
                text = f"{m.group(1)}:/{text[m.end():]}"
        if Path(text).is_absolute():
            self.cwd = Path(os.path.normpath(text))
        elif self.cwd is not None:
            self.cwd = Path(os.path.normpath(str(self.cwd / text)))

    # wrappers ---------------------------------------------------------------
    def _unwrap(self, key: str, words: list[W], mode: str, cmd: Cmd | None) -> list[W] | None:
        """The command a wrapper runs; [] when handled here; None when `key` is not a wrapper."""
        rest = words[1:]
        texts = [w.text for w in rest]
        if key in SIMPLE_WRAPPERS:
            values, positional = SIMPLE_WRAPPERS[key]
            if key == "wsl" and any(t in ("-e", "--exec") for t in texts):
                return rest[[t in ("-e", "--exec") for t in texts].index(True) + 1:]
            return _after_options(rest, values, positional)
        if key == "env":
            return self._env(rest)
        if key == "command":
            return [] if any(t in ("-v", "-V") for t in texts[:2]) else _after_options(rest, set(), 0)
        if key in ("xargs", "parallel"):
            return self._xargs(key, rest)
        if key == "watch":
            inner = _after_options(rest, {"-n", "--interval", "-d", "--differences", "-q", "--equexit"}, 0)
            self._code(inner, "bash", "running a watched command only known at run time")
            return []
        if key in ("flock", "su", "runuser", "script"):
            code = _c_option(rest)
            if code is not None:
                self._code(code, "bash", f"`{key} -c` with code only known at run time")
                return []
            if key == "flock":
                return _after_options(rest, {"-w", "--timeout", "-E", "--conflict-exit-code"}, 1)
        if key in ("npx", "bunx", "pnpx", "uvx"):
            if "-c" in texts or "--call" in texts:
                idx = texts.index("-c") if "-c" in texts else texts.index("--call")
                self._code(rest[idx + 1:idx + 2], "bash", f"{key} -c with code only known at run time")
                return []
            return _after_options(rest, {"-p", "--package", "--registry", "--cache", "--userconfig", "--from",
                                         "--with", "--python"}, 0)
        if key in ("start-process", "saps") or (key == "start" and mode == "ps"):
            return self._start(key, rest, mode)
        if key == "start":
            inner = [w for w in rest if not w.text.startswith("/")]
            if len(inner) > 1 and inner[0].quoted:
                inner = inner[1:]
            return inner
        if key in DASHDASH:
            if "--" in texts:
                return rest[texts.index("--") + 1:]
            if key == "cross-env":
                return [w for w in rest if not ASSIGN.match(w.text)]
            return None
        if key == "eval":
            self._eval(rest, "bash", cmd)
            return []
        if key in ("iex", "invoke-expression"):
            self._eval(rest, "ps", cmd)
            return []
        if key in ("source", "."):
            if rest:
                self._script(rest[0], rest[1:], mode)
            return []
        if key == "trap":
            self._code(rest[:1], "bash", "a trap with code only known at run time")
            return []
        if key in ("alias", "doskey", "set-alias", "sal", "new-alias", "nal"):
            self._alias(key, rest, mode)
            return []
        return None

    def _env(self, rest: list[W]) -> list[W]:
        i = 0
        while i < len(rest):
            w = rest[i]
            t = w.text
            if t == "--":
                i += 1
                break
            if t in ("-S", "--split-string") or (t.startswith("-S") and len(t) > 2) or t.startswith("--split-string="):
                value = rest[i + 1:i + 2] if t in ("-S", "--split-string") else [W(t.split("=", 1)[-1] if "=" in t
                                                                                     else t[2:], w.dyn)]
                tail = rest[i + 2:] if t in ("-S", "--split-string") else rest[i + 1:]
                self._code(value + tail, "bash", "env -S with code only known at run time")
                return []
            if t in ("-u", "--unset", "-C", "--chdir"):
                i += 2
                continue
            if t.startswith("-") and len(t) > 1:
                i += 1
                continue
            m = ASSIGN.match(t)
            if m:
                self._assignment(m.group(1), t[m.end():], w.dyn)
                i += 1
                continue
            break
        return rest[i:]

    def _xargs(self, key: str, rest: list[W]) -> list[W]:
        values = {"-a", "-d", "-E", "-L", "-n", "-P", "-s", "--arg-file", "--delimiter", "--eof", "--max-lines",
                  "--max-args", "--max-procs", "--max-chars", "--process-slot-var", "-j", "--jobs", "-S",
                  "--sshlogin", "--joblog", "--colsep", "-C", "--results", "--tmpdir", "--workdir", "--wd", "-N"}
        replace, i = None, 0
        while i < len(rest):
            t = rest[i].text
            if t == "--":
                i += 1
                break
            if not t.startswith("-") or len(t) == 1:
                break
            if t in ("-I", "--replace") and i + 1 < len(rest):
                replace = rest[i + 1].text
                i += 2
                continue
            if t.startswith("-I"):
                replace = t[2:]
            elif t == "-i" or t.startswith("--replace="):
                replace = t.split("=", 1)[1] if "=" in t else "{}"
            i += 2 if t in values else 1
        inner = rest[i:]
        if key == "parallel":
            texts = [w.text for w in inner]
            cut = next((j for j, t in enumerate(texts) if t in (":::", "::::", ":::+", "::::+")), len(inner))
            inner = inner[:cut]
            replace = replace or "{"
        if not inner:
            return []
        if replace:
            inner = [W(w.text, w.dyn or replace in w.text, w.quoted) for w in inner]
        return [*inner, W("{input}", dyn=True)]

    def _start(self, key: str, rest: list[W], mode: str) -> list[W]:
        exe, args, i = None, [], 0
        while i < len(rest):
            w = rest[i]
            low = w.text.lower()
            if low.startswith("-") and len(low) > 1:
                name = low.lstrip("-").split(":")[0]
                value = rest[i + 1] if i + 1 < len(rest) else None
                if name and "filepath".startswith(name) and len(name) >= 2 or name == "path":
                    exe = value
                elif name and ("argumentlist".startswith(name) or name == "args") and value is not None:
                    args.append(value)
                elif name in ("workingdirectory", "wd", "verb", "windowstyle", "credential", "environment",
                              "redirectstandardinput", "redirectstandardoutput", "redirectstandarderror"):
                    pass
                else:
                    i += 1
                    continue
                i += 2
                continue
            if low.startswith("/"):
                i += 1
                continue
            if exe is None:
                exe = w
            else:
                args.append(w)
            i += 1
        if exe is None:
            return []
        pieces = [W(p, w.dyn) for w in args for p in re.split(r"[,\s]+", w.text) if p]
        return [exe, *pieces]

    def _code(self, words: list[W], mode: str, dynamic: str) -> None:
        """Check `words` joined as code for `mode`; refuse when part of it is only known at run time."""
        if not words:
            return
        if any(w.dyn for w in words):
            self.refuse(dynamic)
        self.text(" ".join(w.text for w in words), mode)

    def _eval(self, rest: list[W], mode: str, cmd: Cmd | None) -> None:
        if not rest:
            if cmd is not None and cmd.piped:
                self.refuse("piping text into an evaluator")
            return
        self._code(rest, mode, "evaluating code only known at run time")

    def _alias(self, key: str, rest: list[W], mode: str) -> None:
        for w in rest:
            t = w.text
            if t.startswith("-"):
                continue
            if "=" in t:
                value = t.split("=", 1)[1]
            elif key in ("set-alias", "sal", "new-alias", "nal"):
                value = t
            else:
                continue
            first = value.strip().split()[0] if value.strip() else ""
            if first and _guarded(_key(first)):
                self.refuse(f"an alias for `{first}`")
            if value.strip():
                self.text(value, "bash" if key == "alias" else mode)

    def _script(self, word: W, rest: list[W], mode: str) -> None:
        """A script file runs out of sight; judge it by its name and map Loop's own entry points."""
        if word.dyn:
            self.refuse("running a script whose path is only known at run time")
            return
        if STREAM.match(word.text):
            self.refuse("running code read from a stream")
            return
        mapped = _loop_script(word.text)
        if mapped is not None:
            self.argv([W("loop"), *map(W, mapped), *rest], mode, None, True)
            return
        if _parts(_stem(word.text)) & SHIP:
            self.refuse(f"running `{word.text}` (a deploy or publish script)")

    # families ---------------------------------------------------------------
    def _family(self, key: str, words: list[W], mode: str, cmd: Cmd | None, head: bool) -> None:
        if key in ("git", "hub") or key.startswith("git-"):
            self._git(words, mode)
        elif key in ("gh", "glab"):
            self._gh(words)
        elif key == "loop":
            self._loop(words)
        elif _loop_script(words[0].text) is not None:
            self._script(words[0], words[1:], mode)
        elif key in SHELLS:
            self._shell(words, cmd, head)
        elif key in PWSH:
            self._pwsh(words, cmd)
        elif key == "cmd":
            self._cmd(words, cmd)
        elif INTERP.match(key):
            if key == "bun":
                self._npm(key, words, mode)
            if key in ("sed", "gsed"):
                self._sed_note(key, words, mode)
            self._interp(key, words, mode, cmd, head)
        elif key in CLOUD:
            self._stored(key, words)
            self._cloud(key, words, head)
        elif key in NPM_LIKE:
            self._npm(key, words, mode)
        elif key in PUBLISHERS:
            self._publisher(key, words, mode)
        elif key in RELEASE_TOOLS:
            if not {w.text for w in words[1:]} & {"--dry-run", "-d", "--help", "-h", "--version", "-v"}:
                self.refuse(f"`{key}` (publishes a release)")
        elif key in DOCKERS:
            self._stored(key, words)
            self._docker(key, words)
        elif key in REGISTRY_TOOLS:
            if {w.text.lower() for w in _positionals(words[1:])} & REGISTRY_WRITES:
                self.refuse(f"`{key}` writing to a registry")
        elif key in RUNNERS:
            self._runner(key, words)
        elif key in HTTP_TOOLS:
            self._http(key, words, mode)
        elif key in REMOTE_TOOLS:
            self._remote(key, words)
        elif key in MAILERS:
            if not {w.text for w in words[1:]} & {"--help", "-V", "--version"}:
                self.refuse(f"`{key}` (sends a message to a person)")
        elif key in SCHEDULERS:
            allowed = SCHEDULERS[key]
            if not (allowed and {w.text.lower() for w in words[1:2]} & allowed):
                self.refuse(f"`{key}` (starts work that outlives the run, out of the guard's sight)")
        elif key in COPY_TOOLS:
            self._copy(key, words)
        elif key in AGENT_CLIS:
            if not (words[1:] and {w.text for w in words[1:]} <= AGENT_SAFE):
                self.refuse(f"`{key}` (another coding agent, which starts with settings, hooks and permissions of "
                            "its own)")
        elif re.fullmatch(r"pip3?(?:\.\d+)?", key):
            self._pip(words[0], words[1:])
        elif key in ("export", "declare", "typeset", "local", "readonly") or (key in ("set", "setx")
                                                                              and mode == "cmd"):
            for w in words[1:]:
                m = ASSIGN.match(w.text)
                if m:
                    self._assignment(m.group(1), w.text[m.end():], w.dyn)
        elif key == "find":
            self._find(words, mode)
        elif key in ("rm", "remove-item", "ri", "del", "erase", "rd", "rmdir"):
            self._rm_note(key, words, mode)
        elif key in ("invoke-command", "icm"):
            if {w.text.lower().split(":")[0] for w in words[1:]} & {"-computername", "-cn", "-session",
                                                                     "-hostname", "-vmname"}:
                self.refuse("`Invoke-Command` on another machine")
        elif key in SQL_CLIENTS:
            self._sql(key, words, cmd)
        elif key in DB_DROPPERS:
            self._dropper(key, words)
        elif head:
            self._script(words[0], words[1:], mode)

    def _git(self, words: list[W], mode: str) -> None:
        sub, sub_word, rest, problems = _git_split(words)
        for problem in problems:
            self.refuse(problem)
        if sub_word is None:
            return
        if sub_word.dyn:
            self.refuse("a git subcommand only known at run time")
            return
        texts = [w.text for w in rest]
        lows = [t.lower() for t in texts]
        pos = [w.text.lower() for w in _positionals(rest)]
        if sub in ("push", "send-pack", "http-push"):
            danger = _push_danger(texts)
            if danger:
                self.stop(danger)
        if sub in ("filter-branch", "filter-repo"):
            self.stop(f"`git {sub}` (rewrites history)")
        if sub == "replace" and not (not texts or set(lows) <= {"-l", "--list"} or lows[0].startswith("--format")):
            self.stop("`git replace` (rewrites history as others see it)")
        shorts = _short_flags(texts)
        if sub == "clean" and ("f" in shorts or "--force" in lows) and set(shorts) & set("dxX"):
            self.note("`git clean -fdx`")
        if sub == "reset" and "--hard" in lows:
            self.note("`git reset --hard`")
        if sub == "branch" and ("D" in shorts or ({"--delete", "-d"} & set(lows) and "--force" in lows)):
            self.note("`git branch -D`")
        if sub == "stash" and pos[:1] in (["clear"], ["drop"]):
            self.note(f"`git stash {pos[0]}`")
        if not self.u:
            return
        if sub in GIT_NEVER or sub.startswith(("remote-", "credential")):
            self.refuse(f"`git {sub}`")
        elif sub not in GIT_KNOWN:
            self.refuse(f"`git {sub}` (not a git command this guard knows; an alias can run anything)")
        if any(t.split("=", 1)[0] in ("--force", "--force-with-lease", "--force-if-includes") for t in lows):
            self.refuse(f"`git {sub} --force`")
        if sub == "branch" and (set(shorts) & set("fDMCm") or {"--move", "--copy"} & set(lows)):
            self.refuse("`git branch` forcing, moving or deleting a branch (branches are shared with the person's "
                        "checkout)")
        if sub == "tag" and (set(shorts) & set("fd") or "--delete" in lows):
            self.refuse("`git tag` moving or deleting a tag the person's checkout shares")
        if sub == "stash" and pos[:1] == ["clear"]:
            self.refuse("`git stash clear` (the stash list is shared with the person's checkout)")
        if sub in ("checkout", "switch") and (set(shorts) & set("BC") or "--force-create" in lows):
            self.refuse(f"`git {sub}` resetting an existing branch")
        if sub == "remote" and pos[:1] and pos[0] in REMOTE_WRITES:
            self.refuse(f"`git remote {pos[0]}` (changes where a push goes)")
        if sub == "config":
            # Any key, any scope: --global and --system reach past the run, --file anywhere, and the local
            # .git/config is shared by every worktree. `git -c key=value <command>` sets one for one command.
            written = _config_write(texts, any_key=True)
            if written:
                self.refuse(f"`git config` writing {written} (git config outlives the run and is shared with the "
                            "person's checkout; use `git -c key=value` for one command)")
        if sub == "reflog" and pos[:1] and pos[0] in ("expire", "delete", "drop"):
            self.refuse(f"`git reflog {pos[0]}`")
        if sub in ("fetch", "pull", "clone", "ls-remote", "archive", "submodule") and any(
                t.startswith(("--upload-pack", "--receive-pack", "--exec")) for t in lows):
            self.refuse(f"`git {sub}` with a transport command")
        if sub == "clone" and "-u" in texts:
            self.refuse("`git clone -u` (runs a transport command)")
        for i, t in enumerate(texts):
            if sub in ("clone", "submodule") and (t in ("-c", "--config") or t.startswith("--config=")):
                value = t.split("=", 1)[1] if "=" in t else (texts[i + 1] if i + 1 < len(texts) else "")
                if not _safe_git_key(value.split("=", 1)[0].lower()):
                    self.refuse(f"`git {sub} --config {value.split('=', 1)[0]}`")
        if sub == "archive" and any(t.startswith("--remote") for t in lows):
            self.refuse("`git archive --remote`")
        if sub == "grep" and any(t.startswith(("-O", "--open-files-in-pager")) for t in texts):
            self.refuse("`git grep -O` (runs a pager command)")
        if sub == "lfs" and pos[:1] and pos[0] in ("push", "lock", "unlock"):
            self.refuse(f"`git lfs {pos[0]}`")
        if sub == "subtree" and "push" in pos:
            self.refuse("`git subtree push`")
        if sub == "submodule" and "foreach" in pos:
            idx = lows.index("foreach")
            code = [w for w in rest[idx + 1:] if w.text not in ("--recursive", "-q", "--quiet")]
            self._code(code, "bash", "`git submodule foreach` with code only known at run time")
        if sub == "bisect" and pos[:1] == ["run"]:
            self.argv(rest[lows.index("run") + 1:], mode, None, True)
        for opt in ("-x", "--exec", "--extcmd"):
            if sub in ("rebase", "difftool") and opt in texts and texts.index(opt) + 1 < len(rest):
                self._code([rest[texts.index(opt) + 1]], "bash", f"`git {sub} {opt}` with code only known at run time")
        for t in texts:
            if sub in ("rebase", "difftool") and t.startswith(("--exec=", "--extcmd=")):
                self.text(t.split("=", 1)[1], "bash")
        self._git_where(words, mode)

    def _git_where(self, words: list[W], mode: str) -> None:
        """Git acts on the run's own worktree: `-C`, `--git-dir`, `--work-tree`, or a `cd` out of it are refused."""
        places = _git_places(words)
        base = self.cwd
        for name, value in places:
            target = self._place(value, base, mode=mode)
            if target is None:
                self.refuse(f"`git {name}` with a path the guard cannot resolve before it runs")
                return
            if self._outside(target, temp_ok=False):
                self.refuse(f"`git {name}` pointing outside the run's worktree")
                return
            if name == "-C":
                base = Path(target)
        if all(name != "-C" for name, _ in places) and self.cwd is not None and self._outside(str(self.cwd), False):
            self.refuse("git run from a folder outside the run's worktree")

    def _gh(self, words: list[W]) -> None:
        if not self.u:
            return
        args, pos, i = words[1:], [], 0
        while i < len(args) and len(pos) < 2:
            t = args[i].text
            if t in ("-R", "--repo", "--hostname"):
                i += 2
                continue
            if not t.startswith("-"):
                pos.append(args[i])
            i += 1
        if not pos:
            return
        if any(w.dyn for w in pos):
            self.refuse("a `gh` command only known at run time")
            return
        top = pos[0].text.lower()
        sub = pos[1].text.lower() if len(pos) > 1 else ""
        if top == "api":
            self._gh_api(args)
        elif top in GH_ANY:
            return
        elif top not in GH_READ:
            self.refuse(f"`gh {top}` (not a read this guard knows)")
        elif sub and sub not in GH_READ[top]:
            self.refuse(f"`gh {top} {sub}`")
        elif not sub and not GH_READ[top]:
            self.refuse(f"`gh {top}`")

    def _gh_api(self, args: list[W]) -> None:
        method, fields, i = "GET", False, 0
        while i < len(args):
            w = args[i]
            t = w.text
            if t in ("-X", "--method"):
                nxt = args[i + 1] if i + 1 < len(args) else W("")
                method = "?" if nxt.dyn else nxt.text.upper()
                i += 2
                continue
            if t.startswith("--method="):
                method = t.split("=", 1)[1].upper()
            elif t.startswith("-X") and len(t) > 2:
                method = t[2:].upper()
            elif t.startswith(("--field", "--raw-field", "--input")) or (t[:2] in ("-f", "-F") and len(t) >= 2):
                fields = True
            i += 1
        if method not in ("GET", "HEAD") or fields:
            self.refuse(f"`gh api` {'sending fields' if fields else 'with method ' + method}")

    def _loop(self, words: list[W]) -> None:
        if not self.u:
            return
        pos, i = [], 1
        while i < len(words):
            t = words[i].text
            # argparse takes any unambiguous prefix of --workspace, so `--work x` is the same option
            if len(t) >= 3 and "--workspace".startswith(t):
                i += 2
                continue
            if not t.startswith("-"):
                pos.append(words[i])
            i += 1
        if not pos:
            return
        if pos[0].dyn:
            self.refuse("a `loop` command only known at run time")
            return
        top = pos[0].text.lower()
        if top == "run":
            self.refuse("`loop run` (no nested unattended runs)")
            return
        guarded = LOOP_GUARDED.get(top)
        if not guarded:
            return
        for word in pos[1:]:
            if word.dyn or word.text.lower() in guarded:
                self.refuse(f"`loop {top} {word.text}` (needs a person)")
                return

    def _shell(self, words: list[W], cmd: Cmd | None, head: bool) -> None:
        rest, i, want_code, from_stdin = words[1:], 0, False, False
        while i < len(rest):
            t = rest[i].text
            if t == "--":
                i += 1
                break
            if t in ("-o", "-O", "+O", "+o", "--rcfile", "--init-file"):
                i += 2
                continue
            if t.startswith("--command"):
                want_code = True
                if "=" in t:
                    self._code([W(t.split("=", 1)[1], rest[i].dyn)], "bash", "shell code only known at run time")
                    return
                i += 1
                break
            if t[:1] in ("-", "+") and len(t) > 1:
                want_code = want_code or (not t.startswith("--") and "c" in t[1:])
                from_stdin = from_stdin or (not t.startswith("--") and "s" in t[1:])
                i += 1
                continue
            break
        positionals = rest[i:]
        if want_code:
            self._code(positionals[:1], "bash", "running shell code only known at run time")
            return
        if from_stdin or (positionals and positionals[0].text == "-"):
            positionals = []
        if positionals:
            self._script(positionals[0], positionals[1:], "bash")
            return
        if not head or cmd is None:
            return
        self._stdin(cmd, "bash", "piping text into a shell")

    def _stdin(self, cmd: Cmd, mode: str, piped: str) -> None:
        for body in cmd.stdin:
            self.text(body.text, mode)
        for op, target in cmd.redirects:
            if op == "<":
                self._script(target, [], mode)
        if cmd.piped and not cmd.stdin:
            self.refuse(piped)

    def _pwsh(self, words: list[W], cmd: Cmd | None) -> None:
        rest, i = words[1:], 0
        values = {"executionpolicy", "ep", "ex", "windowstyle", "w", "win", "workingdirectory", "wd", "wo",
                  "inputformat", "if", "inp", "outputformat", "of", "o", "out", "configurationname", "config",
                  "version", "v", "settingsfile", "settings", "custompipename", "psconsolefile", "encodedarguments",
                  "encodeda"}
        while i < len(rest):
            w = rest[i]
            low = w.text.lower()
            if not re.fullmatch(r"[-/][a-z]+(:.*)?", low):
                if low.endswith(".ps1"):
                    self._script(w, rest[i + 1:], "ps")
                else:
                    self._code(rest[i:], "ps", "PowerShell code only known at run time")
                return
            name = low.lstrip("-/").split(":")[0]
            if name in ("c", "cwa", "commandwithargs") or ("command".startswith(name) and len(name) >= 3):
                code = rest[i + 1:]
                if code and code[0].text == "-":
                    if cmd is not None:
                        self._stdin(cmd, "ps", "piping text into PowerShell")
                    return
                self._code(code, "ps", "PowerShell code only known at run time")
                return
            if name in ("e", "ec", "en", "enc") or ("encodedcommand".startswith(name) and len(name) >= 2):
                self._encoded(rest[i + 1] if i + 1 < len(rest) else None)
                return
            if "file".startswith(name):
                if i + 1 < len(rest):
                    self._script(rest[i + 1], rest[i + 2:], "ps")
                return
            i += 2 if name in values else 1
        if cmd is not None:
            self._stdin(cmd, "ps", "piping text into PowerShell")

    def _encoded(self, word: W | None) -> None:
        if word is None:
            return
        if word.dyn:
            self.refuse("an encoded PowerShell command only known at run time")
            return
        import base64

        try:
            text = base64.b64decode(word.text + "=" * (-len(word.text) % 4)).decode("utf-16-le")
        except (ValueError, UnicodeDecodeError):
            self.refuse("an encoded PowerShell command the guard cannot decode")
            return
        self.text(text, "ps")

    def _cmd(self, words: list[W], cmd: Cmd | None) -> None:
        rest = words[1:]
        for i, w in enumerate(rest):
            m = re.match(r"^/[^/]*?/+([ckrCKR])(.*)$|^/+([ckrCKR])(.*)$", w.text)
            if m:
                tail = m.group(2) if m.group(1) else m.group(4)
                code = ([W(tail, w.dyn)] if tail else []) + rest[i + 1:]
                text = " ".join(x.text for x in code).strip()
                if len(text) >= 2 and text[0] == text[-1] == '"':
                    text = text[1:-1]
                if any(x.dyn for x in code):
                    self.refuse("cmd code only known at run time")
                self.text(text, "cmd")
                return
            if not w.text.startswith("/"):
                self.refuse("cmd with arguments the guard cannot place")
                return
        if cmd is not None and (cmd.stdin or cmd.piped):
            self.refuse("piping text into cmd")

    def _interp(self, key: str, words: list[W], mode: str, cmd: Cmd | None, head: bool) -> None:
        codes, module, positional = self._interp_args(key, words[1:])
        if self.u:
            for code in codes:
                self._tripwire(code)
        if module is not None:
            parts = module.text.lower().split(".")
            loop_part = next((part for part in parts if part in LOOP_SCRIPTS), None)
            if module.dyn:
                self.refuse("running a module only known at run time")
            elif parts[0] == "pip":
                self._pip(words[0], positional)
            elif loop_part is not None:
                self.argv([W("loop"), *map(W, LOOP_SCRIPTS[loop_part]), *positional], mode, None, True)
            else:
                self.argv([W(parts[0] if _guarded(parts[0]) else module.text), *positional], mode, None, True)
            return
        if codes or key in ("awk", "gawk", "mawk", "nawk", "sed", "gsed"):
            return
        if key == "deno" and positional[:1] and positional[0].text in ("eval", "run", "task"):
            sub, positional = positional[0].text, positional[1:]
            if sub == "eval" and self.u:
                for code in positional[:1]:
                    self._tripwire(code)
                return
            if sub == "task" and self.u and positional and _parts(positional[0].text) & TASK_SHIP:
                self.refuse(f"`deno task {positional[0].text}`")
                return
        if key == "bun" and positional[:1] and positional[0].text.lower() in NPM_BUILTINS | NPM_SHIP:
            return
        script = next((w for w in positional if not w.text.startswith("-")), None)
        if script is not None and not (positional and positional[0].text == "-"):
            self._script(script, positional[1:], mode)
            return
        if not head or cmd is None:
            return
        for body in cmd.stdin:
            if self.u:
                self._tripwire(body)
        for op, target in cmd.redirects:
            if op == "<":
                self._script(target, [], mode)
        if cmd.piped and not cmd.stdin:
            self.refuse(f"piping code into `{key}`")

    @staticmethod
    def _interp_args(key: str, rest: list[W]) -> tuple[list[W], W | None, list[W]]:
        """(inline code, module, remaining positionals) for an interpreter call."""
        python = key.startswith(("python", "pypy")) or key == "py"
        if python:
            code_flags, value_flags, longs = set("c"), set("WX"), {}
        elif key in ("node", "nodejs", "deno", "bun", "ts-node", "tsx"):
            code_flags, value_flags = set("ep"), set("rC")
            longs = {"--eval": True, "--print": True, "--require": False, "--import": False, "--loader": False,
                     "--experimental-loader": False, "--input-type": False, "--env-file": False, "--conditions": False}
        elif key in ("perl", "ruby"):
            code_flags, value_flags, longs = set("eE"), set("IrM"), {}
        elif key == "php":
            code_flags, value_flags, longs = set("rBRE"), set("cdfz"), {}
        elif key in ("awk", "gawk", "mawk", "nawk"):
            code_flags, value_flags, longs = set("e"), set("fvFi"), {"--source": True}
        elif key in ("sed", "gsed"):
            code_flags, value_flags, longs = set("e"), set("fl"), {"--expression": True, "--file": False}
        else:
            code_flags, value_flags, longs = set("eE"), set("l"), {}
        codes: list[W] = []
        module = None
        i = 0
        while i < len(rest):
            w = rest[i]
            t = w.text
            if t in ("-", "--") or not t.startswith("-") or len(t) == 1:
                break
            if t.startswith("--"):
                name, eq, val = t.partition("=")
                if name in longs:
                    value = W(val, w.dyn) if eq else (rest[i + 1] if i + 1 < len(rest) else None)
                    if longs[name] and value is not None:
                        codes.append(value)
                    i += 1 if eq else 2
                    continue
                i += 1
                continue
            body, j, consumed = t[1:], 0, 1
            while j < len(body):
                ch = body[j]
                if python and ch.isdigit():
                    break
                if ch in code_flags or (python and ch == "m") or ch in value_flags:
                    tail = body[j + 1:]
                    value = W(tail, w.dyn) if tail else (rest[i + 1] if i + 1 < len(rest) else None)
                    consumed = 1 if tail else 2
                    if value is not None and ch in code_flags:
                        codes.append(value)
                    if value is not None and python and ch == "m":
                        return codes, value, rest[i + consumed:]
                    if python and ch in code_flags:
                        return codes, None, rest[i + consumed:]
                    break
                j += 1
            i += consumed
        positional = rest[i:]
        from_file = any(w.text in ("-f", "--file") or w.text.startswith("--file=") for w in rest[:i])
        if not codes and not from_file and key in ("awk", "gawk", "mawk", "nawk", "sed", "gsed") and positional:
            codes, positional = [positional[0]], positional[1:]
        return codes, module, positional

    def _tripwire(self, code: W) -> None:
        """Inline interpreter code: a guarded command spelled out in it is treated as run."""
        text = code.text
        low = text.lower()
        if re.search(r"(api|uploads)\.github\.com", low) and re.search(
                r"\b(post|put|patch|delete)\b|data\s*=|method", low):
            self.refuse("writing to the GitHub API from inline code")
        if LOOP_MODULES.search(text):
            self.refuse("driving Loop's own commands from inline code")
        tokens = [W(t) for t in re.split(r"[\s'\"`()\[\]{},;]+", text) if t]
        for idx, token in enumerate(tokens):
            if _guarded(_key(token.text)):
                self.argv(tokens[idx:], "bash", None, head=False)
        self.leash(code, "writing to")

    def _cloud(self, key: str, words: list[W], head: bool) -> None:
        if not self.u:
            return
        texts = [w.text for w in words[1:]]
        if key in ("ansible", "ansible-playbook"):
            if not set(texts) & ANSIBLE_SAFE:
                self.refuse(f"`{key}` (changes remote machines)")
            return
        extra_writes, extra_reads, removed = CLOUD_TWEAKS.get(key, (set(), set(), set()))
        writes = (CLOUD_WRITES | extra_writes) - removed
        reads = CLOUD_READS | extra_reads
        pos, flags, i = [], [], 0
        while i < len(words) - 1:
            w = words[i + 1]
            t = w.text
            if t == "--":
                break
            if t.startswith("-") and len(t) > 1:
                flags.append(t.split("=", 1)[0])
                i += 2 if ("=" not in t and t in CLOUD_VALUES) else 1
                continue
            pos.append(w)
            i += 1
        for idx, w in enumerate(pos):
            if w.dyn:
                self.refuse(f"`{key}` with an action only known at run time")
                return
            parts = _parts(w.text)
            if parts & writes:
                self.refuse(f"`{key} {w.text}`")
                return
            if idx == 0 and key in SERVICE_FIRST:
                continue
            if parts & reads:
                return
        if not pos:
            if key in BARE_DEPLOY and (head or flags) and (not flags or any(f not in VERSION_FLAGS for f in flags)):
                self.refuse(f"`{key}` (deploys when run bare)")
            return
        if key in SERVICE_FIRST and len(pos) == 1 and _parts(pos[0].text) & reads:
            return
        self.refuse(f"`{key} {pos[0].text}` (no read-only action this guard knows)")

    def _npm(self, key: str, words: list[W], mode: str) -> None:
        if not self.u:
            return
        pos = _positionals(words[1:])
        if pos[:1] and pos[0].dyn:
            self.refuse(f"`{key}` with a command only known at run time")
            return
        names = [w.text.lower() for w in pos]
        shipped = next((n for n in names if n in NPM_SHIP), None)
        if shipped:
            self.refuse(f"`{key} {shipped}`")
            return
        if not names:
            return
        if names[0] in ("exec", "x", "dlx"):
            idx = [w.text.lower() for w in words].index(names[0])
            rest = words[idx + 1:]
            texts = [w.text for w in rest]
            if "-c" in texts or "--call" in texts:
                at = texts.index("-c") if "-c" in texts else texts.index("--call")
                self._code(rest[at + 1:at + 2], "bash", f"`{key} exec -c` with code only known at run time")
                return
            self.argv(_after_options(rest, {"-p", "--package"}, 0), mode, None, True)
            return
        scripts = []
        for verb in ("run", "run-script"):
            if verb in names:
                scripts = names[names.index(verb) + 1:names.index(verb) + 2]
        if not scripts and names[0] not in NPM_BUILTINS and key != "npm":
            scripts = names[:1]
        for script in scripts:
            if _parts(script) & TASK_SHIP:
                self.refuse(f"`{key} run {script}` (a release script)")

    def _publisher(self, key: str, words: list[W], mode: str) -> None:
        if not self.u:
            return
        pos = _positionals(words[1:], {"-n", "--name", "-p", "--prefix", "-e", "--environment", "--python"})
        names = [w.text.lower() for w in pos]
        shipped = next((n for n in names if n in PUBLISHERS[key]), None)
        if shipped:
            self.refuse(f"`{key} {shipped}`")
            return
        if key == "lerna":
            if "run" in names and _parts(" ".join(names[names.index("run") + 1:names.index("run") + 2])) & TASK_SHIP:
                self.refuse("`lerna run` of a release script")
            texts = [w.text for w in words]
            if "exec" in names and "--" in texts:
                self.argv(words[texts.index("--") + 1:], mode, None, True)
            return
        if key in RUNS_REST:
            for verb in ("run", "exec"):
                if verb in names:
                    idx = [w.text.lower() for w in words].index(verb)
                    inner = _after_options(words[idx + 1:], {"-n", "--name", "-p", "--prefix", "-e", "--environment",
                                                             "--with", "--python", "--from", "--spec"}, 0)
                    self.argv(inner, mode, None, True)
                    return

    def _docker(self, key: str, words: list[W]) -> None:
        if not self.u:
            return
        texts = [w.text for w in words[1:]]
        before_sub = True
        for i, t in enumerate(texts):
            name, eq, val = t.partition("=")
            value = val if eq else (texts[i + 1] if i + 1 < len(texts) else "")
            if before_sub and not t.startswith("-"):
                before_sub = False
            if before_sub and name in ("-H", "--host") and not value.startswith(("unix://", "npipe://")):
                self.refuse(f"`{key}` against another host")
            if before_sub and name in ("--context", "-c") and value not in ("default", "desktop-linux"):
                self.refuse(f"`{key}` against another context")
            if name == "--push" or (name in ("-o", "--output") and ("registry" in value or "push=true" in value)):
                self.refuse(f"`{key}` pushing an image")
        pos = [w.text.lower() for w in _positionals(words[1:])]
        if set(pos) & {"push", "deploy", "imagetools"}:
            self.refuse(f"`{key} {next(p for p in pos if p in ('push', 'deploy', 'imagetools'))}`")
        elif len(pos) > 1 and pos[0] in ("service", "stack", "context", "trust", "swarm") and pos[1] in (
                "create", "update", "rm", "remove", "scale", "rollback", "deploy", "up", "use", "sign", "init",
                "join"):
            self.refuse(f"`{key} {pos[0]} {pos[1]}`")

    def _runner(self, key: str, words: list[W]) -> None:
        if not self.u:
            return
        ship = GRADLE_SHIP if key in ("gradle", "gradlew") else TASK_SHIP
        for w in words[1:]:
            if w.dyn and not w.text.startswith("-"):
                self.refuse(f"`{key}` with a target only known at run time")
                return
            if _parts(w.text) & ship:
                self.refuse(f"`{key} {w.text}` (a release task)")
                return

    def _http(self, key: str, words: list[W], mode: str) -> None:
        if not self.u:
            return
        texts = [w.text for w in words[1:]]
        urls: list[str] = []
        write = False
        if key in ("iwr", "irm", "invoke-webrequest", "invoke-restmethod") or (mode == "ps" and key in ("curl",
                                                                                                         "wget")):
            write = _iwr_write(texts, urls)
        if key == "curl":
            write = _curl_write(texts, urls) or write
        elif key == "wget":
            write = _wget_write(texts, urls) or write
        elif key in ("http", "https", "xh", "xhs", "httpie"):
            write = _httpie_write(texts, urls) or write
        if write and not _all_local(urls):
            self.refuse(f"`{key}` sending data to a remote service")

    def _remote(self, key: str, words: list[W]) -> None:
        if not self.u:
            return
        texts = [w.text for w in words[1:]]
        if key == "ssh":
            values = {"-b", "-c", "-D", "-E", "-e", "-F", "-I", "-i", "-J", "-L", "-l", "-m", "-O", "-o", "-p", "-Q",
                      "-R", "-S", "-W", "-w", "-B"}
            if _positionals(words[1:], values):
                self.refuse("`ssh` to another machine")
        elif key in ("scp", "sftp", "rsync"):
            remote = re.compile(r"^(?:[^@/\s:]+@)?[A-Za-z0-9][\w.\-]+:|://|::")
            if any(remote.search(t) for t in texts if not t.startswith("-")) or (key == "sftp" and _positionals(
                    words[1:])):
                self.refuse(f"`{key}` to another machine")
        elif _positionals(words[1:]):
            self.refuse(f"`{key}` to another machine")

    def _copy(self, key: str, words: list[W]) -> None:
        if not self.u:
            return
        for w in words[1:]:
            tokens = re.findall(r"[\w.+\-]+", w.text) if w.dyn else [w.text]
            for token in tokens:
                name = _key(token)
                if name in ("git", "gh", "hub", "glab", "loop") or name in CLOUD or name in NPM_LIKE:
                    self.refuse(f"`{key}` of `{name}` under another name")
                    return

    def _pip(self, exe: W, rest: list[W]) -> None:
        """Unattended: an install runs the package's own build code, and a .pth file it drops in a site folder
        runs at every later Python start. Allowed only into a virtual environment inside the run's worktree: a
        pip (or python) named by a path there, or --target/--prefix/--root there."""
        if not self.u:
            return
        pos = [w.text.lower() for w in _positionals(rest, PIP_VALUES)]
        if not pos or pos[0] not in ("install", "uninstall"):
            return
        texts = [w.text for w in rest]
        if "--user" in texts:
            self.refuse(f"`pip {pos[0]} --user` (the user site folder runs at every Python start)")
            return
        places = _option_values(rest, {"-t", "--target", "--prefix", "--root"})
        for place in places:
            self.contain(place, f"`pip {pos[0]}` into", self.cwd, temp_ok=False)
        if places:
            return
        if not exe.dyn and re.search(r"[\\/]", exe.text):
            target = self._place(exe, self.cwd)
            if target is not None and not self._outside(target, temp_ok=False):
                return
        self.refuse(f"`pip {pos[0]}` outside a virtual environment in the run's worktree (name the venv's pip, "
                    "for example `.venv/bin/pip install ...`)")

    # write targets ----------------------------------------------------------
    def _writes(self, key: str, words: list[W], mode: str) -> None:
        """Unattended: what a command creates, changes, moves, links or deletes stays in the run's worktree."""
        if not self.u or self.blocks:
            return
        for word, what, base in self._write_targets(key, words, mode):
            if self.blocks:
                return
            self._contain_write(word, what, mode, base)

    def _contain_write(self, word: W, what: str, mode: str, base: Path | None = None) -> None:
        text = word.text
        if DEVICES.match(text) or STREAM.match(text):
            return
        if word.dyn and text == "{input}":  # what xargs or parallel reads from its input
            self.refuse(f"{what} paths read from input, which the guard cannot resolve before it runs")
            return
        if "{}" in text and self.find_roots is not None:
            for root in self.find_roots:
                self._contain_write(W(text.replace("{}", root.text), root.dyn), what, mode, base)
            return
        if word.dyn and GLOB.search(text) and not re.search(r"[$`]|%\w+%", text):
            # a glob names files under its fixed head; it never climbs out after the first wildcard
            norm = text.replace("\\", "/")
            first = GLOB.search(norm).start()
            if ".." in norm[first:].split("/"):
                self.refuse(f"{what} {_shown(word)}, a pattern that climbs out of its folder")
                return
            head = norm[:first]
            text = head.rsplit("/", 1)[0] if "/" in head else "."
            word = W(text or "/", False, word.quoted)
        self.contain(word, what, base if base is not None else self.cwd, mode=mode)

    def _write_targets(self, key: str, words: list[W], mode: str) -> list[tuple[W, str, Path | None]]:
        rest = words[1:]
        if mode == "cmd" and key in CMD_FILES:
            return self._cmd_targets(key, rest)
        if mode == "ps" and key in PS_ITEMS:
            return self._ps_targets(key, rest)
        if key in WRITE_ALL:
            ops = _operands(rest, WRITE_ALL[key])
            if key in OWNER_FIRST and not any(w.text.startswith("--reference") for w in rest):
                ops = ops[1:]
            return [(w, f"`{key}` of", None) for w in ops]
        if key in ("cp", "mv", "ln", "install", "link"):
            return self._copy_targets(key, rest)
        if key == "rsync":
            ops = _operands(rest, RSYNC_VALUES)
            out = [(w, "`rsync` to", None) for w in ops[-1:] if len(ops) >= 2]
            return out + [(w, "`rsync` writing", None) for w in _option_values(rest, {"--log-file", "--backup-dir"})]
        if key in ("sed", "gsed") and _sed_in_place(rest):
            rest = [w for k, w in enumerate(rest) if not (w.text == "" and k and rest[k - 1].text == "-i")]
            return [(w, f"`{key} -i` of", None) for w in self._interp_args(key, rest)[2] if not w.text.startswith("-")]
        if key in ("perl", "ruby") and any(w.text.startswith("-") and not w.text.startswith("--") and "i" in
                                          w.text[1:].split("e")[0] for w in rest):
            return [(w, f"`{key} -i` of", None) for w in self._interp_args(key, rest)[2] if not w.text.startswith("-")]
        if key == "dd":
            return [(W(w.text[3:], w.dyn), "`dd` to", None) for w in rest if w.text.startswith("of=")]
        if key in HTTP_TOOLS:
            return self._download_targets(key, rest, mode)
        if key in ("tar", "gtar", "bsdtar"):
            return self._tar_targets(rest)
        if key == "unzip":
            if any(w.text in ("-l", "-t", "-v", "-Z", "-p", "-z") for w in rest):
                return []
            dirs = _option_values(rest, {"-d"})
            return [(w, "`unzip` into", None) for w in dirs or [W(".")]]
        if key in ("git", "hub") or key.startswith("git-"):
            return self._git_targets(words, mode)
        return []

    def _copy_targets(self, key: str, rest: list[W]) -> list[tuple[W, str, Path | None]]:
        ops = _operands(rest, INSTALL_VALUES if key == "install" else COPY_VALUES)
        texts = [w.text for w in rest]
        shorts = _short_flags([t for t in texts if not t.startswith("--")])
        longs = {t.split("=", 1)[0] for t in texts if t.startswith("--")}
        into = _option_values(rest, {"-t", "--target-directory"})
        if key == "install" and ("d" in shorts or "--directory" in longs):
            return [(w, "`install -d` of", None) for w in ops]
        linking = key in ("ln", "link") or (key == "cp" and (set(shorts) & set("ls")
                                                             or longs & {"--link", "--symbolic-link"}))
        if linking:
            # a link is a way out: what it points at, and where it is made, both stay inside
            dest = into[0] if into else (ops[-1] if len(ops) >= 2 else W("."))
            sources = ops if into else (ops[:-1] if len(ops) >= 2 else ops)
            out: list[tuple[W, str, Path | None]] = [(dest, f"`{key}` making a link at", None)]
            out += [(w, f"`{key}` linking to", None) for w in sources]
            if "s" in shorts or "--symbolic" in longs or "--symbolic-link" in longs:
                folder = self._link_folder(dest, bool(into) or len(ops) < 2)
                if folder is not None:
                    out += [(w, f"`{key}` linking to", folder) for w in sources]
            return out
        dests = into or (ops[-1:] if len(ops) >= 2 else [])
        out = [(w, f"`{key}` to", None) for w in dests]
        if key == "mv":
            out += [(w, "`mv` of", None) for w in (ops if into else ops[:-1])]
        return out

    def _link_folder(self, dest: W, is_dir: bool) -> Path | None:
        """The folder a symbolic link's relative target is read from: the link's own folder."""
        place = self._place(dest, self.cwd)
        if place is None:
            return None
        if is_dir or dest.text.endswith(("/", "\\")) or os.path.isdir(place):
            return Path(place)
        return Path(os.path.dirname(place))

    def _download_targets(self, key: str, rest: list[W], mode: str) -> list[tuple[W, str, Path | None]]:
        out: list[tuple[W, str, Path | None]] = []
        ps = key in ("iwr", "irm", "invoke-webrequest", "invoke-restmethod") or mode == "ps"
        if ps:
            for i, w in enumerate(rest):
                low = w.text.lower()
                if low.startswith("-") and "outfile".startswith(low[1:].split(":")[0]) and len(low) > 2:
                    value = W(w.text.split(":", 1)[1], w.dyn) if ":" in w.text else (rest[i + 1] if i + 1 < len(rest)
                                                                                     else None)
                    if value is not None:
                        out.append((value, f"`{key}` saving to", None))
        if key == "curl":
            out += self._curl_targets(rest)
        elif key == "wget":
            out += self._wget_targets(rest)
        return out

    @staticmethod
    def _curl_targets(rest: list[W]) -> list[tuple[W, str, Path | None]]:
        out: list[tuple[W, str, Path | None]] = []
        remote_name, i = False, 0
        while i < len(rest):
            w = rest[i]
            t = w.text
            if t.startswith("--"):
                name, eq, val = t.partition("=")
                if name in CURL_FILES:
                    value = W(val, w.dyn) if eq else (rest[i + 1] if i + 1 < len(rest) else None)
                    if value is not None:
                        out.append((value, "`curl` saving to", None))
                    i += 1 if eq else 2
                    continue
                remote_name = remote_name or name in ("--remote-name", "--remote-name-all")
                i += 1
                continue
            if t.startswith("-") and len(t) > 1:
                consumed = 1
                for j, ch in enumerate(t[1:]):
                    if ch == "O":
                        remote_name = True
                    if ch in CURL_SHORT_VALUES:
                        tail = t[j + 2:]
                        value = W(tail, w.dyn) if tail else (rest[i + 1] if i + 1 < len(rest) else None)
                        consumed = 1 if tail else 2
                        if ch in "oDc" and value is not None:
                            out.append((value, "`curl` saving to", None))
                        break
                i += consumed
                continue
            i += 1
        if remote_name and not any(w.text.startswith("--output-dir") for w in rest):
            out.append((W("."), "`curl -O` saving to", None))
        return out

    @staticmethod
    def _wget_targets(rest: list[W]) -> list[tuple[W, str, Path | None]]:
        out: list[tuple[W, str, Path | None]] = []
        named, i = False, 0
        longs = {"--output-document": "O", "--output-file": "o", "--append-output": "a", "--directory-prefix": "P"}
        while i < len(rest):
            w = rest[i]
            t = w.text
            if t.startswith("--"):
                name, eq, val = t.partition("=")
                if name in longs:
                    value = W(val, w.dyn) if eq else (rest[i + 1] if i + 1 < len(rest) else None)
                    if value is not None:
                        out.append((value, "`wget` saving to", None))
                        named = named or longs[name] in "OP"
                    i += 1 if eq else 2
                    continue
                i += 1
                continue
            if t.startswith("-") and len(t) > 1:
                ch, tail = t[1], t[2:]
                if ch in "OoaP" or ch in "tTwQleiUBDXIAR":
                    value = W(tail, w.dyn) if tail else (rest[i + 1] if i + 1 < len(rest) else None)
                    if ch in "OoaP" and value is not None:
                        out.append((value, "`wget` saving to", None))
                        named = named or ch in "OP"
                    i += 1 if tail else 2
                    continue
            i += 1
        if not named:
            out.append((W("."), "`wget` saving to", None))
        return out

    @staticmethod
    def _tar_targets(rest: list[W]) -> list[tuple[W, str, Path | None]]:
        letters, archive, dirs, i = "", [], [], 0
        if rest and not rest[0].text.startswith("-") and re.fullmatch(r"[A-Za-z]+", rest[0].text):
            letters = rest[0].text  # the old style: `tar xzf a.tgz`
            if "f" in letters and len(rest) > 1:
                archive.append(rest[1])
            i = 2 if "f" in letters else 1
        while i < len(rest):
            w = rest[i]
            t = w.text
            if t.startswith("--"):
                name, eq, val = t.partition("=")
                letters += {"--extract": "x", "--get": "x", "--create": "c", "--append": "r", "--update": "u"}.get(name, "")
                if name in ("--file", "--directory"):
                    value = W(val, w.dyn) if eq else (rest[i + 1] if i + 1 < len(rest) else None)
                    if value is not None:
                        (archive if name == "--file" else dirs).append(value)
                    i += 1 if eq else 2
                    continue
                i += 1
                continue
            if t.startswith("-") and len(t) > 1:
                body, consumed = t[1:], 1
                for j, ch in enumerate(body):
                    letters += ch
                    if ch in "fC":
                        tail = body[j + 1:]
                        value = W(tail, w.dyn) if tail else (rest[i + 1] if i + 1 < len(rest) else None)
                        consumed = 1 if tail else 2
                        if value is not None:
                            (archive if ch == "f" else dirs).append(value)
                        break
                i += consumed
                continue
            i += 1
        out: list[tuple[W, str, Path | None]] = []
        if "x" in letters:
            out += [(w, "`tar` extracting into", None) for w in dirs or [W(".")]]
        if set(letters) & set("cru"):
            out += [(w, "`tar` writing", None) for w in archive]
        return out

    def _git_targets(self, words: list[W], mode: str) -> list[tuple[W, str, Path | None]]:
        sub, _, rest, _ = _git_split(words)
        base = self.cwd
        for name, value in _git_places(words):
            if name == "-C" and base is not None:
                place = self._place(value, base, mode=mode)
                base = Path(place) if place is not None else None
        if base is None:
            return []  # refused by _git_where already
        out: list[tuple[W, str, Path | None]] = []
        outputs = _option_values(rest, {"--output", "--output-directory"} | ({"-o"} if sub in ("archive", "format-patch")
                                                                          else set()))
        out += [(w, f"`git {sub}` writing", base) for w in outputs]
        if sub == "worktree":
            pos = _operands(rest, {"-b", "-B", "--reason", "--orphan"})
            if pos[:1] and pos[0].text == "add" and len(pos) > 1:
                out.append((pos[1], "`git worktree add` at", base))
        elif sub == "clone":
            pos = _operands(rest, GIT_CLONE_VALUES)
            out += [(w, "`git clone` into", base) for w in (pos[1:2] or [W(".")])]
            out += [(w, "`git clone` into", base) for w in _option_values(rest, {"--separate-git-dir"})]
        elif sub == "init":
            pos = _operands(rest, {"--template", "--separate-git-dir", "-b", "--initial-branch", "--object-format",
                                   "--ref-format"})
            out += [(w, "`git init` at", base) for w in (pos[:1] or [W(".")])]
            out += [(w, "`git init` at", base) for w in _option_values(rest, {"--separate-git-dir"})]
        elif sub == "bundle":
            pos = _operands(rest, set())
            if pos[:1] and pos[0].text == "create" and len(pos) > 1:
                out.append((pos[1], "`git bundle create` writing", base))
        return out

    def _cmd_targets(self, key: str, rest: list[W]) -> list[tuple[W, str, Path | None]]:
        ops = [w for w in rest if not w.text.startswith("/")]
        if key in ("copy", "xcopy"):
            return [(w, f"`{key}` to", None) for w in ops[-1:] if len(ops) >= 2]
        if key == "robocopy":
            return [(w, "`robocopy` to", None) for w in ops[1:2]]
        if key == "move":
            return [(w, "`move` of", None) for w in ops]
        if key in ("ren", "rename"):
            return [(w, f"`{key}` of", None) for w in ops[:1]]
        return [(w, f"`{key}` of", None) for w in ops]

    def _ps_targets(self, key: str, rest: list[W]) -> list[tuple[W, str, Path | None]]:
        named: dict[str, list[W]] = {}
        positional: list[W] = []
        i = 0
        while i < len(rest):
            w = rest[i]
            low = w.text.lower()
            if re.fullmatch(r"-[a-z][\w-]*(?::.*)?", low, re.S) and not w.dyn:
                name, colon, inline = low[1:].partition(":")
                canon = _ps_param(name)
                if colon:
                    named.setdefault(canon, []).append(W(w.text.split(":", 1)[1], w.dyn))
                    i += 1
                elif canon in PS_SWITCHES or i + 1 >= len(rest):
                    i += 1
                else:
                    named.setdefault(canon, []).append(rest[i + 1])
                    i += 2
                continue
            positional.append(w)
            i += 1
        paths: list[W] = []
        if key not in PS_ARCHIVES:
            paths += named.get("path", []) + named.get("literalpath", []) + positional[:1]
        if key in PS_TWO_PATHS or key in PS_ARCHIVES:
            paths += named.get("destination", []) + positional[1:2]
        if key == "expand-archive" and not (named.get("destination") or positional[1:2]):
            paths.append(W("."))
        if key in ("new-item", "ni") and named.get("name"):
            folder = (paths[:1] or [W(".")])[0]
            paths = [W(f"{folder.text}/{n.text}", folder.dyn or n.dyn) for n in named["name"]] + paths[1:]
        kind = " ".join(w.text.lower() for w in named.get("itemtype", []))
        if key in ("new-item", "ni") and re.search(r"link|junction", kind):
            paths += named.get("target", []) + named.get("value", [])
        out: list[tuple[W, str, Path | None]] = []
        for w in paths:
            for part in [p for p in w.text.split(",") if p.strip()] or [w.text]:
                out.append((W(part.strip(), w.dyn, w.quoted), f"`{key}` of", None))
        return out

    def _find(self, words: list[W], mode: str) -> None:
        texts = [w.text for w in words]
        roots = []
        for w in words[1:]:
            if w.text.startswith("-") or w.text in ("(", "!", "\\("):
                break
            roots.append(w)
        for i, t in enumerate(texts):
            if t in ("-exec", "-execdir", "-ok", "-okdir"):
                end = next((j for j in range(i + 1, len(texts)) if texts[j] in (";", "+")), len(texts))
                inner = [W(w.text, w.dyn or "{}" in w.text, w.quoted) for w in words[i + 1:end]]
                saved, self.find_roots = self.find_roots, roots or [W(".")]
                try:
                    self.argv(inner, mode, None, True)
                finally:
                    self.find_roots = saved

    def _rm_note(self, key: str, words: list[W], mode: str) -> None:
        texts = [w.text for w in words[1:]]
        lows = [t.lower() for t in texts]
        if key == "rm" and mode != "ps":
            shorts = _short_flags(texts)
            recursive = bool(set(shorts) & set("rR")) or "--recursive" in lows
            if recursive and ("f" in shorts or "--force" in lows):
                self.note("`rm -rf`")
        elif "/s" in lows:
            self.note(f"`{key} /s`")
        elif any(t.startswith("-") and len(t) > 2 and "recurse".startswith(t[1:].split(":")[0]) for t in lows):
            self.note("`Remove-Item -Recurse`")
        if key in ("rm", "remove-item", "ri", "del", "erase"):
            count = self._count(self._rm_targets(key, words, mode), mode)
            if count > BULK:
                self.note(f"`{key}` of {count} files")

    @staticmethod
    def _rm_targets(key: str, words: list[W], mode: str) -> list[W]:
        """The paths an `rm`-like call names: options, switches and option values left out."""
        out, rest, i = [], words[1:], 0
        while i < len(rest):
            w = rest[i]
            low = w.text.lower()
            if low == "--" and mode != "ps":
                out += rest[i + 1:]
                break
            if mode == "cmd" and low.startswith("/") and len(low) <= 4:
                i += 1
                continue
            if low.startswith("-") and len(low) > 1:
                name = low.lstrip("-").split(":")[0]
                i += 2 if mode == "ps" and name in ("include", "exclude", "filter", "credential", "stream") else 1
                continue
            out.append(w)
            i += 1
        return out

    def _count(self, words: list[W], mode: str) -> int:
        """How many files `words` name, globs expanded from the working folder (a glob it cannot expand counts once)."""
        import glob

        total = 0
        for w in words:
            for part in ([p for p in w.text.split(",") if p] if mode == "ps" else [w.text]):
                if w.dyn and GLOB.search(part) and not re.search(r"[$`]", part) and self.cwd is not None:
                    total += len(glob.glob(os.path.join(str(self.cwd), part))) or 1
                else:
                    total += 1
        return total

    def _sed_note(self, key: str, words: list[W], mode: str) -> None:
        rest = words[1:]
        in_place = False
        for w in rest:
            t = w.text
            if t.startswith("--in-place"):
                in_place = True
            elif t.startswith("-") and not t.startswith("--"):
                for ch in t[1:]:
                    if ch == "i":
                        in_place = True
                    if ch in "iefl":
                        break
        if not in_place:
            return
        rest = [w for k, w in enumerate(rest) if not (w.text == "" and k and rest[k - 1].text == "-i")]
        files = [w for w in self._interp_args(key, rest)[2] if not w.text.startswith("-")]
        count = self._count(files, mode)
        if count > BULK:
            self.note(f"`{key} -i` over {count} files", "rewrites files in bulk")

    def _stored(self, key: str, words: list[W]) -> None:
        hit = _stored_data(key, words)
        if hit:
            what, effect = hit
            self.note(what, effect)
            self.refuse(f"{what} ({effect})")

    def _sql(self, key: str, words: list[W], cmd: Cmd | None) -> None:
        """A database client: what it is sent that deletes data is noted, and refused unattended."""
        rest = words[1:]
        if key in ("sqlite3", "sqlite") and self._scratch_db(rest):
            return
        texts = self._sql_texts(key, rest, cmd)
        if any(SQL_SHELL.search(t) for t in texts):
            self.refuse(f"`{key}` running a shell command")
        found = _sql_deletes(texts, key in MONGO)
        for what, effect in found:
            if effect:
                self.note(what, effect)
        if found:
            self.refuse(f"`{key}` sending {found[0][0]} (deletes data)")

    def _sql_texts(self, key: str, rest: list[W], cmd: Cmd | None) -> list[str]:
        """What the client is sent that the guard can see: arguments, here-docs, piped text, files it reads."""
        texts = [w.text for w in rest]
        texts.append(" ".join(texts))
        files: list[W] = []
        for i, w in enumerate(rest):
            t = w.text
            nxt = rest[i + 1:i + 2]
            if t in ("--file", "-init", "--init") or (t == "-f" and key not in ("mysql", "mariadb")):
                files += nxt
            elif t.startswith("--file="):
                files.append(W(t.split("=", 1)[1], w.dyn))
            elif key == "psql" and t.startswith("-f") and len(t) > 2:
                files.append(W(t[2:], w.dyn))
            elif key in MONGO and not t.startswith("-") and t.lower().endswith((".js", ".mongodb")):
                files.append(w)
        if cmd is not None:
            texts += [body.text for body in cmd.stdin]
            files += [target for op, target in cmd.redirects if op == "<"]
            if cmd.piped and not cmd.stdin:
                texts.append(self.raw)
        texts += [self._read_text(f) for f in files]
        return [t for t in texts if t]

    def _read_text(self, word: W) -> str:
        """A SQL file the client reads; only a regular file (a pipe or device could hang the hook)."""
        target = self._place(word, self.cwd)
        if target is None or not os.path.isfile(target):
            return ""
        try:
            with open(target, "rb") as handle:
                return handle.read(SQL_FILE_LIMIT).decode("utf-8", "replace")
        except OSError:
            return ""

    def _scratch_db(self, rest: list[W]) -> bool:
        """A SQLite database in memory, or in the OS temp folder outside the project, is scratch."""
        i = 0
        while i < len(rest):
            t = rest[i].text
            if t == "--":
                i += 1
                break
            if t.startswith("-") and len(t) > 1:
                i += 2 if "-" + t.lstrip("-") in SQLITE_VALUES else 1
                continue
            break
        if i >= len(rest) or rest[i].text in ("", ":memory:") or rest[i].text.startswith("file::memory:"):
            return True
        target = self._place(rest[i], self.cwd)
        if target is None:
            return False
        roots, mains = self.where
        return all(_inside(f, _temp_dirs()) and not _inside(f, roots) and not _inside(f, mains)
                   for f in _forms(target))

    def _dropper(self, key: str, words: list[W]) -> None:
        texts = {w.text for w in words[1:]}
        if texts & (VERSION_FLAGS | {"-?"}):
            return
        values = {"-u", "--user", "-h", "--host", "-P", "--port", "-S", "--socket"}
        if key == "mysqladmin" and "drop" not in {w.text.lower() for w in _positionals(words[1:], values)}:
            return
        what = "`dropdb`" if key == "dropdb" else "`mysqladmin drop`"
        self.note(what, "deletes a whole database")
        self.refuse(f"{what} (deletes a whole database)")


def _curl_write(texts: list[str], urls: list[str]) -> bool:
    method, data, get, i = None, False, False, 0
    while i < len(texts):
        t = texts[i]
        if t.startswith("--"):
            name, eq, val = t.partition("=")
            if name == "--request":
                method = (val if eq else (texts[i + 1] if i + 1 < len(texts) else "")).upper()
                i += 1 if eq else 2
                continue
            if name.startswith("--data") or name in ("--form", "--form-string", "--upload-file", "--json",
                                                     "--mail-rcpt", "--mail-from", "--quote", "--config"):
                data = True
            elif name == "--get":
                get = True
            elif name == "--url":
                urls.append(val if eq else (texts[i + 1] if i + 1 < len(texts) else ""))
            i += 1
            continue
        if t.startswith("-") and len(t) > 1:
            body, consumed = t[1:], 1
            for j, ch in enumerate(body):
                if ch == "G":
                    get = True
                if ch in CURL_SHORT_VALUES:
                    value = body[j + 1:] or (texts[i + 1] if i + 1 < len(texts) else "")
                    consumed = 1 if body[j + 1:] else 2
                    if ch == "X":
                        method = value.upper()
                    elif ch in "dFTKQ":
                        data = True
                    break
            i += consumed
            continue
        urls.append(t)
        i += 1
    if get and method is None:
        data = False
    return data or method not in (None, "GET", "HEAD", "OPTIONS")


def _wget_write(texts: list[str], urls: list[str]) -> bool:
    write = False
    for i, t in enumerate(texts):
        name, eq, val = t.partition("=")
        if name in ("--post-data", "--post-file", "--body-data", "--body-file", "-e", "--execute"):
            write = True
        elif name == "--method":
            method = (val if eq else (texts[i + 1] if i + 1 < len(texts) else "")).upper()
            write = write or method not in ("GET", "HEAD", "OPTIONS")
        elif not t.startswith("-") and _url_like(t):
            urls.append(t)
    return write


def _httpie_write(texts: list[str], urls: list[str]) -> bool:
    pos = [t for t in texts if not t.startswith("-")]
    flags = {t for t in texts if t.startswith("-")}
    method = None
    if pos and pos[0].upper() in HTTP_METHODS:
        method, pos = pos[0].upper(), pos[1:]
    if pos:
        urls.append(pos[0])
    items = pos[1:]
    data = any(("=" in x and "==" not in x) or ":=" in x or x.startswith("@") for x in items)
    data = data or bool(flags & {"--raw", "--form", "-f", "--multipart"})
    return data or method not in (None, "GET", "HEAD", "OPTIONS")


def _iwr_write(texts: list[str], urls: list[str]) -> bool:
    method, data, i = None, False, 0
    while i < len(texts):
        t = texts[i]
        low = t.lower()
        if low.startswith("-") and len(low) > 1:
            name, _, inline = low[1:].partition(":")
            value = inline or (texts[i + 1] if i + 1 < len(texts) else "")
            step = 1 if inline else 2
            if (name.startswith("me") and "method".startswith(name)) or (name.startswith("cu")
                                                                           and "custommethod".startswith(name)):
                method = value.upper()
            elif (name.startswith("b") and "body".startswith(name)) or (name.startswith("inf")
                                                                         and "infile".startswith(name)) or (
                    name.startswith("fo") and "form".startswith(name)):
                data = True
            elif name.startswith("u") and "uri".startswith(name) and len(name) >= 2:
                urls.append(value)
            else:
                step = 1
            i += step
            continue
        if _url_like(t):
            urls.append(t)
        i += 1
    return data or method not in (None, "GET", "HEAD", "OPTIONS")


def _tool_input(data: dict) -> dict:
    tool_input = data.get("tool_input")
    if isinstance(tool_input, str):
        try:
            tool_input = json.loads(tool_input)
        except json.JSONDecodeError:
            tool_input = {}
    return tool_input if isinstance(tool_input, dict) else {}


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


# ----------------------------------------------------------------------------- mode and verdict


def _bases(data: dict) -> list[Path]:
    roots = data.get("workspace_roots") if isinstance(data.get("workspace_roots"), list) else []
    out = []
    for raw in (data.get("cwd"), *roots, os.environ.get("CLAUDE_PROJECT_DIR"), os.getcwd()):
        if raw:
            out.append(Path(str(raw)))
    return list(dict.fromkeys(out))


def detect(data: dict) -> tuple[bool, Path | None]:
    """(unattended?, the workspace that says so). The environment flag alone is enough."""
    bases = _bases(data)
    if unattended.is_unattended(None):
        return True, bases[0] if bases else None
    for base in bases:
        try:
            resolved = base.resolve()
        except (OSError, RuntimeError):
            continue
        for folder in (resolved, *resolved.parents):
            for candidate in (folder, folder / ".loop-engineer"):
                if unattended.is_unattended(candidate):
                    return True, candidate
    return False, None


def decide(data: dict, *, unattended_mode: bool | None = None,
           workspace: Path | None = None) -> tuple[str | None, list[str]]:
    """(reason to refuse, or None; notes for stderr). A guard bug raises; main() turns that into a verdict."""
    if unattended_mode is None:
        unattended_mode, workspace = detect(data)
    base = Path(str(data.get("cwd") or hook_io.project_dir(data)))
    guard = _Guard(unattended_mode, workspace, base, data)
    if unattended_mode and not data:
        guard.refuse("a tool call the guard could not read")
    else:
        try:
            guard.run(data)
        except ParseError as exc:
            guard.refuse(f"a command the guard cannot read with confidence ({exc})")
    return (guard.blocks[0] if guard.blocks else None), list(dict.fromkeys(guard.notes))


def verdict(data: dict) -> int:
    """The hook's exit code for one payload; the entry calls it when the call needs checking."""
    try:
        flag, workspace = detect(data)
    except Exception:  # noqa: BLE001 - detection failed: the environment flag still decides
        flag, workspace = unattended.is_unattended(None), None
    try:
        reason, notes = decide(data, unattended_mode=flag, workspace=workspace)
    except Exception as exc:  # noqa: BLE001 - a broken guard must not wave an unattended run through
        if not flag:
            return hook_io.allow()
        reason, notes = (f"Loop guard: the guard hook failed ({type(exc).__name__}); an unattended run does not "
                         "proceed past a broken guard"), []
    try:
        for note in notes:
            print(note, file=sys.stderr)
        return hook_io.block(data, reason) if reason else hook_io.allow()
    except Exception:  # noqa: BLE001 - a verdict that cannot be printed is still a verdict
        return 2 if reason else 0
