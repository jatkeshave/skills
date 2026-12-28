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

function wrapInlineCode(text) {
  const runs = text.match(/`+/g);
  const maxBackticks = runs ? Math.max(...runs.map((run) => run.length)) : 0;
  const fence = "`".repeat(maxBackticks + 1);
  return text.startsWith("`") || text.endsWith("`")
    ? `${fence} ${text} ${fence}`
    : `${fence}${text}${fence}`;
}

function applyMarkdownMarks(text, marks) {
  if (!Array.isArray(marks) || marks.length === 0) {
    return text;
  }
  let out = marks.some((mark) => isPlainObject(mark) && mark.type === "code")
    ? wrapInlineCode(text)
    : text;

  for (const mark of marks) {
    if (!isPlainObject(mark)) {
      continue;
    }
    switch (mark.type) {
      case "code":
        break;
      case "strong":
        out = `**${out}**`;
        break;
      case "em":
        out = `*${out}*`;
        break;
      case "strike":
        out = `~~${out}~~`;
        break;
      case "underline":
        out = `<u>${out}</u>`;
        break;
      case "subsup":
        out =
          (isPlainObject(mark.attrs) ? mark.attrs.type : undefined) === "sub"
            ? `~${out}~`
            : `^${out}^`;
        break;
      case "link": {
        const href = isPlainObject(mark.attrs) ? sanitizeUrl(mark.attrs.href) : undefined;
        if (href) {
          const title =
            isPlainObject(mark.attrs) && typeof mark.attrs.title === "string"
              ? ` "${mark.attrs.title.replace(/"/g, '\\"')}"`
              : "";
          out = `[${out}](${href}${title})`;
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
      return applyMarkdownMarks(node.text ?? "", node.marks);
    case "hardBreak":
      return "  \n";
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
      return `\`[${getStringAttr(node, "text") ?? ""}]\``;
    case "emoji":
      return getStringAttr(node, "text") ?? getStringAttr(node, "shortName") ?? "";
    case "inlineCard": {
      const url = sanitizeUrl(getStringAttr(node, "url"));
      return url ? `[${url}](${url})` : "[card]";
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

function quoteLines(text) {
  return text
    .split("\n")
    .map((line) => (line.length > 0 ? `> ${line}` : ">"))
    .join("\n");
}

function renderCodeBlock(node) {
  const code = extractPlainText(node);
  const runs = code.match(/`{3,}/g);
  const maxFence = runs ? Math.max(...runs.map((run) => run.length)) : 0;
  const fence = "`".repeat(Math.max(3, maxFence + 1));
  const language = (getStringAttr(node, "language") ?? "").replace(
    /[^A-Za-z0-9_+.-]/g,
    ""
  );
  return `${fence}${language}\n${code}\n${fence}`;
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
      first && isAdfNode(first) ? renderBlockNode(first, depth + 1) : "";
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
    const mark = getStringAttr(item, "state") === "DONE" ? "x" : " ";
    const body =
      item.type === "blockTaskItem"
        ? renderBlocks(item.content, depth + 1).replace(/\n+/g, " ")
        : renderInlines(item.content);
    lines.push(`${indent}- [${mark}] ${body}`.trimEnd());
  }
  return lines.join("\n");
}

function renderTable(node) {
  const rows = Array.isArray(node.content) ? node.content.filter(isAdfNode) : [];
  if (rows.length === 0) {
    return "";
  }

  const parsedRows = rows.map((row) => {
    const cells = Array.isArray(row.content) ? row.content.filter(isAdfNode) : [];
    return {
      isHeaderRow:
        cells.length > 0 && cells.every((cell) => cell.type === "tableHeader"),
      values: cells.map((cell) =>
        renderBlocks(cell.content, 0)
          .replace(/\|/g, "\\|")
          .replace(/\n+/g, "<br>")
      ),
    };
  });

  const colCount = Math.max(1, ...parsedRows.map((row) => row.values.length));
  const formatRow = (values) => {
    const padded = [...values];
    while (padded.length < colCount) {
      padded.push("");
    }
    return `| ${padded.join(" | ")} |`;
  };
  const divider = `| ${Array.from({ length: colCount }, () => "---").join(" | ")} |`;
  const lines = [];
  const firstRow = parsedRows[0];

  if (firstRow?.isHeaderRow) {
    lines.push(formatRow(firstRow.values));
    lines.push(divider);
    for (let idx = 1; idx < parsedRows.length; idx += 1) {
      lines.push(formatRow(parsedRows[idx].values));
    }
  } else {
    lines.push(formatRow([]));
    lines.push(divider);
    for (const row of parsedRows) {
      lines.push(formatRow(row.values));
    }
  }

  return lines.join("\n");
}

function renderMedia(node) {
  const url = sanitizeImageUrl(getStringAttr(node, "url"));
  const alt = getStringAttr(node, "alt") ?? getStringAttr(node, "id") ?? "media";
  return url ? `![${alt}](${url})` : `[media: ${alt}]`;
}

function renderBlockNode(node, depth) {
  switch (node.type) {
    case "paragraph":
      return renderInlines(node.content);
    case "heading": {
      const rawLevel = getNumberAttr(node, "level") ?? 1;
      const level = Math.min(6, Math.max(1, Math.trunc(rawLevel)));
      return `${"#".repeat(level)} ${renderInlines(node.content)}`.trimEnd();
    }
    case "blockquote":
      return quoteLines(renderBlocks(node.content, depth));
    case "codeBlock":
      return renderCodeBlock(node);
    case "bulletList":
      return renderListItems(node.content, depth);
    case "orderedList":
      return renderListItems(node.content, depth, getNumberAttr(node, "order") ?? 1);
    case "taskList":
      return renderTaskList(node, depth);
    case "decisionList":
      return (node.content ?? [])
        .filter(isAdfNode)
        .map((item) => `- [DECISION] ${renderInlines(item.content)}`)
        .join("\n");
    case "panel": {
      const panelType = (getStringAttr(node, "panelType") ?? "info").toUpperCase();
      const body = renderBlocks(node.content, depth);
      return quoteLines(
        body.length > 0 ? `**${panelType}:**\n\n${body}` : `**${panelType}**`
      );
    }
    case "rule":
      return "---";
    case "table":
      return renderTable(node);
    case "expand":
    case "nestedExpand": {
      const title = getStringAttr(node, "title") ?? "Details";
      const body = renderBlocks(node.content, depth);
      return quoteLines(body.length > 0 ? `**${title}**\n\n${body}` : `**${title}**`);
    }
    case "mediaSingle":
    case "mediaGroup":
      return renderBlocks(node.content, depth);
    case "media":
      return renderMedia(node);
    case "caption":
      return `*${renderInlines(node.content)}*`;
    case "blockCard":
    case "embedCard": {
      const url = sanitizeUrl(getStringAttr(node, "url"));
      return url ? `[${url}](${url})` : "[card]";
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

export function adfToMarkdown(doc) {
  return renderBlocks(doc.content, 0);
}
