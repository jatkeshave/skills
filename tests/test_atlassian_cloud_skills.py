"""Unit tests for skills/confluence-cloud and skills/jira-cloud metadata, STE-100, and Code Mode snippets."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from lib_frontmatter import ALLOWED_FRONTMATTER_KEYS, SEMVER_RE, parse_skill_file

SKILLS_DIR = REPO_ROOT / "skills"
CONFLUENCE_DIR = SKILLS_DIR / "confluence-cloud"
JIRA_DIR = SKILLS_DIR / "jira-cloud"
ADF_DIR = SKILLS_DIR / "atlassian-adf"
NODE_BIN = shutil.which("node")

CONFLUENCE_SPECS_DIR = Path("/home/keshavjat/Projects/confluence-mcp/specs")
JIRA_SPECS_DIR = Path("/home/keshavjat/Projects/jira-mcp/specs")

FENCE_OPEN_RE = re.compile(r"^([ \t]*)(`{3,}|~{3,})([A-Za-z0-9_+-]*)[ \t]*$")
REL_LINK_RE = re.compile(r"\]\((\.[^)#\s]+)(?:#[^)]*)?\)")
FORBIDDEN_SANDBOX_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("new URL() is undefined in VM sandbox", re.compile(r"\bnew\s+URL\s*\(")),
    ("new FormData() is undefined in VM sandbox", re.compile(r"\bnew\s+FormData\s*\(")),
    ("new Blob() is undefined in VM sandbox", re.compile(r"\bnew\s+Blob\s*\(")),
    ("Buffer is undefined in VM sandbox", re.compile(r"\bBuffer\s*\.")),
    ("process is undefined in VM sandbox", re.compile(r"\bprocess\s*\.")),
    ("fetch is stripped in VM sandbox", re.compile(r"(?<![.\w])fetch\s*\(")),
    ("execute({ code }) wrapper inside code string", re.compile(r"\bexecute\s*\(\s*\{\s*code\b")),
    (
        "unsupported headers property on codemode.request",
        re.compile(r"codemode\.request\s*\(\s*\{[^}]*\bheaders\s*:", re.DOTALL),
    ),
)

REQUEST_CALL_RE = re.compile(
    r'codemode\.request\s*\(\s*\{[^}]*?\bmethod\s*:\s*"([A-Z]+)"[^}]*?\bpath\s*:\s*(?:"([^"]+)"|`([^`]+)`)',
    re.DOTALL,
)
TEMPLATE_EXPR_RE = re.compile(r"\$\{[^}]+\}")


def _extract_fenced_blocks(md_path: Path, langs: set[str]) -> list[tuple[int, str, str]]:
    text = md_path.read_text(encoding="utf-8")
    blocks: list[tuple[int, str, str]] = []
    in_fence = False
    fence_indent = 0
    fence_char = ""
    fence_len = 0
    fence_lang = ""
    fence_start = 0
    buf: list[str] = []

    for lineno, line in enumerate(text.splitlines(), start=1):
        if not in_fence:
            match = FENCE_OPEN_RE.match(line)
            if match is None:
                continue
            in_fence = True
            fence_indent = len(match.group(1))
            marker = match.group(2)
            fence_char = marker[0]
            fence_len = len(marker)
            fence_lang = match.group(3).strip().lower()
            fence_start = lineno
            buf = []
            continue

        stripped = line.strip(" \t")
        if len(stripped) >= fence_len and stripped == fence_char * len(stripped):
            if fence_lang in langs:
                blocks.append((fence_start, fence_lang, "\n".join(buf)))
            in_fence = False
            continue

        idx = 0
        limit = min(fence_indent, len(line))
        while idx < limit and line[idx] in (" ", "\t"):
            idx += 1
        buf.append(line[idx:])
    return blocks


def _spec_path_to_regex(spec_path: str) -> re.Pattern[str]:
    parts = re.split(r"(\{[^}]+\})", spec_path)
    pattern = "".join(
        r"[^/?#]+" if part.startswith("{") and part.endswith("}") else re.escape(part)
        for part in parts
    )
    return re.compile(f"^{pattern}$")


def _load_merged_spec_operations(
    spec_files: list[Path],
) -> list[tuple[str, re.Pattern[str], str, bool]]:
    ops: list[tuple[str, re.Pattern[str], str, bool]] = []
    for path in spec_files:
        doc: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        for raw_path, path_item in doc.get("paths", {}).items():
            if not isinstance(path_item, dict):
                continue
            compiled = _spec_path_to_regex(raw_path)
            for method, op in path_item.items():
                if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                    continue
                if not isinstance(op, dict):
                    continue
                ops.append(
                    (
                        method.upper(),
                        compiled,
                        raw_path,
                        bool(op.get("deprecated", False)),
                    )
                )
    return ops


class TestAtlassianCloudSkills(unittest.TestCase):
    def test_confluence_cloud_frontmatter_references_and_triggers(self) -> None:
        skill_md = CONFLUENCE_DIR / "SKILL.md"
        self.assertTrue(skill_md.is_file(), f"Missing {skill_md}")
        data, body, _start = parse_skill_file(skill_md)

        self.assertTrue(set(data.keys()).issubset(ALLOWED_FRONTMATTER_KEYS))
        self.assertEqual(data.get("name"), "confluence-cloud")
        self.assertEqual(data.get("license"), "MIT")

        desc = str(data.get("description") or "")
        self.assertTrue(desc.startswith("Use when "))
        self.assertLessEqual(len(desc), 1024)
        self.assertNotIn("->", desc, "Description must not summarize step-by-step workflows")
        for term in ("Confluence Cloud", "draft", "space", "CQL", "REST v2", "REST v1"):
            self.assertIn(term, desc)

        meta = data.get("metadata")
        self.assertIsInstance(meta, dict)
        assert isinstance(meta, dict)
        self.assertRegex(str(meta.get("version") or ""), SEMVER_RE)
        self.assertEqual(meta.get("category"), "atlassian")

        expected_refs = (
            "page-lifecycle-and-drafts.md",
            "search-spaces-and-hierarchy.md",
            "comments-labels-attachments-permissions.md",
        )
        for ref_name in expected_refs:
            ref_path = CONFLUENCE_DIR / "references" / ref_name
            self.assertTrue(ref_path.is_file(), f"Missing reference: {ref_path}")
            self.assertIn(f"./references/{ref_name}", body)
            ref_text = ref_path.read_text(encoding="utf-8")
            if len(ref_text.splitlines()) >= 100:
                self.assertIn("## Contents", ref_text, f"{ref_name} missing ## Contents")
            for rel in REL_LINK_RE.findall(ref_text):
                self.assertTrue((ref_path.parent / rel).resolve().exists(), f"Broken link {rel}")

    def test_jira_cloud_frontmatter_references_and_triggers(self) -> None:
        skill_md = JIRA_DIR / "SKILL.md"
        self.assertTrue(skill_md.is_file(), f"Missing {skill_md}")
        data, body, _start = parse_skill_file(skill_md)

        self.assertTrue(set(data.keys()).issubset(ALLOWED_FRONTMATTER_KEYS))
        self.assertEqual(data.get("name"), "jira-cloud")
        self.assertEqual(data.get("license"), "MIT")

        desc = str(data.get("description") or "")
        self.assertTrue(desc.startswith("Use when "))
        self.assertLessEqual(len(desc), 1024)
        self.assertNotIn("->", desc, "Description must not summarize step-by-step workflows")
        for term in ("Jira Cloud", "JQL", "createmeta", "transition", "Agile", "JSM"):
            self.assertIn(term, desc)

        meta = data.get("metadata")
        self.assertIsInstance(meta, dict)
        assert isinstance(meta, dict)
        self.assertRegex(str(meta.get("version") or ""), SEMVER_RE)
        self.assertEqual(meta.get("category"), "atlassian")

        expected_refs = (
            "search-and-triage.md",
            "issue-lifecycle-fields-and-transitions.md",
            "agile-and-jsm-workflows.md",
        )
        for ref_name in expected_refs:
            ref_path = JIRA_DIR / "references" / ref_name
            self.assertTrue(ref_path.is_file(), f"Missing reference: {ref_path}")
            self.assertIn(f"./references/{ref_name}", body)
            ref_text = ref_path.read_text(encoding="utf-8")
            if len(ref_text.splitlines()) >= 100:
                self.assertIn("## Contents", ref_text, f"{ref_name} missing ## Contents")
            for rel in REL_LINK_RE.findall(ref_text):
                self.assertTrue((ref_path.parent / rel).resolve().exists(), f"Broken link {rel}")

    def test_symmetric_cross_skill_escalations(self) -> None:
        conf_skill = (CONFLUENCE_DIR / "SKILL.md").read_text(encoding="utf-8")
        jira_skill = (JIRA_DIR / "SKILL.md").read_text(encoding="utf-8")
        adf_skill = (ADF_DIR / "SKILL.md").read_text(encoding="utf-8")

        self.assertIn("REQUIRED SUB-SKILL: Use atlassian-adf", conf_skill)
        self.assertIn("jira-cloud", conf_skill)
        self.assertIn("REQUIRED SUB-SKILL: Use atlassian-adf", jira_skill)
        self.assertIn("confluence-cloud", jira_skill)
        self.assertIn("REQUIRED SUB-SKILL: Use confluence-cloud", adf_skill)
        self.assertIn("REQUIRED SUB-SKILL: Use jira-cloud", adf_skill)

    def test_confluence_draft_and_sandbox_invariants_documented(self) -> None:
        all_conf = "\n".join(
            p.read_text(encoding="utf-8") for p in sorted(CONFLUENCE_DIR.rglob("*.md"))
        )
        for required_token in (
            "/wiki/api/v2/spaces",
            '"draft"',
            "get-draft",
            "body-format",
            "cqlcontext",
            "contentStatuses",
            "number: 1",
            "draft: true",
            "URLSearchParams",
            "rawBody: true",
            "multipart/form-data; boundary=",
            "/wiki/rest/api/contentbody/convert/async/",
            "inlineCommentProperties",
            "textSelectionMatchCount",
            "textSelectionMatchIndex",
        ):
            self.assertIn(required_token, all_conf, f"Missing Confluence rule: {required_token}")

    def test_jira_lifecycle_and_sandbox_invariants_documented(self) -> None:
        all_jira = "\n".join(
            p.read_text(encoding="utf-8") for p in sorted(JIRA_DIR.rglob("*.md"))
        )
        for required_token in (
            "/rest/api/3/search/jql",
            "nextPageToken",
            "/rest/api/3/expression/evaluate",
            "/rest/api/3/issue/createmeta/",
            "transitions.fields",
            "inwardIssue",
            "outwardIssue",
            "parent",
            "public: false",
            "rawBody: true",
            "multipart/form-data; boundary=",
            "CHANGE-2046",
            "CHANGE-1304",
        ):
            self.assertIn(required_token, all_jira, f"Missing Jira rule: {required_token}")

    def test_all_json_and_javascript_blocks_parse_and_obey_vm_sandbox_rules(self) -> None:
        md_files = sorted(CONFLUENCE_DIR.rglob("*.md")) + sorted(JIRA_DIR.rglob("*.md"))
        self.assertEqual(len(md_files), 8)

        json_count = 0
        js_count = 0
        for md_path in md_files:
            rel_md = md_path.relative_to(REPO_ROOT).as_posix()
            for start_line, lang, code in _extract_fenced_blocks(
                md_path, {"json", "javascript", "js"}
            ):
                loc = f"{rel_md}:{start_line}"
                if lang == "json":
                    json.loads(code)
                    json_count += 1
                    continue

                js_count += 1
                stripped = code.strip()
                self.assertTrue(
                    stripped.startswith("async () =>"),
                    f"{loc}: Code Mode snippet must start with 'async () =>'",
                )
                for reason, pattern in FORBIDDEN_SANDBOX_PATTERNS:
                    self.assertIsNone(
                        pattern.search(code),
                        f"{loc}: violates sandbox rule ({reason})",
                    )

                if NODE_BIN is not None:
                    with tempfile.NamedTemporaryFile(
                        mode="w", suffix=".mjs", encoding="utf-8", delete=False
                    ) as tmp:
                        tmp.write(f"const __fn = (\n{code}\n);\nvoid __fn;\n")
                        tmp_path = Path(tmp.name)
                    try:
                        proc = subprocess.run(
                            [NODE_BIN, "--check", str(tmp_path)],
                            capture_output=True,
                            text=True,
                            check=False,
                        )
                        self.assertEqual(
                            proc.returncode,
                            0,
                            f"{loc} failed node --check:\n{proc.stderr}",
                        )
                    finally:
                        tmp_path.unlink(missing_ok=True)

        self.assertGreaterEqual(js_count, 12)
        self.assertGreaterEqual(json_count, 2)

    @unittest.skipUnless(
        CONFLUENCE_SPECS_DIR.is_dir() and JIRA_SPECS_DIR.is_dir(),
        "Sibling MCP OpenAPI specs not present on this machine",
    )
    def test_every_recipe_endpoint_exists_and_is_not_deprecated_in_openapi_specs(self) -> None:
        conf_ops = _load_merged_spec_operations(
            [
                CONFLUENCE_SPECS_DIR / "confluence-v2.min.json",
                CONFLUENCE_SPECS_DIR / "confluence-v1.min.json",
            ]
        )
        jira_ops = _load_merged_spec_operations(
            [
                JIRA_SPECS_DIR / "jira-platform-v3.min.json",
                JIRA_SPECS_DIR / "jira-agile-v3.min.json",
                JIRA_SPECS_DIR / "jira-jsm-v3.min.json",
            ]
        )

        checked = 0
        for skill_dir, ops in ((CONFLUENCE_DIR, conf_ops), (JIRA_DIR, jira_ops)):
            for md_path in sorted(skill_dir.rglob("*.md")):
                rel_md = md_path.relative_to(REPO_ROOT).as_posix()
                for start_line, _lang, code in _extract_fenced_blocks(
                    md_path, {"javascript", "js"}
                ):
                    for match in REQUEST_CALL_RE.finditer(code):
                        method = match.group(1)
                        raw_path = match.group(2) or match.group(3) or ""
                        clean_path = TEMPLATE_EXPR_RE.sub("placeholder_id", raw_path).split(
                            "?", 1
                        )[0]
                        hits = [
                            (spec_path, deprecated)
                            for op_method, regex, spec_path, deprecated in ops
                            if op_method == method and regex.match(clean_path)
                        ]
                        self.assertTrue(
                            len(hits) >= 1,
                            f"{rel_md}:{start_line} references unknown endpoint {method} {raw_path}",
                        )
                        self.assertTrue(
                            any(not dep for _sp, dep in hits),
                            f"{rel_md}:{start_line} references deprecated endpoint {method} {raw_path}: {hits}",
                        )
                        checked += 1

        self.assertGreaterEqual(checked, 25)


if __name__ == "__main__":
    unittest.main()
