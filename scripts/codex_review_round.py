#!/usr/bin/env python3
"""Run one Codex review round after checking the account's live usage.

Usage:
  python3 ~/workspace/scripts/codex_review_round.py -- COMMAND...

The required step of `.agents/rules/codex-runtime.md` Read-Only Review Runs,
made executable. It:

1. holds a lock on this host from the check to the end of the round, so review
   rounds run one at a time;
2. reads the account's usage limits once, through a one-shot
   `codex app-server` that receives exactly `initialize`, `initialized`, and
   `account/rateLimits/read`;
3. decides whether what is left covers a round of this kind: a first run, or a
   resume, which needs less when the resumed thread's last turn completed
   within the warm period (the time of the last `task_complete` event in its
   session record; only event types and times are read, never content);
4. runs COMMAND on go, and also, reported as unchecked, when the read failed;
5. reads again after the round, prints how the account's usage changed during
   it (other activity on the account included), and says when the account was
   at a limit by the round's end.

Its lines go to stderr. They never carry account ids, the plan, credits, or
raw error text. Exit status: COMMAND's on go or unchecked; 75 on no-go, when
COMMAND does not run; 2 on a usage error; 128 plus the signal number when an
interrupt, SIGTERM, or SIGHUP stopped the script, which first stops the round.

The needs are policy data with one source, DEFAULTS below; changing them is
the operator's decision. On one host the operator may set them in the
host-local settings file, `$XDG_CONFIG_HOME/workspace-meta/codex-review-round.json`
(`~/.config/...` when XDG_CONFIG_HOME is unset), a JSON object with any of the
DEFAULTS keys; the lines show each value set there and the file's path.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import time

NO_GO = 75

DEFAULTS = {
    # Percent of a window that must be left before a round starts.
    "fresh_five_hour": 45,  # a first run, or a resume after the warm period
    "fresh_weekly": 8,
    "warm_five_hour": 20,  # a resume within warm_minutes of the previous round
    "warm_weekly": 3,
    "warm_minutes": 15,
    "lock_wait_minutes": 20,  # then no-go: another round still holds the lock
}
RANGES = {
    "fresh_five_hour": (0, 100),
    "fresh_weekly": (0, 100),
    "warm_five_hour": (0, 100),
    "warm_weekly": (0, 100),
    "warm_minutes": (0, 1440),
    "lock_wait_minutes": (0, 1440),
}

CLIENT_INFO = {
    "name": "workspace_meta_review_round",
    "title": "workspace-meta review round",
    "version": "1",
}
READ_PARAMS = {"excludeResetCreditDetails": True, "supportsLunaReserve": False}
INIT_TIMEOUT = 15.0
READ_TIMEOUT = 15.0
STOP_GRACE = 3.0
ROUND_STOP_GRACE = 10.0
VERSION_TIMEOUT = 5.0
LOCK_POLL = 2.0
SHORT_WINDOW_MAX_MINUTES = 24 * 60
RESET_TOLERANCE = 600.0
UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

RUNTIME_MODULE = Path(__file__).resolve().parents[1] / ".agents/rules/codex-runtime.md"
CHECKED_ON = re.compile(r"Checked on codex-cli (\d+(?:\.\d+)+)")
PREFIX = "codex-review-round:"


def say(text: str) -> None:
    print(f"{PREFIX} {text}", file=sys.stderr, flush=True)


def shown(path: Path) -> str:
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home):] if home != "/" and text.startswith(home + "/") else text


# Settings --------------------------------------------------------------------

def settings_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME", "")
    root = Path(base) if base and os.path.isabs(base) else Path.home() / ".config"
    return root / "workspace-meta" / "codex-review-round.json"


def load_settings(path: Path) -> tuple[dict, list[str]]:
    """The settings in force, and a note for each value the operator set."""
    where = f"settings file {shown(path)}"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return dict(DEFAULTS), []
    except OSError:
        return dict(DEFAULTS), [f"{where} is unreadable; defaults used"]
    try:
        data = json.loads(text)
    except ValueError:
        return dict(DEFAULTS), [f"{where} is not JSON; defaults used"]
    if not isinstance(data, dict):
        return dict(DEFAULTS), [f"{where} is not a JSON object; defaults used"]
    for key, value in data.items():
        if key not in DEFAULTS:
            return dict(DEFAULTS), [f"{where} has an unknown key; defaults used"]
        low, high = RANGES[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            return dict(DEFAULTS), [f"{where} has an invalid {key}; defaults used"]
    settings = dict(DEFAULTS)
    changed = []
    for key, value in data.items():
        settings[key] = value
        if value != DEFAULTS[key]:
            changed.append(f"{key} {value:g} (default {DEFAULTS[key]})")
    return settings, ([f"{where}: " + ", ".join(changed)] if changed else [])


# The round's kind ------------------------------------------------------------

def codex_home() -> Path:
    base = os.environ.get("CODEX_HOME", "")
    return Path(base) if base else Path.home() / ".codex"


def resumed_thread(command: list[str]) -> tuple[bool, str | None]:
    """Whether COMMAND resumes a Codex thread, and the thread's id when it
    names one by UUID."""
    if "resume" not in command[1:]:
        return False, None
    for arg in command[command.index("resume", 1) + 1:]:
        if UUID.fullmatch(arg):
            return True, arg.lower()
    return True, None


def session_record(thread: str) -> Path | None:
    suffix = f"{thread}.jsonl"
    for dirpath, _, files in os.walk(codex_home() / "sessions"):
        for name in files:
            if name.lower().endswith(suffix):
                return Path(dirpath) / name
    return None


def last_completion(record: Path) -> float | None:
    """When the thread's last turn completed: the timestamp of the last
    `task_complete` event in its session record. The record's modification
    time is no guide, since Codex also appends metadata without a turn. Only
    event types and times are read."""
    stamp = None
    try:
        with open(record, "rb") as lines:
            for raw in lines:
                if b'"task_complete"' not in raw:
                    continue
                try:
                    event = json.loads(raw)
                except ValueError:
                    continue
                payload = event.get("payload") if isinstance(event, dict) else None
                if isinstance(payload, dict) and payload.get("type") == "task_complete" \
                        and isinstance(event.get("timestamp"), str):
                    stamp = event["timestamp"]
    except OSError:
        return None
    if stamp is None:
        return None
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when.timestamp() if when.tzinfo is not None else None


def round_kind(command: list[str], now: float, warm_minutes: float) -> tuple[str, str]:
    """"warm" for a resume whose thread's last turn completed within
    warm_minutes, else "fresh"; and the line's text for it."""
    resume, thread = resumed_thread(command)
    if not resume:
        return "fresh", "first run"
    if thread is None:
        return "fresh", "resume without a session id, counted as a first run"
    record = session_record(thread)
    end = last_completion(record) if record is not None else None
    if end is None:
        return "fresh", "resume whose previous round's end was not found, counted as a first run"
    gap = now - end
    if gap < 0:
        return "fresh", "resume whose previous round ended in the future, counted as a first run"
    if gap <= warm_minutes * 60:
        return "warm", f"resume {gap / 60:.0f} min after the previous round"
    return "fresh", f"resume {gap / 60:.0f} min after the previous round, counted as a first run"


# Codex -----------------------------------------------------------------------

def feature_toggles(command: list[str]) -> list[str]:
    """The review command's feature toggles, passed on to the read so that
    both start Codex with the same features off."""
    toggles: list[str] = []
    i = 0
    while i < len(command):
        arg = command[i]
        if arg in ("--disable", "--enable") and i + 1 < len(command):
            toggles += [arg, command[i + 1]]
            i += 2
            continue
        for flag in ("--disable=", "--enable="):
            if arg.startswith(flag):
                toggles += [flag[:-1], arg[len(flag):]]
        i += 1
    return toggles


def codex_binary(command: list[str]) -> str:
    """The Codex the round runs, so that the read asks the same one."""
    return command[0] if os.path.basename(command[0]) == "codex" else "codex"


def codex_version(codex: str) -> str | None:
    try:
        done = subprocess.run([codex, "--version"], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=VERSION_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"\d+(?:\.\d+)+", done.stdout)
    return match.group(0) if match else None


def checked_version(path: Path = RUNTIME_MODULE) -> str | None:
    """The Codex version Read-Only Review Runs was last checked on."""
    try:
        match = CHECKED_ON.search(path.read_text(encoding="utf-8"))
    except OSError:
        return None
    return match.group(1) if match else None


# The one-shot read -----------------------------------------------------------

@dataclass
class Reading:
    result: dict | None = None
    failure: str = ""  # why there is no result; never raw error text


class Channel:
    """Newline-delimited JSON-RPC over a child's stdin and stdout."""

    def __init__(self, proc: subprocess.Popen) -> None:
        self.proc = proc
        self.buffer = b""

    def send(self, message: dict) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write((json.dumps(message) + "\n").encode())
        self.proc.stdin.flush()

    def reply(self, want_id: int, timeout: float) -> tuple[dict | None, str]:
        """The reply to request want_id; other messages are dropped unread."""
        assert self.proc.stdout is not None
        fd = self.proc.stdout.fileno()
        deadline = time.monotonic() + timeout
        while True:
            while b"\n" in self.buffer:
                line, self.buffer = self.buffer.split(b"\n", 1)
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if (isinstance(message, dict) and message.get("id") == want_id
                        and ("result" in message or "error" in message)):
                    return message, ""
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None, "timeout"
            ready, _, _ = select.select([fd], [], [], min(remaining, 0.5))
            if not ready:
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                return None, "closed"
            self.buffer += chunk


def error_code(message: dict) -> str:
    error = message.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    return f" (error code {code})" if isinstance(code, int) and not isinstance(code, bool) else ""


def stop(proc: subprocess.Popen) -> None:
    """Close stdin, then escalate to SIGTERM and SIGKILL for the child's whole
    process group, so that no server is left holding Codex's files."""
    try:
        if proc.stdin is not None:
            proc.stdin.close()
    except OSError:
        pass
    for sig in (None, signal.SIGTERM, signal.SIGKILL):
        if sig is not None:
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                pass
        try:
            proc.wait(timeout=STOP_GRACE)
            break
        except subprocess.TimeoutExpired:
            continue
    try:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                return
            time.sleep(min(STOP_GRACE, 0.5))
    finally:
        if proc.stdout is not None:
            proc.stdout.close()


def read_limits(codex: str, toggles: list[str], init_timeout: float = INIT_TIMEOUT,
                read_timeout: float = READ_TIMEOUT) -> Reading:
    """One account/rateLimits/read through a one-shot stdio app-server."""
    try:
        proc = subprocess.Popen([codex, "app-server", "--listen", "stdio://", *toggles],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return Reading(failure="could not start codex app-server")
    channel = Channel(proc)
    try:
        channel.send({"method": "initialize", "id": 0, "params": {"clientInfo": CLIENT_INFO}})
        reply, why = channel.reply(0, init_timeout)
        if reply is None:
            return Reading(failure=f"no reply to initialize ({why})")
        if "error" in reply:
            return Reading(failure="initialize failed" + error_code(reply))
        channel.send({"method": "initialized", "params": {}})
        channel.send({"method": "account/rateLimits/read", "id": 1, "params": READ_PARAMS})
        reply, why = channel.reply(1, read_timeout)
        if reply is None:
            if why == "timeout":
                return Reading(failure=f"no usage reply within {read_timeout:g} s")
            return Reading(failure="codex app-server closed before the usage reply")
        if "error" in reply:
            return Reading(failure="usage read failed" + error_code(reply))
        if not isinstance(reply.get("result"), dict):
            return Reading(failure="usage reply has no result")
        return Reading(result=reply["result"])
    except OSError:
        return Reading(failure="codex app-server closed the connection")
    finally:
        try:
            stop(proc)
        except (Stopped, KeyboardInterrupt):
            stop(proc)  # the first stop signal cut it short; later ones are ignored
            raise


# The decision ----------------------------------------------------------------

@dataclass
class Window:
    label: str
    long: bool
    used: float
    resets_at: float | None
    reset_passed: bool = False
    need: float = 0.0

    @property
    def left(self) -> float:
        return max(0.0, 100.0 - self.used)


@dataclass
class Decision:
    verdict: str  # "go", "no-go", or "unchecked"
    windows: list[Window] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    recheck_at: float | None = None


def number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def codex_snapshot(result: dict) -> dict | None:
    by_id = result.get("rateLimitsByLimitId")
    if isinstance(by_id, dict) and isinstance(by_id.get("codex"), dict):
        return by_id["codex"]
    single = result.get("rateLimits")
    if isinstance(single, dict) and single.get("limitId") == "codex":
        return single
    return None


def window_label(minutes: float | None, long: bool) -> str:
    if minutes == 300:
        return "5-hour window"
    if minutes == 10080:
        return "weekly window"
    if minutes is not None:
        return f"{minutes:g}-minute window"
    return "long window" if long else "short window"


def windows_of(snapshot: dict, allowed: object, now: float) -> list[Window] | str:
    """The snapshot's windows, each classed by its duration, or why not.
    A null duration takes its slot's class. A reset time in the past counts
    as a reset only when the backend allows usage: the protocol says a null
    permission must not be read as recovery."""
    windows = []
    for slot in ("primary", "secondary"):
        raw = snapshot.get(slot)
        if raw is None:
            continue
        if not isinstance(raw, dict) or number(raw.get("usedPercent")) is None:
            return f"the {slot} window has no usage figure"
        used = number(raw["usedPercent"])
        minutes = number(raw.get("windowDurationMins"))
        if minutes is not None and minutes <= 0:
            minutes = None
        long = minutes > SHORT_WINDOW_MAX_MINUTES if minutes is not None else slot == "secondary"
        resets_at = number(raw.get("resetsAt"))
        window = Window(window_label(minutes, long), long, used, resets_at)
        if resets_at is not None and resets_at <= now and allowed is True:
            window.used, window.reset_passed = 0.0, True
        windows.append(window)
    return windows


def blocks_of(result: dict, snapshot: dict | None) -> list[str]:
    """What the reply says blocks usage outright. The reached type is not
    shown: its values name the account's role and credit state."""
    blocks = []
    if result.get("ordinaryUsageAllowed") is False:
        blocks.append("usage not allowed now")
    if snapshot is not None:
        reached = snapshot.get("rateLimitReachedType")
        if isinstance(reached, str) and reached:
            blocks.append("limit reached")
        if snapshot.get("spendControlReached") is True:
            blocks.append("spend control reached")
    return blocks


def decide(result: dict, kind: str, settings: dict, now: float) -> Decision:
    snapshot = codex_snapshot(result)
    allowed = result.get("ordinaryUsageAllowed")
    blocks = blocks_of(result, snapshot)
    windows = windows_of(snapshot, allowed, now) if snapshot is not None else "the reply has no codex limits"
    if isinstance(windows, str):
        if not blocks:
            return Decision("unchecked", reasons=[windows])
        windows_note, windows = windows, []
    else:
        windows_note = ""
    for window in windows:
        window.need = float(settings[f"{kind}_{'weekly' if window.long else 'five_hour'}"])
    if not windows and allowed is not True and not blocks:
        return Decision("unchecked", reasons=["the reply has no usage windows and no usage permission"])

    short = [w for w in windows if w.left <= 0 or w.left < w.need]
    if not short and not blocks:
        return Decision("go", windows)

    reasons = list(blocks)
    for window in short:
        text = f"{window.label} has {window.left:g}% left, needs {window.need:g}%"
        if window.resets_at is not None and window.resets_at > now:
            text += f", resets {clock(window.resets_at)}"
        reasons.append(text)
    if windows_note:
        reasons.append(windows_note)
    if blocks == ["usage not allowed now"] and not short:
        reasons.append("cause unknown")
    resets = [w.resets_at for w in short if w.resets_at is not None and w.resets_at > now]
    return Decision("no-go", windows, reasons, max(resets) if resets else None)


def limit_reached(result: dict, now: float) -> bool:
    """Whether a read shows the account at a usage limit."""
    snapshot = codex_snapshot(result)
    if blocks_of(result, snapshot):
        return True
    if snapshot is None:
        return False
    windows = windows_of(snapshot, result.get("ordinaryUsageAllowed"), now)
    return not isinstance(windows, str) and any(w.left <= 0 for w in windows)


def clock(epoch: float) -> str:
    return time.strftime("%m-%d %H:%M %Z", time.localtime(epoch))


def describe(decision: Decision, kind_text: str, version_text: str, notes: list[str]) -> str:
    parts = [decision.verdict]
    for window in decision.windows:
        text = f"{window.label} {window.used:g}% used, needs {window.need:g}% left"
        if window.reset_passed:
            text += " (its reset time has passed)"
        parts.append(text)
    parts += decision.reasons
    if decision.verdict == "no-go":
        when = clock(decision.recheck_at) if decision.recheck_at is not None else "unknown"
        parts.append(f"earliest re-check {when}; round not started")
    elif decision.verdict == "unchecked":
        parts.append("round runs unchecked")
    parts += [kind_text, version_text, *notes]
    return " | ".join(parts)


def cost_text(before: list[Window], after: list[Window]) -> str:
    parts = []
    for old in before:
        new = next((w for w in after if w.label == old.label), None)
        if new is None:
            continue
        rolled = (not old.reset_passed and old.resets_at is not None and new.resets_at is not None
                  and abs(new.resets_at - old.resets_at) > RESET_TOLERANCE)
        if rolled:
            parts.append(f"{new.label} reset during the round, now {new.used:g}% used")
        else:
            parts.append(f"{new.label} {new.used - old.used:+g} points, now {new.used:g}% used")
    return ", ".join(parts) if parts else "no window to compare"


# The round -------------------------------------------------------------------

class Stopped(Exception):
    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


def on_signal(signum: int, frame: object) -> None:
    """Stop in order: the read's server and the round are stopped and the
    lock released before the script exits; a second signal is ignored."""
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, signal.SIG_IGN)
    raise Stopped(signum)


def lock_path() -> Path:
    """One path for every session that shares this HOME, whatever the rest
    of its environment."""
    cache = Path.home() / ".cache/workspace-meta"
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    return cache / "codex-review.lock"


def take_lock(path: Path, wait_seconds: float) -> int | None:
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    deadline = time.monotonic() + wait_seconds
    waiting = False
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    os.close(fd)
                    return None
                if not waiting:
                    say(f"another review round holds the host lock; waiting up to "
                        f"{wait_seconds / 60:g} min")
                    waiting = True
                time.sleep(LOCK_POLL)
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def run_round(command: list[str]) -> int:
    """Run the review command; if the script is stopped meanwhile, stop the
    round first, so that no round outlives the lock."""
    child = subprocess.Popen(command)
    try:
        return child.wait()
    except BaseException:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=ROUND_STOP_GRACE)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        raise


def parse(argv: list[str]) -> list[str] | int:
    path = shown(settings_file())
    parser = argparse.ArgumentParser(
        prog="codex_review_round.py", usage="%(prog)s -- COMMAND...",
        description=("Run one Codex review round after a check of the account's live usage "
                     "limits. The needs default to the script's DEFAULTS; the operator may "
                     f"set them on this host in {path}."))
    if "--" not in argv:
        try:
            parser.parse_args(argv)
        except SystemExit as exc:
            return int(exc.code or 0)
        parser.print_usage(sys.stderr)
        return 2
    split = argv.index("--")
    try:
        parser.parse_args(argv[:split])
    except SystemExit as exc:
        return int(exc.code or 0)
    command = argv[split + 1:]
    if not command:
        print("codex_review_round.py: give the review command after --", file=sys.stderr)
        return 2
    return command


def run(argv: list[str]) -> int:
    command = parse(argv)
    if isinstance(command, int):
        return command
    fd = None
    try:
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sig, on_signal)
        settings, notes = load_settings(settings_file())
        try:
            fd = take_lock(lock_path(), settings["lock_wait_minutes"] * 60)
        except OSError as exc:
            say(f"no-go | cannot take the host lock ({exc.strerror or 'error'}) | "
                "earliest re-check unknown; round not started")
            return NO_GO
        if fd is None:
            say(f"no-go | another review round still held the host lock after "
                f"{settings['lock_wait_minutes']:g} min | earliest re-check when that round "
                "ends; round not started")
            return NO_GO

        kind, kind_text = round_kind(command, time.time(), settings["warm_minutes"])
        codex = codex_binary(command)
        version, checked = codex_version(codex), checked_version()
        if version is None:
            version_text = "codex version unknown"
        elif checked is not None and version != checked:
            version_text = f"codex {version}, unverified (checked on {checked})"
        else:
            version_text = f"codex {version}"

        toggles = feature_toggles(command)
        before = read_limits(codex, toggles)
        if before.result is None:
            decision = Decision("unchecked", reasons=[before.failure])
        else:
            decision = decide(before.result, kind, settings, time.time())
        say(describe(decision, kind_text, version_text, notes))
        if decision.verdict == "no-go":
            return NO_GO

        try:
            code = run_round(command)
        except OSError:
            say("could not start the review command | command exit 127")
            return 127

        after = read_limits(codex, toggles)
        if after.result is None:
            cost = f"cost unknown ({after.failure})"
        else:
            snapshot = codex_snapshot(after.result)
            windows = (windows_of(snapshot, after.result.get("ordinaryUsageAllowed"), time.time())
                       if snapshot is not None else "the reply has no codex limits")
            if isinstance(windows, str):
                cost = f"cost unknown ({windows})"
            elif decision.windows:
                cost = ("account usage change during the round (other activity included): "
                        + cost_text(decision.windows, windows))
            else:
                cost = "now " + ", ".join(f"{w.label} {w.used:g}% used" for w in windows)
            if limit_reached(after.result, time.time()):
                cost += (" | the account was at a usage limit by the round's end: check the"
                         " round's session record for usage_limit_exceeded before using its answer")
        exit_code = code if code >= 0 else 128 - code
        say(f"{cost} | command exit {exit_code}")
        return exit_code
    except (Stopped, KeyboardInterrupt) as exc:
        signum = exc.signum if isinstance(exc, Stopped) else signal.SIGINT
        say(f"stopped by signal {int(signum)}; any round started was stopped")
        return 128 + int(signum)
    finally:
        if fd is not None:
            os.close(fd)


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
