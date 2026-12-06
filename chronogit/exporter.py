"""Standalone single-file HTML snapshot exporter for ChronoGit."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .analyzer import analyze_repository

WEB_DIR = Path(__file__).resolve().parent / "web"


def _safe_json_for_html(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    # Prevent closing script tags inside commit subjects or paths from breaking HTML
    return raw.replace("</", "<\\/")


def render_standalone_html(model: dict[str, Any]) -> str:
    """Bundle `index.html`, `styles.css`, `app.js`, and analyzed data into one HTML file."""
    index_html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    styles_css = (WEB_DIR / "styles.css").read_text(encoding="utf-8")
    app_js = (WEB_DIR / "app.js").read_text(encoding="utf-8")

    bootstrap = (
        '<script id="chronogit-bootstrap" type="application/json">'
        f"{_safe_json_for_html(model)}"
        "</script>"
    )

    html = index_html.replace(
        '<link rel="stylesheet" href="/styles.css" />',
        f"<style>\n{styles_css}\n</style>",
    )
    html = html.replace(
        '<script src="/app.js"></script>',
        f"{bootstrap}\n<script>\n{app_js}\n</script>",
    )
    return html


def export_city_html(
    repo_path: str | Path,
    output_path: str | Path,
    max_commits: int = 800,
) -> Path:
    """Analyze `repo_path` and write a portable standalone HTML city visualization."""
    model = analyze_repository(repo_path, max_commits=max_commits)
    html = render_standalone_html(model)
    out = Path(output_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out
