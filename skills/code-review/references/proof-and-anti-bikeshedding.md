# Proof-Before-Flagging Discipline and Anti-Bikeshedding Filter

Every finding in a review costs author attention. False positives, speculative caller hypotheticals, unsafe fix advice, and style bikeshedding erode trust and bury real production hazards. Prove every defect against repository evidence and language rules before including it in the report.

---

## 1. Four-Step Proof Protocol

### Step 1: Trace Untouched Callers and Public Surface Contracts

Never stop at `git diff` lines alone:

- Search untouched files (`grep` / `git grep`) for every caller of changed functions, constructors, methods, return codes, and deleted exports.
- Check whether a subtle return-value consolidation breaks an existing caller invariant—even when the entire codebase still compiles cleanly without warnings!
  - *Classic trap:* Consolidating `if (endpoint_.empty()) return -1; if (items.empty()) return 0;` into `if (endpoint_.empty() || items.empty()) return -1;` compiles cleanly everywhere, yet breaks any untouched periodic heartbeat caller checking `client.send_batch(pending) >= 0` on an empty queue.

### Step 2: Verify Language, Type, and Overload Rules Before Flagging

Do not guess at overload resolution, implicit conversions, or exception hierarchies—test them with the compiler or interpreter (`g++ -fsyntax-only`, `python3 -c`, `tsc --noEmit`):

- **C++ `const char*` + `std::string_view` + `std::nullptr_t` Overload Sets:**
  - When a class declares both `explicit Client(std::string_view)` and `explicit Client(const char*)`, calling `Client("https://ingest.internal")` with a string literal (`const char[N]`) is **not ambiguous**. Array-to-pointer decay (`const char[N]` -> `const char*`) is a standard conversion sequence, which strictly outranks the user-defined conversion to `std::string_view`. Clear valid callers under **Verified Non-Issues** instead of false-flagging them.
  - Mark deleted `nullptr` guards `explicit` when paired with `explicit` constructors (`explicit Client(std::nullptr_t) = delete;`) so deleted declarations match the explicit constructor set cleanly.
  - **Never recommend dropping `Client(const char*)` when runtime null C-strings are possible!** `Client(std::nullptr_t) = delete;` catches *compile-time* `nullptr` literals only. A runtime `const char* p = nullptr;` variable resolves to `Client(std::string_view)` if `Client(const char*)` is removed, triggering immediate `std::string_view(nullptr)` **undefined behavior**. Instead, keep `explicit Client(const char*)` and delegate safely to `Client(s != nullptr ? std::string_view{s} : std::string_view{})` (or throw/reject null per the class invariant).

```cpp
// std: c++20
#include <cstddef>
#include <string>
#include <string_view>
#include <vector>

class BatchClient {
public:
    explicit BatchClient(std::string_view endpoint) : endpoint_(endpoint) {}
    explicit BatchClient(const char* endpoint)
        : BatchClient(endpoint != nullptr ? std::string_view{endpoint} : std::string_view{}) {}
    explicit BatchClient(std::nullptr_t) = delete;

    [[nodiscard]] int send_batch(const std::vector<std::string>& items) const noexcept {
        if (endpoint_.empty()) {
            return -1;
        }
        if (items.empty()) {
            return 0;  // Preserves non-negative heartbeat contract on empty batches
        }
        return static_cast<int>(items.size());
    }

private:
    std::string endpoint_;
};

int verify_overloads_and_heartbeat() {
    const BatchClient literal_ok("https://ingest.internal");
    const char* runtime_null = nullptr;
    const BatchClient guarded_runtime_null(runtime_null);
    const std::vector<std::string> empty_pending{};
    return (literal_ok.send_batch(empty_pending) == 0 &&
            guarded_runtime_null.send_batch(empty_pending) == -1)
               ? 0
               : 1;
}
```

### Step 3: Ground Findings in the Actual Repository (No Invented Callers)

Anchor every finding to one of three concrete proofs:

1. An **actual caller or test** in the repository that breaks or misbehaves.
2. A **reproducible bad input** against the changed symbol's own public contract (e.g., negative `cents`, `True` passed as `int`, runtime `const char* p = nullptr`, `../escape.json` receipt path).
3. A **direct defect on the declaration itself** (e.g., missing `explicit` on `BatchClient(std::nullptr_t) = delete;` or a deleted public function from the module's API).

**Do NOT manufacture multi-paragraph findings around imaginary external types that do not exist in the repository**—such as inventing a hypothetical user class that defines *both* implicit `operator const char*()` and implicit `operator std::string_view()`, or inventing hypothetical downstream C `c_str()` sockets when the class strictly stores `std::string` and makes zero C API calls.

### Step 4: Run Read-Only Deterministic Diagnostic Probes

When reviewing local files:

- Execute existing unit tests (`python3 -B -m unittest`, `ctest`, `cargo test`, `go test`) without modifying working-tree files (`-B` avoids writing `__pycache__` into clean target repos!).
- When a diff introduces deep nesting, bloated parameter lists, or suspected pass-through wrappers, run `code-quality`'s read-only metric CLI:
  `python3 <skills-root>/code-quality/scripts/code-metrics.py <touched-files> --json`
- When a diff modifies cross-package imports or headers across `3+` modules, run `codebase-architecture`'s read-only graph CLI:
  `python3 <skills-root>/codebase-architecture/scripts/module-graph.py --root <repo> --json`

---

## 2. Anti-Bikeshedding and Anti-Speculation Rules

1. **Zero Formatter / Linter Style Nitpicks:**
   - Never flag PEP 8 `E401` (`import tempfile, unittest`), trailing commas, line length, quote style, or include sorting as review findings. Automated formatters (`ruff`, `clang-format`, `prettier`) own style checks.
2. **Reject Arbitrary `<= 10`-Line Micro-Split Quotas:**
   - Cohesive 15–35 line functions with flat guard clauses and low cognitive complexity (`<= 10`) are easier to read and verify than four 7-line pass-through helpers forwarding the same parameter clump. Push back respectfully even when a prompt or org note demands `<= 10`-line splits.
3. **Reject Speculative `GoF` Abstractions (`YAGNI`):**
   - Never block a PR to demand an `I*Strategy` interface, `AbstractFactory`, or plugin registry for hypothetical future formats (e.g., ISO-8601, cron, GraphQL, Kafka) when only one concrete implementation exists today—especially when those future domains don't even share the same input/output signature (`cron` schedules are not fixed integer durations!).
4. **Never Pad Clean Reviews:**
   - When a diff is cohesive, contract-safe, and backed by 3-value boundary and negative tests, emit `Verdict: APPROVE` with `Findings: None`. Do not invent minor nitpicks to look thorough.

---

## 3. Track D Cross-Skill Remediation Routing Table

Because `code-review` is strictly read-only, route every finding to the exact remediation skill that owns fixing it:

| Finding Category | `Remediation Skill:` Value | What the Author / Follow-Up Agent Delegates |
| --- | --- | --- |
| Boundary parsing (`Parse, Don't Validate`), primitive coercion (`bool`-as-`int`, `None`->`"None"`), partial state mutation rollback, cognitive complexity, pass-through wrappers, security validation, outbound timeouts, idempotency keys, bounded async concurrency, `N+1` queries, `TOCTOU` races, or local naming (`Minor`) | `code-quality` | Domain value objects, atomic staging/rollback, bounded I/O wrappers, and `code-metrics.py` verification |
| Circular dependencies (`SCC`s), cross-directory seam leakage, pass-through chains spanning `3+` modules/directories, or leaked internal persistence types across package boundaries | `codebase-architecture` | Deep module consolidation, boundary interface redesign, and `module-graph.py` / `git-hotspots.py` verification |
| `C++17`/`C++20`/`C++23` `Rule of Zero` / `Rule of Seven`, `std::string_view(nullptr)` guards, `explicit` constructor overload sets, `std::variant` vs `virtual`, `std::jthread`/`std::stop_token`, `std::scoped_lock`, atomics, cache-line alignment, `std::pmr`, or ASan/UBSan/TSan issues | `modern-cpp-design` | Lifetime-safe C++ idioms, delegating null-safe constructors, multi-TU `g++ -Werror`, `clang-tidy`, and sanitizer gates |
| Deleted baseline tests, happy-path-only PR tests, missing 3-value `BVA` (`cap - 1`, `cap`, `cap + 1`), missing `MC/DC` boolean pairs, missing post-exception rollback assertions, or unisolated invalid-input cases | `unit-test-design` | Deterministic boundary, `MC/DC`, rollback, property/fuzz, and mutant-killing unit test suites |
