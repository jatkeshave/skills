export const SAFE_LINK_PROTOCOLS = new Set(["http:", "https:", "mailto:"]);
export const SAFE_IMAGE_PROTOCOLS = new Set(["http:", "https:"]);

export function isPlainObject(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isAdfNode(value) {
  return isPlainObject(value) && typeof value.type === "string";
}

export function isAdfDoc(value) {
  return isPlainObject(value) && value.type === "doc";
}

export function getStringAttr(node, key) {
  if (!isPlainObject(node.attrs) || !Object.hasOwn(node.attrs, key)) {
    return undefined;
  }
  const value = node.attrs[key];
  return typeof value === "string" ? value : undefined;
}

export function getNumberAttr(node, key) {
  if (!isPlainObject(node.attrs) || !Object.hasOwn(node.attrs, key)) {
    return undefined;
  }
  const value = node.attrs[key];
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

export function formatDateTimestamp(value) {
  if (typeof value === "string" && /^\d+$/.test(value)) {
    const ms = Number(value);
    if (Number.isFinite(ms)) {
      const date = new Date(ms);
      if (!Number.isNaN(date.getTime())) {
        return date.toISOString().slice(0, 10);
      }
    }
  }
  if (typeof value === "string" || typeof value === "number") {
    return String(value);
  }
  return "";
}

export function hasControlCharacters(text) {
  for (let idx = 0; idx < text.length; idx += 1) {
    const code = text.charCodeAt(idx);
    if (code <= 31 || code === 127) {
      return true;
    }
  }
  return false;
}

export function sanitizeUrl(rawUrl, allowedProtocols = SAFE_LINK_PROTOCOLS) {
  if (typeof rawUrl !== "string") {
    return undefined;
  }
  const trimmed = rawUrl.trim();
  if (trimmed.length === 0 || hasControlCharacters(trimmed)) {
    return undefined;
  }
  try {
    const parsed = new URL(trimmed);
    return allowedProtocols.has(parsed.protocol) ? trimmed : undefined;
  } catch {
    return undefined;
  }
}

export function sanitizeImageUrl(rawUrl) {
  return sanitizeUrl(rawUrl, SAFE_IMAGE_PROTOCOLS);
}

export function extractPlainText(node) {
  if (typeof node.text === "string") {
    return node.text;
  }
  if (Array.isArray(node.content)) {
    return node.content
      .map((child) => (isAdfNode(child) ? extractPlainText(child) : ""))
      .join("");
  }
  return "";
}
