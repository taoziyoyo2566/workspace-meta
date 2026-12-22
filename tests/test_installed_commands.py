"""Run the installed hook and status-line commands in every shell the agents use."""

from __future__ import annotations

import datetime
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "sync_codex_config", ROOT / "scripts" / "sync_codex_config.py"
)
assert SPEC and SPEC.loader
SYNC = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SYNC)

SCRIPT_NAMES = ("workspace_status.py", "claude_status_line.py")
# The shells that a machine may lack; Windows always has cmd, and Git its bash.
SHELLS = (
    ("powershell", "pwsh")
    if os.name == "nt"
    else ("sh", "bash", "zsh", "fish", "pwsh")
)
# Stands in for both scripts and reports how it was run.
STAND_IN = """\
import json, sys
print(json.dumps({"argv": sys.argv[1:], "stdin": sys.stdin.read(), "name": __name__}))
"""


def shell_invocations(name: str, command: str) -> dict[str, list[str] | str]:
    """How the agent of a command hands it to each shell it may find here."""
    if os.name != "nt":
        return {shell: [shell, "-c", command] for shell in SHELLS if shutil.which(shell)}
    invocations: dict[str, list[str] | str] = {
        shell: [shell, "-NoProfile", "-Command", command]
        for shell in SHELLS
        if shutil.which(shell)
    }
    if name == "codex":
        # Without PowerShell, Codex starts cmd with exactly this line.
        invocations["cmd"] = f'cmd.exe /C "{command}"'
    else:
        # Claude Code prefers Git Bash.
        exec_path = subprocess.run(
            ["git", "--exec-path"], capture_output=True, check=True, text=True
        ).stdout.strip()
        git_bash = os.path.normpath(os.path.join(exec_path, "../../../bin/bash.exe"))
        invocations["Git Bash"] = [git_bash, "-c", command]
    return invocations


class InstalledCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.base = Path(self.temp_dir.name).resolve()
        self.home = self.base / "home"
        self.workspace = self.home / "workspace"
        (self.workspace / "scripts").mkdir(parents=True)
        # The session's project: an agent starts the command in it.
        self.project = self.home / "project"
        self.project.mkdir()

    def installed_commands(self) -> dict[str, str]:
        """Install the commands for ~/workspace/scripts and read them back."""
        status, status_line = (self.workspace / "scripts" / n for n in SCRIPT_NAMES)
        config = self.home / ".codex" / "config.toml"
        settings = self.home / ".claude" / "settings.json"
        template = ROOT / ".agents" / "host-templates" / "codex-hooks.toml"
        SYNC.sync_hooks(template, config, status, sys.executable)
        SYNC.sync_claude_settings(settings, status, sys.executable, status_line)
        codex = tomllib.loads(config.read_text(encoding="utf-8"))
        claude = json.loads(settings.read_text(encoding="utf-8"))
        return {
            "codex": codex["hooks"]["SessionStart"][0]["hooks"][0]["command"],
            "claude": claude["hooks"]["SessionStart"][0]["hooks"][0]["command"],
            "status line": claude["statusLine"]["command"],
        }

    def install_stand_ins(self) -> dict[str, str]:
        for name in SCRIPT_NAMES:
            script = self.workspace / "scripts" / name
            script.write_text(STAND_IN, encoding="utf-8")
        return self.installed_commands()

    def run_in(self, invocation: list[str] | str, payload: object):
        return subprocess.run(
            invocation,
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            check=False,
            cwd=self.project,
            encoding="utf-8",
            env={
                **os.environ,
                "HOME": str(self.home),
                "USERPROFILE": str(self.home),
                "NO_COLOR": "1",
            },
        )

    def git(self, directory: Path, *arguments: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C"]
            + [str(directory), *arguments],
            check=True,
            capture_output=True,
        )

    def test_a_shell_missing_here_shows_as_skipped(self) -> None:
        # The other tests leave it out, which must not read as passed.
        for shell in SHELLS:
            with self.subTest(shell=shell):
                if not shutil.which(shell):
                    self.skipTest(f"{shell} is not installed, so it is not tested")

    def test_every_shell_runs_the_pinned_script_with_its_input(self) -> None:
        payload = {"cwd": "/caf\u00e9/\u5de5\u4f5c"}
        for name, command in self.install_stand_ins().items():
            for shell, invocation in shell_invocations(name, command).items():
                with self.subTest(command=name, shell=shell):
                    completed = self.run_in(invocation, payload)

                    self.assertEqual(completed.returncode, 0, completed.stderr)
                    report = json.loads(completed.stdout)
                    self.assertEqual(json.loads(report["stdin"]), payload)
                    self.assertEqual(report["name"], "__main__")
                    self.assertEqual(
                        report["argv"],
                        [] if name == "status line" else ["--agent", name],
                    )

    def test_every_shell_refuses_a_changed_or_missing_script(self) -> None:
        commands = self.install_stand_ins()
        for state in ("changed", "missing"):
            for name in SCRIPT_NAMES:
                script = self.workspace / "scripts" / name
                if state == "changed":
                    script.write_text(STAND_IN + "# changed\n", encoding="utf-8")
                else:
                    script.unlink()
            for name, command in commands.items():
                for shell, invocation in shell_invocations(name, command).items():
                    with self.subTest(command=name, state=state, shell=shell):
                        completed = self.run_in(invocation, {})

                        self.assertEqual(completed.returncode, 0, completed.stderr)
                        self.assertNotIn("argv", completed.stdout)
                        message = completed.stdout
                        if name != "status line":
                            message = json.loads(message)["systemMessage"]
                        self.assertIn("changed or is unavailable", message)
                        self.assertIn("make -C ~/workspace sync", message)

    def test_a_module_in_the_project_is_never_imported(self) -> None:
        # The project may come from someone else, so its files must not run.
        trace = self.home / "imported"
        for module in ("hashlib", "json", "os", "sys"):
            (self.project / f"{module}.py").write_text(
                f"open({str(trace)!r}, 'a').write({module!r})\n", encoding="utf-8"
            )
        for name, command in self.install_stand_ins().items():
            for shell, invocation in shell_invocations(name, command).items():
                with self.subTest(command=name, shell=shell):
                    trace.unlink(missing_ok=True)

                    completed = self.run_in(invocation, {})

                    self.assertEqual(completed.returncode, 0, completed.stderr)
                    self.assertIn("argv", completed.stdout)
                    self.assertFalse(trace.exists(), "the project's module ran")

    def test_every_shell_runs_the_real_scripts(self) -> None:
        scripts = self.workspace / "scripts"
        for name in (*SCRIPT_NAMES, "env_probe.sh"):
            shutil.copy(ROOT / "scripts" / name, scripts / name)
        registry = self.workspace / ".agents" / "env"
        registry.mkdir(parents=True)
        now = datetime.datetime.now(datetime.timezone.utc)
        (registry / f"{platform.node().split('.')[0]}.yml").write_text(
            f"probed_at: {now:%Y-%m-%dT%H:%M:%SZ}\n", encoding="utf-8"
        )
        origin = self.base / "origin.git"
        self.git(self.base, "init", "-q", "--bare", "-b", "main", str(origin))
        self.git(self.workspace, "init", "-q", "-b", "main")
        self.git(self.workspace, "add", "-A")
        self.git(self.workspace, "commit", "-q", "-m", "test")
        self.git(self.workspace, "remote", "add", "origin", str(origin))
        self.git(self.workspace, "push", "-q", "origin", "main")
        self.git(self.project, "init", "-q", "-b", "topic")
        if os.name == "nt":
            # Windows looks for git.exe in the current directory before PATH.
            # This one knows no branch, so running it would lose ":topic".
            whoami = shutil.which("whoami.exe", path=r"C:\Windows\System32")
            shutil.copy(str(whoami), self.project / "git.exe")
        payload = {
            "cwd": str(self.project),
            "workspace": {"current_dir": str(self.project)},
            "model": {"display_name": "Opus"},
            "context_window": {"used_percentage": 25},
        }
        for name, command in self.installed_commands().items():
            for shell, invocation in shell_invocations(name, command).items():
                with self.subTest(command=name, shell=shell):
                    completed = self.run_in(invocation, payload)
                    if name == "status line" and ":topic" not in completed.stdout:
                        # The script gives git half a second, which a busy
                        # machine can exceed once.
                        completed = self.run_in(invocation, payload)

                    self.assertEqual(completed.returncode, 0, completed.stderr)
                    self.assertEqual(completed.stderr, "")
                    if name == "status line":
                        self.assertEqual(
                            completed.stdout, f"~{os.sep}project:topic  Opus  ctx:25%"
                        )
                    else:
                        # Healthy is silent; only a full disk may still speak.
                        output = json.loads(completed.stdout or "{}")
                        messages = output.get("systemMessage", "")
                        for finding in ("repository", "remote", "registry", "governance"):
                            self.assertNotIn(finding, messages)


class InterpreterWordTests(unittest.TestCase):
    """The interpreter path is written as one word for the shells of its agent."""

    def test_posix_paths_are_quoted_only_when_needed(self) -> None:
        for path, word in (
            ("/usr/bin/python3", "/usr/bin/python3"),
            ("/opt/Python Builds/python3", "'/opt/Python Builds/python3'"),
        ):
            with self.subTest(path=path):
                for agent in ("claude", "codex"):
                    self.assertEqual(
                        SYNC.interpreter_word(path, agent, windows=False), word
                    )

    def test_windows_paths_take_the_separator_of_their_agent(self) -> None:
        # Git Bash drops a backslash, cmd takes "/" for an option, and
        # PowerShell prints a quoted path instead of running it.
        for path, claude, codex in (
            (
                "C:/Python313/python.exe",
                "C:/Python313/python.exe",
                r"C:\Python313\python.exe",
            ),
            (
                "C:\\Users\\\u5f20\u4e09\\python.exe",
                "C:/Users/\u5f20\u4e09/python.exe",
                "C:\\Users\\\u5f20\u4e09\\python.exe",
            ),
            ("python3", "python3", "python3"),
        ):
            for agent, word in (("claude", claude), ("codex", codex)):
                with self.subTest(path=path, agent=agent):
                    self.assertEqual(
                        SYNC.interpreter_word(path, agent, windows=True), word
                    )

    def test_a_windows_path_with_spaces_uses_its_short_name(self) -> None:
        with mock.patch.object(
            SYNC, "windows_short_path", return_value=r"C:\PROGRA~1\Python313\python.exe"
        ) as short_path:
            word = SYNC.interpreter_word(
                "C:/Program Files/Python313/python.exe", "claude", windows=True
            )

        short_path.assert_called_once_with(r"C:\Program Files\Python313\python.exe")
        self.assertEqual(word, "C:/PROGRA~1/Python313/python.exe")

    def test_a_windows_path_without_a_usable_short_name_is_refused(self) -> None:
        for path in ("C:/Program Files/python.exe", r"\\server\share\python.exe"):
            with (
                self.subTest(path=path),
                mock.patch.object(SYNC, "windows_short_path", side_effect=lambda p: p),
                self.assertRaisesRegex(SYNC.SyncError, "WORKSPACE_META_PYTHON"),
            ):
                SYNC.interpreter_word(path, "claude", windows=True)


if __name__ == "__main__":
    unittest.main()
