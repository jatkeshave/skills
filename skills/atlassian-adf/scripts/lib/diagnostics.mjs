import { isAdfNode, isPlainObject } from "./types.mjs";

const CODE_CONFLICT_MARKS = new Set([
  "strong",
  "em",
  "strike",
  "underline",
  "subsup",
  "textColor",
  "backgroundColor",
]);

const BLOCK_ONLY_CONTAINERS = new Set(["listItem", "tableCell", "tableHeader"]);

const INLINE_NODE_TYPES = new Set([
  "text",
  "mention",
  "date",
  "status",
  "emoji",
  "hardBreak",
  "inlineCard",
  "placeholder",
  "inlineExtension",
  "mediaInline",
]);

const STATUS_COLORS = new Set(["neutral", "purple", "blue", "red", "yellow", "green"]);

const CONFLUENCE_STAGE0_NODES = new Set([
  "layoutSection",
  "bodiedExtension",
  "multiBodiedExtension",
  "extensionFrame",
  "syncBlock",
  "bodiedSyncBlock",
]);

const EXTENSION_NODE_TYPES = new Set([
  "extension",
  "bodiedExtension",
  "inlineExtension",
  "multiBodiedExtension",
]);

const EXTENSION_LAYOUTS = new Set(["default", "wide", "full-width"]);

function collectMarkTypes(node) {
  if (!Array.isArray(node.marks)) {
    return [];
  }
  const types = [];
  for (const mark of node.marks) {
    if (isPlainObject(mark) && typeof mark.type === "string") {
      types.push(mark.type);
    }
  }
  return types;
}

function checkTextNode(node, path, out) {
  if (typeof node.text === "string" && node.text.length === 0) {
    out.push({
      severity: "error",
      code: "adf:empty-text",
      path: `${path}/text`,
      message: "Text node cannot have an empty string (minLength: 1).",
      hint: "Remove empty text nodes or use an empty paragraph { type: 'paragraph', content: [] } for a blank spacer line.",
    });
  }

  const markTypes = collectMarkTypes(node);
  if (markTypes.includes("code")) {
    const conflicts = markTypes.filter((mark) => CODE_CONFLICT_MARKS.has(mark));
    if (conflicts.length > 0) {
      out.push({
        severity: "error",
        code: "adf:code-mark-conflict",
        path: `${path}/marks`,
        message: `Mark 'code' cannot be combined with ${conflicts.join(", ")}.`,
        hint: "Use only 'code' (optionally with 'link' or 'annotation') and drop strong/em/strike/underline/subsup/textColor/backgroundColor.",
      });
    }
  }
}

function checkCodeBlockNode(node, path, out) {
  if (Array.isArray(node.marks) && node.marks.length > 0) {
    out.push({
      severity: "error",
      code: "adf:codeblock-marks",
      path: `${path}/marks`,
      message: "codeBlock cannot carry marks.",
      hint: "Remove the marks array from codeBlock.",
    });
  }

  if (!Array.isArray(node.content)) {
    return;
  }
  for (let idx = 0; idx < node.content.length; idx += 1) {
    const child = node.content[idx];
    if (isPlainObject(child) && Array.isArray(child.marks) && child.marks.length > 0) {
      out.push({
        severity: "error",
        code: "adf:codeblock-marks",
        path: `${path}/content/${idx}/marks`,
        message: "Text nodes inside codeBlock cannot carry marks.",
        hint: "Remove all marks (such as strong, link, or textColor) from text inside codeBlock.",
      });
    }
  }
}

function checkDateNode(node, path, out) {
  const timestamp = isPlainObject(node.attrs) ? node.attrs.timestamp : undefined;
  if (typeof timestamp !== "string" || !/^\d+$/.test(timestamp)) {
    out.push({
      severity: "error",
      code: "adf:date-timestamp-format",
      path: `${path}/attrs/timestamp`,
      message: `date.attrs.timestamp must be a UTC epoch millisecond string (got ${JSON.stringify(timestamp)}).`,
      hint: "Convert dates with String(Date.UTC(year, monthIndex, day)), for example '1797724800000'.",
    });
  }
}

function checkStatusNode(node, path, out) {
  const color = isPlainObject(node.attrs) ? node.attrs.color : undefined;
  if (typeof color !== "string" || !STATUS_COLORS.has(color)) {
    out.push({
      severity: "error",
      code: "adf:status-invalid-color",
      path: `${path}/attrs/color`,
      message: `Invalid status.attrs.color ${JSON.stringify(color)}.`,
      hint: "Use one of: neutral, purple, blue, red, yellow, green.",
    });
  }
}

function checkContainerInlineChildren(node, path, out) {
  if (!BLOCK_ONLY_CONTAINERS.has(node.type) || !Array.isArray(node.content)) {
    return;
  }
  for (let idx = 0; idx < node.content.length; idx += 1) {
    const child = node.content[idx];
    if (isAdfNode(child) && INLINE_NODE_TYPES.has(child.type)) {
      out.push({
        severity: "error",
        code: "adf:raw-text-in-container",
        path: `${path}/content/${idx}`,
        message: `Inline node '${child.type}' cannot appear directly inside '${node.type}'.`,
        hint: `Wrap '${child.type}' in a block node such as { type: 'paragraph', content: [...] } inside ${node.type}.`,
      });
    }
  }
}

function describeType(value) {
  if (value === null) {
    return "null";
  }
  if (Array.isArray(value)) {
    return "array";
  }
  return typeof value;
}

function checkConfluenceExtensionNode(node, path, out) {
  if (!isPlainObject(node.attrs)) {
    out.push({
      severity: "error",
      code: "adf:extension-attrs-required",
      path: `${path}/attrs`,
      message: `Node '${node.type}' requires a plain object 'attrs' with 'extensionType' and 'extensionKey'.`,
      hint: "Provide attrs: { extensionType: '<namespace>', extensionKey: '<macro-key>' }.",
    });
  } else {
    const { attrs } = node;
    let envelopeErrors = 0;

    if (typeof attrs.extensionType !== "string" || attrs.extensionType.trim().length === 0) {
      envelopeErrors += 1;
      out.push({
        severity: "error",
        code: "adf:extension-type-required",
        path: `${path}/attrs/extensionType`,
        message: `Node '${node.type}' requires a non-empty string attrs.extensionType.`,
        hint: "Set attrs.extensionType (for example 'com.atlassian.confluence.macro.core' or 'com.atlassian.ecosystem').",
      });
    }

    if (typeof attrs.extensionKey !== "string" || attrs.extensionKey.trim().length === 0) {
      envelopeErrors += 1;
      out.push({
        severity: "error",
        code: "adf:extension-key-required",
        path: `${path}/attrs/extensionKey`,
        message: `Node '${node.type}' requires a non-empty string attrs.extensionKey.`,
        hint: "Set attrs.extensionKey to the Connect macro key or Forge extension key.",
      });
    }

    if (Object.hasOwn(attrs, "layout") && attrs.layout !== undefined) {
      if (
        node.type === "inlineExtension" ||
        typeof attrs.layout !== "string" ||
        !EXTENSION_LAYOUTS.has(attrs.layout)
      ) {
        envelopeErrors += 1;
        out.push({
          severity: "error",
          code: "adf:extension-invalid-layout",
          path: `${path}/attrs/layout`,
          message:
            node.type === "inlineExtension"
              ? "inlineExtension does not accept attrs.layout."
              : `Invalid attrs.layout ${JSON.stringify(attrs.layout)} on '${node.type}'.`,
          hint:
            node.type === "inlineExtension"
              ? "Remove attrs.layout from inlineExtension."
              : "Use one of: default, wide, full-width.",
        });
      }
    }

    if (Object.hasOwn(attrs, "localId") && attrs.localId !== undefined) {
      if (typeof attrs.localId !== "string" || attrs.localId.trim().length === 0) {
        envelopeErrors += 1;
        out.push({
          severity: "error",
          code: "adf:extension-invalid-local-id",
          path: `${path}/attrs/localId`,
          message: `attrs.localId on '${node.type}' must be a non-empty string.`,
          hint: "Set attrs.localId to a non-empty unique identifier string or omit it.",
        });
      }
    }

    if (Object.hasOwn(attrs, "parameters") && attrs.parameters !== undefined) {
      if (!isPlainObject(attrs.parameters)) {
        envelopeErrors += 1;
        out.push({
          severity: "error",
          code: "adf:extension-parameters-type",
          path: `${path}/attrs/parameters`,
          message: `attrs.parameters on '${node.type}' must be a plain JSON object (got ${describeType(attrs.parameters)}).`,
          hint: "Pass macro parameters as a plain JSON object (such as { macroParams: { ... } } or { guestParams: { ... } }), never an array, null, or primitive.",
        });
      } else if (envelopeErrors === 0) {
        out.push({
          severity: "warning",
          code: "adf:extension-runtime-parameters",
          path: `${path}/attrs/parameters`,
          message: `Static validation checks the '${node.type}' attrs.parameters object envelope only; the installed Forge or Connect app validates inner parameter keys at runtime.`,
          hint: "Confirm parameter keys match the installed macro contract (macroParams.<name>.value for Connect or guestParams for Forge).",
        });
      }
    }
  }

  if (node.type === "bodiedExtension") {
    if (!Array.isArray(node.content) || node.content.length === 0) {
      out.push({
        severity: "error",
        code: "adf:bodied-extension-empty-content",
        path: `${path}/content`,
        message: "bodiedExtension requires a non-empty content array of block nodes.",
        hint: "Add at least one block node (such as paragraph or table) to bodiedExtension.content, or use 'extension' for bodiless macros.",
      });
    }
  } else if (node.type === "multiBodiedExtension") {
    const hasValidFrames =
      Array.isArray(node.content) &&
      node.content.length > 0 &&
      node.content.every((child) => isAdfNode(child) && child.type === "extensionFrame");
    if (!hasValidFrames) {
      out.push({
        severity: "error",
        code: "adf:multi-bodied-extension-frames",
        path: `${path}/content`,
        message:
          "multiBodiedExtension requires a non-empty content array containing only 'extensionFrame' child nodes.",
        hint: "Wrap each tab or frame body inside { type: 'extensionFrame', content: [ ...blockNodes ] }.",
      });
    }
  }
}

function walkAst(node, path, context, out) {
  if (node.type === "text") {
    checkTextNode(node, path, out);
  } else if (node.type === "codeBlock") {
    checkCodeBlockNode(node, path, out);
  } else if (node.type === "date") {
    checkDateNode(node, path, out);
  } else if (node.type === "status") {
    checkStatusNode(node, path, out);
  }

  if (context.insideTableCell && node.type === "expand") {
    out.push({
      severity: "error",
      code: "adf:expand-in-table-cell",
      path,
      message: "Node 'expand' is not allowed inside tableCell or tableHeader.",
      hint: "Use 'nestedExpand' instead of 'expand' inside table cells.",
    });
  }

  if (context.target === "jira" && CONFLUENCE_STAGE0_NODES.has(node.type)) {
    out.push({
      severity: "warning",
      code: "adf:confluence-stage0-node",
      path,
      message: `Node '${node.type}' is a Confluence or stage-0 ADF node and may be rejected by Jira Cloud REST v3.`,
      hint: "Prefer standard Jira block nodes (paragraph, panel, table, expand) or validate with '--target confluence' for Confluence pages.",
    });
  }

  if (context.target === "confluence" && EXTENSION_NODE_TYPES.has(node.type)) {
    checkConfluenceExtensionNode(node, path, out);
  }

  checkContainerInlineChildren(node, path, out);

  if (!Array.isArray(node.content)) {
    return;
  }

  const nextContext = {
    target: context.target,
    insideTableCell:
      context.insideTableCell ||
      node.type === "tableCell" ||
      node.type === "tableHeader",
  };

  for (let idx = 0; idx < node.content.length; idx += 1) {
    const child = node.content[idx];
    if (isAdfNode(child)) {
      walkAst(child, `${path}/content/${idx}`, nextContext, out);
    }
  }
}

export function collectDiagnostics(root, target = "jira") {
  if (!isAdfNode(root)) {
    return [];
  }
  const diagnostics = [];
  walkAst(root, "#", { target, insideTableCell: false }, diagnostics);
  return diagnostics;
}
