---
name: atlassian-adf
description: "Use when writing, editing, validating, or exporting Atlassian Document Format v1 JSON for Jira Cloud REST v3. Also use to fix 400 INVALID_INPUT errors on description, comment, or worklog fields."
license: MIT
compatibility: "Requires Node.js >=22.0.0"
metadata:
  version: "0.1.0"
  author: "Keshav Jat"
  category: "atlassian"
  tags: "atlassian,adf,jira,json-schema"
  adf_format_version: "1"
  adf_schema_stage: "full"
  atlaskit_adf_schema_version: "57.7.85"
  schema_sha256: "ebec568f163a5ff05261b115b24b11d24767d8276e0965dae5f782619f1cf6a7"
---

# Atlassian ADF v1

Jira Cloud REST v3 rich-text fields require ADF v1 JSON: `{"version":1,"type":"doc","content":[...]}`.

Validate every ADF payload before you send it to Jira.

## CLI

Run [adf-cli.mjs](./scripts/adf-cli.mjs) with Node.js to validate or export ADF JSON.

```bash
node ./scripts/adf-cli.mjs validate payload.json --json
node ./scripts/adf-cli.mjs export payload.json --format markdown
```

## Endpoints

Platform v3 base path: `/rest/api/3`.

| Surface | Payload | Paths |
| --- | --- | --- |
| Platform v3 issues & transitions | ADF `doc` | `/issue`, `/issue/bulk`, `/issue/{key}`, `/issue/{key}/transitions` |
| Platform v3 comments, worklogs, links | ADF `doc` | `/issue/{key}/comment`, `/issue/{key}/comment/{id}`, `/issue/{key}/worklog`, `/issue/{key}/worklog/{id}`, `/issueLink` |
| Platform v3 bulk move & edit | `MandatoryFieldValueForADF`, `adfValue` | `/bulk/issues/move`, `/bulk/issues/fields` |
| JSM request comment | Plain `string` | `/rest/servicedeskapi/request/{issueIdOrKey}/comment` |

## Top Traps

- Never write empty `text: ""`. Use an empty `paragraph`.
- Never combine `code` mark with `strong`, `em`, `strike`, `underline`, `subsup`, or `textColor`.
- Never place marks inside `codeBlock`.
- Wrap `listItem`, `tableCell`, and `tableHeader` text in blocks.
- Use `nestedExpand` inside table cells, not `expand`.
- Set `date.attrs.timestamp` to a UTC epoch millisecond string.
- Set `status.attrs.color` to `neutral|purple|blue|red|yellow|green`.
- Fetch `accountId` before you create `mention` nodes.

## Rationalizations & Red Flags

| Excuse | Reality |
| --- | --- |
| "JSON braces match" | Valid JSON fails Jira `400 INVALID_INPUT` on ADF traps. |
| "Validation delays outage triage" | `node ./scripts/adf-cli.mjs validate` runs locally in milliseconds. |
| "Jira 400 shows the bug" | Jira returns opaque `400` errors and wastes round trips. |
| "All Jira endpoints take ADF" | JSM `/rest/servicedeskapi/request/{issueIdOrKey}/comment` takes a string. |

Red flags: skipping `node ./scripts/adf-cli.mjs validate`, writing custom exporters, or calling `PUT` without reading first.

## References

- [Block Nodes](./references/block-nodes.md): 16 top-level blocks and 9 child blocks.
- [Inline Nodes and Marks](./references/inline-and-marks.md): 8 inline nodes, 12 marks, and mark rules.
- [Jira Cloud REST v3 Patterns](./references/jira-patterns.md): 11 Platform v3 endpoints, JSM contrast, and read-update-write recipes.
