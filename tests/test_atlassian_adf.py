"""Unit tests for skills/atlassian-adf metadata, docs snippets, and adf-cli.mjs."""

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

from lib_frontmatter import parse_skill_file

SKILL_DIR = REPO_ROOT / "skills" / "atlassian-adf"
SKILL_MD = SKILL_DIR / "SKILL.md"
CLI_PATH = SKILL_DIR / "scripts" / "adf-cli.mjs"
NODE_BIN = shutil.which("node")

JSON_BLOCK_RE = re.compile(r"```json\r?\n(.*?)```", re.DOTALL)
REL_LINK_RE = re.compile(r"\]\((\.[^)#]+)(?:#[^)]*)?\)")
INLINE_CODE_RE = re.compile(r"`[^`]*`")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
WORD_CHAR_RE = re.compile(r"[^\W_]")
NUMBERED_ITEM_RE = re.compile(r"^\s*\d+\.\s+(.*)$")


def _count_ste_words(sentence: str) -> int:
    return sum(1 for tok in sentence.split() if WORD_CHAR_RE.search(tok))


def _collect_nested_adf_docs(value: Any, found: list[dict[str, Any]]) -> None:
    if isinstance(value, list):
        for item in value:
            _collect_nested_adf_docs(item, found)
        return
    if isinstance(value, dict):
        if value.get("type") == "doc":
            found.append(value)
            return
        for child in value.values():
            _collect_nested_adf_docs(child, found)


def _run_adf_cli(
    *args: str,
    stdin_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    if NODE_BIN is None:
        raise RuntimeError("Node.js binary not found on PATH.")
    with tempfile.TemporaryDirectory(prefix="adf-cli-cwd-") as tmp_cwd:
        return subprocess.run(
            [NODE_BIN, str(CLI_PATH), *args],
            cwd=tmp_cwd,
            input=stdin_text,
            capture_output=True,
            text=True,
            check=False,
        )


class TestAtlassianAdfPackaging(unittest.TestCase):
    def test_frontmatter_metadata_and_links(self) -> None:
        data, body, _start = parse_skill_file(SKILL_MD)
        self.assertEqual(data.get("name"), "atlassian-adf")
        self.assertEqual(data.get("license"), "MIT")
        self.assertEqual(data.get("compatibility"), "Requires Node.js >=22.0.0")
        desc = str(data.get("description") or "")
        self.assertTrue(desc.startswith("Use when"))

        meta = data.get("metadata")
        self.assertIsInstance(meta, dict)
        assert isinstance(meta, dict)
        self.assertEqual(meta.get("version"), "0.1.0")
        self.assertEqual(meta.get("category"), "atlassian")
        self.assertEqual(meta.get("adf_format_version"), "1")
        self.assertEqual(meta.get("adf_schema_stage"), "full")
        self.assertEqual(meta.get("atlaskit_adf_schema_version"), "57.7.85")
        self.assertEqual(
            meta.get("schema_sha256"),
            "ebec568f163a5ff05261b115b24b11d24767d8276e0965dae5f782619f1cf6a7",
        )

        self.assertTrue(CLI_PATH.is_file())
        self.assertFalse((SKILL_DIR / "GENERATION.md").exists())

        rel_links = REL_LINK_RE.findall(body)
        self.assertGreaterEqual(len(rel_links), 4)
        for rel in rel_links:
            target = (SKILL_DIR / rel).resolve()
            self.assertTrue(target.exists(), f"Broken link in SKILL.md: {rel}")

        for ref_name in ("block-nodes.md", "inline-and-marks.md", "jira-patterns.md"):
            ref_path = SKILL_DIR / "references" / ref_name
            self.assertTrue(ref_path.is_file(), f"Missing reference: {ref_name}")
            ref_text = ref_path.read_text(encoding="utf-8")
            if len(ref_text.splitlines()) >= 100:
                self.assertIn("## Contents", ref_text, f"{ref_name} missing TOC")
            for rel in REL_LINK_RE.findall(ref_text):
                target = (ref_path.parent / rel).resolve()
                self.assertTrue(target.exists(), f"Broken link in {ref_name}: {rel}")

    def test_skill_instruction_sentences_stay_within_20_words(self) -> None:
        lines = SKILL_MD.read_text(encoding="utf-8").splitlines()
        in_fence = False
        for lineno, raw_line in enumerate(lines, start=1):
            if raw_line.lstrip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            match = NUMBERED_ITEM_RE.match(raw_line)
            if not match:
                continue
            cleaned = MD_LINK_RE.sub(r"\1", match.group(1))
            cleaned = INLINE_CODE_RE.sub(" CODE ", cleaned).replace("**", "")
            for sentence in re.split(r'[.!?]+["\')\]]*(?:\s+|$)', cleaned):
                sentence = sentence.strip()
                if not sentence:
                    continue
                words = _count_ste_words(sentence)
                self.assertLessEqual(
                    words,
                    20,
                    f"SKILL.md:{lineno} exceeds 20 words ({words}): {sentence!r}",
                )


@unittest.skipUnless(NODE_BIN is not None, "Node.js not installed")
class TestAtlassianAdfCli(unittest.TestCase):
    def test_help_and_invalid_flags(self) -> None:
        self.assertEqual(_run_adf_cli("--help").returncode, 0)
        self.assertEqual(_run_adf_cli("-h").returncode, 0)
        self.assertEqual(_run_adf_cli("export", "--format", "invalid").returncode, 1)
        self.assertEqual(_run_adf_cli("validate", "--unknown-flag").returncode, 1)

    def test_validates_rich_document_via_file_and_stdin_from_isolated_cwd(self) -> None:
        valid_doc = {
            "version": 1,
            "type": "doc",
            "content": [
                {
                    "type": "heading",
                    "attrs": {"level": 2},
                    "content": [{"type": "text", "text": "Incident Postmortem"}],
                },
                {
                    "type": "panel",
                    "attrs": {"panelType": "warning"},
                    "content": [
                        {
                            "type": "paragraph",
                            "content": [
                                {"type": "text", "text": "Endpoint "},
                                {
                                    "type": "text",
                                    "text": "POST /v1/charge",
                                    "marks": [
                                        {"type": "code"},
                                        {
                                            "type": "link",
                                            "attrs": {"href": "https://example.com"},
                                        },
                                    ],
                                },
                                {"type": "text", "text": " owner "},
                                {
                                    "type": "mention",
                                    "attrs": {"id": "acc-123", "text": "@Alice"},
                                },
                                {"type": "text", "text": " on "},
                                {
                                    "type": "date",
                                    "attrs": {"timestamp": "1797724800000"},
                                },
                                {"type": "text", "text": " "},
                                {
                                    "type": "status",
                                    "attrs": {"text": "DEGRADED", "color": "yellow"},
                                },
                            ],
                        }
                    ],
                },
                {
                    "type": "codeBlock",
                    "attrs": {"language": "typescript"},
                    "content": [{"type": "text", "text": "const retryCount = 3;"}],
                },
            ],
        }
        payload = json.dumps(valid_doc)

        stdin_proc = _run_adf_cli("--json", stdin_text=payload)
        self.assertEqual(stdin_proc.returncode, 0, stdin_proc.stderr)
        self.assertEqual(
            json.loads(stdin_proc.stdout),
            {"valid": True, "errors": [], "warnings": []},
        )

        with tempfile.TemporaryDirectory(prefix="adf-fixture-") as tmp:
            doc_file = Path(tmp) / "valid.json"
            doc_file.write_text(payload, encoding="utf-8")
            file_proc = _run_adf_cli("validate", str(doc_file), "--json")
            self.assertEqual(file_proc.returncode, 0, file_proc.stderr)
            self.assertEqual(
                json.loads(file_proc.stdout),
                {"valid": True, "errors": [], "warnings": []},
            )

    def test_rejects_all_seven_documented_adf_traps_with_hints(self) -> None:
        traps: list[tuple[str, str, dict[str, Any]]] = [
            (
                "empty text node",
                "adf:empty-text",
                {
                    "version": 1,
                    "type": "doc",
                    "content": [
                        {"type": "paragraph", "content": [{"type": "text", "text": ""}]}
                    ],
                },
            ),
            (
                "code mark conflict",
                "adf:code-mark-conflict",
                {
                    "version": 1,
                    "type": "doc",
                    "content": [
                        {
                            "type": "paragraph",
                            "content": [
                                {
                                    "type": "text",
                                    "text": "POST /v1/charge",
                                    "marks": [{"type": "code"}, {"type": "strong"}],
                                }
                            ],
                        }
                    ],
                },
            ),
            (
                "marks inside codeBlock",
                "adf:codeblock-marks",
                {
                    "version": 1,
                    "type": "doc",
                    "content": [
                        {
                            "type": "codeBlock",
                            "attrs": {"language": "ts"},
                            "content": [
                                {
                                    "type": "text",
                                    "text": "retryCount = 3;",
                                    "marks": [{"type": "strong"}],
                                }
                            ],
                        }
                    ],
                },
            ),
            (
                "raw text in container",
                "adf:raw-text-in-container",
                {
                    "version": 1,
                    "type": "doc",
                    "content": [
                        {
                            "type": "bulletList",
                            "content": [
                                {
                                    "type": "listItem",
                                    "content": [{"type": "text", "text": "Unwrapped"}],
                                }
                            ],
                        }
                    ],
                },
            ),
            (
                "expand inside tableCell",
                "adf:expand-in-table-cell",
                {
                    "version": 1,
                    "type": "doc",
                    "content": [
                        {
                            "type": "table",
                            "content": [
                                {
                                    "type": "tableRow",
                                    "content": [
                                        {
                                            "type": "tableCell",
                                            "content": [
                                                {
                                                    "type": "expand",
                                                    "attrs": {"title": "Details"},
                                                    "content": [
                                                        {
                                                            "type": "paragraph",
                                                            "content": [
                                                                {
                                                                    "type": "text",
                                                                    "text": "Body",
                                                                }
                                                            ],
                                                        }
                                                    ],
                                                }
                                            ],
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                },
            ),
            (
                "numeric date timestamp",
                "adf:date-timestamp-format",
                {
                    "version": 1,
                    "type": "doc",
                    "content": [
                        {
                            "type": "paragraph",
                            "content": [
                                {"type": "date", "attrs": {"timestamp": 1797724800000}}
                            ],
                        }
                    ],
                },
            ),
            (
                "invalid status color",
                "adf:status-invalid-color",
                {
                    "version": 1,
                    "type": "doc",
                    "content": [
                        {
                            "type": "paragraph",
                            "content": [
                                {
                                    "type": "status",
                                    "attrs": {"text": "DEGRADED", "color": "orange"},
                                }
                            ],
                        }
                    ],
                },
            ),
        ]

        for label, expected_code, doc in traps:
            with self.subTest(trap=label):
                proc = _run_adf_cli("validate", "--json", stdin_text=json.dumps(doc))
                self.assertEqual(proc.returncode, 1, f"{label} should exit 1")
                report = json.loads(proc.stdout)
                self.assertFalse(report["valid"])
                matching = [e for e in report["errors"] if e["code"] == expected_code]
                self.assertTrue(matching, f"{label} missing {expected_code}: {report}")
                self.assertTrue(matching[0].get("hint"), f"{label} missing hint")

    def test_rejects_version_2_and_warns_on_stage0_layout_section(self) -> None:
        bad_version = {"version": 2, "type": "doc", "content": []}
        bad_proc = _run_adf_cli("validate", "--json", stdin_text=json.dumps(bad_version))
        self.assertEqual(bad_proc.returncode, 1)
        self.assertFalse(json.loads(bad_proc.stdout)["valid"])

        stage0_doc = {
            "version": 1,
            "type": "doc",
            "content": [
                {
                    "type": "layoutSection",
                    "content": [
                        {
                            "type": "layoutColumn",
                            "attrs": {"width": 50},
                            "content": [
                                {
                                    "type": "paragraph",
                                    "content": [{"type": "text", "text": "Left"}],
                                }
                            ],
                        },
                        {
                            "type": "layoutColumn",
                            "attrs": {"width": 50},
                            "content": [
                                {
                                    "type": "paragraph",
                                    "content": [{"type": "text", "text": "Right"}],
                                }
                            ],
                        },
                    ],
                }
            ],
        }
        proc = _run_adf_cli("validate", "--json", stdin_text=json.dumps(stage0_doc))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertTrue(report["valid"])
        self.assertEqual(report["errors"], [])
        self.assertTrue(
            any(w["code"] == "adf:confluence-stage0-node" for w in report["warnings"])
        )

    def test_exports_text_markdown_html_and_neutralizes_xss(self) -> None:
        sample_doc = {
            "version": 1,
            "type": "doc",
            "content": [
                {
                    "type": "heading",
                    "attrs": {"level": 2},
                    "content": [{"type": "text", "text": "Incident Report"}],
                },
                {
                    "type": "paragraph",
                    "content": [
                        {"type": "text", "text": "<script>alert('xss')</script> "},
                        {
                            "type": "text",
                            "text": "Bad JS",
                            "marks": [
                                {
                                    "type": "link",
                                    "attrs": {"href": "javascript:alert(1)"},
                                }
                            ],
                        },
                        {"type": "text", "text": " "},
                        {
                            "type": "text",
                            "text": "Bad Data",
                            "marks": [
                                {
                                    "type": "link",
                                    "attrs": {
                                        "href": "data:text/html,<script>alert(1)</script>"
                                    },
                                }
                            ],
                        },
                        {"type": "text", "text": " "},
                        {
                            "type": "text",
                            "text": "Mail Ops",
                            "marks": [
                                {"type": "link", "attrs": {"href": "mailto:ops@example.com"}}
                            ],
                        },
                    ],
                },
            ],
        }
        payload = json.dumps(sample_doc)

        text_proc = _run_adf_cli("export", "--format", "text", stdin_text=payload)
        self.assertEqual(text_proc.returncode, 0, text_proc.stderr)
        self.assertIn("Incident Report", text_proc.stdout)

        md_proc = _run_adf_cli("export", "--format", "markdown", stdin_text=payload)
        self.assertEqual(md_proc.returncode, 0, md_proc.stderr)
        self.assertIn("## Incident Report", md_proc.stdout)

        html_proc = _run_adf_cli("export", "--format", "html", stdin_text=payload)
        self.assertEqual(html_proc.returncode, 0, html_proc.stderr)
        self.assertNotIn("<script>", html_proc.stdout)
        self.assertNotIn("javascript:", html_proc.stdout)
        self.assertNotIn("data:text/html", html_proc.stdout)
        self.assertIn("&lt;script&gt;alert(&#39;xss&#39;)&lt;/script&gt;", html_proc.stdout)
        self.assertIn('href="mailto:ops@example.com"', html_proc.stdout)

        with tempfile.TemporaryDirectory(prefix="adf-export-") as tmp:
            doc_file = Path(tmp) / "doc.json"
            doc_file.write_text(payload, encoding="utf-8")
            file_html = _run_adf_cli("export", str(doc_file), "--format", "html")
            self.assertEqual(file_html.returncode, 0, file_html.stderr)
            self.assertIn("<h2>Incident Report</h2>", file_html.stdout)

    def test_validates_all_embedded_json_adf_docs_in_skill_markdown(self) -> None:
        md_files = sorted(SKILL_DIR.rglob("*.md"))
        self.assertEqual(len(md_files), 4)
        validated = 0
        for md_path in md_files:
            text = md_path.read_text(encoding="utf-8")
            for raw_json in JSON_BLOCK_RE.findall(text):
                stripped = raw_json.strip()
                if "[...]" in stripped:
                    continue
                parsed = json.loads(stripped)
                docs: list[dict[str, Any]] = []
                _collect_nested_adf_docs(parsed, docs)
                for doc in docs:
                    proc = _run_adf_cli("validate", "--json", stdin_text=json.dumps(doc))
                    self.assertEqual(
                        proc.returncode,
                        0,
                        f"Invalid ADF in {md_path.relative_to(REPO_ROOT)}: {proc.stdout}",
                    )
                    report = json.loads(proc.stdout)
                    self.assertTrue(report["valid"])
                    self.assertEqual(report["errors"], [])
                    validated += 1
        self.assertGreaterEqual(validated, 4)


if __name__ == "__main__":
    unittest.main()
