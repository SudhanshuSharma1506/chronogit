"""Repository history analyzer that builds ChronoGit city models and engineering telemetry."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .git_parser import CommitRecord, get_head_files, parse_git_log
from .layout import build_city_layout

# Cyberpunk neon palette for languages/categories
LANGUAGE_PALETTE: dict[str, tuple[str, str]] = {
    ".py": ("Python", "#00F0FF"),
    ".java": ("Java", "#FF6B35"),
    ".js": ("JavaScript", "#FFD166"),
    ".jsx": ("React JSX", "#61DAFB"),
    ".ts": ("TypeScript", "#38BDF8"),
    ".tsx": ("React TSX", "#60A5FA"),
    ".go": ("Go", "#2DD4BF"),
    ".rs": ("Rust", "#FB923C"),
    ".c": ("C", "#94A3B8"),
    ".cpp": ("C++", "#A78BFA"),
    ".h": ("C/C++ Header", "#C084FC"),
    ".cs": ("C#", "#818CF8"),
    ".html": ("HTML", "#F43F5E"),
    ".css": ("CSS", "#EC4899"),
    ".scss": ("SCSS", "#F472B6"),
    ".sql": ("SQL", "#34D399"),
    ".sh": ("Shell", "#4ADE80"),
    ".ps1": ("PowerShell", "#3B82F6"),
    ".md": ("Markdown", "#CBD5E1"),
    ".json": ("JSON", "#FBBF24"),
    ".yml": ("YAML", "#A3E635"),
    ".yaml": ("YAML", "#A3E635"),
    ".toml": ("TOML", "#FCD34D"),
    ".xml": ("XML", "#FDBA74"),
}

CONTRIBUTOR_PALETTE: list[str] = [
    "#00F0FF",
    "#FF2E63",
    "#A855F7",
    "#22D3EE",
    "#F59E0B",
    "#10B981",
    "#F472B6",
    "#60A5FA",
    "#FB7185",
    "#34D399",
]


@dataclass(slots=True)
class _FileState:
    loc: int = 0
    peak_loc: int = 0
    churn: int = 0
    touches: int = 0
    insertions: int = 0
    deletions: int = 0
    last_commit_idx: int = -1
    last_timestamp: int = 0
    author_touches: dict[int, int] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.author_touches is None:
            self.author_touches = defaultdict(int)


def classify_file(path: str) -> tuple[str, str, str, str]:
    """Return `(extension, language, category, color)` for a repository file path."""
    lower = path.lower()
    name = Path(lower).name
    ext = Path(lower).suffix

    if name in {"dockerfile", "makefile", "procfile"}:
        ext_display = name
        lang, color = name.capitalize(), "#38BDF8"
    elif ext in LANGUAGE_PALETTE:
        ext_display = ext
        lang, color = LANGUAGE_PALETTE[ext]
    else:
        ext_display = ext or "(none)"
        lang, color = ("Other", "#94A3B8")

    if "test" in lower or lower.endswith(("_test.py", "_test.go", "tests.java", ".spec.ts", ".test.js")):
        category = "test"
    elif ext in {".md", ".rst", ".txt"} or "readme" in name or "license" in name:
        category = "docs"
    elif ext in {".json", ".yml", ".yaml", ".toml", ".xml", ".ini", ".env"} or lower.startswith(".github/"):
        category = "config"
    elif ext in {".html", ".css", ".scss", ".svg"}:
        category = "ui"
    else:
        category = "source"

    return ext_display, lang, category, color


def analyze_repository(repo_path: str | Path, max_commits: int = 800) -> dict[str, Any]:
    """Analyze a Git repository and produce the complete ChronoGit city & telemetry model."""
    metadata, commits = parse_git_log(repo_path, max_commits=max_commits)
    head_files = get_head_files(repo_path)

    if not commits:
        return _empty_model(metadata)

    # Register contributors in first-seen or frequency order
    author_keys: dict[str, int] = {}
    contributors: list[dict[str, Any]] = []

    def get_author_id(commit: CommitRecord) -> int:
        key = (commit.author_email or commit.author_name).lower()
        if key not in author_keys:
            idx = len(contributors)
            author_keys[key] = idx
            contributors.append(
                {
                    "id": idx,
                    "name": commit.author_name,
                    "email": commit.author_email,
                    "color": CONTRIBUTOR_PALETTE[idx % len(CONTRIBUTOR_PALETTE)],
                    "commits": 0,
                    "insertions": 0,
                    "deletions": 0,
                    "files_touched": 0,
                }
            )
        return author_keys[key]

    # First pass: track all files across history, peak LOC, renames, couplings, and rhythm
    file_states: dict[str, _FileState] = {}
    coupling_counts: Counter[tuple[str, str]] = Counter()
    hour_histogram = [0] * 24
    weekday_histogram = [0] * 7
    commit_events_raw: list[tuple[int, CommitRecord, list[tuple[str, str, int, int, int, int, int]]]] = []

    for commit_idx, commit in enumerate(commits):
        author_id = get_author_id(commit)
        c_entry = contributors[author_id]
        c_entry["commits"] += 1

        dt = datetime.fromtimestamp(commit.timestamp, tz=timezone.utc)
        hour_histogram[dt.hour] += 1
        weekday_histogram[dt.weekday()] += 1

        touched_in_commit: list[str] = []
        step_events: list[tuple[str, str, int, int, int, int, int]] = []

        for ch in commit.changes:
            # Handle rename continuity so historical churn transfers to the new path
            if ch.renamed_from and ch.renamed_from in file_states and ch.path not in file_states:
                file_states[ch.path] = file_states.pop(ch.renamed_from)
            elif ch.renamed_from and ch.renamed_from in file_states:
                old_state = file_states.pop(ch.renamed_from)
                target = file_states[ch.path]
                target.churn += old_state.churn
                target.touches += old_state.touches
                target.peak_loc = max(target.peak_loc, old_state.peak_loc)

            state = file_states.setdefault(ch.path, _FileState())
            existed_before = state.touches > 0

            net_loc = max(0, state.loc + ch.added - ch.deleted)
            # Detect pure deletion when lines drop to zero on a non-empty file
            is_deleted = existed_before and ch.deleted > 0 and ch.added == 0 and net_loc == 0
            if is_deleted:
                action = "delete"
            elif not existed_before:
                action = "create"
            elif ch.renamed_from:
                action = "rename"
            else:
                action = "modify"

            state.loc = net_loc
            state.peak_loc = max(state.peak_loc, net_loc, 12 if not ch.is_binary else 8)
            delta_churn = ch.added + ch.deleted
            state.churn += delta_churn
            state.insertions += ch.added
            state.deletions += ch.deleted
            state.touches += 1
            state.last_commit_idx = commit_idx
            state.last_timestamp = commit.timestamp
            state.author_touches[author_id] += 1

            c_entry["insertions"] += ch.added
            c_entry["deletions"] += ch.deleted
            c_entry["files_touched"] += 1

            touched_in_commit.append(ch.path)
            step_events.append(
                (ch.path, action, ch.added, ch.deleted, state.loc, state.churn, state.touches)
            )

        # Record co-change coupling for focused commits (2..20 files)
        unique_touched = sorted(set(touched_in_commit))
        if 2 <= len(unique_touched) <= 20:
            for i in range(len(unique_touched)):
                for j in range(i + 1, len(unique_touched)):
                    coupling_counts[(unique_touched[i], unique_touched[j])] += 1

        commit_events_raw.append((author_id, commit, step_events))

    # Ensure any file still in HEAD is marked alive even if only touched before max_commits
    for head_path in head_files:
        if head_path not in file_states:
            file_states[head_path] = _FileState(loc=24, peak_loc=24, touches=1)

    # Compute squarified treemap layout using balanced architectural weight
    layout_weights = {
        path: max(18.0, math.sqrt(max(1, st.peak_loc)) * 4.5 + math.log1p(st.churn) * 2.0)
        for path, st in file_states.items()
    }
    file_plots, districts = build_city_layout(layout_weights, world_size=1000.0)

    # Build indexed buildings catalog
    sorted_paths = sorted(file_states.keys())
    path_to_id = {path: idx for idx, path in enumerate(sorted_paths)}
    buildings: list[dict[str, Any]] = []
    language_totals: dict[str, dict[str, Any]] = {}
    category_counts: Counter[str] = Counter()

    for idx, path in enumerate(sorted_paths):
        st = file_states[path]
        plot = file_plots[path]
        ext, lang, category, lang_color = classify_file(path)
        alive_at_head = (path in head_files) if head_files else (st.loc > 0)
        hotspot_score = round(st.churn * math.log1p(st.touches), 2)
        primary_author_id = (
            max(st.author_touches.items(), key=lambda kv: kv[1])[0]
            if st.author_touches
            else 0
        )
        parent_dir = str(Path(path).parent).replace("\\", "/")
        if parent_dir == ".":
            parent_dir = ""

        buildings.append(
            {
                "id": idx,
                "path": path,
                "name": Path(path).name,
                "directory": parent_dir,
                "extension": ext,
                "language": lang,
                "category": category,
                "lang_color": lang_color,
                "plot": {
                    "x": round(plot.x, 2),
                    "y": round(plot.y, 2),
                    "w": round(plot.w, 2),
                    "h": round(plot.h, 2),
                },
                "final_loc": st.loc,
                "peak_loc": st.peak_loc,
                "total_churn": st.churn,
                "touches": st.touches,
                "hotspot_score": hotspot_score,
                "primary_author_id": primary_author_id,
                "alive_at_head": alive_at_head,
            }
        )

        if alive_at_head:
            category_counts[category] += 1
            lang_bucket = language_totals.setdefault(
                lang, {"language": lang, "color": lang_color, "files": 0, "loc": 0}
            )
            lang_bucket["files"] += 1
            lang_bucket["loc"] += max(1, st.loc)

    # Serialize chronological commits referencing building IDs
    commits_payload: list[dict[str, Any]] = []
    total_ins = 0
    total_del = 0
    for idx, (author_id, commit, step_events) in enumerate(commit_events_raw):
        c_ins = sum(e[2] for e in step_events)
        c_del = sum(e[3] for e in step_events)
        total_ins += c_ins
        total_del += c_del
        iso_date = datetime.fromtimestamp(commit.timestamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        commits_payload.append(
            {
                "index": idx,
                "hash": commit.hash,
                "short_hash": commit.short_hash,
                "author_id": author_id,
                "author_name": commit.author_name,
                "timestamp": commit.timestamp,
                "iso_date": iso_date,
                "subject": commit.subject,
                "insertions": c_ins,
                "deletions": c_del,
                "events": [
                    {
                        "building_id": path_to_id[path],
                        "action": action,
                        "added": added,
                        "deleted": deleted,
                        "loc_after": loc_after,
                        "churn_total": churn_total,
                        "touches_total": touches_total,
                    }
                    for path, action, added, deleted, loc_after, churn_total, touches_total in step_events
                    if path in path_to_id
                ],
            }
        )

    # Top hotspots
    hotspots = sorted(buildings, key=lambda b: (-b["hotspot_score"], -b["touches"]))[:15]
    hotspot_list = [
        {
            "building_id": b["id"],
            "path": b["path"],
            "name": b["name"],
            "language": b["language"],
            "hotspot_score": b["hotspot_score"],
            "total_churn": b["total_churn"],
            "touches": b["touches"],
            "final_loc": b["final_loc"],
        }
        for b in hotspots
    ]

    # Top co-change couplings
    couplings_list = [
        {
            "source_id": path_to_id[a],
            "target_id": path_to_id[b],
            "source_path": a,
            "target_path": b,
            "count": count,
        }
        for (a, b), count in coupling_counts.most_common(45)
        if a in path_to_id and b in path_to_id and count >= 2
    ]

    # Sort contributors by commit count while keeping id mapping intact
    contributors_sorted = sorted(contributors, key=lambda c: (-c["commits"], -c["insertions"]))
    bus_factor = _compute_bus_factor(contributors_sorted)
    active_files_count = sum(1 for b in buildings if b["alive_at_head"])
    current_loc = sum(b["final_loc"] for b in buildings if b["alive_at_head"])
    first_ts = commits[0].timestamp
    last_ts = commits[-1].timestamp
    span_days = max(1, round((last_ts - first_ts) / 86400))

    health_score = _compute_health_score(
        active_files=active_files_count,
        test_files=category_counts["test"],
        docs_files=category_counts["docs"],
        bus_factor=bus_factor,
        contributors_count=len(contributors),
        hotspots=hotspot_list,
        total_churn=total_ins + total_del,
    )

    languages_sorted = sorted(language_totals.values(), key=lambda x: (-x["loc"], -x["files"]))

    return {
        "repo": metadata,
        "summary": {
            "total_commits": len(commits_payload),
            "total_files_seen": len(buildings),
            "active_files": active_files_count,
            "contributors_count": len(contributors),
            "total_insertions": total_ins,
            "total_deletions": total_del,
            "current_loc": current_loc,
            "first_timestamp": first_ts,
            "last_timestamp": last_ts,
            "span_days": span_days,
            "bus_factor": bus_factor,
            "health_score": health_score,
            "test_files": category_counts["test"],
            "docs_files": category_counts["docs"],
        },
        "contributors": contributors_sorted,
        "buildings": buildings,
        "districts": [
            {
                "path": d.path,
                "name": d.name,
                "depth": d.depth,
                "x": round(d.rect.x, 2),
                "y": round(d.rect.y, 2),
                "w": round(d.rect.w, 2),
                "h": round(d.rect.h, 2),
                "file_count": d.file_count,
            }
            for d in districts
        ],
        "commits": commits_payload,
        "hotspots": hotspot_list,
        "couplings": couplings_list,
        "rhythm": {
            "hours": hour_histogram,
            "weekdays": weekday_histogram,
            "languages": languages_sorted,
        },
    }


def _compute_bus_factor(contributors_sorted: list[dict[str, Any]]) -> int:
    total_commits = sum(c["commits"] for c in contributors_sorted)
    if total_commits == 0:
        return 0
    accum = 0
    for idx, contrib in enumerate(contributors_sorted, start=1):
        accum += contrib["commits"]
        if accum / total_commits >= 0.5:
            return idx
    return len(contributors_sorted)


def _compute_health_score(
    *,
    active_files: int,
    test_files: int,
    docs_files: int,
    bus_factor: int,
    contributors_count: int,
    hotspots: list[dict[str, Any]],
    total_churn: int,
) -> int:
    if active_files == 0:
        return 50
    test_ratio = min(1.0, (test_files / max(1, active_files)) * 4.0)
    docs_bonus = 12.0 if docs_files > 0 else 0.0
    diversity_bonus = min(18.0, bus_factor * 6.0 + min(6.0, contributors_count * 1.5))

    top_churn = hotspots[0]["total_churn"] if hotspots else 0
    concentration = top_churn / max(1, total_churn)
    churn_balance = max(0.0, 25.0 * (1.0 - min(1.0, concentration * 1.6)))

    score = 30.0 + test_ratio * 25.0 + docs_bonus + diversity_bonus + churn_balance
    return max(15, min(99, round(score)))


def _empty_model(metadata: dict[str, str]) -> dict[str, Any]:
    return {
        "repo": metadata,
        "summary": {
            "total_commits": 0,
            "total_files_seen": 0,
            "active_files": 0,
            "contributors_count": 0,
            "total_insertions": 0,
            "total_deletions": 0,
            "current_loc": 0,
            "first_timestamp": 0,
            "last_timestamp": 0,
            "span_days": 0,
            "bus_factor": 0,
            "health_score": 50,
            "test_files": 0,
            "docs_files": 0,
        },
        "contributors": [],
        "buildings": [],
        "districts": [],
        "commits": [],
        "hotspots": [],
        "couplings": [],
        "rhythm": {
            "hours": [0] * 24,
            "weekdays": [0] * 7,
            "languages": [],
        },
    }
