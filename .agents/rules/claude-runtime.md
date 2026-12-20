# Claude Runtime

Claude Code mechanics for the portable rules. This module never redefines
portable behavior; where it and a shared owner differ, the shared owner
governs.

## Ownership

This file owns Claude Code mechanics: where Claude reads instructions,
settings, skills, and memory; its project entry files; how it asks the
operator; how model, effort, and orchestration features are set; how its
Bash tool runs commands; how a long unattended run keeps going; and whether it
can run as a read-only reviewer for another runtime's session. Portable behavior stays with the shared
owners, chiefly `requests.md`, `capabilities.md`, `documentation.md`, and
`planning.md`. The procedure for writing auto memory and the override of
Claude Code's `!` suggestion stay in the always-loaded Claude adapter
(`CLAUDE.md` Claude Auto-Memory and Commands The User Runs), beside the
runtime's own guidance they adjust. Host values, such as the configured
model and effort, permissions, trust, and installed plugins, stay in each
Claude config dir.

The facts below were verified against Claude Code 2.1.302 on one Linux host,
from the installed binary and its documentation: on code.claude.com the pages
memory, claude-directory, settings, settings-reference,
server-managed-settings, permissions, permission-modes, hooks, skills,
sub-agents, agent-teams, model-config, env-vars, commands, tools-reference,
goal, workflows, worktrees, and changelog; on platform.claude.com pricing,
effort, and the pages on choosing a model. The facts of Bash Tool and
Read-Only Review Runs were verified against 2.1.325, and those of the managed
user rule against 2.1.353. The evidence is kept in the host evidence store.
Re-verify a fact a change relies on after `claude update`, and at once when
the changelog names its feature, then update this file. The features to
watch:

- instruction loading, imports, and discovery, including user rules and their
  imports, or a different set of files in `/context`; `AGENTS.md` and
  `instructionFiles`;
- `CLAUDE_CONFIG_DIR`, and where `.claude.json` lives;
- auto memory and session keying, what `/resume` lists, resuming across
  accounts, loading limits, and subagent memory;
- `/init` and other generators;
- settings precedence, trust, and SessionStart output; skill discovery and
  frontmatter;
- the Agent tool's parameters, subagent frontmatter, the model lineup, prices,
  and the effort advice;
- `/goal`, workflows, AskUserQuestion, and auto mode;
- plugins, including the facts the claude-mem runbook relies on (Memory), and a
  config dir's `remote-settings.json` once it is not `{}`;
- the Bash tool, and how it treats `set -e`;
- print-mode permission and tool options, such as `--permission-mode`,
  `--permission-prompts`, `--tools`, and `--restricted`.

## Configuration Layers

- `CLAUDE.md`, `.claude/CLAUDE.md`, `CLAUDE.local.md`, and unconditional
  `.claude/rules/*.md` load from the working directory and every directory
  above it, so `~/workspace/CLAUDE.md` reaches every project. A
  subdirectory's files load once Claude works in that subdirectory.
- Skills, subagent definitions, and commands are found only up to the
  project's Git root, so a workspace-level `.claude/skills` would not reach the
  projects. A project's `.claude/settings.json` is read only from the directory
  Claude started in.
- The user layer is the config dir: `~/.claude`, or the directory named by
  `CLAUDE_CONFIG_DIR`, as when a second account has its own directory. Each config dir holds its own user `CLAUDE.md`, `rules/`,
  `skills/`, `agents/`, `settings.json`, auto memory, and credentials, and its
  global `.claude.json` (trust, MCP servers) lies inside a relocated config dir
  but at `~/.claude.json` for the default `~/.claude`. Workspace-managed
  surfaces are installed into every config dir the operator uses
  (`README-agents.md`); everything else in a config dir belongs to that
  account.
- Workspace-meta's managed user rule, `<config dir>/rules/workspace-meta.md`,
  imports `requests.md` and `reasoning.md` from `~/workspace/.agents/rules/`.
  By default, imports in user-level files load without the external-import
  approval, so both modules reach every session of the config dir, nested
  projects included, and every subagent that loads the CLAUDE.md hierarchy at
  its start; the docs say the Explore, Plan, and web-fetch agents skip it, and
  a subagent whose definition sets `omitClaudeMd` loads at most the managed
  policy files. A session loads the modules at its start and again after each
  compaction, read from disk each time. The agents it starts can get its loaded
  copy instead of the file: on 2.1.353, the two subagents one session started
  after an edit got the old text, and all 38 of its agents, workflow agents
  included, matched its latest load, reloads after compaction included. So do
  not count on an edit reaching a running session, or the agents it starts,
  before the session compacts; whether anything else refreshes their copy is
  not established. Automatic compaction works like `/compact`, the docs say. A
  run with `--setting-sources project`, or with a `claudeMdExcludes` entry that
  matches the rule, loads neither the rule nor its imports. From a nested
  project, an `@` import in `~/workspace/CLAUDE.md` or in a
  `~/workspace/.claude/rules/` file, and a symlink in that folder, that
  resolves into `.agents/rules/` did not load; the docs make them external
  imports, which load only after that project's approval. Seen on 2.1.353 in
  print mode against a local stand-in for the API, and the agents' copies in
  one interactive session's transcripts, except what is credited to the docs; a
  session's `instructions` entries in its transcript show what loaded. Claude
  Code also skips an instruction file that is in, or links into, a session
  scratchpad, a folder laid out like one
  (`claude/<project>/<session id>/scratchpad` or
  `claude/s/<12 digits>/scratchpad`), or a folder named `.artifact-work`; its
  debug log names each file or folder it skips.
- An organization on a Team or Enterprise plan can push managed settings and a
  managed `CLAUDE.md`. They outrank every other layer and are never edited from
  the workspace.
- Claude reads `AGENTS.md` by itself only when no `CLAUDE.md`,
  `.claude/CLAUDE.md`, or `CLAUDE.local.md` exists in the working directory or
  above it. `~/workspace/CLAUDE.md` is above every project, so a project's
  `AGENTS.md` loads only through a project entry file that imports it. The
  **Project instructions** value `claude-md-and-agents-md` would load every
  ancestor `AGENTS.md`, including the workspace-meta repository's own, into
  every project session, so it is not used here.
- Interactive sessions hold back hooks from every settings file, user settings
  included, until the folder is trusted. Trust is keyed on the Git root, does
  not extend into a nested repository, and is stored per config dir in
  `.claude.json`, so a hook such as the workspace-meta status check runs only
  in a folder trusted under that config dir.
- `/doctor prompt-audit` reports stale or conflicting guidance across the
  instruction files, rules, skills, and subagents Claude loads; use it when
  auditing them.

## Project Entry Files

Under `documentation.md` Project Bootstrap, Claude's entry files are:

- `CLAUDE.md` at the project root, holding the line `@AGENTS.md`; anything more
  in it is Claude-only mechanics for the project. An import resolves relative
  to the file that contains it, so the line is `@../AGENTS.md` in
  `.claude/CLAUDE.md`.
- For a subdirectory's own `AGENTS.md`, a sibling `CLAUDE.md` holding
  `@AGENTS.md`, which Claude loads once it works in that subdirectory.
- In a clone of a repository the operator does not own, only `CLAUDE.local.md`,
  listed in the clone's exclude file
  (`$(git rev-parse --git-common-dir)/info/exclude`). It holds the `@AGENTS.md`
  import when the clone has an `AGENTS.md`, and the survey notes otherwise.

The `project-bootstrap` skill runs the survey and writes these files. `/init`
also analyzes a codebase, but it makes `CLAUDE.md` the owner: its classic flow
ignores `AGENTS.md`, and its newer flow (`CLAUDE_CODE_NEW_INIT=1`, or a
server-side switch) copies the relevant parts of `AGENTS.md` into `CLAUDE.md`.
When the operator runs `/init`, move what it finds into `AGENTS.md` and keep
`CLAUDE.md` as the adapter. `/import` copies `AGENTS.md` into `CLAUDE.md`, which
makes a second authority; do not use it here.

At session start, the workspace-meta status check reports a Git project under
`~/workspace/projects` that has no Claude entry file, or whose entry file does
not import its `AGENTS.md`. Bootstrap it before substantive work, and before
delegating work in it; `documentation.md` Project Bootstrap says which session
may.

Claude Code itself creates auto memory, session transcripts,
`.claude/worktrees/` for worktree sessions and isolated subagents, and
`.claude/settings.local.json` when an approval is kept for the project.
`/team-onboarding` writes `ONBOARDING.md` for people, not for agents. Project
settings, rules, skills, subagents, `.mcp.json`, and output styles are created
deliberately when a project needs them, never by the bootstrap.

## Bash Tool

- In the Bash tool, `set -e` sets the flag, yet a failing line does not stop
  the lines after it. Make each stop explicit in the command text: an `&&`
  chain, `|| exit 1` after each guard, or a script file run with `bash -e`.
- The per-session scratch directory,
  `/tmp/claude-<uid>/<project path slug>/<session id>/scratchpad`, grows with
  the project path, so a Unix socket under it can pass the 108-byte path
  limit. An object with a path-length limit goes where `temporary-files.md`
  Placement says, which governs over the runtime's advice to keep temporary
  files in the scratch directory.

## Memory

- Auto memory is on by default and lives in
  `<config dir>/projects/<project>/memory/`, one directory per Git repository,
  shared by its worktrees. `MEMORY.md` loads at session start, up to 200 lines
  or 25 KB, and again after each compaction (seen on 2.1.353); topic files load
  when Claude reads them.
- Each config dir keeps its own memory, so a session under one config dir does
  not see what another config dir recorded.
- Session transcripts sit in `<config dir>/projects/`, in a folder named
  after the working directory each session started in; the memory folder is
  derived from the Git repository (documented, and seen on 2.1.353).
  `/resume` lists the current worktree's sessions; Ctrl+W widens the list to
  the repository's worktrees and Ctrl+A to every project under the config
  dir, while nested, `/loop`, and `-p` sessions stay out of it. A session
  started in another directory, including one renamed or moved since, is
  looked for with Ctrl+A (not tried in the picker for a renamed one). A
  renamed or moved repository starts a new memory folder, and the earlier one
  stays under the old name (inferred from the folder names; recheck).
- Each transcript records the account that started its session (seen on
  2.1.353). Since 2.1.339 a session resumed in the terminal under another
  account or organization asks first, unless that dialog was turned off,
  offering to exit, change login, or continue in a copy. When `claude -p`
  stops before such a session (rolling out), `--allow-account-switch` lets
  the current sign-in continue it; the flag works only with `--print`.
- `autoMemoryDirectory` and `CLAUDE_CODE_PROJECT_DIR_NAME` each name one fixed
  directory, so either one set at user scope would merge every project's
  memory into one place (the merge is inferred; recheck); leave them unset.
- The agents a session starts got the `MEMORY.md` of its latest load, which can
  be older than the file (all 38 in one session on 2.1.353; see Configuration
  Layers). A subagent does not see the session's conversation; a fork does,
  the docs say.
- Claude accepts any `.git` entry as a repository root, even an empty
  directory. An empty `.git` directory in a parent of several projects makes
  the non-Git directories under it share one memory directory and one trust
  entry (inferred from the code; recheck). Report one when you see it.
- A session-history plugin such as claude-mem is a second recall store. Facts
  from claude-mem 15.8.0, to recheck at its upgrades: its hooks pass tool calls
  and prompts to a background model that condenses them into notes in
  `~/.claude-mem/`, one store per OS user for every config dir; recent notes
  are injected at session start, and its search tools return the rest. What it
  returns is a lead (`problem-follow-up.md`): check it against the owner and
  the current files before relying on it.
- It never keeps what an owner holds: corrections and preferences go to auto
  memory and Feedback Intake, decisions and work state to their records
  (`planning.md`), even when its injected instructions or its tools, such as
  `save_memory` and `work_state_write`, offer to keep them.
- When a full `Read` returns the plugin's note timeline instead of the file
  (claude-mem's file read gate), read the lines you need with `offset` and
  `limit`, which pass, before relying on the file.
- One store per OS user would undo the split per config dir above. Enable such
  a plugin in one config dir only; one store per config dir is untested. Never
  enable it in the config dir passed to rule evaluation as
  `--claude-config-dir`, which stays a clean account.
- What it adds to a session stays a short reminder at start, and besides its
  tool-less note-taking model it runs no agent tasks in the background. Its
  injected memory instructions and welcome hint,
  work-state tools, file history before reads, read gate, folder `CLAUDE.md`
  files, copies of a turn's files, and background agent runs stay off, and so
  does its marketplace's auto-update, so each upgrade is checked against these
  settings first.
- Its bundled skills are denied when, by default, they take over work a
  workspace owner governs (planning, executing, reviewing, handing off, or
  releasing work; goals or progress), write to GitHub or another outside
  service, install software, or read a whole repository into the session.
  `docs/runbooks/claude-mem.md` applies all of this.
- Claude Code facts that runbook relies on, verified on 2.1.316: a
  `settings.json` `env` entry reaches the session's environment, which its
  hooks inherit; a plugin skill ignores `skillOverrides`, and a
  `Skill(<plugin>:<name>)` plus `Skill(<plugin>:<name> *)` pair in
  `permissions.deny` blocks it without and with arguments, while its
  description stays in the skill listing (read from the binary; recheck with
  `/context`); a run with rule evaluation's `--setting-sources project` loads
  no user plugin; plugin auto-update runs after a session's first message, for
  marketplaces whose `autoUpdate` is on, which third-party ones are not until
  an installer sets it.

## Asking The Operator

Whether to ask is decided by `requests.md` Ask Or Proceed. In Claude Code:

- Ask with `AskUserQuestion`: one call holds one to four questions, the most
  important first, each with two to four options. Put the recommended option
  first and end its label with "(Recommended)"; the dialog adds "Other" itself.
- Auto mode tells Claude to keep working rather than stop for clarifying
  questions unless the user or a skill signals otherwise. Ask Or Proceed and an
  `/interview` invocation are that signal.
- An unanswered question blocks the session unless the host sets
  `askUserQuestionTimeout`. A `-p` run and a background session have nobody to
  answer, and a `/goal` run usually has nobody either.
- Subagents cannot ask. Settle the open points before delegating and brief each
  agent as `capabilities.md` Delegation says.
- In plan mode, ask before finalizing the plan; `ExitPlanMode` presents the plan
  for approval.
- The operator can run `/interview` to have a request read at full depth as an
  interview before any work starts.

## Delegation

`capabilities.md` Delegation decides each agent's model and effort; this
section is how to set them. Set both explicitly on every delegated agent, from
that allocation; this rule is the instruction the Agent tool waits for before
it sets an effort.

- Where to set them: the Agent tool's `model` (`haiku`, `sonnet`, `opus`,
  `fable`) and `effort` parameters; a workflow script's `agent()` options
  `model` and `effort`; a recurring subagent definition's `model` and `effort`
  frontmatter.
- What wins: for the model, the call's value, then the definition's, then
  `CLAUDE_CODE_SUBAGENT_MODEL`, then the session model; for effort,
  `CLAUDE_CODE_EFFORT_LEVEL`, then the call's value, then the definition's,
  then the session level, all capped by `maxEffortLevel`. A fork runs on the
  session's own model and effort.
- Models, strongest first: `fable` for the hardest reasoning and long-horizon
  work, at about two and a half times the per-token price of `opus` (list
  prices per million input and output tokens: `fable` $10 and $50, `opus` $4
  and $20) and with long turns; `opus`; `sonnet` for routine coding and
  reading-heavy workers; `haiku` for high-volume mechanical sweeps.
- Effort levels, as Claude Code's documentation describes them for the current
  models: `low` for quick exchanges and small changes reviewed one by one;
  `medium`, the models' own default, for clear-scope day-to-day work; `high`
  for work where verification matters or edge cases are likely; `xhigh` for
  deeper reasoning at a higher token spend; `max` for hard problems worked
  through without the operator, with diminishing returns and a tendency to
  overthink. The configured level stays the floor for judgment work and the
  final synthesis (`capabilities.md`).
- Starting points, relative to the configured model and effort:

| Demand | How | Model | Effort |
|---|---|---|---|
| one lookup whose file is known | main thread | session | session |
| mechanical: broad locate-only search, or edits from a precise spec that tests check | `Explore`, a subagent, or a workflow stage | `sonnet` or `haiku` | `low` to `medium` |
| analytic: clear-scope implementation or analysis | subagent | configured | matched to its depth: `medium` for clear scope, `high` where verification matters |
| judgment: review, verification of results the operator relies on, ambiguous design, the final synthesis | independent verifiers that vote, or the main thread | configured, or `fable` when the operator allows its cost | configured or higher |

- `Explore` and `Plan` start without `CLAUDE.md`; brief them with the rules
  that matter. `claude-code-guide` answers questions about Claude Code and
  defaults to `haiku`; give it the configured model when its answer is
  load-bearing.
- An isolated subagent worktree branches from the remote's default branch, not
  from the current HEAD, unless the setting `worktree.baseRef` is `"head"`. For
  parallel writers on another branch, use no isolation, or propose that setting
  to the operator.
- `/tasks` shows the model and effort each subagent actually ran with; check it
  before reporting the allocation for substantial delegation.
- `max` on broad, open-ended research can run for hours. Give such an agent one
  bounded question.
- The `Workflow` tool runs only with the operator's opt-in, such as ultracode.
  It runs up to 16 agents at once, about the CPU count minus two and never fewer
  than two, unless `CLAUDE_CODE_WORKFLOW_MAX_CONCURRENT_AGENTS` says otherwise;
  queued agents add wall-clock time.
- Plugins are installed per config dir, and which ones is the operator's
  decision. To suggest one, check its components and token cost with
  `claude plugin details`, then propose the install with the
  `authorization.md` brief, naming each config dir it would go into.

## Read-Only Review Runs

No `claude -p` setup has yet been shown read-only: plan mode blocks edits,
yet by default it lets the auto mode classifier approve shell commands when
auto mode is available (`useAutoModeDuringPlan`). Until a logged run on the
installed version shows a setup whose write attempts, shell commands included,
are refused, Claude is not the reviewer `review.md` Independent Review calls
for; record that setup here once one is shown.

## Long Unattended Runs

- When the operator will leave a task running, offer its done state as a
  `/goal` condition: one observable end state, the check that shows it, and
  what must not change; a turn or time bound may be added. `/goal` keeps Claude
  working until a small model judges the condition met from the conversation.
  The operator sets it.
- `/goal` does not change permissions. A protected action still waits for the
  operator; the run prepares it and reports it instead.
- Keep progress visible while it runs, and open the final report with the
  result, the open points, and the actions waiting for the operator.
