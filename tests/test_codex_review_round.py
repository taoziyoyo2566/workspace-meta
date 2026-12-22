from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

if os.name == "nt":
    raise unittest.SkipTest("the usage check, supported on Linux and macOS only")

import fcntl  # after the skip: Windows has no fcntl


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/codex_review_round.py"
SPEC = importlib.util.spec_from_file_location("codex_review_round", SCRIPT)
assert SPEC and SPEC.loader
ROUND = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = ROUND
SPEC.loader.exec_module(ROUND)

NOW = 1_900_000_000.0
FRESH_5H = ROUND.DEFAULTS["fresh_five_hour"]
WARM_5H = ROUND.DEFAULTS["warm_five_hour"]
THREAD = "01a2b3c4-d5e6-7f80-91a2-b3c4d5e6f708"
SECRETS = ("account-secret-id", "plan-secret-type", "credit-secret-balance",
           "host-secret-name", "install-secret-id", "/home/someone",
           "workspace_owner", "credits_depleted")

# A stand-in for codex: `--version`, `exec` (the review round), and a stdio
# `app-server` that logs what it receives and answers each usage read with the
# next reply in FAKE_CODEX_REPLY, or fails as FAKE_CODEX_MODE says.
FAKE_CODEX = r'''#!/usr/bin/env python3
import fcntl, json, os, signal, sys, time
args = sys.argv[1:]
log = os.environ.get("FAKE_CODEX_LOG")
def note(entry):
    if log:
        with open(log, "a") as f:
            f.write(json.dumps(entry) + "\n")
if args == ["--version"]:
    print("codex-cli " + os.environ.get("FAKE_CODEX_VERSION", "0.179.0"))
    sys.exit(0)
note({"argv": args})
if args[:1] == ["exec"]:
    state = "missing"
    lock = os.path.join(os.environ.get("HOME", ""), ".cache/workspace-meta/codex-review.lock")
    try:
        fd = os.open(lock, os.O_RDWR)
    except OSError:
        pass
    else:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            state = "free"
        except BlockingIOError:
            state = "held"
        os.close(fd)
    note({"exec_pid": os.getpid(), "lock": state})
    time.sleep(float(os.environ.get("FAKE_CODEX_EXEC_SLEEP", "0")))
    note({"stdin": sys.stdin.read()})
    print(json.dumps({"type": "thread.started", "thread_id": "fake-thread"}))
    sys.exit(int(os.environ.get("FAKE_CODEX_EXEC_EXIT", "0")))
mode = os.environ.get("FAKE_CODEX_MODE", "reply")
for line in sys.stdin:
    message = json.loads(line)
    note({"method": message.get("method"), "id": message.get("id"), "params": message.get("params")})
    if message.get("method") == "initialize":
        print(json.dumps({"id": message["id"], "result": {
            "userAgent": "fake", "codexHome": "/home/someone/.codex",
            "platformFamily": "unix", "platformOs": "linux"}}), flush=True)
        print(json.dumps({"method": "remoteControl/status/changed", "params": {
            "serverName": "host-secret-name", "installationId": "install-secret-id",
            "status": "disabled"}}), flush=True)
    elif message.get("method") == "account/rateLimits/read":
        if mode == "hang":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            child = os.fork()
            if child == 0:
                time.sleep(600)
                os._exit(0)
            with open(os.environ["FAKE_CODEX_PIDFILE"], "w") as f:
                f.write(f"{os.getpid()} {child}")
            time.sleep(600)
        elif mode == "error":
            print(json.dumps({"id": message["id"], "error": {
                "code": -32600,
                "message": "chatgpt authentication required for account-secret-id"}}), flush=True)
        else:
            path = os.environ["FAKE_CODEX_REPLY"]
            with open(path) as f:
                replies = json.load(f)
            count = path + ".count"
            n = int(open(count).read()) if os.path.exists(count) else 0
            with open(count, "w") as f:
                f.write(str(n + 1))
            print(json.dumps({"id": message["id"],
                              "result": replies[min(n, len(replies) - 1)]}), flush=True)
'''


def window(used, minutes=300, resets_at=NOW + 3600):
    return {"usedPercent": used, "windowDurationMins": minutes, "resetsAt": resets_at}


def reply(primary=None, secondary=None, allowed=True, reached=None, spend=False,
          bucket="codex", resets=NOW):
    """A synthetic account/rateLimits/read result; ids and plan are decoys
    that must never reach the output."""
    primary = window(10, 300, resets + 3600) if primary is None else primary
    secondary = window(20, 10080, resets + 86400) if secondary is None else secondary
    snapshot = {
        "limitId": bucket, "limitName": None, "normalModelSlug": None,
        "primary": primary or None, "secondary": secondary or None,
        "credits": {"hasCredits": True, "unlimited": False, "balance": "credit-secret-balance"},
        "individualLimit": None, "spendControlReached": spend,
        "planType": "plan-secret-type", "rateLimitReachedType": reached,
    }
    return {"ordinaryUsageAllowed": allowed, "rateLimits": snapshot,
            "rateLimitsByLimitId": {bucket: snapshot}, "rateLimitResetCredits": None,
            "accountId": "account-secret-id", "rateLimitUpsell": None}


def decide(result, kind="fresh", settings=None):
    return ROUND.decide(result, kind, settings or dict(ROUND.DEFAULTS), NOW)


def gone(pid: int, timeout: float = 5.0) -> bool:
    """Whether pid has exited (a zombie awaiting its reaper counts)."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        try:
            with open(f"/proc/{pid}/stat") as f:
                if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                    return True
        except (OSError, IndexError):
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)


def session_record(codex_home: Path, thread: str, age: float, touched: float = 0.0) -> Path:
    """A synthetic session record whose last turn completed age seconds ago,
    then modified touched seconds ago (as a metadata append would)."""
    path = codex_home / "sessions/2026/12/21" / f"rollout-2026-12-21T10-00-00-{thread}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - age))
    path.write_text('{"type":"session_meta","payload":{"type":"session_meta"}}\n'
                    + json.dumps({"timestamp": stamp, "type": "event_msg",
                                  "payload": {"type": "task_complete"}}) + "\n"
                    + '{"type":"session_meta","payload":{"type":"session_meta"}}\n')
    when = time.time() - (touched or age)
    os.utime(path, (when, when))
    return path


class DecisionTests(unittest.TestCase):
    def test_go_when_enough_is_left(self) -> None:
        decision = decide(reply())
        self.assertEqual(decision.verdict, "go")
        self.assertEqual([(w.label, w.need) for w in decision.windows],
                         [("5-hour window", FRESH_5H), ("weekly window", 8)])

    def test_fresh_round_waits_for_the_short_window(self) -> None:
        decision = decide(reply(primary=window(70)))
        self.assertEqual(decision.verdict, "no-go")
        self.assertEqual(decision.recheck_at, NOW + 3600)
        self.assertTrue(any(r.startswith(f"5-hour window has 30% left, needs {FRESH_5H}%")
                            for r in decision.reasons))

    def test_warm_resume_needs_less(self) -> None:
        self.assertEqual(decide(reply(primary=window(70)), kind="warm").verdict, "go")
        self.assertEqual(decide(reply(primary=window(85)), kind="warm").verdict, "no-go")

    def test_weekly_window_binds(self) -> None:
        decision = decide(reply(secondary=window(95, 10080, NOW + 86400)))
        self.assertEqual(decision.verdict, "no-go")
        self.assertEqual(decision.recheck_at, NOW + 86400)

    def test_earliest_recheck_waits_for_every_short_window(self) -> None:
        decision = decide(reply(primary=window(90), secondary=window(97, 10080, NOW + 86400)))
        self.assertEqual(decision.recheck_at, NOW + 86400)

    def test_a_spent_window_blocks_whatever_its_need(self) -> None:
        settings = dict(ROUND.DEFAULTS, fresh_five_hour=0)
        self.assertEqual(decide(reply(primary=window(100)), settings=settings).verdict, "no-go")

    def test_blocked_without_a_short_window_is_cause_unknown(self) -> None:
        decision = decide(reply(allowed=False))
        self.assertEqual(decision.verdict, "no-go")
        self.assertIn("usage not allowed now", decision.reasons)
        self.assertIn("cause unknown", decision.reasons)
        self.assertIsNone(decision.recheck_at)

    def test_reached_type_and_spend_control_block(self) -> None:
        decision = decide(reply(reached="workspace_owner_credits_depleted"))
        self.assertEqual(decision.verdict, "no-go")
        self.assertIn("limit reached", decision.reasons)
        self.assertNotIn("cause unknown", decision.reasons)
        self.assertFalse(any("workspace" in r or "credit" in r for r in decision.reasons))
        self.assertEqual(decide(reply(spend=True)).verdict, "no-go")

    def test_blocks_hold_when_windows_cannot_be_read(self) -> None:
        cases = {
            "no windows, not allowed": reply(primary=False, secondary=False, allowed=False),
            "no windows, reached": reply(primary=False, secondary=False, allowed=None,
                                         reached="rate_limit_reached"),
            "no windows, spend": reply(primary=False, secondary=False, allowed=None, spend=True),
            "no usage figure": reply(primary={"windowDurationMins": 300}, allowed=False),
            "no codex bucket": reply(bucket="premium", allowed=False),
        }
        for name, result in cases.items():
            decision = decide(result)
            self.assertEqual(decision.verdict, "no-go", name)
            self.assertIsNone(decision.recheck_at, name)
        self.assertIn("the primary window has no usage figure",
                      decide(cases["no usage figure"]).reasons)

    def test_windows_are_classed_by_duration_not_slot(self) -> None:
        # A weekly window in the primary slot and no 5-hour window at all.
        decision = decide(reply(primary=window(95, 10080, NOW + 86400), secondary=False))
        self.assertEqual([w.label for w in decision.windows], ["weekly window"])
        self.assertEqual(decision.windows[0].need, 8)
        self.assertEqual(decision.verdict, "no-go")

    def test_null_duration_takes_its_slots_class(self) -> None:
        decision = decide(reply(primary=window(70, None), secondary=window(95, None)))
        self.assertEqual([(w.label, w.need) for w in decision.windows],
                         [("short window", FRESH_5H), ("long window", 8)])

    def test_past_reset_counts_only_when_usage_is_allowed(self) -> None:
        passed = window(90, 300, NOW - 600)
        decision = decide(reply(primary=passed))
        self.assertEqual(decision.verdict, "go")
        self.assertTrue(decision.windows[0].reset_passed)
        decision = decide(reply(primary=passed, allowed=None))
        self.assertEqual(decision.verdict, "no-go")
        self.assertIsNone(decision.recheck_at)  # never a re-check time in the past
        self.assertFalse(any("resets" in r for r in decision.reasons))

    def test_unreadable_replies_are_unchecked(self) -> None:
        self.assertEqual(decide(reply(bucket="premium")).verdict, "unchecked")
        no_figure = reply(primary={"windowDurationMins": 300, "resetsAt": NOW})
        self.assertEqual(decide(no_figure).verdict, "unchecked")
        bare = reply(primary=False, secondary=False, allowed=None)
        self.assertEqual(decide(bare).verdict, "unchecked")
        self.assertEqual(decide(reply(primary=False, secondary=False)).verdict, "go")

    def test_limit_reached_by_the_rounds_end(self) -> None:
        self.assertFalse(ROUND.limit_reached(reply(), NOW))
        self.assertTrue(ROUND.limit_reached(reply(primary=window(100)), NOW))
        self.assertTrue(ROUND.limit_reached(reply(allowed=False), NOW))
        self.assertTrue(ROUND.limit_reached(reply(reached="rate_limit_reached"), NOW))
        self.assertTrue(ROUND.limit_reached(reply(spend=True), NOW))
        self.assertFalse(ROUND.limit_reached(reply(bucket="premium"), NOW))

    def test_cost_compares_the_same_windows(self) -> None:
        before = ROUND.windows_of(reply()["rateLimits"], True, NOW)
        after = ROUND.windows_of(reply(primary=window(29),
                                       secondary=window(23, 10080, NOW + 86400))["rateLimits"],
                                 True, NOW)
        self.assertEqual(ROUND.cost_text(before, after),
                         "5-hour window +19 points, now 29% used, "
                         "weekly window +3 points, now 23% used")
        rolled = ROUND.windows_of(reply(primary=window(4, 300, NOW + 20000))["rateLimits"],
                                  True, NOW)
        self.assertIn("5-hour window reset during the round", ROUND.cost_text(before, rolled))


class InputTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write(self, name: str, text: str) -> Path:
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_settings_default_and_local_values(self) -> None:
        self.assertEqual(ROUND.load_settings(self.dir / "missing.json"), (ROUND.DEFAULTS, []))
        path = self.write("s.json", '{"fresh_five_hour": 60, "warm_weekly": 3}')
        settings, notes = ROUND.load_settings(path)
        self.assertEqual(settings["fresh_five_hour"], 60)
        self.assertEqual(notes, [f"settings file {path}: fresh_five_hour 60 (default {FRESH_5H})"])

    def test_invalid_settings_fall_back_to_defaults(self) -> None:
        for text in ('{"fresh_five_hour": 140}', '{"fresh_five_hour": true}',
                     '{"fresh_five_hour": NaN}', '{"lower_everything": 1}', "[]", "not json"):
            path = self.write("s.json", text)
            settings, notes = ROUND.load_settings(path)
            self.assertEqual(settings, ROUND.DEFAULTS, text)
            self.assertEqual(len(notes), 1, text)
            self.assertTrue(notes[0].startswith(f"settings file {path}"), text)
            self.assertTrue(notes[0].endswith("defaults used"), text)

    def test_settings_file_follows_xdg_config_home(self) -> None:
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.dir)}):
            self.assertEqual(ROUND.settings_file(),
                             self.dir / "workspace-meta/codex-review-round.json")
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "relative/dir"}):
            self.assertEqual(ROUND.settings_file(),
                             Path.home() / ".config/workspace-meta/codex-review-round.json")

    def test_round_kind_comes_from_the_resumed_threads_last_turn(self) -> None:
        codex_home = self.dir / "codex-home"
        session_record(codex_home, THREAD, age=5 * 60)
        stale = "01a2b3c4-d5e6-7f80-91a2-b3c4d5e6f799"
        session_record(codex_home, stale, age=20 * 60, touched=30)  # metadata appended later
        resume = ["codex", "exec", "resume", THREAD, "-c", 'sandbox_mode="read-only"', "-"]
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
            now = time.time()
            self.assertEqual(ROUND.round_kind(resume, now, 15),
                             ("warm", "resume 5 min after the previous round"))
            self.assertEqual(ROUND.round_kind(["codex", "exec", "-"], now, 15),
                             ("fresh", "first run"))
            kind, text = ROUND.round_kind(["codex", "exec", "resume", stale, "-"], now, 15)
            self.assertEqual((kind, text),
                             ("fresh", "resume 20 min after the previous round, counted as a first run"))
            kind, text = ROUND.round_kind(["codex", "exec", "resume", "--last", "-"], now, 15)
            self.assertEqual(kind, "fresh")
            self.assertIn("without a session id", text)
            other = "01a2b3c4-d5e6-7f80-91a2-b3c4d5e6f700"
            kind, text = ROUND.round_kind(["codex", "exec", "resume", other, "-"], now, 15)
            self.assertEqual(kind, "fresh")
            self.assertIn("previous round's end was not found", text)
            bare = codex_home / f"sessions/2026/12/21/rollout-x-{other}.jsonl"
            bare.write_text('{"type":"session_meta","payload":{"type":"session_meta"}}\n')
            kind, text = ROUND.round_kind(["codex", "exec", "resume", other, "-"], now, 15)
            self.assertEqual(kind, "fresh")  # a record with no completed turn
            self.assertIn("previous round's end was not found", text)

    def test_feature_toggles_follow_the_review_command(self) -> None:
        command = ["codex", "exec", "-s", "read-only", "--ignore-rules", "--disable", "hooks",
                   "--disable", "apps", "--disable=memories", "--enable", "x", "-"]
        self.assertEqual(ROUND.feature_toggles(command),
                         ["--disable", "hooks", "--disable", "apps", "--disable", "memories",
                          "--enable", "x"])
        self.assertEqual(ROUND.codex_binary(["/opt/bin/codex", "exec"]), "/opt/bin/codex")
        self.assertEqual(ROUND.codex_binary(["env", "codex", "exec"]), "codex")

    def test_checked_version_comes_from_the_runtime_module(self) -> None:
        version = ROUND.checked_version()
        self.assertIsNotNone(version)
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")


class FakeCodexCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.codex = self.dir / "bin/codex"
        self.codex.parent.mkdir()
        self.codex.write_text(FAKE_CODEX, encoding="utf-8")
        self.codex.chmod(self.codex.stat().st_mode | stat.S_IEXEC)
        self.log = self.dir / "log.jsonl"
        self.replies = self.dir / "replies.json"
        self.pidfile = self.dir / "fake.pid"
        self.env = {"FAKE_CODEX_LOG": str(self.log), "FAKE_CODEX_REPLY": str(self.replies),
                    "FAKE_CODEX_PIDFILE": str(self.pidfile)}

    def tearDown(self) -> None:
        if self.pidfile.exists():
            for pid in self.pidfile.read_text().split():
                try:
                    os.kill(int(pid), signal.SIGKILL)
                except (ProcessLookupError, ValueError):
                    pass
        self.tmp.cleanup()

    def entries(self) -> list[dict]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]


class ReadTests(FakeCodexCase):
    def read(self, toggles=(), **kwargs):
        with mock.patch.dict(os.environ, self.env):
            return ROUND.read_limits(str(self.codex), list(toggles), **kwargs)

    def test_read_sends_exactly_three_messages(self) -> None:
        self.replies.write_text(json.dumps([reply()]))
        reading = self.read(["--disable", "hooks"])
        self.assertIsNotNone(reading.result)
        entries = self.entries()
        self.assertEqual(entries[0], {"argv": ["app-server", "--listen", "stdio://",
                                               "--disable", "hooks"]})
        messages = entries[1:]
        self.assertEqual([m["method"] for m in messages],
                         ["initialize", "initialized", "account/rateLimits/read"])
        self.assertEqual(messages[0]["params"]["clientInfo"]["name"], "workspace_meta_review_round")
        self.assertEqual(messages[2]["params"],
                         {"excludeResetCreditDetails": True, "supportsLunaReserve": False})

    def test_error_reply_reports_only_its_code(self) -> None:
        self.env["FAKE_CODEX_MODE"] = "error"
        reading = self.read()
        self.assertIsNone(reading.result)
        self.assertEqual(reading.failure, "usage read failed (error code -32600)")

    def test_hung_read_is_stopped_with_its_whole_process_group(self) -> None:
        # The fake server ignores SIGTERM and has a child that ignores it too;
        # only a kill of the whole group stops both.
        self.env["FAKE_CODEX_MODE"] = "hang"
        started = time.monotonic()
        with mock.patch.object(ROUND, "STOP_GRACE", 0.2):
            reading = self.read(read_timeout=1)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(reading.failure, "no usage reply within 1 s")
        server, child = (int(pid) for pid in self.pidfile.read_text().split())
        self.assertTrue(gone(server))
        self.assertTrue(gone(child))

    def test_a_signal_during_the_reads_cleanup_still_stops_its_server(self) -> None:
        self.env["FAKE_CODEX_MODE"] = "hang"
        real_stop = ROUND.stop
        calls = []

        def cut_short(proc):
            calls.append(proc.pid)
            if len(calls) == 1:
                proc.stdin.close()
                raise ROUND.Stopped(signal.SIGTERM)
            real_stop(proc)

        with mock.patch.dict(os.environ, self.env), \
                mock.patch.object(ROUND, "stop", cut_short), \
                mock.patch.object(ROUND, "STOP_GRACE", 0.2):
            with self.assertRaises(ROUND.Stopped):
                ROUND.read_limits(str(self.codex), [], read_timeout=1)
        self.assertEqual(len(calls), 2)
        server, child = (int(pid) for pid in self.pidfile.read_text().split())
        self.assertTrue(gone(server))
        self.assertTrue(gone(child))

    def test_missing_codex_is_a_failure(self) -> None:
        reading = ROUND.read_limits(str(self.dir / "nowhere/codex"), [])
        self.assertEqual(reading.failure, "could not start codex app-server")


class RoundTests(FakeCodexCase):
    def setUp(self) -> None:
        super().setUp()
        self.home = self.dir / "home"
        self.home.mkdir()
        self.codex_home = self.dir / "codex-home"
        self.lock = self.home / ".cache/workspace-meta/codex-review.lock"

    def environ(self, **env) -> dict:
        return dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"),
                    CODEX_HOME=str(self.codex_home), PYTHONDONTWRITEBYTECODE="1",
                    **self.env, **env)

    def settings(self, values: dict) -> None:
        path = self.home / ".config/workspace-meta/codex-review-round.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(values))

    def run_round(self, replies=None, command=None, **env):
        if replies is not None:
            now = time.time()
            self.replies.write_text(json.dumps([r(now) if callable(r) else r for r in replies]))
        command = command or ["exec", "--disable", "hooks", "-"]
        done = subprocess.run([sys.executable, str(SCRIPT), "--", str(self.codex), *command],
                              input="the request", capture_output=True, text=True,
                              env=self.environ(**env), timeout=60)
        for secret in SECRETS:
            self.assertNotIn(secret, done.stderr)
        self.assertEqual(done.stdout.strip().splitlines()[-1:] if done.stdout.strip() else [],
                         ['{"type": "thread.started", "thread_id": "fake-thread"}']
                         if self.ran() else [])
        return done.returncode, done.stderr

    def ran(self) -> bool:
        return any(e.get("argv", [None])[0] == "exec" for e in self.entries())

    def test_go_runs_the_round_under_the_lock_and_reports_its_cost(self) -> None:
        code, err = self.run_round([
            lambda now: reply(resets=now),
            lambda now: reply(primary=window(29, 300, now + 3600),
                              secondary=window(23, 10080, now + 86400), resets=now)])
        self.assertEqual(code, 0)
        self.assertTrue(self.ran())
        self.assertIn({"stdin": "the request"}, self.entries())
        self.assertEqual([e["lock"] for e in self.entries() if "lock" in e], ["held"])
        self.assertIn(f"codex-review-round: go | 5-hour window 10% used, needs {FRESH_5H}% left", err)
        self.assertIn("| first run | codex 0.179.0", err)
        self.assertIn("account usage change during the round (other activity included): "
                      "5-hour window +19 points, now 29% used, "
                      "weekly window +3 points, now 23% used | command exit 0", err)

    def test_no_go_leaves_the_round_unstarted(self) -> None:
        code, err = self.run_round([lambda now: reply(primary=window(80, 300, now + 3600),
                                                      reached="workspace_owner_credits_depleted",
                                                      resets=now)])
        self.assertEqual(code, ROUND.NO_GO)
        self.assertFalse(self.ran())
        self.assertIn("codex-review-round: no-go", err)
        self.assertIn("limit reached", err)
        self.assertIn(f"5-hour window has 20% left, needs {FRESH_5H}%", err)
        self.assertIn("earliest re-check", err)
        self.assertIn("round not started", err)

    def test_failed_read_runs_the_round_unchecked(self) -> None:
        code, err = self.run_round(FAKE_CODEX_MODE="error", FAKE_CODEX_EXEC_EXIT="3")
        self.assertEqual(code, 3)
        self.assertTrue(self.ran())
        self.assertIn("codex-review-round: unchecked | usage read failed (error code -32600)"
                      " | round runs unchecked", err)
        self.assertIn("cost unknown (usage read failed (error code -32600)) | command exit 3", err)

    def test_resume_soon_after_the_previous_round_needs_less(self) -> None:
        session_record(self.codex_home, THREAD, age=5 * 60)
        code, err = self.run_round(
            [lambda now: reply(primary=window(70, 300, now + 3600), resets=now)],
            command=["exec", "resume", THREAD, "-c", 'sandbox_mode="read-only"', "-"])
        self.assertEqual(code, 0)
        self.assertIn(f"5-hour window 70% used, needs {WARM_5H}% left", err)
        self.assertIn("| resume 5 min after the previous round |", err)

    def test_a_round_that_ends_at_the_limit_is_flagged(self) -> None:
        code, err = self.run_round([
            lambda now: reply(resets=now),
            lambda now: reply(primary=window(100, 300, now + 3600), allowed=False,
                              reached="rate_limit_reached", resets=now)])
        self.assertEqual(code, 0)
        self.assertIn("5-hour window +90 points, now 100% used", err)
        self.assertIn("the account was at a usage limit by the round's end: check the round's"
                      " session record for usage_limit_exceeded before using its answer", err)

    def test_a_new_codex_version_is_flagged(self) -> None:
        _, err = self.run_round([lambda now: reply(resets=now)], FAKE_CODEX_VERSION="9.9.9")
        self.assertRegex(err, r"codex 9\.9\.9, unverified \(checked on \d+\.\d+\.\d+\)")

    def test_local_settings_apply_and_show(self) -> None:
        self.settings({"fresh_five_hour": 60})
        code, err = self.run_round([lambda now: reply(primary=window(45, 300, now + 3600),
                                                      resets=now)])
        self.assertEqual(code, ROUND.NO_GO)
        self.assertIn("needs 60% left", err)
        self.assertIn("settings file ~/.config/workspace-meta/codex-review-round.json: "
                      f"fresh_five_hour 60 (default {FRESH_5H})", err)

    def test_a_held_lock_means_no_go(self) -> None:
        self.settings({"lock_wait_minutes": 0})
        self.lock.parent.mkdir(parents=True)
        fd = os.open(self.lock, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            code, err = self.run_round([lambda now: reply(resets=now)])
        finally:
            os.close(fd)
        self.assertEqual(code, ROUND.NO_GO)
        self.assertFalse(self.ran())
        self.assertIn("another review round still held the host lock", err)
        self.assertIn("earliest re-check when that round ends", err)
        self.assertEqual(self.entries(), [])

    def test_a_lock_that_cannot_be_made_means_no_go(self) -> None:
        (self.home / ".cache").write_text("not a directory")
        code, err = self.run_round([lambda now: reply(resets=now)])
        self.assertEqual(code, ROUND.NO_GO)
        self.assertIn("no-go | cannot take the host lock", err)
        self.assertEqual(self.entries(), [])

    def test_a_signal_stops_the_round_and_then_frees_the_lock(self) -> None:
        self.replies.write_text(json.dumps([reply(resets=time.time())]))
        proc = subprocess.Popen(
            [sys.executable, str(SCRIPT), "--", str(self.codex), "exec", "-"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=self.environ(FAKE_CODEX_EXEC_SLEEP="60"))
        try:
            deadline = time.monotonic() + 30
            pids = []
            while not pids and time.monotonic() < deadline:
                pids = [e["exec_pid"] for e in self.entries() if "exec_pid" in e]
                time.sleep(0.05)
            self.assertTrue(pids, "the round never started")
            proc.send_signal(signal.SIGTERM)
            _, err = proc.communicate(timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        self.assertEqual(proc.returncode, 128 + signal.SIGTERM)
        self.assertIn("stopped by signal 15; any round started was stopped", err)
        self.assertTrue(gone(pids[0]))
        fd = os.open(self.lock, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)

    def test_usage_errors(self) -> None:
        for args in ([str(self.codex), "exec"], ["--"], ["--after", "x", "--", "true"]):
            done = subprocess.run([sys.executable, str(SCRIPT), *args],
                                  capture_output=True, text=True, timeout=30,
                                  env=self.environ())
            self.assertEqual(done.returncode, 2, args)
        done = subprocess.run([sys.executable, str(SCRIPT), "--help"],
                              capture_output=True, text=True, timeout=30, env=self.environ())
        self.assertEqual(done.returncode, 0)
        self.assertIn("~/.config/workspace-meta/codex-review-round.json", " ".join(done.stdout.split()))


if __name__ == "__main__":
    unittest.main()
