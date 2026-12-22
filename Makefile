.PHONY: require-python bootstrap sync agent-sync-check docs-check env-probe env-probe-check test verify-committed rule-eval

# On Windows, run every recipe in the bash of Git, also when make starts from
# PowerShell or cmd, and let Python read and write UTF-8 there. A recipe without
# shell syntax is started by make itself, which finds the bash of WSL first; the
# leading exec sends it through SHELL.
ifeq ($(OS),Windows_NT)
SHELL := $(shell git --exec-path)/../../../bin/bash.exe
export PYTHONUTF8 := 1
endif

# Python 3.11+ (tomllib) is required to run the sync script and tests. Each recipe
# discovers one, so a macOS system python3 (often 3.9 without tomllib) can't shadow
# a newer Homebrew python that sits later on PATH. The shell runs the discovery:
# make on Windows garbles a path that holds a non-English user name.
PYTHON ?= $$(./scripts/find_python.sh || printf python3)

# CLAUDE_CONFIG_DIRS: host-local list, separated like PATH, of the Claude
# config dirs that receive the managed surfaces; names with spaces work.
# It is passed only when set. Unset, scripts/sync_codex_config.py discovers
# ~/.claude plus every ~/.claude-* dir holding a .claude.json and prints the
# list before any write. A copy of a relocated dir holds a .claude.json too, so
# discovery skips names that look like a copy or backup and prints each one;
# list a dir explicitly to manage it regardless of its name.
CLAUDE_CONFIG_DIRS_ARG = $(if $(strip $(CLAUDE_CONFIG_DIRS)),--claude-config-dirs '$(subst ','\'',$(CLAUDE_CONFIG_DIRS))')

# Each <name>-SKILL.md template installs as <claude dir>/skills/<name>/SKILL.md.
CLAUDE_SKILL_TEMPLATES = $(sort $(wildcard .agents/host-templates/*-SKILL.md))
# Each <name>-RULE.md template installs as <claude dir>/rules/<name>.md.
CLAUDE_RULE_TEMPLATES = $(sort $(wildcard .agents/host-templates/*-RULE.md))

AGENT_SYNC_COMMAND = "$(PYTHON)" scripts/sync_codex_config.py \
	--python "$(PYTHON)" \
	--agents-template .agents/host-templates/codex-AGENTS.md \
	--hooks-template .agents/host-templates/codex-hooks.toml \
	--preferences-template .agents/host-templates/codex-preferences.toml \
	--status-script scripts/workspace_status.py \
	--claude-status-line-script scripts/claude_status_line.py \
	$(foreach template,$(CLAUDE_SKILL_TEMPLATES),--claude-skill-template "$(template)") \
	$(foreach template,$(CLAUDE_RULE_TEMPLATES),--claude-rule-template "$(template)") \
	$(CLAUDE_CONFIG_DIRS_ARG)

# Stops a target that needs tomllib before Python prints a traceback. The
# bootstrap makes its own check, because it installs what it can without Python.
require-python:
	@"$(PYTHON)" -c 'import tomllib' >/dev/null 2>&1 || { \
		echo "ERROR: this target needs Python 3.11+, and '$(PYTHON)' is not one." >&2; \
		echo "Install it, or set WORKSPACE_META_PYTHON to its path, and run the command again." >&2; \
		exit 1; }

# make exports a CLAUDE_CONFIG_DIRS set on its command line or in the
# environment, so the bootstrap reads the same list or discovers the same dirs.
bootstrap:
	exec bash scripts/bootstrap-local.sh

sync: require-python ## Inspect, confirm, and synchronize workspace-meta-managed host configuration (SYNC_EXPECT='label;label' applies without a prompt only when no other area drifts)
	@$(AGENT_SYNC_COMMAND) $(if $(strip $(value SYNC_EXPECT)),--expect '$(subst ','\'',$(value SYNC_EXPECT))',--interactive)

agent-sync-check: require-python ## Report host Claude/Codex managed-config drift without writing files
	@$(AGENT_SYNC_COMMAND) --check

env-probe: ## Probe this host's capabilities into .agents/env/<host>.yml (rule: .agents/rules/environment-truth.md)
	@exec bash scripts/env_probe.sh

env-probe-check: ## Fail if this host's capability registry is missing or stale (TTL 7d; override ENV_PROBE_TTL_DAYS=N)
	@exec bash scripts/env_probe.sh --check

docs-check: ## Validate workspace-meta documentation structure and routes
	@"$(PYTHON)" scripts/check_documentation.py

test: require-python docs-check ## Run workspace-meta regression tests
	@"$(PYTHON)" -m unittest discover -s tests -v

verify-committed: ## Run make test on a temporary copy in which every file the whitelist admits is committed
	@bash scripts/verify_committed_copy.sh . -- $(MAKE) test PYTHON="$(PYTHON)"

BEFORE ?= main
AFTER ?= .
TRIALS ?= 3
AGENT ?= claude
MODEL ?= $(if $(filter claude,$(AGENT)),claude-opus-5-5,)
JUDGE_MODEL ?=
RULE_EVAL = "$(PYTHON)" scripts/rule_eval.py run --agent $(AGENT) --trials $(TRIALS) \
	$(if $(MODEL),--model "$(MODEL)") $(if $(JUDGE_MODEL),--judge-model "$(JUDGE_MODEL)")

rule-eval: require-python ## Compare agent behavior under two rules versions; uses API credit (AGENT=claude|codex BEFORE=ref AFTER=ref|dir OUT=dir)
	@test -n "$(OUT)" || { echo "set OUT=<directory outside the repository>"; exit 2; }
	@$(RULE_EVAL) --rules "$(BEFORE)" --label before --out "$(OUT)/before"
	@$(RULE_EVAL) --rules "$(AFTER)" --label after --out "$(OUT)/after"
	@"$(PYTHON)" scripts/rule_eval.py compare "$(OUT)/before/results.json" "$(OUT)/after/results.json"
