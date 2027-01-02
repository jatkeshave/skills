# Agile Boards, Sprints, Releases, and Jira Service Management (JSM)

## Contents

- [Agile Board and Active Sprint Discovery + Non-Deprecated Sprint Issue Queries](#agile-board-and-active-sprint-discovery--non-deprecated-sprint-issue-queries)
- [Moving Issues Into Sprints, Returning to Backlog, and Managing Release Versions](#moving-issues-into-sprints-returning-to-backlog-and-managing-release-versions)
- [JSM Service Desks, Queues, SLAs, and Approvals](#jsm-service-desks-queues-slas-and-approvals)
- [JSM Internal Notes vs Customer Replies and 2-Step Private Attachments](#jsm-internal-notes-vs-customer-replies-and-2-step-private-attachments)

## Agile Board and Active Sprint Discovery + Non-Deprecated Sprint Issue Queries

Jira Software Agile uses numeric `boardId` and `sprintId` identifiers under `/rest/agile/1.0/...`:

1. **Find project boards:** `GET /rest/agile/1.0/board` with `query: { projectKeyOrId: "OPS", type: "scrum" }` (or `"kanban"`).
2. **Find active or future sprints:** `GET /rest/agile/1.0/board/{boardId}/sprint` with `query: { state: "active" }` (or `"active,future"`).
3. **Query sprint issues via `POST /rest/api/3/search/jql`:** Atlassian deprecated `GET /rest/agile/1.0/sprint/{sprintId}/issue` and `GET /rest/agile/1.0/board/{boardId}/issue`. Query `POST /rest/api/3/search/jql` with `jql: "sprint = <sprintId>"` and explicit `fields` projection instead.

```javascript
async () => {
  const boardsRes = await codemode.request({
    method: "GET",
    path: "/rest/agile/1.0/board",
    query: { projectKeyOrId: "OPS", type: "scrum", maxResults: 10 },
  });
  const board = boardsRes?.values?.[0];
  if (!board) return { found: false, reason: "No Scrum board for OPS" };

  const sprintsRes = await codemode.request({
    method: "GET",
    path: `/rest/agile/1.0/board/${encodeURIComponent(board.id)}/sprint`,
    query: { state: "active", maxResults: 10 },
  });
  const activeSprints = sprintsRes?.values ?? [];
  if (activeSprints.length === 0) {
    return { found: true, board: { id: board.id, name: board.name }, activeSprints: [] };
  }

  const sprintIds = activeSprints.map((s) => Number(s.id)).join(", ");
  const issuesRes = await codemode.request({
    method: "POST",
    path: "/rest/api/3/search/jql",
    body: {
      jql: `project = "OPS" AND sprint in (${sprintIds}) ORDER BY priority ASC, key ASC`,
      fields: ["summary", "status", "priority", "assignee"],
      maxResults: 100,
    },
  });

  const byStatus = {};
  for (const issue of issuesRes?.issues ?? []) {
    const status = issue.fields?.status?.name ?? "Unknown";
    byStatus[status] = (byStatus[status] ?? 0) + 1;
  }

  return {
    board: { id: board.id, name: board.name },
    sprints: activeSprints.map((s) => ({ id: s.id, name: s.name, goal: s.goal ?? null })),
    totalReturned: (issuesRes?.issues ?? []).length,
    byStatus,
  };
}
```

## Moving Issues Into Sprints, Returning to Backlog, and Managing Release Versions

- **Assign issues to a sprint (`<= 50` issues per call):** `POST /rest/agile/1.0/sprint/{sprintId}/issue` with `{ issues: ["OPS-42", "OPS-43"] }`.
- **Move issues back to the backlog:** `POST /rest/agile/1.0/backlog/issue` with `{ issues: ["OPS-43"] }`.
- **Create a project release version:** `POST /rest/api/3/version` with `{ project: "OPS", name: "2027.01.1", releaseDate: "2027-01-15", released: false }`.

```javascript
async () => {
  const sprintId = "88";

  await codemode.request({
    method: "POST",
    path: `/rest/agile/1.0/sprint/${encodeURIComponent(sprintId)}/issue`,
    body: { issues: ["OPS-42", "OPS-43"] },
  });

  await codemode.request({
    method: "POST",
    path: "/rest/agile/1.0/backlog/issue",
    body: { issues: ["OPS-43"] },
  });

  const version = await codemode.request({
    method: "POST",
    path: "/rest/api/3/version",
    body: {
      project: "OPS",
      name: "2027.01.1",
      description: "January gateway stability release",
      releaseDate: "2027-01-15",
      released: false,
    },
  });

  return { activeSprintAssigned: ["OPS-42"], backlogMoved: ["OPS-43"], versionId: version.id };
}
```

## JSM Service Desks, Queues, SLAs, and Approvals

Jira Service Management endpoints live under `/rest/servicedeskapi/...` (`X-ExperimentalApi: opt-in` is added automatically by `jira-codemode-mcp`, and direct HTTP callers must include that header). JSM list endpoints paginate with `startAt`, `limit`, and `isLastPage`:

1. **Discover service desks and queues:** `GET /rest/servicedeskapi/servicedesk` -> `GET /rest/servicedeskapi/servicedesk/{serviceDeskId}/queue?includeCount=true` -> `GET /rest/servicedeskapi/servicedesk/{serviceDeskId}/queue/{queueId}/issue`.
2. **Check SLA breach & remaining time:** `GET /rest/servicedeskapi/request/{issueIdOrKey}/sla` — check both `ongoingCycle.breached` and `completedCycles[].breached`.
3. **Inspect or answer pending approvals:** `GET /rest/servicedeskapi/request/{issueIdOrKey}/approval` -> `POST /rest/servicedeskapi/request/{issueIdOrKey}/approval/{approvalId}` with `{ decision: "approve" | "decline" }`.

```javascript
async () => {
  const deskId = "4";
  const requestKey = "SD-42";

  const [queuesRes, slaRes, approvalsRes] = await Promise.all([
    codemode.request({
      method: "GET",
      path: `/rest/servicedeskapi/servicedesk/${encodeURIComponent(deskId)}/queue`,
      query: { includeCount: true, startAt: 0, limit: 25 },
    }),
    codemode.request({
      method: "GET",
      path: `/rest/servicedeskapi/request/${encodeURIComponent(requestKey)}/sla`,
      query: { startAt: 0, limit: 25 },
    }),
    codemode.request({
      method: "GET",
      path: `/rest/servicedeskapi/request/${encodeURIComponent(requestKey)}/approval`,
      query: { startAt: 0, limit: 25 },
    }),
  ]);

  const firstQueueId = queuesRes?.values?.[0]?.id;
  const queueIssues = firstQueueId
    ? await codemode.request({
        method: "GET",
        path: `/rest/servicedeskapi/servicedesk/${encodeURIComponent(deskId)}/queue/${encodeURIComponent(firstQueueId)}/issue`,
        query: { startAt: 0, limit: 10 },
      })
    : { values: [] };

  const pendingApprovalId = (approvalsRes?.values ?? []).find(
    (a) => a.finalDecision === "pending",
  )?.id;

  if (pendingApprovalId) {
    await codemode.request({
      method: "POST",
      path: `/rest/servicedeskapi/request/${encodeURIComponent(requestKey)}/approval/${encodeURIComponent(pendingApprovalId)}`,
      body: { decision: "approve" },
    });
  }

  return {
    serviceDeskCountedQueues: (queuesRes?.values ?? []).map((q) => ({
      id: q.id,
      name: q.name,
      issueCount: q.issueCount ?? 0,
    })),
    firstQueueSampleKeys: (queueIssues?.values ?? []).map((i) => i.key),
    slas: (slaRes?.values ?? []).map((s) => ({
      name: s.name,
      ongoingBreached: Boolean(s.ongoingCycle?.breached),
      remaining: s.ongoingCycle?.remainingTime?.friendly ?? null,
    })),
    approvedId: pendingApprovalId ?? null,
  };
}
```

## JSM Internal Notes vs Customer Replies and 2-Step Private Attachments

Two JSM contract traps cause `400 Bad Request` errors or accidental customer data exposure:

1. **JSM comments require plain strings, never ADF JSON:**
   - `POST /rest/servicedeskapi/request/{issueIdOrKey}/comment` expects `{ body: "<plain-string>", public: <boolean> }`.
   - Sending `{ type: "doc", version: 1, ... }` fails with `400`. Format code blocks inside `body` using standard fenced Markdown (` ```json ... ``` `).
   - **Always set `public: false` by default** for engineering diagnostics, triage notes, and stack traces; set `public: true` **only** when the user explicitly asks to send a customer-visible reply.
2. **JSM 2-step attachment upload (`attachTemporaryFile` -> `attachment` with `public: false`):**
   - Scrub `.har` captures and logs of live `Authorization` headers, cookies, and secrets before uploading.
   - Stage the file via `POST /rest/servicedeskapi/servicedesk/{serviceDeskId}/attachTemporaryFile` using VM-safe `rawBody: true` + `multipart/form-data; boundary=...` (never `new FormData()` or `new Blob()`). *(Direct HTTP callers must send both `X-ExperimentalApi: opt-in` and `X-Atlassian-Token: no-check`.)*
   - Attach the returned `temporaryAttachmentId` via `POST /rest/servicedeskapi/request/{issueIdOrKey}/attachment` with **`public: false`** and a plain-string `additionalComment.body`.

```json
{
  "public": false,
  "body": "Internal diagnostic:\n\n```json\n{\"status\": 504, \"upstream\": \"checkout-gateway\"}\n```"
}
```

```javascript
async () => {
  const deskId = "4";
  const requestKey = "SD-42";
  const boundary = "----CodemodeJsmBoundary5e4d3c2b";
  const sanitizedHar = JSON.stringify({
    log: { version: "1.2", entries: [{ response: { status: 504 }, time: 30002 }] },
  });

  // 1. Stage sanitized file as temporary attachment on Service Desk 4
  const multipartBody = [
    `--${boundary}`,
    'Content-Disposition: form-data; name="file"; filename="har-capture.json"',
    "Content-Type: application/json",
    "",
    sanitizedHar,
    `--${boundary}--`,
    "",
  ].join("\r\n");

  const staged = await codemode.request({
    method: "POST",
    path: `/rest/servicedeskapi/servicedesk/${encodeURIComponent(deskId)}/attachTemporaryFile`,
    contentType: `multipart/form-data; boundary=${boundary}`,
    rawBody: true,
    body: multipartBody,
  });

  const tempId = staged?.temporaryAttachments?.[0]?.temporaryAttachmentId;
  if (!tempId) throw new Error("attachTemporaryFile returned no temporaryAttachmentId");

  // 2. Commit attachment as INTERNAL-ONLY (public: false) + plain-string additionalComment
  const attached = await codemode.request({
    method: "POST",
    path: `/rest/servicedeskapi/request/${encodeURIComponent(requestKey)}/attachment`,
    body: {
      temporaryAttachmentIds: [tempId],
      public: false,
      additionalComment: {
        body: "Attached sanitized HAR trace (internal engineering visibility only).",
      },
    },
  });

  // 3. Post internal-only diagnostic note with plain-string Markdown fence (never ADF JSON)
  const note = await codemode.request({
    method: "POST",
    path: `/rest/servicedeskapi/request/${encodeURIComponent(requestKey)}/comment`,
    body: {
      public: false,
      body: [
        "Internal gateway timeout diagnostic:",
        "",
        "```json",
        '{"status": 504, "upstream": "checkout-gateway:8443", "elapsedMs": 30002}',
        "```",
      ].join("\n"),
    },
  });

  return {
    requestKey,
    attachmentPublic: false,
    commentId: note?.id ?? null,
    commentPublic: note?.public ?? false,
    attachmentCount: (attached?.attachments?.values ?? []).length,
  };
}
```
