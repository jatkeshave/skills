#!/usr/bin/env python3
"""Synchronize catalog.json, README.md catalog table, and marketplace manifests.

Stdlib-only Python 3.12+ CLI.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib_frontmatter import (
    CATALOG_END_MARKER,
    CATALOG_SCHEMA_VERSION,
    CATALOG_START_MARKER,
    MARKETPLACE_FILES,
    REPO_NAME,
    REPO_OWNER,
    REPO_URL,
    FrontmatterError,
    default_repo_root,
    parse_skill_file,
)


def _format_json(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def collect_skills(root: Path) -> list[dict[str, Any]]:
    """Scan skills/*/SKILL.md and return normalized catalog entries sorted by name."""
    skills_dir = root / "skills"
    entries: list[dict[str, Any]] = []
    if not skills_dir.is_dir():
        return entries

    for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
        dir_name = skill_md.parent.name
        data, _body, _start = parse_skill_file(skill_md)
        name = str(data.get("name") or dir_name).strip()
        description = " ".join(str(data.get("description") or "").split())
        license_val = str(data.get("license") or "").strip()
        compat_val = str(data.get("compatibility") or "").strip()
        raw_meta = data.get("metadata")
        metadata: dict[str, str] = {}
        if isinstance(raw_meta, dict):
            for key, value in raw_meta.items():
                metadata[str(key)] = str(value)

        entries.append(
            {
                "name": name,
                "description": description,
                "license": license_val,
                "compatibility": compat_val,
                "metadata": metadata,
                "path": f"skills/{dir_name}",
            }
        )

    entries.sort(key=lambda item: item["name"])
    return entries


def build_catalog(skills: list[dict[str, Any]]) -> dict[str, Any]:
    """Build catalog.json payload matching the repository schema."""
    return {
        "schemaVersion": CATALOG_SCHEMA_VERSION,
        "repository": REPO_URL,
        "owner": REPO_OWNER,
        "repo": REPO_NAME,
        "skills": skills,
    }


def _escape_md_cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def render_readme_table(skills: list[dict[str, Any]]) -> str:
    """Render the Markdown table placed between SKILLS:START and SKILLS:END."""
    if not skills:
        return "_No skills published yet._"

    lines = [
        "| Skill | Description | Category | Version |",
        "| --- | --- | --- | --- |",
    ]
    for skill in skills:
        name = _escape_md_cell(skill["name"])
        desc = _escape_md_cell(skill["description"])
        meta = skill.get("metadata") or {}
        category = _escape_md_cell(str(meta.get("category") or "general"))
        version = _escape_md_cell(str(meta.get("version") or "0.0.0"))
        path = f"{skill['path']}/SKILL.md"
        lines.append(f"| [`{name}`]({path}) | {desc} | `{category}` | `{version}` |")
    return "\n".join(lines)


def update_readme_text(readme_text: str, table_md: str) -> str:
    """Replace content between SKILLS:START and SKILLS:END markers."""
    start_idx = readme_text.find(CATALOG_START_MARKER)
    end_idx = readme_text.find(CATALOG_END_MARKER)
    if start_idx == -1 or end_idx == -1 or end_idx < start_idx:
        raise ValueError(
            f"README.md must contain {CATALOG_START_MARKER} followed by {CATALOG_END_MARKER}."
        )
    before = readme_text[: start_idx + len(CATALOG_START_MARKER)]
    after = readme_text[end_idx:]
    return f"{before}\n\n{table_md}\n\n{after}"


def _update_marketplace(path: Path, skill_refs: list[str]) -> str:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"{path} must contain a JSON object.")
    plugins = payload.get("plugins")
    if not isinstance(plugins, list) or not plugins or not isinstance(plugins[0], dict):
        raise ValueError(f"{path} must contain a non-empty 'plugins' array of objects.")
    plugins[0]["skills"] = list(skill_refs)
    return _format_json(payload)


def sync(root: Path, check_only: bool) -> int:
    try:
        skills = collect_skills(root)
    except (OSError, UnicodeDecodeError, FrontmatterError) as exc:
        print(f"ERROR: Failed to parse SKILL.md files: {exc}", file=sys.stderr)
        return 1

    skill_refs = sorted(f"./{skill['path']}" for skill in skills)
    updates: list[tuple[Path, str]] = []

    # 1. catalog.json
    catalog_path = root / "catalog.json"
    updates.append((catalog_path, _format_json(build_catalog(skills))))

    # 2. README.md
    readme_path = root / "README.md"
    if not readme_path.is_file():
        print(f"ERROR: Missing required file {readme_path}.", file=sys.stderr)
        return 1
    try:
        readme_old = readme_path.read_text(encoding="utf-8")
        readme_new = update_readme_text(readme_old, render_readme_table(skills))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    updates.append((readme_path, readme_new))

    # 3. Marketplace manifests
    for rel_marketplace in MARKETPLACE_FILES:
        mp_path = root / rel_marketplace
        if not mp_path.is_file():
            print(f"ERROR: Missing required marketplace file {rel_marketplace}.", file=sys.stderr)
            return 1
        try:
            mp_new = _update_marketplace(mp_path, skill_refs)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
            print(f"ERROR: Failed to update {rel_marketplace}: {exc}", file=sys.stderr)
            return 1
        updates.append((mp_path, mp_new))

    drifted: list[str] = []
    updated: list[str] = []

    for path, new_content in updates:
        rel = path.relative_to(root).as_posix()
        current_content: str | None = None
        if path.is_file():
            current_content = path.read_text(encoding="utf-8")
        if current_content != new_content:
            drifted.append(rel)
            if not check_only:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(new_content, encoding="utf-8")
                updated.append(rel)

    if check_only:
        if drifted:
            print("Catalog drift detected in:")
            for rel in drifted:
                print(f"  - {rel}")
            print("Run: python3 scripts/sync-catalog.py")
            return 1
        print(f"Catalog is in sync ({len(skills)} skill(s)).")
        return 0

    if updated:
        print(f"Synchronized {len(updated)} file(s) for {len(skills)} skill(s):")
        for rel in updated:
            print(f"  - {rel}")
    else:
        print(f"Already in sync ({len(skills)} skill(s)).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Synchronize catalog.json, README.md, and marketplace manifests from skills/*/SKILL.md."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check for drift and exit 1 without writing files.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Repository root path (defaults to parent of scripts/).",
    )
    args = parser.parse_args(argv)
    root = (args.root or default_repo_root()).resolve()
    return sync(root, check_only=args.check)


if __name__ == "__main__":
    raise SystemExit(main())
