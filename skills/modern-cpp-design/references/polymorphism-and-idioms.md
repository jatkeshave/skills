# Polymorphism Selection Matrix, CRTP/Concepts, Type Erasure, NVI, and PIMPL

Modern C++ separates **polymorphism** from **heap allocation and inheritance**. Pick the lowest-overhead mechanism that satisfies the extension requirement.

## 1. Four-Tier Polymorphism Decision Matrix

| Tier | Mechanism | Extension Axis | Heap / Indirection Cost | When to Pick |
| --- | --- | --- | --- | --- |
| **1** | **`std::variant<Ts...>` + `std::visit`** | Closed set of types, open set of operations | **Zero heap**, inline contiguous storage, jump-table / inlined switch, compile-time exhaustiveness | Domain events, AST nodes, protocol packets (`TradeTick`, `BookUpdate`, `Heartbeat`), state-machine states |
| **2** | **`C++20 concepts` + Templates / `if constexpr` / `CRTP`** (`C++23` deducing `this`) | Open set of types fixed at **compile time** | **Zero heap**, **zero `vtable`**, 100% inlineable and vectorizable | Hot-path policies (checksums, allocators, serializers, clocks), static mixins |
| **3** | **Type Erasure** (`std::function`, `std::move_only_function`, SBO concept/model wrapper) | Open set of **unrelated** types chosen at **runtime** with value semantics | Small-Buffer Optimization (`SBO`) avoids heap for small objects, with 1 function-pointer hop | Heterogeneous callbacks, commands, or duck-typed runtime plugins stored in homogeneous `std::vector<AnyTask>` without forcing a base class |
| **4** | **`virtual` behind Non-Virtual Interface (`NVI`) + `std::unique_ptr`** | Open set of subtypes loaded dynamically at **runtime / plugin ABI boundary** | Heap allocation (`unique_ptr`) + 1 `vtable` pointer hop | True long-lived service ports, shared-library plugins, or heterogeneous device drivers |

## 2. Static Polymorphism Across Standards (`C++17` / `C++20` / `C++23`)

When the caller selects a policy or mixin at compile time:

### Primary (`C++20` `concept` Policy — Cleanest & Zero-Overhead)

```cpp
#include <concepts>
#include <cstddef>
#include <cstdint>
#include <span>

template <typename P>
concept ChecksumPolicy = requires(std::span<const std::byte> frame) {
    { P::compute(frame) } noexcept -> std::same_as<std::uint32_t>;
};

template <ChecksumPolicy Policy>
class FrameRouter { /* ... */ };
```

### `C++17` Fallback (`CRTP` or `static_assert` Trait Check)

When `CMakeLists.txt` pins `CMAKE_CXX_STANDARD 17` (no `<concepts>` or `<span>`):

- Replace `std::span<const std::byte>` with a lightweight 2-field `ByteView { const std::uint8_t* data; std::size_t size; }` (or `gsl::span`).
- Constrain policies via **Curiously Recurring Template Pattern (`CRTP`)** with a private constructor + `friend Derived` (preventing accidental wrong-base inheritance bug `class B : public Base<A>`!):

```cpp
// std: c++17
#include <cstddef>
#include <cstdint>

template <typename Derived>
class ChecksumBase {
public:
    [[nodiscard]] std::uint32_t compute(const std::uint8_t* data, std::size_t len) const noexcept {
        return static_cast<const Derived&>(*this).compute_impl(data, len);
    }
private:
    ChecksumBase() = default;
    friend Derived;
};
```

### `C++23` Upgrade (Deducing `this` Eliminates `CRTP` Cast Boilerplate)

In `C++23`, explicit object parameters (`this const Self& self`) replace `static_cast<const Derived&>(*this)` inside mixin bases without `friend Derived` boilerplate. For cold-path, hot-loop, and plugin boundary choices, see [idiom-selection.md](./idiom-selection.md).

```cpp
// std: c++23
#include <cstddef>
#include <cstdint>

class ChecksumBase {
public:
    template <typename Self>
    [[nodiscard]] std::uint32_t compute(
        this const Self& self, const std::uint8_t* data, std::size_t len) noexcept {
        return self.compute_impl(data, len);
    }
};
```

## 3. Non-Virtual Interface (`NVI`) for Open Runtime Hierarchies

When Tier 4 (`virtual`) is genuinely required:

1. Keep **public methods non-virtual** so base classes enforce preconditions, postconditions, instrumentation, or locking in one place.
2. Make **`virtual` customization hooks `private` (or `protected`)** (`do_send(...)`).
3. Always provide `virtual ~Base() = default;` (or `protected` non-virtual destructor if deletion through `Base*` is forbidden).
4. Mark every derived override `override` (never redundant `virtual` + `override`).

## 4. `PIMPL` Compilation Firewall (`std::unique_ptr<Impl>`)

Use `PIMPL` when private data members pull heavy third-party or OS headers (`<openssl/ssl.h>`, `<windows.h>`, `<grpc++/grpc++.h>`) into a widely included `.hpp` file, or when preserving binary `ABI` stability.

### Mandatory Out-of-Line Special-Member Rule

`std::unique_ptr<Impl>` instantiates `std::default_delete<Impl>::operator()`, which executes `static_assert(sizeof(Impl) > 0)` wherever `~TlsClient()`, `TlsClient(TlsClient&&)`, or `operator=(TlsClient&&)` is **defined**!

- **WRONG (Fails to compile in every caller `.cpp` that includes only `tls_client.hpp`):**
  Omitting `~TlsClient();` in `tls_client.hpp` (compiler implicitly defines inline `~TlsClient()` at the caller's call site while `Impl` is incomplete!) or writing `~TlsClient() = default;` inside `tls_client.hpp`.
- **RIGHT:**

  1. In `tls_client.hpp`: Forward-declare `struct Impl;`, hold `std::unique_ptr<Impl> impl_;`, and **declare** `~TlsClient() noexcept;`, `TlsClient(TlsClient&&) noexcept;`, and `TlsClient& operator=(TlsClient&&) noexcept;` **without bodies**.
  2. In `tls_client.cpp`: Define `struct TlsClient::Impl { ... };` completely **first**, then define:

     ```cpp
     // snippet-only: out-of-line PIMPL special members in .cpp
     TlsClient::~TlsClient() noexcept = default;
     TlsClient::TlsClient(TlsClient&&) noexcept = default;
     TlsClient& TlsClient::operator=(TlsClient&&) noexcept = default;
     ```

  3. **Guard moved-from `PIMPL` state:** After `TlsClient b{std::move(a)};`, `a.impl_` is **`nullptr`**. Every public method on `TlsClient` (`connect()`, `send_frame()`, `is_connected()`) must check `if (!impl_)` and return a clean moved-from error/false rather than dereferencing `nullptr`!
  4. **Check Incomplete-Type Isolation Across Two `.cpp` Translation Units:** Compile `tls_client.cpp` and `tls_client_test.cpp` (which includes **only** `"tls_client.hpp"`) separately. This proves callers never require `sizeof(Impl)`.
