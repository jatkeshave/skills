#!/usr/bin/env python3
"""Scaffold a new agentskills.io skill from templates/SKILL.md.tmpl.

Stdlib-only Python 3.12+ CLI.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib_frontmatter import (
    DEFAULT_AUTHOR,
    DEFAULT_LICENSE,
    NAME_RE,
    SEMVER_RE,
    default_repo_root,
    yaml_quote,
)

MAX_NAME_LEN = 64
MAX_DESC_LEN = 1024


def _escape_inside_dquotes(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", " ")
        .replace("\r", " ")
        .strip()
    )


def _title_from_slug(slug: str) -> str:
    return " ".join(part.capitalize() for part in slug.split("-"))


def _find_template(root: Path) -> Path:
    candidate = root / "templates" / "SKILL.md.tmpl"
    if candidate.is_file():
        return candidate
    fallback = default_repo_root() / "templates" / "SKILL.md.tmpl"
    if fallback.is_file():
        return fallback
    raise FileNotFoundError("templates/SKILL.md.tmpl was not found.")


def _find_script(root: Path, name: str) -> Path:
    candidate = root / "scripts" / name
    if candidate.is_file():
        return candidate
    return default_repo_root() / "scripts" / name


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Scaffold a new portable agent skill under skills/<name>/."
    )
    parser.add_argument("name", help="Skill directory and frontmatter name (kebab-case).")
    parser.add_argument(
        "--description",
        required=True,
        help="Skill trigger description (start with 'Use when ...').",
    )
    parser.add_argument("--category", default="general", help="Skill category metadata value.")
    parser.add_argument("--license", default=DEFAULT_LICENSE, help="SPDX license identifier.")
    parser.add_argument("--author", default=DEFAULT_AUTHOR, help="Author metadata value.")
    parser.add_argument("--version", default="0.1.0", help="Initial SemVer version.")
    parser.add_argument("--tags", default="", help="Comma-separated tags metadata value.")
    parser.add_argument(
        "--with-scripts", action="store_true", help="Create skills/<name>/scripts/.gitkeep."
    )
    parser.add_argument(
        "--with-references",
        action="store_true",
        help="Create skills/<name>/references/.gitkeep.",
    )
    parser.add_argument(
        "--with-assets", action="store_true", help="Create skills/<name>/assets/.gitkeep."
    )
    parser.add_argument(
        "--no-sync",
        action="store_true",
        help="Skip running sync-catalog.py (also skips manifest validation).",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Repository root path (defaults to parent of scripts/).",
    )
    args = parser.parse_args(argv)

    root = (args.root or default_repo_root()).resolve()
    name: str = args.name.strip()
    description: str = " ".join(args.description.split())

    if len(name) < 1 or len(name) > MAX_NAME_LEN or not NAME_RE.match(name):
        print(
            f"ERROR: Invalid skill name {name!r}. Use 1-64 chars matching ^[a-z0-9]+(-[a-z0-9]+)*$.",
            file=sys.stderr,
        )
        return 1

    if not description:
        print("ERROR: --description must be non-empty.", file=sys.stderr)
        return 1
    if len(description) > MAX_DESC_LEN:
        print(
            f"ERROR: --description length {len(description)} exceeds {MAX_DESC_LEN} characters.",
            file=sys.stderr,
        )
        return 1
    if "use when" not in description.lower():
        print("WARN: Description should include 'Use when' to state the trigger clearly.")

    if not SEMVER_RE.match(args.version):
        print(
            f"ERROR: Invalid SemVer version {args.version!r}. Expected MAJOR.MINOR.PATCH.",
            file=sys.stderr,
        )
        return 1

    skill_dir = root / "skills" / name
    if skill_dir.exists():
        print(f"ERROR: Skill directory already exists: {skill_dir}", file=sys.stderr)
        return 1

    try:
        template_text = _find_template(root).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    license_val = args.license.strip() or DEFAULT_LICENSE
    if any(ch in license_val for ch in (":", "#", '"', "'", "\n")):
        license_rendered = yaml_quote(license_val)
    else:
        license_rendered = license_val

    rendered = (
        template_text.replace("{{NAME}}", name)
        .replace("{{DESCRIPTION}}", yaml_quote(description))
        .replace("{{LICENSE}}", license_rendered)
        .replace("{{VERSION}}", _escape_inside_dquotes(args.version))
        .replace("{{AUTHOR}}", _escape_inside_dquotes(args.author))
        .replace("{{CATEGORY}}", _escape_inside_dquotes(args.category))
        .replace("{{TAGS}}", _escape_inside_dquotes(args.tags))
        .replace("{{TITLE}}", _title_from_slug(name))
    )

    skill_dir.mkdir(parents=True, exist_ok=False)
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text(rendered, encoding="utf-8")
    print(f"Created {skill_md}")

    for flag, subdir in (
        (args.with_scripts, "scripts"),
        (args.with_references, "references"),
        (args.with_assets, "assets"),
    ):
        if flag:
            sub_path = skill_dir / subdir
            sub_path.mkdir(parents=True, exist_ok=True)
            keep_file = sub_path / ".gitkeep"
            keep_file.write_text("", encoding="utf-8")
            print(f"Created {keep_file}")

    if not args.no_sync:
        sync_script = _find_script(root, "sync-catalog.py")
        sync_proc = subprocess.run(
            [sys.executable, str(sync_script), "--root", str(root)],
            check=False,
        )
        if sync_proc.returncode != 0:
            return sync_proc.returncode

    validate_script = _find_script(root, "validate-skills.py")
    val_cmd = [
        sys.executable,
        str(validate_script),
        "--root",
        str(root),
        "--skill",
        name,
    ]
    if args.no_sync:
        val_cmd.append("--skip-manifests")
    val_proc = subprocess.run(val_cmd, check=False)
    return val_proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
