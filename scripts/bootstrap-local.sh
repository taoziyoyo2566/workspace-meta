#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

case "${1:-}" in
  "")
    ;;
  "--write-codex")
    warn_deprecated_codex_flag=true
    ;;
  "-h"|"--help")
    cat <<'USAGE'
Usage: make bootstrap [CLAUDE_CONFIG_DIRS="DIR:DIR..."]
       [CLAUDE_CONFIG_DIRS="DIR:DIR..."] ./scripts/bootstrap-local.sh [--write-codex]

On Windows, run it in Git Bash and separate the dirs with ";".

The checkout must be ~/workspace, the path every installed piece uses; from
anywhere else the run reports that it is incomplete and exits 1.

Configures host-local workspace-meta integration (per-host; nothing here is
committed — the installer lives in the repo, the generated host files do not):
  - sets this repo's core.hooksPath to .githooks; a missing or non-executable
    pre-commit guard makes the run report that it is incomplete and exit 1
  - checks global git identity without writing identity values
  - synchronizes workspace-meta-owned hooks and status line into settings.json
    of every Claude config dir. CLAUDE_CONFIG_DIRS lists absolute or ~/ paths,
    separated like PATH; unset, the sync discovers ~/.claude plus every
    ~/.claude-* dir holding a .claude.json, skips names that look like a copy
    or backup, and prints both lists before it writes a config dir (without
    Python 3.11+, only the skills and rules are installed, into ~/.claude when
    unset, and the run reports that it is incomplete and exits 1)
  - synchronizes managed blocks into Codex AGENTS.md and config.toml, and
    reconciles declared Codex preference fields while preserving host-local settings:
      * one shared, ordered status evaluator for Claude and Codex
      * a Claude command status line and Codex native TUI status items
      * workspace-meta freshness and uncommitted/unpushed work
      * env capability registry freshness (~/workspace/.agents/env/<host>.yml)
  - installs each .agents/host-templates/<name>-SKILL.md as
    <claude dir>/skills/<name>/SKILL.md, and each <name>-RULE.md as
    <claude dir>/rules/<name>.md, a user rule loaded in every session, in
    every Claude config dir (an existing file without the workspace-meta
    ownership marker is another owner's and is kept), and the Codex global
    routing (~/.codex/AGENTS.md) from .agents/host-templates/

--write-codex is retained as a compatibility alias; Codex managed blocks are now
synchronized safely by default. Review/trust new or changed hooks with /hooks.
USAGE
    exit 0
    ;;
  *)
    echo "Unknown option: $1" >&2
    echo "Run with --help for usage." >&2
    exit 2
    ;;
esac

warn_deprecated_codex_flag="${warn_deprecated_codex_flag:-false}"

info() {
  printf '[workspace-meta] %s\n' "$*"
}

warn() {
  printf '[workspace-meta] WARNING: %s\n' "$*" >&2
}

die() {
  printf '[workspace-meta] ERROR: %s\n' "$*" >&2
  exit 2
}

windows=false
case "${OSTYPE:-}" in
  msys*|cygwin*)
    windows=true
    # The agents and Python take the home from USERPROFILE, whatever HOME says.
    # Write paths as C:/...: Python and Git cannot read /c/..., and the shell
    # does not convert every path, or none with MSYS_NO_PATHCONV set.
    HOME="$(cygpath -m "$USERPROFILE")"
    repo_root="$(cygpath -m "$repo_root")"
    # As in the Makefile: Python would otherwise write the system's code page.
    export PYTHONUTF8=1
    ;;
esac

# ── Claude config dirs and skill and rule templates (validated before any write)
# CLAUDE_CONFIG_DIRS is separated like PATH, so a dir name may contain spaces.
# Unset or blank, the sync engine discovers the config dirs; the no-Python
# fallback cannot, and uses ~/.claude.
parse_claude_config_dirs() {
  local separator=":" rest entry
  if [ "$windows" = true ]; then
    # Windows paths hold a ":", so a list of them is separated by ";".
    case "$1" in
      *\;*|[A-Za-z]:*) separator=";" ;;
    esac
  fi
  rest="$1$separator"
  claude_config_dirs=()
  while [ -n "$rest" ]; do
    entry="${rest%%"$separator"*}"
    rest="${rest#*"$separator"}"
    [ -n "$entry" ] || continue
    case "$entry" in
      *[[:space:]]/*|*[[:space:]]~*|*[[:space:]][A-Za-z]:*)
        die "Claude config dir looks like several paths; separate CLAUDE_CONFIG_DIRS entries with '$separator': $entry"
        ;;
    esac
    case "$entry" in
      "~") entry="$HOME" ;;
      "~/"*) entry="$HOME/${entry:2}" ;;
    esac
    [ "$windows" = false ] || entry="$(cygpath -m "$entry")"
    case "$entry" in
      /*|[A-Za-z]:/*) ;;
      *) die "Claude config dir must be an absolute path or start with ~/: $entry" ;;
    esac
    claude_config_dirs+=("$entry")
  done
}

claude_config_dirs_explicit=false
claude_config_dirs=()
case "${CLAUDE_CONFIG_DIRS:-}" in
  *[![:space:]]*) parse_claude_config_dirs "$CLAUDE_CONFIG_DIRS" ;;
esac
if [ "${#claude_config_dirs[@]}" -gt 0 ]; then
  claude_config_dirs_explicit=true
else
  parse_claude_config_dirs "$HOME/.claude"
fi

# Each <name>-SKILL.md installs as <claude dir>/skills/<name>/SKILL.md, and
# each <name>-RULE.md as <claude dir>/rules/<name>.md; the name and
# ownership-marker rules match the sync engine's, so both paths accept the
# same set and keep the same files.
skill_marker='<!-- workspace-meta managed skill: make sync replaces this file -->'
rule_marker='<!-- workspace-meta managed rule: make sync replaces this file -->'
# Installed before the marker existed; an unmarked copy is still managed.
legacy_unmarked_skills=" env-sync "

# True when the first line after the YAML frontmatter (or the first line,
# without frontmatter) of file $1 is the marker $2.
file_has_marker() {
  local line first=true in_frontmatter=false
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    if [ "$first" = true ]; then
      first=false
      if [ "$line" = "---" ]; then
        in_frontmatter=true
        continue
      fi
    elif [ "$in_frontmatter" = true ]; then
      if [ "$line" = "---" ]; then
        in_frontmatter=false
      fi
      continue
    fi
    [ "$line" = "$2" ]
    return
  done < "$1"
  return 1
}

# Stops unless template $4 is named <name>$2 with a lowercase hyphenated name
# and carries marker $3; $1 names the kind in the message.
validate_template() {
  local name="${4##*/}"
  name="${name%"$2"}"
  case "$name" in
    ""|-*|*-|*--*|*[!abcdefghijklmnopqrstuvwxyz0123456789-]*)
      die "$1 template must be named <name>$2 with a lowercase hyphenated name: $4"
      ;;
  esac
  file_has_marker "$4" "$3" \
    || die "$1 template must carry the ownership marker as the first line after its frontmatter: $4"
}

skill_templates=()
for skill_template in "$repo_root"/.agents/host-templates/*-SKILL.md; do
  [ -f "$skill_template" ] || continue
  validate_template skill -SKILL.md "$skill_marker" "$skill_template"
  skill_templates+=("$skill_template")
done
rule_templates=()
for rule_template in "$repo_root"/.agents/host-templates/*-RULE.md; do
  [ -f "$rule_template" ] || continue
  validate_template rule -RULE.md "$rule_marker" "$rule_template"
  rule_templates+=("$rule_template")
done

valid_git_email() {
  case "$1" in
    *@*.*) ;;
    *) return 1 ;;
  esac

  case "$1" in
    *[[:space:]]*|*@|@*|*..*) return 1 ;;
  esac
}

# What this run could not install; any entry makes the run report failure.
incomplete=()

if ! [ "$repo_root" -ef "$HOME/workspace" ]; then
  incomplete+=("The installed hooks, status line, and rules all point to $HOME/workspace, but this checkout is $repo_root. Clone or move it there.")
fi

# ── git pre-commit guard ─────────────────────────────────────────────────────
hooks_path=".githooks"
prev_hooks_path="$(git -C "$repo_root" config --local --get core.hooksPath || true)"
if [ -n "$prev_hooks_path" ] && [ "$prev_hooks_path" != "$hooks_path" ]; then
  warn "core.hooksPath was '$prev_hooks_path' (stale); correcting to '$hooks_path'"
fi
git -C "$repo_root" config core.hooksPath "$hooks_path"
hook_file="$repo_root/$hooks_path/pre-commit"
if [ -x "$hook_file" ]; then
  info "Git pre-commit guard active: core.hooksPath=$hooks_path"
else
  warn "core.hooksPath=$hooks_path set, but $hook_file is missing or not executable"
  incomplete+=("The pre-commit whitelist guard will not run: $hook_file is missing or not executable. Restore it with git checkout or chmod +x.")
fi

# ── git identity (report only) ───────────────────────────────────────────────
global_name="$(git config --global --get user.name || true)"
global_email="$(git config --global --get user.email || true)"
if [ -n "$global_name" ] && valid_git_email "$global_email"; then
  info "Global git identity present: user.name and plausible user.email are set"
else
  warn "Global git identity missing or invalid; set it manually before committing:"
  [ -n "$global_name" ] || warn "  git config --global user.name '<your name>'"
  valid_git_email "$global_email" || warn "  git config --global user.email '<your email>'"
fi

# ── Agent managed config (Claude config dirs + Codex AGENTS/config) ──────────
[ "$warn_deprecated_codex_flag" = false ] || warn "--write-codex is deprecated; managed agent sync now runs by default."
python_bin="$(bash "$repo_root/scripts/find_python.sh" || true)"
if [ -n "$python_bin" ]; then
  claude_args=()
  # ${a[@]+...} keeps an empty array safe under `set -u` in bash 3.2 (macOS).
  for skill_template in ${skill_templates[@]+"${skill_templates[@]}"}; do
    claude_args+=(--claude-skill-template "$skill_template")
  done
  for rule_template in ${rule_templates[@]+"${rule_templates[@]}"}; do
    claude_args+=(--claude-rule-template "$rule_template")
  done
  # Without an explicit list the engine discovers the config dirs itself.
  if [ "$claude_config_dirs_explicit" = true ]; then
    for claude_config_dir in "${claude_config_dirs[@]}"; do
      claude_args+=(--claude-config-dir "$claude_config_dir")
    done
  fi
  "$python_bin" "$repo_root/scripts/sync_codex_config.py" \
    --python "$python_bin" \
    --agents-template "$repo_root/.agents/host-templates/codex-AGENTS.md" \
    --hooks-template "$repo_root/.agents/host-templates/codex-hooks.toml" \
    --preferences-template "$repo_root/.agents/host-templates/codex-preferences.toml" \
    --status-script "$repo_root/scripts/workspace_status.py" \
    --claude-status-line-script "$repo_root/scripts/claude_status_line.py" \
    ${claude_args[@]+"${claude_args[@]}"}
else
  incomplete+=("No Python 3.11+ was found, so the Claude SessionStart check and status line and all Codex configuration are not installed. Install it, or set WORKSPACE_META_PYTHON to its path.")
  warn "Python 3.11+ with tomllib is unavailable; skipped safe agent configuration synchronization"
  if [ "$claude_config_dirs_explicit" = false ]; then
    warn "config dir discovery needs Python; installing skills and rules into ~/.claude only."
    warn "  Set CLAUDE_CONFIG_DIRS (separated like PATH) to name every Claude config dir."
  fi
  for claude_config_dir in "${claude_config_dirs[@]}"; do
    for skill_template in ${skill_templates[@]+"${skill_templates[@]}"}; do
      skill_name="${skill_template##*/}"
      skill_name="${skill_name%-SKILL.md}"
      skill_file="$claude_config_dir/skills/$skill_name/SKILL.md"
      # A same-named skill without the marker belongs to its owner, as in
      # the sync engine; only a legacy unmarked env-sync is replaced.
      if [ -f "$skill_file" ] && ! file_has_marker "$skill_file" "$skill_marker"; then
        case "$legacy_unmarked_skills" in
          *" $skill_name "*) ;;
          *)
            info "kept $skill_name skill owned outside workspace-meta: $skill_file"
            continue
            ;;
        esac
      fi
      mkdir -p "$(dirname "$skill_file")"
      if [ ! -f "$skill_file" ] || ! cmp -s "$skill_template" "$skill_file"; then
        cp "$skill_template" "$skill_file"
        info "installed $skill_name skill without agent configuration validation: $skill_file"
      else
        info "$skill_name skill already current: $skill_file"
      fi
    done
    for rule_template in ${rule_templates[@]+"${rule_templates[@]}"}; do
      rule_name="${rule_template##*/}"
      rule_name="${rule_name%-RULE.md}"
      rule_file="$claude_config_dir/rules/$rule_name.md"
      # A same-named rule without the marker belongs to its owner, as in the
      # sync engine.
      if [ -f "$rule_file" ] && ! file_has_marker "$rule_file" "$rule_marker"; then
        info "kept $rule_name rule owned outside workspace-meta: $rule_file"
        continue
      fi
      mkdir -p "$(dirname "$rule_file")"
      if [ ! -f "$rule_file" ] || ! cmp -s "$rule_template" "$rule_file"; then
        cp "$rule_template" "$rule_file"
        info "installed $rule_name rule without agent configuration validation: $rule_file"
      else
        info "$rule_name rule already current: $rule_file"
      fi
    done
  done
fi
if [ "${#incomplete[@]}" -gt 0 ]; then
  {
    printf '[workspace-meta] ERROR: Bootstrap incomplete:\n'
    printf '[workspace-meta]   - %s\n' "${incomplete[@]}"
    printf '[workspace-meta] Then run make bootstrap again.\n'
  } >&2
  exit 1
fi
info "Bootstrap complete"
