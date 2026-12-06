"""Command-line interface for ChronoGit."""

from __future__ import annotations

import argparse
import json
import sys
import threading
import webbrowser
from pathlib import Path

from . import __version__
from .analyzer import analyze_repository
from .exporter import export_city_html
from .git_parser import GitRepositoryError, validate_repo
from .server import create_server


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chronogit",
        description="ChronoGit — Turn any Git repository into an interactive 2.5D living city.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    subparsers = parser.add_subparsers(dest="command")

    # serve
    serve_p = subparsers.add_parser("serve", help="Launch the interactive 2.5D ChronoGit web studio")
    serve_p.add_argument("path", nargs="?", default=".", help="Path to a Git repository (default: .)")
    serve_p.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    serve_p.add_argument("--port", type=int, default=8765, help="Port number (default: 8765; 0 = auto)")
    serve_p.add_argument("--max-commits", type=int, default=800, help="Max commits to analyze (default: 800)")
    serve_p.add_argument("--no-open", action="store_true", help="Do not automatically open the browser")

    # analyze
    analyze_p = subparsers.add_parser("analyze", help="Print repository city metrics & hotspots")
    analyze_p.add_argument("path", nargs="?", default=".", help="Path to a Git repository (default: .)")
    analyze_p.add_argument("--max-commits", type=int, default=800, help="Max commits to analyze (default: 800)")
    analyze_p.add_argument("--json", action="store_true", help="Output full city model as JSON")

    # export
    export_p = subparsers.add_parser("export", help="Export a standalone self-contained HTML city snapshot")
    export_p.add_argument("path", nargs="?", default=".", help="Path to a Git repository (default: .)")
    export_p.add_argument("-o", "--output", default="chronogit-city.html", help="Output HTML file path")
    export_p.add_argument("--max-commits", type=int, default=800, help="Max commits to analyze (default: 800)")

    return parser


def _cmd_serve(args: argparse.Namespace) -> int:
    repo = validate_repo(args.path)
    try:
        server = create_server(repo, host=args.host, port=args.port, max_commits=args.max_commits)
    except OSError:
        # Fall back to an ephemeral port if default port is busy
        server = create_server(repo, host=args.host, port=0, max_commits=args.max_commits)

    actual_host, actual_port = server.server_address[:2]
    url = f"http://{actual_host}:{actual_port}/"
    print(f"ChronoGit v{__version__} serving {repo}")
    print(f"Open Studio -> {url}")
    print("Press Ctrl+C to stop.")

    if not args.no_open:
        threading.Timer(0.35, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down ChronoGit...")
    finally:
        server.server_close()
    return 0


def _cmd_analyze(args: argparse.Namespace) -> int:
    model = analyze_repository(args.path, max_commits=args.max_commits)
    if args.json:
        print(json.dumps(model, indent=2, ensure_ascii=False))
        return 0

    repo = model["repo"]
    s = model["summary"]
    print(f"ChronoGit Analysis :: {repo['name']} ({repo['branch']})")
    print(f"Path         : {repo['path']}")
    print(f"Commits      : {s['total_commits']} over {s['span_days']} day(s)")
    print(f"Active Files : {s['active_files']} ({s['total_files_seen']} seen) | ~{s['current_loc']} net LOC")
    print(f"Contributors : {s['contributors_count']} | Bus Factor: {s['bus_factor']} | Health: {s['health_score']}/100")
    if model["hotspots"]:
        print("\nTop Codebase Hotspots:")
        for idx, h in enumerate(model["hotspots"][:8], start=1):
            print(f"  {idx:>2}. {h['path']}  (score={h['hotspot_score']}, churn={h['total_churn']}, touches={h['touches']})")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    out = export_city_html(args.path, args.output, max_commits=args.max_commits)
    print(f"Exported standalone ChronoGit city -> {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Allow `chronogit /path/to/repo` shorthand without typing `serve`
    known_cmds = {"serve", "analyze", "export", "-h", "--help", "--version"}
    if not raw_argv or (raw_argv[0] not in known_cmds):
        raw_argv = ["serve", *raw_argv]

    parser = build_parser()
    args = parser.parse_args(raw_argv)

    try:
        if args.command == "serve":
            return _cmd_serve(args)
        if args.command == "analyze":
            return _cmd_analyze(args)
        if args.command == "export":
            return _cmd_export(args)
    except GitRepositoryError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return 0
