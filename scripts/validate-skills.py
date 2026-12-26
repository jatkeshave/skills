#!/usr/bin/env python3
"""Validate agentskills.io skills, relative links, manifests, and STE-100 prose.

Stdlib-only Python 3.12+ CLI.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.parse
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib_frontmatter import (
    ALLOWED_FRONTMATTER_KEYS,
    NAME_RE,
    SEMVER_RE,
    FrontmatterError,
    default_repo_root,
    parse_skill_file,
)

MAX_NAME_LEN = 64
MAX_DESC_LEN = 1024
MAX_COMPAT_LEN = 500
MAX_BODY_LINES_WARN = 500

MANIFEST_SPECS: dict[str, tuple[str, ...]] = {
    ".agents/skills.json": ("entries",),
    ".agents/plugins/marketplace.json": ("name", "plugins"),
    ".antigravity-plugin/plugin.json": ("name", "version", "description"),
    ".claude-plugin/plugin.json": ("name", "version", "description"),
    ".claude-plugin/marketplace.json": ("name", "owner", "plugins"),
    ".cursor-plugin/plugin.json": ("name", "version", "description"),
    ".cursor-plugin/marketplace.json": ("plugins",),
    "gemini-extension.json": ("name", "version", "description"),
    "opencode.json": ("skills",),
}

FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
INLINE_CODE_RE = re.compile(r"`+[^`]*`+")
MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(\s*(<[^>]+>|[^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\s*\)")
URL_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


@dataclass
class Issue:
    severity: str  # "error" | "warning"
    file: str
    rule: str
    message: str
    line: int | None = None


@dataclass
class SkillResult:
    name: str
    path: str
    frontmatter_ok: bool = True
    links_ok: bool = True
    ste_hard: int = 0
    ste_advisory: int = 0
    body_lines: int = 0
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0


def _rel_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _escape_gha_value(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _emit_gha_annotation(issue: Issue) -> None:
    level = "error" if issue.severity == "error" else "warning"
    props = [f"file={_escape_gha_value(issue.file)}"]
    if issue.line is not None and issue.line > 0:
        props.append(f"line={issue.line}")
    props.append(f"title={_escape_gha_value(issue.rule)}")
    msg = _escape_gha_value(issue.message)
    print(f"::{level} {','.join(props)}::{msg}", file=sys.stderr)


def _iter_prose_lines_without_code(body: str, start_line: int) -> list[tuple[int, str]]:
    """Return (line_no, line_text) pairs with fenced code blocks and inline code masked."""
    result: list[tuple[int, str]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    for offset, line in enumerate(body.split("\n")):
        line_no = start_line + offset
        fence_match = FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                continue
            if marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
                continue
        if in_fence:
            continue
        cleaned = INLINE_CODE_RE.sub("", line)
        result.append((line_no, cleaned))
    return result


def _validate_links(skill_dir: Path, body: str, start_line: int, rel_file: str) -> list[Issue]:
    issues: list[Issue] = []
    skill_root = skill_dir.resolve()

    for line_no, line in _iter_prose_lines_without_code(body, start_line):
        for match in MD_LINK_RE.finditer(line):
            raw_target = match.group(1).strip()
            if raw_target.startswith("<") and raw_target.endswith(">"):
                raw_target = raw_target[1:-1].strip()
            if not raw_target or raw_target.startswith("#"):
                continue
            if raw_target.startswith("//") or URL_SCHEME_RE.match(raw_target):
                continue

            target_path = raw_target.split("#", 1)[0].split("?", 1)[0]
            if not target_path:
                continue
            target_path = urllib.parse.unquote(target_path)

            resolved = (skill_dir / target_path).resolve()
            try:
                resolved.relative_to(skill_root)
            except ValueError:
                issues.append(
                    Issue(
                        severity="error",
                        file=rel_file,
                        line=line_no,
                        rule="link-escape",
                        message=f"Relative link {raw_target!r} escapes the skill directory.",
                    )
                )
                continue

            if not resolved.exists():
                issues.append(
                    Issue(
                        severity="error",
                        file=rel_file,
                        line=line_no,
                        rule="broken-link",
                        message=f"Relative link target does not exist: {raw_target!r}.",
                    )
                )
    return issues


def _validate_frontmatter(
    data: dict[str, Any], skill_dir: Path, rel_file: str
) -> tuple[list[Issue], list[Issue]]:
    errors: list[Issue] = []
    warnings: list[Issue] = []

    unknown_keys = sorted(set(data.keys()) - ALLOWED_FRONTMATTER_KEYS)
    if unknown_keys:
        errors.append(
            Issue(
                severity="error",
                file=rel_file,
                rule="frontmatter-keys",
                message=f"Unexpected frontmatter keys: {', '.join(unknown_keys)}.",
            )
        )

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append(
            Issue(
                severity="error",
                file=rel_file,
                rule="name-required",
                message="Frontmatter key 'name' is required and must be a non-empty string.",
            )
        )
    else:
        if len(name) > MAX_NAME_LEN:
            errors.append(
                Issue(
                    severity="error",
                    file=rel_file,
                    rule="name-length",
                    message=f"Skill name length {len(name)} exceeds maximum of {MAX_NAME_LEN}.",
                )
            )
        if not NAME_RE.match(name):
            errors.append(
                Issue(
                    severity="error",
                    file=rel_file,
                    rule="name-format",
                    message=(
                        f"Skill name {name!r} must match ^[a-z0-9]+(-[a-z0-9]+)*$."
                    ),
                )
            )
        if name != skill_dir.name:
            errors.append(
                Issue(
                    severity="error",
                    file=rel_file,
                    rule="name-mismatch",
                    message=(
                        f"Skill name {name!r} does not match directory name {skill_dir.name!r}."
                    ),
                )
            )

    desc = data.get("description")
    if not isinstance(desc, str) or not desc.strip():
        errors.append(
            Issue(
                severity="error",
                file=rel_file,
                rule="description-required",
                message="Frontmatter key 'description' is required and must be a non-empty string.",
            )
        )
    else:
        if len(desc) > MAX_DESC_LEN:
            errors.append(
                Issue(
                    severity="error",
                    file=rel_file,
                    rule="description-length",
                    message=f"Description length {len(desc)} exceeds maximum of {MAX_DESC_LEN}.",
                )
            )
        if "use when" not in desc.lower():
            warnings.append(
                Issue(
                    severity="warning",
                    file=rel_file,
                    rule="description-trigger",
                    message="Description should include 'Use when' to state when to trigger the skill.",
                )
            )

    if "license" in data and not isinstance(data["license"], str):
        errors.append(
            Issue(
                severity="error",
                file=rel_file,
                rule="license-type",
                message="Frontmatter key 'license' must be a string.",
            )
        )

    if "compatibility" in data:
        compat = data["compatibility"]
        if not isinstance(compat, str):
            errors.append(
                Issue(
                    severity="error",
                    file=rel_file,
                    rule="compatibility-type",
                    message="Frontmatter key 'compatibility' must be a string.",
                )
            )
        elif len(compat) > MAX_COMPAT_LEN:
            errors.append(
                Issue(
                    severity="error",
                    file=rel_file,
                    rule="compatibility-length",
                    message=(
                        f"Compatibility length {len(compat)} exceeds maximum of {MAX_COMPAT_LEN}."
                    ),
                )
            )

    if "allowed-tools" in data and not isinstance(data["allowed-tools"], str):
        errors.append(
            Issue(
                severity="error",
                file=rel_file,
                rule="allowed-tools-type",
                message="Frontmatter key 'allowed-tools' must be a string.",
            )
        )

    if "metadata" in data:
        meta = data["metadata"]
        if not isinstance(meta, dict):
            errors.append(
                Issue(
                    severity="error",
                    file=rel_file,
                    rule="metadata-type",
                    message="Frontmatter key 'metadata' must be a string-to-string map.",
                )
            )
        else:
            for mk, mv in meta.items():
                if not isinstance(mk, str) or not isinstance(mv, str):
                    errors.append(
                        Issue(
                            severity="error",
                            file=rel_file,
                            rule="metadata-entry-type",
                            message=f"Metadata entry {mk!r} must map a string key to a string value.",
                        )
                    )
            version = meta.get("version")
            if isinstance(version, str) and version and not SEMVER_RE.match(version):
                errors.append(
                    Issue(
                        severity="error",
                        file=rel_file,
                        rule="metadata-version",
                        message=(
                            f"metadata.version {version!r} must follow SemVer (MAJOR.MINOR.PATCH)."
                        ),
                    )
                )

    return errors, warnings


def _validate_manifests(root: Path) -> list[Issue]:
    issues: list[Issue] = []
    for rel_manifest, required_keys in MANIFEST_SPECS.items():
        manifest_path = root / rel_manifest
        if not manifest_path.is_file():
            issues.append(
                Issue(
                    severity="error",
                    file=rel_manifest,
                    rule="manifest-missing",
                    message=f"Required manifest file is missing: {rel_manifest}.",
                )
            )
            continue
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            issues.append(
                Issue(
                    severity="error",
                    file=rel_manifest,
                    rule="manifest-json",
                    message=f"Invalid JSON in {rel_manifest}: {exc}",
                )
            )
            continue

        if not isinstance(payload, dict):
            issues.append(
                Issue(
                    severity="error",
                    file=rel_manifest,
                    rule="manifest-root",
                    message=f"Manifest {rel_manifest} must contain a top-level JSON object.",
                )
            )
            continue

        for key in required_keys:
            if key not in payload or payload[key] is None:
                issues.append(
                    Issue(
                        severity="error",
                        file=rel_manifest,
                        rule="manifest-key",
                        message=f"Manifest {rel_manifest} is missing required key {key!r}.",
                    )
                )
                continue
            if key == "plugins":
                if not isinstance(payload[key], list) or not all(
                    isinstance(item, dict) for item in payload[key]
                ):
                    issues.append(
                        Issue(
                            severity="error",
                            file=rel_manifest,
                            rule="manifest-plugins",
                            message=f"Manifest {rel_manifest} key 'plugins' must be a list of objects.",
                        )
                    )
            elif key == "entries" and not isinstance(payload[key], list):
                issues.append(
                    Issue(
                        severity="error",
                        file=rel_manifest,
                        rule="manifest-entries",
                        message=f"Manifest {rel_manifest} key 'entries' must be a list.",
                    )
                )
    return issues


def _find_ste_linter(root: Path) -> Path | None:
    candidate = root / "scripts" / "vendor" / "ste-lint.py"
    if candidate.is_file():
        return candidate
    fallback = default_repo_root() / "scripts" / "vendor" / "ste-lint.py"
    if fallback.is_file():
        return fallback
    return None


def _run_ste_lint(
    root: Path, targets: list[Path]
) -> tuple[dict[str, tuple[int, int]], list[Issue]]:
    """Run vendored ste-lint.py --baseline 0 --json on target files.

    Returns (counts_by_rel_path, hard_error_issues).
    """
    counts: dict[str, tuple[int, int]] = {}
    errors: list[Issue] = []

    if not targets:
        return counts, errors

    linter = _find_ste_linter(root)
    if linter is None:
        errors.append(
            Issue(
                severity="error",
                file="scripts/vendor/ste-lint.py",
                rule="ste-lint-missing",
                message="Vendored ste-lint.py was not found.",
            )
        )
        return counts, errors

    cmd = [sys.executable, str(linter), "--baseline", "0", "--json", *[str(t) for t in targets]]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)

    if proc.returncode not in (0, 1):
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"
        errors.append(
            Issue(
                severity="error",
                file="scripts/vendor/ste-lint.py",
                rule="ste-lint-runtime",
                message=f"ste-lint.py failed to execute: {detail}",
            )
        )
        return counts, errors

    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        errors.append(
            Issue(
                severity="error",
                file="scripts/vendor/ste-lint.py",
                rule="ste-lint-json",
                message=f"Could not parse JSON output from ste-lint.py: {exc}",
            )
        )
        return counts, errors

    violations = report.get("violations", [])
    per_file: dict[str, list[int]] = {}
    for target in targets:
        per_file[_rel_path(target, root)] = [0, 0]

    for v in violations:
        v_file = _rel_path(Path(v.get("file", "")), root)
        level = v.get("level", "")
        line = v.get("line")
        rule = v.get("rule", "ste-lint")
        match_txt = v.get("match", "")
        msg = v.get("message", "STE-100 violation.")
        per_file.setdefault(v_file, [0, 0])

        if level == "advisory-free":
            per_file[v_file][0] += 1
            errors.append(
                Issue(
                    severity="error",
                    file=v_file,
                    line=line if isinstance(line, int) else None,
                    rule=f"ste:{rule}",
                    message=f"{msg} (matched: {match_txt!r})",
                )
            )
        else:
            per_file[v_file][1] += 1

    for path_key, pair in per_file.items():
        counts[path_key] = (pair[0], pair[1])
    return counts, errors


def _write_summary(
    summary_file: Path,
    skill_results: list[SkillResult],
    manifest_issues: list[Issue],
    agents_ste: tuple[int, int] | None,
    global_errors: list[Issue],
    skip_manifests: bool,
) -> None:
    lines: list[str] = [
        "## Skill Validation Summary",
        "",
        "| Skill | Frontmatter | Links | STE Hard | STE Advisory | Body Lines | Status |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    if not skill_results:
        lines.append("| _none_ | - | - | - | - | - | - |")
    else:
        for res in skill_results:
            fm = "PASS" if res.frontmatter_ok else "FAIL"
            lk = "PASS" if res.links_ok else "FAIL"
            status = "PASS" if res.ok else "FAIL"
            lines.append(
                f"| `{res.name}` | {fm} | {lk} | {res.ste_hard} | {res.ste_advisory} | {res.body_lines} | {status} |"
            )

    lines.append("")
    if not skip_manifests:
        m_status = "PASS" if not manifest_issues else f"FAIL ({len(manifest_issues)} issues)"
        lines.append(f"- **Manifests:** {m_status}")
    else:
        lines.append("- **Manifests:** SKIPPED")

    if agents_ste is not None:
        a_hard, a_adv = agents_ste
        a_status = "PASS" if a_hard == 0 else f"FAIL ({a_hard} hard)"
        lines.append(f"- **AGENTS.md STE-100:** {a_status} ({a_adv} advisory)")

    if global_errors:
        lines.append("")
        lines.append("### Repository Errors")
        for issue in global_errors:
            lines.append(f"- `{issue.file}` ({issue.rule}): {issue.message}")

    lines.append("")
    summary_file.parent.mkdir(parents=True, exist_ok=True)
    summary_file.write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate agentskills.io skills, relative links, manifests, and STE-100 prose."
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit validation report as JSON to stdout.",
    )
    parser.add_argument(
        "--summary-file",
        type=Path,
        default=None,
        help="Write a Markdown validation summary table to PATH.",
    )
    parser.add_argument(
        "--skip-manifests",
        action="store_true",
        help="Skip JSON manifest validation.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Repository root path (defaults to parent of scripts/).",
    )
    parser.add_argument(
        "--skill",
        default=None,
        help="Validate only a single skill directory name under skills/.",
    )
    args = parser.parse_args(argv)

    root = (args.root or default_repo_root()).resolve()
    skills_dir = root / "skills"

    global_errors: list[Issue] = []
    global_warnings: list[Issue] = []
    skill_results: list[SkillResult] = []
    ste_targets: list[Path] = []
    skill_by_rel: dict[str, SkillResult] = {}

    # 1. Reject root SKILL.md
    if (root / "SKILL.md").exists():
        global_errors.append(
            Issue(
                severity="error",
                file="SKILL.md",
                rule="root-skill-md",
                message="Do not place SKILL.md at the repository root in a multi-skill repository.",
            )
        )

    # 2. Discover skills/<dir>/SKILL.md and reject nested SKILL.md
    discovered: list[Path] = []
    if skills_dir.is_dir():
        for candidate in sorted(skills_dir.rglob("SKILL.md")):
            rel = candidate.relative_to(skills_dir)
            if len(rel.parts) != 2:
                global_errors.append(
                    Issue(
                        severity="error",
                        file=_rel_path(candidate, root),
                        rule="nested-skill-md",
                        message=(
                            "Skills must live at skills/<skill-name>/SKILL.md (one level deep)."
                        ),
                    )
                )
                continue
            if args.skill and rel.parts[0] != args.skill:
                continue
            discovered.append(candidate)

    if args.skill and not discovered:
        global_errors.append(
            Issue(
                severity="error",
                file=f"skills/{args.skill}/SKILL.md",
                rule="skill-not-found",
                message=f"Skill {args.skill!r} was not found under skills/.",
            )
        )

    # 3. Validate each discovered skill
    for skill_md in discovered:
        skill_dir = skill_md.parent
        rel_file = _rel_path(skill_md, root)
        res = SkillResult(name=skill_dir.name, path=_rel_path(skill_dir, root))
        skill_results.append(res)
        skill_by_rel[rel_file] = res

        try:
            data, body, body_start_line = parse_skill_file(skill_md)
        except (OSError, UnicodeDecodeError, FrontmatterError) as exc:
            res.frontmatter_ok = False
            res.errors.append(
                Issue(
                    severity="error",
                    file=rel_file,
                    rule="frontmatter-parse",
                    message=str(exc),
                )
            )
            continue

        fm_errors, fm_warnings = _validate_frontmatter(data, skill_dir, rel_file)
        if fm_errors:
            res.frontmatter_ok = False
        res.errors.extend(fm_errors)
        res.warnings.extend(fm_warnings)

        body_lines = len(body.split("\n")) if body else 0
        res.body_lines = body_lines
        if body_lines > MAX_BODY_LINES_WARN:
            res.warnings.append(
                Issue(
                    severity="warning",
                    file=rel_file,
                    rule="body-length",
                    message=(
                        f"SKILL.md body has {body_lines} lines (recommended maximum: {MAX_BODY_LINES_WARN})."
                    ),
                )
            )

        link_issues = _validate_links(skill_dir, body, body_start_line, rel_file)
        if link_issues:
            res.links_ok = False
        res.errors.extend(link_issues)

        ste_targets.append(skill_md)

    # 4. Include AGENTS.md in STE-100 check (unless validating a single skill)
    agents_md = root / "AGENTS.md"
    agents_rel: str | None = None
    if not args.skill and agents_md.is_file():
        agents_rel = _rel_path(agents_md, root)
        ste_targets.append(agents_md)

    ste_counts, ste_errors = _run_ste_lint(root, ste_targets)
    agents_ste: tuple[int, int] | None = None
    if agents_rel is not None:
        agents_ste = ste_counts.get(agents_rel, (0, 0))

    for path_key, (hard_cnt, adv_cnt) in ste_counts.items():
        if path_key in skill_by_rel:
            skill_by_rel[path_key].ste_hard = hard_cnt
            skill_by_rel[path_key].ste_advisory = adv_cnt

    for err in ste_errors:
        if err.file in skill_by_rel:
            skill_by_rel[err.file].errors.append(err)
        else:
            global_errors.append(err)

    # 5. Validate multi-agent manifests
    manifest_issues: list[Issue] = []
    if not args.skip_manifests:
        manifest_issues = _validate_manifests(root)
        global_errors.extend(manifest_issues)

    all_errors: list[Issue] = list(global_errors)
    all_warnings: list[Issue] = list(global_warnings)
    for res in skill_results:
        all_errors.extend(res.errors)
        all_warnings.extend(res.warnings)

    if os.environ.get("GITHUB_ACTIONS") == "true":
        for issue in all_errors:
            _emit_gha_annotation(issue)
        for issue in all_warnings:
            _emit_gha_annotation(issue)

    if args.summary_file is not None:
        _write_summary(
            args.summary_file,
            skill_results,
            manifest_issues,
            agents_ste,
            [e for e in global_errors if e not in manifest_issues],
            args.skip_manifests,
        )

    ok = len(all_errors) == 0
    if args.json:
        report = {
            "ok": ok,
            "root": root.as_posix(),
            "skills": [
                {
                    **asdict(res),
                    "ok": res.ok,
                }
                for res in skill_results
            ],
            "manifests_checked": not args.skip_manifests,
            "agents_md_ste": (
                {"hard": agents_ste[0], "advisory": agents_ste[1]}
                if agents_ste is not None
                else None
            ),
            "error_count": len(all_errors),
            "warning_count": len(all_warnings),
            "errors": [asdict(e) for e in all_errors],
            "warnings": [asdict(w) for w in all_warnings],
        }
        print(json.dumps(report, indent=2))
    else:
        for res in skill_results:
            status = "PASS" if res.ok else "FAIL"
            print(
                f"[{status}] {res.path} "
                f"(lines={res.body_lines}, ste_hard={res.ste_hard}, ste_advisory={res.ste_advisory})"
            )
            for err in res.errors:
                loc = f":{err.line}" if err.line else ""
                print(f"  ERROR {err.file}{loc} [{err.rule}] {err.message}")
            for warn in res.warnings:
                loc = f":{warn.line}" if warn.line else ""
                print(f"  WARN  {warn.file}{loc} [{warn.rule}] {warn.message}")

        for err in global_errors:
            loc = f":{err.line}" if err.line else ""
            print(f"  ERROR {err.file}{loc} [{err.rule}] {err.message}")
        for warn in global_warnings:
            loc = f":{warn.line}" if warn.line else ""
            print(f"  WARN  {warn.file}{loc} [{warn.rule}] {warn.message}")

        if ok:
            print(
                f"Validation passed: {len(skill_results)} skill(s), "
                f"{len(all_warnings)} warning(s)."
            )
        else:
            print(
                f"Validation failed: {len(all_errors)} error(s), "
                f"{len(all_warnings)} warning(s)."
            )

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
