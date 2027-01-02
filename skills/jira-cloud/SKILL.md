---
name: jira-cloud
description: "Use when searching, creating, editing, linking, or transitioning Jira Cloud issues, sprints, releases, or customer requests across Platform v3, Agile, and JSM. Also use for JQL queries, split createmeta custom-field discovery, transition screen checks, sprint or backlog triage, and JSM SLAs, approvals, or internal comments."
license: MIT
metadata:
  version: "0.1.0"
  author: "Keshav Jat"
  category: "atlassian"
  tags: "atlassian,jira,jira-cloud,jql,agile,jsm,codemode,mcp"
---

# Jira Cloud Workflows

Route Jira Cloud tasks by user problem across Platform v3 (`/rest/api/3/...`), Agile (`/rest/agile/1.0/...`), and JSM (`/rest/servicedeskapi/...`).

**Violating the letter of these rules violates the spirit of these rules.**

## When to Use This Skill

- Use this skill when searching, counting, creating, editing, linking, or transitioning Jira Cloud issues.
- Use this skill when resolving custom fields, `accountId` values, Agile boards, active sprints, backlogs, or release versions.
- Use this skill when triaging JSM service desks, queues, SLAs, approvals, attachments, or internal versus public customer comments.
- Do not use this skill alone for ADF v1 grammar (`atlassian-adf`) or Confluence Cloud pages (`confluence-cloud`).

## Problem Router

Match the user problem below and read the linked playbook before calling Jira endpoints.

| User Problem | Required API Sequence | Playbook |
| --- | --- | --- |
| Search, paginate, count, or batch-triage issues with JQL | Call `POST /rest/api/3/search/jql` with projected `fields` and `nextPageToken`, and fan out `/transitions` with bounded concurrency | [search-and-triage.md](./references/search-and-triage.md) |
| Check JQL syntax or evaluate Jira Expressions safely in read-only mode | Call `POST /rest/api/3/jql/parse` or `POST /rest/api/3/expression/evaluate` | [search-and-triage.md](./references/search-and-triage.md) |
| Create an issue with unknown required custom fields, Epic parent, or `@mention` | Fetch split `createmeta` (`/issuetypes`, then `/issuetypes/{id}`), resolve `accountId` via `/user/search`, and set `parent: { key }` | [issue-lifecycle-fields-and-transitions.md](./references/issue-lifecycle-fields-and-transitions.md) |
| Edit labels or rich text safely, transition status, link issues, or upload files | Combine atomic `update` verbs with `GET`-first ADF merges, check `expand=transitions.fields`, and wire `inwardIssue` -> `outwardIssue` | [issue-lifecycle-fields-and-transitions.md](./references/issue-lifecycle-fields-and-transitions.md) |
| Run Agile sprint dashboards, move issues across sprints or backlogs, or cut releases | Resolve board and active sprint via `/rest/agile/1.0/board`, query issues via `/rest/api/3/search/jql`, or call `/sprint/{id}/issue` | [agile-and-jsm-workflows.md](./references/agile-and-jsm-workflows.md) |
| Triage JSM queues, SLAs, approvals, temporary attachments, or internal notes | Use `/rest/servicedeskapi/...` with plain-string `body` and `public: false` by default for internal notes and attachments | [agile-and-jsm-workflows.md](./references/agile-and-jsm-workflows.md) |

## Surface Boundaries and Retired Endpoints

| Surface | Active Endpoint Contract | Retired or Deprecated Trap |
| --- | --- | --- |
| JQL issue search | `POST /rest/api/3/search/jql` (`fields`, `maxResults`, `nextPageToken`) | Jira retired `GET` and `POST /rest/api/3/search` (`CHANGE-2046`, `410 Gone`). |
| Jira Expressions | `POST /rest/api/3/expression/evaluate` | Jira retired `POST /rest/api/3/expression/eval` (`CHANGE-2046`, `410 Gone`). |
| Create-screen metadata | `GET /rest/api/3/issue/createmeta/{projectIdOrKey}/issuetypes` and `.../{issueTypeId}` | Jira retired monolithic `GET /rest/api/3/issue/createmeta` (`CHANGE-1304`). |
| Active sprint issue reads | `POST /rest/api/3/search/jql` with `jql: "sprint = <id>"` | Atlassian deprecated `GET /rest/agile/1.0/sprint/{sprintId}/issue`. |
| JSM request comments | `POST /rest/servicedeskapi/request/{issueIdOrKey}/comment` (`body: "<string>"`, `public: false \| true`) | Passing an ADF JSON object to JSM `comment.body` fails with `400`. |

## Non-Negotiable Lifecycle and Sandbox Invariants

1. Always pass an explicit `fields` array to `POST /rest/api/3/search/jql` to avoid custom-field bloat.
2. Paginate `POST /rest/api/3/search/jql` with `nextPageToken`, never `startAt`.
3. Discover create fields with split `createmeta` endpoints and report ambiguous required business fields instead of guessing values.
4. Send ADF v1 `doc` objects for `com.atlassian.jira.plugin.system.customfieldtypes:textarea` fields, even though `schema.type` says `"string"`.
5. Set `fields.parent` to `{ key: "PROJ-10" }` for Epic parents and subtasks instead of legacy `Epic Link` fields.
6. Fetch `GET /rest/api/3/issue/{key}/transitions?expand=transitions.fields` before calling `POST /rest/api/3/issue/{key}/transitions`.
7. On `POST /rest/api/3/issueLink`, put the actor in `inwardIssue` and target in `outwardIssue` (`inwardIssue` —[`type.outward`]→ `outwardIssue`).
8. Default JSM request comments and JSM attachments to `public: false` unless the user explicitly asks for customer visibility.
9. Never call `new URL()`, `new FormData()`, `new Blob()`, `Buffer`, or `process` inside Code Mode VM scripts.
10. Upload multipart files in Code Mode with `rawBody: true` and `contentType: "multipart/form-data; boundary=..."`, keeping outputs under `22000` characters.

## Cross-Skill Escalation and Handoff

- **Authoring, validating, or exporting Platform v3 ADF v1 `description`, `environment`, `comment`, `worklog`, or `:textarea` payloads:** Load `atlassian-adf` (`REQUIRED SUB-SKILL: Use atlassian-adf`).
- **Confluence Cloud pages, drafts, spaces, CQL search, or macros:** Route to `confluence-cloud` (`REQUIRED SUB-SKILL: Use confluence-cloud`).

## Red Flags — Stop and Fix Your Approach

- Calling retired `GET`/`POST /rest/api/3/search`, `/rest/api/3/expression/eval`, or monolithic `/rest/api/3/issue/createmeta`.
- Omitting `fields` on `POST /rest/api/3/search/jql` or reading `worklog.worklogs.length` (capped at `20`) instead of `worklog.total`.
- Inventing dummy numbers or picking arbitrary `allowedValues[0]` for unknown required business custom fields without user input.
- Transitioning an issue by status name or skipping `expand=transitions.fields` when `"Done"` screens require `resolution`.
- Putting `A` in `outwardIssue` and `B` in `inwardIssue` for `"A blocks B"` (which links `"B blocks A"` instead).
- Sending ADF JSON objects to `/rest/servicedeskapi/request/{key}/comment` or defaulting JSM diagnostic notes to `public: true`.
- Instantiating `new FormData()`, `new Blob()`, or `new URL()`, or passing `headers` to `codemode.request(...)`.

## Common Rationalizations

| Excuse | Reality |
| --- | --- |
| "Skip `createmeta` and `transitions.fields` to save a round-trip during an incident." | Blind `POST /issue` and `POST /transitions` calls hit `400` screen errors. Batch discovery calls with `Promise.all` instead. |
| "Synthesize `1` or `allowedValues[0]` for any unknown required custom field." | Fabricated business metadata corrupts production reporting and routing. Surface missing required field schemas to the caller. |
| "`A blocks B` obviously means `outwardIssue: A` and `inwardIssue: B`." | Jira links `inwardIssue` —[`type.outward`: `"blocks"`]→ `outwardIssue`. For `A blocks B`, set `inwardIssue: A` and `outwardIssue: B`. |
| "Format JSM `/rest/servicedeskapi/request/{key}/comment` with ADF so code blocks render." | JSM request comments reject ADF objects with `400`. Send a plain-string Markdown fence with `public: false`. |
| "`new FormData()` with `new Blob()` works in every Node 22 environment." | Code Mode runs inside `vm.createContext({})` without `FormData` or `Blob`. Send `rawBody: true` with an explicit multipart boundary string. |
