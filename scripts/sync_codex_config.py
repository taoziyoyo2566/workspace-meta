#!/usr/bin/env python3
"""Synchronize workspace-meta-owned host agent configuration."""

from __future__ import annotations

import argparse
import copy
from collections import Counter, namedtuple
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shlex
import stat
import sys
import tempfile
import tomllib


AGENTS_BEGIN = "<!-- BEGIN workspace-meta managed Codex guidance -->"
AGENTS_END = "<!-- END workspace-meta managed Codex guidance -->"
HOOKS_BEGIN = "# BEGIN workspace-meta managed Codex hooks"
HOOKS_END = "# END workspace-meta managed Codex hooks"
COMMAND_PLACEHOLDER = "__WORKSPACE_META_STATUS_COMMAND__"
MANAGED_HOOK_MARKER = "workspace-meta-managed-status-v2"
MANAGED_CLAUDE_STATUS_LINE_MARKER = "workspace-meta-managed-claude-status-line-v2"
MANAGED_HOOK_MARKER_PATTERN = re.compile(
    r"workspace-meta-managed-status-v\d+(?=$|[^A-Za-z0-9_-])"
)
MANAGED_CLAUDE_STATUS_LINE_MARKER_PATTERN = re.compile(
    r"workspace-meta-managed-claude-status-line-v\d+(?=$|[^A-Za-z0-9_-])"
)
# The path separator in an installed command on Windows, where no form of a path
# suits every shell: Git Bash drops a backslash, and cmd reads "/" as an option.
# Claude Code runs its commands in Git Bash or PowerShell, Codex in PowerShell
# or cmd.
WINDOWS_SEPARATORS = {"claude": "/", "codex": "\\"}
# A Windows path that, apart from its separators, each of these shells reads as
# one unquoted word.
WINDOWS_PATH_WORD = re.compile(r"(?:[A-Za-z]:\\)?[\w.~+-]+(?:\\[\w.~+-]+)*")
LEGACY_AGENTS_SHA256 = "d0894e6420d4d168e08984172b2f3a22b2edc375fb6ea9f2404274c38771bbc2"
# How each hook began that workspace-meta installed before its marked block. A
# phrase from inside one would also match a hook of the user's own.
LEGACY_HOOK_STARTS = (
    'behind=$(git -C "$HOME/workspace" fetch origin --quiet 2>/dev/null && '
    'git -C "$HOME/workspace" rev-list --count HEAD..origin/main ',
    'out=$(bash "$HOME/workspace/scripts/env_probe.sh" --check 2>&1) || printf ',
    'wm="$HOME/workspace"; d=$(git -C "$wm" status --porcelain 2>/dev/null); '
    'a=$(git -C "$wm" rev-list --count origin/main..HEAD ',
)


class SyncError(RuntimeError):
    pass


HookRenderResult = namedtuple(
    "HookRenderResult",
    ("content", "action", "definition_changed", "boundary_drift"),
)

PreferenceRenderResult = namedtuple(
    "PreferenceRenderResult", ("content", "action", "changed_paths", "drift")
)
PreferenceDrift = namedtuple("PreferenceDrift", ("path", "current", "expected"))
ManagedFieldDrift = namedtuple(
    "ManagedFieldDrift", ("name", "current", "expected", "change")
)
ComponentDrift = namedtuple(
    "ComponentDrift", ("name", "script_name", "fields", "pin_only")
)


ManagedArea = namedtuple(
    "ManagedArea",
    (
        "label",
        "path",
        "drifted",
        "managed_value",
        "repository_value",
        "current_value",
        "preference_drift",
        "hook_definition_changed",
        "component_drift",
        "kept",
    ),
    defaults=((), False, None, None),
)
SyncPlan = namedtuple("SyncPlan", ("areas", "updates"))
PlannedUpdate = namedtuple(
    "PlannedUpdate", ("path", "existed", "current", "content")
)

PREFERENCE_ALLOWED_PATHS = {
    "history.max_bytes",
    "history.persistence",
    "tui.status_line",
}
PREFERENCE_SECTIONS = {path.split(".", 1)[0] for path in PREFERENCE_ALLOWED_PATHS}
SKILL_TEMPLATE_SUFFIX = "-SKILL.md"
SKILL_NAME_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
STATUS_LINE_KEPT = "statusLine owned outside workspace-meta"
# Every managed skill template carries this line first after its frontmatter.
# An installed SKILL.md without it belongs to another owner and is kept.
SKILL_OWNERSHIP_MARKER = (
    "<!-- workspace-meta managed skill: make sync replaces this file -->"
)
SKILL_KEPT = "skill owned outside workspace-meta"
# Skills workspace-meta installed before the marker existed: an unmarked copy
# of one is still managed, converges, and gains the marker.
LEGACY_UNMARKED_SKILLS = ("env-sync",)
# A <name>-RULE.md template installs as <config dir>/rules/<name>.md, a user
# rule that Claude Code loads in every session of that config dir. Its marker
# works like the skill marker; Claude Code strips the HTML comment before the
# rule reaches the model.
RULE_TEMPLATE_SUFFIX = "-RULE.md"
RULE_OWNERSHIP_MARKER = (
    "<!-- workspace-meta managed rule: make sync replaces this file -->"
)
RULE_KEPT = "rule owned outside workspace-meta"
# Discovery skips a ~/.claude-* name that looks like a copy or backup of a
# config dir: a "-", "_" or "." separated part that is a copy word or starts
# with a backup prefix, a "~", or a date at the end such as 20261017. An
# explicit CLAUDE_CONFIG_DIRS list can still name one.
CONFIG_DIR_COPY_WORDS = ("old", "orig", "copy", "tmp")
CONFIG_DIR_BACKUP_PREFIXES = ("bak", "backup")
CONFIG_DIR_NAME_SEPARATORS = re.compile(r"[-_.]")
CONFIG_DIR_DATE_SUFFIX = re.compile(
    r"(?<!\d)(?:19|20)\d{2}([-_.]?)(?:0[1-9]|1[0-2])\1(?:0[1-9]|[12]\d|3[01])$"
)
# A space before "/", "~", or a drive means two paths were joined, not a name;
# on Windows so does a ":" that ends no drive letter.
JOINED_PATHS = re.compile(
    r"\s(?:[/~]|[A-Za-z]:[/\\])" + (r"|(?<!^[A-Za-z]):" if os.name == "nt" else "")
)
MISSING = object()
# What a generated command is compared by. Another structure version writes
# these fields in another form, so then only the version is reported.
COMMAND_FIELDS = (
    "script path",
    "expected script SHA-256",
    "command target",
    "command interpreter",
    "hash-mismatch recovery command",
)
COMMAND_VERSION_FIELD = "command structure version"


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8") if path.exists() else ""
    except UnicodeError as exc:
        raise SyncError(f"file is not valid UTF-8: {path}") from exc


def atomic_write(path: Path, content: str) -> None:
    if path.is_symlink():
        # Keep the link, for example into a dotfiles repository, and write the
        # file it names.
        path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        os.chmod(tmp_path, existing_mode)
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


def validate_marked_template(content: str, begin: str, end: str, label: str) -> str:
    if content.count(begin) != 1 or content.count(end) != 1:
        raise SyncError(f"{label} template must contain exactly one managed block")
    if content.index(begin) >= content.index(end):
        raise SyncError(f"{label} managed block markers are reversed")
    return content.strip() + "\n"


def marked_span(content: str, begin: str, end: str) -> tuple[int, int]:
    """Where a destination's one managed block starts and ends, markers included."""

    if content.count(begin) != 1 or content.count(end) != 1:
        raise SyncError("destination has incomplete or duplicate managed block markers")
    start, close = content.index(begin), content.index(end)
    if start > close:
        raise SyncError(
            "destination has reversed managed block markers; move the BEGIN line "
            "to just above the managed text and the END line to just below it"
        )
    return start, close + len(end)


def join_managed(before: str, managed: str, after: str) -> str:
    """The managed block between the text around it, a blank line from each."""

    pieces = (before.rstrip(), managed.strip(), after.strip("\n"))
    return "\n\n".join(piece for piece in pieces if piece) + "\n"


def replace_marked_block(current: str, managed: str, begin: str, end: str) -> str:
    start, finish = marked_span(current, begin, end)
    if current[start:finish] == managed.strip():
        return current
    return join_managed(current[:start], managed, current[finish:])


def render_agents(template_path: Path, destination: Path) -> tuple[str, str]:
    managed = validate_marked_template(
        read_text(template_path), AGENTS_BEGIN, AGENTS_END, "AGENTS"
    )
    current = read_text(destination)
    if not current:
        return managed, "installed"
    if AGENTS_BEGIN in current or AGENTS_END in current:
        result = replace_marked_block(current, managed, AGENTS_BEGIN, AGENTS_END)
        return result, "already current" if result == current else "updated"
    if hashlib.sha256(current.encode()).hexdigest() == LEGACY_AGENTS_SHA256:
        return managed, "migrated legacy file"
    return (
        join_managed(current, managed, ""),
        "appended managed block; preserved existing unmanaged guidance",
    )


def windows_short_path(path: str) -> str:
    """The 8.3 name of an existing path, or the path itself without one."""

    import ctypes

    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetShortPathNameW(path, buffer, len(buffer))
    return buffer.value if 0 < length < len(buffer) else path


def interpreter_word(
    python_bin: str, agent: str, windows: bool = os.name == "nt"
) -> str:
    """The interpreter as the one word that starts a command ``agent`` runs.

    On Windows the word stays unquoted, because PowerShell prints a quoted path
    instead of running it; a path with a space is written by its short name.
    """

    if not windows:
        return shlex.quote(python_bin)
    path = str(PureWindowsPath(python_bin))
    if not WINDOWS_PATH_WORD.fullmatch(path):
        path = windows_short_path(path)
    if not WINDOWS_PATH_WORD.fullmatch(path):
        raise SyncError(
            f"the Python path {python_bin!r} cannot be written for every Windows "
            "shell and has no short name; install Python under a path without "
            "spaces, or set WORKSPACE_META_PYTHON to such an interpreter"
        )
    return path.replace("\\", WINDOWS_SEPARATORS[agent])


def build_pinned_command(
    agent: str,
    script: Path,
    installed_name: str,
    python_bin: str,
    arguments: tuple[str, ...],
    on_mismatch: str,
    marker: str,
) -> str:
    """One command line that runs ``script`` only while its bytes are unchanged.

    Every shell reads the program alike: it holds no character that one of them
    expands or unquotes inside double quotes. Python reads the script once and
    runs the bytes it hashed; ``-I`` keeps it from importing a module out of the
    session's project, where the command starts.
    """

    digest = hashlib.sha256(script.read_bytes()).hexdigest()
    argv = ",".join(("p", *(f"'{argument}'" for argument in arguments)))
    return (
        f"{interpreter_word(python_bin, agent)} -I -X utf8 "
        '-c "import hashlib,json,os,sys; '
        f"p=os.path.expanduser('~/workspace/scripts/{installed_name}'); "
        f"expected='{digest}'; "
        "s=open(p,'rb').read() if os.access(p,os.R_OK) else b''; "
        f"sys.argv=[{argv}]; "
        "exec(compile(s,p,'exec')) if hashlib.sha256(s).hexdigest()==expected "
        f'else print({on_mismatch})" {marker}'
    )


def build_status_command(agent: str, status_script: Path, python_bin: str = "python3") -> str:
    return build_pinned_command(
        agent,
        status_script,
        "workspace_status.py",
        python_bin,
        ("--agent", agent),
        "json.dumps({'systemMessage':'workspace-meta status evaluator changed or "
        "is unavailable. Run: make -C ~/workspace sync'})",
        MANAGED_HOOK_MARKER,
    )


def build_claude_status_line_command(
    status_line_script: Path, python_bin: str = "python3"
) -> str:
    return build_pinned_command(
        "claude",
        status_line_script,
        "claude_status_line.py",
        python_bin,
        (),
        "'workspace-meta status line changed or is unavailable; "
        "run: make -C ~/workspace sync',end=''",
        MANAGED_CLAUDE_STATUS_LINE_MARKER,
    )


def is_managed_hook(command: object) -> bool:
    """Whether workspace-meta installed this SessionStart command."""

    return isinstance(command, str) and (
        command.startswith(LEGACY_HOOK_STARTS)
        or MANAGED_HOOK_MARKER_PATTERN.search(command) is not None
    )


def _handler_commands(group: object) -> list[object]:
    handlers = group.get("hooks") if isinstance(group, dict) else None
    if not isinstance(handlers, list):
        return []
    return [
        handler.get("command") if isinstance(handler, dict) else None
        for handler in handlers
    ]


def _toml_lines(content: str) -> list[str]:
    """A TOML text's lines with their ends. Only a newline ends one, while
    ``str.splitlines`` also splits a comment at U+2028 and its like."""

    return re.findall(r"[^\n]*\n|[^\n]+", content)


def _is_blank_or_comment(line: str) -> bool:
    return not line.strip() or line.lstrip().startswith("#")


def managed_hook_groups(
    lines: list[str], first: int, last: int
) -> list[tuple[int, int]]:
    """The managed SessionStart groups that start between two lines.

    Each is its first line and the line after its last value: a comment below
    that is about what follows. A handler below the last line stays outside.
    """

    headers = _toml_headers(lines)
    groups: list[tuple[int, int]] = []
    for position, (start, name, is_array) in enumerate(headers):
        if name != "hooks.SessionStart" or not is_array or not first <= start <= last:
            continue
        following = next(
            (
                index
                for index, other, _ in headers[position + 1 :]
                if not other.startswith("hooks.SessionStart.")
            ),
            len(lines),
        )
        end, state = start, None
        for index in range(start, min(following, last + 1)):
            if state is not None or not _is_blank_or_comment(lines[index]):
                end = index + 1
            state, _ = _scan_toml_fragment(lines[index], state, 0)
        group = parse_codex_toml("".join(lines[start:end]))["hooks"]["SessionStart"][0]
        commands = _handler_commands(group)
        managed = [command for command in commands if is_managed_hook(command)]
        if managed and len(managed) != len(commands):
            raise SyncError(
                "workspace-meta hook shares a SessionStart group with an unmanaged "
                "hook; split it manually before bootstrap"
            )
        if managed:
            groups.append((start, end))
    return groups


def split_managed_hooks(
    parsed: dict[str, object],
) -> tuple[list[tuple[int, object]], dict[str, object]]:
    """The managed SessionStart groups with their positions, and all the rest."""

    rest = copy.deepcopy(parsed)
    hooks = rest.get("hooks")
    if not isinstance(hooks, dict):
        return [], rest
    managed: list[tuple[int, object]] = []
    groups = hooks.get("SessionStart")
    if isinstance(groups, list):
        managed = [
            (index, group)
            for index, group in enumerate(groups)
            if any(map(is_managed_hook, _handler_commands(group)))
        ]
        owned = {index for index, _ in managed}
        hooks["SessionStart"] = [
            group for index, group in enumerate(groups) if index not in owned
        ]
        if not hooks["SessionStart"]:
            del hooks["SessionStart"]
    if not hooks:
        # An empty table sets nothing, before the update or after it.
        del rest["hooks"]
    return managed, rest


def remove_legacy_hooks(content: str) -> tuple[str, int]:
    lines = _toml_lines(content)
    removable = managed_hook_groups(lines, 0, len(lines))
    for start, end in reversed(removable):
        del lines[start:end]
    return "".join(lines), len(removable)


def insert_before_hook_state(content: str, managed: str) -> str:
    match = re.search(r"(?m)^\[hooks\.state(?:\]|\.)", content)
    position = match.start() if match else len(content)
    return join_managed(content[:position], managed, content[position:])


def replace_hook_managed_block(
    current: str, managed: str
) -> tuple[str, tuple[str, ...]]:
    """Replace the managed hook and move everything else out of its block.

    Codex writes its own settings before a comment that ends the file, and so
    before a closing marker on a line of its own: being inside the markers does
    not make a setting workspace-meta's. What stands before the hook stays
    before it, because Codex keys hook trust by position. Returns the new text
    and the tables that had settings inside the markers.
    """

    start, finish = marked_span(current, HOOKS_BEGIN, HOOKS_END)
    if current[start:finish] == managed.strip():
        return current, ()

    lines = _toml_lines(current)
    first = next(index for index, line in enumerate(lines) if HOOKS_BEGIN in line)
    last = next(index for index, line in enumerate(lines) if HOOKS_END in line)
    groups = managed_hook_groups(lines, first, last)
    position = groups[0][0] if groups else last + 1
    owned = {index for begin, end in groups for index in range(begin, end)}

    before: list[str] = []
    after: list[str] = []
    for index, line in enumerate(lines):
        if index in owned:
            continue
        kept = line
        if index in (first, last):
            kept = line.replace(HOOKS_BEGIN, "").replace(HOOKS_END, "")
            if not kept.strip():
                continue
        (before if index < position else after).append(kept)

    headers = _toml_headers(lines)
    moved = [
        name
        for index, name, _ in headers
        if first < index <= last and index not in owned
    ]
    next_header = min((index for index, _, _ in headers if index > first), default=last)
    if not all(map(_is_blank_or_comment, lines[first + 1 : min(next_header, last)])):
        # Values of the table above the block, which its opening comment does
        # not end.
        above = [name for index, name, _ in headers if index < first]
        moved.insert(0, above[-1] if above else "top-level settings")

    return join_managed("".join(before), managed, "".join(after)), tuple(moved)


def _hook_boundary_drift(
    current: str, moved: tuple[str, ...]
) -> tuple[ManagedFieldDrift, ...]:
    if moved:
        return (
            ManagedFieldDrift(
                "managed boundary",
                "also inside the markers: " + ", ".join(moved),
                "only the managed hook inside the markers",
                "~ managed boundary: settings of other owners move out unchanged",
            ),
        )
    closing_line = next(line for line in _toml_lines(current) if HOOKS_END in line)
    return (
        ManagedFieldDrift(
            "managed boundary",
            (
                "closing marker on a line of its own"
                if closing_line.strip() == HOOKS_END
                else "other comments or formatting"
            ),
            "closing marker on the line of the last managed value",
            "~ managed boundary: the block is laid out anew with the same values",
        ),
    )


def render_hooks(
    template_path: Path, destination: Path, status_script: Path, python_bin: str = "python3"
) -> HookRenderResult:
    template = read_text(template_path)
    if template.count(COMMAND_PLACEHOLDER) != 1:
        raise SyncError("Codex hook template must contain one status-command placeholder")
    template = template.replace(
        COMMAND_PLACEHOLDER, build_status_command("codex", status_script, python_bin)
    )
    managed = validate_marked_template(template, HOOKS_BEGIN, HOOKS_END, "hooks")
    current = read_text(destination)
    current_hooks, current_rest = split_managed_hooks(parse_codex_toml(current))
    marked = HOOKS_BEGIN in current or HOOKS_END in current
    moved: tuple[str, ...] = ()
    migrated = 0
    if marked:
        result, moved = replace_hook_managed_block(current, managed)
    else:
        without_legacy, migrated = remove_legacy_hooks(current)
        result = insert_before_hook_state(without_legacy, managed)

    try:
        rendered = tomllib.loads(result)
    except tomllib.TOMLDecodeError as exc:
        raise SyncError(f"refusing to write invalid Codex TOML: {exc}") from exc
    result_hooks, result_rest = split_managed_hooks(rendered)
    if result_rest != current_rest:
        raise SyncError(
            "refusing a hook update that changes settings workspace-meta does not own"
        )

    if result == current:
        return HookRenderResult(result, "already current", False, ())
    definition_changed = result_hooks != current_hooks
    boundary_drift: tuple[ManagedFieldDrift, ...] = ()
    if marked and (moved or not definition_changed):
        boundary_drift = _hook_boundary_drift(current, moved)
    if migrated:
        action = f"updated; migrated {migrated} legacy hook group(s)"
    elif moved:
        action = "moved other settings out of the managed block"
        if definition_changed:
            action = f"updated; {action}"
    else:
        action = "installed or updated"
    return HookRenderResult(result, action, definition_changed, boundary_drift)


def load_preferences(template_path: Path) -> dict[tuple[str, str], object]:
    """Load and validate the small set of Codex fields workspace-meta owns."""

    try:
        settings = tomllib.loads(read_text(template_path))
    except tomllib.TOMLDecodeError as exc:
        raise SyncError(f"Codex preferences template is invalid TOML: {exc}") from exc
    if not isinstance(settings, dict) or not settings:
        raise SyncError("Codex preferences template must contain a non-empty TOML table")

    targets: dict[tuple[str, str], object] = {}
    for section, values in settings.items():
        if section not in PREFERENCE_SECTIONS or not isinstance(values, dict):
            raise SyncError(
                f"Codex preferences template may contain only direct tables for: "
                f"{', '.join(sorted(PREFERENCE_SECTIONS))}"
            )
        for key, value in values.items():
            path = f"{section}.{key}"
            if path not in PREFERENCE_ALLOWED_PATHS:
                raise SyncError(f"Codex preference is not in the managed allowlist: {path}")
            if path == "history.persistence" and value not in {"save-all", "none"}:
                raise SyncError("history.persistence must be save-all or none")
            if path == "history.max_bytes" and (
                type(value) is not int or value <= 0
            ):
                raise SyncError("history.max_bytes must be a positive integer")
            if path == "tui.status_line" and (
                not isinstance(value, list) or not all(isinstance(item, str) for item in value)
            ):
                raise SyncError("tui.status_line must be an array of strings")
            targets[(section, key)] = value

    if not targets:
        raise SyncError("Codex preferences template contains no managed fields")
    return targets


def parse_codex_toml(content: str) -> dict[str, object]:
    try:
        parsed = tomllib.loads(content)
    except tomllib.TOMLDecodeError as exc:
        raise SyncError(f"refusing to reconcile invalid Codex TOML: {exc}") from exc
    if not isinstance(parsed, dict):
        raise SyncError("Codex TOML root must be a table")
    return parsed


def _strip_toml_comment(line: str) -> str:
    state: str | None = None
    index = 0
    while index < len(line):
        if state == "basic":
            if line[index] == "\\":
                index += 2
            elif line[index] == '"':
                state = None
                index += 1
            else:
                index += 1
            continue
        if state == "literal":
            if line[index] == "'":
                state = None
            index += 1
            continue
        if state == "multiline_basic":
            if line.startswith('"""', index):
                state = None
                index += 3
            else:
                index += 1
            continue
        if state == "multiline_literal":
            if line.startswith("'''", index):
                state = None
                index += 3
            else:
                index += 1
            continue
        if line.startswith('"""', index):
            state = "multiline_basic"
            index += 3
        elif line.startswith("'''", index):
            state = "multiline_literal"
            index += 3
        elif line[index] == '"':
            state = "basic"
            index += 1
        elif line[index] == "'":
            state = "literal"
            index += 1
        elif line[index] == "#":
            return line[:index]
        else:
            index += 1
    return line


def _toml_header(line: str) -> tuple[str, bool] | None:
    candidate = _strip_toml_comment(line).strip()
    if candidate.startswith('[[') and candidate.endswith(']]'):
        return candidate[2:-2].strip(), True
    if candidate.startswith("[") and candidate.endswith("]"):
        return candidate[1:-1].strip(), False
    return None


def _toml_headers(lines: list[str]) -> list[tuple[int, str, bool]]:
    headers: list[tuple[int, str, bool]] = []
    state: str | None = None
    depth = 0
    for index, line in enumerate(lines):
        if state is None and depth == 0:
            header = _toml_header(line)
            if header:
                name, is_array = header
                headers.append((index, name, is_array))
        state, depth = _scan_toml_fragment(line, state, depth)
    return headers


def _table_spans(
    lines: list[str], headers: list[tuple[int, str, bool]] | None = None
) -> dict[str, tuple[int, int]]:
    headers = _toml_headers(lines) if headers is None else headers

    spans: dict[str, tuple[int, int]] = {}
    for header_index, (start, name, is_array) in enumerate(headers):
        if is_array:
            continue
        end = len(lines)
        if header_index + 1 < len(headers):
            end = headers[header_index + 1][0]
        spans[name] = (start, end)
    return spans


def _scan_toml_fragment(
    fragment: str, state: str | None, depth: int
) -> tuple[str | None, int]:
    index = 0
    while index < len(fragment):
        if state == "basic":
            if fragment[index] == "\\":
                index += 2
            elif fragment[index] == '"':
                state = None
                index += 1
            else:
                index += 1
            continue
        if state == "literal":
            if fragment[index] == "'":
                state = None
            index += 1
            continue
        if state == "multiline_basic":
            if fragment[index] == "\\":
                index += 2
            elif fragment.startswith('"""', index):
                state = None
                index += 3
                # One or two quotes of the text may stand before the closing three.
                while fragment.startswith('"', index):
                    index += 1
            else:
                index += 1
            continue
        if state == "multiline_literal":
            if fragment.startswith("'''", index):
                state = None
                index += 3
                while fragment.startswith("'", index):
                    index += 1
            else:
                index += 1
            continue

        if fragment.startswith('"""', index):
            state = "multiline_basic"
            index += 3
        elif fragment.startswith("'''", index):
            state = "multiline_literal"
            index += 3
        elif fragment[index] == '"':
            state = "basic"
            index += 1
        elif fragment[index] == "'":
            state = "literal"
            index += 1
        elif fragment[index] == "#":
            break
        elif fragment[index] in "[{":
            depth += 1
            index += 1
        elif fragment[index] in "]}":
            depth -= 1
            index += 1
        else:
            index += 1
    return state, depth


def _value_end(lines: list[str], start: int, equals: int) -> int:
    state: str | None = None
    depth = 0
    for index in range(start, len(lines)):
        fragment = lines[index][equals + 1 :] if index == start else lines[index]
        state, depth = _scan_toml_fragment(fragment, state, depth)
        if state is None and depth == 0:
            return index + 1
    raise SyncError("unable to locate the end of a managed TOML value")


ASSIGNMENT_RE = re.compile(
    r"^(?P<indent>\s*)(?P<key>[A-Za-z0-9_-]+)\s*="
)
DOTTED_ASSIGNMENT_RE = re.compile(
    r"^(?P<indent>\s*)(?P<section>[A-Za-z0-9_-]+)\s*\.\s*"
    r"(?P<key>[A-Za-z0-9_-]+)\s*="
)


def _assignment_equals(line: str) -> int | None:
    state: str | None = None
    index = 0
    while index < len(line):
        if state == "basic":
            if line[index] == "\\":
                index += 2
            elif line[index] == '"':
                state = None
                index += 1
            else:
                index += 1
            continue
        if state == "literal":
            if line[index] == "'":
                state = None
            index += 1
            continue
        if state == "multiline_basic":
            if line.startswith('"""', index):
                state = None
                index += 3
            else:
                index += 1
            continue
        if state == "multiline_literal":
            if line.startswith("'''", index):
                state = None
                index += 3
            else:
                index += 1
            continue
        if line.startswith('"""', index):
            state = "multiline_basic"
            index += 3
        elif line.startswith("'''", index):
            state = "multiline_literal"
            index += 3
        elif line[index] == '"':
            state = "basic"
            index += 1
        elif line[index] == "'":
            state = "literal"
            index += 1
        elif line[index] == "#":
            return None
        elif line[index] == "=":
            return index
        else:
            index += 1
    return None


def _assignment_span(
    lines: list[str], start: int, end: int, target_key: str
) -> tuple[int, int, str] | None:
    index = start + 1
    while index < end:
        line = lines[index]
        equals = _assignment_equals(line)
        if equals is None:
            index += 1
            continue
        value_end = _value_end(lines, index, equals)
        match = ASSIGNMENT_RE.match(line)
        if match and match.group("key") == target_key:
            return index, value_end, match.group("indent")
        index = value_end
    return None


def _root_dotted_assignment_span(
    lines: list[str], end: int, section: str, target_key: str
) -> tuple[int, int, str] | None:
    index = 0
    while index < end:
        line = lines[index]
        equals = _assignment_equals(line)
        if equals is None:
            index += 1
            continue
        value_end = _value_end(lines, index, equals)
        match = DOTTED_ASSIGNMENT_RE.match(line)
        if (
            match
            and match.group("section") == section
            and match.group("key") == target_key
        ):
            return index, value_end, match.group("indent")
        index = value_end
    return None


def _format_toml_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_format_toml_value(item) for item in value) + "]"
    raise SyncError(f"cannot safely serialize managed TOML value of type {type(value).__name__}")


def _line_offsets(lines: list[str]) -> list[int]:
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    return offsets


def _preferred_newline(content: str) -> str:
    return "\r\n" if "\r\n" in content else "\n"


def _preference_insertion_offset(
    content: str,
    lines: list[str],
    offsets: list[int],
    span: tuple[int, int],
) -> int:
    position = offsets[span[1]]
    if content.count(HOOKS_BEGIN) != 1 or content.count(HOOKS_END) != 1:
        return position
    managed_start = content.index(HOOKS_BEGIN)
    if content.find(HOOKS_END, managed_start) == -1:
        return position
    if offsets[span[0]] <= managed_start < position:
        # TOML comments do not end a table, so the root or a table before this
        # marker can appear to extend into the hook block. Keep field-owned
        # preferences outside the markers.
        try:
            marker_line = offsets.index(managed_start)
        except ValueError:
            return managed_start
        while marker_line > span[0] + 1 and not lines[marker_line - 1].strip():
            marker_line -= 1
        return offsets[marker_line]
    return position


def _without_managed_preferences(
    parsed: dict[str, object], targets: dict[tuple[str, str], object]
) -> dict[str, object]:
    remaining = copy.deepcopy(parsed)
    for section, key in targets:
        values = remaining.get(section)
        if isinstance(values, dict):
            values.pop(key, None)
            if not values:
                remaining.pop(section, None)
    return remaining


def render_preferences(
    template_path: Path, current: str
) -> PreferenceRenderResult:
    targets = load_preferences(template_path)
    parsed = parse_codex_toml(current)
    changes: list[tuple[str, str, object, str]] = []
    drift: list[PreferenceDrift] = []

    for (section, key), wanted in targets.items():
        section_value = parsed.get(section, MISSING)
        current_value = (
            section_value.get(key, MISSING)
            if isinstance(section_value, dict)
            else MISSING
        )
        if current_value is MISSING:
            changes.append((section, key, wanted, "missing"))
            drift.append(
                PreferenceDrift(f"{section}.{key}", MISSING, copy.deepcopy(wanted))
            )
        elif current_value != wanted:
            changes.append((section, key, wanted, "different"))
            drift.append(
                PreferenceDrift(
                    f"{section}.{key}",
                    copy.deepcopy(current_value),
                    copy.deepcopy(wanted),
                )
            )

    if not changes:
        return PreferenceRenderResult(current, "already current", (), ())

    if current and not current.endswith("\n"):
        current += "\n"
    lines = _toml_lines(current)
    offsets = _line_offsets(lines)
    headers = _toml_headers(lines)
    spans = _table_spans(lines, headers)
    root_end = headers[0][0] if headers else len(lines)
    newline = _preferred_newline(current)
    edits: list[tuple[int, int, str]] = []
    missing_by_section: dict[str, list[tuple[str, object]]] = {}
    missing_at_root: list[tuple[str, str, object]] = []

    for section, key, wanted, status in changes:
        span = spans.get(section)
        if span:
            assignment = _assignment_span(lines, span[0], span[1], key)
            if assignment:
                start, end, indent = assignment
                has_newline = lines[end - 1].endswith(("\n", "\r"))
                replacement = (
                    f"{indent}{key} = {_format_toml_value(wanted)}"
                    + (newline if has_newline else "")
                )
                edits.append((offsets[start], offsets[end], replacement))
            elif status == "different":
                raise SyncError(
                    f"cannot safely locate existing managed preference {section}.{key}"
                )
            else:
                missing_by_section.setdefault(section, []).append((key, wanted))
        else:
            assignment = _root_dotted_assignment_span(lines, root_end, section, key)
            if assignment:
                start, end, indent = assignment
                has_newline = lines[end - 1].endswith(("\n", "\r"))
                replacement = (
                    f"{indent}{section}.{key} = {_format_toml_value(wanted)}"
                    + (newline if has_newline else "")
                )
                edits.append((offsets[start], offsets[end], replacement))
            elif status == "different":
                raise SyncError(
                    f"cannot safely locate existing managed preference {section}.{key}"
                )
            elif section in parsed:
                has_nested_table = any(
                    name.startswith(f"{section}.") for _, name, _ in headers
                )
                if not has_nested_table:
                    raise SyncError(
                        f"cannot safely add {section}.{key}; {section} has no "
                        "direct or implicit TOML table"
                    )
                missing_at_root.append((section, key, wanted))
            else:
                missing_by_section.setdefault(section, []).append((key, wanted))

    if missing_at_root:
        block = "".join(
            f"{section}.{key} = {_format_toml_value(value)}{newline}"
            for section, key, value in missing_at_root
        )
        # Dotted keys must be written in the TOML root. Insert them before the
        # first table header so an implicit parent such as [tui.some_state]
        # remains valid and no unrelated table receives the assignment.
        block += newline
        position = _preference_insertion_offset(
            current, lines, offsets, (0, root_end)
        )
        edits.append((position, position, block))

    new_sections: list[str] = []
    for section, entries in missing_by_section.items():
        block = "".join(
            f"{key} = {_format_toml_value(value)}{newline}" for key, value in entries
        )
        if section in spans:
            position = _preference_insertion_offset(
                current, lines, offsets, spans[section]
            )
            edits.append((position, position, block))
            continue
        new_sections.append(f"[{section}]{newline}{block}")

    if new_sections:
        tables = (newline * 2).join(new_sections)
        if not current:
            append = tables
        else:
            separator = ""
            if not current.endswith(("\n", "\r")):
                separator += newline
            if not current.endswith(newline * 2):
                separator += newline
            append = separator + tables
        if not append.endswith(newline):
            append += newline
        edits.append((len(current), len(current), append))

    result = current
    for _, (start, end, replacement) in sorted(
        enumerate(edits), key=lambda item: (item[1][0], item[0]), reverse=True
    ):
        result = result[:start] + replacement + result[end:]

    result_parsed = parse_codex_toml(result)
    for (section, key), wanted in targets.items():
        section_value = result_parsed.get(section)
        actual = (
            section_value.get(key, MISSING)
            if isinstance(section_value, dict)
            else MISSING
        )
        if actual != wanted:
            raise SyncError(
                f"managed preference postcondition failed for {section}.{key}"
            )
    if _without_managed_preferences(parsed, targets) != _without_managed_preferences(
        result_parsed, targets
    ):
        raise SyncError("preference reconciliation changed unowned TOML values")
    changed_paths = tuple(f"{section}.{key}" for section, key, _, _ in changes)
    return PreferenceRenderResult(
        result,
        "updated preferences: " + ", ".join(changed_paths),
        changed_paths,
        tuple(drift),
    )


def hook_commands(group: object) -> list[str]:
    if not isinstance(group, dict):
        raise SyncError("Claude SessionStart groups must be JSON objects")
    handlers = group.get("hooks", [])
    if not isinstance(handlers, list):
        raise SyncError("Claude SessionStart hooks must be a JSON array")
    commands: list[str] = []
    for handler in handlers:
        if not isinstance(handler, dict):
            raise SyncError("Claude hook handlers must be JSON objects")
        command = handler.get("command", "")
        if command and not isinstance(command, str):
            raise SyncError("Claude hook command must be a string")
        commands.append(command)
    return commands


def foreign_status_line(settings: dict[str, object]) -> bool:
    """Return whether statusLine is present without the workspace-meta marker.

    Such a statusLine belongs to another owner (for example a per-account
    wrapper installed by a host tool); synchronization leaves it untouched.
    """

    status_line = settings.get("statusLine", MISSING)
    if status_line is MISSING:
        return False
    command = status_line.get("command", "") if isinstance(status_line, dict) else ""
    return not (
        isinstance(command, str)
        and MANAGED_CLAUDE_STATUS_LINE_MARKER_PATTERN.search(command)
    )


def render_claude_settings(
    destination: Path,
    status_script: Path,
    python_bin: str = "python3",
    claude_status_line_script: Path | None = None,
) -> tuple[str, str]:
    if claude_status_line_script is None:
        claude_status_line_script = Path(__file__).with_name("claude_status_line.py")
    current = read_text(destination)
    try:
        settings = json.loads(current) if current else {}
    except json.JSONDecodeError as exc:
        raise SyncError(f"refusing to write invalid Claude JSON: {exc}") from exc
    if not isinstance(settings, dict):
        raise SyncError("Claude settings root must be a JSON object")
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise SyncError("Claude settings hooks must be a JSON object")
    groups = hooks.setdefault("SessionStart", [])
    if not isinstance(groups, list):
        raise SyncError("Claude SessionStart must be a JSON array")

    retained: list[object] = []
    first_owned_index: int | None = None
    migrated = 0
    for group in groups:
        commands = hook_commands(group)
        owned = [command for command in commands if is_managed_hook(command)]
        legacy_owned = [
            command for command in owned if command.startswith(LEGACY_HOOK_STARTS)
        ]
        if owned and len(owned) != len(commands):
            raise SyncError(
                "workspace-meta Claude hook shares a SessionStart group with an "
                "unmanaged hook; split it manually before bootstrap"
            )
        if owned:
            if first_owned_index is None:
                first_owned_index = len(retained)
            if legacy_owned:
                migrated += 1
        else:
            retained.append(group)

    managed_group = {
        "matcher": "startup|resume",
        "hooks": [
            {
                "type": "command",
                "command": build_status_command("claude", status_script, python_bin),
                "timeout": 20,
                "statusMessage": "Checking workspace-meta status",
            }
        ],
    }
    insert_at = len(retained) if first_owned_index is None else first_owned_index
    retained.insert(insert_at, managed_group)
    hooks["SessionStart"] = retained

    if not foreign_status_line(settings):
        settings["statusLine"] = {
            "type": "command",
            "command": build_claude_status_line_command(
                claude_status_line_script, python_bin
            ),
            "padding": 0,
        }
    result = json.dumps(settings, ensure_ascii=False, indent=2) + "\n"
    if result == current:
        return result, "already current"
    if migrated:
        return result, f"updated; migrated {migrated} legacy hook group(s)"
    return result, "installed or updated"


def sync_agents(template_path: Path, destination: Path) -> str:
    result, action = render_agents(template_path, destination)
    if result != read_text(destination):
        atomic_write(destination, result)
    return action


def sync_hooks(template_path: Path, destination: Path, status_script: Path, python_bin: str = "python3") -> str:
    rendered = render_hooks(template_path, destination, status_script, python_bin)
    if rendered.content != read_text(destination):
        atomic_write(destination, rendered.content)
    return rendered.action


def sync_claude_settings(
    destination: Path,
    status_script: Path,
    python_bin: str = "python3",
    claude_status_line_script: Path | None = None,
) -> str:
    result, action = render_claude_settings(
        destination, status_script, python_bin, claude_status_line_script
    )
    if result != read_text(destination):
        atomic_write(destination, result)
    return action


def render_managed_file(template_path: Path, destination: Path) -> tuple[str, str]:
    if not template_path.is_file():
        raise SyncError(f"managed file template is missing: {template_path}")
    result = read_text(template_path)
    if not result:
        raise SyncError(f"managed file template is empty: {template_path}")
    return result, "already current" if result == read_text(destination) else "changed"


def apply_prevalidated(updates: list[PlannedUpdate]) -> tuple[Path, ...]:
    originals = {
        update.path: (update.path.exists(), read_text(update.path))
        for update in updates
    }
    for update in updates:
        existed, current = originals[update.path]
        if existed != update.existed or current != update.current:
            raise SyncError(
                f"managed target changed after the dry-run: {update.path}; rerun sync"
            )

    written: list[Path] = []
    try:
        for update in updates:
            if update.content == update.current:
                continue
            atomic_write(update.path, update.content)
            written.append(update.path)
    except OSError:
        for path in reversed(written):
            existed, original = originals[path]
            try:
                if existed:
                    atomic_write(path, original)
                else:
                    path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return tuple(written)


def _sha256_value(content: str) -> str:
    return f"SHA-256 {hashlib.sha256(content.encode()).hexdigest()}"


def _marked_value(content: str, begin: str, end: str) -> str:
    if content.count(begin) != 1 or content.count(end) != 1:
        return "managed block not present"
    start = content.index(begin)
    finish = content.index(end, start) + len(end)
    return _sha256_value(content[start:finish].strip())


def _command_semantics(command: object, agent: str | None) -> dict[str, object]:
    if not isinstance(command, str):
        return {
            **dict.fromkeys(COMMAND_FIELDS, MISSING),
            COMMAND_VERSION_FIELD: MISSING,
            "_command": command,
            "_command_shape": command,
        }

    def parsed(pattern: str) -> object:
        match = re.search(pattern, command)
        return match.group("value") if match else MISSING

    interpreter = parsed(r"^(?P<value>.+?) -I -X utf8 -c ")
    script_path = parsed(r"p=os\.path\.expanduser\('(?P<value>[^']+)'\);")
    script_pin = parsed(r"expected='(?P<value>[^']+)';")
    command_agent = parsed(r"sys\.argv=\[p,'--agent','(?P<value>[^']+)'\];")
    recovery_command = parsed(r"(?P<value>make -C ~/workspace [A-Za-z0-9_-]+)")
    if agent is None or script_path is MISSING:
        command_target = script_path
    elif command_agent is MISSING:
        command_target = MISSING
    else:
        command_target = f"{script_path} --agent {command_agent}"
    marker_pattern = (
        MANAGED_CLAUDE_STATUS_LINE_MARKER_PATTERN
        if agent is None
        else MANAGED_HOOK_MARKER_PATTERN
    )
    marker_match = marker_pattern.search(command)
    marker = marker_match.group(0) if marker_match else MISSING

    shape = command
    for placeholder, value in (
        ("script-path", script_path),
        ("script-pin", script_pin),
        ("command-interpreter", interpreter),
        ("agent", command_agent),
        ("recovery-command", recovery_command),
        ("command-version", marker),
    ):
        if isinstance(value, str):
            shape = shape.replace(value, f"<{placeholder}>")

    return {
        "script path": script_path,
        "expected script SHA-256": script_pin,
        "command target": command_target,
        "command interpreter": interpreter,
        "hash-mismatch recovery command": recovery_command,
        COMMAND_VERSION_FIELD: (
            marker.rsplit("-", 1)[1] if isinstance(marker, str) else MISSING
        ),
        "_command": command,
        "_command_shape": shape,
    }


def _owned_session_start_snapshot(
    settings: dict[str, object], agent: str
) -> object:
    hooks = settings.get("hooks", {})
    groups = hooks.get("SessionStart", []) if isinstance(hooks, dict) else []
    if not isinstance(groups, list):
        raise SyncError(f"{agent} SessionStart must be an array")

    owned: list[tuple[dict[str, object], list[dict[str, object]], list[str]]] = []
    for group in groups:
        if not isinstance(group, dict):
            raise SyncError(f"{agent} SessionStart groups must be objects")
        handlers = group.get("hooks", [])
        if not isinstance(handlers, list) or not all(
            isinstance(handler, dict) for handler in handlers
        ):
            raise SyncError(f"{agent} SessionStart handlers must be objects")
        commands = [handler.get("command", "") for handler in handlers]
        if any(command and not isinstance(command, str) for command in commands):
            raise SyncError(f"{agent} SessionStart commands must be strings")
        if any(map(is_managed_hook, commands)):
            owned.append((group, handlers, commands))

    if not owned:
        return MISSING

    group, handlers, commands = owned[0]
    handler = handlers[0] if handlers else {}
    command = commands[0] if commands else MISSING
    component_name = (
        "workspace-meta SessionStart"
        if any(
            MANAGED_HOOK_MARKER_PATTERN.search(candidate)
            for _, _, owned_commands in owned
            for candidate in owned_commands
            if isinstance(candidate, str)
        )
        else "legacy workspace-meta SessionStart"
    )
    snapshot = {
        "managed component": component_name,
        "managed group count": len(owned),
        "matcher": group.get("matcher", MISSING),
        "handler count": sum(len(item[1]) for item in owned),
        "type": handler.get("type", MISSING),
        **_command_semantics(command, agent),
        "timeout": handler.get("timeout", MISSING),
        "statusMessage": handler.get("statusMessage", MISSING),
        "additional group fields": {
            key: value for key, value in group.items() if key not in {"matcher", "hooks"}
        }
        or MISSING,
        "additional handler fields": {
            key: value
            for key, value in handler.items()
            if key not in {"type", "command", "timeout", "statusMessage"}
        }
        or MISSING,
    }
    return snapshot


def _owned_status_line_snapshot(settings: dict[str, object]) -> object:
    status_line = settings.get("statusLine", MISSING)
    if status_line is MISSING or foreign_status_line(settings):
        return MISSING
    command = status_line["command"]
    return {
        "managed component": "workspace-meta statusLine",
        "type": status_line.get("type", MISSING),
        **_command_semantics(command, None),
        "padding": status_line.get("padding", MISSING),
        "additional statusLine fields": {
            key: value
            for key, value in status_line.items()
            if key not in {"type", "command", "padding"}
        }
        or MISSING,
    }


def _semantic_component_drift(
    name: str,
    script_name: str,
    current: object,
    expected: dict[str, object],
    extra_fields: tuple[ManagedFieldDrift, ...] = (),
) -> ComponentDrift:
    fields: list[ManagedFieldDrift] = []
    current_values = {} if current is MISSING else current
    if not isinstance(current_values, dict):
        raise SyncError(f"{name} managed component could not be inspected")
    current_version = current_values.get(COMMAND_VERSION_FIELD, MISSING)
    other_version = (
        current_version is not MISSING
        and current_version != expected.get(COMMAND_VERSION_FIELD, MISSING)
    )
    for field_name, expected_value in expected.items():
        if field_name.startswith("_"):
            continue
        if other_version and field_name in COMMAND_FIELDS:
            continue
        current_value = current_values.get(field_name, MISSING)
        if current_value == expected_value:
            continue
        if field_name == "expected script SHA-256" and current_value is not MISSING:
            change = "~ expected script hash changed"
        elif current_value is MISSING:
            change = f"+ {field_name} will be set"
        elif expected_value is MISSING:
            change = f"- {field_name} will be removed"
        else:
            change = f"~ {field_name} changed"
        fields.append(
            ManagedFieldDrift(field_name, current_value, expected_value, change)
        )

    current_shape = current_values.get("_command_shape", MISSING)
    expected_shape = expected.get("_command_shape", MISSING)
    if (
        current is not MISSING
        and not other_version
        and current_shape != expected_shape
    ):
        current_command = current_values.get("_command", MISSING)
        expected_command = expected.get("_command", MISSING)
        fields.append(
            ManagedFieldDrift(
                "unparsed command structure SHA-256",
                (
                    _sha256_value(current_command)
                    if isinstance(current_command, str)
                    else MISSING
                ),
                (
                    _sha256_value(expected_command)
                    if isinstance(expected_command, str)
                    else MISSING
                ),
                "~ unparsed command structure changed",
            )
        )

    fields.extend(extra_fields)
    pin_only = len(fields) == 1 and fields[0].name == "expected script SHA-256"
    return ComponentDrift(name, script_name, tuple(fields), pin_only)


def _render_area(label: str, operation):
    try:
        return operation()
    except (OSError, SyncError, json.JSONDecodeError) as exc:
        raise SyncError(f"{label}: {exc}") from exc


def display_path(path: Path) -> str:
    """Abbreviate the home directory so area labels stay short."""

    try:
        relative = path.relative_to(Path.home())
    except ValueError:
        return str(path)
    return "~" if relative == Path(".") else f"~/{relative.as_posix()}"


def split_claude_config_dirs(value: str | None) -> list[Path]:
    """Split a config dir list separated like PATH; empty entries drop."""

    if not value or not value.strip():
        return []
    return [Path(entry) for entry in value.split(os.pathsep) if entry]


def copy_name_reason(name: str) -> str | None:
    """Why a ``.claude-*`` dir name looks like a copy or backup, or None.

    Words are matched as whole name parts, so ``.claude-gold`` or
    ``.claude-origin`` is a config dir, not a copy.
    """

    suffix = name.removeprefix(".claude-").lower()
    for part in CONFIG_DIR_NAME_SEPARATORS.split(suffix):
        if part in CONFIG_DIR_COPY_WORDS or part.startswith(
            CONFIG_DIR_BACKUP_PREFIXES
        ):
            return f'name has the part "{part}"'
    if "~" in name:
        return 'name contains "~"'
    if CONFIG_DIR_DATE_SUFFIX.search(suffix):
        return "name ends in a date"
    return None


def discover_claude_config_dirs(
    home: Path,
) -> tuple[tuple[Path, ...], tuple[tuple[Path, str], ...]]:
    """Return ~/.claude plus each relocated ~/.claude-* dir, and the skipped ones.

    A relocated config dir holds its own ``.claude.json``, but so does a copy
    or backup of one, so a name that looks like a copy is skipped and reported.
    """

    found = [home / ".claude"]
    skipped: list[tuple[Path, str]] = []
    for candidate in sorted(home.glob(".claude-*")):
        if not (candidate / ".claude.json").is_file():
            continue
        reason = copy_name_reason(candidate.name)
        if reason:
            skipped.append((candidate, reason))
        else:
            found.append(candidate)
    return tuple(found), tuple(skipped)


def resolve_claude_config_dirs(paths: list[Path]) -> tuple[Path, ...]:
    """Expand and de-duplicate the requested Claude config dirs.

    A relative entry is refused instead of being resolved against the current
    directory: it is a mis-split or mistyped name, never a config dir.
    """

    resolved: dict[Path, Path] = {}
    for path in paths:
        text = str(path)
        if JOINED_PATHS.search(text):
            raise SyncError(
                "Claude config dir looks like several paths; separate "
                f"CLAUDE_CONFIG_DIRS entries with {os.pathsep!r}: {text!r}"
            )
        # Only ~ and ~/ expand, as in the bootstrap's no-Python fallback.
        first = path.parts[0] if path.parts else ""
        tilde_user = first.startswith("~") and first != "~"
        try:
            expanded = path if tilde_user else path.expanduser()
        except RuntimeError as exc:
            raise SyncError(f"cannot expand Claude config dir {text!r}") from exc
        if not expanded.is_absolute():
            raise SyncError(
                "Claude config dir must be an absolute path or start with ~/: "
                f"{text!r}"
            )
        absolute = Path(os.path.normpath(expanded))
        resolved.setdefault(absolute.resolve(), absolute)
    return tuple(resolved.values())


def select_claude_config_dirs(
    args: argparse.Namespace,
) -> tuple[tuple[Path, ...], tuple[tuple[Path, str], ...]]:
    """The config dirs this run manages, and the discovered dirs it skipped.

    An explicit list wins; without one, the dirs are discovered under HOME.
    """

    explicit = [
        *(args.claude_config_dirs or ()),
        *split_claude_config_dirs(getattr(args, "claude_config_dir_list", None)),
    ]
    if explicit:
        return resolve_claude_config_dirs(explicit), ()
    found, skipped = discover_claude_config_dirs(Path.home())
    return resolve_claude_config_dirs(list(found)), skipped


def has_ownership_marker(content: str, marker: str) -> bool:
    """Whether the first line after the YAML frontmatter is ``marker``.

    Without frontmatter the marker must be the first line. An unclosed
    frontmatter has no line after it, so it never carries the marker.
    """

    lines = content.splitlines()
    start = 0
    if lines and lines[0] == "---":
        if "---" not in lines[1:]:
            return False
        start = lines.index("---", 1) + 1
    return start < len(lines) and lines[start] == marker


def has_skill_ownership_marker(content: str) -> bool:
    return has_ownership_marker(content, SKILL_OWNERSHIP_MARKER)


def _managed_templates(
    templates: list[Path], kind: str, suffix: str, marker: str
) -> tuple[tuple[str, Path], ...]:
    """Map each ``<name><suffix>`` template to the name it installs as."""

    named: dict[str, Path] = {}
    for template in templates:
        name = template.name.removesuffix(suffix)
        if name == template.name or not SKILL_NAME_PATTERN.fullmatch(name):
            raise SyncError(
                f"{kind} template must be named <name>{suffix} "
                f"with a lowercase hyphenated name: {template}"
            )
        if name in named:
            raise SyncError(
                f"{kind} templates {named[name]} and {template} both install {name}"
            )
        if not template.is_file():
            raise SyncError(f"managed file template is missing: {template}")
        # An installed copy without the marker would be kept as foreign on
        # the next run, so a template must carry it.
        if not has_ownership_marker(read_text(template), marker):
            raise SyncError(
                f"{kind} template must carry the ownership marker as the first "
                f"line after its frontmatter: {template}"
            )
        named[name] = template
    return tuple(named.items())


def claude_skills(templates: list[Path]) -> tuple[tuple[str, Path], ...]:
    """Map each ``<name>-SKILL.md`` template to the skill name it installs as."""

    return _managed_templates(
        templates, "skill", SKILL_TEMPLATE_SUFFIX, SKILL_OWNERSHIP_MARKER
    )


def claude_rules(templates: list[Path]) -> tuple[tuple[str, Path], ...]:
    """Map each ``<name>-RULE.md`` template to the rule name it installs as."""

    return _managed_templates(
        templates, "rule", RULE_TEMPLATE_SUFFIX, RULE_OWNERSHIP_MARKER
    )


def _plan_managed_file(
    kind: str,
    label: str,
    path: Path,
    template: Path,
    marker: str,
    kept: str,
    legacy: bool,
) -> tuple[ManagedArea, PlannedUpdate | None]:
    """Plan one whole file that workspace-meta installs in a config dir."""

    current = _render_area(label, lambda: read_text(path))
    exists = path.exists()
    if not exists:
        current_value = "managed file not present"
    elif has_ownership_marker(current, marker):
        current_value = _sha256_value(current)
    elif legacy:
        current_value = (
            f"legacy unmarked workspace-meta {kind}, {_sha256_value(current)}"
        )
    else:
        # A same-named file of the operator's own, like a foreign statusLine:
        # never written, reported, and no other area blocks.
        return (
            ManagedArea(
                label,
                path,
                False,
                kept,
                "not managed here",
                "kept unchanged",
                kept=kept,
            ),
            None,
        )
    result, _ = _render_area(label, lambda: render_managed_file(template, path))
    return (
        ManagedArea(
            label,
            path,
            result != current,
            f"workspace-meta-owned {kind} file",
            _sha256_value(result),
            current_value,
        ),
        PlannedUpdate(path, exists, current, result),
    )


def _plan_claude_config_dir(
    args: argparse.Namespace,
    config_dir: Path,
    skills: tuple[tuple[str, Path], ...],
    rules: tuple[tuple[str, Path], ...],
) -> tuple[list[ManagedArea], list[PlannedUpdate]]:
    shown = display_path(config_dir)
    settings_path = config_dir / "settings.json"
    settings_label = f"Claude settings [{shown}]"
    current = _render_area(settings_label, lambda: read_text(settings_path))
    result, _ = _render_area(
        settings_label,
        lambda: render_claude_settings(
            settings_path,
            args.status_script,
            args.python,
            args.claude_status_line_script,
        ),
    )

    current_settings = json.loads(current) if current else {}
    expected_settings = json.loads(result)
    current_hook = _owned_session_start_snapshot(current_settings, "claude")
    expected_hook = _owned_session_start_snapshot(expected_settings, "claude")
    if not isinstance(expected_hook, dict):
        raise SyncError(
            f"rendered Claude SessionStart hook is missing: {settings_path}"
        )
    hook_drift = _semantic_component_drift(
        "workspace-meta SessionStart",
        f"scripts/{args.status_script.name}",
        current_hook,
        expected_hook,
    )
    areas = [
        ManagedArea(
            f"Claude SessionStart [{shown}]",
            settings_path,
            bool(hook_drift.fields),
            "workspace-meta SessionStart",
            "repository managed fields",
            "current host managed fields",
            component_drift=hook_drift,
        )
    ]

    status_line_label = f"Claude statusLine [{shown}]"
    if foreign_status_line(current_settings):
        areas.append(
            ManagedArea(
                status_line_label,
                settings_path,
                False,
                STATUS_LINE_KEPT,
                "not managed here",
                "kept unchanged",
                kept=STATUS_LINE_KEPT,
            )
        )
    else:
        expected_status_line = _owned_status_line_snapshot(expected_settings)
        if not isinstance(expected_status_line, dict):
            raise SyncError(f"rendered Claude statusLine is missing: {settings_path}")
        status_line_drift = _semantic_component_drift(
            "workspace-meta statusLine",
            f"scripts/{args.claude_status_line_script.name}",
            _owned_status_line_snapshot(current_settings),
            expected_status_line,
        )
        areas.append(
            ManagedArea(
                status_line_label,
                settings_path,
                bool(status_line_drift.fields),
                "workspace-meta statusLine",
                "repository managed fields",
                "current host managed fields",
                component_drift=status_line_drift,
            )
        )
    updates = [
        PlannedUpdate(settings_path, settings_path.exists(), current, result)
    ]

    managed_files = [
        (
            "skill",
            name,
            config_dir / "skills" / name / "SKILL.md",
            template,
            SKILL_OWNERSHIP_MARKER,
            SKILL_KEPT,
            name in LEGACY_UNMARKED_SKILLS,
        )
        for name, template in skills
    ] + [
        (
            "rule",
            name,
            config_dir / "rules" / f"{name}.md",
            template,
            RULE_OWNERSHIP_MARKER,
            RULE_KEPT,
            False,
        )
        for name, template in rules
    ]
    for kind, name, path, template, marker, kept, legacy in managed_files:
        area, update = _plan_managed_file(
            kind, f"{kind} {name} [{shown}]", path, template, marker, kept, legacy
        )
        areas.append(area)
        if update is not None:
            updates.append(update)
    return areas, updates


def build_sync_plan(
    args: argparse.Namespace, config_dirs: tuple[Path, ...] | None = None
) -> SyncPlan:
    agents_path = args.codex_home / "AGENTS.md"
    codex_config_path = args.codex_home / "config.toml"

    agents_current = _render_area(
        "Codex AGENTS.md", lambda: read_text(agents_path)
    )
    agents_result, _ = _render_area(
        "Codex AGENTS.md",
        lambda: render_agents(args.agents_template, agents_path),
    )

    config_current = _render_area(
        "Codex SessionStart hook", lambda: read_text(codex_config_path)
    )
    hooks_rendered = _render_area(
        "Codex SessionStart hook",
        lambda: render_hooks(
            args.hooks_template,
            codex_config_path,
            args.status_script,
            args.python,
        ),
    )
    preferences_rendered = _render_area(
        "Codex preferences",
        lambda: render_preferences(args.preferences_template, hooks_rendered.content),
    )

    skills = claude_skills(args.claude_skill_templates)
    rules = claude_rules(args.claude_rule_templates)
    claude_areas: list[ManagedArea] = []
    claude_updates: list[PlannedUpdate] = []
    if config_dirs is None:
        config_dirs, _ = select_claude_config_dirs(args)
    for config_dir in config_dirs:
        dir_areas, dir_updates = _plan_claude_config_dir(
            args, config_dir, skills, rules
        )
        claude_areas.extend(dir_areas)
        claude_updates.extend(dir_updates)

    current_agents_value = _marked_value(
        agents_current, AGENTS_BEGIN, AGENTS_END
    )
    if (
        current_agents_value == "managed block not present"
        and hashlib.sha256(agents_current.encode()).hexdigest() == LEGACY_AGENTS_SHA256
    ):
        current_agents_value = "legacy workspace-meta guidance"

    current_codex_hook = _owned_session_start_snapshot(
        parse_codex_toml(config_current), "codex"
    )
    expected_codex_hook = _owned_session_start_snapshot(
        parse_codex_toml(hooks_rendered.content), "codex"
    )
    if not isinstance(expected_codex_hook, dict):
        raise SyncError("rendered Codex SessionStart hook is missing")
    codex_hook_drift = _semantic_component_drift(
        "workspace-meta SessionStart",
        f"scripts/{args.status_script.name}",
        current_codex_hook,
        expected_codex_hook,
        hooks_rendered.boundary_drift,
    )

    areas = (
        ManagedArea(
            "Codex AGENTS.md",
            agents_path,
            agents_result != agents_current,
            "workspace-meta marked guidance block",
            _marked_value(agents_result, AGENTS_BEGIN, AGENTS_END),
            current_agents_value,
        ),
        ManagedArea(
            "Codex SessionStart hook",
            codex_config_path,
            bool(codex_hook_drift.fields),
            "workspace-meta SessionStart",
            "repository managed fields",
            "current host managed fields",
            hook_definition_changed=hooks_rendered.definition_changed,
            component_drift=codex_hook_drift,
        ),
        ManagedArea(
            "Codex preferences",
            codex_config_path,
            bool(preferences_rendered.drift),
            "declared Codex preference fields",
            "repository template values",
            "current parsed host values",
            preference_drift=preferences_rendered.drift,
        ),
        *claude_areas,
    )
    updates = (
        PlannedUpdate(
            agents_path, agents_path.exists(), agents_current, agents_result
        ),
        PlannedUpdate(
            codex_config_path,
            codex_config_path.exists(),
            config_current,
            preferences_rendered.content,
        ),
        *claude_updates,
    )
    return SyncPlan(areas, updates)


def print_claude_config_dirs(
    config_dirs: tuple[Path, ...], skipped: tuple[tuple[Path, str], ...] = ()
) -> None:
    print("Claude config dirs (CLAUDE_CONFIG_DIRS):")
    for config_dir in config_dirs:
        print(f"  {display_path(config_dir)}")
    if skipped:
        print(
            "Skipped as a likely copy or backup "
            "(name it in CLAUDE_CONFIG_DIRS to manage it):"
        )
        for config_dir, reason in skipped:
            print(f"  {display_path(config_dir)}: {reason}")
    print()


def print_area_statuses(
    areas: tuple[ManagedArea, ...], updated_paths: tuple[Path, ...] = ()
) -> None:
    width = max([28, *(len(area.label) + 3 for area in areas)])
    for area in areas:
        if area.kept:
            status = f"kept: {area.kept}"
        elif updated_paths and area.drifted and area.path in updated_paths:
            status = "UPDATED"
        else:
            status = "DRIFT" if area.drifted else "OK"
        print(f"{area.label + ':':<{width}}{status}")


def _print_value(title: str, value: object) -> None:
    print(f"    {title}:")
    if value is MISSING:
        print("      (missing)")
    elif isinstance(value, list):
        if not value:
            print("      []")
        for index, item in enumerate(value, start=1):
            print(f"      {index}. {item}")
    else:
        print(f"      {json.dumps(value, ensure_ascii=False)}")


def _list_change_summary(current: object, expected: object) -> list[str]:
    if current is MISSING:
        return ["+ repository value will be added"]
    if not isinstance(current, list) or not isinstance(expected, list):
        return ["~ managed value differs"]
    repository_only = list((Counter(expected) - Counter(current)).elements())
    host_only = list((Counter(current) - Counter(expected)).elements())
    changes = []
    if repository_only:
        changes.append("+ repository only: " + ", ".join(repository_only))
    if host_only:
        changes.append("- host only: " + ", ".join(host_only))
    common_expected = [item for item in expected if item in current]
    common_current = [item for item in current if item in expected]
    if common_expected != common_current:
        changes.append("~ order changed")
    return changes or ["~ order changed"]


def print_drift_details(areas: tuple[ManagedArea, ...]) -> None:
    print("\nDrift detected:")
    for area in areas:
        if not area.drifted:
            continue
        if area.preference_drift:
            for drift in area.preference_drift:
                print(f"\n  {drift.path}")
                _print_value("Repository", drift.expected)
                _print_value("Current host", drift.current)
                print("    Changes:")
                for change in _list_change_summary(drift.current, drift.expected):
                    print(f"      {change}")
            continue
        if area.component_drift is not None:
            component = area.component_drift
            print(f"\n  {area.label}:")
            print(f"    Script: {component.script_name}")
            print("    Changes:")
            for drift in component.fields:
                repository = (
                    "(missing)"
                    if drift.expected is MISSING
                    else json.dumps(drift.expected, ensure_ascii=False)
                )
                current = (
                    "(missing)"
                    if drift.current is MISSING
                    else json.dumps(drift.current, ensure_ascii=False)
                )
                print(f"      {drift.change}")
                print(f"        Installed: {current}")
                print(f"        Repository: {repository}")
            print("\n    Effect:")
            print(f"      {_component_effect(component)}")
            continue
        print(f"\n  {area.label} — {area.managed_value}")
        print(f"    Repository: {area.repository_value}")
        print(f"    Current host: {area.current_value}")
        if "not present" in area.current_value:
            change = "+ managed value will be installed"
        else:
            change = "~ managed value will be replaced"
        print(f"    Changes: {change}")


def _component_effect(component: ComponentDrift) -> str:
    script_name = Path(component.script_name).name
    if component.pin_only:
        managed_kind = (
            "statusLine" if component.name.endswith("statusLine") else "hook"
        )
        return (
            f"Refresh the managed {managed_kind} so it trusts the current "
            f"repository version of {script_name}."
        )
    component_field = next(
        (field for field in component.fields if field.name == "managed component"),
        None,
    )
    if component_field is not None and component_field.current is MISSING:
        return f"Install the repository-managed {component.name}."
    field_names = {field.name for field in component.fields}
    if field_names == {"hash-mismatch recovery command"}:
        recovery = component.fields[0].expected
        return (
            "Use "
            f"{recovery} when the managed script hash check fails."
        )
    if field_names == {"managed boundary"}:
        return (
            "Keep only the managed hook inside the markers. No setting changes, "
            "and Codex does not ask to review the hook again."
        )
    if "unparsed command structure SHA-256" in field_names:
        return (
            "Replace the unrecognized managed command structure with the "
            "repository definition."
        )
    return "Replace the listed managed properties with the repository values."


def _component_change_summary(component: ComponentDrift) -> str:
    script_name = Path(component.script_name).name
    if component.pin_only:
        return f"refresh {script_name} hash pin"
    component_field = next(
        (field for field in component.fields if field.name == "managed component"),
        None,
    )
    if component_field is not None and component_field.current is MISSING:
        return f"install {component.name}"
    field_names = {field.name for field in component.fields}
    if field_names == {"hash-mismatch recovery command"}:
        return "update hash-mismatch recovery command"
    if field_names == {"unparsed command structure SHA-256"}:
        return "replace unrecognized command structure"
    return "update " + ", ".join(field.name for field in component.fields)


def print_changes_to_apply(areas: tuple[ManagedArea, ...]) -> None:
    print("\nChanges to apply:")
    for area in areas:
        if not area.drifted:
            continue
        if area.preference_drift:
            fields = ", ".join(drift.path for drift in area.preference_drift)
            summary = f"replace {fields}"
        elif area.component_drift is not None:
            summary = _component_change_summary(area.component_drift)
        elif "not present" in area.current_value:
            summary = "install the managed value"
        else:
            summary = "replace the managed value"
        print(f"  - {area.label}: {summary}")


def _print_error(exc: Exception) -> None:
    print("Managed configuration dry-run:", file=sys.stderr)
    print(f"ERROR: {exc}", file=sys.stderr)
    print("Result: synchronization cannot proceed safely.", file=sys.stderr)
    print("No files were modified.", file=sys.stderr)


def _warn_hook_and_override(plan: SyncPlan, args: argparse.Namespace) -> None:
    hook_area = next(
        area for area in plan.areas if area.label == "Codex SessionStart hook"
    )
    if hook_area.drifted and hook_area.hook_definition_changed:
        print(
            "WARNING: Codex hook definition changed; review and trust it with /hooks",
            file=sys.stderr,
        )
    override = args.codex_home / "AGENTS.override.md"
    if override.exists() and override.stat().st_size:
        print(
            "WARNING: non-empty AGENTS.override.md takes precedence; managed "
            "AGENTS.md guidance is inactive",
            file=sys.stderr,
        )


def expected_labels(values: list[str]) -> set[str]:
    labels = {
        label.strip() for value in values for label in value.split(";")
    } - {""}
    if not labels:
        raise SyncError("--expect names no area label")
    return labels


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agents-template", required=True, type=Path)
    parser.add_argument("--hooks-template", required=True, type=Path)
    parser.add_argument("--preferences-template", required=True, type=Path)
    parser.add_argument("--status-script", required=True, type=Path)
    parser.add_argument("--claude-status-line-script", required=True, type=Path)
    parser.add_argument(
        "--codex-home",
        type=Path,
        default=Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"),
        help="Codex config dir (default: CODEX_HOME, else ~/.codex)",
    )
    parser.add_argument(
        "--claude-config-dir",
        dest="claude_config_dirs",
        action="append",
        default=[],
        type=Path,
        metavar="DIR",
        help="Claude config dir to converge; repeat for every one in use",
    )
    parser.add_argument(
        "--claude-config-dirs",
        dest="claude_config_dir_list",
        metavar="LIST",
        help=(
            "Claude config dirs separated like PATH (CLAUDE_CONFIG_DIRS), by ':' "
            "or on Windows by ';'; without any dir, ~/.claude and each ~/.claude-* "
            "dir holding a .claude.json are discovered, skipping copy or backup names"
        ),
    )
    parser.add_argument(
        "--claude-skill-template",
        dest="claude_skill_templates",
        action="append",
        default=[],
        type=Path,
        metavar="PATH",
        help=(
            "<name>-SKILL.md template installed as DIR/skills/<name>/SKILL.md; "
            "an installed file without the ownership marker is kept"
        ),
    )
    parser.add_argument(
        "--claude-rule-template",
        dest="claude_rule_templates",
        action="append",
        default=[],
        type=Path,
        metavar="PATH",
        help=(
            "<name>-RULE.md template installed as DIR/rules/<name>.md, a user "
            "rule loaded in every session; an installed file without the "
            "ownership marker is kept"
        ),
    )
    parser.add_argument(
        "--python",
        default="python3",
        help="Python interpreter to embed in generated SessionStart hook commands",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--interactive", action="store_true")
    mode.add_argument(
        "--expect",
        action="append",
        metavar="LABELS",
        help=(
            "apply without a prompt only when every drifted area is listed; "
            "area labels as the status lines print them, separated by ';'"
        ),
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        config_dirs, skipped = select_claude_config_dirs(args)
    except (OSError, SyncError) as exc:
        _print_error(exc)
        return 1
    print_claude_config_dirs(config_dirs, skipped)
    try:
        plan = build_sync_plan(args, config_dirs)
    except (OSError, SyncError) as exc:
        _print_error(exc)
        return 1

    expected = None
    if args.expect:
        try:
            expected = expected_labels(args.expect)
            unknown = sorted(expected - {area.label for area in plan.areas})
            if unknown:
                raise SyncError(
                    "--expect names unknown area labels: "
                    + "; ".join(unknown)
                    + ". Known labels: "
                    + "; ".join(area.label for area in plan.areas)
                )
        except SyncError as exc:
            _print_error(exc)
            return 1

    drifted = any(area.drifted for area in plan.areas)
    if args.check or args.interactive or expected is not None:
        print("Managed configuration dry-run:")
        print_area_statuses(plan.areas)
        if drifted:
            print_drift_details(plan.areas)
        else:
            print("\nResult: everything is already current.")
            print("No files changed.")
            return 0

    if args.check:
        print("\nResult: managed configuration drift detected.")
        print("No files were modified.")
        return 1

    if expected is not None:
        drifted_labels = [area.label for area in plan.areas if area.drifted]
        unexpected = [label for label in drifted_labels if label not in expected]
        if unexpected:
            print("\nResult: drift outside the expected areas: " + "; ".join(unexpected))
            print("No files were modified.")
            return 1
        print_changes_to_apply(plan.areas)
        current = [
            area.label
            for area in plan.areas
            if area.label in expected and not area.drifted
        ]
        if current:
            print("\nExpected but already current: " + "; ".join(current))

    if args.interactive:
        print_changes_to_apply(plan.areas)
        print(
            "\nWARNING:\n"
            "  Applying workspace-meta will replace the current local values\n"
            "  of the managed settings shown above.\n\n"
            "  Unmanaged local configuration will be preserved.\n"
        )
        try:
            answer = input("Apply these changes? [y/N]: ")
        except EOFError:
            answer = ""
        if answer not in {"y", "Y"}:
            print("\nNo changes applied.")
            return 0

    try:
        written_paths = apply_prevalidated(list(plan.updates))
    except (OSError, SyncError) as exc:
        print(f"ERROR: managed configuration write failed: {exc}", file=sys.stderr)
        return 1

    try:
        final_plan = build_sync_plan(args, config_dirs)
    except (OSError, SyncError) as exc:
        print(f"ERROR: post-apply validation failed: {exc}", file=sys.stderr)
        return 1
    remaining_drift = [area.label for area in final_plan.areas if area.drifted]
    if remaining_drift:
        print(
            "ERROR: post-apply validation still found drift: "
            + ", ".join(remaining_drift),
            file=sys.stderr,
        )
        return 1

    if args.interactive or expected is not None:
        print("\nFinal managed configuration:")
    print_area_statuses(plan.areas, written_paths)
    updated_count = sum(
        area.drifted and area.path in written_paths for area in plan.areas
    )
    print(
        f"\nSync complete: {updated_count} updated, "
        f"{len(plan.areas) - updated_count} unchanged."
    )
    _warn_hook_and_override(plan, args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
