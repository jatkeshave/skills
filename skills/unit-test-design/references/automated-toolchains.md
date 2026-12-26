# Automated Verification Toolchains

Use tool-first automation to check invariants, parser safety, branch coverage, and mutant killing mechanically across languages.

## 1. Dependency and Environment Policy

1. Probe built-in toolchain runners and installed project dev dependencies first.
2. Built-in stdlib runners (such as Go `testing/quick`, `go test -fuzz`, `go test -coverprofile`, and Python `unittest`) need zero package installation. Run them in every environment, even under tight deadlines.
3. When a standard ecosystem tool is missing, install it strictly in dev scope (`devDependencies`, `--dev`, `[dev-dependencies]`) if repository rules and network access permit.
4. Never change production dependency manifests for test-only tools.
5. If offline sandbox rules or locked-manifest rules block package installation:
   - Run the exact probe or install command once so you have real evidence.
   - Report the exact blocked command and error message in your completion report.
   - Never fabricate coverage percentages or mutation kill counts.
   - Write a deterministic seeded generative/metamorphic loop in the built-in test runner and inspect operator/boundary mutants systematically as a stated fallback.

---

## 2. Ecosystem Command Matrix

| Capability | Python | TypeScript / JavaScript | Go | Rust | Java / Kotlin |
| --- | --- | --- | --- | --- | --- |
| **Property-Based (`QuickCheck` style)** | `Hypothesis` (`pip install --dev hypothesis`) | `fast-check` (`npm i -D fast-check`) | Stdlib `testing/quick` or `pgregory.net/rapid` | `proptest` (`cargo add --dev proptest`) | `jqwik` (`net.jqwik:jqwik`) |
| **Unit Fuzzing** | `atheris` or `Hypothesis` byte/text strategies | `fast-check` (`fc.string()`, `fc.uint8Array()`) | Stdlib `go test -fuzz=FuzzX -fuzztime=10s` | `cargo-fuzz` or `bolero` | `Jazzer` (`@FuzzTest`) |
| **Combinatorial Generators** | `allpairspy` or `itertools.product` | `fast-cartesian` or `fc.record` | Table matrix + `testing/quick` | `proptest` tuple strategies | JUnit `@ParameterizedTest` + `@MethodSource` |
| **Scoped Branch Coverage** | `pytest --cov=<mod> --cov-branch` | `npx vitest run --coverage` / `jest --coverage` | `go test -coverprofile=cov.out ./... && go tool cover -func=cov.out` | `cargo llvm-cov --branch` | `mvn test jacoco:report` |
| **File-Scoped Mutation** | `mutmut run --paths-to-mutate <file.py>` | `npx stryker run --mutate <file.ts>` | `go-mutesting <file.go>` | `cargo mutants --file <file.rs>` | `mvn org.pitest:pitest-maven:mutationCoverage -DtargetClasses=<pkg.Cls> -DtargetTests=<pkg.ClsTest>` |

---

## 3. Property-Based Testing (`QuickCheck` and `Hypothesis` Patterns)

Property-Based Testing generates hundreds of randomized inputs and shrinks any failing input to a minimal counterexample. Encode at least one of these five property archetypes:

1. **Round-trip inverse:** `parse(format(valid)) == valid`.
2. **Idempotence:** `normalize(normalize(x)) == normalize(x)`.
3. **Invariant preservation:** Output stays within domain bounds (for example, `0 <= discount <= min(subtotal // 4, 25000)` and balance equals opening balance plus applied net deltas).
4. **Reference-oracle cross-check:** Fast production logic matches a simple brute-force reference calculation over arbitrary small inputs.
5. **Stateful command sequences:** Random sequences of valid and invalid operations preserve representation invariants after every step.

Always print or preserve the failing seed so any discovered counterexample becomes a permanent deterministic regression test.

## 4. Metamorphic Testing

Apply Metamorphic Testing when no simple single-input oracle exists:

1. **Monotonicity:** Raising `subtotal` or `loyalty_years` while holding flags fixed never decreases the resulting discount (`f(x + k) >= f(x)`).
2. **Restriction / suppression:** Enabling a restriction flag (such as `is_blackout = True` or adding a search filter) never produces a larger result than with the flag disabled.
3. **Permutation / partition invariance:** Reordering commutative items or splitting valid non-overlapping batches yields the same final balance.

## 5. Fuzz Testing (Unit Fuzzing)

Apply Fuzz Testing (Unit Fuzzing) to every parser, decoder, validator, serializer, and untrusted input boundary:

1. Bound interactive fuzz execution to `5s` to `15s` per target (for example, `go test -fuzz=FuzzParseHeader -fuzztime=8s`) so verification finishes quickly.
2. Seed the corpus with valid boundary examples and malformed syntax mutations.
3. Assert two universal fuzz properties inside every fuzz target:
   - The function never panics, crashes, hangs, or throws an unhandled runtime exception.
   - Any input accepted without error satisfies output invariants and canonical round-trip formatting (`FormatHeader(h) == raw` when the grammar forbids leading zeros or extra whitespace).

## 6. Combinatorial Test Design

Apply automated Combinatorial Test Design when three or more configuration flags or enum parameters interact:

1. Use `allpairspy`, generator combinators, or full Cartesian generators (when total combinations stay under ~64 fast in-memory cases) to exercise multi-flag interactions systematically.
2. Filter impossible domain combinations inside a generator precondition rather than omitting entire flags.

## 7. Contract Testing (Design by Contract Unit Tests)

Apply unit-level Contract Testing (Design by Contract unit tests) to pin preconditions, postconditions, representation invariants, and shared interface contracts:

1. **Preconditions:** Out-of-contract arguments return the documented error or exception immediately before changing any state.
2. **Error-rollback postconditions:** When a mutating method rejects an input or batch item, assert that observable state matches the pre-call state. Retry follow-up calls with every candidate key or ID—including the rejected ID with valid data—to prove maps stayed clean.
3. **Shared interface contract suites:** When several types implement one interface, write one shared contract test helper. Run every implementation through that helper.

## 8. Mutation Testing and Mutant Killing

Run Mutation Testing strictly scoped to the target source file and target test file so runs complete in seconds rather than scanning the whole repository.

1. Run the file-scoped mutation command from Section 2.
2. Inspect every surviving mutant line by line:
   - **Relational mutant (`<` vs `<=`, `>=` vs `>`):** Add the missing 3-value `BVA` test at the exact equality point.
   - **Logical mutant (`&&` vs `||`, dropped condition):** Add the missing `MC/DC` independence-pair row.
   - **Arithmetic / constant mutant (`+` vs `-`, cap constant shift):** Add a case where the cap or term uniquely determines the output without colliding with another cap.
   - **State / side-effect removal mutant (deleted reset or premature map write):** Add a multi-step `Def-Use` or error-rollback sequence test for mutant killing.
3. **Equivalent mutant triage:** Some mutants cannot change any observable return value, public state, or error for any input. Do **not** mock private internals to kill them. Leave internals unmocked and record why each surviving mutant is equivalent.
