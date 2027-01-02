---
name: confluence-cloud
description: "Use when creating, reading, drafting, updating, moving, or searching Confluence Cloud pages, drafts, spaces, comments, labels, attachments, or restrictions. Also use for CQL queries, spaceId or parentId resolution, draft version rules, async body conversion, and REST v2 or REST v1 Code Mode workflows."
license: MIT
metadata:
  version: "0.1.0"
  author: "Keshav Jat"
  category: "atlassian"
  tags: "atlassian,confluence,confluence-cloud,cql,rest-v2,rest-v1,codemode,mcp"
---

# Confluence Cloud Workflows

Route Confluence Cloud tasks by user problem across REST v2 (`/wiki/api/v2/...`) and REST v1 (`/wiki/rest/api/...`).

**Violating the letter of these rules violates the spirit of these rules.**

## When to Use This Skill

- Use this skill when creating, reading, updating, publishing, or deleting Confluence pages, drafts, Live Docs, or blog posts.
- Use this skill when resolving space keys, searching with CQL, traversing page trees, or moving and archiving pages.
- Use this skill when managing footer or inline comments, labels, attachments, content properties, states, or page permissions.
- Do not use this skill alone for ADF node grammar (`atlassian-adf`) or Jira Cloud issue workflows (`jira-cloud`).

## Problem Router

Match the user problem below and read the linked playbook before calling Confluence endpoints.

| User Problem | Required API Sequence | Playbook |
| --- | --- | --- |
| Create, read, update, publish, or discard an unpublished draft page | Resolve `spaceId` via `GET /wiki/api/v2/spaces`, create with `status: "draft"`, read with `get-draft=true`, update with `version.number: 1`, or delete with `draft=true` | [page-lifecycle-and-drafts.md](./references/page-lifecycle-and-drafts.md) |
| Create or update a published page or Live Doc without data loss | Fetch `GET /wiki/api/v2/pages/{id}?body-format=...`, merge content, and send `PUT` with `version.number + 1` | [page-lifecycle-and-drafts.md](./references/page-lifecycle-and-drafts.md) |
| Reorder siblings, copy pages, archive pages, or convert `storage` XHTML to ADF | Route sibling move, copy, archive, and async `contentbody/convert/async/{to}` tasks to REST v1 | [page-lifecycle-and-drafts.md](./references/page-lifecycle-and-drafts.md) |
| Resolve space keys or titles, run CQL queries, list drafts, or walk trees | Resolve IDs in v2, run CQL via `GET /wiki/rest/api/search`, parse cursors with `URLSearchParams`, and cap tree depth | [search-spaces-and-hierarchy.md](./references/search-spaces-and-hierarchy.md) |
| Manage comments, labels, attachments, properties, states, or page permissions | Use v2 for comments, properties, and page permissions, and use v1 for label writes, states, and multipart attachments | [comments-labels-attachments-permissions.md](./references/comments-labels-attachments-permissions.md) |

## REST v2 vs REST v1 Capability Boundary

Confluence REST v2 does not cover every workflow. Route each capability to its active API version:

| Capability | Active Endpoint Surface | Critical Rule |
| --- | --- | --- |
| Space, page, blog, comment, property, and permission CRUD | REST v2 (`/wiki/api/v2/...`) | Pass numeric `spaceId` and `pageId` strings, never space keys. |
| CQL full-text and draft discovery search | REST v1 (`GET /wiki/rest/api/search`) | Pass `cqlcontext: '{"contentStatuses":["draft"]}'` for drafts because CQL lacks a `status` field. |
| Sibling-ordered page move, copy, and bulk archive | REST v1 (`/wiki/rest/api/content/...`) | Use `PUT .../move/{position}/{targetId}` (`before`, `after`, `append`). |
| Label creation and label deletion | REST v1 (`POST` and `DELETE /wiki/rest/api/content/{id}/label`) | REST v2 label endpoints only support `GET` reads. |
| Multipart file attachment uploads | REST v1 (`PUT /wiki/rest/api/content/{id}/child/attachment`) | Send `rawBody: true` with `multipart/form-data; boundary=...` inside Code Mode. |
| Body format conversion (`storage` or `wiki` to `atlas_doc_format`) | REST v1 (`/wiki/rest/api/contentbody/convert/async/{to}`) | Confluence retired synchronous `/convert/{to}`, so calls fail before network I/O. |

## Non-Negotiable Draft and Sandbox Invariants

1. Resolve space keys to numeric `spaceId` values via `GET /wiki/api/v2/spaces?keys=...` before v2 writes.
2. Pass `status: "draft"` on `POST /wiki/api/v2/pages` to keep a new page unpublished.
3. Pass `get-draft=true` and `body-format` on `GET /wiki/api/v2/pages/{id}` when reading a draft.
4. Never pass `status=draft` to `GET /wiki/api/v2/pages`, which only accepts `current`, `archived`, `deleted`, or `trashed`.
5. Set `version.number` to `1` on `PUT /wiki/api/v2/pages/{id}` while `status` stays `"draft"`.
6. Set `version.number` to `1` when publishing a never-published draft, or `currentVersion + 1` on published pages.
7. Pass `draft=true` on `DELETE /wiki/api/v2/pages/{id}` to discard a draft without trashing published content.
8. Never call `new URL()`, `new FormData()`, `new Blob()`, `Buffer`, or `process` inside Code Mode VM scripts.
9. Parse `_links.next` cursors with `new URLSearchParams(nextLink.split("?")[1] ?? "")` and keep responses under `22000` characters.

## Cross-Skill Escalation and Handoff

- **Authoring, validating, wrapping, unwrapping, or exporting `atlas_doc_format` ADF v1 payloads or macros:** Load `atlassian-adf` (`REQUIRED SUB-SKILL: Use atlassian-adf`).
- **Jira Cloud JQL, issue creation, transitions, Agile sprints, or JSM requests:** Route to `jira-cloud` (`REQUIRED SUB-SKILL: Use jira-cloud`).

## Red Flags — Stop and Fix Your Approach

- Passing a space key (`"ENG"`) instead of a numeric `spaceId` (`"10001"`) to `/wiki/api/v2/pages`.
- Querying `GET /wiki/api/v2/pages?status=draft` or writing `status = "draft"` inside a raw CQL string.
- Incrementing `version.number` to `2` while saving an unpublished draft via `PUT /wiki/api/v2/pages/{id}`.
- Calling `DELETE /wiki/api/v2/pages/{id}` without `query: { draft: true }` when discarding a draft.
- Calling `GET /wiki/api/v2/pages/{id}` without `body-format` and assuming the page body is empty.
- Instantiating `new URL()`, `new FormData()`, or `new Blob()` inside a Code Mode `async () =>` script.
- Passing an unsupported `headers` property to `codemode.request({ method, path, query, body, contentType, rawBody })`.
- Using deprecated v1 `/wiki/rest/api/content/{id}/restriction` instead of v2 `/wiki/api/v2/pages/{id}/permissions`.

## Common Rationalizations

| Excuse | Reality |
| --- | --- |
| "Our rule says REST v2 only, so label writes, sibling moves, and uploads must use v2." | REST v2 lacks CQL search, label writes, sibling moves, uploads, and body conversion. Route those gaps to active REST v1 paths. |
| "Every Confluence `PUT` increments `version.number` by `1`." | Unpublished drafts stay at `version.number: 1`. Sending `2` on a draft causes a `400` or `409` version error. |
| "`new URL(res._links.next, base)` is standard JavaScript for cursor extraction." | Code Mode VM sandboxes omit `URL`, `FormData`, and `Blob`. Use `new URLSearchParams(next.split("?")[1] ?? "")`. |
| "`GET /wiki/api/v2/pages/{id}` returned `body: {}`, so the draft body failed to save." | REST v2 omits page bodies unless you pass `body-format` and `get-draft=true`. |
| "Pasting `<ac:structured-macro>` into `atlas_doc_format` saves an async conversion call." | ADF escapes raw XML tags into literal text. Convert via `/wiki/rest/api/contentbody/convert/async/atlas_doc_format` or keep `storage`. |
