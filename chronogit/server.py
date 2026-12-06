"""Zero-dependency threaded HTTP server for ChronoGit's studio UI and API."""

from __future__ import annotations

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .analyzer import analyze_repository
from .exporter import WEB_DIR, render_standalone_html
from .git_parser import GitRepositoryError, discover_nearby_repos


class ChronoGitHandler(BaseHTTPRequestHandler):
    """HTTP request handler serving static UI assets and repository analysis endpoints."""

    server_version = "ChronoGit/1.0"

    @property
    def default_repo(self) -> Path:
        return self.server.default_repo  # type: ignore[attr-defined]

    @property
    def default_max_commits(self) -> int:
        return self.server.default_max_commits  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Keep CLI console output clean unless debugging
        return

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path

        if route == "/":
            self._serve_web_file("index.html", "text/html; charset=utf-8")
        elif route == "/styles.css":
            self._serve_web_file("styles.css", "text/css; charset=utf-8")
        elif route == "/app.js":
            self._serve_web_file("app.js", "application/javascript; charset=utf-8")
        elif route == "/api/health":
            self._send_json(HTTPStatus.OK, {"status": "ok", "version": "1.0.0"})
        elif route == "/api/analyze":
            self._handle_analyze(parse_qs(parsed.query))
        elif route == "/api/export":
            self._handle_export(parse_qs(parsed.query))
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {route}"})

    def _serve_web_file(self, filename: str, content_type: str) -> None:
        target = (WEB_DIR / filename).resolve()
        if not target.is_file() or target.parent != WEB_DIR.resolve():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Asset not found"})
            return
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _resolve_query_args(self, params: dict[str, list[str]]) -> tuple[Path, int]:
        raw_path = params.get("path", [str(self.default_repo)])[0].strip()
        repo_path = Path(raw_path) if raw_path else self.default_repo
        raw_max = params.get("max_commits", [str(self.default_max_commits)])[0]
        try:
            max_commits = max(1, min(5000, int(raw_max)))
        except ValueError:
            max_commits = self.default_max_commits
        return repo_path, max_commits

    def _handle_analyze(self, params: dict[str, list[str]]) -> None:
        repo_path, max_commits = self._resolve_query_args(params)
        try:
            model = analyze_repository(repo_path, max_commits=max_commits)
            model["nearby_repos"] = discover_nearby_repos(repo_path)
            self._send_json(HTTPStatus.OK, model)
        except GitRepositoryError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:  # pragma: no cover - defensive fallback
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Analysis error: {exc}"})

    def _handle_export(self, params: dict[str, list[str]]) -> None:
        repo_path, max_commits = self._resolve_query_args(params)
        try:
            model = analyze_repository(repo_path, max_commits=max_commits)
            html = render_standalone_html(model).encode("utf-8")
            safe_name = "".join(c if c.isalnum() or c in "-_" else "-" for c in model["repo"]["name"])
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{safe_name}-chronogit.html"')
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
        except GitRepositoryError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def create_server(
    repo_path: str | Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    max_commits: int = 800,
) -> ThreadingHTTPServer:
    """Create and configure a `ThreadingHTTPServer` bound to `(host, port)`."""
    server = ThreadingHTTPServer((host, port), ChronoGitHandler)
    server.default_repo = Path(repo_path).expanduser().resolve()  # type: ignore[attr-defined]
    server.default_max_commits = max_commits  # type: ignore[attr-defined]
    return server
