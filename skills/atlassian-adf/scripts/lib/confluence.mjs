import { isAdfDoc, isPlainObject } from "./types.mjs";

function makeError(code, path, message, hint) {
  return {
    severity: "error",
    code,
    path,
    message,
    hint,
  };
}

function detectStoragePath(input) {
  if (!isPlainObject(input)) {
    return undefined;
  }
  if (input.representation === "storage") {
    return "#/representation";
  }
  if (
    isPlainObject(input.storage) &&
    (input.storage.representation === "storage" || Object.hasOwn(input.storage, "value"))
  ) {
    return "#/storage/representation";
  }
  if (isPlainObject(input.body)) {
    if (input.body.representation === "storage") {
      return "#/body/representation";
    }
    if (
      isPlainObject(input.body.storage) &&
      (input.body.storage.representation === "storage" ||
        Object.hasOwn(input.body.storage, "value"))
    ) {
      return "#/body/storage/representation";
    }
  }
  return undefined;
}

function locateAdfEnvelope(input) {
  if (!isPlainObject(input)) {
    return undefined;
  }
  if (input.representation === "atlas_doc_format") {
    return { envelope: input, basePath: "#" };
  }
  if (
    isPlainObject(input.atlas_doc_format) &&
    input.atlas_doc_format.representation === "atlas_doc_format"
  ) {
    return { envelope: input.atlas_doc_format, basePath: "#/atlas_doc_format" };
  }
  if (isPlainObject(input.body)) {
    if (input.body.representation === "atlas_doc_format") {
      return { envelope: input.body, basePath: "#/body" };
    }
    if (
      isPlainObject(input.body.atlas_doc_format) &&
      input.body.atlas_doc_format.representation === "atlas_doc_format"
    ) {
      return {
        envelope: input.body.atlas_doc_format,
        basePath: "#/body/atlas_doc_format",
      };
    }
  }
  return undefined;
}

function parseEncodedDocString(encodedValue, valuePath) {
  let parsed;
  try {
    parsed = JSON.parse(encodedValue);
  } catch (err) {
    const detail = err instanceof Error ? err.message : String(err);
    return {
      ok: false,
      error: makeError(
        "adf:confluence-invalid-json-value",
        valuePath,
        `Confluence atlas_doc_format value is not valid JSON (${detail}).`,
        "Serialize a valid ADF v1 document with 'node ./scripts/adf-cli.mjs wrap <adf.json>'."
      ),
    };
  }

  if (!isAdfDoc(parsed)) {
    return {
      ok: false,
      error: makeError(
        "adf:confluence-inner-not-doc",
        valuePath,
        "Decoded Confluence atlas_doc_format value must be an ADF object with type 'doc'.",
        "Ensure the stringified value encodes { \"version\": 1, \"type\": \"doc\", \"content\": [...] }."
      ),
    };
  }

  return {
    ok: true,
    doc: parsed,
    unwrapped: true,
  };
}

export function unwrapConfluenceInput(
  input,
  { allowBareJsonString = false, requireEnvelope = false } = {}
) {
  if (typeof input === "string" && allowBareJsonString) {
    return parseEncodedDocString(input, "#");
  }

  const storagePath = detectStoragePath(input);
  if (storagePath !== undefined) {
    return {
      ok: false,
      error: makeError(
        "adf:confluence-storage-not-adf",
        storagePath,
        "Confluence payload uses XHTML 'storage' representation instead of 'atlas_doc_format'.",
        "Fetch the page with '?body-format=atlas_doc_format' or convert XHTML storage markup to ADF v1 nodes instead of mixing XHTML into atlas_doc_format."
      ),
    };
  }

  const located = locateAdfEnvelope(input);
  if (located !== undefined) {
    const { envelope, basePath } = located;
    const valuePath = `${basePath}/value`;
    if (typeof envelope.value !== "string") {
      return {
        ok: false,
        error: makeError(
          "adf:confluence-value-not-string",
          valuePath,
          `Confluence atlas_doc_format 'value' must be a JSON-encoded string (got ${
            envelope.value === null
              ? "null"
              : Array.isArray(envelope.value)
                ? "array"
                : typeof envelope.value
          }).`,
          "Run 'node ./scripts/adf-cli.mjs wrap <adf.json>' so 'value' is a JSON-stringified ADF v1 document."
        ),
      };
    }
    return parseEncodedDocString(envelope.value, valuePath);
  }

  if (requireEnvelope) {
    return {
      ok: false,
      error: makeError(
        "adf:confluence-unrecognized-wrapper",
        "#",
        "Input is not a supported Confluence atlas_doc_format v2/v1 wrapper or JSON-encoded ADF string.",
        "Pass a Confluence v2 body, v2 page payload, v1 content payload, or bare JSON-encoded ADF string."
      ),
    };
  }

  return {
    ok: true,
    doc: input,
    unwrapped: false,
  };
}

export function wrapConfluenceDoc(doc, api = "v2") {
  const serialized = JSON.stringify(doc);
  if (api === "v1") {
    return {
      atlas_doc_format: {
        representation: "atlas_doc_format",
        value: serialized,
      },
    };
  }
  return {
    representation: "atlas_doc_format",
    value: serialized,
  };
}
