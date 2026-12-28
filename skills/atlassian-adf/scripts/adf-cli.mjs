#!/usr/bin/env node
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { unwrapConfluenceInput, wrapConfluenceDoc } from "./lib/confluence.mjs";
import { adfToHtml } from "./lib/exporters/to-html.mjs";
import { adfToMarkdown } from "./lib/exporters/to-markdown.mjs";
import { adfToText } from "./lib/exporters/to-text.mjs";
import { isAdfDoc } from "./lib/types.mjs";
import { validateAdf } from "./lib/validate.mjs";

const USAGE = [
  "Usage:",
  "  node adf-cli.mjs validate [file.json] [--target <jira|confluence>] [--json]",
  "  node adf-cli.mjs unwrap [file.json]",
  "  node adf-cli.mjs wrap [file.json] [--api <v2|v1>]",
  "  node adf-cli.mjs export [file.json] --format <text|markdown|html> [--unwrap]",
  "  node adf-cli.mjs --help",
].join("\n");

const VALID_TARGETS = new Set(["jira", "confluence"]);
const VALID_FORMATS = new Set(["text", "markdown", "html"]);
const VALID_APIS = new Set(["v2", "v1"]);

function readJsonInput(filePath) {
  const raw = readFileSync(filePath || 0, "utf8");
  return JSON.parse(raw);
}

function formatDiagnostic(prefix, item) {
  const hint = item.hint ? ` (${item.hint})` : "";
  return `${prefix} [${item.code}] ${item.path}: ${item.message}${hint}\n`;
}

function writeHumanValidationReport(report) {
  for (const warn of report.warnings) {
    process.stderr.write(formatDiagnostic("Warning", warn));
  }
  if (report.valid) {
    process.stdout.write("Valid ADF v1 document.\n");
    return;
  }
  for (const err of report.errors) {
    process.stderr.write(formatDiagnostic("Error", err));
  }
}

function parseValidateArgs(args) {
  let filePath;
  let json = false;
  let target = "jira";

  for (let idx = 0; idx < args.length; idx += 1) {
    const arg = args[idx];
    if (arg === "--json") {
      json = true;
    } else if (arg === "--target") {
      const next = args[idx + 1];
      if (next === undefined) {
        return undefined;
      }
      target = next;
      idx += 1;
    } else if (arg.startsWith("--target=")) {
      target = arg.slice("--target=".length);
    } else if (arg.startsWith("-") || filePath !== undefined) {
      return undefined;
    } else {
      filePath = arg;
    }
  }

  if (!VALID_TARGETS.has(target)) {
    return undefined;
  }
  return { filePath, json, target };
}

function parseExportArgs(args) {
  let filePath;
  let format;
  let unwrap = false;

  for (let idx = 0; idx < args.length; idx += 1) {
    const arg = args[idx];
    if (arg === "--unwrap") {
      unwrap = true;
    } else if (arg === "--format") {
      const next = args[idx + 1];
      if (next === undefined) {
        return undefined;
      }
      format = next;
      idx += 1;
    } else if (arg.startsWith("--format=")) {
      format = arg.slice("--format=".length);
    } else if (arg.startsWith("-") || filePath !== undefined) {
      return undefined;
    } else {
      filePath = arg;
    }
  }

  if (!VALID_FORMATS.has(format)) {
    return undefined;
  }
  return { filePath, format, unwrap };
}

function parseUnwrapArgs(args) {
  let filePath;
  for (const arg of args) {
    if (arg.startsWith("-") || filePath !== undefined) {
      return undefined;
    }
    filePath = arg;
  }
  return { filePath };
}

function parseWrapArgs(args) {
  let filePath;
  let api = "v2";

  for (let idx = 0; idx < args.length; idx += 1) {
    const arg = args[idx];
    if (arg === "--api") {
      const next = args[idx + 1];
      if (next === undefined) {
        return undefined;
      }
      api = next;
      idx += 1;
    } else if (arg.startsWith("--api=")) {
      api = arg.slice("--api=".length);
    } else if (arg.startsWith("-") || filePath !== undefined) {
      return undefined;
    } else {
      filePath = arg;
    }
  }

  if (!VALID_APIS.has(api)) {
    return undefined;
  }
  return { filePath, api };
}

function renderExport(doc, format) {
  switch (format) {
    case "text":
      return adfToText(doc);
    case "markdown":
      return adfToMarkdown(doc);
    case "html":
      return adfToHtml(doc);
    default:
      throw new Error(`Unsupported format: ${format}`);
  }
}

function handleValidate(args) {
  const parsed = parseValidateArgs(args);
  if (!parsed) {
    process.stderr.write(`${USAGE}\n`);
    return 1;
  }
  try {
    const input = readJsonInput(parsed.filePath);
    const report = validateAdf(input, { target: parsed.target });
    if (parsed.json) {
      process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
    } else {
      writeHumanValidationReport(report);
    }
    return report.valid ? 0 : 1;
  } catch (err) {
    process.stderr.write(`Error: ${err instanceof Error ? err.message : String(err)}\n`);
    return 1;
  }
}

function handleUnwrap(args) {
  const parsed = parseUnwrapArgs(args);
  if (!parsed) {
    process.stderr.write(`${USAGE}\n`);
    return 1;
  }
  try {
    const input = readJsonInput(parsed.filePath);
    const result = unwrapConfluenceInput(input, {
      allowBareJsonString: true,
      requireEnvelope: true,
    });
    if (!result.ok) {
      process.stderr.write(formatDiagnostic("Error", result.error));
      return 1;
    }
    process.stdout.write(`${JSON.stringify(result.doc, null, 2)}\n`);
    return 0;
  } catch (err) {
    process.stderr.write(`Error: ${err instanceof Error ? err.message : String(err)}\n`);
    return 1;
  }
}

function handleWrap(args) {
  const parsed = parseWrapArgs(args);
  if (!parsed) {
    process.stderr.write(`${USAGE}\n`);
    return 1;
  }
  try {
    const input = readJsonInput(parsed.filePath);
    if (!isAdfDoc(input)) {
      process.stderr.write(
        'Error: wrap input must be an unwrapped ADF JSON object with type "doc".\n'
      );
      return 1;
    }
    const report = validateAdf(input, { target: "confluence" });
    for (const warn of report.warnings) {
      process.stderr.write(formatDiagnostic("Warning", warn));
    }
    if (!report.valid) {
      for (const err of report.errors) {
        process.stderr.write(formatDiagnostic("Error", err));
      }
      return 1;
    }
    const wrapped = wrapConfluenceDoc(input, parsed.api);
    process.stdout.write(`${JSON.stringify(wrapped, null, 2)}\n`);
    return 0;
  } catch (err) {
    process.stderr.write(`Error: ${err instanceof Error ? err.message : String(err)}\n`);
    return 1;
  }
}

function handleExport(args) {
  const parsed = parseExportArgs(args);
  if (!parsed) {
    process.stderr.write(`${USAGE}\n`);
    return 1;
  }
  try {
    let doc = readJsonInput(parsed.filePath);
    if (parsed.unwrap && !isAdfDoc(doc)) {
      const unwrapped = unwrapConfluenceInput(doc, {
        allowBareJsonString: true,
        requireEnvelope: true,
      });
      if (!unwrapped.ok) {
        process.stderr.write(formatDiagnostic("Error", unwrapped.error));
        return 1;
      }
      doc = unwrapped.doc;
    }
    if (!isAdfDoc(doc)) {
      process.stderr.write(
        'Error: Input must be an ADF JSON object with type "doc" (pass --unwrap for Confluence envelopes).\n'
      );
      return 1;
    }
    process.stdout.write(`${renderExport(doc, parsed.format)}\n`);
    return 0;
  } catch (err) {
    process.stderr.write(`Error: ${err instanceof Error ? err.message : String(err)}\n`);
    return 1;
  }
}

export async function runCli(args) {
  if (args.includes("--help") || args.includes("-h")) {
    process.stdout.write(`${USAGE}\n`);
    return 0;
  }
  const subcommand = args[0];
  switch (subcommand) {
    case "export":
      return handleExport(args.slice(1));
    case "unwrap":
      return handleUnwrap(args.slice(1));
    case "wrap":
      return handleWrap(args.slice(1));
    case "validate":
      return handleValidate(args.slice(1));
    default:
      return handleValidate(args);
  }
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(resolve(process.argv[1])).href
) {
  runCli(process.argv.slice(2)).then(
    (code) => {
      process.exitCode = code;
    },
    (err) => {
      process.stderr.write(
        `Error: ${err instanceof Error ? err.message : String(err)}\n`
      );
      process.exitCode = 1;
    }
  );
}
