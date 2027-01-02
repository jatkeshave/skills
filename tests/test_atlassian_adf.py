"""Unit tests for skills/atlassian-adf metadata, schema sync, docs snippets, and adf-cli.mjs."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from lib_frontmatter import (
    CATALOG_END_MARKER,
    CATALOG_START_MARKER,
    parse_skill_file,
)

SKILL_DIR = REPO_ROOT / "skills" / "atlassian-adf"
SKILL_MD = SKILL_DIR / "SKILL.md"
ASSETS_DIR = SKILL_DIR / "assets"
CLI_PATH = SKILL_DIR / "scripts" / "adf-cli.mjs"
SYNC_SCRIPT = REPO_ROOT / "scripts" / "sync-adf-schema.py"
NODE_BIN = shutil.which("node")

JSON_BLOCK_RE = re.compile(r"```json\r?\n(.*?)```", re.DOTALL)
REL_LINK_RE = re.compile(r"\]\((\.[^)#]+)(?:#[^)]*)?\)")
INLINE_CODE_RE = re.compile(r"`[^`]*`")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
WORD_CHAR_RE = re.compile(r"[^\W_]")
NUMBERED_ITEM_RE = re.compile(r"^\s*\d+\.\s+(.*)$")
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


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


def _is_confluence_envelope(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    if value.get("representation") == "atlas_doc_format" and isinstance(
        value.get("value"), str
    ):
        return True
    if isinstance(value.get("atlas_doc_format"), dict):
        return _is_confluence_envelope(value["atlas_doc_format"])
    if isinstance(value.get("body"), dict):
        return _is_confluence_envelope(value["body"])
    return False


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


def _build_tarball_bytes(files: dict[str, dict[str, Any] | str]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for arcname, payload in files.items():
            raw = (
                payload.encode("utf-8")
                if isinstance(payload, str)
                else json.dumps(payload, indent=2).encode("utf-8")
            )
            info = tarfile.TarInfo(name=arcname)
            info.size = len(raw)
            tf.addfile(info, io.BytesIO(raw))
    return buf.getvalue()


def _sri_digest(algo: str, data: bytes) -> str:
    digest = hashlib.new(algo, data).digest()
    encoded = base64.b64encode(digest).decode("ascii")
    return f"{algo}-{encoded}"


def _write_minimal_repo_root(root: Path) -> Path:
    manifest_payloads: dict[str, dict[str, Any]] = {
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
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    (root / "README.md").write_text(
        f"# Skills\n\n{CATALOG_START_MARKER}\n\n_placeholder_\n\n{CATALOG_END_MARKER}\n",
        encoding="utf-8",
    )

    skill_md = root / "skills" / "atlassian-adf" / "SKILL.md"
    skill_md.parent.mkdir(parents=True, exist_ok=True)
    skill_md.write_text(
        '---\n'
        'name: atlassian-adf\n'
        'description: "Use when writing Atlassian Document Format v1 JSON."\n'
        'license: MIT\n'
        'compatibility: "Requires Node.js >=22.0.0"\n'
        'metadata:\n'
        '  version: "0.2.0"\n'
        '  author: "Keshav Jat"\n'
        '  category: "atlassian"\n'
        '  tags: "atlassian,adf,jira,confluence,macros,json-schema"\n'
        '  adf_format_version: "1"\n'
        '  atlaskit_adf_schema_version: "0.0.1"\n'
        '  schema_sha256: "stale"\n'
        '---\n\n'
        '# Atlassian ADF v1\n\n'
        'Validate every ADF payload before you send it.\n',
        encoding="utf-8",
    )
    return skill_md


class _RegistryServer:
    def __init__(self, metadata: dict[str, Any], tarball_bytes: bytes) -> None:
        self.metadata = metadata
        self.tarball_bytes = tarball_bytes
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def __enter__(self) -> str:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path == "/latest":
                    host, port = self.server.server_address[:2]
                    payload = dict(outer.metadata)
                    dist = dict(payload.get("dist", {}))
                    dist["tarball"] = f"http://{host}:{port}/pkg.tgz"
                    payload["dist"] = dist
                    body = json.dumps(payload).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/pkg.tgz":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(outer.tarball_bytes)))
                    self.end_headers()
                    self.wfile.write(outer.tarball_bytes)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        host, port = self._server.server_address[:2]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return f"http://{host}:{port}/latest"

    def __exit__(self, *exc: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)


class TestAtlassianAdfPackaging(unittest.TestCase):
    def test_frontmatter_unbundled_layout_assets_and_links(self) -> None:
        data, body, _start = parse_skill_file(SKILL_MD)
        self.assertEqual(data.get("name"), "atlassian-adf")
        self.assertEqual(data.get("license"), "MIT")
        self.assertEqual(data.get("compatibility"), "Requires Node.js >=22.0.0")
        desc = str(data.get("description") or "")
        self.assertTrue(desc.startswith("Use when"))

        meta = data.get("metadata")
        self.assertIsInstance(meta, dict)
        assert isinstance(meta, dict)
        self.assertEqual(meta.get("version"), "0.3.0")
        self.assertEqual(meta.get("category"), "atlassian")
        self.assertEqual(meta.get("adf_format_version"), "1")
        tags = {t.strip() for t in str(meta.get("tags") or "").split(",") if t.strip()}
        self.assertTrue({"atlassian", "adf", "jira", "confluence", "macros"}.issubset(tags))
        self.assertNotIn("schema_sha256", meta)

        full_sha = str(meta.get("full_schema_sha256") or "")
        stage0_sha = str(meta.get("stage0_schema_sha256") or "")
        self.assertRegex(full_sha, SHA256_HEX_RE)
        self.assertRegex(stage0_sha, SHA256_HEX_RE)

        # TD-1: Assets and manifest verification
        full_schema_path = ASSETS_DIR / "adf-v1-full.min.json"
        stage0_schema_path = ASSETS_DIR / "adf-v1-stage-0.min.json"
        manifest_path = ASSETS_DIR / "manifest.json"
        for asset in (full_schema_path, stage0_schema_path, manifest_path):
            self.assertTrue(asset.is_file(), f"Missing asset file: {asset}")

        full_bytes = full_schema_path.read_bytes()
        stage0_bytes = stage0_schema_path.read_bytes()
        self.assertEqual(hashlib.sha256(full_bytes).hexdigest(), full_sha)
        self.assertEqual(hashlib.sha256(stage0_bytes).hexdigest(), stage0_sha)
        self.assertIn("definitions", json.loads(full_bytes))
        self.assertIn("definitions", json.loads(stage0_bytes))

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("package"), "@atlaskit/adf-schema")
        self.assertEqual(manifest.get("version"), meta.get("atlaskit_adf_schema_version"))
        self.assertEqual(manifest["schemas"]["full"]["sha256"], full_sha)
        self.assertEqual(manifest["schemas"]["full"]["bytes"], len(full_bytes))
        self.assertEqual(manifest["schemas"]["stage0"]["sha256"], stage0_sha)
        self.assertEqual(manifest["schemas"]["stage0"]["bytes"], len(stage0_bytes))

        # TD-1: Zero-build pure ESM layout with no package.json or node_modules
        self.assertFalse(list(SKILL_DIR.rglob("package.json")))
        self.assertFalse(list(SKILL_DIR.rglob("node_modules")))
        expected_modules = (
            SKILL_DIR / "scripts" / "adf-cli.mjs",
            SKILL_DIR / "scripts" / "lib" / "types.mjs",
            SKILL_DIR / "scripts" / "lib" / "confluence.mjs",
            SKILL_DIR / "scripts" / "lib" / "diagnostics.mjs",
            SKILL_DIR / "scripts" / "lib" / "validate.mjs",
            SKILL_DIR / "scripts" / "lib" / "exporters" / "to-text.mjs",
            SKILL_DIR / "scripts" / "lib" / "exporters" / "to-markdown.mjs",
            SKILL_DIR / "scripts" / "lib" / "exporters" / "to-html.mjs",
            SKILL_DIR
            / "scripts"
            / "vendor"
            / "cfworker-json-schema"
            / "LICENSE.cfworker-json-schema",
            SKILL_DIR / "scripts" / "vendor" / "cfworker-json-schema" / "index.mjs",
        )
        for mod_path in expected_modules:
            self.assertTrue(mod_path.is_file(), f"Missing unbundled file: {mod_path}")
        self.assertLess(CLI_PATH.stat().st_size, 25_000, "adf-cli.mjs must be unbundled")

        rel_links = REL_LINK_RE.findall(body)
        self.assertGreaterEqual(len(rel_links), 5)
        for rel in rel_links:
            target = (SKILL_DIR / rel).resolve()
            self.assertTrue(target.exists(), f"Broken link in SKILL.md: {rel}")

        expected_refs = (
            "block-nodes.md",
            "inline-and-marks.md",
            "jira-patterns.md",
            "confluence-and-macros.md",
        )
        for ref_name in expected_refs:
            ref_path = SKILL_DIR / "references" / ref_name
            self.assertTrue(ref_path.is_file(), f"Missing reference: {ref_name}")
            self.assertIn(f"./references/{ref_name}", body)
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


class TestSyncAdfSchemaScript(unittest.TestCase):
    def _run_sync(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }
        return subprocess.run(
            [sys.executable, str(SYNC_SCRIPT), *args],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_extracts_schemas_updates_frontmatter_and_handles_idempotence_and_force(
        self,
    ) -> None:
        full_schema = {
            "$schema": "http://json-schema.org/draft-04/schema#",
            "description": "Synthetic full schema",
            "definitions": {"doc_node": {"type": "object"}},
        }
        stage0_schema = {
            "$schema": "http://json-schema.org/draft-04/schema#",
            "description": "Synthetic stage-0 schema",
            "definitions": {
                "doc_node": {"type": "object"},
                "multiBodiedExtension_node": {"type": "object"},
            },
        }
        tgz = _build_tarball_bytes(
            {
                "package/package.json": {"name": "@atlaskit/adf-schema", "version": "58.1.2"},
                "package/dist/json-schema/v1/full.json": full_schema,
                "package/dist/json-schema/v1/stage-0.json": stage0_schema,
            }
        )
        meta = {
            "name": "@atlaskit/adf-schema",
            "version": "58.1.2",
            "dist": {"integrity": _sri_digest("sha512", tgz)},
        }

        with tempfile.TemporaryDirectory(prefix="adf-sync-") as tmp:
            root = Path(tmp)
            skill_md = _write_minimal_repo_root(root)
            with _RegistryServer(meta, tgz) as registry_url:
                # 1. --schema-only skips catalog.json creation
                first = self._run_sync(
                    "--root",
                    str(root),
                    "--registry-url",
                    registry_url,
                    "--schema-only",
                )
                self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
                self.assertFalse((root / "catalog.json").exists())

                fm, _body, _line = parse_skill_file(skill_md)
                fm_meta = fm["metadata"]
                self.assertEqual(fm_meta["atlaskit_adf_schema_version"], "58.1.2")
                self.assertNotIn("schema_sha256", fm_meta)

                full_min = (
                    root / "skills" / "atlassian-adf" / "assets" / "adf-v1-full.min.json"
                ).read_bytes()
                stage0_min = (
                    root / "skills" / "atlassian-adf" / "assets" / "adf-v1-stage-0.min.json"
                ).read_bytes()
                self.assertNotIn(b"\n  ", full_min)
                self.assertEqual(
                    fm_meta["full_schema_sha256"],
                    hashlib.sha256(full_min).hexdigest(),
                )
                self.assertEqual(
                    fm_meta["stage0_schema_sha256"],
                    hashlib.sha256(stage0_min).hexdigest(),
                )

                manifest_file = (
                    root / "skills" / "atlassian-adf" / "assets" / "manifest.json"
                )
                first_manifest = json.loads(manifest_file.read_text(encoding="utf-8"))

                # 2. Second run without --force skips schema writes idempotently
                second = self._run_sync(
                    "--root",
                    str(root),
                    "--registry-url",
                    registry_url,
                )
                self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
                second_manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
                self.assertEqual(
                    second_manifest["updatedAt"], first_manifest["updatedAt"]
                )
                self.assertTrue((root / "catalog.json").is_file())

                # 3. --force rewrites assets even when digests match
                forced = self._run_sync(
                    "--root",
                    str(root),
                    "--registry-url",
                    registry_url,
                    "--force",
                )
                self.assertEqual(forced.returncode, 0, forced.stdout + forced.stderr)

    def test_rejects_sri_mismatch_and_missing_tar_entries_atomically(self) -> None:
        tgz = _build_tarball_bytes(
            {
                "package/json-schema/v1/full.json": {"definitions": {}},
                "package/json-schema/v1/stage-0.json": {"definitions": {}},
            }
        )
        bad_sri_meta = {
            "name": "@atlaskit/adf-schema",
            "version": "58.2.0",
            "dist": {"integrity": _sri_digest("sha256", b"tampered-bytes")},
        }

        with tempfile.TemporaryDirectory(prefix="adf-sync-err-") as tmp:
            root = Path(tmp)
            skill_md = _write_minimal_repo_root(root)
            before_skill = skill_md.read_bytes()

            with _RegistryServer(bad_sri_meta, tgz) as registry_url:
                proc = self._run_sync(
                    "--root",
                    str(root),
                    "--registry-url",
                    registry_url,
                    "--schema-only",
                )
                self.assertEqual(proc.returncode, 1)
                self.assertIn("integrity", (proc.stderr + proc.stdout).lower())
                self.assertEqual(skill_md.read_bytes(), before_skill)
                self.assertFalse(
                    (root / "skills" / "atlassian-adf" / "assets" / "manifest.json").exists()
                )

            incomplete_tgz = _build_tarball_bytes(
                {"package/json-schema/v1/full.json": {"definitions": {}}}
            )
            incomplete_meta = {
                "name": "@atlaskit/adf-schema",
                "version": "58.2.0",
                "dist": {"integrity": _sri_digest("sha384", incomplete_tgz)},
            }
            with _RegistryServer(incomplete_meta, incomplete_tgz) as registry_url:
                proc2 = self._run_sync(
                    "--root",
                    str(root),
                    "--registry-url",
                    registry_url,
                    "--schema-only",
                )
                self.assertEqual(proc2.returncode, 1)
                self.assertEqual(skill_md.read_bytes(), before_skill)


@unittest.skipUnless(NODE_BIN is not None, "Node.js not installed")
class TestAtlassianAdfCli(unittest.TestCase):
    def test_help_and_invalid_flags(self) -> None:
        self.assertEqual(_run_adf_cli("--help").returncode, 0)
        self.assertEqual(_run_adf_cli("-h").returncode, 0)
        self.assertEqual(_run_adf_cli("export", "--format", "invalid").returncode, 1)
        self.assertEqual(_run_adf_cli("validate", "--unknown-flag").returncode, 1)
        self.assertEqual(_run_adf_cli("validate", "--target", "bitbucket").returncode, 1)
        self.assertEqual(_run_adf_cli("validate", "--target").returncode, 1)
        self.assertEqual(_run_adf_cli("wrap", "--api", "v3").returncode, 1)
        self.assertEqual(_run_adf_cli("wrap", "--api").returncode, 1)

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
            {"valid": True, "target": "jira", "errors": [], "warnings": []},
        )

        with tempfile.TemporaryDirectory(prefix="adf-fixture-") as tmp:
            doc_file = Path(tmp) / "valid.json"
            doc_file.write_text(payload, encoding="utf-8")
            file_proc = _run_adf_cli("validate", str(doc_file), "--json")
            self.assertEqual(file_proc.returncode, 0, file_proc.stderr)
            self.assertEqual(
                json.loads(file_proc.stdout),
                {"valid": True, "target": "jira", "errors": [], "warnings": []},
            )

    def test_rejects_all_seven_documented_adf_traps_across_both_targets(self) -> None:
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

        for target in ("jira", "confluence"):
            for label, expected_code, doc in traps:
                with self.subTest(target=target, trap=label):
                    proc = _run_adf_cli(
                        "validate",
                        "--target",
                        target,
                        "--json",
                        stdin_text=json.dumps(doc),
                    )
                    self.assertEqual(proc.returncode, 1, f"{label} ({target}) should exit 1")
                    report = json.loads(proc.stdout)
                    self.assertFalse(report["valid"])
                    self.assertEqual(report["target"], target)
                    matching = [e for e in report["errors"] if e["code"] == expected_code]
                    self.assertTrue(matching, f"{label} missing {expected_code}: {report}")
                    self.assertTrue(matching[0].get("hint"), f"{label} missing hint")

    def test_confluence_stage0_nodes_and_layout_column_3_value_bva(self) -> None:
        def make_layout_doc(col_count: int) -> dict[str, Any]:
            width = round(100 / max(1, col_count), 2)
            return {
                "version": 1,
                "type": "doc",
                "content": [
                    {
                        "type": "layoutSection",
                        "content": [
                            {
                                "type": "layoutColumn",
                                "attrs": {"width": width},
                                "content": [
                                    {
                                        "type": "paragraph",
                                        "content": [{"type": "text", "text": f"Col {idx}"}],
                                    }
                                ],
                            }
                            for idx in range(col_count)
                        ],
                    }
                ],
            }

        # 3-value BVA on Confluence layoutSection column range [1, 5]: 0 fails, 1..5 pass, 6 fails
        for invalid_cols in (0, 6):
            with self.subTest(invalid_cols=invalid_cols):
                bad = _run_adf_cli(
                    "validate",
                    "--target",
                    "confluence",
                    "--json",
                    stdin_text=json.dumps(make_layout_doc(invalid_cols)),
                )
                self.assertEqual(bad.returncode, 1)
                self.assertFalse(json.loads(bad.stdout)["valid"])

        for valid_cols in (1, 2, 3, 4, 5):
            with self.subTest(valid_cols=valid_cols):
                ok = _run_adf_cli(
                    "validate",
                    "--target=confluence",
                    "--json",
                    stdin_text=json.dumps(make_layout_doc(valid_cols)),
                )
                self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
                report = json.loads(ok.stdout)
                self.assertTrue(report["valid"])
                self.assertEqual(report["target"], "confluence")
                self.assertFalse(report["unwrapped"])
                self.assertEqual(report["warnings"], [])

        # Contrast under --target jira: 2-column layoutSection warns; syncBlock & bodiedSyncBlock pass confluence silently
        jira_2col = _run_adf_cli(
            "validate",
            "--target",
            "jira",
            "--json",
            stdin_text=json.dumps(make_layout_doc(2)),
        )
        self.assertEqual(jira_2col.returncode, 0)
        self.assertTrue(
            any(
                w["code"] == "adf:confluence-stage0-node"
                for w in json.loads(jira_2col.stdout)["warnings"]
            )
        )

        sync_doc = {
            "version": 1,
            "type": "doc",
            "content": [
                {
                    "type": "bodiedSyncBlock",
                    "attrs": {"resourceId": "res-banner", "localId": "loc-1"},
                    "content": [
                        {
                            "type": "paragraph",
                            "content": [{"type": "text", "text": "Synced source"}],
                        }
                    ],
                },
                {
                    "type": "syncBlock",
                    "attrs": {"resourceId": "res-shared", "localId": "loc-2"},
                },
            ],
        }
        conf_sync = _run_adf_cli(
            "validate", "--target", "confluence", "--json", stdin_text=json.dumps(sync_doc)
        )
        self.assertEqual(conf_sync.returncode, 0, conf_sync.stdout + conf_sync.stderr)
        self.assertEqual(json.loads(conf_sync.stdout)["warnings"], [])

        jira_sync = _run_adf_cli(
            "validate", "--target", "jira", "--json", stdin_text=json.dumps(sync_doc)
        )
        self.assertTrue(
            any(
                w["code"] == "adf:confluence-stage0-node"
                for w in json.loads(jira_sync.stdout)["warnings"]
            )
        )

    def test_confluence_macro_extension_envelopes_and_extension_frame_exports(self) -> None:
        valid_macro_doc = {
            "version": 1,
            "type": "doc",
            "content": [
                {
                    "type": "extension",
                    "attrs": {
                        "extensionType": "com.atlassian.confluence.macro.core",
                        "extensionKey": "toc",
                        "layout": "default",
                        "localId": "ext-toc-1",
                    },
                },
                {
                    "type": "paragraph",
                    "content": [
                        {"type": "text", "text": "Status: "},
                        {
                            "type": "inlineExtension",
                            "attrs": {
                                "extensionType": "com.atlassian.ecosystem",
                                "extensionKey": "inline-badge",
                                "parameters": {"guestParams": {"label": "LIVE"}},
                            },
                        },
                    ],
                },
                {
                    "type": "bodiedExtension",
                    "attrs": {
                        "extensionType": "com.atlassian.confluence.macro.core",
                        "extensionKey": "details",
                        "layout": "wide",
                        "parameters": {"macroParams": {"id": {"value": "meta-1"}}},
                    },
                    "content": [
                        {
                            "type": "paragraph",
                            "content": [{"type": "text", "text": "Bodied macro text"}],
                        }
                    ],
                },
                {
                    "type": "multiBodiedExtension",
                    "attrs": {
                        "extensionType": "com.atlassian.ecosystem",
                        "extensionKey": "forge-tabs",
                        "layout": "full-width",
                        "localId": "mbe-1",
                        "parameters": {
                            "guestParams": {
                                "tabs": [{"title": "Tab A"}, {"title": "Tab B"}]
                            }
                        },
                    },
                    "content": [
                        {
                            "type": "extensionFrame",
                            "content": [
                                {
                                    "type": "paragraph",
                                    "content": [
                                        {"type": "text", "text": "Frame One <unsafe>"}
                                    ],
                                }
                            ],
                        },
                        {
                            "type": "extensionFrame",
                            "content": [
                                {
                                    "type": "paragraph",
                                    "content": [{"type": "text", "text": "Frame Two"}],
                                }
                            ],
                        },
                    ],
                },
            ],
        }

        proc = _run_adf_cli(
            "validate",
            "--target",
            "confluence",
            "--json",
            stdin_text=json.dumps(valid_macro_doc),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertTrue(report["valid"])
        self.assertEqual(report["errors"], [])
        runtime_warns = [
            w for w in report["warnings"] if w["code"] == "adf:extension-runtime-parameters"
        ]
        self.assertEqual(len(runtime_warns), 3)

        # Exporters must render extensionFrame bodies without dropping content and escape HTML
        payload = json.dumps(valid_macro_doc)
        txt = _run_adf_cli("export", "--format", "text", stdin_text=payload)
        self.assertEqual(txt.returncode, 0, txt.stderr)
        self.assertIn("Frame One <unsafe>", txt.stdout)
        self.assertIn("Frame Two", txt.stdout)

        md = _run_adf_cli("export", "--format", "markdown", stdin_text=payload)
        self.assertEqual(md.returncode, 0, md.stderr)
        self.assertIn("Frame One <unsafe>", md.stdout)
        self.assertIn("Frame Two", md.stdout)

        html = _run_adf_cli("export", "--format", "html", stdin_text=payload)
        self.assertEqual(html.returncode, 0, html.stderr)
        self.assertIn("adf-extension-frame", html.stdout)
        self.assertIn("Frame One &lt;unsafe&gt;", html.stdout)
        self.assertIn("Frame Two", html.stdout)
        self.assertNotIn("<unsafe>", html.stdout)

        # Negative single-mutation cases for TD-3 macro envelope validation
        invalid_macro_cases: list[tuple[str, str, dict[str, Any]]] = [
            (
                "missing extensionType",
                "adf:extension-type-required",
                {
                    "type": "extension",
                    "attrs": {"extensionKey": "toc"},
                },
            ),
            (
                "empty extensionKey",
                "adf:extension-key-required",
                {
                    "type": "extension",
                    "attrs": {
                        "extensionType": "com.atlassian.ecosystem",
                        "extensionKey": "",
                    },
                },
            ),
            (
                "invalid extension layout",
                "adf:extension-invalid-layout",
                {
                    "type": "extension",
                    "attrs": {
                        "extensionType": "com.atlassian.ecosystem",
                        "extensionKey": "macro-a",
                        "layout": "center",
                    },
                },
            ),
            (
                "empty extension localId",
                "adf:extension-invalid-local-id",
                {
                    "type": "extension",
                    "attrs": {
                        "extensionType": "com.atlassian.ecosystem",
                        "extensionKey": "macro-a",
                        "localId": "",
                    },
                },
            ),
            (
                "array attrs.parameters",
                "adf:extension-parameters-type",
                {
                    "type": "extension",
                    "attrs": {
                        "extensionType": "com.atlassian.ecosystem",
                        "extensionKey": "macro-a",
                        "parameters": ["tab1", "tab2"],
                    },
                },
            ),
            (
                "null attrs.parameters",
                "adf:extension-parameters-type",
                {
                    "type": "extension",
                    "attrs": {
                        "extensionType": "com.atlassian.ecosystem",
                        "extensionKey": "macro-a",
                        "parameters": None,
                    },
                },
            ),
            (
                "primitive attrs.parameters",
                "adf:extension-parameters-type",
                {
                    "type": "extension",
                    "attrs": {
                        "extensionType": "com.atlassian.ecosystem",
                        "extensionKey": "macro-a",
                        "parameters": "id=release-meta",
                    },
                },
            ),
            (
                "empty bodiedExtension content",
                "adf:bodied-extension-empty-content",
                {
                    "type": "bodiedExtension",
                    "attrs": {
                        "extensionType": "com.atlassian.confluence.macro.core",
                        "extensionKey": "details",
                    },
                    "content": [],
                },
            ),
            (
                "non-extensionFrame child in multiBodiedExtension",
                "adf:multi-bodied-extension-frames",
                {
                    "type": "multiBodiedExtension",
                    "attrs": {
                        "extensionType": "com.atlassian.ecosystem",
                        "extensionKey": "forge-tabs",
                    },
                    "content": [
                        {
                            "type": "paragraph",
                            "content": [{"type": "text", "text": "Wrong direct child"}],
                        }
                    ],
                },
            ),
        ]

        for label, expected_code, node in invalid_macro_cases:
            with self.subTest(macro_case=label):
                doc = {"version": 1, "type": "doc", "content": [node]}
                bad_proc = _run_adf_cli(
                    "validate",
                    "--target",
                    "confluence",
                    "--json",
                    stdin_text=json.dumps(doc),
                )
                self.assertEqual(bad_proc.returncode, 1, f"{label} should fail")
                bad_report = json.loads(bad_proc.stdout)
                self.assertFalse(bad_report["valid"])
                codes = [e["code"] for e in bad_report["errors"]]
                self.assertIn(expected_code, codes, f"{label}: got {bad_report}")

    def test_confluence_wrap_unwrap_and_diagnostic_errors(self) -> None:
        base_doc = {
            "version": 1,
            "type": "doc",
            "content": [
                {
                    "type": "heading",
                    "attrs": {"level": 2},
                    "content": [{"type": "text", "text": "Confluence Runbook"}],
                },
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": "All systems healthy."}],
                },
            ],
        }

        # wrap --api v2 (default) & --api v1
        wrap_v2 = _run_adf_cli("wrap", stdin_text=json.dumps(base_doc))
        self.assertEqual(wrap_v2.returncode, 0, wrap_v2.stderr)
        v2_body = json.loads(wrap_v2.stdout)
        self.assertEqual(v2_body["representation"], "atlas_doc_format")
        self.assertIsInstance(v2_body["value"], str)
        self.assertEqual(json.loads(v2_body["value"]), base_doc)

        wrap_v1 = _run_adf_cli("wrap", "--api", "v1", stdin_text=json.dumps(base_doc))
        self.assertEqual(wrap_v1.returncode, 0, wrap_v1.stderr)
        v1_body = json.loads(wrap_v1.stdout)
        self.assertEqual(
            v1_body["atlas_doc_format"]["representation"], "atlas_doc_format"
        )
        self.assertEqual(json.loads(v1_body["atlas_doc_format"]["value"]), base_doc)

        # wrap must reject invalid ADF before wrapping
        bad_wrap = _run_adf_cli(
            "wrap",
            stdin_text=json.dumps(
                {
                    "version": 1,
                    "type": "doc",
                    "content": [
                        {"type": "paragraph", "content": [{"type": "text", "text": ""}]}
                    ],
                }
            ),
        )
        self.assertEqual(bad_wrap.returncode, 1)

        # All supported Confluence wrapper shapes for unwrap, validate --target confluence, and export --unwrap
        envelopes: list[tuple[str, Any, bool]] = [
            ("v2 body", v2_body, True),
            ("v2 page wrapper", {"id": "99", "title": "T", "body": v2_body}, True),
            (
                "v1 content / v2 GET wrapper",
                {"id": "99", "body": {"atlas_doc_format": v2_body}},
                True,
            ),
            ("v1 body wrapper", v1_body, True),
            ("bare JSON-encoded ADF string", json.dumps(base_doc), False),
        ]

        for label, env_payload, supports_validate_and_export in envelopes:
            raw = json.dumps(env_payload)
            with self.subTest(envelope=label):
                unwrapped_proc = _run_adf_cli("unwrap", stdin_text=raw)
                self.assertEqual(unwrapped_proc.returncode, 0, unwrapped_proc.stderr)
                self.assertEqual(json.loads(unwrapped_proc.stdout), base_doc)

                if supports_validate_and_export:
                    val_proc = _run_adf_cli(
                        "validate", "--target", "confluence", "--json", stdin_text=raw
                    )
                    self.assertEqual(val_proc.returncode, 0, val_proc.stderr)
                    val_report = json.loads(val_proc.stdout)
                    self.assertTrue(val_report["valid"])
                    self.assertTrue(val_report["unwrapped"])

                    exp_proc = _run_adf_cli(
                        "export", "--format", "markdown", "--unwrap", stdin_text=raw
                    )
                    self.assertEqual(exp_proc.returncode, 0, exp_proc.stderr)
                    self.assertIn("## Confluence Runbook", exp_proc.stdout)

        # Unstringified value object -> adf:confluence-value-not-string
        unstringified = json.dumps(
            {"body": {"representation": "atlas_doc_format", "value": base_doc}}
        )
        unstr_val = _run_adf_cli(
            "validate", "--target", "confluence", "--json", stdin_text=unstringified
        )
        self.assertEqual(unstr_val.returncode, 1)
        self.assertTrue(
            any(
                e["code"] == "adf:confluence-value-not-string"
                for e in json.loads(unstr_val.stdout)["errors"]
            )
        )
        unstr_unwrap = _run_adf_cli("unwrap", stdin_text=unstringified)
        self.assertEqual(unstr_unwrap.returncode, 1)
        self.assertIn("adf:confluence-value-not-string", unstr_unwrap.stderr)

        # Storage XHTML representation -> adf:confluence-storage-not-adf
        for storage_payload in (
            {"representation": "storage", "value": "<p>Runbook</p>"},
            {"body": {"storage": {"representation": "storage", "value": "<p>Runbook</p>"}}},
        ):
            raw_storage = json.dumps(storage_payload)
            st_val = _run_adf_cli(
                "validate", "--target", "confluence", "--json", stdin_text=raw_storage
            )
            self.assertEqual(st_val.returncode, 1)
            self.assertTrue(
                any(
                    e["code"] == "adf:confluence-storage-not-adf"
                    for e in json.loads(st_val.stdout)["errors"]
                )
            )
            st_unwrap = _run_adf_cli("unwrap", stdin_text=raw_storage)
            self.assertEqual(st_unwrap.returncode, 1)
            self.assertIn("adf:confluence-storage-not-adf", st_unwrap.stderr)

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

    def test_seeded_property_roundtrip_and_fuzz_invariants(self) -> None:
        rng = random.Random(20261229)
        colors = ("neutral", "purple", "blue", "red", "yellow", "green")
        panel_types = ("info", "note", "tip", "warning", "error", "success")

        for seed_idx in range(20):
            cols = rng.randint(1, 5)
            width = round(100 / cols, 2)
            doc = {
                "version": 1,
                "type": "doc",
                "content": [
                    {
                        "type": "panel",
                        "attrs": {"panelType": rng.choice(panel_types)},
                        "content": [
                            {
                                "type": "paragraph",
                                "content": [
                                    {"type": "text", "text": f"Case {seed_idx} "},
                                    {
                                        "type": "status",
                                        "attrs": {
                                            "text": f"S{seed_idx}",
                                            "color": rng.choice(colors),
                                        },
                                    },
                                ],
                            }
                        ],
                    },
                    {
                        "type": "layoutSection",
                        "content": [
                            {
                                "type": "layoutColumn",
                                "attrs": {"width": width},
                                "content": [
                                    {
                                        "type": "paragraph",
                                        "content": [
                                            {"type": "text", "text": f"Cell {c}"}
                                        ],
                                    }
                                ],
                            }
                            for c in range(cols)
                        ],
                    },
                ],
            }
            api = "v2" if seed_idx % 2 == 0 else "v1"
            wrapped = _run_adf_cli("wrap", "--api", api, stdin_text=json.dumps(doc))
            self.assertEqual(wrapped.returncode, 0, f"seed {seed_idx}: {wrapped.stderr}")
            unwrapped = _run_adf_cli("unwrap", stdin_text=wrapped.stdout)
            self.assertEqual(unwrapped.returncode, 0, f"seed {seed_idx}: {unwrapped.stderr}")
            self.assertEqual(json.loads(unwrapped.stdout), doc)

        # Malformed / adversarial fuzz corpus must exit 0 or 1 cleanly without crashing
        fuzz_inputs = [
            "",
            "{",
            "null",
            "[]",
            "42",
            '"not-json-inside-string"',
            json.dumps({"representation": "atlas_doc_format", "value": "{broken"}),
            json.dumps({"representation": "atlas_doc_format", "value": "123"}),
            json.dumps({"version": 1, "type": "doc", "content": [None, 7, "x"]}),
            json.dumps({"body": None}),
        ]
        for raw_in in fuzz_inputs:
            for subcmd in (
                ("validate", "--target", "confluence", "--json"),
                ("unwrap",),
                ("wrap",),
                ("export", "--format", "html", "--unwrap"),
            ):
                proc = _run_adf_cli(*subcmd, stdin_text=raw_in)
                self.assertIn(proc.returncode, (0, 1), f"{subcmd} crashed on {raw_in!r}")
                self.assertNotIn("TypeError:", proc.stderr)
                self.assertNotIn("ReferenceError:", proc.stderr)

    def test_validates_all_embedded_json_adf_docs_in_skill_markdown(self) -> None:
        md_files = sorted(SKILL_DIR.rglob("*.md"))
        self.assertEqual(len(md_files), 5)
        validated = 0
        for md_path in md_files:
            target = (
                "confluence"
                if md_path.name == "confluence-and-macros.md"
                else "jira"
            )
            text = md_path.read_text(encoding="utf-8")
            for raw_json in JSON_BLOCK_RE.findall(text):
                stripped = raw_json.strip()
                if "[...]" in stripped or "<minified-json-string>" in stripped:
                    continue
                parsed = json.loads(stripped)
                if target == "confluence" and _is_confluence_envelope(parsed):
                    proc = _run_adf_cli(
                        "validate",
                        "--target",
                        "confluence",
                        "--json",
                        stdin_text=json.dumps(parsed),
                    )
                    self.assertEqual(
                        proc.returncode,
                        0,
                        f"Invalid Confluence envelope in {md_path.name}: {proc.stdout}",
                    )
                    validated += 1
                    continue

                docs: list[dict[str, Any]] = []
                _collect_nested_adf_docs(parsed, docs)
                for doc in docs:
                    proc = _run_adf_cli(
                        "validate",
                        "--target",
                        target,
                        "--json",
                        stdin_text=json.dumps(doc),
                    )
                    self.assertEqual(
                        proc.returncode,
                        0,
                        f"Invalid ADF ({target}) in {md_path.relative_to(REPO_ROOT)}: {proc.stdout}",
                    )
                    report = json.loads(proc.stdout)
                    self.assertTrue(report["valid"])
                    self.assertEqual(report["errors"], [])
                    validated += 1
        self.assertGreaterEqual(validated, 7)

    def test_draft_version_rule_and_cross_skill_escalations(self) -> None:
        skill_text = SKILL_MD.read_text(encoding="utf-8")
        conf_text = (SKILL_DIR / "references" / "confluence-and-macros.md").read_text(
            encoding="utf-8"
        )

        self.assertNotIn("increment `version.number` by `1` on every `PUT`", conf_text)
        self.assertIn('"draft"', skill_text)
        self.assertIn("version.number", skill_text)
        self.assertIn('"draft"', conf_text)
        self.assertIn("version.number", conf_text)
        self.assertIn("1", conf_text)
        self.assertIn("REQUIRED SUB-SKILL: Use confluence-cloud", skill_text)
        self.assertIn("REQUIRED SUB-SKILL: Use jira-cloud", skill_text)
        self.assertIn("confluence-cloud", conf_text)


if __name__ == "__main__":
    unittest.main()
