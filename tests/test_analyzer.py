"""Tests for repository analysis, hotspots, couplings, and bus factor metrics."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from chronogit.analyzer import analyze_repository


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


class AnalyzerTests(unittest.TestCase):
    def test_analyze_tracks_evolution_couplings_and_deletions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "evo-repo"
            repo.mkdir()
            _git(repo, "init")
            _git(repo, "config", "user.name", "Alice")
            _git(repo, "config", "user.email", "alice@example.com")

            (repo / "api.py").write_text("def a():\n    return 1\n", encoding="utf-8")
            (repo / "service.py").write_text("def s():\n    return 2\n", encoding="utf-8")
            (repo / "temp.txt").write_text("scratch\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init modules")

            # Commit 2: second contributor edits api.py and service.py together
            _git(repo, "config", "user.name", "Bob")
            _git(repo, "config", "user.email", "bob@example.com")
            (repo / "api.py").write_text("def a():\n    return 10\n", encoding="utf-8")
            (repo / "service.py").write_text("def s():\n    return 20\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "update api and service")

            # Commit 3: couple them again and delete temp.txt
            (repo / "api.py").write_text("def a():\n    return 11\n", encoding="utf-8")
            (repo / "service.py").write_text("def s():\n    return 21\n", encoding="utf-8")
            (repo / "temp.txt").unlink()
            (repo / "tests").mkdir()
            (repo / "tests" / "test_api.py").write_text("assert True\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "add test and remove temp")

            model = analyze_repository(repo)
            summary = model["summary"]
            self.assertEqual(summary["total_commits"], 3)
            self.assertEqual(summary["contributors_count"], 2)
            self.assertEqual(summary["active_files"], 3)
            self.assertEqual(summary["test_files"], 1)
            self.assertEqual(summary["bus_factor"], 1)

            buildings_by_path = {b["path"]: b for b in model["buildings"]}
            self.assertFalse(buildings_by_path["temp.txt"]["alive_at_head"])
            self.assertTrue(buildings_by_path["api.py"]["alive_at_head"])
            self.assertTrue(
                any(
                    {c["source_path"], c["target_path"]} == {"api.py", "service.py"} and c["count"] >= 2
                    for c in model["couplings"]
                )
            )


if __name__ == "__main__":
    unittest.main()
