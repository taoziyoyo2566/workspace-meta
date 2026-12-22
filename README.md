# workspace-meta

One shared set of working rules for [Claude Code](https://code.claude.com/docs)
and [Codex](https://developers.openai.com/codex), kept in Git and installed the
same way on every machine.

Coding agents read their instructions from per-machine config directories and
from each project, so rules that apply to all projects drift apart between
machines and between agents. This repository gives those rules one home: it is
checked out as `~/workspace` itself, and your projects live below it as
independent repositories.

It provides:

- **Shared rules** in [`.agents/rules/`](.agents/rules/) for understanding
  requests, authorization, Git, verification, review, secrets, and more. Each
  topic has one owner file, which agents load when a task needs it.
- **An installer** that updates only the parts of the Claude Code and Codex
  configuration it manages: marked sections and files, and a short
  [list of Codex settings](.agents/host-templates/codex-preferences.toml) that
  it sets to this repository's values. It leaves the rest alone.
- **A session-start check** that warns when the checkout is behind or dirty,
  the machine's capability snapshot is stale, or temporary space runs low.
- **Tests and evaluations** for the installer, the documentation, and how
  agents behave under the rules.

This is a personal setup, published so that its owner's machines can sync from
it. The rules encode one operator's preferences; read them before you install
them.

## Requirements

- Git and `make`
- Python 3.11 or later
- Claude Code, Codex, or both, to use the rules; the installer sets up the
  configuration of both, whether or not they are installed yet
- A global Git identity (`git config --global user.name` and `user.email`), if
  you will commit from this machine

On a new Debian 13 or Ubuntu 24.04 machine, this installs the tools:

```bash
sudo apt update
sudo apt install git make python3 ca-certificates
```

Older releases ship an older Python. On Ubuntu 22.04, also install
`python3.11`; the installer finds it by itself.

## Getting started

Clone into `~/workspace`. The target directory matters, because the rules and
hooks refer to that path. Git creates the directory:

```bash
git clone https://github.com/taoziyoyo2566/workspace-meta.git ~/workspace
cd ~/workspace
```

Check that a suitable Python is found. If this prints no path, install Python
3.11 or later before you go on, because the installer would otherwise skip most
of the configuration:

```bash
./scripts/find_python.sh
```

Preview what would change on this machine. This writes nothing to your agent
configuration, and on a new machine it reports drift and exits with an error,
as expected:

```bash
make agent-sync-check
```

Check that the config directories it lists are the ones you use. Then install,
which creates any that are missing, and confirm that the check now passes:

```bash
make bootstrap
make agent-sync-check
```

Finally, create the machine's capability snapshot, and start a new agent
session. In Codex, run `/hooks` first to review and trust the new hook.

```bash
make env-probe
```

If `~/workspace` already exists, if you use several Claude accounts, or if a
step fails, follow the [setup runbook](docs/runbooks/new-vps.md) (Chinese).

## Usage

Clone each project into its own directory under `projects/`, which the first
clone creates:

```bash
git clone <project-remote> ~/workspace/projects/<project>
```

Projects keep their own Git history, and this repository ignores them.

To update a machine, review the incoming commits, then apply them:

```bash
git fetch origin
git log --oneline HEAD..origin/main
git merge --ff-only --no-overwrite-ignore origin/main
make sync
```

| Command | What it does |
|---|---|
| `make bootstrap` | Install or upgrade everything on this machine, without asking |
| `make sync` | Show configuration drift and apply it after you confirm |
| `make agent-sync-check` | Show configuration drift without writing anything |
| `make env-probe` | Refresh this machine's capability snapshot |
| `make test` | Run the documentation checks and the test suite |

## What is synced

| Location | Holds | Synced by |
|---|---|---|
| `~/workspace/` | Shared rules, templates, and scripts | This repository |
| `~/workspace/projects/<project>/` | A project's code and its own agent instructions | The project's repository |
| `~/.claude*/` and `~/.codex/` | Credentials, trust, permissions, history, and preferences | Nothing, except the parts that `make sync` manages |

The [layer model](.agents/host-templates/README-agents.md) lists every managed
part and who owns the rest.

## Documentation

| Document | Read it to | Language |
|---|---|---|
| [Setup runbook](docs/runbooks/new-vps.md) | Install, update, or troubleshoot a machine | Chinese |
| [Design map](docs/architecture/design-map.md) | Find the rule or component behind a behavior | English |
| [Configuration architecture](docs/architecture/codex-config-management.md) | Understand how the sync works and why | Chinese |
| [Engineering standards](docs/standards/README.md) | Learn the practices behind the rules, with examples | Chinese |
| [Rule evaluation](evals/rules/README.md) | Test how a rule change affects agent behavior | English |
| [claude-mem runbook](docs/runbooks/claude-mem.md) | Run the optional session-history plugin | Chinese |
| [Cross-runtime review](docs/runbooks/cross-runtime-review.md) | Have another vendor's agent review a change | Chinese |
| [Feedback register](feedback-register.md) | See where each rule came from | English |
| [Backlog](docs/backlog.md) | See deferred work and known gaps | English |

## Contributing

[`AGENTS.md`](AGENTS.md) holds the conventions for changing this repository.
Run `make test` before proposing a change.

> [!IMPORTANT]
> This repository is public. Never add credentials, host details, or project
> content. `.gitignore` ignores everything except an explicit list of files,
> and a pre-commit hook rejects files forced past it, so a new file needs its
> own `!<path>` line there.

## License

Released under the [MIT License](LICENSE).
