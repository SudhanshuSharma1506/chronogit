"""Tests for Git log parsing, rename normalization, and repository discovery."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from chronogit.git_parser import GitRepositoryError, discover_nearby_repos, normalize_git_rename, parse_git_log


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


class GitParserTests(unittest.TestCase):
    def test_normalize_git_rename_variants(self) -> None:
        self.assertEqual(normalize_git_rename("old.py => new.py"), ("new.py", "old.py"))
        self.assertEqual(
            normalize_git_rename("src/{legacy => core}/engine.py"),
            ("src/core/engine.py", "src/legacy/engine.py"),
        )
        self.assertEqual(
            normalize_git_rename("{ => utils}/helpers.py"),
            ("utils/helpers.py", "helpers.py"),
        )
        self.assertEqual(normalize_git_rename("plain/file.py"), ("plain/file.py", None))

    def test_parse_chronological_history_with_renames_and_pipes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "sample-repo"
            repo.mkdir()
            _git(repo, "init")
            _git(repo, "config", "user.name", "Alice Dev")
            _git(repo, "config", "user.email", "alice@example.com")

            (repo / "src").mkdir()
            (repo / "src" / "app.py").write_text("print('hi')\nprint('two')\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "feat: init | with pipe character")

            _git(repo, "mv", "src/app.py", "src/main.py")
            (repo / "src" / "main.py").write_text("print('hi')\nprint('two')\nprint('three')\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "refactor: rename app to main")

            meta, commits = parse_git_log(repo)
            self.assertEqual(meta["name"], "sample-repo")
            self.assertEqual(len(commits), 2)
            self.assertEqual(commits[0].subject, "feat: init | with pipe character")
            self.assertEqual(commits[0].changes[0].added, 2)
            self.assertEqual(commits[1].changes[0].path, "src/main.py")
            self.assertEqual(commits[1].changes[0].renamed_from, "src/app.py")

            discovered = discover_nearby_repos(repo)
            self.assertTrue(any(item["name"] == "sample-repo" for item in discovered))

    def test_invalid_repo_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(GitRepositoryError):
                parse_git_log(Path(tmp) / "missing-repo")
            with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(Path(tmp).parent)}):
                with self.assertRaises(GitRepositoryError):
                    parse_git_log(tmp)


if __name__ == "__main__":
    unittest.main()
