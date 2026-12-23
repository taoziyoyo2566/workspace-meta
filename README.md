# workspace-meta

[![checks](https://github.com/taoziyoyo2566/workspace-meta/actions/workflows/checks.yml/badge.svg?branch=main)](https://github.com/taoziyoyo2566/workspace-meta/actions/workflows/checks.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**One set of working rules for [Claude Code](https://code.claude.com/docs) and
[Codex](https://developers.openai.com/codex), kept in Git and installed the
same way on every Linux, macOS, and Windows machine you use.**

Both agents read their instructions from files on each machine and in each
project, and those copies soon differ. workspace-meta keeps the rules in one
place: you clone it as `~/workspace`, put your projects below it, and run one
installer. Every session in there then works by the same rules, whichever
agent and machine you use.

These are one person's rules, ready to use as they are.
[Read them](#the-rules) before you install them. To change them,
[fork the repository](#make-it-yours) first.

## What changes

| When | The agent | Rule |
|---|---|---|
| You suggest an idea or ask "should we…?" | checks it first, then answers with one recommendation and its evidence, before building anything | [requests](.agents/rules/requests.md) |
| You report one bug | also looks for the same mistake elsewhere, and lists what it finds | [requests](.agents/rules/requests.md#similar-problems) |
| The next step is a commit, a push, a deployment, or a `sudo` command | says what will happen, to what, and how to undo it, then waits for your yes | [authorization](.agents/rules/authorization.md) |
| It finds changes it did not make | does not touch them: no reset, no stash, no cleanup | [git](.agents/rules/git.md) |
| A check could not run | tells you that it did not run, and never counts it as passed | [verification](.agents/rules/verification.md) |
| You ask for a review | changes none of your files, and lists the problems it found by severity | [review](.agents/rules/review.md) |

Before a push, for example, you see something like this:

```text
What will happen: push commit 3f2a91c to main
Why now: the fix is finished, and all tests pass
Target and scope: 2 files; the GitHub repository is public
Expected effect: the fix is live for everyone who pulls main
Risks and recovery: low; a revert commit undoes it

Exact operation:
git push origin main

Please confirm whether to proceed.
```

These are instructions to a model, not a lock: an agent can still get one
wrong. Keep the permission prompts of your agent switched on.

You also get:

- **A check at the start of each session**, in both agents. It prints nothing
  when everything is in order, and otherwise tells you what to do:

  ```text
  workspace-meta: governance is behind origin/main; read what is new:
  git -C ~/workspace log -p HEAD..origin/main; then update as ~/workspace/README.md describes
  ```

- **A status line** for Claude Code, unless you already have one: branch, model,
  context used, what is left of the five-hour limit, tokens of the last request,
  and estimated cost.

  ```text
  ~/workspace/projects/shop:main  Opus 5.6 high  ctx:31%  5h:60%left(2h00m)  last in:12.0k cw:3.0k cr:295.0k out:800  sess ~$4.200
  ```

- **Three skills** for Claude Code. The one you type yourself is `/interview`: it
  asks you questions until an unclear request is clear.

## Install

### 1. Get the tools

You need Claude Code, Codex, or both, which this repository does not install,
and Git, `make`, and Python 3.11 or later:

| System | Command |
|---|---|
| Debian 12, Ubuntu 24.04, or later | `sudo apt update && sudo apt install git make python3 ca-certificates` |
| Ubuntu 22.04 | `sudo apt update && sudo apt install git make python3.11 ca-certificates` |
| macOS, with [Homebrew](https://brew.sh) | `brew install python` |
| Windows 10 or 11, in PowerShell | `winget install Git.Git Python.Python.3.13 ezwinports.make` |
| WSL 2 | as on Linux, inside WSL |

> [!IMPORTANT]
> **On Windows, open Git Bash after that and run every other command on this
> page in it.** Git for Windows installs it. Windows and WSL have separate home
> directories, so install in each one where you run an agent.

Every push is [tested](.github/workflows/checks.yml) on Linux, macOS, and
Windows, but on macOS and Windows no real agent session has used it yet.

### 2. Clone and install

The place matters: the rules and the installed files all refer to
`~/workspace`. If you already have a folder of that name, rename it first, for
example with `mv ~/workspace ~/workspace-old`.

```bash
git clone https://github.com/taoziyoyo2566/workspace-meta.git ~/workspace
cd ~/workspace
make agent-sync-check
```

The last command changes nothing. Its output is long; scroll up to the start,
which lists the Claude directories it found. On a new machine every line says
`DRIFT` and the command ends with an error, as expected. If the directories are
the right ones, install:

```bash
make bootstrap
make env-probe
```

`make env-probe` notes which common tools, such as Docker and Python, work on
this machine. The session-start check asks you to repeat it once a week.

### 3. Start a new session

- **Claude Code**: quit it and start it again. To see that it works, start it
  in `~/workspace`, type `/context all`, and look for `CLAUDE.md` under
  **Memory files**.
- **Codex**: run `/hooks`, review the workspace-meta hook, and trust it. Then
  start a new session.

`make agent-sync-check` now shows `OK` on every line, or `kept` for something
of your own that it did not change.

If a step fails, or your Claude directories are not named like `~/.claude` and
`~/.claude-work`, continue with the [setup runbook](docs/runbooks/new-vps.md)
(Chinese).

<details>
<summary>Known problem: Codex on Windows</summary>

Open bugs in Codex can keep the session-start check from running on Windows
([#38168](https://github.com/openai/codex/issues/38168)) or from finding your
home directory ([#66000](https://github.com/openai/codex/issues/66000)). In
the second case it may say `status evaluator changed or is unavailable` at
every start, and `make sync` does not help. The rules do not depend on that
check: Codex reads them from its `AGENTS.md`.

</details>

## Everyday use

Clone your projects into `~/workspace/projects`, or move them there. Each one
stays a Git repository of its own, which this one ignores:

```bash
git clone <url> ~/workspace/projects/<name>
```

Claude Code keeps sessions and notes per folder, so a project you move starts
without its old ones. If a project has no `AGENTS.md` or `CLAUDE.md`, the agent
writes them with its first answer there, tells you, and does not commit them;
the session-start check only announces it.

Update when a session tells you that you are behind. Read what is new first,
because your agents will follow it, and close the list with `q`:

```bash
cd ~/workspace
git fetch
git log -p HEAD..origin/main
```

If you agree with it, take it, and start a new session:

```bash
git merge --ff-only --no-overwrite-ignore origin/main
make sync
```

| Command | What it does |
|---|---|
| `make sync` | shows what would change in your agent configuration, and asks before it writes |
| `make agent-sync-check` | shows the same, and never writes |
| `make bootstrap` | installs or repairs everything, without asking |

## What the installer changes

| Place | What it installs |
|---|---|
| `~/.claude/settings.json` | one `SessionStart` hook, and the status line if you have none |
| `~/.claude/skills/` | `env-sync`, `interview`, and `project-bootstrap` |
| `~/.claude/rules/workspace-meta.md` | a file that loads the two rules every session needs |
| `~/.codex/AGENTS.md` | a marked block that tells Codex which rule to read when |
| `~/.codex/config.toml` | a marked block with the hook, and [three settings](.agents/host-templates/codex-preferences.toml) |
| `~/workspace/.git/config` | a pre-commit hook for this repository |

It keeps everything else: logins, permissions, trusted projects, model choice,
and your own hooks, instructions, and skills. Two things of yours can change:

- **Codex settings**: history is saved, even if you had switched that off, and
  limited to 5 MiB, so Codex deletes the oldest entries. The items in its status
  line are replaced.
- **A skill of your own named `env-sync`** is replaced.

A second Claude account gets the same pieces if its directory is named like
`~/.claude-work` and you have logged in to it once. Sessions outside
`~/workspace` get the check, the status line, and the two rules about requests
and reasoning; the other rules apply only below it.

The hook runs a script from your checkout, and only while the script is the
exact version you installed. After an update it stops and says so until you
have run `make sync`. Its only network access is a `git fetch` of this
repository.

<details>
<summary>Remove it again</summary>

1. In `~/.claude/settings.json`, delete the `SessionStart` entry and the
   `statusLine` whose commands end in `workspace-meta-managed-…`.
2. In `~/.claude`, delete `rules/workspace-meta.md` and, in `skills`,
   `env-sync`, `interview`, and `project-bootstrap`, unless you wrote one
   yourself. Do steps 1 and 2 for each further Claude account too.
3. In `~/.codex/AGENTS.md` and `~/.codex/config.toml`, delete everything from
   the line with `BEGIN workspace-meta managed` to the line with
   `END workspace-meta managed`. Keep any other table you find between them,
   such as `[mcp_servers.…]`: Codex could save its own settings there under an
   earlier version. In `config.toml`, `persistence`, `max_bytes`, and
   `status_line` stay behind; delete them if you do not want them. If you had
   switched history off, set `persistence = "none"` again.
4. Move your projects out of `~/workspace/projects`. Then delete `~/workspace`,
   `~/.cache/workspace-meta`, and, if it exists,
   `~/.local/share/workspace-meta`, where agents keep evidence of their work.

</details>

## The rules

Each topic has one file. An agent does not read them all: a short index,
[`CLAUDE.md`](CLAUDE.md) for Claude Code and
[a block in `AGENTS.md`](.agents/host-templates/codex-AGENTS.md) for Codex,
says which file to open for which task. In Claude Code, the index and the two
rules that always load add about 24 KB of text to each session.

| Topic | Rules |
|---|---|
| Understand the task | [requests](.agents/rules/requests.md), [reasoning](.agents/rules/reasoning.md), [planning](.agents/rules/planning.md) |
| Ask before acting | [authorization](.agents/rules/authorization.md), [secrets](.agents/rules/secrets.md) |
| Use Git | [inspection](.agents/rules/git.md), [branches](.agents/rules/git-branches.md), [publication](.agents/rules/git-publication.md), [integration](.agents/rules/git-integration.md), [recovery](.agents/rules/git-recovery.md) |
| Release and deploy | [releases](.agents/rules/releases.md), [deployment](.agents/rules/deployment.md) |
| Do the work | [implementation](.agents/rules/implementation.md), [documentation](.agents/rules/documentation.md), [tools and delegation](.agents/rules/capabilities.md), [facts about the machine](.agents/rules/environment-truth.md), [temporary files](.agents/rules/temporary-files.md) |
| Check the work | [file checks](.agents/rules/file-checks.md), [verification](.agents/rules/verification.md), [review](.agents/rules/review.md), [follow-up](.agents/rules/problem-follow-up.md) |
| Use each agent well | [Claude Code](.agents/rules/claude-runtime.md), [Codex](.agents/rules/codex-runtime.md) |
| Write rules | [rule authoring](.agents/rules/rule-authoring.md) |

## Make it yours

Fork the repository, clone your fork as `~/workspace`, and edit the files in
`.agents/rules/`. If you have already installed this one, point it at your fork:

```bash
git -C ~/workspace remote set-url origin <address of your fork>
```

A changed rule applies from the next session on. After a change to a template
or a script, run `make sync`. The session-start check then follows your fork.

## Documentation

| Document | Read it to | Language |
|---|---|---|
| [Setup runbook](docs/runbooks/new-vps.md) | install, update, or repair a machine | Chinese |
| [Design map](docs/architecture/design-map.md) | find the rule or script behind something you noticed | English |
| [Configuration architecture](docs/architecture/codex-config-management.md) | understand how the sync works and why | Chinese |
| [Configuration layers](.agents/host-templates/README-agents.md) | see who owns which part of the agent configuration | English |
| [Engineering standards](docs/standards/README.md) | learn the practices behind the rules, with examples | Chinese |
| [Rule evaluation](evals/rules/README.md) | measure how a rule change alters what agents do | English |
| [Feedback register](feedback-register.md) | see where each rule came from | English |
| [Backlog](docs/backlog.md) | see known gaps and postponed work | English |

## Contributing

[`AGENTS.md`](AGENTS.md) holds the conventions for changing this repository.
Run `make test` before you propose a change.

> [!IMPORTANT]
> This repository is public. Never add credentials, details of a machine, or
> project content. Git ignores a new file until `.gitignore` allows it, so add
> a `!<path>` line there.

## License

[MIT](LICENSE)
