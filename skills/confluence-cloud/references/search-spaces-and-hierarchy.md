# Search, Space Resolution, Pagination, and Page Hierarchy

## Contents

- [Resolving Human Identifiers (`spaceKey` and Page Titles)](#resolving-human-identifiers-spacekey-and-page-titles)
- [CQL Search and Draft Discovery (`cqlcontext`)](#cql-search-and-draft-discovery-cqlcontext)
- [VM-Safe Cursor Extraction (`URLSearchParams`, Never `new URL`)](#vm-safe-cursor-extraction-urlsearchparams-never-new-url)
- [Bounded Descendant Tree Traversal Within the 24,000-Character Cap](#bounded-descendant-tree-traversal-within-the-24000-character-cap)

## Resolving Human Identifiers (`spaceKey` and Page Titles)

Users supply space keys (`"ENG"`) and page titles (`"Architecture"`), whereas Confluence REST v2 requires numeric IDs (`spaceId`, `parentId`, `pageId`):

1. **Space key to `spaceId` and `homepageId`:** Call `GET /wiki/api/v2/spaces` with `query: { keys: "ENG", limit: 1 }`. Each item in `results` includes `id`, `key`, `name`, `type`, and `homepageId`.
2. **Exact page title in space to `pageId`:** Call `GET /wiki/api/v2/pages` with `query: { "space-id": spaceId, title: "Architecture", status: "current", limit: 5 }`. Always omit `body-format` during ID lookups so page bodies never waste bandwidth or context tokens.

```javascript
async () => {
  const spaceRes = await codemode.request({
    method: "GET",
    path: "/wiki/api/v2/spaces",
    query: { keys: "ENG", limit: 1 },
  });
  const space = spaceRes?.results?.[0];
  if (!space) return { found: false, reason: "Space ENG not found" };

  const pageRes = await codemode.request({
    method: "GET",
    path: "/wiki/api/v2/pages",
    query: {
      "space-id": String(space.id),
      title: "Architecture",
      status: "current",
      limit: 5,
    },
  });

  return {
    found: true,
    spaceId: String(space.id),
    homepageId: space.homepageId ? String(space.homepageId) : null,
    matches: (pageRes?.results ?? []).map((p) => ({
      id: String(p.id),
      title: p.title,
      parentId: p.parentId ? String(p.parentId) : null,
    })),
  };
}
```

## CQL Search and Draft Discovery (`cqlcontext`)

Use REST v1 `GET /wiki/rest/api/search` for full-text queries, label filters, date ranges, and space-wide draft discovery:

- **Relative dates in CQL:** Use `now("-7d")`, `startOfMonth()`, or ISO dates (`"2027-01-01"`). Bare Jira JQL syntax (`lastModified >= -7d`) fails in Confluence CQL.
- **Suppress snippet bloat:** Pass `excerpt: "none"` unless search highlights are required.
- **Listing draft pages across a space:**
  - Never call `GET /wiki/api/v2/pages?status=draft` (`status` only allows `current`, `archived`, `deleted`, `trashed`).
  - Never put `status = "draft"` inside the `cql` string (Confluence CQL has no `status` field).
  - Instead, pass `cql: 'space = "ENG" AND type = page'` together with `cqlcontext: JSON.stringify({ contentStatuses: ["draft"] })`.

```javascript
async () => {
  const [recentPublished, unpublishedDrafts] = await Promise.all([
    codemode.request({
      method: "GET",
      path: "/wiki/rest/api/search",
      query: {
        cql: 'space = "ENG" AND type = page AND lastModified >= now("-7d") ORDER BY lastModified DESC',
        excerpt: "none",
        limit: 25,
      },
    }),
    codemode.request({
      method: "GET",
      path: "/wiki/rest/api/search",
      query: {
        cql: 'space = "ENG" AND type = page ORDER BY lastModified DESC',
        cqlcontext: JSON.stringify({ contentStatuses: ["draft"] }),
        excerpt: "none",
        limit: 25,
      },
    }),
  ]);

  const projectHits = (res) =>
    (res?.results ?? []).map((item) => ({
      id: String(item.content?.id ?? ""),
      title: item.content?.title ?? item.title ?? "",
      status: item.content?.status ?? null,
      lastModified: item.lastModified ?? null,
    }));

  return {
    recentPublished: projectHits(recentPublished),
    unpublishedDrafts: projectHits(unpublishedDrafts),
  };
}
```

## VM-Safe Cursor Extraction (`URLSearchParams`, Never `new URL`)

Inside Code Mode's hardened `vm.createContext({})` sandbox (`NodeSandboxExecutor`), `URL` is **not defined** (`new URL(...)` throws `ReferenceError: URL is not defined`), while `URLSearchParams` **is** provided:

- Extract query parameters from relative `res._links?.next` strings by splitting on `"?"` and constructing `new URLSearchParams(queryPart)`:
  - `URLSearchParams.get("cursor")` percent-decodes the opaque cursor once, preventing double-encoding (`%3D` -> `%253D`) when passed back in `query: { cursor }`.
  - Do not pass v1 `res._links.next` directly as `codemode.request({ path })` because v1 `_links.next` often omits the `/wiki` prefix (`/rest/api/search?...` instead of `/wiki/rest/api/search?...`).

## Bounded Descendant Tree Traversal Within the 24,000-Character Cap

`@cloudflare/codemode/mcp` truncates serialized tool responses at `24,000` characters. To inspect a deep page tree without `N+1` calls or mid-JSON truncation:

1. Use `GET /wiki/api/v2/pages/{id}/descendants` with `depth: 5` (maximum depth per call is `5`; default is `2`).
2. When a child node has `type === "folder"`, continue traversal through `GET /wiki/api/v2/folders/{id}/descendants` so pages nested inside Confluence Folders are included.
3. Enqueue frontier nodes at relative `depth === 5`, project compact `{ id, type, title, parentId, depth }` records, and stop cleanly before `JSON.stringify(output).length` approaches `22,000` characters.

```javascript
async () => {
  const parseNextCursor = (nextLink) => {
    if (!nextLink || typeof nextLink !== "string") return null;
    const qIndex = nextLink.indexOf("?");
    if (qIndex === -1) return null;
    const params = new URLSearchParams(nextLink.slice(qIndex + 1));
    return params.get("cursor");
  };

  const rootPageId = "10001";
  const maxNodes = 120;
  const maxRequests = 15;
  const seen = new Set([rootPageId]);
  const queue = [{ id: rootPageId, type: "page", baseDepth: 0 }];
  const nodes = [];
  let requests = 0;
  let truncated = false;

  while (queue.length > 0 && requests < maxRequests && !truncated) {
    const current = queue.shift();
    let cursor = null;

    while (requests < maxRequests) {
      const query = { depth: 5, limit: 50, ...(cursor ? { cursor } : {}) };
      const res =
        current.type === "folder"
          ? await codemode.request({
              method: "GET",
              path: `/wiki/api/v2/folders/${encodeURIComponent(current.id)}/descendants`,
              query,
            })
          : await codemode.request({
              method: "GET",
              path: `/wiki/api/v2/pages/${encodeURIComponent(current.id)}/descendants`,
              query,
            });
      requests += 1;

      for (const item of res?.results ?? []) {
        const id = String(item.id);
        if (seen.has(id)) continue;
        seen.add(id);

        const relDepth = Number(item.depth ?? 1);
        const absDepth = current.baseDepth + relDepth;
        if (relDepth === 5 && (item.type === "page" || item.type === "folder")) {
          queue.push({ id, type: item.type, baseDepth: absDepth });
        }

        if (nodes.length >= maxNodes) {
          truncated = true;
          break;
        }
        nodes.push({
          id,
          type: item.type ?? "page",
          title: item.title ?? "",
          parentId: item.parentId ? String(item.parentId) : current.id,
          depth: absDepth,
        });
      }

      cursor = parseNextCursor(res?._links?.next);
      if (!cursor || truncated) {
        if (cursor) truncated = true;
        break;
      }
    }
  }

  if (queue.length > 0) truncated = true;
  const result = {
    rootPageId,
    requests,
    truncated,
    remainingFrontierIds: queue.slice(0, 15).map((q) => q.id),
    count: nodes.length,
    nodes,
  };

  while (JSON.stringify(result).length > 22000 && result.nodes.length > 10) {
    result.nodes.splice(-10);
    result.count = result.nodes.length;
    result.truncated = true;
  }
  return result;
}
```
