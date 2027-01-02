# Comments, Labels, Attachments, Content State, and Permissions

## Contents

- [Footer Comments and Inline Text-Highlight Comments (REST v2)](#footer-comments-and-inline-text-highlight-comments-rest-v2)
- [Labels, Content Properties, and Content States (v2 Reads + v1 Writes)](#labels-content-properties-and-content-states-v2-reads--v1-writes)
- [VM-Safe Multipart Attachment Uploads (`rawBody: true`, Never `FormData`)](#vm-safe-multipart-attachment-uploads-rawbody-true-never-formdata)
- [Page Permissions and Access Checks (REST v2 Permissions vs Deprecated v1 Restrictions)](#page-permissions-and-access-checks-rest-v2-permissions-vs-deprecated-v1-restrictions)

## Footer Comments and Inline Text-Highlight Comments (REST v2)

Use Confluence REST v2 for both footer comments and inline text-selection comments (`REQUIRED SUB-SKILL: Use atlassian-adf` when building rich `atlas_doc_format` comment bodies):

- **Top-level footer comment:** `POST /wiki/api/v2/footer-comments` with `pageId` (or `blogPostId`) and `body`.
- **Reply to a comment:** Pass `parentCommentId` instead of `pageId` / `blogPostId` (never pass both `pageId` and `parentCommentId`).
- **Top-level inline comment:** `POST /wiki/api/v2/inline-comments` requires `pageId`, `body`, and `inlineCommentProperties`:
  - `textSelection`: exact visible text substring to highlight on the page.
  - `textSelectionMatchCount`: total occurrences of `textSelection` on the page (`>= 1`, strictly greater than `textSelectionMatchIndex`).
  - `textSelectionMatchIndex`: `0`-based occurrence index (`0` for the first match).

```json
{
  "pageId": "456789",
  "inlineCommentProperties": {
    "textSelection": "pool timeout to 5000ms",
    "textSelectionMatchCount": 1,
    "textSelectionMatchIndex": 0
  },
  "body": {
    "representation": "atlas_doc_format",
    "value": "{\"version\":1,\"type\":\"doc\",\"content\":[{\"type\":\"paragraph\",\"content\":[{\"type\":\"text\",\"text\":\"Verify this matches Terraform prod.tfvars.\"}]}]}"
  }
}
```

```javascript
async () => {
  const pageId = "456789";
  const commentDoc = {
    version: 1,
    type: "doc",
    content: [
      {
        type: "paragraph",
        content: [{ type: "text", text: "Verify this matches Terraform prod.tfvars." }],
      },
    ],
  };

  const [footerComment, inlineComment] = await Promise.all([
    codemode.request({
      method: "POST",
      path: "/wiki/api/v2/footer-comments",
      body: {
        pageId,
        body: {
          representation: "atlas_doc_format",
          value: JSON.stringify(commentDoc),
        },
      },
    }),
    codemode.request({
      method: "POST",
      path: "/wiki/api/v2/inline-comments",
      body: {
        pageId,
        inlineCommentProperties: {
          textSelection: "pool timeout to 5000ms",
          textSelectionMatchCount: 1,
          textSelectionMatchIndex: 0,
        },
        body: {
          representation: "atlas_doc_format",
          value: JSON.stringify(commentDoc),
        },
      },
    }),
  ]);

  return { footerCommentId: footerComment.id, inlineCommentId: inlineComment.id };
}
```

## Labels, Content Properties, and Content States (v2 Reads + v1 Writes)

- **Labels:** Read via v2 `GET /wiki/api/v2/pages/{id}/labels`. Add via v1 `POST /wiki/rest/api/content/{id}/label` (`[{ prefix: "global", name: "postmortem" }]`) and delete via v1 `DELETE /wiki/rest/api/content/{id}/label/{label}` (singular `/label`).
- **Content properties (JSON metadata on pages):** Read and create via v2 `GET` / `POST /wiki/api/v2/pages/{page-id}/properties` (`{ key, value }`).
- **Content states (status lozenge on a page):** Set via v1 `PUT /wiki/rest/api/content/{id}/state` with `query: { status: "current" }` (or `"draft"`) and `{ name, color }`. Note that setting a `"current"` content state publishes a new page version.

```javascript
async () => {
  const pageId = "98765";

  await Promise.all([
    codemode.request({
      method: "POST",
      path: `/wiki/rest/api/content/${encodeURIComponent(pageId)}/label`,
      body: [
        { prefix: "global", name: "postmortem" },
        { prefix: "global", name: "sev1" },
      ],
    }),
    codemode.request({
      method: "POST",
      path: `/wiki/api/v2/pages/${encodeURIComponent(pageId)}/properties`,
      body: {
        key: "incident.metadata",
        value: { severity: "SEV-1", service: "api-gateway" },
      },
    }),
    codemode.request({
      method: "PUT",
      path: `/wiki/rest/api/content/${encodeURIComponent(pageId)}/state`,
      query: { status: "current" },
      body: { name: "Ready for review", color: "#FFAB00" },
    }),
  ]);

  await codemode.request({
    method: "DELETE",
    path: `/wiki/rest/api/content/${encodeURIComponent(pageId)}/label/sev1`,
  });

  const labels = await codemode.request({
    method: "GET",
    path: `/wiki/api/v2/pages/${encodeURIComponent(pageId)}/labels`,
    query: { limit: 25 },
  });

  return { labels: (labels?.results ?? []).map((l) => l.name) };
}
```

## VM-Safe Multipart Attachment Uploads (`rawBody: true`, Never `FormData`)

Confluence attachment uploads exist only in REST v1 (`PUT /wiki/rest/api/content/{id}/child/attachment` for idempotent create-or-update, `POST` for create-only) and require `multipart/form-data` plus `X-Atlassian-Token: nocheck`:

- **Inside Code Mode VM scripts:** `FormData` and `Blob` are undefined (`ReferenceError`), and `codemode.request` accepts `{ method, path, query, body, contentType, rawBody }` (no `headers` map — the host proxy injects auth/XSRF headers). Construct a CRLF (`\r\n`) multipart payload string (or `Uint8Array` for binary bytes decoded with `atob`) with `rawBody: true` and `contentType: "multipart/form-data; boundary=" + boundary`.
- **Direct HTTP / `curl` callers outside Code Mode:** Include header `X-Atlassian-Token: nocheck` explicitly or Confluence rejects the upload with `403 XSRF check failed`.

```javascript
async () => {
  const pageId = "98765";
  const boundary = "----CodemodeConfluenceBoundary9f8e7d6c";
  const jsonPayload = JSON.stringify({ traceId: "gw-20270102", status: 502 }, null, 2);

  const multipartBody = [
    `--${boundary}`,
    'Content-Disposition: form-data; name="file"; filename="trace.json"',
    "Content-Type: application/json",
    "",
    jsonPayload,
    `--${boundary}`,
    'Content-Disposition: form-data; name="minorEdit"',
    "",
    "true",
    `--${boundary}`,
    'Content-Disposition: form-data; name="comment"',
    "",
    "Sanitized gateway diagnostic trace",
    `--${boundary}--`,
    "",
  ].join("\r\n");

  await codemode.request({
    method: "PUT",
    path: `/wiki/rest/api/content/${encodeURIComponent(pageId)}/child/attachment`,
    contentType: `multipart/form-data; boundary=${boundary}`,
    rawBody: true,
    body: multipartBody,
  });

  const attachments = await codemode.request({
    method: "GET",
    path: `/wiki/api/v2/pages/${encodeURIComponent(pageId)}/attachments`,
    query: { filename: "trace.json", limit: 1 },
  });

  return {
    attachmentId: attachments?.results?.[0]?.id ?? null,
    title: attachments?.results?.[0]?.title ?? null,
  };
}
```

## Page Permissions and Access Checks (REST v2 Permissions vs Deprecated v1 Restrictions)

Legacy v1 `/wiki/rest/api/content/{id}/restriction...` endpoints are deprecated in Confluence Cloud's OpenAPI spec. Use active REST v2 content-permission endpoints instead (plus v1 `/permission/check` for read-only evaluation):

- **List direct page permissions:** `GET /wiki/api/v2/pages/{id}/permissions` (`operation`: `"read"` or `"update"`, `principal-type`: `"user"` or `"group"`).
- **Add or replace page permissions:** `POST` or `PUT /wiki/api/v2/pages/{id}/permissions` with `{ permissions: [{ operation: "read" | "update", principals: [{ principalType: "user" | "group", principalId: "<accountId-or-groupId>" }] }] }`.
- **Check whether a subject can view or update content (read-only safe `POST`):** `POST /wiki/rest/api/content/{id}/permission/check` with `{ subject: { type: "user", identifier: "<accountId>" }, operation: "read" | "update" }`.

```javascript
async () => {
  const pageId = "98765";
  const accountId = "557058:808048b4-28e7-49a4-8b43-188abb47c98a";

  const [directPerms, accessCheck] = await Promise.all([
    codemode.request({
      method: "GET",
      path: `/wiki/api/v2/pages/${encodeURIComponent(pageId)}/permissions`,
      query: { limit: 50 },
    }),
    codemode.request({
      method: "POST",
      path: `/wiki/rest/api/content/${encodeURIComponent(pageId)}/permission/check`,
      body: {
        subject: { type: "user", identifier: accountId },
        operation: "update",
      },
    }),
  ]);

  // Optional write: grant explicit read + update permissions on the page
  const updatedPerms = await codemode.request({
    method: "POST",
    path: `/wiki/api/v2/pages/${encodeURIComponent(pageId)}/permissions`,
    body: {
      permissions: [
        {
          operation: "update",
          principals: [{ principalType: "user", principalId: accountId }],
        },
      ],
    },
  });

  return {
    existingCount: (directPerms?.results ?? []).length,
    hasUpdatePermission: Boolean(accessCheck?.hasPermission),
    updatedCount: (updatedPerms?.results ?? []).length,
  };
}
```
