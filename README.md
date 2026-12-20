# workspace-meta

This repository **is** the `~/workspace` directory root. It exists to sync the
**cross-project governance layer** — shared rules and their Claude/Codex adapters
across all projects on this user's machines — plus the small bootstrap needed to
install them safely. Runtime state and project contents remain outside its scope.

The GitHub repo is named `workspace-meta`; the local directory is `~/workspace`.
The names are independent — the binding is only the remote URL (`git remote -v`).

## Why it exists

Rules live in three layers, each with its own sync channel:

| Layer | Holds | Sync channel |
|---|---|---|
| every agent config dir: each Claude config dir in `CLAUDE_CONFIG_DIRS` (such as `~/.claude/`) and `~/.codex/` | credentials, authorization, trust, caches, history data, auto memory, host preferences | **none — except explicitly declared managed fields** |
| `~/workspace/` root | cross-project methodology, provenance, host templates, bootstrap | **this repo** |
| `~/workspace/projects/<project>/` | project-specific `AGENTS.md` and its `CLAUDE.md` adapter, `.claude/`, `.agents/`, `.codex/`, governance docs | the project's own repo |

The full five-layer model, with organization-managed settings above and
project-local personal files below, is in
`.agents/host-templates/README-agents.md`.

### Workspace directory layout

The `~/workspace` root is intentionally reserved for workspace-meta governance:
shared rules, adapters, templates, and bootstrap scripts.
Independent project repositories live below `~/workspace/projects/<project>/`.
Each project keeps its own nearest `.git` root, so project Git commands do not
mix with workspace-meta history.

Before this repo, the middle layer belonged to no repository: an edit on one
machine was invisible everywhere else, while the existing "multi-machine sync"
rules only covered project-repo artifacts. This repo closes that gap.
Provenance: `feedback-register.md` entry **W-R26**.

### Design decisions

- **Reverse-whitelist `.gitignore`** — `*` ignores everything; only the
  governance files are explicitly allowed back in. Tracking scope is defined by
  configuration, not by discipline: even `git add -A` at the root stages
  nothing, and polluting the repo requires an explicit `git add -f`.
- **Pre-commit guard closes the `git add -f` hole** — `.githooks/pre-commit`
  rejects any staged path that the ignore rules would match (only force-adds
  can produce one). The verdict derives from `.gitignore` via
  `check-ignore --no-index` (the `--no-index` matters: plain `check-ignore`
  skips index-resident paths, exactly where force-added files sit), so there
  is no second list to drift. Deletions are exempt — removing a bad file must
  always work. Enable per machine: `git config core.hooksPath .githooks`
  (dot-prefixed so the dir stays out of the way and is unmistakably a *git*
  hook, not a Claude Code/Codex `hooks` block).
- **Nested project repos are safe** — git always resolves the *nearest*
  `.git`, so commands inside any project see only that project's repo. The one
  side effect: running git in a *non-repo* subdirectory (scratch dirs) now
  resolves to this repo instead of erroring; the whitelist keeps its status
  clean, so this is cosmetic.
- **Per-host runtime facts stay local by design** — identity values,
  credentials, Codex trust state, approval rules, caches, histories, and generated
  `.agents/env/<host>.yml` capability snapshots are never synced. Each machine
  probes its own dated environment facts; only the probe schema and behavior are
  versioned.
- **Agent configuration uses narrow managed surfaces, not home-directory
  mirrors** — the versioned templates converge only marked Codex sections, an
  explicit allowlist of stable Codex preference fields, and, in every Claude
  config dir (`CLAUDE_CONFIG_DIRS`), one dedicated SessionStart group, the
  status line, the managed skills, and the managed user rule. Every config dir
  the operator uses is one instance of the host user layer. Both agents call
  the same ordered startup-status evaluator; interactive status lines use each
  client's native extension contract.
  Model choice, project trust, hook trust hashes, local guidance outside the
  managed surfaces, `default.rules`, auth, plugins, other skills, MCP servers,
  auto memory, databases, history data, unlisted preferences, logs, and caches
  remain host-local per config dir. Full design:
  `docs/architecture/codex-config-management.md`; layer model and managed
  surfaces: `.agents/host-templates/README-agents.md`; provenance: W-R28 and
  W-R74.
- **Portable agent rules are modular and have one owner** — the workspace
  `CLAUDE.md` and installed Codex AGENTS block are compact adapters. Shared
  authorization, task-shaped Git including the change flow, releases and
  versions, deployment, understanding requests, planning/handoff, technical
  reasoning, implementation shape, documentation information architecture
  including project bootstrap, file checks, verification, review, proposals
  and problem follow-up, capability selection and delegation, temporary files,
  secret/environment safety, and rule authoring live under `.agents/rules/`;
  agent runtime mechanics are explicit (`claude-runtime.md`,
  `codex-runtime.md`), and projects keep only topology, commands, schemas,
  operational constraints, and stricter deltas. Domain catalog:
  `docs/architecture/design-map.md`; provenance: W-R32, W-R37, W-R38, W-R39,
  W-R43, W-R53–W-R61, and W-R71–W-R73.
- **Permission intent is portable; executable authorization is host-local** —
  the shared authorization owner says that native search, URL retrieval, remote
  read queries, and ordinary inspection need no conversational confirmation;
  both resident adapters route to it. Concrete outside-sandbox allow/prompt
  decisions live in the operator's
  `~/.codex/rules/*.rules` and are never copied into this repository. This keeps
  credentials, paths, and accumulated approvals out of Git while avoiding
  repeated per-site prompts. Protected-action proposals, requests for the
  operator to run them, and consent requests also use a portable action brief
  covering purpose, target, effect, risk, exclusions, checks, and the exact
  approval boundary; the host prompt remains technical permission only.
  Provenance: W-R29 and W-R34–W-R35.
- **Git publication uses result review plus one command bundle** — Codex first
  presents the validated change result, then one exact, copyable bundle
  containing applicable add/commit/push/PR commands. The operator may authorize
  Codex to run that unchanged bundle once or run it personally and have Codex
  verify the result read-only. Natural-language confirmation is sufficient; a
  technical permission prompt is never semantic authorization. W-R31 refines
  W-R30 without weakening its content-review boundary.
- **Rejected alternatives**: file-sync tools (syncthing/rsync) — no history,
  no merge, concurrent register edits would overwrite each other; symlinking
  from another repo — indirection plus mixing concerns with unrelated repos.

## Documentation map

- [Engineering standards handbook (中文)](docs/standards/README.md) explains
  design, development, review, implementation, and delivery with short examples
  and primary-source rationale. Shared rules remain the canonical owners.
- [Design map](docs/architecture/design-map.md) is the one catalog of
  functions and domains: each owner's key sections, its route, what enforces
  it, what a project may add, and the symptoms that point to it. Start there
  when an agent or an integration misbehaves.
- [Configuration architecture](docs/architecture/codex-config-management.md)
  explains managed surfaces, ownership boundaries, and synchronization design.
- [Agent configuration ownership](.agents/host-templates/README-agents.md)
  owns the layer model and the list of managed and host-local surfaces.
- [New VPS runbook](docs/runbooks/new-vps.md) owns installation, activation,
  recovery, and troubleshooting procedures.
- [claude-mem runbook](docs/runbooks/claude-mem.md) owns installing, checking,
  upgrading, and rolling back the optional session-history plugin on a host.
- [Cross-runtime review runbook](docs/runbooks/cross-runtime-review.md) holds
  the request template and output schemas for a review by another vendor's
  agent runtime.
- [Feedback register](feedback-register.md) preserves rule provenance and
  historical dispositions; `.agents/rules/` contains the current behavior.
- [Backlog](docs/backlog.md) holds deferred work, later stages, and residual
  gaps. Running plans live in the ignored `docs/plans/` of a host's main
  checkout and are never committed.
- [Rule evaluation](evals/rules/README.md) replays incident scenarios against
  a headless agent with two rules versions (`make rule-eval`), to judge a rule
  change by the behavior it produces.

## Daily workflow

- **After editing** governance files or host templates: review/verify the
  workspace-meta result, report whether it is local-only/unpublished, then use
  `.agents/rules/git-publication.md` when synchronization is intended.
- **When resuming work on any machine**: let the SessionStart evaluator fetch
  and report behind/ahead/dirty state. If the workspace rule layer is behind,
  review the exact update before changing the checkout; pulling stays deliberate
  so conflicts never happen unattended.
  `make sync` is the daily host-configuration workflow: it first validates and
  reports all managed areas, for Codex and for every Claude config dir in
  `CLAUDE_CONFIG_DIRS`, then applies drift only after an explicit `Y`. When the
  variable is unset, the list is `~/.claude` plus each `~/.claude-*` directory
  holding a `.claude.json`, minus names that look like copies or backups, and
  both lists are printed first; set the variable (colon-separated) to choose the
  dirs on a host. With `SYNC_EXPECT='label;label'` (labels as the status lines
  print them), `make sync` applies without asking when every drifted area is
  listed, and refuses, writing nothing, when any other area drifted.
  `make agent-sync-check` reuses the same diagnostics without prompting or
  writing. `make bootstrap` remains the full installation/upgrade entry point,
  including repository-local Git hook initialization and identity checks. The
  shared synchronizer prevalidates Claude JSON and Codex TOML, migrates legacy
  workspace-meta hook groups, and atomically converges only changed managed
  files. It requires Python 3.11+ (`tomllib`). Changed Codex hooks must be
  reviewed again with `/hooks`.
- **Commits follow W-R25**: Conventional Commits (`<type>(<scope>): <subject>`,
  subject = what, body = why); identity gate before committing
  (`git config --show-origin user.name user.email` must resolve from the
  host's *global* gitconfig to the current operator); **no trailers**
  (`Co-Authored-By`, `Signed-off-by`); post-commit `git log -1` self-check.
  `scripts/change_flow_bundle.sh check|commit|retire DIR` runs a reviewed
  change-flow bundle from a bundle directory whose fingerprints bind the
  reviewed tree and message. It stops on the drifts it checks (refs, content,
  message, identity, staging, a worktree of another repository, an ignored
  file the merge would overwrite, push configuration that would send more
  than `main`), retires only the change's own worktree without `--force` and
  only when everything in it is tracked, and leaves the push between `commit`
  and `retire` as its own command, printed as `cd <repo> && git push ...`
  with the reviewed commit as its source.
  `make verify-committed` runs `make test` on a temporary copy in which every
  file the whitelist admits is committed, before the commit is made.

## Onboarding a machine

The complete new-VPS installation sequence, host-private configuration
boundaries, post-change activation steps, and troubleshooting are documented in
[`docs/runbooks/new-vps.md`](docs/runbooks/new-vps.md). This README keeps only
the minimal entry point; follow the runbook for the detailed procedure.

`~/workspace` already exists and is non-empty (the normal case):

```bash
cd ~/workspace
git init -b main
git remote add origin https://github.com/taoziyoyo2566/workspace-meta.git
git fetch origin
git checkout main   # if local copies of the tracked files diverged: back them
                    # up first, checkout, then diff-merge the local-only edits
```

Fresh machine (no `~/workspace` yet) — clone with an explicit target dir,
otherwise git would create a `workspace-meta/` directory:

```bash
git clone https://github.com/taoziyoyo2566/workspace-meta.git ~/workspace
```

Place independent project checkouts below the workspace project boundary:

```bash
mkdir -p ~/workspace/projects
git clone <project-remote> ~/workspace/projects/<project>
```

Either way, run the host-local bootstrap from the repo root:

```bash
make bootstrap
```

The bootstrap is idempotent and host-local. It:

- sets `git config core.hooksPath .githooks` for this repo, warns if the
  previous value was stale, and verifies the `pre-commit` guard is actually
  present and executable at that path;
- checks `git config --global user.name` and whether `user.email` has a
  plausible email shape, but never writes identity values (W-R25/W-R14: those
  live only in each host's `~/.gitconfig`);
- installs one SessionStart handler for Codex and for **every** Claude config
  dir in `CLAUDE_CONFIG_DIRS`. All handlers invoke
  `scripts/workspace_status.py`, which evaluates in a stable order: repository
  availability and dirty state, bounded remote fetch, one post-fetch
  ahead/behind snapshot, environment-registry freshness, free space on the
  agent's temporary filesystem, then, in a Git project under
  `~/workspace/projects/`, whether the project has an entry file for the agent
  in use;
- emits no hook output when healthy and otherwise emits one JSON
  `systemMessage`; a temporary-space or project-readiness warning also reaches
  the agent as `hookSpecificOutput.additionalContext`. Remote-unavailable
  warnings are rate-limited through `~/.cache/workspace-meta/status.json`;
  behind, dirty/unpushed, and stale-registry states remain visible;
- pins the evaluator SHA-256 in each installed command. An evaluator change is
  therefore an auditable hook-command change instead of silently changing the
  meaning of an already trusted command;
- installs a hash-pinned Claude `statusLine.command` in each Claude config dir
  that renders directory, branch, model with its effort level and a fast-mode
  marker, context use, five-hour remaining usage marked `left` with reset
  countdown, current token/cache detail, and Claude's own session-cost
  estimate. An existing `statusLine` without the workspace-meta marker belongs
  to another owner: it is kept and reported, never overwritten. Codex uses the
  native ordered item list owned by the repository preferences template;
- installs the managed **user rule** `rules/workspace-meta.md` in every
  Claude config dir, marked as workspace-meta's (an existing unmarked file of
  that name is another owner's and is kept). It holds no rules of its own: it
  imports `requests.md` and `reasoning.md` from `~/workspace/.agents/rules/`,
  so Claude Code loads both in every session of the config dir, at session
  start and again after each compaction;
- installs the managed **skills** `env-sync`, `project-bootstrap`, and
  `interview` into `skills/<name>/` of every Claude config dir, each marked as
  workspace-meta's (an existing unmarked skill of the same name is another
  owner's and is kept), and
  synchronizes the workspace-wide Codex router/safety floor into a managed
  block in `~/.codex/AGENTS.md`. The versioned root `CLAUDE.md` is Claude's
  thin adapter; both route to the same portable modules. Existing Codex
  content outside the managed block is preserved, and bootstrap warns if
  `AGENTS.override.md` would shadow it;
- reconciles only the declared Codex preference fields in
  `.agents/host-templates/codex-preferences.toml`; existing unowned `config.toml`
  fields, comments, hook state, and sections are preserved.

Managed installs are idempotent and convergent for both agents. The legacy
`--write-codex` option remains accepted as a compatibility alias, but synchronization
runs safely by default. All targets are rendered and parsed before the first write;
ambiguous groups containing both workspace-meta and user handlers are rejected.
Codex requires reviewing/trusting new or changed hooks via `/hooks` before they
run. Claude settings outside the dedicated workspace-meta group and status-line
field are preserved.

Nothing under any agent config dir (`~/.claude`, other Claude config dirs, or
`~/.codex`) is committed to this repo (they are outside `~/workspace` and
per-host by design — W-R26). The root `CLAUDE.md`, shared rules, templates, and
installer are the versioned carriers; generated host files are not.

## Caveats

- **This workspace-meta repository is intentionally PUBLIC.** Public visibility
  is the operator-approved synchronization topology, not permission to publish
  arbitrary workspace or host state. Only explicitly whitelisted, portable
  workspace-meta material may enter Git; project content and host-local/private
  runtime state remain outside it.
- **Never widen the whitelist toward project content.** A new
  *workspace-level* rule file gets one `!<file>` line in `.gitignore`;
  anything project-specific belongs in that project's repo.
- **Never add host-local state** — names/emails, credential values, `auth.json`,
  Codex approval rules, trust hashes, and generated capability snapshots remain
  outside Git.
- **Never mirror an agent home wholesale.** Add a managed field only after
  classifying its ownership in `.agents/host-templates/README-agents.md`.
- **Register merge conflicts**: entries are append-style and usually
  auto-merge. The real hazard is a **W-R number collision** when two machines
  mint entries concurrently — current model assumes a single writer at a time;
  on collision, renumber the later entry before pushing.
