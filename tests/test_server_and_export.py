"""Integration tests for ChronoGit HTTP API and standalone HTML exporter."""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import urlopen

from chronogit.exporter import export_city_html
from chronogit.server import create_server


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


class ServerAndExportTests(unittest.TestCase):
    def test_server_endpoints_and_html_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "web-test-repo"
            repo.mkdir()
            _git(repo, "init")
            _git(repo, "config", "user.name", "Tester")
            _git(repo, "config", "user.email", "tester@example.com")
            (repo / "main.py").write_text("print('</script> safe')\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "initial </script> commit")

            export_file = Path(tmp) / "snapshot.html"
            out = export_city_html(repo, export_file)
            html = out.read_text(encoding="utf-8")
            self.assertIn('id="chronogit-bootstrap"', html)
            self.assertIn("initial <\\/script> commit", html)
            self.assertIn("CHRONOGIT", html)

            server = create_server(repo, host="127.0.0.1", port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urlopen(f"http://127.0.0.1:{port}/api/health") as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(json.loads(resp.read())["status"], "ok")

                with urlopen(f"http://127.0.0.1:{port}/api/analyze") as resp:
                    self.assertEqual(resp.status, 200)
                    payload = json.loads(resp.read())
                    self.assertEqual(payload["repo"]["name"], "web-test-repo")
                    self.assertEqual(payload["summary"]["total_commits"], 1)

                with urlopen(f"http://127.0.0.1:{port}/api/export") as resp:
                    self.assertEqual(resp.status, 200)
                    exported = resp.read().decode("utf-8")
                    self.assertIn('id="chronogit-bootstrap"', exported)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
