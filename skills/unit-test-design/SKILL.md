---
name: unit-test-design
description: "Use when writing, expanding, or auditing unit tests, pinning behavior before code changes, or when happy-path tests leave boundaries, branches, or mutants untested."
license: MIT
metadata:
  version: "0.2.0"
  author: "Keshav Jat"
  category: "testing"
  tags: "unit-testing,bva,mcdc,property-based-testing,mutation-testing,fuzzing"
---

# Unit Test Design

Design unit tests that make future code changes predictable. Every behavioral change must fail a specific test, while behavior-preserving refactors keep all tests passing.

**Violating the letter of these rules violates the spirit of these rules.**

## When to Use This Skill

- Use this skill when writing new unit tests or expanding weak test suites.
- Use this skill when pinning legacy code behavior before refactoring or changing business rules.
- Use this skill when tests pass with high line coverage yet bugs or surviving mutants slip through.
- Do not use this skill for browser end-to-end flows, multi-container deployments, or load benchmarks.
- Do not use this skill to edit production code (`code-quality`, `modern-cpp-design`), collapse `3+` modules (`codebase-architecture`), or run read-only diff audits (`code-review`).

## Core Principles

1. **Pin observable behavior, not internals.** Assert public return values, public state transitions, outputs, and error sentinels.
2. **Never test or mock private helpers.** Isolate external boundaries only (clock, randomness, filesystem, database, network).
3. **Treat line coverage as a dead-code floor.** Reaching 100% statement coverage never proves boundary, boolean, or state safety.
4. **Pin legacy behavior first.** Before changing existing production code, lock current observable behavior with passing tests.

## Stage 1: Code-Shape Router

Inspect the unit's inputs, state, and control flow. Apply every matching row and read the linked reference guide before writing tests.

| Observable Code Shape | Specification and Heuristic Guide | Structural and Automated Guides |
| --- | --- | --- |
| Numeric, string, date, length, or quota ranges | Equivalence Partitioning, 3-value `BVA`, Domain Analysis, `CORRECT` in [specification-and-heuristics.md](./references/specification-and-heuristics.md) | Branch checks in [structural-coverage.md](./references/structural-coverage.md) and Property bounds in [automated-toolchains.md](./references/automated-toolchains.md) |
| Coupled boolean rules, eligibility, or pricing tiers | Decision Table Testing and Cause-Effect Graphing in [specification-and-heuristics.md](./references/specification-and-heuristics.md) | Condition Coverage and `MC/DC` pairs in [structural-coverage.md](./references/structural-coverage.md) |
| Stateful structs, workflows, queues, or lifecycles | State Transition Testing (valid + forbidden events) and Use Case scenarios in [specification-and-heuristics.md](./references/specification-and-heuristics.md) | Data Flow `Def-Use` pairs in [structural-coverage.md](./references/structural-coverage.md) and Contract rollback in [automated-toolchains.md](./references/automated-toolchains.md) |
| Collections, slices, streams, batches, or loops | `ZOMBIES`, `0-1-N`, and Error Guessing in [specification-and-heuristics.md](./references/specification-and-heuristics.md) | Loop Testing (`0, 1, 2, max-1, max, max+1`) and Basis Paths in [structural-coverage.md](./references/structural-coverage.md) |
| Three or more discrete flags or option fields | Classification Tree, Pairwise (`All-Pairs`), and `OATS` in [specification-and-heuristics.md](./references/specification-and-heuristics.md) | Combinatorial generators in [automated-toolchains.md](./references/automated-toolchains.md) |
| Parsers, formatters, decoders, or untrusted text | Syntax Testing (valid grammar + single-rule mutations) in [specification-and-heuristics.md](./references/specification-and-heuristics.md) | Unit Fuzzing (`5s` to `15s`) and round-trip properties in [automated-toolchains.md](./references/automated-toolchains.md) |
| Pure calculations, serializers, sorting, or adapters | `Right-BICEP` and Checklist-Based Testing in [specification-and-heuristics.md](./references/specification-and-heuristics.md) | Property-Based, Metamorphic, and Design by Contract tests in [automated-toolchains.md](./references/automated-toolchains.md) |

## Stage 2: Build Deterministic Behavior-Pinning Tests

1. Group table-driven or parameterized tests by partition, 3-value boundary, `MC/DC` independence pair, or state transition.
2. Name each test after the input condition and expected outcome so failures locate the broken contract immediately.
3. Separate negative cases so one test triggers one invalid condition at a time.
4. Check full error-rollback postconditions on every mutating method. After any error, retry every candidate ID, including the fixed failing ID.

### Example: Shallow Happy-Path Tests vs Mutant-Killing Design

```python
import unittest

def remaining_quota(limit: int, usage: int, verified: bool, enterprise: bool, override: bool) -> int:
    if limit < 10 or limit > 10000 or usage < 0:
        raise ValueError("out of range")
    effective = min(limit * 2, 15000) if ((verified and enterprise) or override) else limit
    return -1 if usage > effective else effective - usage

# WEAK: Passes happy-path checks, yet < vs <=, cap=15000, and dropped `enterprise` survive.
def test_burst_happy_path():
    assert remaining_quota(100, 40, True, True, False) == 160
    assert remaining_quota(100, 250, False, False, False) == -1

# STRONG: 3-value BVA + MC/DC independence pairs + distinct cap edges kill every mutant.
class TestRemainingQuota(unittest.TestCase):
    def test_limit_usage_and_cap_3_value_bva(self):
        for bad_limit, bad_usage in ((9, 0), (10001, 0), (10, -1)):
            with self.assertRaises(ValueError):
                remaining_quota(bad_limit, bad_usage, False, False, False)
        self.assertEqual(remaining_quota(10, 9, False, False, False), 1)        # min limit, limit - 1
        self.assertEqual(remaining_quota(10, 10, False, False, False), 0)       # exact min & usage == limit
        self.assertEqual(remaining_quota(10, 11, False, False, False), -1)      # usage == limit + 1
        self.assertEqual(remaining_quota(11, 0, False, False, False), 11)       # min + 1
        self.assertEqual(remaining_quota(9999, 0, False, False, False), 9999)   # max - 1
        self.assertEqual(remaining_quota(10000, 0, False, False, False), 10000) # exact max
        self.assertEqual(remaining_quota(7499, 0, True, True, False), 14998)    # cap - 2 (unclamped)
        self.assertEqual(remaining_quota(7500, 0, True, True, False), 15000)    # exact burst cap edge
        self.assertEqual(remaining_quota(7501, 0, True, True, False), 15000)    # clamped at 15000

    def test_mcdc_independence_pairs(self):
        self.assertEqual(remaining_quota(100, 0, True, True, False), 200)       # baseline (T, T, F) -> burst
        self.assertEqual(remaining_quota(100, 0, False, True, False), 100)      # flips verified alone
        self.assertEqual(remaining_quota(100, 0, True, False, False), 100)      # flips enterprise alone
        self.assertEqual(remaining_quota(100, 0, False, True, True), 200)       # flips override alone
```

## Stage 3: Run Tool-First Generative, Fuzz, and Contract Checks

Read [automated-toolchains.md](./references/automated-toolchains.md) and execute real automated tools before stopping:

1. Run built-in zero-install tools immediately when the language provides them (such as Go `testing/quick` and `go test -fuzz=FuzzX -fuzztime=8s`).
2. Add at least one Property-Based or Metamorphic test (`Hypothesis`, `fast-check`, `testing/quick`, `proptest`, or `jqwik`). Check round-trips, monotonicity, bounds, or state sequences.
3. Add a bounded (`5s` to `15s`) Unit Fuzzing target whenever the unit parses, decodes, or formats structured text or bytes.
4. Probe missing external tools explicitly with a read-only detection command first.
5. Install missing packages strictly in dev scope only when network access and repository rules permit.
6. When offline sandboxes or locked manifests block an external package, record the exact command and error output. Add a deterministic seeded generator loop in the built-in test runner instead.

## Stage 4: Run Scoped Coverage and File-Scoped Mutation Gate

1. Run module-scoped branch coverage (`pytest --cov=<mod> --cov-branch`, `npx vitest run --coverage`, `cargo +nightly llvm-cov --branch`). Note Go `-coverprofile` gives statement coverage only, so check Go branches manually.
2. Run file-scoped Mutation Testing (`mutmut run`, `npx stryker run --mutate <file>`, `go-mutesting <file>`, `cargo mutants --file <file>`, `PIT -DtargetClasses`). Never mutate the entire repository on a unit task.
3. Kill every surviving non-equivalent mutant by adding a public-contract test, then re-run the scoped check.
4. If offline limits block the mutation binary, report the exact failed probe command. Then inspect every relational operator, boolean operand, arithmetic cap, and error-rollback path manually. Never invent mutation scores.
5. Document any provably equivalent mutant instead of mocking private helpers.

## Cross-Skill Escalation and Handoff

Pin current observable behavior at the public entrypoint first, then route production changes to the owning portable skill:

- **Single-module production bugs, rollback flaws, code smells, or async/I/O hazards:** Route production fixes and refactors to `code-quality`.
- **`C++17`, `C++20`, or `C++23` undefined behavior (`std::string_view(nullptr)`), ownership, `Rule of Zero`/`Rule of Seven`, or concurrency:** Route fixes to `modern-cpp-design`.
- **Pass-through wrapper chains, solitary-mock seams, or `Shotgun Surgery` across `3+` modules or directories:** Escalate boundary consolidation to `codebase-architecture`.
- **Read-only pull request, commit, or patch evaluation after tests or fixes land:** Route non-mutating diff checks to `code-review`.

## Red Flags — Stop and Fix Your Suite

- Stopping as soon as tests pass with `100% statement coverage`.
- Skipping `testing/quick`, `go test -fuzz`, `Hypothesis`, or `fast-check` because hand-picked cases "look complete".
- Skipping tool probes under deadline or authority pressure without running a single check.
- Checking only the first item after a failed batch instead of retrying the rejected item's own ID.
- Calling or mocking private or unexported helpers directly.

## Common Rationalizations

| Excuse | Reality |
| --- | --- |
| "100% statement coverage proves the suite covers the unit." | Statement coverage misses `<` vs `<=` edges, masked `MC/DC` operands, and dirty state after errors. |
| "Built-in unit tests fit the release window, so skip extra tools." | Stdlib property and fuzz runners take seconds with zero installs. Probe external tools and report real blockers. |
| "Line coverage is already 95% and the lead wants a quick check." | High line coverage hides uncapped arithmetic, tier off-by-ones, and blackout precedence bugs. Run all four stages. |
| "Retrying entry 0 after an error proves batch atomicity." | The failing entry itself can pollute seen-ID maps. Retry every candidate ID, including the fixed failing ID. |
| "Testing the unexported helper directly is faster." | Direct helper tests break safe internal refactors. Test public methods only. |

## Completion Evidence Contract

Include these six items in your final response:

1. **Code Shapes and Techniques:** Matched router rows and exact techniques applied.
2. **Deterministic Cases:** Summary of partitions, 3-value `BVA` edges, `MC/DC` pairs, state transitions, and rollback checks.
3. **Generative and Fuzz Verification:** Property-Based, Metamorphic, Contract, and Unit Fuzzing targets executed (with commands and durations).
4. **Coverage and Mutant Killing:** Scoped branch coverage output and file-scoped mutation results (killed, survived, equivalent).
5. **Tool Blockers:** Exact probe commands and error messages for any unavailable or offline-blocked external tool (`None` if all ran).
6. **Cross-Skill Handoffs:** Production fixes or `3+`-module escalations routed to `code-quality`, `modern-cpp-design`, `codebase-architecture`, or `code-review`.
