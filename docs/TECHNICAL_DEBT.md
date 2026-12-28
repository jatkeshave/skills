# Technical Debt Backlog

This document tracks deferred work for `skills/atlassian-adf` after the initial `v0.7.0` minimal migration from `jira-codemode-adf`.

Keep this file outside `skills/` so it is never bundled into ClawHub or Tessl publishes or flagged by strict skill spec validators.

## Summary

| ID | Area | Target Version | Status |
| --- | --- | --- | --- |
| TD-1 | Unbundle `adf-cli.mjs` into zero-build pure ESM and move schemas to `assets/` | `v0.8.0` | Resolved |
| TD-2 | Generalize CLI with `--target <jira\|confluence>` and `stage-0.json` | `v0.8.0` | Resolved |
| TD-3 | Confluence plugin/macro extension envelope validation and export | `v0.8.0` | Resolved |
| TD-4 | Confluence v2/v1 JSON-stringified `atlas_doc_format` `unwrap`/`wrap` helpers | `v0.8.0` | Resolved |
| TD-5 | Confluence reference doc, `SKILL.md` expansion, and Skill TDD suite | `v0.8.0` | Resolved |
| TD-6 | Weekly `@atlaskit/adf-schema` sync in stdlib Python and GitHub Actions | `v0.8.0` | Resolved |
| TD-7 | Expanded unit test coverage for sync, Confluence, macros, and `unwrap`/`wrap` | `v0.8.0` | Resolved |

## TD-1: Unbundle `adf-cli.mjs` into Zero-Build Pure ESM + Move Schemas to `assets/`

### Current Debt

- `skills/atlassian-adf/scripts/adf-cli.mjs` is a 97 KB minified Vite bundle copied from `/home/keshavjat/Projects/jira-mcp/skills/jira-codemode-adf/scripts/adf-cli.mjs`.
- Upstream source lives in `/home/keshavjat/Projects/jira-mcp` under `scripts/adf/*`, `scripts/sync-adf.ts`, and `vite.skill.config.ts`.
- `jatkeshave/skills` has no `package.json`, lockfile, or Vite/esbuild pipeline, so `adf-cli.mjs` cannot be edited or schema-refreshed inside this repository without rebuilding in `jira-mcp`.
- Minified bundles can also trigger conservative findings in `security.yml` (`cisco-ai-skill-scanner`).

### Target Design

1. Keep `jatkeshave/skills` completely free of `package.json`, lockfiles, and JS build steps.
2. Store synced ADF schemas under `skills/atlassian-adf/assets/` per `AGENTS.md` Rule 10:
   - `skills/atlassian-adf/assets/adf-v1-full.min.json` (from `@atlaskit/adf-schema` `json-schema/v1/full.json`)
   - `skills/atlassian-adf/assets/adf-v1-stage-0.min.json` (from `@atlaskit/adf-schema` `json-schema/v1/stage-0.json`)
   - `skills/atlassian-adf/assets/manifest.json` (package version, tarball URL, SRI integrity, per-stage byte counts and SHA-256 digests, `updatedAt`)
3. Load schemas dynamically via `new URL("../assets/...", import.meta.url)` so the CLI runs from any working directory (`cwd = os.tmpdir()`) with zero `node_modules`.
4. Vendor MIT-licensed `@cfworker/json-schema` v4.1.9 ESM (zero runtime dependencies, 8 small `.mjs` files plus `LICENSE.cfworker-json-schema`) under `skills/atlassian-adf/scripts/vendor/cfworker-json-schema/`, mirroring `scripts/vendor/ste-lint.py`.
   - Convert relative `.js` imports inside the vendored ESM modules to `.mjs` (or add a local `package.json` with `{"type": "module"}` if keeping `.js` — `.mjs` is preferred to avoid any stray `package.json`).
   - Preserve exact Draft-04 validation behavior (`new Validator(normalizedSchema, "4")`).
5. Split CLI code into readable, zero-build Node.js `>=22.0.0` ESM modules:

```text
skills/atlassian-adf/
  assets/
    adf-v1-full.min.json
    adf-v1-stage-0.min.json
    manifest.json
  scripts/
    adf-cli.mjs
    lib/
      types.mjs
      confluence.mjs
      diagnostics.mjs
      validate.mjs
      exporters/
        to-text.mjs
        to-markdown.mjs
        to-html.mjs
    vendor/
      cfworker-json-schema/
        LICENSE.cfworker-json-schema
        index.mjs
        ...
```

### Acceptance Criteria

- Zero `node_modules`, zero `package.json`, and zero build step required in `jatkeshave/skills`.
- `node skills/atlassian-adf/scripts/adf-cli.mjs` runs cleanly from an empty temporary directory.
- `cisco-ai-skill-scanner` reports zero findings on `skills/atlassian-adf/`.

## TD-2: Generalize CLI with `--target <jira|confluence>` & `stage-0.json`

### Current Debt

- The copied `adf-cli.mjs` hardcodes `@atlaskit/adf-schema` `json-schema/v1/full.json` and always emits `adf:confluence-stage0-node` warnings for Confluence nodes.

### Target Design

1. Add `--target <jira|confluence>` flag to `validate`, defaulting to `jira` for safety:

   ```bash
   node ./scripts/adf-cli.mjs validate [file.json] [--target <jira|confluence>] [--json]
   ```

2. `--target jira` (default):
   - Validate against `skills/atlassian-adf/assets/adf-v1-full.min.json`.
   - Run core AST rules: `adf:empty-text`, `adf:code-mark-conflict`, `adf:codeblock-marks`, `adf:raw-text-in-container`, `adf:expand-in-table-cell`, `adf:date-timestamp-format`, `adf:status-invalid-color`.
   - Emit `adf:confluence-stage0-node` warning on `layoutSection`, `bodiedExtension`, `multiBodiedExtension`, `syncBlock`, and `bodiedSyncBlock`.
3. `--target confluence`:
   - Validate against `skills/atlassian-adf/assets/adf-v1-stage-0.min.json`.
   - Allow Confluence/stage-0 nodes (1–5 column `layoutSection`, `syncBlock`, `bodiedSyncBlock`, `multiBodiedExtension`, `extensionFrame`, etc.) without emitting `adf:confluence-stage0-node` warnings.
   - Run all core AST rules plus Confluence/macro rules (TD-3 and TD-4).
4. Record `"target": "jira" | "confluence"` in `--json` output (preserve backward-compatible `valid`, `errors`, and `warnings` fields).
5. Reject invalid `--target` values with exit code `1` and usage output on `stderr`.

### Acceptance Criteria

- Existing Jira CLI invocations behave identically when `--target` is omitted.
- Confluence `layoutSection`, `syncBlock`, `bodiedSyncBlock`, and `multiBodiedExtension` pass `--target confluence` with zero `adf:confluence-stage0-node` warnings.

## TD-3: Confluence Plugin/Macro Extension Envelope Validation & Export

### Current Debt

- The copied `adf-cli.mjs` performs only generic JSON Schema checks on extensions and lacks dedicated `extensionFrame` rendering in the exporters.

### Target Design

1. Under `--target confluence`, inspect `extension`, `bodiedExtension`, `inlineExtension`, and `multiBodiedExtension` nodes:
   - Require `attrs` to be a plain object.
   - Require `attrs.extensionType` to be a non-empty string.
   - Require `attrs.extensionKey` to be a non-empty string.
   - Validate optional `attrs.layout` against `wide`, `full-width`, or `default`.
   - Validate optional `attrs.localId` is a non-empty string.
   - Validate optional `attrs.parameters` is a plain object; emit error `adf:extension-parameters-type` if it is a primitive, `null`, or array.
   - Require non-empty `content` array on `bodiedExtension`.
   - Require non-empty `content` containing `extensionFrame` children on `multiBodiedExtension`.
   - Emit non-blocking warning `adf:extension-runtime-parameters` (exit code `0`) when a valid extension specifies `attrs.parameters`, noting that app-specific parameter schemas are validated by the installed Forge or Connect app at runtime.
2. Add explicit `extensionFrame` rendering across:
   - `skills/atlassian-adf/scripts/lib/exporters/to-text.mjs`
   - `skills/atlassian-adf/scripts/lib/exporters/to-markdown.mjs`
   - `skills/atlassian-adf/scripts/lib/exporters/to-html.mjs` (preserving strict HTML entity escaping and URL protocol allowlisting).

### Acceptance Criteria

- Malformed extension envelopes fail `--target confluence` with actionable error codes and hints.
- Valid macro envelopes with `attrs.parameters` exit `0` with `adf:extension-runtime-parameters` warning.
- Exporters render `multiBodiedExtension` and `extensionFrame` bodies without dropping content.

## TD-4: Confluence v2/v1 JSON-Stringified `atlas_doc_format` `unwrap`/`wrap` Helpers

### Current Debt

- Confluence REST v2 and v1 APIs transmit ADF as a JSON-stringified `value` inside an `atlas_doc_format` envelope, which the current CLI cannot unwrap, validate directly, or wrap.

### Target Design

1. Add subcommands and flags:

   ```bash
   node ./scripts/adf-cli.mjs unwrap [file.json]
   node ./scripts/adf-cli.mjs wrap [file.json] [--api <v2|v1>]
   node ./scripts/adf-cli.mjs export [file.json] --format <text|markdown|html> [--unwrap]
   ```

2. Supported input shapes for auto-unwrapping (in `validate --target confluence`, `unwrap`, and `export --unwrap`):
   - Confluence v2 body object: `{"representation": "atlas_doc_format", "value": "<json-string>"}`
   - Confluence v2 page wrapper: `{"body": {"representation": "atlas_doc_format", "value": "<json-string>"}}`
   - Confluence v1 content wrapper: `{"body": {"atlas_doc_format": {"representation": "atlas_doc_format", "value": "<json-string>"}}}`
   - Bare JSON-encoded ADF string (in `unwrap`)
3. Diagnostic errors:
   - `adf:confluence-value-not-string`: emitted when `value` is an unstringified object (hint: run `wrap`).
   - `adf:confluence-storage-not-adf`: emitted when `representation` is `"storage"` (explains XHTML storage format vs ADF JSON).
4. Record `"unwrapped": true | false` in `validate --target confluence --json` output.
5. `wrap`:
   - Validate input ADF using `--target confluence` first; exit `1` with diagnostics if invalid.
   - Default `--api v2`: output `{"representation": "atlas_doc_format", "value": "<minified-json-string>"}`.
   - `--api v1`: output `{"atlas_doc_format": {"representation": "atlas_doc_format", "value": "<minified-json-string>"}}`.
6. `unwrap`: extract and pretty-print the inner ADF JSON document (exit `1` on malformed wrapper or invalid JSON string).

### Acceptance Criteria

- Fetched Confluence v2 and v1 page payloads validate and export in one command with no manual `JSON.parse` shell glue.
- `wrap` never produces invalid Confluence envelopes or unstringified `value` objects.

## TD-5: Confluence Reference Doc, `SKILL.md` Expansion & Skill TDD Suite

### Current Debt

- `skills/atlassian-adf/` currently covers Jira Cloud REST v3 only (`references/jira-patterns.md`).

### Target Design

1. Create `skills/atlassian-adf/references/confluence-and-macros.md` (with `## Contents` TOC) covering:
   - Confluence Cloud REST v2 endpoints: `/wiki/api/v2/pages`, `/wiki/api/v2/blogposts`, `/wiki/api/v2/footer-comments`, `/wiki/api/v2/inline-comments`.
   - Confluence Cloud REST v1 endpoint: `/wiki/rest/api/content`.
   - Stringified `atlas_doc_format` `value` payload shape and `wrap`/`unwrap` CLI recipes.
   - `storage` XHTML representation contrast (never mix XHTML into `atlas_doc_format`).
   - Stage-0 blocks (`layoutSection` 1–5 columns, `syncBlock`, `bodiedSyncBlock`).
   - Forge and Connect macro extension envelopes (`extension`, `bodiedExtension`, `inlineExtension`, `multiBodiedExtension`, `extensionFrame`) noting runtime validation of `attrs.parameters`.
2. Update `skills/atlassian-adf/SKILL.md`:
   - Maintain Strict ASD-STE100 compliance (`ste-lint.py --baseline 0` exits `0`).
   - Bump `metadata.version` to `"0.2.0"`.
   - Update `metadata.tags` to include `confluence,macros`.
   - Replace single `schema_sha256` with `full_schema_sha256` and `stage0_schema_sha256`.
   - Document `--target jira`, `--target confluence`, `unwrap`, and `wrap`.
   - Link `./references/confluence-and-macros.md`.
3. Update `references/block-nodes.md` and `references/inline-and-marks.md` where needed to clarify Jira `full.json` vs Confluence `stage-0.json` differences.
4. Execute the full `AGENTS.md` Skill TDD workflow:
   - 4 positive prompts: (1) Jira v3 incident payload with traps + read-modify-write, (2) Confluence v2 stringified `atlas_doc_format` page with `layoutSection` + `syncBlock`, (3) Confluence Forge/Connect `bodiedExtension` and `multiBodiedExtension` macro envelope, (4) JSM plain-string comment + Confluence `storage` XHTML contrast.
   - 1 negative prompt: plain GitHub Markdown README (confirm `atlassian-adf` does not trigger).

### Acceptance Criteria

- All embedded JSON blocks in `skills/atlassian-adf/**/*.md` pass validation under the matching target (`jira` or `confluence`).
- All 4 positive TDD prompts pass and the negative prompt does not trigger the skill.

## TD-6: Weekly `@atlaskit/adf-schema` Sync in Stdlib Python

### Current Debt

- Schema version `57.7.85` (`sha256: ebec568f163a5ff05261b115b24b11d24767d8276e0965dae5f782619f1cf6a7`) is frozen inside the copied `adf-cli.mjs` bundle with no automated refresh in this repository.

### Target Design

1. Create `scripts/sync-adf-schema.py` (stdlib-only Python 3.12+, matching `AGENTS.md` Rule 5 and porting `/home/keshavjat/Projects/jira-mcp/scripts/sync-adf.ts`):
   - Query `https://registry.npmjs.org/@atlaskit/adf-schema/latest` using `urllib.request`.
   - Download `dist.tarball` and verify `dist.integrity` (`sha512`, `sha384`, or `sha256` SRI) using `hashlib` and `hmac.compare_digest`.
   - Extract `json-schema/v1/full.json` and `json-schema/v1/stage-0.json` in memory using `gzip` and `tarfile` (no disk extraction, no path traversal exposure).
   - Minify both JSON payloads, compute SHA-256 digests, and skip writes when version and both digests match `skills/atlassian-adf/assets/manifest.json` (unless `--force`).
   - Update `skills/atlassian-adf/assets/{adf-v1-full.min.json,adf-v1-stage-0.min.json,manifest.json}` and `skills/atlassian-adf/SKILL.md` frontmatter metadata (`atlaskit_adf_schema_version`, `full_schema_sha256`, `stage0_schema_sha256`).
   - Run `python3 scripts/sync-catalog.py` unless `--schema-only` is set.
   - Support CLI flags: `--force`, `--schema-only`, and `--root <path>` (for isolated unit testing).
2. Add `.github/workflows/sync-adf-schema.yml`:
   - Triggers: `schedule` (`cron: "0 7 * * 1"`) and `workflow_dispatch`.
   - Security hardening matching `docs/CICD.md`: top-level `permissions: {}`, job-scoped `contents: write` and `pull-requests: write`, 40-character SHA-pinned actions, `persist-credentials: false`, explicit `timeout-minutes`.
   - Steps: run `python3 scripts/sync-adf-schema.py`, `python3 scripts/sync-catalog.py`, `python3 scripts/validate-skills.py`, `python3 -m unittest discover -s tests -v`, then open a PR via `peter-evans/create-pull-request` if files changed (using `GITHUB_TOKEN` or an optional GitHub App token).
3. Update `docs/CICD.md` workflow inventory table and architecture diagram to document `sync-adf-schema.yml`.

### Acceptance Criteria

- `python3 scripts/sync-adf-schema.py` passes Ruff, `validate-skills.py`, and idempotency checks.
- `.github/workflows/sync-adf-schema.yml` passes `actionlint` and `zizmor`.

## TD-7: Expanded Unit Test Coverage for Future Iterations

### Current Debt

- Initial `tests/test_atlassian_adf.py` covers Jira v3 validation, traps, stage-0 warning, exporters, XSS safety, isolated `cwd`, and Markdown JSON snippets.

### Target Design

Extend `tests/test_atlassian_adf.py` when completing TD-1 through TD-6 to cover:

1. `scripts/sync-adf-schema.py`:
   - In-memory tarball extraction of `full.json` and `stage-0.json`.
   - SRI integrity mismatch rejection.
   - Idempotent skip when SHA-256 digests match, and override with `--force`.
   - `SKILL.md` frontmatter metadata rewrite (`atlaskit_adf_schema_version`, `full_schema_sha256`, `stage0_schema_sha256`).
2. `--target confluence` and `stage-0.json`:
   - 1–5 column `layoutSection`, `syncBlock`, `bodiedSyncBlock`, `multiBodiedExtension`, and `extensionFrame` pass with zero `adf:confluence-stage0-node` warnings.
   - Same nodes still warn under `--target jira` (default).
3. Macro extension envelopes:
   - Missing `extensionType` or `extensionKey` fails.
   - Invalid `attrs.layout` or non-object `attrs.parameters` (`adf:extension-parameters-type`) fails.
   - Empty `bodiedExtension.content` or missing `extensionFrame` in `multiBodiedExtension` fails.
   - Valid extension with `attrs.parameters` exits `0` with `adf:extension-runtime-parameters` warning.
4. `unwrap` and `wrap` helpers:
   - Round-trip Confluence v2 body, v2 page, and v1 content wrappers.
   - `adf:confluence-value-not-string` on unstringified `value` object.
   - `adf:confluence-storage-not-adf` on `representation: "storage"`.
   - `export --unwrap` on wrapped Confluence payloads.
5. Documentation validation:
   - Validate all JSON blocks in `skills/atlassian-adf/references/confluence-and-macros.md` under `--target confluence`.
