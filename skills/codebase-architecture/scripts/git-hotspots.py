#!/usr/bin/env python3
"""Analyze git file churn and cross-directory co-change coupling hotspots.

Stdlib-only Python 3.11+ CLI bundled with skills/codebase-architecture.
"""

from __future__ import annotations

import argparse
import itertools
import json
import posixpath
import re
import subprocess
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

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
    subdir: str | None
    commits_scanned: int
    bulk_commits_skipped: int
    top_churn: list[ChurnEntry]
    cross_directory_pairs: list[CochangeEntry]
    same_directory_pairs: list[CochangeEntry]
    cochange_pairs: list[CochangeEntry]


@dataclass
class _CommitTallies:
    commit_counts: Counter[str] = field(default_factory=Counter)
    added_counts: Counter[str] = field(default_factory=Counter)
    deleted_counts: Counter[str] = field(default_factory=Counter)
    pair_counts: Counter[tuple[str, str]] = field(default_factory=Counter)
    bulk_skipped: int = 0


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


def _parse_stat_count(raw_val: str) -> int:
    return int(raw_val) if raw_val.isascii() and raw_val.isdigit() else 0


def _extract_commit_header(token: str) -> tuple[str | None, str]:
    if not token.startswith(COMMIT_MARKER):
        return None, token
    header, sep, remainder = token.removeprefix(COMMIT_MARKER).partition("\n")
    return header.strip(), (remainder if sep else "")


def _consume_nul_numstat_token(
    token: str, tokens: list[str], idx: int
) -> tuple[FileDelta | None, int]:
    parts = token.split("\t", 2)
    if len(parts) != 3:
        return None, idx

    raw_add, raw_del, raw_path = parts
    if raw_path == "" and idx + 1 < len(tokens):
        # In `git log -z --numstat`, rename/copy entries emit:
        # "<add>\t<del>\t\0<old_path>\0<new_path>\0"
        dest_path = tokens[idx + 1]
        next_idx = idx + 2
    else:
        dest_path = raw_path
        next_idx = idx

    if not dest_path:
        return None, next_idx

    delta = FileDelta(
        path=dest_path,
        added=_parse_stat_count(raw_add),
        deleted=_parse_stat_count(raw_del),
    )
    return delta, next_idx


def _parse_nul_delimited_stream(raw_log: str) -> list[CommitRecord]:
    commits: list[CommitRecord] = []
    current: CommitRecord | None = None
    tokens = raw_log.split("\x00")
    idx = 0

    while idx < len(tokens):
        token = tokens[idx].lstrip("\r\n")
        idx += 1
        if not token:
            continue

        sha, token = _extract_commit_header(token)
        if sha is not None:
            current = CommitRecord(sha=sha)
            commits.append(current)

        if current is None or not token:
            continue

        delta, idx = _consume_nul_numstat_token(token, tokens, idx)
        if delta is not None:
            current.files.append(delta)

    return commits


def _parse_line_numstat(line: str) -> FileDelta | None:
    parts = line.split("\t", 2)
    if len(parts) != 3:
        return None
    raw_add, raw_del, raw_path = parts
    norm_path = normalize_numstat_path(raw_path)
    if not norm_path:
        return None
    return FileDelta(
        path=norm_path,
        added=_parse_stat_count(raw_add),
        deleted=_parse_stat_count(raw_del),
    )


def parse_git_numstat_stream(raw_log: str) -> list[CommitRecord]:
    """Parse git log --numstat output (either -z NUL-delimited or line-delimited)."""
    if "\x00" in raw_log:
        return _parse_nul_delimited_stream(raw_log)

    commits: list[CommitRecord] = []
    current: CommitRecord | None = None

    for line in raw_log.splitlines():
        if line.startswith(COMMIT_MARKER):
            sha = line.removeprefix(COMMIT_MARKER).strip()
            current = CommitRecord(sha=sha)
            commits.append(current)
            continue

        if current is None or not line.strip():
            continue

        delta = _parse_line_numstat(line)
        if delta is not None:
            current.files.append(delta)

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


def _normalize_subdir(repo_root: Path, raw_subdir: str | None) -> str | None:
    if raw_subdir is None:
        return None
    cleaned = raw_subdir.strip().replace("\\", "/")
    if not cleaned:
        return None
    norm = posixpath.normpath(cleaned)
    if norm == ".":
        return None
    if norm.startswith("/") or norm == ".." or norm.startswith("../"):
        raise ValueError(raw_subdir)
    root_resolved = repo_root.resolve()
    (root_resolved / norm).resolve().relative_to(root_resolved)
    return norm


def _in_subdir(rel_path: str, subdir: str | None) -> bool:
    return (
        subdir is None
        or rel_path == subdir
        or rel_path.startswith(subdir + "/")
    )


def _is_kept_path(
    rel_path: str,
    repo_root: Path,
    *,
    include_deleted: bool,
    cache: dict[str, bool],
) -> bool:
    if include_deleted:
        return True
    if rel_path not in cache:
        cache[rel_path] = (repo_root / rel_path).is_file()
    return cache[rel_path]


def _tally_commits(
    commits: list[CommitRecord],
    repo_root: Path,
    *,
    max_files_per_commit: int,
    include_deleted: bool,
) -> _CommitTallies:
    tallies = _CommitTallies()
    exists_cache: dict[str, bool] = {}

    for commit in commits:
        is_bulk_commit = len({delta.path for delta in commit.files}) > max_files_per_commit
        per_commit_paths: set[str] = set()

        for delta in commit.files:
            if not _is_kept_path(
                delta.path,
                repo_root,
                include_deleted=include_deleted,
                cache=exists_cache,
            ):
                continue
            tallies.added_counts[delta.path] += delta.added
            tallies.deleted_counts[delta.path] += delta.deleted
            per_commit_paths.add(delta.path)

        for rel_path in per_commit_paths:
            tallies.commit_counts[rel_path] += 1

        if is_bulk_commit:
            tallies.bulk_skipped += 1
            continue

        for file_a, file_b in itertools.combinations(sorted(per_commit_paths), 2):
            tallies.pair_counts[(file_a, file_b)] += 1

    return tallies


def _build_churn_entries(
    tallies: _CommitTallies,
    repo_root: Path,
    subdir: str | None,
) -> list[ChurnEntry]:
    churn_entries: list[ChurnEntry] = []
    for rel_path, c_count in tallies.commit_counts.items():
        if not _in_subdir(rel_path, subdir):
            continue
        full_path = repo_root / rel_path
        cur_lines = _count_current_lines(full_path) if full_path.is_file() else 0
        lines_add = tallies.added_counts[rel_path]
        lines_del = tallies.deleted_counts[rel_path]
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
    return churn_entries


def _pair_matches_subdir(
    file_a: str,
    file_b: str,
    *,
    cross_dir: bool,
    subdir: str | None,
) -> bool:
    in_a = _in_subdir(file_a, subdir)
    in_b = _in_subdir(file_b, subdir)
    return (in_a or in_b) if cross_dir else (in_a and in_b)


def _pair_sort_key(item: CochangeEntry) -> tuple[int, float, str, str]:
    return (-item.cochanges, -item.jaccard, item.file_a, item.file_b)


def _build_cochange_lists(
    tallies: _CommitTallies,
    *,
    min_cochanges: int,
    subdir: str | None,
) -> tuple[list[CochangeEntry], list[CochangeEntry]]:
    cross_entries: list[CochangeEntry] = []
    same_entries: list[CochangeEntry] = []

    for (file_a, file_b), shared in tallies.pair_counts.items():
        if shared < min_cochanges:
            continue
        cross_dir = _parent_dir_key(file_a) != _parent_dir_key(file_b)
        if not _pair_matches_subdir(
            file_a, file_b, cross_dir=cross_dir, subdir=subdir
        ):
            continue
        union = (
            tallies.commit_counts[file_a]
            + tallies.commit_counts[file_b]
            - shared
        )
        jaccard = round(shared / union, 4) if union > 0 else 0.0
        entry = CochangeEntry(
            file_a=file_a,
            file_b=file_b,
            cochanges=shared,
            cross_directory=cross_dir,
            jaccard=jaccard,
        )
        if cross_dir:
            cross_entries.append(entry)
        else:
            same_entries.append(entry)

    cross_entries.sort(key=_pair_sort_key)
    same_entries.sort(key=_pair_sort_key)
    return cross_entries, same_entries


def compute_hotspots(
    commits: list[CommitRecord],
    repo_root: Path,
    *,
    subdir: str | None = None,
    max_files_per_commit: int = 30,
    min_cochanges: int = 3,
    top: int = 15,
    include_deleted: bool = False,
) -> HotspotReport:
    """Aggregate per-file churn and pairwise co-change coupling metrics."""
    norm_subdir = _normalize_subdir(repo_root, subdir)
    tallies = _tally_commits(
        commits,
        repo_root,
        max_files_per_commit=max_files_per_commit,
        include_deleted=include_deleted,
    )
    churn_entries = _build_churn_entries(tallies, repo_root, norm_subdir)
    cross_entries, same_entries = _build_cochange_lists(
        tallies,
        min_cochanges=min_cochanges,
        subdir=norm_subdir,
    )
    limit = max(1, top)
    return HotspotReport(
        repo=repo_root.as_posix(),
        subdir=norm_subdir,
        commits_scanned=len(commits),
        bulk_commits_skipped=tallies.bulk_skipped,
        top_churn=churn_entries[:limit],
        cross_directory_pairs=cross_entries[:limit],
        same_directory_pairs=same_entries[:limit],
        cochange_pairs=(cross_entries + same_entries)[:limit],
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


def _md_code_cell(text: str) -> str:
    """Escape pipes and wrap text in collision-free CommonMark backtick fences."""
    clean = (
        text.replace("\r", " ")
        .replace("\n", " ")
        .replace("\t", " ")
        .replace("|", r"\|")
    )
    runs = [len(m.group(0)) for m in re.finditer(r"`+", clean)]
    fence = "`" * (max(runs, default=0) + 1)
    if clean.startswith(("`", " ")) or clean.endswith(("`", " ")):
        return f"{fence} {clean} {fence}"
    return f"{fence}{clean}{fence}"


def _render_cochange_section(
    heading: str,
    pairs: list[CochangeEntry],
    empty_msg: str,
) -> list[str]:
    lines = ["", f"## {heading}", ""]
    if not pairs:
        lines.append(empty_msg)
        return lines
    lines.extend(
        [
            "| File A | File B | Co-Changes | Jaccard |",
            "| --- | --- | --- | --- |",
        ]
    )
    for pair in pairs:
        lines.append(
            f"| {_md_code_cell(pair.file_a)} | {_md_code_cell(pair.file_b)} | "
            f"{pair.cochanges} | {pair.jaccard:.4f} |"
        )
    return lines


def render_markdown(report: HotspotReport) -> str:
    lines = [
        "# Git Hotspot and Co-Change Report",
        "",
        f"- **Repository:** {_md_code_cell(report.repo)}",
    ]
    if report.subdir is not None:
        lines.append(
            f"- **Subdirectory Filter:** {_md_code_cell(report.subdir)}"
        )
    lines.extend(
        [
            f"- **Commits Scanned:** `{report.commits_scanned}`",
            f"- **Bulk Commits Skipped for Pairing:** `{report.bulk_commits_skipped}`",
            "",
            "## Top Churn Hotspots",
            "",
        ]
    )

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
                f"| {_md_code_cell(row.path)} | {row.commits} | {row.lines_added} | "
                f"{row.lines_deleted} | {row.churn_total} | {row.current_lines} |"
            )

    lines.extend(
        _render_cochange_section(
            "Cross-Directory Seam Leakage Pairs",
            report.cross_directory_pairs,
            "_No cross-directory file pairs reached the minimum co-change threshold._",
        )
    )
    lines.extend(
        _render_cochange_section(
            "Same-Directory Shallow Fragmentation Pairs",
            report.same_directory_pairs,
            "_No same-directory file pairs reached the minimum co-change threshold._",
        )
    )
    lines.append("")
    return "\n".join(lines)


def _build_arg_parser() -> argparse.ArgumentParser:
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
        "--subdir",
        default=None,
        help=(
            "Optional repository-relative subdirectory prefix to focus churn "
            "and co-change analysis (for example: src/payments)."
        ),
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
    return parser


def _validate_cli_args(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> None:
    if args.max_commits < 1:
        parser.error("--max-commits must be >= 1.")
    if args.top < 1:
        parser.error("--top must be >= 1.")
    if args.max_files_per_commit < 2:
        parser.error("--max-files-per-commit must be >= 2.")
    if args.min_cochanges < 1:
        parser.error("--min-cochanges must be >= 1.")


def _resolve_validated_repo(raw_repo: Path) -> Path | None:
    if not raw_repo.exists():
        print(
            f"ERROR: Target path does not exist: {raw_repo}",
            file=sys.stderr,
        )
        return None
    if not raw_repo.is_dir():
        print(
            f"ERROR: Target --repo path must be a directory: {raw_repo}",
            file=sys.stderr,
        )
        return None
    repo_root = _resolve_git_root(raw_repo.resolve())
    if repo_root is None:
        print(
            f"ERROR: Target path is not inside a git repository: {raw_repo}",
            file=sys.stderr,
        )
        return None
    return repo_root


def main(argv: list[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)
    _validate_cli_args(parser, args)

    repo_root = _resolve_validated_repo(args.repo)
    if repo_root is None:
        return 1

    try:
        norm_subdir = _normalize_subdir(repo_root, args.subdir)
    except ValueError:
        print(
            f"ERROR: --subdir escapes repository root: {args.subdir}",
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
        subdir=norm_subdir,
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
