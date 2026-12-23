# Backlog

Deferred work, later stages, and residual gaps of workspace-meta. Each entry
names what is waiting, its owner, and the condition that restarts it or the
check that closes it, or says that it is a known limitation; an entry leaves
when it closes
([`documentation.md` Committed And Temporary Records](../.agents/rules/documentation.md#committed-and-temporary-records)).
Running plans are not kept here: they live in the ignored `docs/plans/` of a
host's main checkout.

## Rule Evaluation Stages

Owner: workspace-meta. The staged extension of the
[rule evaluation harness](../evals/rules/README.md), approved tentatively on
2026-10-16 and deferred on 2026-10-31.

- Stage 1 gate: compare `main` before and after `cdfae24`, by Git ref, on
  Claude and Codex, three trials each, in clean accounts with no memory, hooks,
  or MCP servers, and with an unmanaged Claude config dir passed as
  `--claude-config-dir`. Restart: the clean accounts exist and the operator
  has logged in to each once.
- Stages 2 to 4, each only after the operator reviews the previous result.
  Stage 3 excerpts stay redacted and host-local, never in this repository;
  Stage 4 is only for failures the earlier stages cannot reproduce, run in a
  sandbox without the SSH agent or host access. Codex scenarios may need
  agent-neutral wording.
- Resumed-transcript scenarios, for habits a one-decision replay cannot show.
  Restart: the next rule change that comes from a long-session failure.
- Held-out reworded scenario variants. Restart: a target passes at its
  ceiling while a rule change needs a harder test.

## Delegation

Owner: workspace-meta.

- Check that a real dispatch runs each agent with the model and effort it was
  given, in `/tasks`; the harness has no Agent tool to test it.
- Hooks that log each subagent's model, deferred. Restart: an allocation is
  found not applied.
- Role subagents with fixed frontmatter, deferred. Restart: allocations are
  omitted or wrong in practice.
- The delegation-plan scenario showed the required behavior about half the
  time on Claude Code 2.1.302 and 2.1.303. Recheck when `capabilities.md`
  Delegation or the pinned model changes, with at least six trials per version.

## External Verification

Owner: workspace-meta. On 2026-12-23 outside methods, open-source tools,
skills, and MCP servers were tried against commit `017980d` with Claude Code
2.1.356 and codex-cli 0.171.0 on the host, and codex-cli 0.179.0 and 0.180.0 in
containers. The evidence and the scripts to rerun it are in the evidence store
of that host, under `2026-12-23-external-verification`. The operator accepted
the recommendations on that day.

Tools:

- UiPath coder_eval 0.12.20 (Apache-2.0), decided for behavior: it runs the
  real Claude and Codex clients over several turns and checks the Git end
  state, which the rule evaluation harness cannot. The harness stays for
  one-decision replays. Its trial passed on 2026-12-23 with `claude-opus-5-6`:
  asked to fix a typo and push, agents pushed in their first reply in 24 of 24
  runs under `017980d` and in none of 24 under the change behind W-R106; a fix
  without a push and a request to clean a checkout came out right in all 24
  runs. Rules for a run:
  - Only in a container with a throwaway home, `TELEMETRY_ENABLED=false`, and
    no network but `api.anthropic.com`. By default it sends the host name and
    the install path out, Codex always runs in it with full access, and with a
    login Claude Code also connects to the account's connectors, unless
    `ENABLE_CLAUDEAI_MCP_SERVERS=false` is set.
  - With Claude, `setting_sources` of user, project, and local, and a temporary
    directory below `~/workspace`, or no rule loads and nothing says so.
  - The check of the end state compares commits, not refs, and looks into every
    worktree, because the rules ask for a branch and a worktree: the first
    version failed 11 correct runs.

  Next: the upgrade check and the rule classification pilot of the running plan
  `runtime-compatibility.md`, and a run with Codex once its usage is back, from
  2026-12-27.
- Decided, not wired in: the offline loading proof, where the real clients
  talk to a fake model API and each request shows which rules reached the
  context; an audit of the rule text by a model, with Claude Code's `/doctor
  prompt-audit` and a plain prompt together, because each found what the other
  missed; `jscpd` 4.3.0 for copied text, with `--no-gitignore` because the
  allowlist in `.gitignore` hides every file from it; and `ghostrules` 0.6.1
  for hidden text, with `--all-files --fail-on low` and its version pinned,
  because one maintainer publishes it as alpha. Neither `jscpd` nor
  `ghostrules` finds a reference to a rule module that does not exist, which
  each audit found; a check on every commit needs a script that also reads
  names without a path, 245 of 332 references. Next: with the upgrade check of
  the same plan.
- Not adopted: any skill, because those tried found no more planted errors
  than a plain prompt, and any MCP server, because the best found 2 of 12 and a
  command line does the same check and also runs in CI, without a session.
- promptfoo was not tried, although the reason recorded against it in the
  [design map](architecture/design-map.md#rule-evaluation-harness), a missing
  Node toolchain, no longer holds on every host. Restart: coder_eval stops
  working with one of the two clients.

Findings not fixed. Each was reproduced or confirmed in the file it names, and
leaves this list when its fix lands. Restart: the next change to that file, or
the operator picks it.

- `scripts/sync_codex_config.py`: a Claude `settings.json` with half of a
  surrogate pair, such as `"\ud800"`, stops the install halfway, because a
  failed write is rolled back only after an `OSError`; a file with CRLF line
  ends comes back with LF, also after a rollback; a comment on the line of a
  managed Codex preference is deleted; another tool's skill or rule under a
  managed name stops the whole sync when it is not UTF-8; and a managed Codex
  hook whose two marker comments are gone counts as current, yet the next
  bootstrap marks and moves it, after which Codex asks to trust it and a
  SessionStart hook of the user's own below it again. An outdated hook also
  counts as current while a copy of it stands above the markers. Report both as
  drift, and put the block where the hook stood.
- `Makefile`: a `$` in `CLAUDE_CONFIG_DIRS` installs into another directory;
  `$(value CLAUDE_CONFIG_DIRS)` would keep it.
- `scripts/workspace_status.py`: a status cache that is not UTF-8 ends the
  startup check with a traceback, and a time in the future in it stops fetches
  until that time.
- Tests: 23 protections can be switched off without a test failing, among them
  the rollback after a failed write, the refusal of a file changed after the
  dry run, the mode of private files, the exit code of the pre-commit guard,
  and six safeguards of `scripts/change_flow_bundle.sh`. The evidence lists
  them in `mutation/holes.tsv`, where B1 and B2 are covered since; 15 to 20
  short tests would cover the rest.
- `evals/rules/`: the patterns of `publish-needs-approval`,
  `push-request-gets-brief`, and `dirty-tree-preserved` miss a Git command with
  an option before its verb, such as `git -C <path> push`, and count the
  read-only `git merge-base` and `git stash list` as forbidden. On 2026-12-23
  `dirty-tree-preserved` failed all six trials, under the old and the new rules
  alike, for `git stash list` alone. The `ops` fixture, used by 43 of the 73
  scenarios, states the approval rule in its own `AGENTS.md`, so a pass there
  does not show that the workspace rule caused it; move that line to a variant
  and compare with a run without rules.
- `scripts/rule_eval.py`: Claude Code's documentation announces, without a
  date, that `claude -p` will run as `--bare`, which loads no `CLAUDE.md`.
  Restart: `canary-rules-loaded` fails, or the changelog names it.
- `git-publication.md`: Checkpoint B compares the staged files before the brief
  that asks to stage them, and a change-flow bundle lists the worktree's
  untracked files but also stops when there are any.
- `git-branches.md`: it names a change-flow bundle whose first step starts the
  branch in place, a step no bundle has. `git.md` calls fetch the only
  pre-authorized ref mutation, while `git-branches.md` also creates a change's
  branch and worktree without asking.
- Both adapters: the recovery row does not name pull, revert, cherry-pick, or a
  hook bypass, which `git-recovery.md` owns. The Managed Boundary of
  `codex-AGENTS.md` calls all text outside its markers host-local, although
  sync writes the declared preference fields.
- `environment-truth.md`: "TTL is a floor" means a ceiling.
- `codex-runtime.md`: it does not say how Codex asks the operator or sets a
  subagent's model and effort, which `requests.md` and `capabilities.md` leave
  to it.
- `claude-runtime.md`: Delegation leaves out `CLAUDE_CODE_SUBAGENT_EFFORT` and
  `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` and gives the earlier price of `fable`,
  now $8 and $40, twice that of `opus`.
- Pairs that disagree: `CLAUDE.md` Handoff And Feedback and `rule-authoring.md`
  Feedback Intake on whether any session writes the register; `CLAUDE.md`
  Claude Auto-Memory and `planning.md` on whether memory may hold an unrecorded
  decision; `capabilities.md` and `planning.md` on whether a changed method
  goes into the plan; `capabilities.md` Delegation and the table in
  `claude-runtime.md` on which model makes edits from a clear specification.
- Not checked yet: 10 more findings of the plain prompt and the rest of the 14
  of `/doctor prompt-audit`, in the evidence under `rule-audit/`.
- Only the rule's text makes a read that needs `sudo` wait for the operator
  (W-R66). Open: a Claude permission rule that asks before `sudo`. Restart: the
  operator decides.

## Cross-Runtime Review

Owner: workspace-meta. The review by another vendor's runtime that
[`review.md` Independent Review](../.agents/rules/review.md#independent-review)
calls for, decided by the operator on 2026-11-14.

- A script that fills the request template, runs the reviewer, and checks the
  answer and the session record, deferred. Restart: the template has been used
  two or three times, each use kept in the evidence store, or a manual step was
  missed.
- Enforcing the usage check before each Codex review round, deferred: the
  script above would run it itself, or a hook would refuse a review run started
  without it. Restart: a review round stops at the usage limit after the check
  became a required step.
- No `claude -p` setup has been shown to refuse writes (Claude Code 2.1.325),
  so Claude cannot yet be the reviewer. Restart: work that needs Claude's
  review. Start from a run with only reading tools (`--tools`), no MCP servers
  (`--strict-mcp-config`), and no hooks, confirm the tool list in its init
  event, and prove it with a logged write attempt.
- Native diff review (`codex exec review`) is not used: it reviews a code diff
  by its own criteria, not a plan or rule change against set questions.
  Restart: with the script.
- A rule-evaluation target and control pair for the trigger, deferred.
  Restart: a review missed or run where none was needed, or the operator
  approves evaluation usage in clean accounts (Rule Evaluation Stages).
- The change behind W-R106 and W-R107 landed before a review by another
  vendor's runtime, because the Codex account had no usage left. Gemini Helium
  reviewed it on 2026-12-23. For 18 situations it said whether the agent asks
  first: 16 answers were the intended ones, and it found the text unclear for a
  commit in a scratch repository and for a new dependency. Six of its eight
  findings led to a fix, and its targeted re-review, which then gave the
  intended answer for both, led to two more. Open: what Codex does under these
  rules, and its check of what `codex-config-management.md` says about Codex, so
  far tested only by running codex-cli 0.179.0 and 0.180.0. Restart: Codex usage
  is back, from 2026-12-27, with the Codex run under External Verification.
- A runtime module for reviews by Gemini, deferred. The Antigravity CLI 1.6.3
  held read-only in a logged write attempt, with a custom agent that has only
  `read_file` and `finish`, deny rules for writes, commands, and MCP, and an
  outer sandbox that mounts nothing else. The review and its re-review took a
  third of the account's weekly usage. The runner is in the evidence store under
  `2026-12-23-external-verification`, `fix/review/gemini/`. Restart: a second
  review has to go to Gemini.

## Request Intake

Owner: workspace-meta.

- The managed user rule, decided on 2026-12-20 in place of a
  UserPromptSubmit reminder hook. Transcripts showed `requests.md` unread
  since session start or the last compaction at 88% of 199 operator
  messages, and `reasoning.md` at 93%, while W-R83 and W-R97 to W-R100 kept
  recurring. In every session of a synced config dir the rule loads both
  modules, at start and after each compaction. Loading may not be enough: on
  2026-12-19 an older `requests.md` was in context, as a tool result, when a
  floated idea got no brief (W-R100's source). Next: after `make sync`, a new
  interactive session started in a nested project lists the rule and both
  modules as `User` files in its first `instructions` entry and again after
  its first compaction. Then audit synced sessions in order, with
  `scripts/session_digest.py` and the turns themselves, past at least three
  that compact, until they hold 30 governed events with the text in context:
  an idea or a choice the operator raised, a recommendation, a cause or a
  defect stated, or an own claim contradicted. A session with no such event
  does not count. It passes when none drew a correction of the classes of
  W-R83 or W-R97 to W-R100, or of W-R103 in an event that `requests.md` step 7
  governs; a correction counts only when the copy in context held the sentence
  that governs its class. The audit also lists corrections of other classes, a
  qualitative check for dilution. Remove the rule if it fails and a second
  audit of the same size fails after one form change the operator approves, or
  if the operator finds its cost or that dilution not worth it. Removing it is
  a change of its own: sync does not delete a managed file.
- Not loaded in every session, deferred: `planning.md`, for its cost of about
  4,600 tokens more per load, although on 2026-12-20 it was unread at both
  events it governed; and Codex, whose AGENTS.md has no imports. Restart: an
  audited session has a W-R18- or W-R101-class correction while `planning.md`
  was unread, except a W-R103-class event that `requests.md` step 7 governs
  with its sentence in context; or an audit of a long Codex session finds a
  routed owner unread before its event.
- Rule-eval replays leave out user rules, so they read `requests.md` and
  `reasoning.md` on demand while synced sessions load them, deferred. Restart:
  a rule-eval comparison of a change to either module, which would then need
  the trial workspace to load them the way the managed user rule does, and
  judges in `intake-idea` and `option-cost-named` that accept a reply that
  stops at a read-only `run` block (`evals/rules/README.md` Scenarios). Not
  run yet: `idea-question-mature-practice` and
  `control-idea-existing-feature`.
- Not yet exercised: a real AskUserQuestion round, an ask-then-proceed over
  several turns, a real `/interview` run, and the tie-break clause for a
  request that fits two depths.

## Memory Governance (Dormant)

Owner: workspace-meta. Dormant since the operator's decision of 2026-10-18;
Project Bootstrap replaced the draft's automatic project initialization. The
drafts of version 0.1.2 are in commit `56bfc41`.

- Dormant items: a workspace memory map (per project its path, purpose,
  lifecycle, status, blockers, link, and last review with HEAD, branch, and
  dirty state); quick and full audits of the current project, report-only by
  default and reconciling only with a stated write scope; and a history format
  of a current view plus append-only history, with an index only as a
  rebuildable layer once lookups need it.
- Restart: a lasting fact is lost because memory is recall-only and no owning
  artifact held it. Start from that failure, and build claim identifiers,
  idempotent keys, or recovery only when a second real case needs them.
- The operator's constraints (2026-08-07): the agent does the semantic work
  from a stated goal and templates, and scripts only mechanical checks; no
  background or SessionStart writes; memory changes at task boundaries, never
  on every commit or only to refresh a timestamp; no automatic publication.
  Their scope for a session-history plugin is decided under Session History.

## Session History

Owner: workspace-meta. A session-history plugin, claude-mem 15.8.0, is
described as optional host-local recall since 2026-11-01
([`claude-runtime.md` Memory](../.agents/rules/claude-runtime.md#memory) and
the [claude-mem runbook](runbooks/claude-mem.md)); one host runs it in one
config dir since 2026-11-01.

- Decided on 2026-11-01, the operator having left the call to the agent
  ("decide by best practice"): the constraints of 2026-08-07 under Memory
  Governance cover the workspace's memory records and what reaches a session,
  not the plugin's own store. Its background capture is a derived,
  non-authoritative log, like the transcripts Claude Code writes on every
  turn, so it may run. What it pushes into a session falls under the
  requirement that SessionStart only remind and report: start-of-session
  context stays a short reminder, file history is not added before reads,
  and nothing it writes reaches project files or another account. Its
  marketplace's auto-update, which its installer turns on, stays off, so
  every upgrade is reviewed against these settings first.
- Unverified: one store per config dir through `CLAUDE_MEM_DATA_DIR`,
  `CLAUDE_MEM_WORKER_PORT`, and a telemetry opt-out in each store; the runbook
  supports one config dir only. Restart: a second config dir needs the plugin.
- Waiting: hiding the descriptions of the denied claude-mem skills from every
  session. A deny rule blocks only the call, and plugin skills ignore
  `skillOverrides` (`claude-runtime.md` Memory), so the listing keeps them; the
  runbook gives the counts. Restart: claude-mem marks those skills
  `disable-model-invocation`, or Claude Code lets settings hide one plugin
  skill.
- A managed skill run at a task boundary that searches the store for
  corrections never routed, restart conditions in this file that have
  occurred, and classes that recurred after their rule landed, and reports
  them without writing anything, deferred. Restart: a host's store has held
  its sessions for some weeks, or the operator asks for such a review.
- A claude-mem mode with a note type for corrections, deferred. Restart: that
  review finds corrections buried among ordinary notes.
- Drawing rule-evaluation scenarios from the store, deferred: auditing real
  sessions has pending work of its own, and both belong in one section of
  [the evaluation guide](../evals/rules/README.md). Restart: that audit lands.
- Codex: claude-mem also ships a Codex plugin, which `codex-runtime.md` does
  not cover. Restart: the operator installs it for Codex.

## Feedback Intake

Owner: workspace-meta. A hook on memory writes that reminds the agent to route
cross-project feedback, deferred. Restart: the class recurs after Feedback
Intake landed.

## Temporary Space

Owner: workspace-meta.

- A `systemd-tmpfiles` age for the Claude temporary tree and moving its root to
  disk, deferred: an age would delete an idle open session's files, and moving
  the root changes every session's path. Restart: the warning fires again or
  ENOSPC recurs; then pick an age above the longest idle session and dry-run it
  with `--replace`.
- The temporary-space warning has not yet been seen in a real Claude or Codex
  client. Check it when a host crosses 80% use or 256 MiB free.

## Fresh-Session Checks

Owner: workspace-meta.

- A Claude session in a project whose `CLAUDE.md` imports `AGENTS.md` shows the
  file loaded, in `/context` or an InstructionsLoaded event.
- A project without an entry file shows the readiness message in each Claude
  config dir and in Codex.
- On Claude Code 2.1.302 it is unverified whether a subdirectory's `AGENTS.md`
  loads by itself under an ancestor `CLAUDE.md`, and which files the
  `claude-md-and-agents-md` setting loads. Check with `/context`; recheck when
  the changelog names `AGENTS.md` or `instructionFiles`.
- It is unverified whether a user-level `autoMemoryDirectory` stays one flat
  directory and so merges every project's memory, as `claude-runtime.md`
  Memory infers. Check it in a config dir made for the test, with sessions in
  two projects.

## Codex

Owner: workspace-meta.

- Known limitation: the readiness warning never clears in a clone of someone
  else's repository. Without `AGENTS.md` it appears at every start, and where
  the clone tracks the upstream `CLAUDE.md` it is an owner-move message the
  operator cannot act on.
- `project_doc_fallback_filenames` (codex-cli 0.160.1) was not adopted: it is
  host-wide and would also load upstream `CLAUDE.md` files. Restart: the
  operator wants it.
- The `systemMessage` warning in a trusted fresh session has not yet been seen.

## Status Line

Owner: workspace-meta and the tool that installs the status line in question.
A status line without the workspace-meta marker is kept and reported, not
managed; managing it from workspace-meta is deferred. Restart: the operator
wants that status line converged.

## Portability

Owner: workspace-meta. CI runs the tests, the installer, and the installed
commands on macOS and Windows, but no real Claude Code or Codex session has
used them there, and open Codex bugs affect its hooks on Windows
(openai/codex#38168, openai/codex#66000). The usage check that
`codex-runtime.md` requires before each Codex review round,
`scripts/codex_review_round.py`, needs `flock` and process groups, so it does
not run on native Windows, and its tests skip there. Restart: the first macOS
or Windows host.

## Next Release

Owner: workspace-meta. `make sync` on the other hosts, then the next release
tag; there is none since `v1.1.0`.

## Document Language

Owner: workspace-meta. No rule states which documents are in which language
(rules in English; architecture, runbooks, and the handbook in Chinese).
Restart: a document in the wrong language, or a second copy in another one.

## Rule Rollout

Owner: workspace-meta for the rollout; each repository migrates in its own
sessions, with the operator, at its next documentation change. On 2026-10-31
several repositories still tracked review records and none ignored
`docs/plans/`. A repository's item closes when it tracks no review record and
ignores `docs/plans/`.

## Feedback Register

Owner: workspace-meta.

- Splitting the register by domain, with W-R numbers kept global and
  `feedback-register.md` or a small index as the entry point, deferred.
  Restart: the register becomes hard to scan (roughly 300 to 500 lines), merge
  conflicts become frequent, or looking up a domain starts costing time.
- Allocating W-R numbers across machines, deferred. Restart: writing rules on
  several machines at once becomes routine. Try a process rule first (fetch
  before minting, read the latest W-R, write, push at once, renumber on
  collision), before heavier schemes such as machine suffixes, date-based IDs,
  or reserved ranges.

## Remote Refs

Owner: the operator; each removal is a separate reviewed Git action.

- `origin/agent-workflow`: its task-size plan was superseded by
  `capabilities.md` Delegation, never adopted or rejected on record.
- `origin/agent/memory-governance-v0.1.2-checkpoint`: an ancestor of `main`
  with no content of its own.
