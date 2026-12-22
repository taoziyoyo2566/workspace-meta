from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL_NAMES = tuple(
    sorted(
        template.name.removesuffix("-SKILL.md")
        for template in (ROOT / ".agents" / "host-templates").glob("*-SKILL.md")
    )
)
SKILL_MARKER = "<!-- workspace-meta managed skill: make sync replaces this file -->"
RULE_NAMES = tuple(
    sorted(
        template.name.removesuffix("-RULE.md")
        for template in (ROOT / ".agents" / "host-templates").glob("*-RULE.md")
    )
)
RULE_MARKER = "<!-- workspace-meta managed rule: make sync replaces this file -->"
# The bash on PATH; by its bare name Windows starts the one of WSL.
BASH = shutil.which("bash") or "bash"


class BootstrapLocalTests(unittest.TestCase):
    """Run scripts/bootstrap-local.sh in a copy at ~/workspace of a temp HOME."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        base = Path(self.temp_dir.name)
        self.home = base / "home"
        self.repo = self.home / "workspace"
        shutil.copytree(ROOT / "scripts", self.repo / "scripts")
        shutil.copytree(
            ROOT / ".agents" / "host-templates",
            self.repo / ".agents" / "host-templates",
        )
        shutil.copytree(ROOT / ".githooks", self.repo / ".githooks")
        shutil.copy(ROOT / "Makefile", self.repo / "Makefile")
        subprocess.run(
            ["git", "init", "-q", str(self.repo)],
            check=True,
            env=self.git_env(base),
        )
        self.codex_home = self.home / ".codex"

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    @staticmethod
    def git_env(home: Path) -> dict[str, str]:
        env = os.environ.copy()
        env.pop("GIT_CONFIG_GLOBAL", None)
        env["HOME"] = env["USERPROFILE"] = str(home)
        env["XDG_CONFIG_HOME"] = str(home / ".config")
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        # Many Git Bash users set this for Docker; the shell then converts no
        # path that it passes to Python or Git.
        env["MSYS_NO_PATHCONV"] = "1"
        return env

    def env(self, claude_config_dirs: str | None = None) -> dict[str, str]:
        # A session's own CLAUDE_CONFIG_DIR and CLAUDE_CONFIG_DIRS name real
        # config dirs; every run here sees only the temp HOME.
        env = self.git_env(self.home)
        env.pop("CLAUDE_CONFIG_DIR", None)
        env.pop("CLAUDE_CONFIG_DIRS", None)
        env["CODEX_HOME"] = str(self.codex_home)
        env["WORKSPACE_META_PYTHON"] = sys.executable
        if claude_config_dirs is not None:
            env["CLAUDE_CONFIG_DIRS"] = claude_config_dirs
        return env

    def run_bootstrap(self, claude_config_dirs: str | None = None):
        return subprocess.run(
            [BASH, str(self.repo / "scripts" / "bootstrap-local.sh")],
            cwd=self.repo,
            env=self.env(claude_config_dirs),
            capture_output=True,
            check=False,
            text=True,
        )

    def stub_python_away(self) -> None:
        (self.repo / "scripts" / "find_python.sh").write_text(
            "#!/usr/bin/env bash\nexit 1\n", encoding="utf-8"
        )

    def config_dir(self, name: str, *, state: bool = True) -> Path:
        directory = self.home / name
        directory.mkdir()
        if state:
            (directory / ".claude.json").write_text("{}", encoding="utf-8")
        return directory

    def snapshot(self) -> dict[str, tuple[bytes, int]]:
        return {
            str(path.relative_to(self.home)): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in sorted(self.home.rglob("*"))
            if path.is_file() and self.repo not in path.parents
        }

    def written(self) -> list[str]:
        """What a run left in the home beside the checkout."""
        return sorted(path.name for path in self.home.iterdir() if path != self.repo)

    def hooks_path(self) -> str:
        return subprocess.run(
            ["git", "-C", str(self.repo), "config", "--local", "--get", "core.hooksPath"],
            capture_output=True,
            check=False,
            env=self.git_env(self.home),
            text=True,
        ).stdout.strip()

    def assert_installed(self, directory: Path) -> None:
        templates = self.repo / ".agents" / "host-templates"
        for name in SKILL_NAMES:
            installed = directory / "skills" / name / "SKILL.md"
            template = templates / f"{name}-SKILL.md"
            self.assertEqual(installed.read_bytes(), template.read_bytes(), installed)
        for name in RULE_NAMES:
            installed = directory / "rules" / f"{name}.md"
            template = templates / f"{name}-RULE.md"
            self.assertEqual(installed.read_bytes(), template.read_bytes(), installed)

    def assert_outcome(self, completed, python: str) -> None:
        """A full install succeeds; one without Python says it is incomplete."""
        if python == "available":
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn("Bootstrap complete", completed.stdout)
            self.assertNotIn("Bootstrap incomplete", completed.stderr)
        else:
            self.assertEqual(completed.returncode, 1, completed.stderr)
            self.assertIn("ERROR: Bootstrap incomplete", completed.stderr)
            self.assertNotIn("Bootstrap complete", completed.stdout)

    def assert_untouched(self, directory: Path) -> None:
        self.assertEqual(
            [path.name for path in directory.iterdir()], [".claude.json"], directory
        )

    def test_discovery_picks_relocated_dirs_and_skips_backup_copies(self) -> None:
        self.assertTrue(SKILL_NAMES)
        self.assertEqual(RULE_NAMES, ("workspace-meta",))
        team = self.config_dir(".claude-work")
        backup = self.config_dir(".claude-work.bak-20261017")

        completed = self.run_bootstrap()

        self.assert_outcome(completed, "available")
        self.assertIn(
            "Claude config dirs (CLAUDE_CONFIG_DIRS):\n"
            "  ~/.claude\n"
            "  ~/.claude-work\n",
            completed.stdout,
        )
        self.assertIn(
            '  ~/.claude-work.bak-20261017: name has the part "bak"\n',
            completed.stdout,
        )
        for directory in (self.home / ".claude", team):
            self.assertTrue((directory / "settings.json").is_file())
            self.assert_installed(directory)
        self.assert_untouched(backup)
        self.assertTrue((self.codex_home / "AGENTS.md").is_file())
        self.assertTrue((self.codex_home / "config.toml").is_file())
        self.assertEqual(self.hooks_path(), ".githooks")

    def test_explicit_colon_list_installs_settings_and_every_skill_per_dir(
        self,
    ) -> None:
        # An explicit list replaces discovery, keeps spaces in a name, and
        # expands a leading ~/.
        team = self.config_dir(".claude-work")
        spaced = self.home / ".claude-a b"

        completed = self.run_bootstrap(os.pathsep.join((str(spaced), "~/.claude-x", "")))

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn(
            "Claude config dirs (CLAUDE_CONFIG_DIRS):\n"
            "  ~/.claude-a b\n"
            "  ~/.claude-x\n\n",
            completed.stdout,
        )
        for directory in (spaced, self.home / ".claude-x"):
            self.assertTrue((directory / "settings.json").is_file())
            self.assert_installed(directory)
        self.assertFalse((self.home / ".claude").exists())
        self.assert_untouched(team)
        self.assertFalse((self.repo / "~").exists())

    def test_fallback_installs_every_skill_per_dir_and_leaves_settings_alone(
        self,
    ) -> None:
        self.stub_python_away()
        first = self.config_dir(".claude")
        (first / "settings.json").write_text('{"model": "host"}\n', encoding="utf-8")
        spaced = self.home / ".claude-a b"

        completed = self.run_bootstrap(os.pathsep.join((str(first), "", str(spaced))))

        self.assert_outcome(completed, "missing")
        self.assertIn("skipped safe agent configuration synchronization", completed.stderr)
        self.assertNotIn("discovery needs Python", completed.stderr)
        for directory in (first, spaced):
            self.assert_installed(directory)
        self.assertEqual(
            (first / "settings.json").read_text(encoding="utf-8"), '{"model": "host"}\n'
        )
        self.assertFalse((spaced / "settings.json").exists())
        self.assertFalse(self.codex_home.exists())

    def test_fallback_without_a_list_uses_the_default_config_dir(self) -> None:
        self.stub_python_away()
        team = self.config_dir(".claude-work")

        completed = self.run_bootstrap("  ")

        self.assert_outcome(completed, "missing")
        self.assertIn("discovery needs Python", completed.stderr)
        self.assert_installed(self.home / ".claude")
        self.assertFalse((self.home / ".claude" / "settings.json").exists())
        self.assert_untouched(team)

    def test_fallback_expands_a_leading_tilde(self) -> None:
        self.stub_python_away()

        completed = self.run_bootstrap(os.pathsep.join(("~", "~/.claude-x")))

        self.assert_outcome(completed, "missing")
        self.assert_installed(self.home)
        self.assert_installed(self.home / ".claude-x")
        self.assertFalse((self.repo / "~").exists())

    def test_a_guard_that_cannot_run_makes_the_install_incomplete(self) -> None:
        hook = self.repo / ".githooks" / "pre-commit"
        for state in ("not executable", "missing"):
            if state == "not executable" and os.name == "nt":
                continue  # Windows has no such permission.
            with self.subTest(state=state):
                if state == "missing":
                    hook.unlink()
                else:
                    hook.chmod(0o644)

                completed = self.run_bootstrap()

                self.assertEqual(completed.returncode, 1, completed.stderr)
                self.assertIn("ERROR: Bootstrap incomplete", completed.stderr)
                self.assertIn("/workspace/.githooks/pre-commit", completed.stderr)
                self.assertNotIn("Python", completed.stderr)
                self.assertNotIn("Bootstrap complete", completed.stdout)
                # Everything else is still installed.
                self.assertTrue((self.home / ".claude" / "settings.json").is_file())
                self.assertTrue((self.codex_home / "config.toml").is_file())

    def test_a_checkout_outside_the_home_workspace_is_incomplete(self) -> None:
        # The installed hook looks only at ~/workspace, so elsewhere it would
        # report at every session start that its script is unavailable.
        elsewhere = self.home / "src" / "workspace-meta"
        shutil.copytree(self.repo, elsewhere)
        shutil.rmtree(self.repo)
        self.repo = elsewhere

        completed = self.run_bootstrap()

        self.assertEqual(completed.returncode, 1, completed.stderr)
        report = completed.stderr.partition("ERROR: Bootstrap incomplete")[2]
        self.assertIn("workspace-meta. Clone or move it there.", report)
        self.assertNotIn("Bootstrap complete", completed.stdout)

    def test_an_incomplete_install_names_every_reason(self) -> None:
        self.stub_python_away()
        (self.repo / ".githooks" / "pre-commit").unlink()

        completed = self.run_bootstrap()

        self.assertEqual(completed.returncode, 1, completed.stderr)
        report = completed.stderr.partition("ERROR: Bootstrap incomplete")[2]
        self.assertIn("pre-commit", report)
        self.assertIn("Python 3.11+", report)

    def test_make_targets_name_a_missing_python_instead_of_a_traceback(self) -> None:
        old_python = self.home / "old-python"
        old_python.write_text("#!/bin/sh\necho Traceback >&2\nexit 1\n", encoding="utf-8")
        old_python.chmod(0o755)
        for target in ("sync", "agent-sync-check", "test", "rule-eval"):
            with self.subTest(target=target):
                completed = subprocess.run(
                    ["make", target, f"PYTHON={old_python}", f"OUT={self.home}/out"],
                    cwd=self.repo,
                    env=self.env(),
                    capture_output=True,
                    check=False,
                    text=True,
                )

                self.assertNotEqual(completed.returncode, 0)
                self.assertIn("needs Python 3.11+", completed.stderr)
                self.assertIn(str(old_python), completed.stderr)
                self.assertNotIn("Traceback", completed.stderr)
                self.assertEqual(self.written(), ["old-python"])

    def test_relative_or_space_separated_dirs_are_refused_before_any_write(
        self,
    ) -> None:
        for python in ("available", "missing"):
            if python == "missing":
                self.stub_python_away()
            for value, message in (
                ("relative/.claude", "must be an absolute path or start with ~/"),
                (
                    os.pathsep.join((f"{self.home}/.claude", "work")),
                    "must be an absolute path or start with ~/",
                ),
                ("~other/.claude", "must be an absolute path or start with ~/"),
                ("~/.claude ~/.claude-work", "looks like several paths"),
                (f"{self.home}/.claude {self.home}/.claude-x", "looks like several paths"),
            ):
                with self.subTest(python=python, value=value):
                    completed = self.run_bootstrap(value)

                    self.assertEqual(completed.returncode, 2)
                    self.assertIn(message, completed.stderr)
                    self.assertEqual(self.written(), [])
                    self.assertEqual(self.hooks_path(), "")
                    for stray in ("relative", "work", "~other"):
                        self.assertFalse((self.repo / stray).exists())

    def test_skill_names_are_validated_like_the_engine_before_any_write(self) -> None:
        self.stub_python_away()
        (self.repo / ".agents" / "host-templates" / "Bad_Name-SKILL.md").write_text(
            "# bad\n", encoding="utf-8"
        )

        completed = self.run_bootstrap()

        self.assertEqual(completed.returncode, 2)
        self.assertIn("lowercase hyphenated name", completed.stderr)
        self.assertEqual(self.written(), [])
        self.assertEqual(self.hooks_path(), "")

    def test_skill_templates_need_the_ownership_marker_before_any_write(
        self,
    ) -> None:
        (self.repo / ".agents" / "host-templates" / "unmarked-SKILL.md").write_text(
            "---\nname: unmarked\n---\n# unmarked\n", encoding="utf-8"
        )
        for python in ("available", "missing"):
            with self.subTest(python=python):
                if python == "missing":
                    self.stub_python_away()

                completed = self.run_bootstrap()

                self.assertEqual(completed.returncode, 2)
                self.assertIn("ownership marker", completed.stderr)
                self.assertEqual(self.written(), [])
                self.assertEqual(self.hooks_path(), "")

    def test_foreign_skill_is_kept_and_legacy_env_sync_converges(self) -> None:
        # A same-named skill without the marker is the operator's own; only
        # an unmarked env-sync is a workspace-meta install from before it.
        for name in ("env-sync", "interview", "project-bootstrap"):
            self.assertIn(name, SKILL_NAMES)
        templates = self.repo / ".agents" / "host-templates"
        env_sync = (templates / "env-sync-SKILL.md").read_text(encoding="utf-8")
        seeded = {
            "interview": "---\nname: interview\ndescription: mine\n---\n\n# mine\n",
            "env-sync": env_sync.replace(SKILL_MARKER + "\n", "", 1),
            "project-bootstrap": (templates / "project-bootstrap-SKILL.md").read_text(
                encoding="utf-8"
            )
            + "\nA line from an older template.\n",
        }
        self.assertNotIn(SKILL_MARKER, seeded["env-sync"])
        for python in ("available", "missing"):
            with self.subTest(python=python):
                if python == "missing":
                    self.stub_python_away()
                directory = self.home / f".claude-{python}"
                for name, text in seeded.items():
                    path = directory / "skills" / name / "SKILL.md"
                    path.parent.mkdir(parents=True)
                    path.write_text(text, encoding="utf-8")
                foreign = directory / "skills" / "interview" / "SKILL.md"

                completed = self.run_bootstrap(str(directory))

                self.assert_outcome(completed, python)
                self.assertEqual(
                    foreign.read_text(encoding="utf-8"), seeded["interview"]
                )
                for name in ("env-sync", "project-bootstrap"):
                    self.assertEqual(
                        (directory / "skills" / name / "SKILL.md").read_bytes(),
                        (templates / f"{name}-SKILL.md").read_bytes(),
                    )
                if python == "available":
                    kept = re.compile(
                        rf"(?m)^skill interview \[~/\.claude-{python}\]:\s+"
                        r"kept: skill owned outside workspace-meta$"
                    )
                else:
                    kept = re.compile(
                        r"kept interview skill owned outside workspace-meta: /.*"
                        rf"/\.claude-{python}/skills/interview/SKILL\.md"
                    )
                self.assertRegex(completed.stdout, kept)
                before = self.snapshot()

                second = self.run_bootstrap(str(directory))

                self.assert_outcome(second, python)
                self.assertEqual(self.snapshot(), before)
                self.assertRegex(second.stdout, kept)

    def test_foreign_rule_is_kept_on_both_paths(self) -> None:
        # A same-named rule without the marker is the operator's own.
        for python in ("available", "missing"):
            with self.subTest(python=python):
                if python == "missing":
                    self.stub_python_away()
                directory = self.home / f".claude-{python}"
                foreign = directory / "rules" / "workspace-meta.md"
                foreign.parent.mkdir(parents=True)
                foreign.write_text("# my own rule\n", encoding="utf-8")

                completed = self.run_bootstrap(str(directory))

                self.assert_outcome(completed, python)
                self.assertEqual(foreign.read_text(encoding="utf-8"), "# my own rule\n")
                if python == "available":
                    kept = re.compile(
                        rf"(?m)^rule workspace-meta \[~/\.claude-{python}\]:\s+"
                        r"kept: rule owned outside workspace-meta$"
                    )
                else:
                    kept = re.compile(
                        r"kept workspace-meta rule owned outside workspace-meta: /.*"
                        rf"/\.claude-{python}/rules/workspace-meta\.md"
                    )
                self.assertRegex(completed.stdout, kept)

    def test_fallback_converges_a_marked_rule_that_differs(self) -> None:
        # A marked rule is workspace-meta's: the fallback replaces an older
        # template's copy and, like the engine, reads a CRLF file or one
        # without a final newline as marked.
        self.stub_python_away()
        template = self.repo / ".agents" / "host-templates" / "workspace-meta-RULE.md"
        current = template.read_text(encoding="utf-8")
        for name, text in (
            ("stale", current + "@~/workspace/.agents/rules/planning.md\n"),
            ("crlf", current.replace("\n", "\r\n")),
            ("no-final-newline", RULE_MARKER),
        ):
            with self.subTest(name=name):
                installed = self.home / f".claude-{name}" / "rules" / "workspace-meta.md"
                installed.parent.mkdir(parents=True)
                installed.write_bytes(text.encode())

                completed = self.run_bootstrap(str(installed.parent.parent))

                self.assert_outcome(completed, "missing")
                self.assertEqual(installed.read_bytes(), template.read_bytes())

    def test_rule_templates_are_validated_like_the_engine_before_any_write(
        self,
    ) -> None:
        templates = self.repo / ".agents" / "host-templates"
        for python in ("available", "missing"):
            if python == "missing":
                self.stub_python_away()
            for name, text, message in (
                ("Bad_Name-RULE.md", f"{RULE_MARKER}\n# bad\n", "lowercase hyphenated name"),
                ("unmarked-RULE.md", "# unmarked\n", "ownership marker"),
                ("skill-marked-RULE.md", f"{SKILL_MARKER}\n# wrong marker\n", "ownership marker"),
            ):
                with self.subTest(template=name, python=python):
                    bad = templates / name
                    bad.write_text(text, encoding="utf-8")
                    try:
                        completed = self.run_bootstrap()
                    finally:
                        bad.unlink()

                    self.assertEqual(completed.returncode, 2)
                    self.assertIn("rule template", completed.stderr)
                    self.assertIn(message, completed.stderr)
                    self.assertEqual(self.written(), [])
                    self.assertEqual(self.hooks_path(), "")

    def test_second_run_is_idempotent(self) -> None:
        self.config_dir(".claude-work")
        for python in ("available", "missing"):
            with self.subTest(python=python):
                if python == "missing":
                    self.stub_python_away()
                first = self.run_bootstrap()
                self.assert_outcome(first, python)
                before = self.snapshot()

                second = self.run_bootstrap()

                self.assert_outcome(second, python)
                self.assertEqual(self.snapshot(), before)
                if python == "available":
                    self.assertIn("Sync complete: 0 updated,", second.stdout)
                else:
                    self.assertNotIn("installed", second.stdout)
                    self.assertIn("skill already current", second.stdout)
                    self.assertIn("rule already current", second.stdout)


if __name__ == "__main__":
    unittest.main()
