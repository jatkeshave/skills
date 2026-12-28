import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { Validator } from "../vendor/cfworker-json-schema/index.mjs";
import { unwrapConfluenceInput } from "./confluence.mjs";
import { collectDiagnostics } from "./diagnostics.mjs";

const SCHEMA_URLS = {
  jira: new URL("../../assets/adf-v1-full.min.json", import.meta.url),
  confluence: new URL("../../assets/adf-v1-stage-0.min.json", import.meta.url),
};

const STRUCTURAL_KEYWORDS = new Set(["$ref", "anyOf", "allOf", "properties", "items"]);
const validatorCache = new Map();

function getValidator(target) {
  let validator = validatorCache.get(target);
  if (validator !== undefined) {
    return validator;
  }
  const schemaUrl = SCHEMA_URLS[target];
  if (!schemaUrl) {
    throw new Error(`Unsupported validation target: ${target}`);
  }
  const rawSchema = JSON.parse(readFileSync(fileURLToPath(schemaUrl), "utf8"));
  const { $schema: _ignored, ...normalizedSchema } = rawSchema;
  validator = new Validator(normalizedSchema, "4");
  validatorCache.set(target, validator);
  return validator;
}

function collectMismatchedTypeBranches(schemaErrors) {
  const branches = new Set();
  for (const err of schemaErrors) {
    if (err.keyword === "enum" && err.instanceLocation.endsWith("/type")) {
      const branch = err.keywordLocation.replace(/\/properties\/type\/enum$/, "");
      branches.add(branch);
      const allOfIdx = branch.lastIndexOf("/allOf/");
      if (allOfIdx !== -1) {
        branches.add(branch.slice(0, allOfIdx));
      }
    }
  }
  return [...branches];
}

function isInsideMismatchedBranch(keywordLocation, branches) {
  return branches.some((branch) => keywordLocation.startsWith(branch));
}

function isCoveredByAstError(instanceLocation, astErrors) {
  return astErrors.some(
    (err) =>
      instanceLocation === err.path ||
      err.path.startsWith(`${instanceLocation}/`) ||
      instanceLocation.startsWith(`${err.path}/`)
  );
}

function formatSchemaErrors(schemaErrors, astErrors) {
  const mismatchedBranches = collectMismatchedTypeBranches(schemaErrors);
  const seen = new Set();
  const formatted = [];

  for (const err of schemaErrors) {
    if (
      STRUCTURAL_KEYWORDS.has(err.keyword) ||
      isInsideMismatchedBranch(err.keywordLocation, mismatchedBranches) ||
      isCoveredByAstError(err.instanceLocation, astErrors)
    ) {
      continue;
    }
    const dedupeKey = `${err.instanceLocation}|${err.keyword}|${err.error}`;
    if (!seen.has(dedupeKey)) {
      seen.add(dedupeKey);
      formatted.push({
        severity: "error",
        code: `schema:${err.keyword}`,
        path: err.instanceLocation,
        message: err.error,
      });
    }
  }

  if (formatted.length === 0 && astErrors.length === 0 && schemaErrors.length > 0) {
    const fallback =
      schemaErrors.find((err) => err.keyword === "anyOf") ?? schemaErrors[0];
    if (fallback) {
      formatted.push({
        severity: "error",
        code: `schema:${fallback.keyword}`,
        path: fallback.instanceLocation,
        message: fallback.error,
      });
    }
  }

  return formatted;
}

export function validateAdf(input, { target = "jira" } = {}) {
  let candidateDoc = input;
  let unwrapped = false;

  if (target === "confluence") {
    const unwrapResult = unwrapConfluenceInput(input, {
      allowBareJsonString: false,
      requireEnvelope: false,
    });
    if (!unwrapResult.ok) {
      return {
        valid: false,
        target: "confluence",
        unwrapped: false,
        errors: [unwrapResult.error],
        warnings: [],
      };
    }
    candidateDoc = unwrapResult.doc;
    unwrapped = unwrapResult.unwrapped;
  }

  const validator = getValidator(target);
  const schemaResult = validator.validate(candidateDoc);
  const diagnostics = collectDiagnostics(candidateDoc, target);
  const astErrors = diagnostics.filter((item) => item.severity === "error");
  const warnings = diagnostics.filter((item) => item.severity === "warning");
  const errors = [...astErrors];

  if (!schemaResult.valid) {
    errors.push(...formatSchemaErrors(schemaResult.errors, astErrors));
  }

  if (target === "confluence") {
    return {
      valid: errors.length === 0,
      target: "confluence",
      unwrapped,
      errors,
      warnings,
    };
  }

  return {
    valid: errors.length === 0,
    target: "jira",
    errors,
    warnings,
  };
}
