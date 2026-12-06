"""Git repository log extraction, rename normalization, and local repo discovery."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

RECORD_SEP = "\x1e"
FIELD_SEP = "\x1f"
_RENAME_BRACE_RE = re.compile(r"^(.*?)\{([^}]*?) => ([^}]*?)\}(.*)$")


class GitRepositoryError(RuntimeError):
    """Raised when a path is not a valid Git repository or git execution fails."""


@dataclass(frozen=True, slots=True)
class FileChange:
    """Single file delta inside a commit."""

    path: str
    added: int
    deleted: int
    is_binary: bool = False
    renamed_from: str | None = None


@dataclass(slots=True)
class CommitRecord:
    """Chronological representation of one Git commit."""

    hash: str
    short_hash: str
    author_name: str
    author_email: str
    timestamp: int
    subject: str
    changes: list[FileChange] = field(default_factory=list)


def normalize_git_rename(raw_path: str) -> tuple[str, str | None]:
    """Normalize git `--numstat` rename syntax into `(new_path, old_path)`.

    Handles both `old => new` and `prefix/{old => new}/suffix` formats,
    collapsing redundant slashes when one side of a brace rename is empty.
    """
    brace_match = _RENAME_BRACE_RE.match(raw_path)
    if brace_match:
        prefix, old_mid, new_mid, suffix = brace_match.groups()
        old_path = _clean_joined_path(f"{prefix}{old_mid}{suffix}")
        new_path = _clean_joined_path(f"{prefix}{new_mid}{suffix}")
        return new_path, old_path

    if " => " in raw_path:
        old_path, new_path = raw_path.split(" => ", 1)
        return new_path.strip(), old_path.strip()

    return raw_path, None


def _clean_joined_path(path: str) -> str:
    return re.sub(r"/+", "/", path).strip("/")


def _run_git(repo_path: Path, args: list[str]) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_path), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitRepositoryError("`git` executable was not found in PATH.") from exc

    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"
        raise GitRepositoryError(f"Git command failed for {repo_path}: {detail}")
    return proc.stdout


def validate_repo(repo_path: str | Path) -> Path:
    """Resolve and verify that `repo_path` is inside a Git working tree or bare repo."""
    candidate = Path(repo_path).expanduser().resolve()
    if not candidate.exists():
        raise GitRepositoryError(f"Path does not exist: {candidate}")

    top = _run_git(candidate, ["rev-parse", "--show-toplevel"]).strip()
    if not top:
        return candidate
    return Path(top).resolve()


def get_repo_metadata(repo_path: Path) -> dict[str, str]:
    """Read repository display name, current branch, and remote URL if configured."""
    branch = "HEAD"
    try:
        branch_out = _run_git(repo_path, ["rev-parse", "--abbrev-ref", "HEAD"]).strip()
        if branch_out:
            branch = branch_out
    except GitRepositoryError:
        pass

    remote_url = ""
    try:
        remote_out = _run_git(repo_path, ["remote", "get-url", "origin"]).strip()
        if remote_out:
            remote_url = remote_out
    except GitRepositoryError:
        pass

    return {
        "name": repo_path.name or str(repo_path),
        "path": str(repo_path),
        "branch": branch,
        "remote": remote_url,
    }


def parse_git_log(repo_path: str | Path, max_commits: int = 800) -> tuple[dict[str, str], list[CommitRecord]]:
    """Extract chronological commit history and file-level numstats from a Git repo.

    Commits are returned oldest-first so timeline playback reconstructs history forward.
    """
    resolved = validate_repo(repo_path)
    metadata = get_repo_metadata(resolved)

    # Check whether repository has at least one commit
    head_check = subprocess.run(
        ["git", "-C", str(resolved), "rev-parse", "--verify", "HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if head_check.returncode != 0:
        return metadata, []

    fmt = f"{RECORD_SEP}%H{FIELD_SEP}%h{FIELD_SEP}%an{FIELD_SEP}%ae{FIELD_SEP}%at{FIELD_SEP}%s"
    args = [
        "log",
        "--reverse",
        "--numstat",
        "-M",
        f"--max-count={max(1, max_commits)}",
        f"--format={fmt}",
    ]
    raw_log = _run_git(resolved, args)
    commits = list(_parse_log_stream(raw_log))
    return metadata, commits


def get_head_files(repo_path: str | Path) -> set[str]:
    """Return the set of file paths tracked at HEAD (empty set if repo has no commits)."""
    resolved = validate_repo(repo_path)
    proc = subprocess.run(
        ["git", "-C", str(resolved), "ls-tree", "-r", "--name-only", "HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        return set()
    return {line.strip() for line in proc.stdout.splitlines() if line.strip()}


def _parse_log_stream(raw_log: str) -> Iterable[CommitRecord]:
    for block in raw_log.split(RECORD_SEP):
        stripped = block.strip()
        if not stripped:
            continue
        lines = stripped.splitlines()
        header_parts = lines[0].split(FIELD_SEP)
        if len(header_parts) < 6:
            continue

        commit_hash, short_hash, author_name, author_email, ts_raw, subject = header_parts[:6]
        try:
            timestamp = int(ts_raw)
        except ValueError:
            timestamp = 0

        changes: list[FileChange] = []
        for line in lines[1:]:
            if not line.strip():
                continue
            parts = line.split("\t", 2)
            if len(parts) != 3:
                continue
            add_raw, del_raw, raw_file = parts
            is_binary = add_raw == "-" or del_raw == "-"
            added = 0 if is_binary else _safe_int(add_raw)
            deleted = 0 if is_binary else _safe_int(del_raw)
            new_path, old_path = normalize_git_rename(raw_file)
            changes.append(
                FileChange(
                    path=new_path,
                    added=added,
                    deleted=deleted,
                    is_binary=is_binary,
                    renamed_from=old_path,
                )
            )

        yield CommitRecord(
            hash=commit_hash,
            short_hash=short_hash,
            author_name=author_name.strip() or "Unknown",
            author_email=author_email.strip(),
            timestamp=timestamp,
            subject=subject.strip(),
            changes=changes,
        )


def _safe_int(value: str) -> int:
    try:
        return max(0, int(value))
    except ValueError:
        return 0


def discover_nearby_repos(anchor_path: str | Path, limit: int = 12) -> list[dict[str, str]]:
    """Discover sibling Git repositories near `anchor_path` for quick UI switching."""
    anchor = Path(anchor_path).expanduser().resolve()
    search_roots = [anchor.parent] if anchor.parent != anchor else [anchor]
    if anchor.is_dir():
        search_roots.insert(0, anchor)

    seen: set[Path] = set()
    discovered: list[dict[str, str]] = []

    for root in search_roots:
        if not root.exists() or not root.is_dir():
            continue
        candidates = [root, *sorted(root.iterdir(), key=lambda p: p.name.lower())]
        for entry in candidates:
            if not entry.is_dir():
                continue
            resolved = entry.resolve()
            if resolved in seen or not (resolved / ".git").exists():
                continue
            seen.add(resolved)
            discovered.append({"name": resolved.name, "path": str(resolved)})
            if len(discovered) >= limit:
                return discovered

    return discovered
