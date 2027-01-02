# Issue Creation, Custom Fields, Non-Destructive Edits, Transitions, Links, and Uploads

## Contents

- [Split `createmeta` Discovery, Custom Field Shapes, Epic `parent`, and `@mention` Lookup](#split-createmeta-discovery-custom-field-shapes-epic-parent-and-mention-lookup)
- [Non-Destructive Edits (`update` vs `fields`) and ADF Read-Modify-Write](#non-destructive-edits-update-vs-fields-and-adf-read-modify-write)
- [Screen-Gated Workflow Transitions (`expand=transitions.fields`)](#screen-gated-workflow-transitions-expandtransitionsfields)
- [Directed Issue Links (`inwardIssue` Blocks `outwardIssue`), Watchers, and Worklogs](#directed-issue-links-inwardissue-blocks-outwardissue-watchers-and-worklogs)
- [VM-Safe Multipart Attachment Uploads and Bulk Field Edits](#vm-safe-multipart-attachment-uploads-and-bulk-field-edits)

## Split `createmeta` Discovery, Custom Field Shapes, Epic `parent`, and `@mention` Lookup

Jira Cloud retired monolithic `GET /rest/api/3/issue/createmeta` (`CHANGE-1304`). Discover required fields, user IDs, and custom field schemas before calling `POST /rest/api/3/issue`:

1. **Resolve `issueTypeId`:** `GET /rest/api/3/issue/createmeta/{projectIdOrKey}/issuetypes`.
2. **Fetch paginated create-screen fields:** `GET /rest/api/3/issue/createmeta/{projectIdOrKey}/issuetypes/{issueTypeId}` (`maxResults: 200`, paginate `startAt` if `total > fetched`).
   - **Never fabricate missing business values:** If a required custom field (`required: true && !hasDefaultValue`) lacks a caller-provided value, return the missing `fieldId`, `name`, `schema`, and `allowedValues` so the user can supply an accurate value instead of polluting Jira with `1` or random `allowedValues[0]`.
   - **Multi-line `:textarea` custom field trap:** Fields with `schema.custom === "com.atlassian.jira.plugin.system.customfieldtypes:textarea"` report `schema.type: "string"`, **yet REST v3 requires an ADF v1 `doc` object** (`REQUIRED SUB-SKILL: Use atlassian-adf`), whereas `:textfield` and `:url` take plain strings.
   - **Field label to `customfield_*` ID lookup:** When the user names a custom field (`"Story Points"`, `"Root Cause"`), inspect `createmeta` fields first or call `GET /rest/api/3/field` and match `field.name`.
3. **Wire Epic or Subtask parent:** Set `fields.parent = { key: "OPS-10" }`. Do not send deprecated `Epic Link` custom fields unless an older project screen explicitly marks `com.pyxis.greenhopper.jira:gh-epic-link` `required: true` with no `parent` field.
4. **Resolve `@mention` `accountId`:** Call `GET /rest/api/3/user/search?query=<email-or-name>` and fall back to a plain `text` node if privacy settings hide the user.

```javascript
async () => {
  const projectKey = "OPS";
  const targetTypeName = "Bug";
  const suppliedCustomValues = {}; // Caller-supplied map of fieldId/name -> value

  const [typesRes, usersRes, allFields] = await Promise.all([
    codemode.request({
      method: "GET",
      path: `/rest/api/3/issue/createmeta/${encodeURIComponent(projectKey)}/issuetypes`,
      query: { startAt: 0, maxResults: 50 },
    }),
    codemode.request({
      method: "GET",
      path: "/rest/api/3/user/search",
      query: { query: "priya@acme.com", maxResults: 5 },
    }),
    codemode.request({
      method: "GET",
      path: "/rest/api/3/field",
    }),
  ]);

  const issueTypes = typesRes?.issueTypes ?? typesRes?.values ?? [];
  const bugType = issueTypes.find(
    (it) => !it.subtask && it.name?.toLowerCase() === targetTypeName.toLowerCase(),
  );
  if (!bugType) throw new Error(`Issue type "${targetTypeName}" not found in ${projectKey}`);

  const metaPage = await codemode.request({
    method: "GET",
    path: `/rest/api/3/issue/createmeta/${encodeURIComponent(projectKey)}/issuetypes/${encodeURIComponent(bugType.id)}`,
    query: { startAt: 0, maxResults: 200 },
  });
  const screenFields = metaPage?.fields ?? metaPage?.values ?? [];

  const priya = Array.isArray(usersRes) ? usersRes.find((u) => u?.accountId) : null;
  const mentionNode = priya
    ? {
        type: "mention",
        attrs: { id: priya.accountId, text: `@${priya.displayName || "priya"}` },
      }
    : { type: "text", text: "priya@acme.com" };

  const fields = {
    project: { key: projectKey },
    issuetype: { id: String(bugType.id) },
    parent: { key: "OPS-10" },
    summary: "Checkout 504 gateway timeout spike",
    description: {
      version: 1,
      type: "doc",
      content: [
        {
          type: "paragraph",
          content: [
            { type: "text", text: "Paging " },
            mentionNode,
            { type: "text", text: " for checkout gateway triage." },
          ],
        },
      ],
    },
  };

  // Check for unsatisfied required custom fields instead of inventing dummy data
  const missingRequired = [];
  for (const fm of screenFields) {
    const key = fm.fieldId || fm.key;
    if (!key || key in fields || !fm.required || fm.hasDefaultValue) continue;
    const provided = suppliedCustomValues[key] ?? suppliedCustomValues[fm.name];
    if (provided !== undefined) {
      const isTextarea =
        fm.schema?.custom === "com.atlassian.jira.plugin.system.customfieldtypes:textarea";
      fields[key] =
        isTextarea && typeof provided === "string"
          ? {
              version: 1,
              type: "doc",
              content: [{ type: "paragraph", content: [{ type: "text", text: provided }] }],
            }
          : provided;
    } else {
      missingRequired.push({
        fieldId: key,
        name: fm.name,
        schema: fm.schema,
        allowedValues: (fm.allowedValues ?? []).slice(0, 15).map((v) => ({
          id: v.id ?? null,
          label: v.value ?? v.name ?? null,
        })),
      });
    }
  }

  if (missingRequired.length > 0) {
    return {
      created: false,
      reason: "Required create-screen fields need caller values",
      customFieldCountOnSite: Array.isArray(allFields) ? allFields.length : 0,
      missingRequired,
    };
  }

  const created = await codemode.request({
    method: "POST",
    path: "/rest/api/3/issue",
    body: { fields },
  });
  return { created: true, key: created.key, id: created.id };
}
```

## Non-Destructive Edits (`update` vs `fields`) and ADF Read-Modify-Write

- **Multi-value array fields (`labels`, `components`, `fixVersions`):** Use `update: { labels: [{ add: "sprint-risk" }] }` (or `remove`) on `PUT /rest/api/3/issue/{issueIdOrKey}` so concurrent edits are not wiped.
- **Rich-text ADF fields (`description`, `environment`, `:textarea`):** `PUT` replaces the entire ADF document. Always `GET /rest/api/3/issue/{key}?fields=description` first, append or edit `content` blocks (`REQUIRED SUB-SKILL: Use atlassian-adf`), and send `fields.description`. You can combine `update` and `fields` in one `PUT` call provided no field appears in both objects.

## Screen-Gated Workflow Transitions (`expand=transitions.fields`)

Never guess a transition ID or send a status name to `POST /rest/api/3/issue/{issueIdOrKey}/transitions`:

1. Fetch `GET /rest/api/3/issue/{issueIdOrKey}/transitions` with `query: { expand: "transitions.fields" }`.
2. Match the transition by `t.name` or destination `t.to.name`.
3. Inspect `t.fields`: close/resolve transitions frequently require `resolution` (e.g. `{ name: "Done" }` or `{ name: "Duplicate" }` from `allowedValues`) or a transition comment (`update.comment: [{ add: { body: adfDoc } }]`).

```javascript
async () => {
  const issueKey = "OPS-88";
  const targetStatus = "Done";

  const transRes = await codemode.request({
    method: "GET",
    path: `/rest/api/3/issue/${encodeURIComponent(issueKey)}/transitions`,
    query: { expand: "transitions.fields" },
  });

  const transitions = transRes?.transitions ?? [];
  const match =
    transitions.find((t) => t.to?.name?.toLowerCase() === targetStatus.toLowerCase()) ??
    transitions.find((t) => t.name?.toLowerCase() === targetStatus.toLowerCase());

  if (!match) {
    return {
      transitioned: false,
      available: transitions.map((t) => ({ id: t.id, name: t.name, to: t.to?.name })),
    };
  }

  const transitionFields = {};
  const screenFields = match.fields || {};
  if (screenFields.resolution?.allowedValues?.length) {
    const chosen =
      screenFields.resolution.allowedValues.find((v) => /^done$/i.test(v.name ?? "")) ??
      screenFields.resolution.allowedValues[0];
    transitionFields.resolution = chosen.id ? { id: String(chosen.id) } : { name: chosen.name };
  }

  const unsatisfied = Object.entries(screenFields)
    .filter(([k, meta]) => !(k in transitionFields) && meta.required && !meta.hasDefaultValue)
    .map(([k, meta]) => ({ fieldId: k, name: meta.name, schema: meta.schema }));

  if (unsatisfied.length > 0) {
    return { transitioned: false, transitionId: match.id, missingScreenFields: unsatisfied };
  }

  await codemode.request({
    method: "POST",
    path: `/rest/api/3/issue/${encodeURIComponent(issueKey)}/transitions`,
    body: {
      transition: { id: String(match.id) },
      ...(Object.keys(transitionFields).length > 0 ? { fields: transitionFields } : {}),
    },
  });

  return { transitioned: true, issueKey, transitionId: match.id, fieldsSent: transitionFields };
}
```

## Directed Issue Links (`inwardIssue` Blocks `outwardIssue`), Watchers, and Worklogs

`POST /rest/api/3/issueLink` has a counter-intuitive direction contract (`JRACLOUD-29368`):

- Jira creates the directed relationship **`inwardIssue` —[`type.outward`]→ `outwardIssue`** (and **`outwardIssue` —[`type.inward`]→ `inwardIssue`**).
- For link type `"Blocks"` (`outward: "blocks"`, `inward: "is blocked by"`), to record **`OPS-42` blocks `OPS-19`**:
  - **`inwardIssue` = `{ key: "OPS-42" }`** (the blocker)
  - **`outwardIssue` = `{ key: "OPS-19" }`** (the blocked issue)
- Always inspect `GET /rest/api/3/issueLinkType` when unsure of a tenant's link type names (`"Blocks"`, `"Relates"`, `"Duplicate"`).

```json
{
  "type": { "name": "Blocks" },
  "inwardIssue": { "key": "OPS-42" },
  "outwardIssue": { "key": "OPS-19" }
}
```

```javascript
async () => {
  const issueKey = "OPS-42";
  const blockedKey = "OPS-19";

  const [linkTypes, existingIssue] = await Promise.all([
    codemode.request({ method: "GET", path: "/rest/api/3/issueLinkType" }),
    codemode.request({
      method: "GET",
      path: `/rest/api/3/issue/${encodeURIComponent(issueKey)}`,
      query: { fields: "description" },
    }),
  ]);

  const blocksType =
    (linkTypes?.issueLinkTypes ?? []).find((t) => t.name === "Blocks") ?? { name: "Blocks" };

  const priorContent =
    existingIssue?.fields?.description?.type === "doc" &&
    Array.isArray(existingIssue.fields.description.content)
      ? existingIssue.fields.description.content
      : [];

  const mergedDescription = {
    version: 1,
    type: "doc",
    content: [
      ...priorContent,
      {
        type: "heading",
        attrs: { level: 2 },
        content: [{ type: "text", text: "Root Cause" }],
      },
      {
        type: "paragraph",
        content: [{ type: "text", text: "Connection pool exhausted on EU checkout nodes." }],
      },
    ],
  };

  await Promise.all([
    // Non-destructive label add + merged ADF description in one PUT
    codemode.request({
      method: "PUT",
      path: `/rest/api/3/issue/${encodeURIComponent(issueKey)}`,
      body: {
        update: { labels: [{ add: "sprint-risk" }] },
        fields: { description: mergedDescription },
      },
    }),
    // OPS-42 blocks OPS-19 -> inwardIssue = OPS-42, outwardIssue = OPS-19
    codemode.request({
      method: "POST",
      path: "/rest/api/3/issueLink",
      body: {
        type: { name: blocksType.name },
        inwardIssue: { key: issueKey },
        outwardIssue: { key: blockedKey },
      },
    }),
    // Add watcher (body is a raw JSON string containing the accountId)
    codemode.request({
      method: "POST",
      path: `/rest/api/3/issue/${encodeURIComponent(issueKey)}/watchers`,
      body: "557058:808048b4-28e7-49a4-8b43-188abb47c98a",
    }),
    // Log 30m worklog with ADF v1 comment
    codemode.request({
      method: "POST",
      path: `/rest/api/3/issue/${encodeURIComponent(issueKey)}/worklog`,
      body: {
        timeSpentSeconds: 1800,
        comment: {
          version: 1,
          type: "doc",
          content: [
            {
              type: "paragraph",
              content: [{ type: "text", text: "Captured thread dump and rolled back pool cap." }],
            },
          ],
        },
      },
    }),
  ]);

  return { updated: issueKey, linked: `${issueKey} blocks ${blockedKey}` };
}
```

## VM-Safe Multipart Attachment Uploads and Bulk Field Edits

- **Platform v3 issue attachments (`POST /rest/api/3/issue/{issueIdOrKey}/attachments`):** Inside Code Mode's VM compartment, `FormData` and `Blob` are undefined and `codemode.request` takes `{ method, path, query, body, contentType, rawBody }` (no `headers` option). Send `rawBody: true` with `contentType: "multipart/form-data; boundary=" + boundary` and field name `"file"`. *(Direct HTTP callers outside Code Mode must also send header `X-Atlassian-Token: no-check`.)*
- **Bulk issue edits & moves:** Use `POST /rest/api/3/bulk/issues/fields` (or `POST /rest/api/3/bulk/issues/move`), wrapping rich-text ADF values per `atlassian-adf`'s `jira-patterns.md`.

```javascript
async () => {
  const issueKey = "OPS-42";
  const boundary = "----CodemodeJiraBoundary7a6b5c4d";
  const logJson = JSON.stringify({ upstream: "checkout-eu", status: 504 }, null, 2);

  const multipartBody = [
    `--${boundary}`,
    'Content-Disposition: form-data; name="file"; filename="diagnostic.json"',
    "Content-Type: application/json",
    "",
    logJson,
    `--${boundary}--`,
    "",
  ].join("\r\n");

  const uploaded = await codemode.request({
    method: "POST",
    path: `/rest/api/3/issue/${encodeURIComponent(issueKey)}/attachments`,
    contentType: `multipart/form-data; boundary=${boundary}`,
    rawBody: true,
    body: multipartBody,
  });

  const bulkTask = await codemode.request({
    method: "POST",
    path: "/rest/api/3/bulk/issues/fields",
    body: {
      selectedActions: ["labels"],
      selectedIssueIdsOrKeys: ["OPS-42", "OPS-19"],
      editedFieldsInput: {
        multiselectComponents: {
          labels: {
            bulkEditMultiSelectFieldOption: "ADD",
            values: ["incident-2027-01-02"],
          },
        },
      },
    },
  });

  return {
    attachmentId: uploaded?.[0]?.id ?? null,
    bulkTaskId: bulkTask?.taskId ?? null,
  };
}
```
