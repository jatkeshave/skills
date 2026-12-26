"""Stdlib CLI unit tests for repository scripts under scripts/."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from lib_frontmatter import (  # noqa: E402
    CATALOG_END_MARKER,
    CATALOG_START_MARKER,
    MARKETPLACE_FILES,
    parse_skill_file,
)

STE_CLEAN_BODY = """# Demo Skill

Read the input file before you run the check.

## Procedure

1. Open the target directory.
2. Run the validation script.
3. Report each error clearly.
"""


def _run_script(script_name: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / script_name), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _write_skill(
    root: Path,
    dir_name: str,
    *,
    name: str | None = None,
    description: str = "Use when you run a demo task.",
    version: str = "1.0.0",
    category: str = "testing",
    license_val: str = "MIT",
    body: str = STE_CLEAN_BODY,
    extra_frontmatter: str = "",
) -> Path:
    skill_dir = root / "skills" / dir_name
    skill_dir.mkdir(parents=True, exist_ok=True)
    fm_name = dir_name if name is None else name
    lines = [
        "---",
        f"name: {fm_name}",
        f'description: "{description}"',
        f"license: {license_val}",
    ]
    if version is not None:
        lines.extend(
            [
                "metadata:",
                f'  version: "{version}"',
                '  author: "Test Author"',
                f'  category: "{category}"',
                '  tags: "demo,test"',
            ]
        )
    if extra_frontmatter:
        lines.append(extra_frontmatter)
    lines.extend(["---", "", body])
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text("\n".join(lines), encoding="utf-8")
    return skill_md


def _write_manifests(root: Path) -> None:
    manifest_payloads: dict[str, dict] = {
        ".agents/skills.json": {"entries": []},
        ".agents/plugins/marketplace.json": {
            "name": "test-skills",
            "plugins": [{"name": "test-skills", "skills": []}],
        },
        ".antigravity-plugin/plugin.json": {
            "name": "test-skills",
            "version": "1.0.0",
            "description": "Test plugin",
        },
        ".claude-plugin/plugin.json": {
            "name": "test-skills",
            "version": "1.0.0",
            "description": "Test plugin",
        },
        ".claude-plugin/marketplace.json": {
            "name": "test-skills",
            "owner": {"name": "Test Owner"},
            "plugins": [{"name": "test-skills", "skills": []}],
        },
        ".cursor-plugin/plugin.json": {
            "name": "test-skills",
            "version": "1.0.0",
            "description": "Test plugin",
        },
        ".cursor-plugin/marketplace.json": {
            "plugins": [{"name": "test-skills", "skills": []}],
        },
        "gemini-extension.json": {
            "name": "test-skills",
            "version": "1.0.0",
            "description": "Test extension",
        },
        "opencode.json": {"skills": []},
    }
    for rel_path, payload in manifest_payloads.items():
        path = root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _write_readme(root: Path, middle: str = "_placeholder_") -> Path:
    readme = root / "README.md"
    readme.write_text(
        f"# Header\n\nIntro stays intact.\n\n{CATALOG_START_MARKER}\n\n{middle}\n\n{CATALOG_END_MARKER}\n\nFooter stays intact.\n",
        encoding="utf-8",
    )
    return readme


class TestGetSkillVersion(unittest.TestCase):
    def test_valid_semver_metadata_version_overrides_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for ver in ("1.2.3", "0.2.0-rc.1", "2.0.0+build.5"):
                with self.subTest(ver=ver):
                    skill_md = _write_skill(root, "demo", version=ver)
                    proc = _run_script("get-skill-version.py", str(skill_md), "--fallback", "9.9.9")
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(proc.stdout.strip(), ver)

    def test_missing_or_invalid_metadata_version_uses_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = [
                ("no-meta", "---\nname: demo\ndescription: Use when testing.\n---\n"),
                ("empty-meta", "---\nname: demo\nmetadata:\n---\n"),
                ("no-ver", "---\nname: demo\nmetadata:\n  category: test\n---\n"),
                ("empty-ver", '---\nname: demo\nmetadata:\n  version: ""\n---\n'),
                ("v-ver", '---\nname: demo\nmetadata:\n  version: "v1.2.3"\n---\n'),
                ("short-ver", '---\nname: demo\nmetadata:\n  version: "1.2"\n---\n'),
                ("word-ver", '---\nname: demo\nmetadata:\n  version: "latest"\n---\n'),
            ]
            for label, content in cases:
                with self.subTest(label=label):
                    skill_md = root / f"{label}.md"
                    skill_md.write_text(content, encoding="utf-8")
                    default_proc = _run_script("get-skill-version.py", str(skill_md))
                    self.assertEqual(default_proc.returncode, 0, default_proc.stderr)
                    self.assertEqual(default_proc.stdout.strip(), "0.1.0")

                    custom_proc = _run_script("get-skill-version.py", str(skill_md), "--fallback", "2.4.6")
                    self.assertEqual(custom_proc.returncode, 0, custom_proc.stderr)
                    self.assertEqual(custom_proc.stdout.strip(), "2.4.6")

    def test_fallback_strips_single_leading_v_and_normalizes_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            skill_md = Path(tmp) / "SKILL.md"
            skill_md.write_text("---\nname: demo\n---\n", encoding="utf-8")
            cases = [
                ("v2.3.4", "2.3.4"),
                ("v2.3.4-alpha.1", "2.3.4-alpha.1"),
                ("v2.3.4+meta", "2.3.4+meta"),
                (" 3.0.1 ", "3.0.1"),
                ("vv1.2.3", "0.1.0"),
                ("V1.2.3", "0.1.0"),
                ("1.2", "0.1.0"),
                ("not-semver", "0.1.0"),
                ("", "0.1.0"),
            ]
            for fallback, expected in cases:
                with self.subTest(fallback=fallback):
                    proc = _run_script("get-skill-version.py", str(skill_md), "--fallback", fallback)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(proc.stdout.strip(), expected)

    def test_missing_file_directory_bad_utf8_and_malformed_frontmatter_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            missing = _run_script("get-skill-version.py", str(root / "missing.md"))
            self.assertEqual(missing.returncode, 1)
            self.assertIn("ERROR:", missing.stderr)

            is_dir = _run_script("get-skill-version.py", str(root))
            self.assertEqual(is_dir.returncode, 1)
            self.assertIn("ERROR:", is_dir.stderr)

            bad_utf8 = root / "bad_utf8.md"
            bad_utf8.write_bytes(b"\xff\xfe")
            utf8_proc = _run_script("get-skill-version.py", str(bad_utf8))
            self.assertEqual(utf8_proc.returncode, 1)
            self.assertIn("ERROR:", utf8_proc.stderr)

            malformed = root / "malformed.md"
            malformed.write_text("name: no-delimiters\n", encoding="utf-8")
            bad_fm = _run_script("get-skill-version.py", str(malformed))
            self.assertEqual(bad_fm.returncode, 1)
            self.assertIn("ERROR:", bad_fm.stderr)


class TestValidateSkills(unittest.TestCase):
    def test_valid_skill_passes_with_manifests_json_and_summary_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_manifests(root)
            ref_dir = root / "skills" / "demo-skill" / "references"
            ref_dir.mkdir(parents=True, exist_ok=True)
            (ref_dir / "guide.md").write_text("# Guide\n", encoding="utf-8")
            body = (
                STE_CLEAN_BODY
                + "\nRead [guide](./references/guide.md#top) and [ext](https://example.com).\n"
                + "```md\n[ignored](./missing-in-fence.md)\n```\n"
                + "Inline `[ignored](./missing-inline.md)` stays ignored.\n"
            )
            _write_skill(root, "demo-skill", body=body)
            summary = root / "out" / "summary.md"

            proc = _run_script(
                "validate-skills.py",
                "--root",
                str(root),
                "--json",
                "--summary-file",
                str(summary),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads(proc.stdout)
            self.assertTrue(report["ok"])
            self.assertEqual(report["error_count"], 0)
            self.assertEqual(report["warning_count"], 0)
            self.assertTrue(report["manifests_checked"])
            self.assertEqual(len(report["skills"]), 1)
            self.assertTrue(report["skills"][0]["ok"])

            summary_text = summary.read_text(encoding="utf-8")
            self.assertIn("## Skill Validation Summary", summary_text)
            self.assertIn("`demo-skill`", summary_text)
            self.assertIn("**Manifests:** PASS", summary_text)

    def test_rejects_root_and_nested_skill_md(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "SKILL.md").write_text("---\nname: root\ndescription: Use when bad.\n---\n", encoding="utf-8")
            nested = root / "skills" / "group" / "nested" / "SKILL.md"
            nested.parent.mkdir(parents=True, exist_ok=True)
            nested.write_text("---\nname: nested\ndescription: Use when bad.\n---\n", encoding="utf-8")

            proc = _run_script("validate-skills.py", "--root", str(root), "--skip-manifests", "--json")
            self.assertEqual(proc.returncode, 1)
            rules = {err["rule"] for err in json.loads(proc.stdout)["errors"]}
            self.assertIn("root-skill-md", rules)
            self.assertIn("nested-skill-md", rules)

    def test_rejects_broken_and_escaping_relative_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            body = (
                STE_CLEAN_BODY
                + "\nRead [missing](./references/nope.md) and [escape](../../outside.md).\n"
            )
            _write_skill(root, "link-skill", body=body)

            proc = _run_script("validate-skills.py", "--root", str(root), "--skip-manifests", "--json")
            self.assertEqual(proc.returncode, 1)
            report = json.loads(proc.stdout)
            rules = {err["rule"] for err in report["errors"]}
            self.assertIn("broken-link", rules)
            self.assertIn("link-escape", rules)
            self.assertFalse(report["skills"][0]["links_ok"])

    def test_rejects_unknown_frontmatter_key_and_bad_semver(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_skill(
                root,
                "bad-meta",
                version="1.2",
                extra_frontmatter="disable-model-invocation: true",
            )
            proc = _run_script("validate-skills.py", "--root", str(root), "--skip-manifests", "--json")
            self.assertEqual(proc.returncode, 1)
            rules = {err["rule"] for err in json.loads(proc.stdout)["errors"]}
            self.assertIn("frontmatter-keys", rules)
            self.assertIn("metadata-version", rules)

    def test_name_and_description_length_boundaries_and_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            name_64 = "a" * 64
            name_65 = "a" * 65
            desc_1024 = "Use when " + ("x" * (1024 - len("Use when ")))
            desc_1025 = desc_1024 + "x"
            _write_skill(root, name_64, description=desc_1024)
            ok_proc = _run_script("validate-skills.py", "--root", str(root), "--skip-manifests", "--skill", name_64)
            self.assertEqual(ok_proc.returncode, 0, ok_proc.stdout + ok_proc.stderr)

            _write_skill(root, name_65, description=desc_1025)
            bad_proc = _run_script("validate-skills.py", "--root", str(root), "--skip-manifests", "--skill", name_65, "--json")
            self.assertEqual(bad_proc.returncode, 1)
            rules = {err["rule"] for err in json.loads(bad_proc.stdout)["errors"]}
            self.assertIn("name-length", rules)
            self.assertIn("description-length", rules)

            _write_skill(root, "warn-skill", description="Runs a task without trigger prefix.")
            warn_proc = _run_script("validate-skills.py", "--root", str(root), "--skip-manifests", "--skill", "warn-skill", "--json")
            self.assertEqual(warn_proc.returncode, 0, warn_proc.stdout + warn_proc.stderr)
            warn_rules = {w["rule"] for w in json.loads(warn_proc.stdout)["warnings"]}
            self.assertIn("description-trigger", warn_rules)


class TestSyncCatalog(unittest.TestCase):
    def test_sync_check_drift_markers_pipe_escape_and_idempotence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_manifests(root)
            readme = _write_readme(root, "stale content")
            _write_skill(root, "zeta-skill", description="Use when handling A | B.", version="2.0.0", category="ops")
            _write_skill(root, "alpha-skill", description="Use when testing alpha.", version="0.3.0", category="testing")

            drift_proc = _run_script("sync-catalog.py", "--root", str(root), "--check")
            self.assertEqual(drift_proc.returncode, 1)
            self.assertIn("catalog.json", drift_proc.stdout)
            self.assertIn("README.md", drift_proc.stdout)
            # --check must not write catalog.json or mutate README.md
            self.assertFalse((root / "catalog.json").exists())
            self.assertIn("stale content", readme.read_text(encoding="utf-8"))

            sync_proc = _run_script("sync-catalog.py", "--root", str(root))
            self.assertEqual(sync_proc.returncode, 0, sync_proc.stderr)

            readme_text = readme.read_text(encoding="utf-8")
            self.assertIn("Intro stays intact.", readme_text)
            self.assertIn("Footer stays intact.", readme_text)
            self.assertNotIn("stale content", readme_text)
            self.assertIn(r"A \| B.", readme_text)
            self.assertLess(readme_text.index("alpha-skill"), readme_text.index("zeta-skill"))

            catalog = json.loads((root / "catalog.json").read_text(encoding="utf-8"))
            self.assertEqual([s["name"] for s in catalog["skills"]], ["alpha-skill", "zeta-skill"])
            for rel_mp in MARKETPLACE_FILES:
                mp = json.loads((root / rel_mp).read_text(encoding="utf-8"))
                self.assertEqual(mp["plugins"][0]["skills"], ["./skills/alpha-skill", "./skills/zeta-skill"])

            in_sync = _run_script("sync-catalog.py", "--root", str(root), "--check")
            self.assertEqual(in_sync.returncode, 0, in_sync.stdout + in_sync.stderr)

            snapshot = readme_text
            second_sync = _run_script("sync-catalog.py", "--root", str(root))
            self.assertEqual(second_sync.returncode, 0)
            self.assertIn("Already in sync", second_sync.stdout)
            self.assertEqual(readme.read_text(encoding="utf-8"), snapshot)

    def test_sync_rejects_missing_or_reversed_readme_markers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_manifests(root)
            (root / "README.md").write_text("# No markers\n", encoding="utf-8")
            proc = _run_script("sync-catalog.py", "--root", str(root))
            self.assertEqual(proc.returncode, 1)
            self.assertIn("ERROR:", proc.stderr)

            (root / "README.md").write_text(f"{CATALOG_END_MARKER}\n{CATALOG_START_MARKER}\n", encoding="utf-8")
            rev_proc = _run_script("sync-catalog.py", "--root", str(root))
            self.assertEqual(rev_proc.returncode, 1)
            self.assertIn("ERROR:", rev_proc.stderr)

    def test_sync_handles_empty_skills_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_manifests(root)
            readme = _write_readme(root)
            proc = _run_script("sync-catalog.py", "--root", str(root))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("_No skills published yet._", readme.read_text(encoding="utf-8"))
            catalog = json.loads((root / "catalog.json").read_text(encoding="utf-8"))
            self.assertEqual(catalog["skills"], [])


class TestBuildPages(unittest.TestCase):
    def test_builds_site_from_catalog_and_escapes_script_xss_payloads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "site"
            evil_desc = "Use when </script><script>alert(1)</script> & test\u2028line\u2029sep"
            catalog_in = {
                "schemaVersion": 1,
                "repository": "https://github.com/example/skills",
                "owner": "example",
                "repo": "skills",
                "skills": [
                    {
                        "name": "xss-check",
                        "description": evil_desc,
                        "license": "MIT",
                        "compatibility": "",
                        "metadata": {"category": "sec<b>", "version": "1.0.0"},
                        "path": "skills/xss-check",
                    }
                ],
            }
            (root / "catalog.json").write_text(json.dumps(catalog_in), encoding="utf-8")

            proc = _run_script("build-pages.py", "--root", str(root), "--output", str(out_dir))
            self.assertEqual(proc.returncode, 0, proc.stderr)

            catalog_out = json.loads((out_dir / "catalog.json").read_text(encoding="utf-8"))
            self.assertEqual(catalog_out, catalog_in)

            html_text = (out_dir / "index.html").read_text(encoding="utf-8")
            match = re.search(
                r'<script id="catalog-data" type="application/json">(.*?)</script>',
                html_text,
                flags=re.DOTALL,
            )
            self.assertIsNotNone(match)
            script_blob = match.group(1)
            self.assertNotIn("</script>", script_blob)
            self.assertNotIn("<", script_blob)
            self.assertNotIn(">", script_blob)
            self.assertNotIn("&", script_blob)
            self.assertNotIn("\u2028", script_blob)
            self.assertNotIn("\u2029", script_blob)
            self.assertIn("\\u003c/script\\u003e", script_blob)
            self.assertIn("\\u0026", script_blob)
            self.assertIn("\\u2028", script_blob)
            self.assertIn("\\u2029", script_blob)
            self.assertEqual(json.loads(script_blob)["skills"][0]["description"], evil_desc)

            noscript_match = re.search(r"<noscript>(.*?)</noscript>", html_text, flags=re.DOTALL)
            self.assertIsNotNone(noscript_match)
            self.assertNotIn("<script>alert(1)</script>", noscript_match.group(1))
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", noscript_match.group(1))
            self.assertIn("sec&lt;b&gt;", noscript_match.group(1))

    def test_builds_site_directly_from_skills_when_catalog_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "site"
            _write_skill(root, "from-disk", description="Use when catalog file is absent.", version="0.5.0")

            proc = _run_script("build-pages.py", "--root", str(root), "--output", str(out_dir))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            catalog_out = json.loads((out_dir / "catalog.json").read_text(encoding="utf-8"))
            self.assertEqual([s["name"] for s in catalog_out["skills"]], ["from-disk"])
            self.assertTrue((out_dir / "index.html").is_file())


class TestNewSkill(unittest.TestCase):
    def test_scaffold_with_optional_subdirectories_and_no_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc = _run_script(
                "new-skill.py",
                "sample-helper",
                "--root",
                str(root),
                "--description",
                'Use when testing "quoted" \\ paths.',
                "--category",
                "testing",
                "--version",
                "0.2.0",
                "--tags",
                "one,two",
                "--with-scripts",
                "--with-references",
                "--with-assets",
                "--no-sync",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            skill_dir = root / "skills" / "sample-helper"
            skill_md = skill_dir / "SKILL.md"
            self.assertTrue(skill_md.is_file())
            for subdir in ("scripts", "references", "assets"):
                self.assertTrue((skill_dir / subdir / ".gitkeep").is_file())

            data, _, _ = parse_skill_file(skill_md)
            self.assertEqual(data["name"], "sample-helper")
            self.assertEqual(data["description"], 'Use when testing "quoted" \\ paths.')
            self.assertEqual(data["metadata"]["version"], "0.2.0")
            self.assertEqual(data["metadata"]["category"], "testing")
            self.assertEqual(data["metadata"]["tags"], "one,two")

    def test_scaffold_without_optional_flags_omits_subdirectories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc = _run_script(
                "new-skill.py",
                "minimal-skill",
                "--root",
                str(root),
                "--description",
                "Use when verifying minimal scaffolding.",
                "--no-sync",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            skill_dir = root / "skills" / "minimal-skill"
            self.assertTrue((skill_dir / "SKILL.md").is_file())
            for subdir in ("scripts", "references", "assets"):
                self.assertFalse((skill_dir / subdir).exists())

    def test_rejects_invalid_names_version_description_and_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for bad_name in ("UpperCase", "-leading", "trailing-", "double--dash", "with space", "a" * 65, ""):
                with self.subTest(bad_name=bad_name):
                    proc = _run_script(
                        "new-skill.py",
                        "--root",
                        str(root),
                        "--description",
                        "Use when testing invalid names.",
                        "--no-sync",
                        "--",
                        bad_name,
                    )
                    self.assertEqual(proc.returncode, 1)
                    self.assertIn("Invalid skill name", proc.stderr)

            bad_ver = _run_script(
                "new-skill.py",
                "valid-name",
                "--root",
                str(root),
                "--description",
                "Use when testing version.",
                "--version",
                "v1.0.0",
                "--no-sync",
            )
            self.assertEqual(bad_ver.returncode, 1)
            self.assertIn("Invalid SemVer", bad_ver.stderr)

            empty_desc = _run_script(
                "new-skill.py",
                "valid-name",
                "--root",
                str(root),
                "--description",
                "   ",
                "--no-sync",
            )
            self.assertEqual(empty_desc.returncode, 1)
            self.assertIn("--description must be non-empty", empty_desc.stderr)

            long_desc = _run_script(
                "new-skill.py",
                "valid-name",
                "--root",
                str(root),
                "--description",
                "Use when " + ("x" * 1020),
                "--no-sync",
            )
            self.assertEqual(long_desc.returncode, 1)
            self.assertIn("exceeds 1024", long_desc.stderr)

            first = _run_script(
                "new-skill.py",
                "dup-skill",
                "--root",
                str(root),
                "--description",
                "Use when creating first copy.",
                "--no-sync",
            )
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            dup = _run_script(
                "new-skill.py",
                "dup-skill",
                "--root",
                str(root),
                "--description",
                "Use when creating duplicate copy.",
                "--no-sync",
            )
            self.assertEqual(dup.returncode, 1)
            self.assertIn("already exists", dup.stderr)


if __name__ == "__main__":
    unittest.main()
