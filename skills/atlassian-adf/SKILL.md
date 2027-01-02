---
name: atlassian-adf
description: "Use when writing, editing, validating, or exporting Atlassian Document Format v1 JSON for Jira Cloud REST v3 or Confluence Cloud REST v2 and v1. Also use when handling Confluence atlas_doc_format payloads, Forge or Connect macro extensions, or 400 INVALID_INPUT and Bad Request errors."
license: MIT
compatibility: "Requires Node.js >=22.0.0"
metadata:
  version: "0.3.0"
  author: "Keshav Jat"
  category: "atlassian"
  tags: "atlassian,adf,jira,confluence,macros,json-schema"
  adf_format_version: "1"
  adf_schema_stage: "full,stage-0"
  atlaskit_adf_schema_version: "57.10.0"
  full_schema_sha256: "ebec568f163a5ff05261b115b24b11d24767d8276e0965dae5f782619f1cf6a7"
  stage0_schema_sha256: "c7e3fea6bb6c05196b81eb34a015a01f30fbd89942f65190fcbc6fbf45588344"
---

# Atlassian ADF v1

Jira Cloud REST v3 and Confluence Cloud `atlas_doc_format` endpoints require ADF v1 JSON: `{"version":1,"type":"doc","content":[...]}`.

Validate every ADF payload with [adf-cli.mjs](./scripts/adf-cli.mjs) before you send it to Jira or Confluence.

**Violating the letter of these rules violates the spirit of these rules.**

## CLI Commands

Run [adf-cli.mjs](./scripts/adf-cli.mjs) with Node.js to validate, unwrap, wrap, or export ADF JSON.

```bash
node ./scripts/adf-cli.mjs validate payload.json --target jira --json
node ./scripts/adf-cli.mjs validate page.json --target confluence --json
node ./scripts/adf-cli.mjs unwrap fetched-page.json > inner-adf.json
node ./scripts/adf-cli.mjs wrap inner-adf.json --api v2 > body-v2.json
node ./scripts/adf-cli.mjs wrap inner-adf.json --api v1 > body-v1.json
node ./scripts/adf-cli.mjs export fetched-page.json --format markdown --unwrap
```

1. Do not write custom JavaScript ADF validators or Markdown exporters.
2. Run `validate --target jira` (default) for Jira Cloud REST v3 payloads.
3. Run `validate --target confluence` and `wrap` for Confluence Cloud `atlas_doc_format` payloads.

## Product Surfaces

| Surface | Payload Shape | Paths |
| --- | --- | --- |
| Jira Platform v3 issues & transitions | Nested ADF `doc` object | `/rest/api/3/issue`, `/issue/bulk`, `/issue/{key}`, `/issue/{key}/transitions` |
| Jira Platform v3 comments, worklogs, links | Nested ADF `doc` object | `/rest/api/3/issue/{key}/comment`, `/worklog`, `/issueLink` |
| Jira Platform v3 bulk move & edit | `MandatoryFieldValueForADF`, `adfValue` | `/rest/api/3/bulk/issues/move`, `/bulk/issues/fields` |
| JSM request comment | Plain `string` in `body` (never ADF) | `/rest/servicedeskapi/request/{issueIdOrKey}/comment` |
| Confluence v2 write (`POST`/`PUT`) | `{ "representation": "atlas_doc_format", "value": "<json-string>" }` | `/wiki/api/v2/pages`, `/blogposts`, `/footer-comments`, `/inline-comments` |
| Confluence v2 `GET` & v1 content | `body.atlas_doc_format` with stringified `value` | `/wiki/api/v2/pages/{id}?body-format=atlas_doc_format`, `/wiki/rest/api/content` |
| Confluence XHTML storage | XHTML string (`representation: "storage"`, not ADF) | Never mix `<ac:structured-macro>` XML into `atlas_doc_format` |

## Top Traps

- Never write empty `text: ""`. Use an empty `paragraph` (`content: []`).
- Never combine `code` mark with `strong`, `em`, `strike`, `underline`, `subsup`, `textColor`, or `backgroundColor`.
- Never place marks on `codeBlock` or on `text` inside `codeBlock`.
- Wrap `listItem`, `tableCell`, and `tableHeader` inline text inside block nodes such as `paragraph`.
- Use `nestedExpand` inside `tableCell` or `tableHeader`, never `expand`.
- Set `date.attrs.timestamp` to a UTC epoch millisecond string (`"1797724800000"`).
- Set `status.attrs.color` to `neutral`, `purple`, `blue`, `red`, `yellow`, or `green`.
- Fetch `accountId` via `/rest/api/3/user/search` before you emit `mention` nodes.
- Read existing Jira fields or Confluence pages with `GET` before sending `PUT`.
- Increment Confluence `version.number` by `1` for `"current"` updates, or keep `version.number` at `1` while `status` is `"draft"`.
- Stringify Confluence `atlas_doc_format` `value` with `wrap` (raw objects trigger `adf:confluence-value-not-string` and `400`).
- Pass `attrs.parameters` on Confluence extensions as a plain JSON object, and wrap `multiBodiedExtension` tabs in `extensionFrame`.
- Never send Confluence stage-0 or macro nodes (`multiBodiedExtension`, `layoutSection`, `syncBlock`) to Jira issue fields.

## Rationalizations & Red Flags

| Excuse | Reality |
| --- | --- |
| "My inline JS code validates the main nodes." | Custom code invents false rules and misses `@atlaskit/adf-schema` traps. Run `adf-cli.mjs`. |
| "JSON.stringify needs no CLI for Confluence." | Stringifying hides broken ADF inside an opaque string. `wrap` validates `stage-0` first. |
| "JSON Schema rejects array `attrs.parameters`." | Upstream schema leaves `parameters: {}` open. Only `--target confluence` catches non-objects. |
| "Validation delays outage triage." | `node ./scripts/adf-cli.mjs validate` runs locally in milliseconds and prevents `400` retries. |
| "All Atlassian endpoints accept raw ADF objects." | JSM comments require a plain string, and Confluence requires stringified `atlas_doc_format`. |
| "Paste `<ac:structured-macro>` into ADF text." | ADF escapes XML tags into literal text and destroys the macro. |

Red flags: skipping `node ./scripts/adf-cli.mjs`, writing ad-hoc validators or exporters, sending `PUT` without `GET`, or passing unstringified Confluence `value` objects.

## Cross-Skill Escalation and Handoff

- Do not use this skill alone for endpoint routing, draft lifecycles, CQL or JQL queries, or workflow transitions.
- **Confluence spaces, draft lifecycles, CQL, moves, comments, attachments, or v2-vs-v1 routing:** Route API orchestration to `confluence-cloud` (`REQUIRED SUB-SKILL: Use confluence-cloud`).
- **Jira JQL, `createmeta` custom fields, workflow transitions, Agile sprints, or JSM queues:** Route API orchestration to `jira-cloud` (`REQUIRED SUB-SKILL: Use jira-cloud`).

## References

- [Block Nodes](./references/block-nodes.md): 16 top-level blocks, 9 child blocks, and stage-0 rules.
- [Inline Nodes and Marks](./references/inline-and-marks.md): 8 inline nodes, 12 marks, and mark exclusivity matrix.
- [Jira Cloud REST v3 Patterns](./references/jira-patterns.md): 11 Platform v3 endpoints, JSM contrast, and read-modify-write recipes.
- [Confluence and Macro Extensions](./references/confluence-and-macros.md): Confluence v2/v1 `atlas_doc_format` `wrap`/`unwrap`, `storage` contrast, 1–5 column layouts, `syncBlock`, and Forge/Connect macro envelopes.
