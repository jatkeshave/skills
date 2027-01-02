"""Unit tests for skills/confluence-cloud and skills/jira-cloud metadata, STE-100, and Code Mode snippets."""

from __future__ import annotations

import json
import os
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


def _resolve_sibling_specs_dir(
    env_var: str,
    repo_dir_name: str,
    sentinel_filename: str,
    start_root: Path = REPO_ROOT,
) -> Path | None:
    env_val = os.environ.get(env_var, "").strip()
    if env_val:
        candidate = Path(env_val)
        if (candidate / sentinel_filename).is_file():
            return candidate
    for ancestor in start_root.resolve().parents:
        candidate = ancestor / repo_dir_name / "specs"
        if (candidate / sentinel_filename).is_file():
            return candidate
    return None


CONFLUENCE_SPECS_DIR = _resolve_sibling_specs_dir(
    "CONFLUENCE_SPECS_DIR", "confluence-mcp", "confluence-v2.min.json"
)
JIRA_SPECS_DIR = _resolve_sibling_specs_dir(
    "JIRA_SPECS_DIR", "jira-mcp", "jira-platform-v3.min.json"
)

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

CODEMODE_CALL_START_RE = re.compile(r"\bcodemode\.request\s*\(\s*\{")
METHOD_PROP_RE = re.compile(r'\bmethod\s*:\s*"([A-Z]+)"')
PATH_PROP_RE = re.compile(r'\bpath\s*:\s*(?:"([^"]+)"|`([^`]+)`)')
QUERY_OBJECT_START_RE = re.compile(r"\bquery\s*:\s*\{")
QUERY_IDENT_RE = re.compile(r"\bquery\s*(?:,|\}|\n)")
OBJ_KEY_RE = re.compile(
    r'(?:^|[,{])\s*(?:"([^"]+)"|\'([^\']+)\'|([A-Za-z_$][A-Za-z0-9_$]*))\s*:(?!\s*:)',
    re.MULTILINE,
)
TEMPLATE_EXPR_RE = re.compile(r"\$\{[^}]+\}")


def _extract_balanced_braces(source: str, open_brace_idx: int) -> str:
    depth = 0
    i = open_brace_idx
    n = len(source)
    while i < n:
        ch = source[i]
        if ch in ('"', "'", "`"):
            quote = ch
            i += 1
            while i < n:
                if source[i] == "\\":
                    i += 2
                    continue
                if source[i] == quote:
                    break
                i += 1
        elif ch == "/" and i + 1 < n and source[i + 1] == "/":
            nl = source.find("\n", i + 2)
            i = n - 1 if nl == -1 else nl
        elif ch == "/" and i + 1 < n and source[i + 1] == "*":
            end = source.find("*/", i + 2)
            i = n - 1 if end == -1 else end + 1
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return source[open_brace_idx : i + 1]
        i += 1
    raise ValueError(f"Unbalanced braces starting at offset {open_brace_idx}")


def _extract_top_level_object_keys(obj_literal: str) -> list[str]:
    """Extract top-level property keys from a JS `{ ... }` object literal."""
    inner = obj_literal[1:-1]
    masked: list[str] = []
    depth = 0
    i = 0
    n = len(inner)
    while i < n:
        ch = inner[i]
        if ch in ('"', "'", "`"):
            quote = ch
            start = i
            i += 1
            while i < n:
                if inner[i] == "\\":
                    i += 2
                    continue
                if inner[i] == quote:
                    i += 1
                    break
                i += 1
            if depth == 0:
                masked.append(inner[start:i])
            else:
                masked.append(" ")
            continue
        if ch in ("{", "[", "("):
            depth += 1
            masked.append(" ")
        elif ch in ("}", "]", ")"):
            depth = max(0, depth - 1)
            masked.append(" ")
        else:
            masked.append(ch if depth == 0 else " ")
        i += 1

    top_text = "{" + "".join(masked) + "}"
    keys: list[str] = []
    for match in OBJ_KEY_RE.finditer(top_text):
        key = match.group(1) or match.group(2) or match.group(3)
        if key:
            keys.append(key)
    return keys


def _extract_codemode_requests(code: str) -> list[tuple[str, str, list[str]]]:
    calls: list[tuple[str, str, list[str]]] = []
    for match in CODEMODE_CALL_START_RE.finditer(code):
        open_brace = code.find("{", match.start())
        call_obj = _extract_balanced_braces(code, open_brace)
        m_match = METHOD_PROP_RE.search(call_obj)
        p_match = PATH_PROP_RE.search(call_obj)
        if m_match is None or p_match is None:
            raise AssertionError(f"Could not extract method/path from {call_obj!r}")
        method = m_match.group(1)
        raw_path = p_match.group(1) or p_match.group(2) or ""

        query_keys: list[str] = []
        if "?" in raw_path:
            inline_q = raw_path.split("?", 1)[1]
            for pair in inline_q.split("&"):
                if "=" in pair:
                    query_keys.append(pair.split("=", 1)[0])

        q_match = QUERY_OBJECT_START_RE.search(call_obj)
        if q_match is not None:
            q_brace = call_obj.find("{", q_match.start())
            q_obj = _extract_balanced_braces(call_obj, q_brace)
            query_keys.extend(_extract_top_level_object_keys(q_obj))
        elif QUERY_IDENT_RE.search(call_obj):
            const_q = re.search(r"\bconst\s+query\s*=\s*\{", code)
            if const_q is not None:
                c_brace = code.find("{", const_q.start())
                query_keys.extend(_extract_top_level_object_keys(_extract_balanced_braces(code, c_brace)))

        calls.append((method, raw_path, query_keys))
    return calls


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


def _resolve_param_ref(doc: dict[str, Any], param: dict[str, Any]) -> dict[str, Any]:
    ref = param.get("$ref")
    if not isinstance(ref, str) or not ref.startswith("#/"):
        return param
    node: Any = doc
    for part in ref[2:].split("/"):
        if not isinstance(node, dict):
            return param
        node = node.get(part)
    return node if isinstance(node, dict) else param


def _load_merged_spec_operations(
    spec_files: list[Path],
) -> list[tuple[str, re.Pattern[str], str, bool, set[str]]]:
    ops: list[tuple[str, re.Pattern[str], str, bool, set[str]]] = []
    for path in spec_files:
        doc: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        for raw_path, path_item in doc.get("paths", {}).items():
            if not isinstance(path_item, dict):
                continue
            compiled = _spec_path_to_regex(raw_path)
            path_params = path_item.get("parameters")
            base_params = path_params if isinstance(path_params, list) else []
            for method, op in path_item.items():
                if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                    continue
                if not isinstance(op, dict):
                    continue
                op_params = op.get("parameters")
                all_params = [*base_params, *(op_params if isinstance(op_params, list) else [])]
                query_names: set[str] = set()
                for raw_p in all_params:
                    if not isinstance(raw_p, dict):
                        continue
                    resolved = _resolve_param_ref(doc, raw_p)
                    if resolved.get("in") == "query" and isinstance(resolved.get("name"), str):
                        query_names.add(resolved["name"])
                ops.append(
                    (
                        method.upper(),
                        compiled,
                        raw_path,
                        bool(op.get("deprecated", False)),
                        query_names,
                    )
                )
    return ops


class TestAtlassianCloudSkills(unittest.TestCase):
    def test_resolves_sibling_specs_dir_via_env_override_and_ancestor_walk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            fake_repo = base / "Skills" / ".worktrees" / "branch"
            fake_repo.mkdir(parents=True)
            sibling_specs = base / "confluence-mcp" / "specs"
            sibling_specs.mkdir(parents=True)
            (sibling_specs / "confluence-v2.min.json").write_text("{}", encoding="utf-8")

            found = _resolve_sibling_specs_dir(
                "TEST_NONEXISTENT_SPECS_ENV",
                "confluence-mcp",
                "confluence-v2.min.json",
                start_root=fake_repo,
            )
            self.assertEqual(found, sibling_specs.resolve())

            override_specs = base / "custom-specs"
            override_specs.mkdir()
            (override_specs / "confluence-v2.min.json").write_text("{}", encoding="utf-8")
            old_val = os.environ.get("TEST_CUSTOM_SPECS_ENV")
            os.environ["TEST_CUSTOM_SPECS_ENV"] = str(override_specs)
            try:
                overridden = _resolve_sibling_specs_dir(
                    "TEST_CUSTOM_SPECS_ENV",
                    "confluence-mcp",
                    "confluence-v2.min.json",
                    start_root=fake_repo,
                )
                self.assertEqual(overridden, override_specs)
            finally:
                if old_val is None:
                    os.environ.pop("TEST_CUSTOM_SPECS_ENV", None)
                else:
                    os.environ["TEST_CUSTOM_SPECS_ENV"] = old_val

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
        CONFLUENCE_SPECS_DIR is not None and JIRA_SPECS_DIR is not None,
        "Sibling MCP OpenAPI specs not present on this machine",
    )
    def test_every_recipe_endpoint_and_query_param_matches_active_openapi_specs(self) -> None:
        assert CONFLUENCE_SPECS_DIR is not None
        assert JIRA_SPECS_DIR is not None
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

        raw_call_total = 0
        checked = 0
        for skill_dir, ops in ((CONFLUENCE_DIR, conf_ops), (JIRA_DIR, jira_ops)):
            for md_path in sorted(skill_dir.rglob("*.md")):
                rel_md = md_path.relative_to(REPO_ROOT).as_posix()
                for start_line, _lang, code in _extract_fenced_blocks(
                    md_path, {"javascript", "js"}
                ):
                    raw_in_block = len(re.findall(r"\bcodemode\.request\s*\(", code))
                    extracted = _extract_codemode_requests(code)
                    self.assertEqual(
                        len(extracted),
                        raw_in_block,
                        f"{rel_md}:{start_line} extracted {len(extracted)} calls vs {raw_in_block} raw codemode.request occurrences",
                    )
                    raw_call_total += raw_in_block

                    for method, raw_path, query_keys in extracted:
                        clean_path = TEMPLATE_EXPR_RE.sub("placeholder_id", raw_path).split(
                            "?", 1
                        )[0]
                        hits = [
                            (spec_path, deprecated, allowed_query)
                            for op_method, regex, spec_path, deprecated, allowed_query in ops
                            if op_method == method and regex.match(clean_path)
                        ]
                        self.assertTrue(
                            len(hits) >= 1,
                            f"{rel_md}:{start_line} references unknown endpoint {method} {raw_path}",
                        )
                        active_hits = [
                            (spec_path, allowed_query)
                            for spec_path, dep, allowed_query in hits
                            if not dep
                        ]
                        self.assertTrue(
                            len(active_hits) >= 1,
                            f"{rel_md}:{start_line} references deprecated endpoint {method} {raw_path}: {hits}",
                        )
                        allowed_union: set[str] = set()
                        for _sp, aq in active_hits:
                            allowed_union.update(aq)
                        unknown_q = sorted(set(query_keys) - allowed_union)
                        self.assertEqual(
                            unknown_q,
                            [],
                            f"{rel_md}:{start_line} {method} {raw_path} passes unsupported query parameter(s) {unknown_q}; allowed={sorted(allowed_union)}",
                        )
                        checked += 1

        self.assertEqual(checked, raw_call_total)
        self.assertGreaterEqual(checked, 60)


if __name__ == "__main__":
    unittest.main()
