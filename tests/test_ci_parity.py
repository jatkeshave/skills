"""Local CI parity suite: shebang permissions (EXE001), Markdownlint invariants, and offline links."""

from __future__ import annotations

import os
import re
import tempfile
import unittest
import urllib.parse
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

IGNORED_MD_DIRS: frozenset[str] = frozenset(
    {".git", "_site", ".worktrees", ".superpowers"}
)
EXTERNAL_SCHEMES: tuple[str, ...] = ("http:", "https:", "mailto:", "tel:", "data:")

FENCE_LINE_RE = re.compile(r"^([ \t]*)(`{3,}|~{3,})(.*)$")
ATX_HEADING_RE = re.compile(r"^[ \t]{0,3}(#{1,6})(?:[ \t]+(.*?)|[ \t]*)$")
TRAILING_HASH_RE = re.compile(r"(?:[ \t]+#+)?[ \t]*$")
THEMATIC_BREAK_RE = re.compile(r"^[ \t]{0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
LIST_ITEM_RE = re.compile(r"^([ \t]*)([-*+]|\d+[.)])([ \t]+)\S")
TABLE_DELIM_RE = re.compile(
    r"^[ \t]*(?:\|(?:[ \t]*:?-+:?[ \t]*\|)+|(?:\|[ \t]*)?:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)+\|?)[ \t]*$"
)
UNESCAPED_PIPE_RE = re.compile(r"(?<!\\)\|")
INLINE_IMAGE_RE = re.compile(
    r"(?<!\\)!\[[^\]]*\]\(\s*(?:<([^>\n]+)>|([^)\s<>]*))(?:\s+[\"'][^\"']*[\"'])?\s*\)"
)
INLINE_LINK_RE = re.compile(
    r"(?<!\\)!?\[[^\]]*\]\(\s*(?:<([^>\n]+)>|([^)\s<>]*))(?:\s+[\"'][^\"']*[\"'])?\s*\)"
)
REF_LINK_DEF_RE = re.compile(r"^[ \t]{0,3}\[([^\]]+)\]:[ \t]*(?:<([^>\n]+)>|(\S+))")


@dataclass(frozen=True)
class FenceSpan:
    open_idx: int
    close_idx: int
    indent_len: int


@dataclass(frozen=True)
class _MarkdownDoc:
    path_label: str
    lines: tuple[str, ...]
    body_start: int
    fences_by_open: dict[int, FenceSpan]
    fenced: frozenset[int]
    fence_issues: tuple[str, ...]

    def iter_prose_lines(self) -> Iterator[tuple[int, str]]:
        for idx in range(self.body_start, len(self.lines)):
            if idx not in self.fenced:
                yield idx, self.lines[idx]


def _rel_label(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


# ---------------------------------------------------------------------------
# 1. Shebang-to-Executable-Bit Parity (EXE001)
# ---------------------------------------------------------------------------


def _is_eligible_script_file(path: Path, excluded_subtree: Path | None) -> bool:
    if not path.is_file() or "__pycache__" in path.parts:
        return False
    return excluded_subtree is None or not path.resolve().is_relative_to(
        excluded_subtree
    )


def _collect_script_tree(
    directory: Path, excluded_subtree: Path | None = None
) -> set[Path]:
    if not directory.is_dir():
        return set()
    return {
        path
        for path in directory.rglob("*")
        if _is_eligible_script_file(path, excluded_subtree)
    }


def discover_repo_script_files(repo_root: Path = REPO_ROOT) -> list[Path]:
    scripts_dir = repo_root / "scripts"
    vendor_dir = (scripts_dir / "vendor").resolve()
    found = _collect_script_tree(scripts_dir, excluded_subtree=vendor_dir)

    skills_dir = repo_root / "skills"
    if skills_dir.is_dir():
        for skill_scripts in sorted(skills_dir.glob("*/scripts")):
            found.update(_collect_script_tree(skill_scripts))
    return sorted(found)


def check_shebang_permissions(
    files: list[Path], repo_root: Path = REPO_ROOT
) -> list[str]:
    violations: list[str] = []
    for path in files:
        if not path.is_file() or path.is_symlink():
            continue
        label = _rel_label(path, repo_root)
        mode = path.stat().st_mode & 0o777
        has_shebang = path.read_bytes()[:2] == b"#!"
        has_exec_bit = (mode & 0o111) != 0

        if has_shebang and mode != 0o755:
            violations.append(
                f"{label}: EXE001 file starts with '#!' but mode is {oct(mode)} (expected 0o755)"
            )
        elif has_exec_bit and not has_shebang:
            violations.append(
                f"{label}: EXE001 executable bit set ({oct(mode)}) on file without '#!' shebang"
            )
    return violations


# ---------------------------------------------------------------------------
# 2. Pure-Stdlib Markdownlint Structural Invariants (MD001..MD058)
# ---------------------------------------------------------------------------


def discover_markdown_files(repo_root: Path = REPO_ROOT) -> list[Path]:
    results: list[Path] = []
    for path in sorted(repo_root.rglob("*.md")):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_root)
        if any(part in IGNORED_MD_DIRS for part in rel.parts):
            continue
        if rel.as_posix() == "CHANGELOG.md" or rel.parts[:2] == ("scripts", "vendor"):
            continue
        results.append(path)
    return results


def _find_frontmatter_end(lines: tuple[str, ...]) -> int:
    if not lines or lines[0] != "---":
        return 0
    for idx in range(1, len(lines)):
        if lines[idx] == "---":
            return idx + 1
    return 0


def _check_eof_and_whitespace(
    text: str, lines: tuple[str, ...], path_label: str
) -> list[str]:
    issues: list[str] = []
    eof_line = max(len(lines), 1)
    if not text.endswith("\n"):
        issues.append(f"{path_label}:{eof_line}: MD047 file must end with a single newline")
    elif text.endswith("\n\n"):
        issues.append(
            f"{path_label}:{eof_line}: MD047 file ends with multiple trailing newlines"
        )

    for idx, line in enumerate(lines):
        if line.endswith((" ", "\t", "\r")):
            issues.append(f"{path_label}:{idx + 1}: MD009 trailing whitespace")
        if "\t" in line:
            issues.append(f"{path_label}:{idx + 1}: MD010 hard tab character")
    return issues


def _is_opening_fence(marker: str, rest: str) -> bool:
    return marker[0] == "~" or "`" not in rest


def _is_closing_fence_match(
    marker: str, rest: str, fence_char: str, fence_len: int
) -> bool:
    return marker[0] == fence_char and len(marker) >= fence_len and not rest.strip()


def _validate_fence_open(
    lines: tuple[str, ...], idx: int, body_start: int, rest: str, path_label: str
) -> list[str]:
    issues: list[str] = []
    if not rest.strip():
        issues.append(
            f"{path_label}:{idx + 1}: MD040 fenced code block missing language tag"
        )
    if idx > body_start and lines[idx - 1].strip() != "":
        issues.append(
            f"{path_label}:{idx + 1}: MD031 fenced code block needs blank line before opening fence"
        )
    return issues


def _split_content_lines(text: str) -> tuple[str, ...]:
    raw_lines = text.split("\n")
    if text.endswith("\n"):
        return tuple(raw_lines[:-1])
    return tuple(raw_lines)


def _record_fence_close(
    lines: tuple[str, ...], idx: int, path_label: str, issues: list[str]
) -> None:
    if idx + 1 < len(lines) and lines[idx + 1].strip() != "":
        issues.append(
            f"{path_label}:{idx + 1}: MD031 fenced code block needs blank line after closing fence"
        )


def _parse_markdown_doc(text: str, path_label: str) -> _MarkdownDoc:
    content_lines = _split_content_lines(text)
    body_start = _find_frontmatter_end(content_lines)

    spans_by_open: dict[int, FenceSpan] = {}
    fenced_lines: set[int] = set()
    issues: list[str] = []

    in_fence = False
    open_idx = 0
    open_indent = 0
    fence_char = ""
    fence_len = 0

    for idx in range(body_start, len(content_lines)):
        match = FENCE_LINE_RE.match(content_lines[idx])
        if not in_fence:
            if match is None or not _is_opening_fence(match.group(2), match.group(3)):
                continue
            in_fence = True
            open_idx = idx
            open_indent = len(match.group(1))
            fence_char = match.group(2)[0]
            fence_len = len(match.group(2))
            fenced_lines.add(idx)
            issues.extend(
                _validate_fence_open(
                    content_lines, idx, body_start, match.group(3), path_label
                )
            )
            continue

        fenced_lines.add(idx)
        if match is not None and _is_closing_fence_match(
            match.group(2), match.group(3), fence_char, fence_len
        ):
            in_fence = False
            spans_by_open[open_idx] = FenceSpan(open_idx, idx, open_indent)
            _record_fence_close(content_lines, idx, path_label, issues)

    if in_fence:
        spans_by_open[open_idx] = FenceSpan(
            open_idx, len(content_lines) - 1, open_indent
        )

    return _MarkdownDoc(
        path_label=path_label,
        lines=content_lines,
        body_start=body_start,
        fences_by_open=spans_by_open,
        fenced=frozenset(fenced_lines),
        fence_issues=tuple(issues),
    )


def _find_matching_backticks(line: str, start: int, tick_len: int) -> int:
    pos = start
    limit = len(line)
    while pos < limit:
        if line[pos] != "`":
            pos += 1
            continue
        end = pos
        while end < limit and line[end] == "`":
            end += 1
        if end - pos == tick_len:
            return pos
        pos = end
    return -1


def _scan_inline_code(line: str) -> tuple[list[str], str]:
    spans: list[str] = []
    masked: list[str] = []
    idx = 0
    limit = len(line)

    while idx < limit:
        if line[idx] == "\\" and idx + 1 < limit:
            masked.append(line[idx : idx + 2])
            idx += 2
            continue
        if line[idx] != "`":
            masked.append(line[idx])
            idx += 1
            continue

        open_end = idx
        while open_end < limit and line[open_end] == "`":
            open_end += 1
        tick_len = open_end - idx
        close_pos = _find_matching_backticks(line, open_end, tick_len)
        if close_pos == -1:
            masked.append(line[idx:open_end])
            idx = open_end
        else:
            spans.append(line[open_end:close_pos])
            masked.append("CODE")
            idx = close_pos + tick_len

    return spans, "".join(masked)


def _has_unpadded_code_space(span: str) -> bool:
    if span.strip(" ") == "":
        return False
    if not (span.startswith(" ") or span.endswith(" ")):
        return False
    is_escaped_backtick = (
        span.startswith(" ")
        and span.endswith(" ")
        and len(span) >= 3
        and (span[1] == "`" or span[-2] == "`")
    )
    return not is_escaped_backtick


def _check_inline_code_spans(doc: _MarkdownDoc) -> list[str]:
    issues: list[str] = []
    for idx, line in doc.iter_prose_lines():
        spans, _ = _scan_inline_code(line)
        for span in spans:
            if _has_unpadded_code_space(span):
                issues.append(
                    f"{doc.path_label}:{idx + 1}: MD038 spaces inside inline code span {span!r}"
                )
    return issues


def _record_heading_blanks(doc: _MarkdownDoc, idx: int, issues: list[str]) -> None:
    if idx > doc.body_start and doc.lines[idx - 1].strip() != "":
        issues.append(
            f"{doc.path_label}:{idx + 1}: MD022 heading needs a blank line above"
        )
    if idx + 1 < len(doc.lines) and doc.lines[idx + 1].strip() != "":
        issues.append(
            f"{doc.path_label}:{idx + 1}: MD022 heading needs a blank line below"
        )


def _record_sibling_heading(
    level: int, title: str, seen_by_level: dict[int, set[str]]
) -> bool:
    for deeper in range(level + 1, 7):
        seen_by_level[deeper].clear()
    is_duplicate = title in seen_by_level[level]
    seen_by_level[level].add(title)
    return is_duplicate


def _check_headings(doc: _MarkdownDoc) -> list[str]:
    issues: list[str] = []
    prev_level: int | None = None
    h1_count = 0
    seen_by_level: dict[int, set[str]] = {lvl: set() for lvl in range(1, 7)}

    for idx, line in doc.iter_prose_lines():
        match = ATX_HEADING_RE.match(line)
        if match is None:
            continue

        level = len(match.group(1))
        title = TRAILING_HASH_RE.sub("", match.group(2) or "").strip()

        if prev_level is not None and level > prev_level + 1:
            issues.append(
                f"{doc.path_label}:{idx + 1}: MD001 heading jumped from h{prev_level} to h{level}"
            )
        prev_level = level

        _record_heading_blanks(doc, idx, issues)
        if _record_sibling_heading(level, title, seen_by_level):
            issues.append(
                f"{doc.path_label}:{idx + 1}: MD024 duplicate sibling heading {title!r}"
            )

        if level == 1:
            h1_count += 1
            if h1_count > 1:
                issues.append(
                    f"{doc.path_label}:{idx + 1}: MD025 multiple top-level h1 headings"
                )

    return issues


def _match_list_item(line: str) -> re.Match[str] | None:
    if THEMATIC_BREAK_RE.match(line):
        return None
    return LIST_ITEM_RE.match(line)


def _leading_indent_len(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


@dataclass
class _ListState:
    in_list: bool = False
    cont_indent: int = 2
    pending_blank: bool = False
    issues: list[str] = field(default_factory=list)

    def close_outer_block(self, label: str, lineno: int) -> None:
        if not self.pending_blank:
            self.issues.append(
                f"{label}:{lineno}: MD032 list needs a blank line after last item"
            )
        self.in_list = False
        self.pending_blank = False

    def handle_fence(self, fence: FenceSpan, label: str) -> int:
        if self.in_list and fence.indent_len < self.cont_indent:
            self.close_outer_block(label, fence.open_idx + 1)
        else:
            self.pending_blank = False
        return fence.close_idx + 1

    def handle_item(
        self, idx: int, match: re.Match[str], doc: _MarkdownDoc
    ) -> None:
        if not self.in_list:
            if idx > doc.body_start and doc.lines[idx - 1].strip() != "":
                self.issues.append(
                    f"{doc.path_label}:{idx + 1}: MD032 list needs a blank line before first item"
                )
            self.in_list = True
            self.cont_indent = (
                len(match.group(1)) + len(match.group(2)) + len(match.group(3))
            )
        self.pending_blank = False

    def handle_prose_line(self, idx: int, line: str, label: str) -> None:
        if line.strip() == "":
            if self.in_list:
                self.pending_blank = True
            return
        if not self.in_list:
            return
        if _leading_indent_len(line) >= self.cont_indent:
            self.pending_blank = False
        else:
            self.close_outer_block(label, idx + 1)


def _check_lists(doc: _MarkdownDoc) -> list[str]:
    state = _ListState()
    idx = doc.body_start

    while idx < len(doc.lines):
        fence = doc.fences_by_open.get(idx)
        if fence is not None:
            idx = state.handle_fence(fence, doc.path_label)
            continue

        line = doc.lines[idx]
        item_match = _match_list_item(line)
        if item_match is not None:
            state.handle_item(idx, item_match, doc)
        else:
            state.handle_prose_line(idx, line, doc.path_label)
        idx += 1

    return state.issues


def _is_pipe_table_row(line: str) -> bool:
    _, masked = _scan_inline_code(line)
    stripped = masked.strip()
    return bool(stripped) and bool(UNESCAPED_PIPE_RE.search(stripped))


def _is_table_delimiter_at(doc: _MarkdownDoc, idx: int) -> bool:
    return (
        idx not in doc.fenced
        and (idx - 1) not in doc.fenced
        and TABLE_DELIM_RE.match(doc.lines[idx]) is not None
        and _is_pipe_table_row(doc.lines[idx - 1])
    )


def _check_tables(doc: _MarkdownDoc) -> list[str]:
    issues: list[str] = []
    idx = doc.body_start + 1

    while idx < len(doc.lines):
        if not _is_table_delimiter_at(doc, idx):
            idx += 1
            continue

        header_idx = idx - 1
        if header_idx > doc.body_start and doc.lines[header_idx - 1].strip() != "":
            issues.append(
                f"{doc.path_label}:{header_idx + 1}: MD058 pipe table needs blank line before header"
            )

        end_idx = idx + 1
        while (
            end_idx < len(doc.lines)
            and end_idx not in doc.fenced
            and _is_pipe_table_row(doc.lines[end_idx])
        ):
            end_idx += 1

        if end_idx < len(doc.lines) and doc.lines[end_idx].strip() != "":
            issues.append(
                f"{doc.path_label}:{end_idx}: MD058 pipe table needs blank line after last row"
            )
        idx = end_idx

    return issues


def check_markdownlint(text: str, path_label: str) -> list[str]:
    """Validate 12 Markdownlint structural invariants using Python stdlib only."""
    doc = _parse_markdown_doc(text, path_label)
    issues = _check_eof_and_whitespace(text, doc.lines, path_label)
    issues.extend(doc.fence_issues)
    issues.extend(_check_headings(doc))
    issues.extend(_check_inline_code_spans(doc))
    issues.extend(_check_lists(doc))
    issues.extend(_check_tables(doc))
    return issues


# ---------------------------------------------------------------------------
# 3. Offline Relative Link & GitHub Heading Anchor Resolution
# ---------------------------------------------------------------------------


def _strip_heading_formatting(raw: str) -> str:
    trimmed = TRAILING_HASH_RE.sub("", raw).strip()
    unlinked = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", trimmed)
    parts = re.split(r"(`+[^`]*`+)", unlinked)
    out: list[str] = []
    for part in parts:
        if part.startswith("`") and part.endswith("`") and len(part) >= 2:
            out.append(part.strip("`"))
        else:
            cleaned = re.sub(r"\*\*(.+?)\*\*", r"\1", part)
            cleaned = re.sub(r"(?<!\w)__(.+?)__(?!\w)", r"\1", cleaned)
            cleaned = re.sub(r"\*(.+?)\*", r"\1", cleaned)
            cleaned = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"\1", cleaned)
            out.append(cleaned)
    return "".join(out).strip().lower()


def github_slugify_heading(raw_heading: str) -> str:
    plain = _strip_heading_formatting(raw_heading)
    chars: list[str] = []
    for ch in plain:
        if ch.isalnum() or ch in {"_", "-"}:
            chars.append(ch)
        elif ch.isspace():
            chars.append("-")
    return "".join(chars)


def collect_markdown_heading_slugs(md_path: Path) -> set[str]:
    doc = _parse_markdown_doc(md_path.read_text(encoding="utf-8"), md_path.name)
    slugs: set[str] = set()
    counts: dict[str, int] = {}

    for _idx, line in doc.iter_prose_lines():
        match = ATX_HEADING_RE.match(line)
        if match is None:
            continue
        base = github_slugify_heading(match.group(2) or "")
        if not base:
            continue
        if base in counts:
            counts[base] += 1
            slugs.add(f"{base}-{counts[base]}")
        else:
            counts[base] = 0
            slugs.add(base)
    return slugs


def _extract_line_link_targets(masked_line: str) -> list[str]:
    targets = [
        (m.group(1) if m.group(1) is not None else m.group(2))
        for m in INLINE_IMAGE_RE.finditer(masked_line)
    ]
    without_images = INLINE_IMAGE_RE.sub("IMG", masked_line)
    targets.extend(
        (m.group(1) if m.group(1) is not None else m.group(2))
        for m in INLINE_LINK_RE.finditer(without_images)
    )
    ref_match = REF_LINK_DEF_RE.match(masked_line)
    if ref_match is not None:
        targets.append(ref_match.group(2) or ref_match.group(3))
    return targets


def _resolve_target_path(
    path_part: str, source_md: Path, repo_root: Path
) -> Path:
    if not path_part:
        return source_md.resolve()
    if path_part.startswith("/"):
        return (repo_root / path_part.lstrip("/")).resolve()
    return (source_md.parent / path_part).resolve()


def _validate_anchor(
    anchor: str,
    resolved: Path,
    label: str,
    target: str,
    repo_root: Path,
    slug_cache: dict[Path, set[str]],
) -> str | None:
    if not anchor:
        return f"{label}: empty '#anchor' in link {target!r}"
    if not (resolved.is_file() and resolved.suffix.lower() == ".md"):
        return None
    slugs = slug_cache.get(resolved)
    if slugs is None:
        slugs = collect_markdown_heading_slugs(resolved)
        slug_cache[resolved] = slugs
    if anchor not in slugs:
        return f"{label}: heading anchor '#{anchor}' not found in {_rel_label(resolved, repo_root)}"
    return None


def _validate_single_link(
    raw_target: str,
    source_md: Path,
    lineno: int,
    repo_root: Path,
    slug_cache: dict[Path, set[str]],
) -> str | None:
    label = f"{_rel_label(source_md, repo_root)}:{lineno}"
    target = raw_target.strip()
    if not target:
        return f"{label}: empty link target"
    if target.lower().startswith(EXTERNAL_SCHEMES):
        return None

    path_part, has_hash, anchor_part = target.partition("#")
    clean_path = urllib.parse.unquote(path_part.split("?", 1)[0])
    resolved = _resolve_target_path(clean_path, source_md, repo_root)

    if not resolved.is_relative_to(repo_root):
        return f"{label}: relative link {target!r} escapes repository root"
    if not resolved.exists():
        return f"{label}: relative link target does not exist: {target!r}"
    if not has_hash:
        return None
    return _validate_anchor(
        urllib.parse.unquote(anchor_part),
        resolved,
        label,
        target,
        repo_root,
        slug_cache,
    )


def _check_file_relative_links(
    md_path: Path, root: Path, slug_cache: dict[Path, set[str]]
) -> list[str]:
    doc = _parse_markdown_doc(md_path.read_text(encoding="utf-8"), md_path.name)
    issues: list[str] = []
    for idx, line in doc.iter_prose_lines():
        _, masked = _scan_inline_code(line)
        for raw_target in _extract_line_link_targets(masked):
            err = _validate_single_link(
                raw_target, md_path, idx + 1, root, slug_cache
            )
            if err is not None:
                issues.append(err)
    return issues


def check_relative_links(repo_root: Path = REPO_ROOT) -> list[str]:
    """Verify relative links and Markdown heading anchors across non-ignored .md files."""
    root = repo_root.resolve()
    slug_cache: dict[Path, set[str]] = {}
    issues: list[str] = []
    for md_path in discover_markdown_files(root):
        issues.extend(_check_file_relative_links(md_path, root, slug_cache))
    return issues


# ---------------------------------------------------------------------------
# 4. CI Parity Test Suite
# ---------------------------------------------------------------------------


class TestLocalCiParity(unittest.TestCase):
    def test_repository_scripts_shebang_and_executable_bit_parity(self) -> None:
        files = discover_repo_script_files(REPO_ROOT)
        self.assertGreaterEqual(len(files), 8)
        violations = check_shebang_permissions(files, REPO_ROOT)
        self.assertEqual(violations, [], "\n".join(violations))

    def test_shebang_detector_catches_missing_exec_and_missing_shebang(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            good_cli = root / "cli.py"
            good_cli.write_text("#!/usr/bin/env python3\nprint('ok')\n", encoding="utf-8")
            os.chmod(good_cli, 0o755)

            good_lib = root / "lib_helper.py"
            good_lib.write_text('"""Library module."""\nX = 1\n', encoding="utf-8")
            os.chmod(good_lib, 0o644)

            bad_no_exec = root / "no_exec.py"
            bad_no_exec.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            os.chmod(bad_no_exec, 0o644)

            bad_partial_exec = root / "partial_exec.py"
            bad_partial_exec.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            os.chmod(bad_partial_exec, 0o744)

            bad_no_shebang = root / "no_shebang.py"
            bad_no_shebang.write_text("print('missing shebang')\n", encoding="utf-8")
            os.chmod(bad_no_shebang, 0o755)

            self.assertEqual(check_shebang_permissions([good_cli, good_lib], root), [])
            errs = check_shebang_permissions(
                [bad_no_exec, bad_partial_exec, bad_no_shebang], root
            )
            self.assertEqual(len(errs), 3)
            self.assertTrue(any("no_exec.py" in e and "0o644" in e for e in errs))
            self.assertTrue(any("partial_exec.py" in e and "0o744" in e for e in errs))
            self.assertTrue(any("no_shebang.py" in e and "without '#!'" in e for e in errs))

    def test_repository_markdownlint_invariants(self) -> None:
        md_files = discover_markdown_files(REPO_ROOT)
        self.assertGreaterEqual(len(md_files), 25)
        violations: list[str] = []
        for md_path in md_files:
            label = _rel_label(md_path, REPO_ROOT)
            violations.extend(
                check_markdownlint(md_path.read_text(encoding="utf-8"), label)
            )
        self.assertEqual(violations, [], "\n".join(violations))

    def test_markdownlint_detector_catches_each_rule(self) -> None:
        clean_doc = (
            "---\n"
            "name: demo-skill\n"
            "---\n\n"
            "# Title\n\n"
            "Use `` `escaped` `` inline code cleanly.\n\n"
            "## Section One\n\n"
            "### Details\n\n"
            "1. First item:\n\n"
            "   ```python\n"
            "   x = 1\n"
            "   ```\n\n"
            "## Section Two\n\n"
            "### Details\n\n"
            "| Col A | Col B |\n"
            "| --- | --- |\n"
            "| 1 | 2 |\n"
        )
        self.assertEqual(check_markdownlint(clean_doc, "clean.md"), [])

        bad_cases: tuple[tuple[str, str], ...] = (
            ("MD001", "# Title\n\n### Skipped H2\n"),
            ("MD009", "# Title \n"),
            ("MD010", "# Title\n\n\tIndented with tab\n"),
            ("MD022", "Intro\n## Heading Missing Blank Above\n\nBody\n"),
            ("MD022", "# Title\nBody missing blank below heading\n"),
            (
                "MD024",
                "# Title\n\n## Parent\n\n### Dup\n\n#### Child\n\n### Dup\n",
            ),
            ("MD025", "# First H1\n\n# Second H1\n"),
            ("MD031", "# Title\n\nIntro\n```python\nx = 1\n```\n"),
            ("MD031", "# Title\n\n```python\nx = 1\n```\nOutro\n"),
            ("MD032", "# Title\n\nIntro\n- item 1\n"),
            ("MD032", "# Title\n\n- item 1\nOutro\n"),
            ("MD038", "# Title\n\nBad ` leading` space.\n"),
            ("MD038", "# Title\n\nBad `trailing ` space.\n"),
            ("MD040", "# Title\n\n```\nplain text\n```\n"),
            ("MD047", "# Title without trailing newline"),
            ("MD047", "# Title with extra blank line at EOF\n\n"),
            ("MD058", "# Title\n\nIntro\n| A | B |\n| --- | --- |\n| 1 | 2 |\n"),
            ("MD058", "# Title\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\nOutro\n"),
            ("MD058", "# Title\n\nIntro\n| Single |\n| --- |\n| 1 |\n"),
        )
        for expected_rule, sample in bad_cases:
            with self.subTest(rule=expected_rule, sample=sample):
                found = check_markdownlint(sample, "synthetic.md")
                self.assertTrue(
                    any(expected_rule in item for item in found),
                    f"Expected {expected_rule} in {found!r} for sample:\n{sample!r}",
                )

    def test_repository_relative_links_and_anchors_resolve(self) -> None:
        violations = check_relative_links(REPO_ROOT)
        self.assertEqual(violations, [], "\n".join(violations))

    def test_relative_link_detector_catches_broken_paths_and_anchors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir) / "repo"
            repo.mkdir()
            (repo / "outside.txt").write_text("in repo\n", encoding="utf-8")
            (Path(tmp_dir) / "secret.md").write_text("# Outside\n", encoding="utf-8")

            guide = repo / "docs" / "guide.md"
            guide.parent.mkdir(parents=True)
            guide.write_text(
                "# Guide Overview\n\n"
                "## Step 1: `Parse` & Verify (16)\n\n"
                "## Stringified atlas_doc_format Envelopes\n\n"
                "### Example\n\n"
                "## Step 2\n\n"
                "### Example\n",
                encoding="utf-8",
            )

            valid_doc = repo / "docs" / "valid.md"
            valid_doc.write_text(
                "# Valid Links\n\n"
                "- [Same file](#valid-links)\n"
                "- [Guide anchor](./guide.md#step-1-parse--verify-16)\n"
                "- [Intraword underscore](./guide.md#stringified-atlas_doc_format-envelopes)\n"
                "- [Duplicate heading slug](./guide.md#example-1)\n"
                "- [External](https://example.com/docs)\n"
                "- [Mail](mailto:team@example.com)\n"
                "- Inline `[ignored](./nope.md)` span\n\n"
                "```markdown\n"
                "[also ignored](./missing-in-fence.md)\n"
                "```\n",
                encoding="utf-8",
            )
            self.assertEqual(check_relative_links(repo), [])

            broken_doc = repo / "docs" / "broken.md"
            broken_doc.write_text(
                "# Broken Links\n\n"
                "- [Missing file](./missing.md)\n"
                "- [Bad local anchor](#no-such-anchor)\n"
                "- [Bad remote anchor](./guide.md#missing-section)\n"
                "- [Escapes root](../../secret.md)\n"
                "- [![Badge](../outside.txt)](./missing-outer-badge.md)\n\n"
                "[bad-ref]: ./missing-ref.md\n",
                encoding="utf-8",
            )
            errs = check_relative_links(repo)
            self.assertEqual(len(errs), 6, "\n".join(errs))
            self.assertTrue(any("missing.md" in e for e in errs))
            self.assertTrue(any("#no-such-anchor" in e for e in errs))
            self.assertTrue(any("#missing-section" in e for e in errs))
            self.assertTrue(any("escapes repository root" in e for e in errs))
            self.assertTrue(any("missing-outer-badge.md" in e for e in errs))
            self.assertTrue(any("missing-ref.md" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
