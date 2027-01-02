# JQL Search, Counting, Expressions, and Multi-Issue Triage

## Contents

- [Cursor-Paginated JQL Search (`POST /rest/api/3/search/jql`)](#cursor-paginated-jql-search-post-restapi3searchjql)
- [Fast Counts, JQL Syntax Checks, and Jira Expressions (Read-Only Safe `POST`)](#fast-counts-jql-syntax-checks-and-jira-expressions-read-only-safe-post)
- [Single-Script Multi-Issue Triage Without `N+1` Watcher or Worklog Calls](#single-script-multi-issue-triage-without-n1-watcher-or-worklog-calls)

## Cursor-Paginated JQL Search (`POST /rest/api/3/search/jql`)

Jira Cloud retired `GET` and `POST /rest/api/3/search` (`CHANGE-2046`, HTTP `410 Gone`). Always query issues with `POST /rest/api/3/search/jql`:

1. **Project `fields` explicitly:** Omitting `fields` (or passing `*all`) returns hundreds of tenant custom fields per issue and blows past Code Mode's `24,000`-character response cap.
2. **Paginate with `nextPageToken` and `isLast`:** `/rest/api/3/search/jql` uses opaque cursor tokens (`nextPageToken`), **not** `startAt` offset pagination.
3. **Read-only compatibility:** `POST /rest/api/3/search/jql` is allowlisted in `--read-only` / `JIRA_READ_ONLY=true` mode.

```javascript
async () => {
  const issues = [];
  let nextPageToken = undefined;

  for (let pageNum = 0; pageNum < 5; pageNum += 1) {
    const res = await codemode.request({
      method: "POST",
      path: "/rest/api/3/search/jql",
      body: {
        jql: 'project = "OPS" AND statusCategory != Done ORDER BY priority ASC, updated DESC',
        fields: ["summary", "status", "priority", "assignee", "updated"],
        maxResults: 50,
        ...(nextPageToken ? { nextPageToken } : {}),
      },
    });

    for (const issue of res?.issues ?? []) {
      issues.push({
        key: issue.key,
        summary: issue.fields?.summary ?? "",
        status: issue.fields?.status?.name ?? null,
        priority: issue.fields?.priority?.name ?? null,
        assignee: issue.fields?.assignee?.displayName ?? "Unassigned",
        updated: issue.fields?.updated ?? null,
      });
    }

    if (res?.isLast || !res?.nextPageToken || (res?.issues ?? []).length === 0) {
      nextPageToken = res?.nextPageToken ?? null;
      break;
    }
    nextPageToken = res.nextPageToken;
  }

  return { count: issues.length, nextPageToken: nextPageToken ?? null, issues };
}
```

## Fast Counts, JQL Syntax Checks, and Jira Expressions (Read-Only Safe `POST`)

Before running heavy aggregations or user-supplied JQL strings, use Jira Cloud's dedicated read-only `POST` endpoints (all allowlisted under `JIRA_READ_ONLY=true`):

- **Approximate issue total without fetching issues:** `POST /rest/api/3/search/approximate-count` with `{ jql }`.
- **Parse and validate JQL syntax/errors:** `POST /rest/api/3/jql/parse` with `query: { validation: "strict" }` and `{ queries: [jql] }`.
- **Server-side aggregation via Jira Expressions:** `POST /rest/api/3/expression/evaluate` (never retired `/rest/api/3/expression/eval`).

```javascript
async () => {
  const jql = 'project = "OPS" AND statusCategory = "In Progress"';

  const [parsed, approxCount, evaluated] = await Promise.all([
    codemode.request({
      method: "POST",
      path: "/rest/api/3/jql/parse",
      query: { validation: "strict" },
      body: { queries: [jql] },
    }),
    codemode.request({
      method: "POST",
      path: "/rest/api/3/search/approximate-count",
      body: { jql },
    }),
    codemode.request({
      method: "POST",
      path: "/rest/api/3/expression/evaluate",
      body: {
        expression: "issues.map(i => ({ key: i.key, status: i.status.name }))",
        context: {
          issues: {
            jql: { query: jql, maxResults: 20 },
          },
        },
      },
    }),
  ]);

  return {
    jqlErrors: parsed?.queries?.[0]?.errors ?? [],
    approximateCount: approxCount?.count ?? 0,
    sample: evaluated?.value ?? [],
  };
}
```

## Single-Script Multi-Issue Triage Without `N+1` Watcher or Worklog Calls

When triaging a batch of issues for transitions, watcher counts, and worklog counts:

1. Include `"watches"` and `"worklog"` in `POST /rest/api/3/search/jql` `fields`:
   - Read `issue.fields.watches.watchCount` directly (eliminates `N` calls to `GET /rest/api/3/issue/{key}/watchers`).
   - Read `issue.fields.worklog.total` directly — **never** `issue.fields.worklog.worklogs.length`, because Jira truncates inline `worklogs` arrays at `20` entries!
2. Query `GET /rest/api/3/issue/{key}/transitions` per issue using **bounded concurrency (`5`)** so large batches do not trigger HTTP `429` rate limits.

```javascript
async () => {
  const mapBounded = async (items, limit, fn) => {
    const out = new Array(items.length);
    let cursor = 0;
    const workers = Array.from({ length: Math.min(limit, items.length) }, async () => {
      while (cursor < items.length) {
        const idx = cursor;
        cursor += 1;
        out[idx] = await fn(items[idx]);
      }
    });
    await Promise.all(workers);
    return out;
  };

  const searchRes = await codemode.request({
    method: "POST",
    path: "/rest/api/3/search/jql",
    body: {
      jql: 'project = "OPS" AND priority in ("Highest", "High") AND statusCategory != Done ORDER BY key ASC',
      fields: ["summary", "status", "priority", "assignee", "watches", "worklog"],
      maxResults: 25,
    },
  });

  const digest = await mapBounded(searchRes?.issues ?? [], 5, async (issue) => {
    const trans = await codemode.request({
      method: "GET",
      path: `/rest/api/3/issue/${encodeURIComponent(issue.key)}/transitions`,
    });

    return {
      key: issue.key,
      summary: issue.fields?.summary ?? "",
      priority: issue.fields?.priority?.name ?? null,
      status: issue.fields?.status?.name ?? null,
      assignee: issue.fields?.assignee?.displayName ?? "Unassigned",
      watcherCount: issue.fields?.watches?.watchCount ?? 0,
      worklogCount: issue.fields?.worklog?.total ?? 0,
      transitions: (trans?.transitions ?? []).map((t) => ({
        id: t.id,
        name: t.name,
        toStatus: t.to?.name ?? null,
      })),
    };
  });

  return { count: digest.length, issues: digest };
}
```
