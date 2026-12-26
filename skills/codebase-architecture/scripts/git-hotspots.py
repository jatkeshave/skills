#!/usr/bin/env python3
"""Analyze git file churn and cross-directory co-change coupling hotspots.

Stdlib-only Python 3.11+ CLI bundled with skills/codebase-architecture.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass, field
import itertools
import json
from pathlib import Path
import re
import subprocess
import sys

COMMIT_MARKER = "__COMMIT__:"
BRACE_RENAME_RE = re.compile(r"\{([^{}]*?)\s*=>\s*([^{}]*?)\}")


@dataclass(frozen=True)
class FileDelta:
    path: str
    added: int
    deleted: int


@dataclass
class CommitRecord:
    sha: str
    files: list[FileDelta] = field(default_factory=list)


@dataclass(frozen=True)
class ChurnEntry:
    path: str
    commits: int
    lines_added: int
    lines_deleted: int
    churn_total: int
    current_lines: int


@dataclass(frozen=True)
class CochangeEntry:
    file_a: str
    file_b: str
    cochanges: int
    cross_directory: bool
    jaccard: float


@dataclass(frozen=True)
class HotspotReport:
    repo: str
    commits_scanned: int
    bulk_commits_skipped: int
    top_churn: list[ChurnEntry]
    cochange_pairs: list[CochangeEntry]


def normalize_numstat_path(raw_path: str) -> str:
    """Resolve text-mode git --numstat rename notations to the destination path."""
    cleaned = raw_path.strip()
    if "{" in cleaned and "}" in cleaned:
        expanded, count = BRACE_RENAME_RE.subn(
            lambda m: m.group(2).strip(), cleaned
        )
        if count > 0:
            return re.sub(r"/{2,}", "/", expanded).strip("/")
    if " => " in cleaned:
        return cleaned.split(" => ", 1)[1].strip()
    return cleaned


def _parse_nul_delimited_stream(raw_log: str) -> list[CommitRecord]:
    commits: list[CommitRecord] = []
    current: CommitRecord | None = None
    tokens = raw_log.split("\x00")
    idx = 0
    total = len(tokens)

    while idx < total:
        token = tokens[idx].lstrip("\r\n")
        idx += 1
        if not token:
            continue

        if token.startswith(COMMIT_MARKER):
            first_nl = token.find("\n")
            if first_nl == -1:
                sha = token[len(COMMIT_MARKER) :].strip()
                current = CommitRecord(sha=sha)
                commits.append(current)
                continue
            sha = token[len(COMMIT_MARKER) : first_nl].strip()
            current = CommitRecord(sha=sha)
            commits.append(current)
            token = token[first_nl + 1 :]
            if not token:
                continue

        if current is None:
            continue

        parts = token.split("\t", 2)
        if len(parts) != 3:
            continue

        raw_add, raw_del, raw_path = parts
        added = int(raw_add) if raw_add.isascii() and raw_add.isdigit() else 0
        deleted = int(raw_del) if raw_del.isascii() and raw_del.isdigit() else 0

        if raw_path == "" and idx + 1 < total:
            # In `git log -z --numstat`, rename/copy entries emit:
            # "<add>\t<del>\t\0<old_path>\0<new_path>\0"
            dest_path = tokens[idx + 1]
            idx += 2
        else:
            dest_path = raw_path

        if dest_path:
            current.files.append(
                FileDelta(path=dest_path, added=added, deleted=deleted)
            )

    return commits


def parse_git_numstat_stream(raw_log: str) -> list[CommitRecord]:
    """Parse git log --numstat output (either -z NUL-delimited or line-delimited)."""
    if "\x00" in raw_log:
        return _parse_nul_delimited_stream(raw_log)

    commits: list[CommitRecord] = []
    current: CommitRecord | None = None

    for line in raw_log.splitlines():
        if line.startswith(COMMIT_MARKER):
            sha = line[len(COMMIT_MARKER) :].strip()
            current = CommitRecord(sha=sha)
            commits.append(current)
            continue

        if current is None or not line.strip():
            continue

        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue

        raw_add, raw_del, raw_path = parts
        added = int(raw_add) if raw_add.isascii() and raw_add.isdigit() else 0
        deleted = int(raw_del) if raw_del.isascii() and raw_del.isdigit() else 0
        norm_path = normalize_numstat_path(raw_path)
        if norm_path:
            current.files.append(FileDelta(path=norm_path, added=added, deleted=deleted))

    return commits


def _count_current_lines(file_path: Path) -> int:
    try:
        data = file_path.read_bytes()
    except OSError:
        return 0
    if not data or b"\x00" in data[:8192]:
        return 0
    return data.count(b"\n") + (0 if data.endswith(b"\n") else 1)


def _parent_dir_key(rel_path: str) -> str:
    parent = Path(rel_path).parent.as_posix()
    return "" if parent == "." else parent


def compute_hotspots(
    commits: list[CommitRecord],
    repo_root: Path,
    *,
    max_files_per_commit: int = 30,
    min_cochanges: int = 3,
    top: int = 15,
    include_deleted: bool = False,
) -> HotspotReport:
    """Aggregate per-file churn and pairwise co-change coupling metrics."""
    commit_counts: Counter[str] = Counter()
    added_counts: Counter[str] = Counter()
    deleted_counts: Counter[str] = Counter()
    pair_counts: Counter[tuple[str, str]] = Counter()
    bulk_skipped = 0

    exists_cache: dict[str, bool] = {}

    def _keep_path(rel_path: str) -> bool:
        if include_deleted:
            return True
        if rel_path not in exists_cache:
            exists_cache[rel_path] = (repo_root / rel_path).is_file()
        return exists_cache[rel_path]

    for commit in commits:
        raw_unique_paths = {delta.path for delta in commit.files}
        is_bulk_commit = len(raw_unique_paths) > max_files_per_commit

        per_commit_paths: set[str] = set()
        for delta in commit.files:
            if not _keep_path(delta.path):
                continue
            added_counts[delta.path] += delta.added
            deleted_counts[delta.path] += delta.deleted
            per_commit_paths.add(delta.path)

        for rel_path in per_commit_paths:
            commit_counts[rel_path] += 1

        if is_bulk_commit:
            bulk_skipped += 1
            continue

        if len(per_commit_paths) >= 2:
            for file_a, file_b in itertools.combinations(sorted(per_commit_paths), 2):
                pair_counts[(file_a, file_b)] += 1

    churn_entries: list[ChurnEntry] = []
    for rel_path, c_count in commit_counts.items():
        full_path = repo_root / rel_path
        cur_lines = _count_current_lines(full_path) if full_path.is_file() else 0
        lines_add = added_counts[rel_path]
        lines_del = deleted_counts[rel_path]
        churn_entries.append(
            ChurnEntry(
                path=rel_path,
                commits=c_count,
                lines_added=lines_add,
                lines_deleted=lines_del,
                churn_total=lines_add + lines_del,
                current_lines=cur_lines,
            )
        )

    churn_entries.sort(
        key=lambda item: (-item.commits, -item.churn_total, item.path)
    )

    cochange_entries: list[CochangeEntry] = []
    for (file_a, file_b), shared in pair_counts.items():
        if shared < min_cochanges:
            continue
        union = commit_counts[file_a] + commit_counts[file_b] - shared
        jaccard = round(shared / union, 4) if union > 0 else 0.0
        cross_dir = _parent_dir_key(file_a) != _parent_dir_key(file_b)
        cochange_entries.append(
            CochangeEntry(
                file_a=file_a,
                file_b=file_b,
                cochanges=shared,
                cross_directory=cross_dir,
                jaccard=jaccard,
            )
        )

    cochange_entries.sort(
        key=lambda item: (
            not item.cross_directory,
            -item.cochanges,
            -item.jaccard,
            item.file_a,
            item.file_b,
        )
    )

    limit = max(1, top)
    return HotspotReport(
        repo=repo_root.as_posix(),
        commits_scanned=len(commits),
        bulk_commits_skipped=bulk_skipped,
        top_churn=churn_entries[:limit],
        cochange_pairs=cochange_entries[:limit],
    )


def _resolve_git_root(target: Path) -> Path | None:
    if not target.exists():
        return None
    cwd = target if target.is_dir() else target.parent
    proc = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    resolved = proc.stdout.strip()
    return Path(resolved) if resolved else None


def _read_git_log(repo_root: Path, *, max_commits: int, since: str | None) -> str | None:
    head_check = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if head_check.returncode != 0:
        return ""

    cmd = [
        "git",
        "-c",
        "core.quotepath=false",
        "log",
        "-z",
        "--no-merges",
        f"-n{max_commits}",
        f"--pretty=format:{COMMIT_MARKER}%H",
        "--numstat",
    ]
    if since:
        cmd.append(f"--since={since}")

    proc = subprocess.run(
        cmd,
        cwd=repo_root,
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


def render_markdown(report: HotspotReport) -> str:
    lines = [
        "# Git Hotspot and Co-Change Report",
        "",
        f"- **Repository:** `{report.repo}`",
        f"- **Commits Scanned:** `{report.commits_scanned}`",
        f"- **Bulk Commits Skipped for Pairing:** `{report.bulk_commits_skipped}`",
        "",
        "## Top Churn Hotspots",
        "",
    ]

    if not report.top_churn:
        lines.append("_No file churn found in the selected commit window._")
    else:
        lines.extend(
            [
                "| File | Commits | +Lines | -Lines | Total Churn | Current Lines |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for row in report.top_churn:
            lines.append(
                f"| `{row.path}` | {row.commits} | {row.lines_added} | "
                f"{row.lines_deleted} | {row.churn_total} | {row.current_lines} |"
            )

    lines.extend(["", "## Top Co-Change Coupling Pairs", ""])
    if not report.cochange_pairs:
        lines.append("_No file pairs reached the minimum co-change threshold._")
    else:
        lines.extend(
            [
                "| File A | File B | Co-Changes | Cross-Directory | Jaccard |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for pair in report.cochange_pairs:
            cross_label = "yes" if pair.cross_directory else "no"
            lines.append(
                f"| `{pair.file_a}` | `{pair.file_b}` | {pair.cochanges} | "
                f"{cross_label} | {pair.jaccard:.4f} |"
            )

    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compute git file churn hotspots and co-change coupling pairs."
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path("."),
        help="Target git repository path (default: current directory).",
    )
    parser.add_argument(
        "--since",
        default=None,
        help="Optional git log --since window (for example: '90 days ago').",
    )
    parser.add_argument(
        "--max-commits",
        type=int,
        default=500,
        help="Maximum non-merge commits to inspect (default: 500, must be >= 1).",
    )
    parser.add_argument(
        "--max-files-per-commit",
        type=int,
        default=30,
        help="Skip co-change pairing on commits touching > N files (default: 30, must be >= 2).",
    )
    parser.add_argument(
        "--min-cochanges",
        type=int,
        default=3,
        help="Minimum shared commits to report a co-change pair (default: 3, must be >= 1).",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=15,
        help="Maximum rows per table (default: 15, must be >= 1).",
    )
    parser.add_argument(
        "--include-deleted",
        action="store_true",
        help="Include historical files that no longer exist on disk.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output structured JSON instead of Markdown tables.",
    )
    args = parser.parse_args(argv)

    if args.max_commits < 1:
        parser.error("--max-commits must be >= 1.")
    if args.top < 1:
        parser.error("--top must be >= 1.")
    if args.max_files_per_commit < 2:
        parser.error("--max-files-per-commit must be >= 2.")
    if args.min_cochanges < 1:
        parser.error("--min-cochanges must be >= 1.")

    repo_root = _resolve_git_root(args.repo.resolve())
    if repo_root is None:
        print(
            f"ERROR: Target path is not inside a git repository: {args.repo}",
            file=sys.stderr,
        )
        return 1

    raw_log = _read_git_log(
        repo_root,
        max_commits=args.max_commits,
        since=args.since,
    )
    if raw_log is None:
        print(
            f"ERROR: Failed to read git log from repository: {repo_root}",
            file=sys.stderr,
        )
        return 1

    commits = parse_git_numstat_stream(raw_log)
    report = compute_hotspots(
        commits,
        repo_root,
        max_files_per_commit=args.max_files_per_commit,
        min_cochanges=args.min_cochanges,
        top=args.top,
        include_deleted=args.include_deleted,
    )

    if args.json:
        print(json.dumps(asdict(report), indent=2))
    else:
        sys.stdout.write(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
