#!/usr/bin/env python3
"""Print a skill's SemVer metadata.version, or a normalized fallback version.

Stdlib-only Python 3.12+ CLI.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib_frontmatter import SEMVER_RE, FrontmatterError, parse_skill_file

DEFAULT_FALLBACK = "0.1.0"


def normalize_fallback(raw: str) -> str:
    """Strip an optional leading 'v' and return a valid SemVer string or 0.1.0."""
    candidate = raw.strip()
    if candidate.startswith("v"):
        candidate = candidate[1:]
    if SEMVER_RE.match(candidate):
        return candidate
    return DEFAULT_FALLBACK


def get_skill_version(skill_md: Path, fallback: str = DEFAULT_FALLBACK) -> str:
    """Read metadata.version from skill_md, falling back if missing or invalid."""
    normalized_fallback = normalize_fallback(fallback)
    data, _body, _start = parse_skill_file(skill_md)
    meta = data.get("metadata")
    if isinstance(meta, dict):
        version = meta.get("version")
        if isinstance(version, str) and version and SEMVER_RE.match(version):
            return version
    return normalized_fallback


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read metadata.version from a SKILL.md file with a SemVer fallback."
    )
    parser.add_argument(
        "skill_md_path",
        type=Path,
        help="Path to the SKILL.md file.",
    )
    parser.add_argument(
        "--fallback",
        default=DEFAULT_FALLBACK,
        help=f"Fallback version if metadata.version is missing or invalid (default: {DEFAULT_FALLBACK}).",
    )
    args = parser.parse_args(argv)

    try:
        version = get_skill_version(args.skill_md_path, fallback=args.fallback)
    except (OSError, UnicodeDecodeError, FrontmatterError) as exc:
        print(f"ERROR: Could not read skill version from {args.skill_md_path}: {exc}", file=sys.stderr)
        return 1

    print(version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
