# Page Lifecycle, Drafts, Moves, and Body Conversion

## Contents

- [Draft Page State Machine](#draft-page-state-machine)
- [End-to-End Draft Lifecycle Recipe (Create, Read, Update, Publish, Discard)](#end-to-end-draft-lifecycle-recipe-create-read-update-publish-discard)
- [Safe Read-Modify-Write on Published Pages and Live Docs](#safe-read-modify-write-on-published-pages-and-live-docs)
- [Sibling Reordering, Page Copy, and Bulk Archive (REST v1)](#sibling-reordering-page-copy-and-bulk-archive-rest-v1)
- [Asynchronous Body Format Conversion (`storage` to `atlas_doc_format`)](#asynchronous-body-format-conversion-storage-to-atlas_doc_format)

## Draft Page State Machine

Confluence REST v2 represents unpublished pages and shared edit drafts through explicit `status`, `get-draft`, `version.number`, and `draft=true` transitions:

```mermaid
stateDiagram-v2
    [*] --> NeverPublishedDraft: "POST /wiki/api/v2/pages (status='draft', spaceId)"
    NeverPublishedDraft --> NeverPublishedDraft: "PUT /wiki/api/v2/pages/{id} (status='draft', version.number=1)"
    NeverPublishedDraft --> Discarded: "DELETE /wiki/api/v2/pages/{id}?draft=true"
    NeverPublishedDraft --> PublishedV1: "PUT /wiki/api/v2/pages/{id} (status='current', version.number=1, non-empty title)"
    PublishedV1 --> PublishedNext: "GET ?body-format=... then PUT (status='current', version.number=N+1)"
    PublishedNext --> SharedEditDraft: "PUT /wiki/api/v2/pages/{id} (status='draft', version.number=1)"
    SharedEditDraft --> PublishedNext: "PUT /wiki/api/v2/pages/{id} (status='current', version.number=N+1)"
    SharedEditDraft --> PublishedUnchanged: "DELETE /wiki/api/v2/pages/{id}?draft=true"
```

### Critical Parameter Matrix for `POST`, `GET`, `PUT`, and `DELETE`

| Action | Endpoint & Query | Body `status` | `version.number` | Key Trap Avoided |
| --- | --- | --- | --- | --- |
| Create draft under parent | `POST /wiki/api/v2/pages` (`?private=true` optional) | `"draft"` | _(omit)_ | Omitting `status` publishes `"current"` immediately. |
| Create space-root draft | `POST /wiki/api/v2/pages?root-level=true` | `"draft"` | _(omit)_ | Never pass `parentId` when `root-level=true`. |
| Read draft body by ID | `GET /wiki/api/v2/pages/{id}?get-draft=true&body-format=atlas_doc_format` | — | — | Omitting `get-draft=true` returns `404` on never-published drafts; omitting `body-format` returns empty `body`. |
| Save edits to draft | `PUT /wiki/api/v2/pages/{id}` | `"draft"` | `1` | Incrementing `version.number` while `status` is `"draft"` triggers `400` or `409`. |
| Publish never-published draft | `PUT /wiki/api/v2/pages/{id}` | `"current"` | `1` | First published revision of a new page is `1`, and `title` must be non-empty. |
| Publish draft on existing v`N` page | `PUT /wiki/api/v2/pages/{id}` | `"current"` | `N + 1` | Fetch the live published `version.number` (`N`) without `get-draft` first. |
| Discard draft | `DELETE /wiki/api/v2/pages/{id}?draft=true` | — | — | Omitting `draft=true` fails on new drafts or moves the live published page to Trash. |

## End-to-End Draft Lifecycle Recipe (Create, Read, Update, Publish, Discard)

When writing `atlas_doc_format` bodies, load `atlassian-adf` (`REQUIRED SUB-SKILL: Use atlassian-adf`) and validate complex ADF payloads locally with `adf-cli.mjs` before stringifying `body.value`.

```javascript
async () => {
  // 1. Resolve space key "ENG" -> numeric spaceId and parent title -> parentId
  const spaceRes = await codemode.request({
    method: "GET",
    path: "/wiki/api/v2/spaces",
    query: { keys: "ENG", limit: 1 },
  });
  const space = spaceRes?.results?.[0];
  if (!space) throw new Error('Space "ENG" not found');
  const spaceId = String(space.id);

  const parentRes = await codemode.request({
    method: "GET",
    path: "/wiki/api/v2/pages",
    query: { "space-id": spaceId, title: "Incident Reviews", status: "current", limit: 1 },
  });
  const parentId = parentRes?.results?.[0] ? String(parentRes.results[0].id) : undefined;

  // 2. Create unpublished draft page in atlas_doc_format
  const initialDoc = {
    version: 1,
    type: "doc",
    content: [
      {
        type: "paragraph",
        content: [{ type: "text", text: "Initial postmortem notes (unpublished draft)." }],
      },
    ],
  };

  const created = await codemode.request({
    method: "POST",
    path: "/wiki/api/v2/pages",
    body: {
      spaceId,
      status: "draft",
      title: "2027-01-02 Gateway Postmortem",
      ...(parentId ? { parentId } : {}),
      body: {
        representation: "atlas_doc_format",
        value: JSON.stringify(initialDoc),
      },
    },
  });
  const draftId = String(created.id);

  // 3. Read back draft body (both get-draft=true and body-format are mandatory)
  const fetched = await codemode.request({
    method: "GET",
    path: `/wiki/api/v2/pages/${encodeURIComponent(draftId)}`,
    query: { "get-draft": true, "body-format": "atlas_doc_format" },
  });
  const savedDoc = JSON.parse(fetched.body.atlas_doc_format.value);

  // 4. Append a block while keeping the page in "draft" status (version.number MUST stay 1)
  const nextDoc = {
    version: 1,
    type: "doc",
    content: [
      ...savedDoc.content,
      {
        type: "paragraph",
        content: [{ type: "text", text: "Mitigation: Rolled back pool timeout to 5000ms." }],
      },
    ],
  };

  const updatedDraft = await codemode.request({
    method: "PUT",
    path: `/wiki/api/v2/pages/${encodeURIComponent(draftId)}`,
    body: {
      id: draftId,
      status: "draft",
      title: fetched.title || "2027-01-02 Gateway Postmortem",
      spaceId,
      ...(parentId ? { parentId } : {}),
      body: {
        representation: "atlas_doc_format",
        value: JSON.stringify(nextDoc),
      },
      version: { number: 1, message: "Append mitigation notes to draft" },
    },
  });

  // 5a. To publish this never-published draft live, set status="current" and version.number=1.
  // 5b. To discard instead without publishing, call DELETE with query: { draft: true }.
  const shouldPublish = true;
  if (shouldPublish) {
    const published = await codemode.request({
      method: "PUT",
      path: `/wiki/api/v2/pages/${encodeURIComponent(draftId)}`,
      body: {
        id: draftId,
        status: "current",
        title: updatedDraft.title || "2027-01-02 Gateway Postmortem",
        spaceId,
        ...(parentId ? { parentId } : {}),
        body: {
          representation: "atlas_doc_format",
          value: JSON.stringify(nextDoc),
        },
        version: { number: 1, message: "Publish postmortem" },
      },
    });
    return { id: published.id, status: published.status, version: published.version?.number };
  }

  await codemode.request({
    method: "DELETE",
    path: `/wiki/api/v2/pages/${encodeURIComponent(draftId)}`,
    query: { draft: true },
  });
  return { id: draftId, status: "discarded" };
}
```

## Safe Read-Modify-Write on Published Pages and Live Docs

- **`PUT /wiki/api/v2/pages/{id}` replaces the entire body.** Always `GET /wiki/api/v2/pages/{id}?body-format=atlas_doc_format` (or `storage`) first, append or edit blocks, and send `version: { number: current.version.number + 1 }`.
- **Envelope asymmetry:** `GET ?body-format=atlas_doc_format` returns `page.body.atlas_doc_format.value`, whereas `POST` and `PUT` take `body: { representation: "atlas_doc_format", value: "<json-string>" }`.
- **Live Docs:** Passing `subtype: "live"` on `POST /wiki/api/v2/pages` creates a Confluence Live Doc instead of a versioned standard page. Inspect `page.subtype` on `GET` before assuming standard version history semantics.
- **Preserving legacy XHTML macros:** If a page uses legacy `<ac:structured-macro>` blocks that have no ADF equivalent, fetch and update using `representation: "storage"` rather than corrupting XML tags inside ADF `text` nodes.

```javascript
async () => {
  const pageId = "456789";
  const current = await codemode.request({
    method: "GET",
    path: `/wiki/api/v2/pages/${encodeURIComponent(pageId)}`,
    query: { "body-format": "atlas_doc_format" },
  });

  const doc = JSON.parse(current.body.atlas_doc_format.value);
  const mergedDoc = {
    version: 1,
    type: "doc",
    content: [
      ...doc.content,
      {
        type: "paragraph",
        content: [{ type: "text", text: "Reviewed by SRE on-call." }],
      },
    ],
  };

  const saved = await codemode.request({
    method: "PUT",
    path: `/wiki/api/v2/pages/${encodeURIComponent(pageId)}`,
    body: {
      id: String(current.id),
      status: "current",
      title: current.title,
      body: {
        representation: "atlas_doc_format",
        value: JSON.stringify(mergedDoc),
      },
      version: {
        number: Number(current.version.number) + 1,
        message: "Append SRE sign-off",
      },
    },
  });

  return { id: saved.id, title: saved.title, version: saved.version?.number };
}
```

## Sibling Reordering, Page Copy, and Bulk Archive (REST v1)

Confluence REST v2 `PUT /wiki/api/v2/pages/{id}` can change `parentId` within the same space, **not** exact sibling order, single-call page duplication, or bulk archiving. Use active REST v1 operations for those workflows:

- **Move relative to sibling or parent:** `PUT /wiki/rest/api/content/{pageId}/move/{position}/{targetId}` where `{position}` is:
  - `before` or `after` when `{targetId}` is a sibling page ID.
  - `append` when `{targetId}` is the destination parent page ID.
- **Copy a single page:** `POST /wiki/rest/api/content/{id}/copy` with `destination: { type: "parent_page", value: "<parentId>" }` (or `"space"`).
- **Archive pages in bulk:** `POST /wiki/rest/api/content/archive` with `{ pages: [{ id: 98765 }] }` (returns a long-task ID link).

```javascript
async () => {
  const pageId = "98765";
  const siblingId = "98700";
  const destinationParentId = "10050";

  // 1. Place page 98765 immediately below sibling page 98700
  const moved = await codemode.request({
    method: "PUT",
    path: `/wiki/rest/api/content/${encodeURIComponent(pageId)}/move/after/${encodeURIComponent(siblingId)}`,
  });

  // 2. Copy page 98765 under destinationParentId with a new title
  const copied = await codemode.request({
    method: "POST",
    path: `/wiki/rest/api/content/${encodeURIComponent(pageId)}/copy`,
    body: {
      copyAttachments: true,
      copyPermissions: true,
      copyProperties: true,
      copyLabels: true,
      pageTitle: "2027-01-02 Gateway Postmortem (Template Copy)",
      destination: {
        type: "parent_page",
        value: destinationParentId,
      },
    },
  });

  // 3. Archive an obsolete page tree entry
  const archiveTask = await codemode.request({
    method: "POST",
    path: "/wiki/rest/api/content/archive",
    body: { pages: [{ id: Number(copied.id) }] },
  });

  return {
    movedPageId: moved?.page?.id ?? pageId,
    copiedPageId: copied?.id ?? null,
    archiveTask,
  };
}
```

## Asynchronous Body Format Conversion (`storage` to `atlas_doc_format`)

Confluence retired synchronous `POST /wiki/rest/api/contentbody/convert/{to}`. Start an asynchronous conversion job and poll its `asyncId` (both endpoints work even when `CONFLUENCE_READ_ONLY=true`):

```javascript
async () => {
  const job = await codemode.request({
    method: "POST",
    path: "/wiki/rest/api/contentbody/convert/async/atlas_doc_format",
    query: { contentIdContext: "98765" },
    body: {
      representation: "storage",
      value: '<p>Runbook summary</p><ac:structured-macro ac:name="toc"/>',
    },
  });

  if (!job?.asyncId) {
    throw new Error("Async conversion did not return an asyncId");
  }

  for (let attempt = 0; attempt < 15; attempt += 1) {
    const poll = await codemode.request({
      method: "GET",
      path: `/wiki/rest/api/contentbody/convert/async/${encodeURIComponent(job.asyncId)}`,
    });
    if (poll.status === "COMPLETED") {
      return {
        representation: poll.representation,
        adfDoc: JSON.parse(poll.value),
      };
    }
    if (poll.status === "FAILED") {
      throw new Error(`Async body conversion failed: ${poll.error ?? "unknown error"}`);
    }
    await new Promise((resolve) => setTimeout(resolve, 300));
  }

  throw new Error(`Timed out waiting for async conversion ${job.asyncId}`);
}
```
