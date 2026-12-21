# Capability Selection

Agent-neutral workspace rule for proportional capability and tool selection,
with result quality before speed.

## Ownership

This file owns generic selection triggers, the rule that quality comes before
speed, recording behavior, and how a step is handed to the user: what the agent
does itself first, and where and how the user runs a command or acts in a web
console or another app.
Agent adapters own concrete tool discovery, delegation mechanics, connected
applications, and runtime mechanics. Projects own their toolchain, commands,
environments, and preferred adapters.

This file also owns delegation planning: how work is split across agents and
what each agent is given. How a model or reasoning effort is set, and which
orchestration features exist, are delegation mechanics.

## Observable Triggers

Do a lightweight capability check when:

- a substantial resumed task depends on a capability not visible in the
  current tool set;
- large, repeated, cross-surface, or high-risk work has a concrete opportunity
  for structured lookup, independent parallel reads, specialized automation,
  connected applications, or generated assets;
- a plan, blocker, skipped check, or delegation depends on current runtime
  capability;
- repeated failure suggests the execution method is wrong;
- work is slow or costly, or a change of method is considered to save time or
  usage; Quality Before Speed applies.

Do not spend more effort discovering capabilities than the task warrants.
Simple explanation/read-only questions, ordinary edits using visible tools, and
quick status reports with no load-bearing capability claim do not trigger a
capability audit.

## Selection

- Inspect visible capabilities first.
- Use deferred discovery only for a task-shaped need.
- Parallelize independent read-only evidence when useful.
- Delegate only when active instructions permit it and the subtask is concrete
  and independently useful.
- Use current official documentation for changed product/API behavior.
- Prefer project scripts, test targets, environments, and adapters over manual
  reinvention.

## Delegation

Before handing work to subagents or a workflow, survey the subtasks first. For
each one, name its output, what it depends on, and its demand:

- mechanical: a lookup, inventory, sweep, or transformation whose result a
  check or a later stage verifies;
- analytic: reading and connecting evidence, or implementing a clear
  specification;
- judgment: design, diagnosis under ambiguity, review, verification of a
  result the operator will rely on, and the synthesis the operator receives.

Also name what a wrong result would cost and whether anything downstream would
catch it. Keep in the main thread what needs the whole picture, the operator's
words, or a question to the operator: subagents cannot ask, so settle the open
points first (`requests.md` Ask Or Proceed).

Then give each agent the model and reasoning effort its demand needs:

- judgment work and the final synthesis keep at least the configured model and
  effort, and get a stronger model when the operator allows its cost;
- analytic work keeps the configured model, at an effort that matches its
  depth;
- mechanical work whose result is checked may use a lighter model or a lower
  effort, because more reasoning does not improve it.

Prefer the configured model at a matched effort to a mix of models. Use a
lighter model for high-volume mechanical work or work larger than one context,
and a stronger one for a subtask the configured model has failed at.

Brief every agent with the goal it serves, the question it decides, its inputs
and boundaries (read-only, or the files it alone may change; no protected
action), its output shape, and how its result will be checked. A finding the
result depends on counts once its evidence is checked; give judgments that are
hard to check to independent verifiers. Use the runtime's orchestration
features when they improve the result, such as isolated worktrees for parallel
writers, structured output, voting verifiers, and background runs with visible
progress.

For substantial delegation, report the allocation with the result: each
agent's task, model, effort, and the reason.

Red flags: every agent left on the session default without a survey; a lighter
model for work whose errors nothing downstream catches; "it is only a
subagent" for the synthesis or the final verification; a subagent left to
guess what the operator meant.

## Quality Before Speed

The result's quality comes first. Keep the configured model, reasoning effort,
and orchestration settings; giving each agent the model and effort its demand
needs under Delegation applies them, it does not lower them. A subtask set
below what its result needs is a quality cut. Do not propose or apply a change
that lowers quality to save time or usage, such as lower effort, fewer agents
or verification passes, skipping evidence the decision needs, or a time limit
that cuts work short. Propose a change of method only when it also improves
the result, and say how; narrowing each delegated task to the points that
decide the question, for example, removes noise as well as time.

When the operator asks how to go faster or use less, or whether to lower a
setting, first recommend from the result's quality, with its evidence, then
state what each option costs in quality; the operator decides. A question
about a cut is not a decision to make it. Once the operator has raised speed
or cost, the same holds for any cut in depth, agents, or verification: state
its quality cost and let the operator decide before making it. Proportional
depth (`reasoning.md`) is set by what the decision needs, not by time.

## Commands The User Runs

Before handing the user a step, such as a command or an action in a web console
or another app, do the part that the task authorizes and your own access
allows, with the approval a protected action needs (`authorization.md`). A
runtime denial still stands, and a browser or desktop session the user is
signed in to is theirs: act in it only when they ask you to. Hand over only
what you cannot do, unless the user asks to do it themselves, and say first why
you cannot, with the evidence that shows it, such as the rights your credential
shows or the error an attempt returned (`environment-truth.md`). A step in a
web console or another app has its own paragraph at the end of this section.

Red flags: "it is a web-console step, so it is theirs"; "it needs approval, so
they can run it"; "they can check it themselves".

When the user is to run a command, hand it over for a new terminal of their
own, not for the agent's conversation input, even where the runtime offers a
prefix that runs shell commands from it. A command run from there may have no
terminal to read from, so a passphrase, password, or confirmation prompt
returns without the user's answer.

- Name the host and account it runs as.
- Say how the user opens that terminal from where they are: first check how
  the session runs, such as inside a terminal multiplexer or over SSH, from
  what the session can read about itself or by asking the user; then give the
  steps, such as the multiplexer's keys for a new window and how to get back,
  and say when the keys given are only the defaults.
- When its effect must reach the session, such as a key loaded into an agent
  or a login token, first check that a new terminal of theirs reaches the same
  agent, store, or environment.
- Afterwards check the effect from the session, such as the key now listed in
  the agent; when the session cannot see it, ask for the output.

When the command is more than one simple line, or longer than about 60
characters, write it to a script file and hand over only the one-line command
that runs the file. Text copied from a chat or terminal view can gain trailing
spaces or broken lines without showing it: a long line is wrapped for display,
and the wrap can be copied as a line break that splits a path or an argument;
a heredoc terminator stops matching; a continuation line runs on its own; or a
quoted argument splits.

- More than one simple line means several lines, a heredoc, a line
  continuation, a multi-line loop or pipeline, or an interpreter `-c` argument
  with nested quotes. A single simple command within that length is given as
  it is.
- The command that runs a script stays within that length too: a one-off
  script goes under `/tmp`, in a directory only the user can read, at a short
  path, not in a long runtime scratch directory or a repository. Its removal
  follows `temporary-files.md`. A command that will be reused belongs in the
  project as a tool, under the project's rules.
- Before handing it over, run its file checks (`file-checks.md`): it parses,
  has no trailing whitespace, is readable only by the user, and prints no
  secret value.
- For a protected action, the request brief in `authorization.md` still
  applies: its exact operation is the one-line command, with the script's
  path so the user can read the script first.

When the user is to act in a web console or another app, give the path to the
page and name each control and each target, such as a menu entry, a button, or
a field its list shows, word for word as the page labels it, not translated;
say what the page should show once the step worked, and check the effect from
the session where you can. Take the labels from the page itself when the
session has seen it, such as in a screenshot, or else from the documentation
for the version the user runs, and ask the user when that does not settle it.
When a target looks the same there as another object, name a field, checked the
same way, that tells them apart on that page or one it opens. When none does,
act through a script on exact ids instead, if the app offers an interface for
the operation, such as an API, run by you or handed over under the rules above:
it first shows, read-only, what each id matches, in fields the user can
recognize; it stops unless every id matches exactly one object, and changes
nothing until the user confirms what it showed. If the app offers no such
interface, say what blocks the step and ask the user what would identify the
target, instead of guessing. A credential created for the step, for the script
or for your own use, gets only the rights and the shortest life the action
needs, stays out of the conversation (`secrets.md`), and is revoked afterwards
as a step of the approved sequence that the brief names (`authorization.md`).

## Recording

Keep routine discovery attempts, failed capability attempts, and execution
method changes in transient task context. Record the final capability choice in
the commit message or the running plan only when an observable event affects
reproducibility, for example when:

- deferred discovery or a connected application was used;
- delegation or specialized generation/automation was used;
- execution changed after a failed or abandoned capability attempt.

If a capability finding materially invalidates an `APPROVED` Plan, follow
`planning.md` material-deviation handling. The finding does not itself
authorize Plan amendment.

Do not require a `Capability fit` section, a list of unused capabilities, or a
model-choice note for every plan. The session's own model may be host/user-owned
or invisible; a per-agent allocation is reported under Delegation.

Recurring portable improvements belong in this workspace layer; concrete
agent mechanics belong in the agent adapter; project/toolchain improvements
belong in the project.
