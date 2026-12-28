"""Sync @atlaskit/adf-schema full.json and stage-0.json into skills/atlassian-adf/assets/.

Stdlib-only Python 3.12+ CLI.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import hmac
import io
import json
import re
import subprocess
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib_frontmatter import (
    SEMVER_RE,
    FrontmatterError,
    default_repo_root,
    parse_frontmatter,
    parse_skill_file,
)

PACKAGE_NAME = "@atlaskit/adf-schema"
DEFAULT_REGISTRY_URL = "https://registry.npmjs.org/@atlaskit/adf-schema/latest"
SUPPORTED_SRI_ALGOS = ("sha512", "sha384", "sha256")
HTTP_TIMEOUT_SECONDS = 30
USER_AGENT = "jatkeshave-skills-adf-sync/1.0"

FULL_SCHEMA_SUFFIX = "/json-schema/v1/full.json"
STAGE0_SCHEMA_SUFFIX = "/json-schema/v1/stage-0.json"
FULL_ASSET_NAME = "adf-v1-full.min.json"
STAGE0_ASSET_NAME = "adf-v1-stage-0.min.json"
MANIFEST_NAME = "manifest.json"


class SyncError(ValueError):
    """Raised when registry metadata, tarball integrity, or schema extraction fails."""


@dataclass(frozen=True)
class RegistryDist:
    version: str
    tarball_url: str
    integrity: str


@dataclass(frozen=True)
class ExtractedSchema:
    source_path: str
    minified_bytes: bytes
    sha256: str


def _fetch_bytes(url: str, accept: str) -> bytes:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise SyncError(f"Unsupported URL scheme in {url!r}; expected http or https.")
    req = urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": USER_AGENT,
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
            return resp.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SyncError(f"Network request failed for {url!r}: {exc}") from exc


def parse_registry_metadata(raw_bytes: bytes) -> RegistryDist:
    """Parse and validate npm registry latest metadata payload."""
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SyncError(f"Invalid JSON in npm registry metadata: {exc}") from exc

    if not isinstance(payload, dict):
        raise SyncError("Registry metadata root must be a JSON object.")

    version = payload.get("version")
    if not isinstance(version, str) or not SEMVER_RE.match(version.strip()):
        raise SyncError(f"Invalid or missing SemVer package version: {version!r}.")

    dist = payload.get("dist")
    if not isinstance(dist, dict):
        raise SyncError("Registry metadata is missing 'dist' object.")

    tarball_url = dist.get("tarball")
    if not isinstance(tarball_url, str) or not tarball_url.strip():
        raise SyncError("Registry metadata is missing 'dist.tarball' URL.")

    integrity = dist.get("integrity")
    if not isinstance(integrity, str) or not integrity.strip():
        raise SyncError("Registry metadata is missing 'dist.integrity' SRI string.")

    return RegistryDist(
        version=version.strip(),
        tarball_url=tarball_url.strip(),
        integrity=integrity.strip(),
    )


def verify_sri_integrity(data: bytes, integrity: str) -> None:
    """Verify Subresource Integrity (sha512, sha384, or sha256) using constant-time digest checks."""
    tokens = [tok.strip() for tok in integrity.split() if tok.strip()]
    checked = 0

    for token in tokens:
        algo, sep, b64_expected = token.partition("-")
        algo_lower = algo.lower()
        if not sep or algo_lower not in SUPPORTED_SRI_ALGOS or not b64_expected:
            continue
        # Strip optional SRI options suffix (?...) per W3C SRI spec
        b64_clean = b64_expected.split("?", 1)[0]
        try:
            expected_digest = base64.b64decode(b64_clean, validate=True)
        except binascii.Error as exc:
            raise SyncError(f"Malformed base64 in SRI integrity {token!r}: {exc}") from exc

        actual_digest = hashlib.new(algo_lower, data).digest()
        checked += 1
        if not hmac.compare_digest(actual_digest, expected_digest):
            raise SyncError(
                f"Tarball SRI integrity mismatch for {algo_lower} (expected {token!r})."
            )

    if checked == 0:
        raise SyncError(
            f"Unsupported or malformed SRI integrity {integrity!r}; "
            f"expected one of {', '.join(SUPPORTED_SRI_ALGOS)}."
        )


def _minify_schema_bytes(raw_bytes: bytes, source_path: str) -> ExtractedSchema:
    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SyncError(f"Invalid JSON in tarball member {source_path!r}: {exc}") from exc

    if not isinstance(parsed, dict) or not isinstance(parsed.get("definitions"), dict):
        raise SyncError(
            f"Schema {source_path!r} must be a JSON object containing 'definitions'."
        )

    minified_text = json.dumps(parsed, separators=(",", ":"), ensure_ascii=False)
    minified_bytes = minified_text.encode("utf-8")
    digest = hashlib.sha256(minified_bytes).hexdigest()
    return ExtractedSchema(
        source_path=source_path,
        minified_bytes=minified_bytes,
        sha256=digest,
    )


def extract_schemas_from_tarball(
    tarball_bytes: bytes,
) -> tuple[ExtractedSchema, ExtractedSchema]:
    """Extract and minify v1/full.json and v1/stage-0.json purely in memory."""
    full_candidates: list[tuple[str, bytes]] = []
    stage0_candidates: list[tuple[str, bytes]] = []

    try:
        with tarfile.open(fileobj=io.BytesIO(tarball_bytes), mode="r:gz") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                norm_name = member.name.replace("\\", "/").lstrip("./")
                parts = [p for p in norm_name.split("/") if p]
                if ".." in parts:
                    raise SyncError(f"Unsafe path traversal entry in tarball: {member.name!r}")
                canonical = "/" + "/".join(parts)
                if canonical.endswith(FULL_SCHEMA_SUFFIX):
                    extracted = tf.extractfile(member)
                    if extracted is not None:
                        full_candidates.append(("/".join(parts), extracted.read()))
                elif canonical.endswith(STAGE0_SCHEMA_SUFFIX):
                    extracted = tf.extractfile(member)
                    if extracted is not None:
                        stage0_candidates.append(("/".join(parts), extracted.read()))
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise SyncError(f"Failed to read gzip tarball in memory: {exc}") from exc

    if not full_candidates:
        raise SyncError(f"Tarball does not contain {FULL_SCHEMA_SUFFIX!r}.")
    if not stage0_candidates:
        raise SyncError(f"Tarball does not contain {STAGE0_SCHEMA_SUFFIX!r}.")

    # Prefer shortest canonical path (e.g. package/dist/json-schema/v1/full.json)
    full_candidates.sort(key=lambda item: (len(item[0]), item[0]))
    stage0_candidates.sort(key=lambda item: (len(item[0]), item[0]))

    full_schema = _minify_schema_bytes(full_candidates[0][1], full_candidates[0][0])
    stage0_schema = _minify_schema_bytes(stage0_candidates[0][1], stage0_candidates[0][0])
    return full_schema, stage0_schema


def rewrite_skill_frontmatter(
    skill_text: str,
    *,
    schema_version: str,
    full_sha256: str,
    stage0_sha256: str,
) -> str:
    """Update SKILL.md metadata fields while preserving surrounding prose and comments."""
    lines = skill_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        raise SyncError("SKILL.md must begin with YAML frontmatter delimiter '---'.")

    closing_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() in {"---", "..."}:
            closing_idx = idx
            break
    if closing_idx is None:
        raise SyncError("SKILL.md is missing closing YAML frontmatter delimiter '---'.")

    fm_lines = lines[1:closing_idx]
    body_lines = lines[closing_idx:]

    meta_idx: int | None = None
    for idx, raw in enumerate(fm_lines):
        if re.match(r"^metadata\s*:\s*(?:#.*)?$", raw):
            meta_idx = idx
            break

    managed_keys = {
        "atlaskit_adf_schema_version",
        "full_schema_sha256",
        "stage0_schema_sha256",
        "schema_sha256",
    }
    replacement_entries = [
        f'  atlaskit_adf_schema_version: "{schema_version}"',
        f'  full_schema_sha256: "{full_sha256}"',
        f'  stage0_schema_sha256: "{stage0_sha256}"',
    ]

    if meta_idx is None:
        new_fm = [*fm_lines, "metadata:", *replacement_entries]
    else:
        block_end = meta_idx + 1
        while block_end < len(fm_lines):
            candidate = fm_lines[block_end]
            if not candidate.strip() or candidate.lstrip().startswith("#"):
                block_end += 1
                continue
            if candidate.startswith("  "):
                block_end += 1
                continue
            break

        kept_meta: list[str] = []
        for entry_line in fm_lines[meta_idx + 1 : block_end]:
            key_match = re.match(r"^\s+([A-Za-z0-9_-]+)\s*:", entry_line)
            if key_match and key_match.group(1) in managed_keys:
                continue
            kept_meta.append(entry_line)

        new_fm = [
            *fm_lines[: meta_idx + 1],
            *kept_meta,
            *replacement_entries,
            *fm_lines[block_end:],
        ]

    updated_text = "\n".join(["---", *new_fm, *body_lines])
    try:
        parse_frontmatter(updated_text)
    except FrontmatterError as exc:
        raise SyncError(f"Generated SKILL.md frontmatter failed validation: {exc}") from exc
    return updated_text


def _is_already_synced(
    *,
    manifest_path: Path,
    full_path: Path,
    stage0_path: Path,
    skill_md_path: Path,
    version: str,
    full_sha256: str,
    stage0_sha256: str,
) -> bool:
    if not (manifest_path.is_file() and full_path.is_file() and stage0_path.is_file()):
        return False
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        fm_data, _body, _line = parse_skill_file(skill_md_path)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, FrontmatterError):
        return False

    if not isinstance(manifest, dict) or manifest.get("version") != version:
        return False
    schemas = manifest.get("schemas")
    if not isinstance(schemas, dict):
        return False
    full_meta = schemas.get("full")
    stage0_meta = schemas.get("stage0")
    if not (isinstance(full_meta, dict) and isinstance(stage0_meta, dict)):
        return False
    if full_meta.get("sha256") != full_sha256 or stage0_meta.get("sha256") != stage0_sha256:
        return False

    if hashlib.sha256(full_path.read_bytes()).hexdigest() != full_sha256:
        return False
    if hashlib.sha256(stage0_path.read_bytes()).hexdigest() != stage0_sha256:
        return False

    meta = fm_data.get("metadata")
    if not isinstance(meta, dict):
        return False
    return (
        meta.get("atlaskit_adf_schema_version") == version
        and meta.get("full_schema_sha256") == full_sha256
        and meta.get("stage0_schema_sha256") == stage0_sha256
        and "schema_sha256" not in meta
    )


def _run_catalog_sync(root: Path) -> None:
    sync_script = SCRIPT_DIR / "sync-catalog.py"
    proc = subprocess.run(
        [sys.executable, str(sync_script), "--root", str(root)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        raise SyncError(f"sync-catalog.py failed: {detail}")


def sync_adf_schema(
    *,
    root: Path,
    registry_url: str = DEFAULT_REGISTRY_URL,
    force: bool = False,
    schema_only: bool = False,
) -> int:
    skill_dir = root / "skills" / "atlassian-adf"
    skill_md_path = skill_dir / "SKILL.md"
    if not skill_md_path.is_file():
        raise SyncError(f"Missing required skill file: {skill_md_path}")

    assets_dir = skill_dir / "assets"
    full_path = assets_dir / FULL_ASSET_NAME
    stage0_path = assets_dir / STAGE0_ASSET_NAME
    manifest_path = assets_dir / MANIFEST_NAME

    meta_bytes = _fetch_bytes(registry_url, accept="application/json")
    dist = parse_registry_metadata(meta_bytes)

    tarball_bytes = _fetch_bytes(dist.tarball_url, accept="application/octet-stream")
    verify_sri_integrity(tarball_bytes, dist.integrity)
    full_schema, stage0_schema = extract_schemas_from_tarball(tarball_bytes)

    if not force and _is_already_synced(
        manifest_path=manifest_path,
        full_path=full_path,
        stage0_path=stage0_path,
        skill_md_path=skill_md_path,
        version=dist.version,
        full_sha256=full_schema.sha256,
        stage0_sha256=stage0_schema.sha256,
    ):
        print(
            f"{PACKAGE_NAME} {dist.version} is already up to date "
            f"(full={full_schema.sha256[:12]}, stage0={stage0_schema.sha256[:12]})."
        )
        if not schema_only:
            _run_catalog_sync(root)
        return 0

    original_skill_text = skill_md_path.read_text(encoding="utf-8")
    updated_skill_text = rewrite_skill_frontmatter(
        original_skill_text,
        schema_version=dist.version,
        full_sha256=full_schema.sha256,
        stage0_sha256=stage0_schema.sha256,
    )

    manifest_payload: dict[str, Any] = {
        "package": PACKAGE_NAME,
        "version": dist.version,
        "tarballUrl": dist.tarball_url,
        "integrity": dist.integrity,
        "updatedAt": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "schemas": {
            "full": {
                "file": FULL_ASSET_NAME,
                "source": full_schema.source_path,
                "bytes": len(full_schema.minified_bytes),
                "sha256": full_schema.sha256,
            },
            "stage0": {
                "file": STAGE0_ASSET_NAME,
                "source": stage0_schema.source_path,
                "bytes": len(stage0_schema.minified_bytes),
                "sha256": stage0_schema.sha256,
            },
        },
    }
    manifest_bytes = (json.dumps(manifest_payload, indent=2) + "\n").encode("utf-8")

    # Write staged outputs only after all parsing, SRI, schema, and frontmatter checks succeed
    assets_dir.mkdir(parents=True, exist_ok=True)
    full_path.write_bytes(full_schema.minified_bytes)
    stage0_path.write_bytes(stage0_schema.minified_bytes)
    manifest_path.write_bytes(manifest_bytes)
    skill_md_path.write_text(updated_skill_text, encoding="utf-8")

    print(
        f"Synced {PACKAGE_NAME} {dist.version}: "
        f"full={full_schema.sha256[:12]} ({len(full_schema.minified_bytes)} B), "
        f"stage0={stage0_schema.sha256[:12]} ({len(stage0_schema.minified_bytes)} B)."
    )

    if not schema_only:
        _run_catalog_sync(root)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sync @atlaskit/adf-schema full.json and stage-0.json into skills/atlassian-adf/assets/."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Rewrite schema assets and manifest even when version and SHA-256 digests match.",
    )
    parser.add_argument(
        "--schema-only",
        action="store_true",
        help="Skip running scripts/sync-catalog.py after updating schema assets.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Repository root path (defaults to parent of scripts/).",
    )
    parser.add_argument(
        "--registry-url",
        default=DEFAULT_REGISTRY_URL,
        help=f"npm registry metadata URL (default: {DEFAULT_REGISTRY_URL}).",
    )
    args = parser.parse_args(argv)
    root = (args.root or default_repo_root()).resolve()

    try:
        return sync_adf_schema(
            root=root,
            registry_url=args.registry_url,
            force=args.force,
            schema_only=args.schema_only,
        )
    except SyncError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
