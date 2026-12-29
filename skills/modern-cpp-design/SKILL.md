---
name: modern-cpp-design
description: "Use when writing, refactoring, or modernizing C++17, C++20, or C++23 code with ownership, special members, concurrency, atomics, polymorphism, header coupling, or raw pointers. Also use when choosing a C++ design pattern, idiom, or hot-path memory layout such as Visitor, Builder, CRTP, Type Erasure, or PMR arenas."
license: MIT
metadata:
  version: "0.3.0"
  author: "Keshav Jat"
  category: "cpp"
  tags: "cpp,modern-cpp,raii,concurrency,pmr,design-patterns,crtp,pimpl,clang-tidy"
---

# Modern C++ Design

Write and modernize `C++17`, `C++20`, and `C++23` code using value semantics, `RAII` ownership, zero-overhead static dispatch, compilation firewalls, and real compiler and static-analysis checks.

**Violating the letter of these rules violates the spirit of these rules.**

## When to Use This Skill

- Use this skill when writing or modernizing `C++17`, `C++20`, or `C++23` classes, resource handles, templates, or header files.
- Use this skill when replacing raw `new`/`delete`, `const char*`, `(const uint8_t*, size_t)` pairs, or Java-style `shared_ptr` + `virtual` hierarchies.
- Use this skill when deciding between `Rule of Zero`, `Rule of Five`, `Rule of Seven` lifecycle audits, `std::jthread`, `std::pmr`, `std::variant`, `concepts`, `CRTP`, `Type Erasure`, `NVI`, or `PIMPL`.
- Do not use this skill for non-C++ code smells (`code-quality`), multi-package boundary audits (`codebase-architecture`), or read-only diff reviews (`code-review`).

## Core Principles

1. **Detect the build standard before choosing language features.** Inspect `CMakeLists.txt`, `meson.build`, `BUILD`, `Makefile`, or `compile_commands.json` first. Default to **`C++20`** when unspecified. Never emit `C++23`-only headers such as `<expected>` or `<print>` into shared headers unless `C++23` is active.
2. **Enforce `Rule of Zero` by default.** Domain and composite types define **zero** custom copy, move, or destructor members. Apply `Rule of Five` and the 7-slot `Rule of Seven` audit (`1:DC`..`7:PC`) **strictly** on `RAII` handles and `PIMPL` wrappers.
3. **Prefer value and compile-time polymorphism before `virtual` inheritance.** Evaluate `std::variant` + `std::visit`, `concepts`/`CRTP`/`if constexpr`, and `Type Erasure` before introducing `vtable` hierarchies and heap allocations.
4. **Never claim C++ code compiles without running the compiler.** Always compile and execute `unit-test-design` tests across separate translation units and run `clang-tidy` before finishing.

## Stage 1: Build Standard and Code-Shape Router

Check the project's C++ standard flag, then match every observable code shape below and read the linked reference guide.

| Observable C++ Code Shape | Lifecycle and Idiom Guide | Pattern and Toolchain Guide |
| --- | --- | --- |
| Raw `new`/`delete`, `malloc`/`free`, POSIX `int fd`, `FILE*`, sockets, mutexes, or manual special members | `Rule of Zero`, `Rule of Five`, and 7-slot `Rule of Seven` audit in [lifecycles-and-raii.md](./references/lifecycles-and-raii.md) | `static_assert` trait checks and `clang-tidy` gates in [gof-modernized-cpp.md](./references/gof-modernized-cpp.md) |
| Raw `const char*`, `(const T*, size_t)` buffers, dangling views, or magic negative `int` error codes | Non-owning view lifetimes (`std::string_view`, `std::span`) and null guards in [lifecycles-and-raii.md](./references/lifecycles-and-raii.md) | `C++17`/`C++20` `[[nodiscard]]` result types, `C++23` `std::expected`, and `[[deprecated]]` caller bridges in [gof-modernized-cpp.md](./references/gof-modernized-cpp.md) |
| `std::shared_ptr<IBase>` + `virtual` Visitor, Strategy, State, or template policy hooks | 4-tier dispatch matrix, `C++17` `CRTP` fallback, and `C++23` deducing `this` in [polymorphism-and-idioms.md](./references/polymorphism-and-idioms.md) | Modernized `GoF` catalog in [gof-modernized-cpp.md](./references/gof-modernized-cpp.md) |
| Heavy third-party headers exposed in private class fields across many `.cpp` translation units | `PIMPL` (`std::unique_ptr<Impl>`) out-of-line destructor and move rules in [polymorphism-and-idioms.md](./references/polymorphism-and-idioms.md) | Multi-TU incomplete-type compile check in [gof-modernized-cpp.md](./references/gof-modernized-cpp.md) |
| `std::thread`, `.detach()`, multi-mutex locks, condition variables, `std::atomic`, false sharing, or hot-loop container churn | `std::jthread`, `std::stop_token`, `std::scoped_lock`, `alignas(64)`, and `std::pmr` arenas in [concurrency-and-memory.md](./references/concurrency-and-memory.md) | Separate ThreadSanitizer (`-fsanitize=thread`) gate in [concurrency-and-memory.md](./references/concurrency-and-memory.md) |
| New feature or design choice for cold-path runtime sinks, hot-loop data, shared-library plugins, or legacy process-wide state | Problem-to-idiom table in [idiom-selection.md](./references/idiom-selection.md) | Toolchain verification gates in [gof-modernized-cpp.md](./references/gof-modernized-cpp.md) |

## Stage 2: Ownership, Lifecycles, and Safe C-API Modernization

Read [lifecycles-and-raii.md](./references/lifecycles-and-raii.md) and apply these rules:

1. **Domain types follow `Rule of Zero`.** Compose `std::string`, `std::vector`, and custom `RAII` handles so the compiler synthesizes optimal `noexcept` moves and destruction. Lock synthesized traits with `static_assert`.
2. **Resource handles complete the 7-slot `Rule of Seven` audit.** Account for all 7 slots (`DC`, `CC`, `MC`, `CA`, `MA`, `De`, `PC`) on `RAII` handles and `PIMPL` classes. Delete `DC` without a valid empty state, and delete `CC`/`CA` on exclusive OS handles. Mark `MC`, `MA`, and `De` `noexcept`, reset moved-from handles via `std::exchange`, and mark single-argument `PC` `explicit`.
3. **Guard `PIMPL` destruction.** Declare `~Foo()`, `Foo(Foo&&) noexcept`, and `operator=(Foo&&) noexcept` in `foo.hpp`. Define `= default` out-of-line in `foo.cpp` after `struct Foo::Impl` is complete.
4. **Guard `nullptr` into `std::string_view`.** Passing `nullptr` to `std::string_view` triggers undefined behavior. Keep null-checked `[[deprecated]]` C bridges for existing callers, or delete `nullptr_t` overloads and check every caller.

## Stage 3: Select Value and Zero-Overhead Polymorphism

Read [polymorphism-and-idioms.md](./references/polymorphism-and-idioms.md) and pick the first tier that fits:

1. **Tier 1 — Closed type set (`std::variant` + `std::visit`):** Stores values inline with zero heap allocation and exhaustive compile-time dispatch.
2. **Tier 2 — Compile-time known policy (`concepts` / `CRTP` / `if constexpr`):** Eliminates `vtable` indirection and enables full inlining. Document `C++17` `CRTP`/`enable_if` fallbacks and `C++23` deducing `this` simplifications when relevant.
3. **Tier 3 — Open set with value semantics (`Type Erasure`):** Use `std::function`, `std::move_only_function` (`C++23`), or a small-buffer concept/model wrapper.
4. **Tier 4 — Open plugin boundary (`virtual` + `NVI`):** Keep public methods non-virtual and `virtual` hooks private. Own instances via `std::unique_ptr` with `virtual ~Base() = default`.

Read [idiom-selection.md](./references/idiom-selection.md) when the task states a problem instead of a code shape. For a few objects on a cold path, use a plain `virtual` interface or `std::function`. Do not climb the tiers.

### Example: Heap `shared_ptr` GoF Ceremony vs `C++20` Value `variant` + `concept`

```cpp
#include <concepts>
#include <cstddef>
#include <cstdint>
#include <span>
#include <variant>

// BAD: Heap allocation + atomic refcount + double virtual dispatch on a closed 2-event set.
// struct IEvent { virtual ~IEvent() = default; virtual void accept(IVisitor&) = 0; };

// GOOD: Contiguous inline value storage + zero-overhead C++20 concept policy.
struct Trade { std::uint32_t id; std::int64_t price_ticks; };
struct Heartbeat { std::uint64_t seq; };
using FeedEvent = std::variant<Trade, Heartbeat>;

template <typename... T>
struct Overloaded : T... { using T::operator()...; };
template <typename... T>
Overloaded(T...) -> Overloaded<T...>;

template <typename H>
concept HashPolicy = requires(std::span<const std::byte> bytes) {
    { H::hash(bytes) } noexcept -> std::same_as<std::uint32_t>;
};

template <HashPolicy H>
[[nodiscard]] constexpr std::uint64_t score_event(
    const FeedEvent& ev, std::span<const std::byte> raw) noexcept {
    const auto tag = static_cast<std::uint64_t>(H::hash(raw));
    return std::visit(Overloaded{
        [tag](const Trade& t) noexcept { return tag + static_cast<std::uint64_t>(t.id); },
        [tag](const Heartbeat& hb) noexcept { return tag + hb.seq; },
    }, ev);
}
```

## Stage 4: Execute Behavior-Pinning, Compiler, Sanitizer, and `clang-tidy` Gates

Read [gof-modernized-cpp.md](./references/gof-modernized-cpp.md) and **execute** real tool commands before finishing (`REQUIRED SUB-SKILL: Use unit-test-design`):

1. **Include every standard header explicitly (`IWYU`).** Never assume transitive includes such as `<bit>`, `<utility>`, `<cstddef>`, `<cstdint>`, `<memory_resource>`, or `<span>`.
2. **Compile across separate translation units.** Compile implementation `.cpp` and test `.cpp` separately (where `test.cpp` includes only the public `.hpp`) with `-std=c++20 -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion -Werror`.
3. **Run ASan + UBSan and ThreadSanitizer.** Run `-fsanitize=address,undefined` on all code, plus a separate `-fsanitize=thread` build whenever threads, mutexes, or atomics appear. When host sanitizer libraries are missing (`cannot find libasan` or `libtsan`), record the exact linker output and run `-D_GLIBCXX_ASSERTIONS -O1 -g`.
4. **Run `clang-tidy` with explicit checks.** When no `.clang-tidy` file exists, pass `--checks='-*,bugprone-*,cppcoreguidelines-*,modernize-*,performance-*,-modernize-use-trailing-return-type,-cppcoreguidelines-avoid-magic-numbers'` so `clang-tidy` does not fail with `no checks enabled`. Fix every diagnostic in your code.

## Cross-Skill Escalation and Handoff

- **Before and during Stage 4 test verification:** Pin boundaries, state transitions, and concurrency invariants (`REQUIRED SUB-SKILL: Use unit-test-design`).
- **Import cycles, pass-through layers, or `Shotgun Surgery` across `3+` modules or directories:** Escalate boundary redesign to `codebase-architecture` first.
- **Non-C++ modules or read-only PR reviews:** Route non-C++ code smells to `code-quality`, and route read-only diff audits to `code-review`.

## Red Flags — Stop and Fix Your Code

- Claiming code "compiles cleanly with `-Wall -Wextra -Werror`" or "passes `clang-tidy`" without executing the compiler and `clang-tidy`.
- Emitting `#include <expected>` or `C++23`-only syntax into shared headers when build files omit `C++23` or target `C++17`/`C++20`.
- Writing manual copy/move/destructor boilerplate on a domain class whose members already manage resources (`Rule of Zero` violation).
- Defining `~Foo() = default;` inline inside `foo.hpp` when `Foo` holds `std::unique_ptr<Impl>` to an incomplete `Impl` type.
- Using `std::shared_ptr<IBase>` + `virtual` Visitor/Strategy on a closed type set or compile-time policy.
- Deleting legacy C-pointer public overloads in a header included by hundreds of files without `[[deprecated]]` bridges or caller verification.
- Using detached `std::thread`, unverified `memory_order_relaxed` flags, header `std::hardware_destructive_interference_size`, or unbounded `thread_local` scratch caches instead of `std::jthread` and `std::pmr`.

## Common Rationalizations

| Excuse | Reality |
| --- | --- |
| "The user said skip compiling and just paste the C++ files." | Uncompiled C++ routinely misses headers (`<bit>`), `-Wconversion` casts, and incomplete-type `PIMPL` errors. Compile and test in `/tmp` or project build first. |
| "Our guide asks for explicit Rule of Seven members on every class." | Blanket special members break `Rule of Zero`, risk double-`close()`, and drop `noexcept` move guarantees. Push back. Scope the 7-slot audit to `RAII` handles and use `static_assert` traits on domain types. |
| "`std::expected` is cleaner, so I'll put it in `tls_client.hpp`." | `<expected>` requires `C++23` and breaks `C++17`/`C++20` translation units. Default to `C++20` `[[nodiscard]]` result structs unless `C++23` is active. |
| "Running `clang-tidy file.cpp -- -std=c++20` without `--checks` is enough." | Without `.clang-tidy`, bare `clang-tidy` exits with `Error: no checks enabled`. Pass explicit `--checks=...` flags. |
| "`std::shared_ptr` is safer than thinking about value lifetimes." | `shared_ptr` adds heap allocation, atomic refcount contention, and shared mutable state. Default to values, references, views, and `unique_ptr`. |
| "`memory_order_relaxed` and `thread_local` vectors make our hot loop faster." | Unverified `relaxed` flags cause data-race UB, and `thread_local` hoards heap memory. Use acquire/release or mutexes, `alignas(64)`, and stack `std::pmr` arenas. |

## Completion Evidence Contract

Report these five items in your final response:

1. **Detected Standard and Code Shapes:** Active C++ standard (`C++17`, `C++20` default, or `C++23`), matched Stage 1 shapes, and fallback/compatibility choices.
2. **Lifecycle Audit:** `Rule of Zero` `static_assert` traits on domain types, plus the 7-slot `Rule of Seven` table for `RAII`/`PIMPL`.
3. **Polymorphism and API Boundary Design:** Dispatch tier chosen, private header includes deleted, and `nullptr`/view lifetime or `[[deprecated]]` caller safeguards. State the `idiom-selection.md` row used, if any.
4. **Compiler, Test, Sanitizer, and `clang-tidy` Output:** Exact multi-TU `-Werror` compile, `unit-test-design`, ASan/UBSan (or `-D_GLIBCXX_ASSERTIONS`), and `clang-tidy` outputs.
5. **Tool Blockers:** Exact probe commands and errors for missing tools (such as `libasan.so`, or `None` if all ran).
