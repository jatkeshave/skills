import {
  extractPlainText,
  formatDateTimestamp,
  getNumberAttr,
  getStringAttr,
  isAdfNode,
  isPlainObject,
  sanitizeImageUrl,
  sanitizeUrl,
} from "../types.mjs";

const HEX_COLOR_RE = /^#[0-9a-fA-F]{6}$/;

export function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function applyHtmlMarks(text, marks) {
  let out = escapeHtml(text);
  if (!Array.isArray(marks) || marks.length === 0) {
    return out;
  }
  for (const mark of marks) {
    if (!isPlainObject(mark)) {
      continue;
    }
    switch (mark.type) {
      case "code":
        out = `<code>${out}</code>`;
        break;
      case "strong":
        out = `<strong>${out}</strong>`;
        break;
      case "em":
        out = `<em>${out}</em>`;
        break;
      case "strike":
        out = `<s>${out}</s>`;
        break;
      case "underline":
        out = `<u>${out}</u>`;
        break;
      case "subsup": {
        const tag =
          isPlainObject(mark.attrs) && mark.attrs.type === "sub" ? "sub" : "sup";
        out = `<${tag}>${out}</${tag}>`;
        break;
      }
      case "textColor": {
        const color = isPlainObject(mark.attrs) ? mark.attrs.color : undefined;
        if (typeof color === "string" && HEX_COLOR_RE.test(color)) {
          out = `<span style="color: ${color}">${out}</span>`;
        }
        break;
      }
      case "backgroundColor": {
        const color = isPlainObject(mark.attrs) ? mark.attrs.color : undefined;
        if (typeof color === "string" && HEX_COLOR_RE.test(color)) {
          out = `<span style="background-color: ${color}">${out}</span>`;
        }
        break;
      }
      case "link": {
        const href = isPlainObject(mark.attrs) ? sanitizeUrl(mark.attrs.href) : undefined;
        if (href) {
          const titleAttr =
            isPlainObject(mark.attrs) && typeof mark.attrs.title === "string"
              ? ` title="${escapeHtml(mark.attrs.title)}"`
              : "";
          out = `<a href="${escapeHtml(href)}"${titleAttr}>${out}</a>`;
        }
        break;
      }
      default:
        break;
    }
  }
  return out;
}

function renderInlineNode(node) {
  switch (node.type) {
    case "text":
      return applyHtmlMarks(node.text ?? "", node.marks);
    case "hardBreak":
      return "<br>";
    case "mention": {
      const id = escapeHtml(getStringAttr(node, "id") ?? "");
      const label = escapeHtml(
        getStringAttr(node, "text") ?? (id ? `@${id}` : "@mention")
      );
      return `<span class="adf-mention" data-id="${id}">${label}</span>`;
    }
    case "date": {
      const formatted = escapeHtml(
        formatDateTimestamp(getStringAttr(node, "timestamp"))
      );
      return `<time datetime="${formatted}">${formatted}</time>`;
    }
    case "status":
      return `<span class="adf-status" data-color="${escapeHtml(
        getStringAttr(node, "color") ?? "neutral"
      )}">${escapeHtml(getStringAttr(node, "text") ?? "")}</span>`;
    case "emoji":
      return `<span class="adf-emoji">${escapeHtml(
        getStringAttr(node, "text") ?? getStringAttr(node, "shortName") ?? ""
      )}</span>`;
    case "inlineCard": {
      const url = sanitizeUrl(getStringAttr(node, "url"));
      if (url) {
        const escaped = escapeHtml(url);
        return `<a class="adf-inline-card" href="${escaped}">${escaped}</a>`;
      }
      return '<span class="adf-inline-card">[card]</span>';
    }
    case "placeholder":
      return `<span class="adf-placeholder">${escapeHtml(
        getStringAttr(node, "text") ?? ""
      )}</span>`;
    case "inlineExtension":
      return `<span class="adf-extension">${escapeHtml(
        getStringAttr(node, "text") ??
          getStringAttr(node, "extensionKey") ??
          "extension"
      )}</span>`;
    case "mediaInline":
      return `<span class="adf-media-inline">${escapeHtml(
        getStringAttr(node, "alt") ?? getStringAttr(node, "id") ?? "file"
      )}</span>`;
    default:
      return Array.isArray(node.content) ? renderInlines(node.content) : "";
  }
}

function renderInlines(nodes) {
  if (!Array.isArray(nodes)) {
    return "";
  }
  return nodes.map((child) => (isAdfNode(child) ? renderInlineNode(child) : "")).join("");
}

function renderList(node, tag) {
  const items = Array.isArray(node.content) ? node.content : [];
  const order = getNumberAttr(node, "order");
  const startAttr =
    tag === "ol" && order !== undefined && order !== 1
      ? ` start="${Math.max(0, Math.trunc(order))}"`
      : "";
  const body = items
    .filter(isAdfNode)
    .map((item) => `<li>${renderBlocks(item.content)}</li>`)
    .join("");
  return `<${tag}${startAttr}>${body}</${tag}>`;
}

function renderTaskList(node) {
  const items = Array.isArray(node.content) ? node.content.filter(isAdfNode) : [];
  const rendered = items
    .map((item) => {
      if (item.type === "taskList") {
        return `<li>${renderTaskList(item)}</li>`;
      }
      const state = getStringAttr(item, "state") ?? "TODO";
      const checked = state === "DONE" ? " checked" : "";
      const body =
        item.type === "blockTaskItem"
          ? renderBlocks(item.content)
          : renderInlines(item.content);
      return `<li data-state="${escapeHtml(
        state
      )}"><input type="checkbox" disabled${checked}> ${body}</li>`;
    })
    .join("");
  return `<ul class="adf-task-list">${rendered}</ul>`;
}

function renderTableCell(cell) {
  const tag = cell.type === "tableHeader" ? "th" : "td";
  const attrs = [];
  const colspan = getNumberAttr(cell, "colspan");
  const rowspan = getNumberAttr(cell, "rowspan");
  if (colspan && colspan > 1) {
    attrs.push(`colspan="${Math.trunc(colspan)}"`);
  }
  if (rowspan && rowspan > 1) {
    attrs.push(`rowspan="${Math.trunc(rowspan)}"`);
  }
  const attrSuffix = attrs.length > 0 ? ` ${attrs.join(" ")}` : "";
  return `<${tag}${attrSuffix}>${renderBlocks(cell.content)}</${tag}>`;
}

function renderTable(node) {
  const rows = Array.isArray(node.content) ? node.content.filter(isAdfNode) : [];
  const headRows = [];
  const bodyRows = [];

  for (const row of rows) {
    const cells = Array.isArray(row.content) ? row.content.filter(isAdfNode) : [];
    const tr = `<tr>${cells.map(renderTableCell).join("")}</tr>`;
    if (
      headRows.length === 0 &&
      bodyRows.length === 0 &&
      cells.some((cell) => cell.type === "tableHeader")
    ) {
      headRows.push(tr);
    } else {
      bodyRows.push(tr);
    }
  }

  const thead = headRows.length > 0 ? `<thead>${headRows.join("")}</thead>` : "";
  const tbody = bodyRows.length > 0 ? `<tbody>${bodyRows.join("")}</tbody>` : "";
  return `<table>${thead}${tbody}</table>`;
}

function renderMedia(node) {
  const url = sanitizeImageUrl(getStringAttr(node, "url"));
  const alt = escapeHtml(
    getStringAttr(node, "alt") ?? getStringAttr(node, "id") ?? "media"
  );
  return url
    ? `<img src="${escapeHtml(url)}" alt="${alt}">`
    : `<span class="adf-media">[media: ${alt}]</span>`;
}

function renderBlockNode(node) {
  switch (node.type) {
    case "paragraph":
      return `<p>${renderInlines(node.content)}</p>`;
    case "heading": {
      const level = Math.min(6, Math.max(1, Math.trunc(getNumberAttr(node, "level") ?? 1)));
      return `<h${level}>${renderInlines(node.content)}</h${level}>`;
    }
    case "blockquote":
      return `<blockquote>${renderBlocks(node.content)}</blockquote>`;
    case "codeBlock": {
      const lang = (getStringAttr(node, "language") ?? "").replace(
        /[^A-Za-z0-9_+.-]/g,
        ""
      );
      const classAttr = lang ? ` class="language-${escapeHtml(lang)}"` : "";
      return `<pre><code${classAttr}>${escapeHtml(extractPlainText(node))}</code></pre>`;
    }
    case "bulletList":
      return renderList(node, "ul");
    case "orderedList":
      return renderList(node, "ol");
    case "taskList":
      return renderTaskList(node);
    case "decisionList":
      return `<ul class="adf-decision-list">${(node.content ?? [])
        .filter(isAdfNode)
        .map((item) => `<li>${renderInlines(item.content)}</li>`)
        .join("")}</ul>`;
    case "panel":
      return `<div class="adf-panel" data-panel-type="${escapeHtml(
        getStringAttr(node, "panelType") ?? "info"
      )}">${renderBlocks(node.content)}</div>`;
    case "rule":
      return "<hr>";
    case "table":
      return renderTable(node);
    case "expand":
    case "nestedExpand":
      return `<details><summary>${escapeHtml(
        getStringAttr(node, "title") ?? "Details"
      )}</summary>${renderBlocks(node.content)}</details>`;
    case "mediaSingle":
    case "mediaGroup":
      return `<figure class="adf-media-group">${renderBlocks(node.content)}</figure>`;
    case "media":
      return renderMedia(node);
    case "caption":
      return `<figcaption>${renderInlines(node.content)}</figcaption>`;
    case "blockCard":
    case "embedCard": {
      const url = sanitizeUrl(getStringAttr(node, "url"));
      if (url) {
        const escaped = escapeHtml(url);
        return `<div class="adf-card"><a href="${escaped}">${escaped}</a></div>`;
      }
      return '<div class="adf-card">[card]</div>';
    }
    case "layoutSection":
      return `<div class="adf-layout-section">${renderBlocks(node.content)}</div>`;
    case "layoutColumn":
      return `<div class="adf-layout-column">${renderBlocks(node.content)}</div>`;
    case "extensionFrame":
      return `<div class="adf-extension-frame">${renderBlocks(node.content)}</div>`;
    case "bodiedExtension":
    case "multiBodiedExtension":
    case "bodiedSyncBlock":
      return `<div class="adf-extension">${renderBlocks(node.content)}</div>`;
    case "extension":
    case "syncBlock":
      return `<div class="adf-extension">${escapeHtml(
        getStringAttr(node, "text") ??
          getStringAttr(node, "extensionKey") ??
          node.type
      )}</div>`;
    default:
      return Array.isArray(node.content)
        ? renderBlocks(node.content)
        : renderInlineNode(node);
  }
}

function renderBlocks(nodes) {
  if (!Array.isArray(nodes)) {
    return "";
  }
  return nodes.filter(isAdfNode).map(renderBlockNode).join("");
}

export function adfToHtml(doc) {
  return renderBlocks(doc.content);
}
