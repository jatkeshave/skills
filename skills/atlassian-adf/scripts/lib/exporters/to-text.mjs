import {
  extractPlainText,
  formatDateTimestamp,
  getNumberAttr,
  getStringAttr,
  isAdfNode,
  sanitizeUrl,
} from "../types.mjs";

function renderInlineNode(node) {
  switch (node.type) {
    case "text":
      return node.text ?? "";
    case "hardBreak":
      return "\n";
    case "mention": {
      const text = getStringAttr(node, "text");
      if (text) {
        return text;
      }
      const id = getStringAttr(node, "id");
      return id ? `@${id}` : "@mention";
    }
    case "date":
      return formatDateTimestamp(getStringAttr(node, "timestamp"));
    case "status":
      return `[${getStringAttr(node, "text") ?? ""}]`;
    case "emoji":
      return getStringAttr(node, "text") ?? getStringAttr(node, "shortName") ?? "";
    case "inlineCard": {
      const url = getStringAttr(node, "url");
      return sanitizeUrl(url) ?? url ?? "[card]";
    }
    case "placeholder":
      return getStringAttr(node, "text") ?? "";
    case "inlineExtension":
      return (
        getStringAttr(node, "text") ??
        `[${getStringAttr(node, "extensionKey") ?? "extension"}]`
      );
    case "mediaInline":
      return `[media: ${
        getStringAttr(node, "alt") ?? getStringAttr(node, "id") ?? "file"
      }]`;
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

function prefixLines(text, prefix) {
  return text
    .split("\n")
    .map((line) => (line.length > 0 ? `${prefix}${line}` : prefix.trimEnd()))
    .join("\n");
}

function renderListItems(items, depth, startOrder) {
  if (!Array.isArray(items)) {
    return "";
  }
  const indent = "  ".repeat(depth);
  const lines = [];
  for (let idx = 0; idx < items.length; idx += 1) {
    const item = items[idx];
    if (!isAdfNode(item)) {
      continue;
    }
    const marker = startOrder === undefined ? "-" : `${startOrder + idx}.`;
    const children = Array.isArray(item.content) ? item.content : [];
    const first = children[0];
    const firstText =
      first && isAdfNode(first)
        ? renderBlockNode(first, depth + 1).replace(/\n/g, " ")
        : "";
    lines.push(`${indent}${marker} ${firstText}`.trimEnd());
    for (let cIdx = 1; cIdx < children.length; cIdx += 1) {
      const child = children[cIdx];
      if (!isAdfNode(child)) {
        continue;
      }
      const rendered = renderBlockNode(child, depth + 1);
      if (rendered.length > 0) {
        lines.push(rendered);
      }
    }
  }
  return lines.join("\n");
}

function renderTaskList(node, depth) {
  const items = Array.isArray(node.content) ? node.content : [];
  const indent = "  ".repeat(depth);
  const lines = [];
  for (const item of items) {
    if (!isAdfNode(item)) {
      continue;
    }
    if (item.type === "taskList") {
      lines.push(renderTaskList(item, depth + 1));
      continue;
    }
    const box = getStringAttr(item, "state") === "DONE" ? "[x]" : "[ ]";
    const body =
      item.type === "blockTaskItem"
        ? renderBlocks(item.content, depth + 1)
        : renderInlines(item.content);
    lines.push(`${indent}${box} ${body}`.trimEnd());
  }
  return lines.join("\n");
}

function renderTable(node) {
  const rows = Array.isArray(node.content) ? node.content : [];
  const lines = [];
  for (const row of rows) {
    if (!isAdfNode(row) || !Array.isArray(row.content)) {
      continue;
    }
    const cells = row.content.map((cell) =>
      isAdfNode(cell) ? renderBlocks(cell.content, 0).replace(/\n+/g, " ") : ""
    );
    lines.push(cells.join(" | "));
  }
  return lines.join("\n");
}

function renderMedia(node) {
  return `[media: ${
    getStringAttr(node, "alt") ??
    getStringAttr(node, "url") ??
    getStringAttr(node, "id") ??
    "file"
  }]`;
}

function renderBlockNode(node, depth) {
  switch (node.type) {
    case "paragraph":
    case "heading":
    case "caption":
      return renderInlines(node.content);
    case "blockquote":
      return prefixLines(renderBlocks(node.content, depth), "> ");
    case "codeBlock":
      return extractPlainText(node);
    case "bulletList":
      return renderListItems(node.content, depth);
    case "orderedList":
      return renderListItems(node.content, depth, getNumberAttr(node, "order") ?? 1);
    case "taskList":
      return renderTaskList(node, depth);
    case "decisionList":
      return (node.content ?? [])
        .filter(isAdfNode)
        .map((item) => `[DECISION] ${renderInlines(item.content)}`)
        .join("\n");
    case "panel": {
      const panelType = (getStringAttr(node, "panelType") ?? "info").toUpperCase();
      const body = renderBlocks(node.content, depth);
      return body.length > 0 ? `[${panelType}]\n${body}` : `[${panelType}]`;
    }
    case "rule":
      return "---";
    case "table":
      return renderTable(node);
    case "expand":
    case "nestedExpand": {
      const title = getStringAttr(node, "title");
      const body = renderBlocks(node.content, depth);
      return title ? `[${title}]\n${body}` : body;
    }
    case "mediaSingle":
    case "mediaGroup":
      return renderBlocks(node.content, depth);
    case "media":
      return renderMedia(node);
    case "blockCard":
    case "embedCard": {
      const url = getStringAttr(node, "url");
      return sanitizeUrl(url) ?? url ?? "[card]";
    }
    case "layoutSection":
    case "layoutColumn":
    case "bodiedExtension":
    case "multiBodiedExtension":
    case "extensionFrame":
    case "bodiedSyncBlock":
      return renderBlocks(node.content, depth);
    case "extension":
    case "syncBlock":
      return (
        getStringAttr(node, "text") ??
        `[${getStringAttr(node, "extensionKey") ?? node.type}]`
      );
    default:
      return Array.isArray(node.content)
        ? renderBlocks(node.content, depth)
        : renderInlineNode(node);
  }
}

function renderBlocks(nodes, depth) {
  if (!Array.isArray(nodes)) {
    return "";
  }
  const blocks = [];
  for (const child of nodes) {
    if (!isAdfNode(child)) {
      continue;
    }
    const rendered = renderBlockNode(child, depth);
    if (rendered.length > 0) {
      blocks.push(rendered);
    }
  }
  return blocks.join("\n\n");
}

export function adfToText(doc) {
  return renderBlocks(doc.content, 0);
}
