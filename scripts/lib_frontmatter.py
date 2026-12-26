"""Shared stdlib-only YAML frontmatter parser and repository constants.

Supports the subset of YAML used by portable agentskills.io SKILL.md files:
- Single-line unquoted and quoted strings (single or double quotes)
- Folded and literal block scalars (>, >-, >+, |, |-, |+)
- One-level nested maps of string keys to string values (for metadata:)
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

REPO_OWNER = "jatkeshave"
REPO_NAME = "skills"
REPO_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}"
DEFAULT_AUTHOR = "Keshav Jat"
DEFAULT_LICENSE = "MIT"
CATALOG_SCHEMA_VERSION = 1

CATALOG_START_MARKER = "<!-- SKILLS:START -->"
CATALOG_END_MARKER = "<!-- SKILLS:END -->"

MARKETPLACE_FILES = (
    ".claude-plugin/marketplace.json",
    ".cursor-plugin/marketplace.json",
    ".agents/plugins/marketplace.json",
)

ALLOWED_FRONTMATTER_KEYS = frozenset(
    {
        "name",
        "description",
        "license",
        "compatibility",
        "metadata",
        "allowed-tools",
    }
)

NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+([+-][0-9A-Za-z.-]+)?$")
BLOCK_SCALAR_RE = re.compile(r"^([>|])([+-]?)(\d*)([+-]?)$")
KEY_VALUE_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:(.*)$")
QUOTED_KEY_VALUE_RE = re.compile(r"""^(['"])([^'"]+)\1\s*:(.*)$""")


class FrontmatterError(ValueError):
    """Raised when SKILL.md frontmatter cannot be parsed cleanly."""


def default_repo_root() -> Path:
    """Return the repository root directory relative to this script."""
    return Path(__file__).resolve().parent.parent


def _strip_inline_comment(raw: str) -> str:
    """Strip an unquoted trailing YAML comment (# ...) from a scalar value."""
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(raw):
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "#" and (idx == 0 or raw[idx - 1].isspace()):
                return raw[:idx].rstrip()
    return raw.rstrip()


def _unquote_scalar(value: str, line_no: int) -> str:
    """Unquote a single- or double-quoted YAML scalar string."""
    if value.startswith('"'):
        if len(value) < 2 or not value.endswith('"'):
            raise FrontmatterError(f"Line {line_no}: Unterminated double-quoted string.")
        inner = value[1:-1]
        escapes = {
            "n": "\n",
            "t": "\t",
            "r": "\r",
            "\\": "\\",
            '"': '"',
            "/": "/",
        }
        out: list[str] = []
        i = 0
        while i < len(inner):
            ch = inner[i]
            if ch == "\\":
                if i + 1 >= len(inner):
                    raise FrontmatterError(f"Line {line_no}: Trailing backslash in string.")
                nxt = inner[i + 1]
                if nxt in escapes:
                    out.append(escapes[nxt])
                    i += 2
                else:
                    raise FrontmatterError(
                        f"Line {line_no}: Unsupported escape sequence \\{nxt}."
                    )
            else:
                out.append(ch)
                i += 1
        return "".join(out)

    if value.startswith("'"):
        if len(value) < 2 or not value.endswith("'"):
            raise FrontmatterError(f"Line {line_no}: Unterminated single-quoted string.")
        return value[1:-1].replace("''", "'")

    return value


def _parse_key_value(line: str, line_no: int) -> tuple[str, str]:
    """Parse a 'key: value' mapping line and return (key, raw_value)."""
    match = QUOTED_KEY_VALUE_RE.match(line)
    if match:
        return match.group(2), match.group(3).strip()
    match = KEY_VALUE_RE.match(line)
    if match:
        return match.group(1), match.group(2).strip()
    raise FrontmatterError(f"Line {line_no}: Expected 'key: value', got {line!r}.")


def _consume_block_scalar(
    lines: list[str],
    start_idx: int,
    parent_indent: int,
    style: str,
    chomp: str,
    explicit_indent: int | None,
) -> tuple[str, int]:
    """Parse a YAML folded (>) or literal (|) block scalar."""
    collected: list[str | None] = []
    block_indent: int | None = (
        parent_indent + explicit_indent if explicit_indent is not None else None
    )
    idx = start_idx

    while idx < len(lines):
        raw = lines[idx]
        if raw.strip() == "":
            collected.append(None)
            idx += 1
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if indent <= parent_indent:
            break
        if block_indent is None:
            block_indent = indent
        elif indent < block_indent:
            break
        collected.append(raw[block_indent:])
        idx += 1

    trailing_blanks = 0
    while collected and collected[-1] is None:
        collected.pop()
        trailing_blanks += 1

    if style == "|":
        text_lines = ["" if item is None else item for item in collected]
        result = "\n".join(text_lines)
    else:
        paragraphs: list[str] = []
        current: list[str] = []
        for item in collected:
            if item is None:
                if current:
                    paragraphs.append(" ".join(current))
                    current = []
                paragraphs.append("")
            elif item.startswith((" ", "\t")):
                if current:
                    paragraphs.append(" ".join(current))
                    current = []
                paragraphs.append(item)
            else:
                current.append(item.strip())
        if current:
            paragraphs.append(" ".join(current))
        result = "\n".join(paragraphs)

    if not collected and trailing_blanks == 0:
        return "", idx

    if chomp == "-":
        return result, idx
    if chomp == "+":
        return result + ("\n" * (1 + trailing_blanks)), idx
    return result + "\n", idx


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str, int]:
    """Parse YAML frontmatter and return (data, body, body_start_line).

    body_start_line is 1-indexed. Raises FrontmatterError on malformed input.
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")

    if not lines or lines[0].rstrip() != "---":
        raise FrontmatterError("Line 1: Missing opening '---' frontmatter delimiter.")

    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].rstrip() in ("---", "..."):
            end_idx = idx
            break

    if end_idx is None:
        raise FrontmatterError("Missing closing '---' frontmatter delimiter.")

    fm_lines = lines[1:end_idx]
    data: dict[str, Any] = {}
    idx = 0

    while idx < len(fm_lines):
        raw = fm_lines[idx]
        line_no = idx + 2
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            idx += 1
            continue

        if raw[0] == "\t":
            raise FrontmatterError(f"Line {line_no}: Tabs are not allowed for indentation.")
        indent = len(raw) - len(raw.lstrip(" "))
        if indent != 0:
            raise FrontmatterError(
                f"Line {line_no}: Unexpected indentation at top level."
            )

        key, raw_val = _parse_key_value(raw, line_no)
        if key in data:
            raise FrontmatterError(f"Line {line_no}: Duplicate frontmatter key {key!r}.")

        val_no_comment = _strip_inline_comment(raw_val)
        block_match = BLOCK_SCALAR_RE.match(val_no_comment)

        if block_match:
            style = block_match.group(1)
            chomp = block_match.group(2) or block_match.group(4) or ""
            indent_str = block_match.group(3)
            explicit_indent = int(indent_str) if indent_str else None
            scalar, idx = _consume_block_scalar(
                fm_lines, idx + 1, 0, style, chomp, explicit_indent
            )
            # Trim a single trailing newline for folded/literal summaries if chomp default
            data[key] = scalar.rstrip("\n") if chomp == "" else scalar
            continue

        if val_no_comment == "":
            # Either a 1-level nested map (e.g. metadata:) or an empty scalar
            nested: dict[str, Any] = {}
            next_idx = idx + 1
            child_indent: int | None = None
            has_children = False

            while next_idx < len(fm_lines):
                nraw = fm_lines[next_idx]
                nline_no = next_idx + 2
                nstripped = nraw.strip()
                if not nstripped or nstripped.startswith("#"):
                    next_idx += 1
                    continue
                if nraw[0] == "\t":
                    raise FrontmatterError(
                        f"Line {nline_no}: Tabs are not allowed for indentation."
                    )
                nindent = len(nraw) - len(nraw.lstrip(" "))
                if nindent == 0:
                    break
                if nstripped.startswith("- "):
                    raise FrontmatterError(
                        f"Line {nline_no}: YAML lists are not supported under {key!r}."
                    )
                if child_indent is None:
                    child_indent = nindent
                elif nindent != child_indent:
                    raise FrontmatterError(
                        f"Line {nline_no}: Inconsistent indentation inside {key!r}."
                    )
                has_children = True
                nkey, nraw_val = _parse_key_value(nraw.lstrip(" "), nline_no)
                if nkey in nested:
                    raise FrontmatterError(
                        f"Line {nline_no}: Duplicate key {nkey!r} inside {key!r}."
                    )
                nval = _strip_inline_comment(nraw_val)
                nblock = BLOCK_SCALAR_RE.match(nval)
                if nblock:
                    nstyle = nblock.group(1)
                    nchomp = nblock.group(2) or nblock.group(4) or ""
                    nindent_str = nblock.group(3)
                    nexplicit = int(nindent_str) if nindent_str else None
                    nscalar, next_idx = _consume_block_scalar(
                        fm_lines, next_idx + 1, nindent, nstyle, nchomp, nexplicit
                    )
                    nested[nkey] = nscalar.rstrip("\n") if nchomp == "" else nscalar
                    continue
                if nval == "":
                    nested[nkey] = ""
                else:
                    nested[nkey] = _unquote_scalar(nval, nline_no)
                next_idx += 1

            data[key] = nested if has_children else ""
            idx = next_idx
            continue

        if val_no_comment.startswith(("[", "{")):
            raise FrontmatterError(
                f"Line {line_no}: Flow collections are not supported for key {key!r}; use a block map or string."
            )

        data[key] = _unquote_scalar(val_no_comment, line_no)
        idx += 1

    body = "\n".join(lines[end_idx + 1 :])
    body_start_line = end_idx + 2
    return data, body, body_start_line


def yaml_quote(value: str) -> str:
    """Safely format a string as a double-quoted YAML scalar."""
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def parse_skill_file(skill_md: Path) -> tuple[dict[str, Any], str, int]:
    """Read and parse a SKILL.md file."""
    text = skill_md.read_text(encoding="utf-8")
    return parse_frontmatter(text)
