# Codex Runtime Adapter

Codex-specific mechanics for applying the shared workspace rules.

## Ownership

This file owns only Codex sandbox/escalation, execpolicy, deferred tool
discovery, Codex's project entry files, Codex configuration boundaries, and how
Codex runs as a read-only reviewer for another runtime's session. Semantic
authorization is owned by `authorization.md`; capability-selection triggers are
owned by `capabilities.md`; when another vendor's runtime reviews, and what its
brief fixes, by `review.md` Independent Review. Only the Codex adapter routes
this file; a session of another runtime that has Codex review its work reads
Read-Only Review Runs through `review.md`.

## Sandbox And Escalation

- Run ordinary reads and in-writable-root edits in the active sandbox.
- If an authorized safe operation is technically blocked, request the narrowest
  categorical escalation; the prompt is technical permission only.
- Keep commands unmatched unless a concrete reviewed prefix is safe. A shell,
  interpreter, or arbitrary script prefix cannot prove its payload safe.
- `~/.codex/rules/*.rules` is host-local executable authorization state. Never
  copy it into workspace-meta or a project.

## Capability Mechanics

- Inspect currently exposed tools first.
- Use deferred tool discovery only for a concrete task-shaped need.
- Use native web/docs capabilities without conversational confirmation when
  the shared authorization rule permits the read.
- Use subagents only when active instructions permit delegation and the subtask
  is concrete and independently useful.
- Agent tool names and plugin/skill availability are runtime facts, not portable
  behavior policy.

## Project Entry Files

Under `documentation.md` Project Bootstrap, Codex's entry file is `AGENTS.md`
itself: Codex reads the `AGENTS.md` files from the Git root down to the working
directory, and has no import syntax.

- A project whose agent facts live in another file, such as a `CLAUDE.md`
  owner, gets no Codex adapter. Report the move of those facts to `AGENTS.md`,
  with a thin `CLAUDE.md` adapter left behind, and make it only after the
  operator agrees.
- In a clone of a repository the operator does not own, nothing is written for
  Codex; report the gap.

## Read-Only Review Runs

How another runtime's session has Codex review its work (`review.md`
Independent Review). Checked on codex-cli 0.179.0; after a Codex update, have
a first run and a resumed run each attempt a write, and confirm in each
session record that the write was refused and the settings below held, and
have one usage check, on an account with usage limits, print a decision
rather than `unchecked`, before relying on this section.

- Start each round, a first run or a resume, through the usage check:
  `python3 ~/workspace/scripts/codex_review_round.py -- <command>`, where
  `<command>` is the run below. The script holds a lock on this host for the
  round, reads the account's live usage limits through a one-shot Codex app
  server, and starts the round when what is left covers what a round of that
  kind needs (a resume soon after its previous round needs less), or,
  reported as `unchecked`, when the read fails; it prints its decision and,
  after the round, how the account's usage changed during it, other activity
  on the account included. Keep those lines with the evidence.
  - On `no-go` the round does not start. Run the check again after the
    earliest re-check time it printed, or after the round that holds the lock
    ends; when it printed no time, or the operator will not wait that long,
    report the gap as `review.md` Independent Review says.
  - On `unchecked`, report it, with the reason its line gives, with the
    review's result. When two rounds in a row are `unchecked` on an account
    with usage limits, report that to the operator as a fault in the check.
  - The needs are the script's defaults. Only the operator changes them: for
    every host by approving a change to the defaults, or on one host in the
    settings file the script's `--help` names; a session does not edit that
    file. When the usage change printed for a round is above the need for its
    kind, or the operator changes the reviewer's model, effort, or account
    plan, bring the printed changes and the needs to the operator, with any
    other activity on the account during those rounds that you know of.
- Run `codex exec -s read-only -c 'approvals_reviewer="user"'
  -c 'approval_policy="never"' --ignore-rules --disable hooks --disable apps
  --disable memories --output-schema <schema file> -o <answer file> --json -`
  with the request on stdin, and keep the JSONL events from stdout and the
  answer file. Each setting closes a path around the sandbox:
  - the approval overrides: when a host config selects automatic review
    (`approvals_reviewer` set to `auto_review`, older name
    `guardian_subagent`), approval requests go to that automatic reviewer.
    `approvals_reviewer="user"` takes them from it, and
    `approval_policy="never"` keeps the run from asking for an escalation
    at all. Set both: on 0.179.0 the first alone left the policy at
    `on-request`;
  - `--ignore-rules`: an `allow` rule in user or project `.rules` files runs a
    matching command outside the sandbox, even under `-s read-only`;
  - `--disable hooks`: lifecycle hooks run outside the sandbox at session
    start and resume, such as a status hook that fetches a remote;
  - `--disable apps`: connector apps add tools that can create files or
    drafts in external services;
  - `--disable memories`: when a host config turns memories on, they bring
    notes from other sessions into the review, and a session start can run a
    memory pipeline that writes in the Codex home, outside the sandbox;
  - none of these unloads MCP servers configured for Codex, including those a
    plugin adds: before the first run, confirm that the reviewer's tools
    include no write tool that has not been checked, for example by having it
    list its `mcp__` tools; if one is there, disable that server or limit it
    to read-only tools for the run, or report the gap.

  `--approve-for-me` routes approvals to automatic review with the
  workspace-write sandbox; a review never uses it.
- The JSONL events can leave out a command the sandbox refused. The session
  record under `~/.codex/sessions/` (`$CODEX_HOME/sessions/` when that is
  set), in the file whose name ends with `<thread id>.jsonl` for the thread id
  from `thread.started`, holds each tool call with its output and the settings
  the run applied (`thread_settings_applied`). Check it, not the events or the
  answer, for write attempts, the read-only sandbox, and the approval policy
  `never` before relying on the answer; under these settings a shell write
  fails with `Read-only file system` and a patch is rejected.
- A round that stopped at the usage limit has no usable answer: its session
  record has a `task_complete` event with the error `usage_limit_exceeded`,
  which the usage check's last line says to look for when the account was at
  a limit by the round's end. Do not use its answer; keep its files and lines
  with the evidence, and start it again through the usage check.
- `codex exec resume <session id>` takes no `-s`: resume the reviewer for the
  targeted re-review with `-c 'sandbox_mode="read-only"'`, the same two approval
  overrides, and the same four flags, through the usage check.
  The resumed session keeps the first review's context and appends to the same
  session record.

## Configuration Boundary

Workspace-meta owns only its marked Codex AGENTS/config blocks, the explicitly
listed fields in `codex-preferences.toml`, canonical shared rules, and dedicated
status hook. Model selection, project trust, hook trust, credentials, history
data, unlisted preferences, caches, databases, installed plugins, system skills,
and host approval history remain host-local.
