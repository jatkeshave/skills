# Confluence Cloud ADF and Macro Extensions

## Contents

- [Confluence Cloud REST v2 and v1 Endpoint Matrix](#confluence-cloud-rest-v2-and-v1-endpoint-matrix)
- [Stringified atlas_doc_format Envelopes and CLI Helpers](#stringified-atlas_doc_format-envelopes-and-cli-helpers)
- [Read-Modify-Write on Confluence REST v2](#read-modify-write-on-confluence-rest-v2)
- [Storage XHTML vs atlas_doc_format Contrast](#storage-xhtml-vs-atlas_doc_format-contrast)
- [Stage-0 Layout and Synchronized Blocks](#stage-0-layout-and-synchronized-blocks)
- [Forge and Connect Macro Extension Envelopes](#forge-and-connect-macro-extension-envelopes)

## Confluence Cloud REST v2 and v1 Endpoint Matrix

Unlike Jira Cloud REST v3 (which takes a nested ADF JSON object), Confluence Cloud REST v2 and v1 require `atlas_doc_format` `value` to be a **JSON-stringified** ADF v1 document.

| Endpoint | Method & Path | Envelope Shape |
| --- | --- | --- |
| Create or update page (v2) | `POST /wiki/api/v2/pages`, `PUT /wiki/api/v2/pages/{id}` | `body: { "representation": "atlas_doc_format", "value": "<minified-json-string>" }` |
| Read page in ADF (v2) | `GET /wiki/api/v2/pages/{id}?body-format=atlas_doc_format` | `body.atlas_doc_format: { "representation": "atlas_doc_format", "value": "<minified-json-string>" }` |
| Create or update blog post (v2) | `POST /wiki/api/v2/blogposts`, `PUT /wiki/api/v2/blogposts/{id}` | `body: { "representation": "atlas_doc_format", "value": "<minified-json-string>" }` |
| Footer comments (v2) | `POST /wiki/api/v2/footer-comments`, `PUT /wiki/api/v2/footer-comments/{id}` | `body: { "representation": "atlas_doc_format", "value": "<minified-json-string>" }` |
| Inline comments (v2) | `POST /wiki/api/v2/inline-comments`, `PUT /wiki/api/v2/inline-comments/{id}` | `body: { "representation": "atlas_doc_format", "value": "<minified-json-string>" }` |
| Legacy content create/update (v1) | `POST /wiki/rest/api/content`, `PUT /wiki/rest/api/content/{id}` | `body.atlas_doc_format: { "representation": "atlas_doc_format", "value": "<minified-json-string>" }` |

Note the Confluence v2 read/write asymmetry: `GET ?body-format=atlas_doc_format` nests the envelope under `body.atlas_doc_format`, while `POST` and `PUT` take `{ "representation": "atlas_doc_format", "value": "..." }` directly under `body`. On `PUT /wiki/api/v2/pages/{id}`, increment `version.number` by `1` when updating an existing `"current"` page, keep `version.number` at `1` whenever `status` is `"draft"` (or when publishing a never-published draft for the first time), and load `confluence-cloud` for full draft, space-ID, and v2-vs-v1 lifecycle orchestration.

## Stringified atlas_doc_format Envelopes and CLI Helpers

Once an ADF document is serialized with `JSON.stringify`, HTTP schema checks see only an opaque string. Always validate with [adf-cli.mjs](../scripts/adf-cli.mjs) using `--target confluence` or `wrap` (which validates against `adf-v1-stage-0.min.json` and macro rules before serializing).

```bash
# Validate raw ADF JSON or a fetched Confluence v2/v1 page payload directly
node ./scripts/adf-cli.mjs validate page.json --target confluence --json

# Unwrap a fetched Confluence v2/v1 response into pretty-printed ADF JSON
node ./scripts/adf-cli.mjs unwrap fetched-page.json > inner-adf.json

# Validate with --target confluence and wrap into a Confluence v2 or v1 body object
node ./scripts/adf-cli.mjs wrap inner-adf.json --api v2 > body-v2.json
node ./scripts/adf-cli.mjs wrap inner-adf.json --api v1 > body-v1.json

# Export a wrapped Confluence response directly to Markdown, text, or HTML
node ./scripts/adf-cli.mjs export fetched-page.json --format markdown --unwrap
```

Valid Confluence REST v2 `POST /wiki/api/v2/pages` payload produced with `wrap --api v2`:

```json
{
  "spaceId": "12345",
  "status": "current",
  "title": "Q4 Release Readiness",
  "body": {
    "representation": "atlas_doc_format",
    "value": "{\"version\":1,\"type\":\"doc\",\"content\":[{\"type\":\"paragraph\",\"content\":[{\"type\":\"text\",\"text\":\"Launch checks green.\"}]}]}"
  }
}
```

Valid Confluence REST v1 `POST /wiki/rest/api/content` payload produced with `wrap --api v1`:

```json
{
  "type": "page",
  "title": "Q4 Release Readiness",
  "space": { "key": "ENG" },
  "body": {
    "atlas_doc_format": {
      "representation": "atlas_doc_format",
      "value": "{\"version\":1,\"type\":\"doc\",\"content\":[{\"type\":\"paragraph\",\"content\":[{\"type\":\"text\",\"text\":\"Launch checks green.\"}]}]}"
    }
  }
}
```

Passing an unstringified object in `value` triggers `adf:confluence-value-not-string` and fails Confluence REST calls with `400 Bad Request`.

## Read-Modify-Write on Confluence REST v2

1. Fetch the current page in ADF via `GET /wiki/api/v2/pages/{id}?body-format=atlas_doc_format` (append `&get-draft=true` when reading an unpublished `"draft"`).
2. Unwrap `page.body.atlas_doc_format.value` with `node ./scripts/adf-cli.mjs unwrap` (or `JSON.parse`), append new ADF blocks to `content`, and run `node ./scripts/adf-cli.mjs wrap --api v2`.
3. Send `PUT /wiki/api/v2/pages/{id}` with `id`, `status`, `title`, the wrapped `body`, and `version.number` set to `page.version.number + 1` for `"current"` updates (or `1` when saving `status: "draft"` or publishing a never-published draft).

```javascript
import { execFileSync } from "node:child_process";

function wrapForConfluenceV2(adfDoc, cliPath) {
  const stdout = execFileSync("node", [cliPath, "wrap", "--api", "v2"], {
    input: JSON.stringify(adfDoc),
    encoding: "utf8",
  });
  return JSON.parse(stdout);
}

export async function appendConfluenceSignOff(baseUrl, authHeader, pageId, cliPath) {
  const headers = {
    Authorization: authHeader,
    Accept: "application/json",
    "Content-Type": "application/json",
  };

  const getRes = await fetch(
    `${baseUrl}/wiki/api/v2/pages/${encodeURIComponent(pageId)}?body-format=atlas_doc_format`,
    { method: "GET", headers },
  );
  if (!getRes.ok) {
    throw new Error(`GET page ${pageId} failed: ${getRes.status}`);
  }
  const page = await getRes.json();

  const unwrapped = execFileSync("node", [cliPath, "unwrap"], {
    input: JSON.stringify(page),
    encoding: "utf8",
  });
  const existingDoc = JSON.parse(unwrapped);

  const nextDoc = {
    version: 1,
    type: "doc",
    content: [
      ...existingDoc.content,
      {
        type: "paragraph",
        content: [{ type: "text", text: "Sign-off complete." }],
      },
    ],
  };

  const putBody = {
    id: String(page.id),
    status: page.status || "current",
    title: page.title,
    body: wrapForConfluenceV2(nextDoc, cliPath),
    version: {
      number: Number(page.version.number) + 1,
      message: "Append sign-off",
    },
  };

  const putRes = await fetch(`${baseUrl}/wiki/api/v2/pages/${encodeURIComponent(pageId)}`, {
    method: "PUT",
    headers,
    body: JSON.stringify(putBody),
  });
  return putRes.json();
}
```

## Storage XHTML vs atlas_doc_format Contrast

Confluence supports two distinct body representations that must **never** be mixed:

- `representation: "storage"`: legacy Confluence XHTML/XML format (`<p>...</p>`, `<ac:structured-macro ac:name="toc"/>`).
- `representation: "atlas_doc_format"`: stringified ADF v1 JSON (`{"version":1,"type":"doc","content":[...]}`).

Never paste `<ac:structured-macro .../>` or HTML tags inside an ADF `text` node. ADF escapes `<` and `>` as literal characters, destroying the live macro. Conversely, passing a `storage` payload to `adf-cli.mjs` emits `adf:confluence-storage-not-adf`.

- To edit a page in ADF, fetch it with `?body-format=atlas_doc_format` so Confluence returns existing macros as ADF `extension`, `bodiedExtension`, or `multiBodiedExtension` nodes.
- If a legacy macro has no ADF representation and you fetched `?body-format=storage`, keep `representation: "storage"` for that update instead of corrupting it into literal text inside `atlas_doc_format`.

## Stage-0 Layout and Synchronized Blocks

`--target confluence` validates against `@atlaskit/adf-schema` `stage-0.json`, enabling Confluence layout and synced block nodes without emitting `adf:confluence-stage0-node` warnings:

- `layoutSection`: holds **1 to 5** `layoutColumn` children (`minItems: 1`, `maxItems: 5` in `stage-0.json`, whereas Jira `full.json` restricts `layoutSection` to 2–3 columns and warns). Each `layoutColumn` requires numeric `attrs.width` (`0` to `100`) and non-empty block `content`.
- `bodiedSyncBlock`: source synchronized block requiring `attrs.resourceId`, `attrs.localId`, and non-empty block `content`.
- `syncBlock`: reference synchronized leaf block requiring `attrs.resourceId` and `attrs.localId` with **no** `content` property.

```json
{
  "version": 1,
  "type": "doc",
  "content": [
    {
      "type": "bodiedSyncBlock",
      "attrs": {
        "localId": "6f9619ff-8b86-4d01-b42d-00cf4fc964ff",
        "resourceId": "sync-banner-source"
      },
      "content": [
        {
          "type": "panel",
          "attrs": { "panelType": "warning" },
          "content": [
            {
              "type": "paragraph",
              "content": [{ "type": "text", "text": "Release freeze active." }]
            }
          ]
        }
      ]
    },
    {
      "type": "syncBlock",
      "attrs": {
        "localId": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
        "resourceId": "sync-global-checklist"
      }
    },
    {
      "type": "layoutSection",
      "content": [
        {
          "type": "layoutColumn",
          "attrs": { "width": 25 },
          "content": [
            {
              "type": "paragraph",
              "content": [{ "type": "text", "text": "API: Ready" }]
            }
          ]
        },
        {
          "type": "layoutColumn",
          "attrs": { "width": 25 },
          "content": [
            {
              "type": "paragraph",
              "content": [{ "type": "text", "text": "DB: Ready" }]
            }
          ]
        },
        {
          "type": "layoutColumn",
          "attrs": { "width": 25 },
          "content": [
            {
              "type": "paragraph",
              "content": [{ "type": "text", "text": "Edge: Ready" }]
            }
          ]
        },
        {
          "type": "layoutColumn",
          "attrs": { "width": 25 },
          "content": [
            {
              "type": "paragraph",
              "content": [{ "type": "text", "text": "Queue: Ready" }]
            }
          ]
        }
      ]
    }
  ]
}
```

## Forge and Connect Macro Extension Envelopes

In `@atlaskit/adf-schema`, `attrs.parameters` is an unconstrained `{}` slot in raw JSON Schema, and `multiBodiedExtension.content` omits `minItems: 1`. Always run `node ./scripts/adf-cli.mjs validate --target confluence` to enforce macro envelope invariants:

| Node Type | Required Fields | Allowed `attrs` | Body Rule |
| --- | --- | --- | --- |
| `extension` | `type`, `attrs.extensionType`, `attrs.extensionKey` | `parameters` (plain object), `layout` (`default`, `wide`, `full-width`), `localId`, `text` | No `content` (bodiless block macro, e.g. `toc`). |
| `inlineExtension` | `type`, `attrs.extensionType`, `attrs.extensionKey` | `parameters` (plain object), `localId`, `text` (**no** `layout`) | No `content` (lives inside inline containers such as `paragraph`). |
| `bodiedExtension` | `type`, `attrs.extensionType`, `attrs.extensionKey`, `content` | `parameters` (plain object), `layout` (`default`, `wide`, `full-width`), `localId`, `text` | Non-empty `content` array of non-nestable block nodes. |
| `multiBodiedExtension` | `type`, `attrs.extensionType`, `attrs.extensionKey`, `content` | `parameters` (plain object), `layout` (`default`, `wide`, `full-width`), `localId`, `text` | Non-empty `content` array containing **only** `extensionFrame` children. |
| `extensionFrame` | `type`, `content` | None (`additionalProperties: false`; optional `marks` only) | Non-empty `content` array of block nodes for one macro tab/frame. |

### Macro Validation Caveats

1. **`attrs.parameters` must be a plain JSON object**: arrays (`["tab1"]`), primitives, or `null` fail with `adf:extension-parameters-type`.
2. **Runtime app parameter schemas (`adf:extension-runtime-parameters`)**: static ADF validation verifies the extension envelope only. At runtime, Connect/core macros (`com.atlassian.confluence.macro.core`) inspect `parameters.macroParams.<name>.value`, while Forge macros (`com.atlassian.ecosystem`) inspect `parameters.guestParams` according to the installed app manifest.
3. **Never send Confluence macros to Jira issue fields**: Jira Cloud REST v3 rejects `multiBodiedExtension`, `extensionFrame`, and Confluence-only macros with `400 INVALID_INPUT`. Project shared content into standard Jira blocks (`heading`, `table`, `panel`, `expand`) for Jira endpoints.

```json
{
  "version": 1,
  "type": "doc",
  "content": [
    {
      "type": "extension",
      "attrs": {
        "extensionType": "com.atlassian.confluence.macro.core",
        "extensionKey": "toc",
        "layout": "default",
        "localId": "toc-macro-1"
      }
    },
    {
      "type": "paragraph",
      "content": [
        { "type": "text", "text": "Release gate: " },
        {
          "type": "inlineExtension",
          "attrs": {
            "extensionType": "com.atlassian.ecosystem",
            "extensionKey": "forge-status-pill",
            "localId": "pill-macro-1",
            "parameters": {
              "guestParams": { "state": "APPROVED" }
            }
          }
        }
      ]
    },
    {
      "type": "bodiedExtension",
      "attrs": {
        "extensionType": "com.atlassian.confluence.macro.core",
        "extensionKey": "details",
        "layout": "wide",
        "localId": "details-macro-1",
        "parameters": {
          "macroParams": {
            "id": { "value": "release-meta" }
          },
          "macroMetadata": {
            "schemaVersion": { "value": "1" },
            "title": "Page Properties"
          }
        }
      },
      "content": [
        {
          "type": "table",
          "attrs": { "isNumberColumnEnabled": false, "layout": "default" },
          "content": [
            {
              "type": "tableRow",
              "content": [
                {
                  "type": "tableHeader",
                  "content": [
                    {
                      "type": "paragraph",
                      "content": [{ "type": "text", "text": "Version" }]
                    }
                  ]
                },
                {
                  "type": "tableCell",
                  "content": [
                    {
                      "type": "paragraph",
                      "content": [{ "type": "text", "text": "2026.12" }]
                    }
                  ]
                }
              ]
            }
          ]
        }
      ]
    },
    {
      "type": "multiBodiedExtension",
      "attrs": {
        "extensionType": "com.atlassian.ecosystem",
        "extensionKey": "forge-tabs",
        "layout": "default",
        "localId": "tabs-macro-1",
        "parameters": {
          "localId": "tabs-macro-1",
          "extensionTitle": "Forge Tabs",
          "guestParams": {
            "tabs": [{ "title": "Architecture" }, { "title": "Rollback Plan" }]
          }
        }
      },
      "content": [
        {
          "type": "extensionFrame",
          "content": [
            {
              "type": "paragraph",
              "content": [{ "type": "text", "text": "Zero-downtime blue/green cutover." }]
            }
          ]
        },
        {
          "type": "extensionFrame",
          "content": [
            {
              "type": "paragraph",
              "content": [{ "type": "text", "text": "Shift traffic back to blue target group." }]
            }
          ]
        }
      ]
    }
  ]
}
```
