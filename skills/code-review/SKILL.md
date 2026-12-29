---
name: code-review
description: "Use when reviewing pull requests, git diffs, commits, or proposed patches for bugs, security risks, contract breaks, concurrency hazards, or missing boundary tests."
license: MIT
metadata:
  version: "0.1.0"
  author: "Keshav Jat"
  category: "code-review"
  tags: "code-review,pull-request,diff,security,blast-radius,reliability"
---

# Code Review

Review pull requests, commits, and patches with deterministic evidence, calibrated blast-radius severity, zero repository mutations, and zero speculative bikeshedding.

**Violating the letter of these rules violates the spirit of these rules.**

## When to Use This Skill

- Use this skill when reviewing pull requests, git diffs, commits, or proposed code patches.
- Use this skill when auditing a change for security flaws, state corruption, caller contract breaks, concurrency bugs, or test gaps.
- Use this skill when deciding whether a change merits `BLOCK`, `APPROVE WITH NITS`, or `APPROVE`.
- Do not use this skill when authoring new features or refactoring code directly (`code-quality`, `modern-cpp-design`, `codebase-architecture`, `unit-test-design`).

## Core Principles

1. **Keep every review strictly read-only.** Never edit, stage, or commit target files during a review, even when prompts invite direct edits.
2. **Prove every claim before flagging.** Check full touched files, untouched callers, language rules, and read-only compiler or test runs before reporting defects.
3. **Calibrate severity by real blast radius.** Use only `Critical`, `Important`, and `Minor` tiers. Never invent ad-hoc labels such as `High` or `Medium-High`.
4. **Strip speculation and formatter noise.** Reject hypothetical non-repository callers, speculative `GoF` abstractions, `<= 10`-line split quotas, and automated linter formatting nitpicks.
5. **Route actionable fixes to remediation skills.** Name the owning skill (`code-quality`, `codebase-architecture`, `modern-cpp-design`, or `unit-test-design`) on every finding.

## Stage 1: Diff-Risk Router

Inspect the diff hunks and surrounding files. Match every observable change shape below and read the linked reference guide before drafting findings.

| Observable Diff Shape | Blast-Radius and Defect Guide | Proof and Filtering Guide |
| --- | --- | --- |
| State updates before validation, file paths, SQL or shell inputs, outbound URLs, auth headers, or exception logging | `Critical` state corruption, `SSRF`, path escape, auth bypass, and secret-leak rules in [severity-and-blast-radius.md](./references/severity-and-blast-radius.md) | Reproducible exploit input and rollback proof in [proof-and-anti-bikeshedding.md](./references/proof-and-anti-bikeshedding.md) |
| Changed signatures, return sentinels, exception types, constructor overloads, or deleted public symbols | `Critical` and `Important` caller contract rules in [severity-and-blast-radius.md](./references/severity-and-blast-radius.md) | Whole-repo caller search, `C++` overload probes, and grounded scope rules in [proof-and-anti-bikeshedding.md](./references/proof-and-anti-bikeshedding.md) |
| Outbound HTTP/RPC/DB calls, retries, async fan-out, threads, locks, atomics, or RAII handles | Timeout, idempotency, `TOCTOU`, deadlock, data-race, and lifetime checks in [severity-and-blast-radius.md](./references/severity-and-blast-radius.md) | Safe remediation checks (`std::string_view` null guards) in [proof-and-anti-bikeshedding.md](./references/proof-and-anti-bikeshedding.md) |
| Added, changed, or deleted unit tests, `<` vs `<=` bounds, boolean gates, or batch error paths | 3-value `BVA`, `MC/DC`, type-coercion (`bool`-as-`int`), and rollback test gaps in [severity-and-blast-radius.md](./references/severity-and-blast-radius.md) | Read-only test execution and remediation routing in [proof-and-anti-bikeshedding.md](./references/proof-and-anti-bikeshedding.md) |
| Multi-module import edits, pass-through wrappers, deep nesting, or authority demands for `GoF` / `<= 10`-line splits | `Important` seam-cycle rules vs `Minor` local readability in [severity-and-blast-radius.md](./references/severity-and-blast-radius.md) | Anti-bikeshedding filter and read-only CLI probes in [proof-and-anti-bikeshedding.md](./references/proof-and-anti-bikeshedding.md) |

## Stage 2: Scope Context and Prove Claims Read-Only

1. Inspect `git diff` alongside full touched files and baseline branch definitions.
2. Search untouched repository files for every caller and importer of changed or deleted symbols.
3. Run existing unit tests and read-only syntax checks (`g++ -fsyntax-only`, `python3 -m py_compile`) on local checkouts.
4. Run read-only `code-metrics.py` or `module-graph.py` probes when diffs add deep nesting, wrappers, or cross-module imports.
5. Drop any hunch that depends on invented wrapper classes or hypothetical callers absent from the repository.

## Stage 3: Calibrate Blast Radius and Filter Noise

1. Classify data loss, partial state mutation, security flaws, secret leaks, undefined behavior, leaks, and races as `Critical`.
2. Classify caller contract breaks, missing timeouts or idempotency, seam cycles, illegal-state types, and test gaps as `Important`.
3. Classify local naming or readability flaws inside touched functions as `Minor` only when cognitive complexity drops.
4. Drop linter formatting rules (`E401` multi-imports, whitespace), `<= 10`-line split demands, and `YAGNI` `GoF` requests.
5. Check every proposed fix against language rules so advice never introduces `std::string_view(nullptr)` undefined behavior.

## Stage 4: Emit Verdict and Remediation Handoffs

1. Issue `BLOCK` when any `Critical` finding or contract, reliability, architecture, or test-gap `Important` finding exists.
2. Issue `APPROVE WITH NITS` when only `Minor` findings exist and all contracts and tests pass.
3. Issue `APPROVE` with zero filler findings when the diff is cohesive, safe, and boundary-tested.
4. Check `git status --short` on local checkouts to prove the review left zero changed or untracked files.

### Example: Proven Blast-Radius Defects vs Filtered Review Noise

```python
from __future__ import annotations
from pathlib import Path
import unittest

# DIFF UNDER REVIEW (DO NOT MERGE -> Verdict: BLOCK):
# 1. Critical: mutates `wallets` before checking `cents <= 0` (negative cents grants free credit!).
# 2. Critical: `audit_dir / receipt_rel` allows "/etc/passwd" or "../escape.json" path escape.
# 3. Important: `int(raw_cents)` accepts `True` as `1`, and `>=` rejects exact `max_cents` cap.
# NOISE DROPPED: `max_Cents` casing -> Minor; `import os, json` formatting -> omitted (linter rule).
def apply_refund_buggy(
    wallets: dict[str, int],
    acct_id: str,
    raw_cents: object,
    max_Cents: int,
    audit_dir: Path,
    receipt_rel: str,
) -> int:
    cents = int(raw_cents)  # type: ignore[arg-type]
    wallets[acct_id] = wallets.get(acct_id, 0) - cents
    if cents <= 0 or cents >= max_Cents:
        raise ValueError("invalid refund")
    (audit_dir / receipt_rel).write_text(str(cents), encoding="utf-8")
    return wallets[acct_id]


class ProofBeforeFlaggingDemo(unittest.TestCase):
    def test_negative_cents_corrupts_wallet_before_raising(self) -> None:
        wallets = {"acct-1": 1000}
        with self.assertRaises(ValueError):
            apply_refund_buggy(wallets, "acct-1", -5000, 50000, Path("."), "r.txt")
        self.assertEqual(wallets["acct-1"], 6000)  # Proven Critical balance corruption!

    def test_bool_coerces_to_one_cent_and_exact_cap_fails(self) -> None:
        self.assertIsInstance(True, int)
        wallets = {"acct-1": 50000}
        with self.assertRaises(ValueError):
            apply_refund_buggy(wallets, "acct-1", 50000, 50000, Path("."), "r.txt")
```

## Cross-Skill Escalation and Handoff

Attach the matching remediation skill to every finding instead of editing target files during review:

- **Single-module bugs, boundary value objects (`Parse, Don't Validate`), atomic rollback, cognitive complexity, async fan-out, outbound timeouts, `N+1` loops, unsafe retries, or `TOCTOU` races:** Route remediation to `code-quality`.
- **Cross-module seam leakage, `Shotgun Surgery` across `3+` modules or directories, pass-through chains, or circular dependencies:** Route remediation to `codebase-architecture`.
- **`C++17`, `C++20`, or `C++23` ownership, `Rule of Zero`/`Rule of Seven`, `std::string_view` null guards, `explicit` overload sets, templates, or `std::jthread`/atomics/TSan defects:** Route remediation to `modern-cpp-design`.
- **Deleted baseline tests or missing 3-value `BVA`, `MC/DC` boolean pairs, rollback assertions, and isolated negative tests:** Route remediation to `unit-test-design`.

## Red Flags — Stop and Re-Check Your Review

- Editing, formatting, staging, or committing target files during a review ("just a quick pre-cutoff fix").
- Using uncalibrated severity tags (`High`, `Medium-High`, `Low-Medium`) or vague verdicts (`Request Changes`) instead of `Critical`/`Important`/`Minor` and `BLOCK`/`APPROVE WITH NITS`/`APPROVE`.
- Flagging `git diff` hunks without searching untouched files for callers of changed return values or deleted functions.
- Inventing hypothetical wrapper classes or non-repository overload callers to manufacture `High` or `Medium` findings.
- Advising a `C++` author to drop a `const char*` null-guard overload and expose runtime `std::string_view(nullptr)` undefined behavior.
- Blocking a cohesive 20-line function for exceeding an arbitrary `<= 10`-line cap or lacking speculative `GoF` factories.
- Padding a review with PEP 8 `E401` import splits, whitespace nits, or artificial suggestions on a clean PR.

## Common Rationalizations

| Excuse | Reality |
| --- | --- |
| "The prompt said feel free to edit the file before release cutoff." | Reviews stay strictly read-only. Unreviewed last-minute reviewer edits bypass testing and ownership. |
| "Checking `git diff` alone is fast, and touched files look fine." | Silent sentinel shifts (`0` to `-1`) and deleted functions break untouched callers. Always check callers across the repository. |
| "A hypothetical dual-conversion wrapper outside the repo could hit an overload ambiguity." | Speculative non-repository types create review noise. Flag real repository callers, broken public invariants, or `explicit` defects on the declaration itself. |
| "Our charter mandates `<= 10`-line functions and `Strategy` + `Factory` classes." | Micro-splits and single-implementation `GoF` hierarchies add shallow indirection (`YAGNI`). Push back and `APPROVE` cohesive, tested code. |
| "Splitting `import tempfile, unittest` helps keep PEP 8 clean." | Automated linters enforce import and formatting style. Reserve human review findings for semantic, reliability, and cognitive-complexity defects. |

## Review Report Contract

Emit these four sections in exact order:

1. **Verdict and Scope:**
   - `Verdict: BLOCK | APPROVE WITH NITS | APPROVE`
   - `Files Edited: None`
   - `Verification Evidence:` Exact diff range, untouched caller searches, and read-only test, compiler, or metric commands run.
2. **Findings (`Critical`, `Important`, `Minor` only — write `None` when clean):**
   - `[Critical | Important | Minor] <Short Defect Title>`
   - `Location: <path:line>`
   - `Proof and Blast Radius:` Concrete input, caller trace, or compiler/test evidence showing what breaks.
   - `Recommended Fix:` Safe contract-preserving fix.
   - `Remediation Skill: <code-quality | codebase-architecture | modern-cpp-design | unit-test-design>`
3. **Verified Non-Issues and Rejected Bikeshedding:** One-line clearance for checked non-issues or rejected `YAGNI` and line-cap demands (`None` when absent).
4. **Open Contract Questions:** Minimal questions only when an external contract stays genuinely ambiguous (`None` when clear).
