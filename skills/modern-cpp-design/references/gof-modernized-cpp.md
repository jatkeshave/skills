# Modernized GoF Patterns, Error Contracts, and C++ Toolchain Gates

Inspired by `MarioGalindoQ/Modern-CPP-Design-Patterns` and C++ Core Guidelines, replace classic Java-style Gang of Four (`GoF`) boilerplate with idiomatic `C++17`, `C++20`, or `C++23` constructs. Check every deliverable with real compiler, sanitizer, and `clang-tidy` runs.

## 1. Classic GoF vs Modern C++ Idiomatic Replacements

| GoF Pattern | Legacy OOP Anti-Pattern in C++ | Idiomatic Modern C++ (`C++17` / `C++20` / `C++23`) |
| --- | --- | --- |
| **Visitor** | `IPacket::accept(IPacketVisitor&)` double `virtual` dispatch + heap `shared_ptr` | `std::variant<Ts...>` + `std::visit(Overloaded{[](const A&){}, ...}, v)` |
| **Strategy** | `std::shared_ptr<IStrategy>` with 1-method `virtual` interface | Compile-time: `C++20 concept` template parameter. Runtime: callable `std::function` / `std::move_only_function` (`C++23`) |
| **State** | Heap-allocated `IState*` subclasses mutating `Context*` raw pointer | `std::variant<Disconnected, Handshaking, Connected>` storing per-state fields inline, transitioned by pure state functions |
| **Factory Method** | Returning raw owning `Base*` (`new Derived()`) | Named static factory returning value `T`, `Result<T, Err>` / `std::expected<T, Err>`, or `std::unique_ptr<Base>` |
| **Builder** | 80-line mutable `FooBuilder` class with missing-field runtime bugs | `C++20`: designated initializers (`Config{.host = "x", .port = 443}`) + `Foo::create(Config)`. `C++17`: aggregate `Config` with default member initializers, set field by field, then `Foo::create(const Config&)`. Delete `Foo()` so no unconfigured object exists |
| **Decorator** | Deep `virtual` wrapper hierarchy forwarding 10 methods | Static mixin composition (`template <Service S> class LoggingDecorator`) or callable wrapper |
| **Command** | `ICommand` heap hierarchy | Value-type `std::variant` of command structs (for serializable/replayable logs) or move-only callable |
| **Observer** | Raw `std::vector<IObserver*>` prone to dangling pointer UAF | Value callbacks keyed by `SubscriptionToken` `RAII` guard (auto-unsubscribes on destruction) or `std::weak_ptr` |
| **Singleton** | Global mutable `Foo::instance()` hiding coupling and order-of-destruction bugs | **Avoid global mutable Singletons (`I.3`).** Pass explicit dependencies by reference (`Foo&` / `const Foo&`) from `main` / composition root |

For problems not in this table, read [idiom-selection.md](./idiom-selection.md).

## 2. Typed Error Contracts Across `C++17`, `C++20`, and `C++23`

Never introduce `<expected>` into a `C++17` or `C++20` header! Match the error mechanism to the detected standard and failure domain:

1. **`C++20` Default (Portable Zero-Dependency `[[nodiscard]]` Result or `enum class`):**

   ```cpp
   #include <cstdint>

   enum class TlsError : std::uint8_t {
       Ok = 0,
       EmptyHost,
       InvalidPort,
       NotConnected,
       MovedFrom,
   };

   struct [[nodiscard]] TlsStatus {
       TlsError error{TlsError::Ok};
       [[nodiscard]] constexpr bool ok() const noexcept { return error == TlsError::Ok; }
       [[nodiscard]] constexpr explicit operator bool() const noexcept { return ok(); }
   };
   ```

2. **`C++23` Active in Build Config:** Use `[[nodiscard]] std::expected<T, TlsError>` (`#include <expected>`).
3. **Constructor Invariants (`RAII` Handles):** Either expose a `[[nodiscard]] static Result<Channel> open(...) noexcept` factory (for no-exception / low-latency codebases) or throw `std::system_error` / `std::invalid_argument` so partially constructed zombie objects cannot exist (`C.41`).

## 3. Non-Breaking Migration of Widely Included Headers (`[[deprecated]]` Bridges)

When modernizing a header included by hundreds of existing `.cpp` files (for example, `TlsClient(const char*, uint16_t)` and `int send_frame(const uint8_t*, size_t)`):

1. **Add the modern typed primary API:**
   - `explicit TlsClient(std::string_view host, std::uint16_t port);`
   - `TlsClient(std::nullptr_t, std::uint16_t) = delete;` (catches literal `nullptr` at compile time!)
   - `[[nodiscard]] TlsStatus connect() noexcept;`
   - `[[nodiscard]] TlsStatus send_frame(std::span<const std::byte> frame) noexcept;` (plus `std::span<const std::uint8_t>` convenience overload if bytes are `uint8_t` at call sites).
2. **Preserve or offer `[[deprecated]]` C-style bridges until you migrate all callers** (and guard runtime-null `const char*` safely before constructing `std::string_view`!):

   ```cpp
   #include <cstddef>
   #include <cstdint>
   #include <span>
   #include <string_view>

   struct [[nodiscard]] TlsStatus {};

   class TlsClient {
   public:
       explicit TlsClient(std::string_view host, std::uint16_t port);
       TlsClient(std::nullptr_t, std::uint16_t) = delete;

       [[nodiscard]] TlsStatus send_frame(std::span<const std::byte> frame) noexcept;

       [[deprecated("Pass std::string_view instead of const char*")]]
       static TlsClient from_c_host(const char* host, std::uint16_t port) {
           return TlsClient{host != nullptr ? std::string_view{host} : std::string_view{}, port};
       }

       [[deprecated("Use send_frame(std::span<const std::byte>) returning TlsStatus")]]
       int send_frame(const std::uint8_t* data, std::size_t len) noexcept;
   };
   ```

   *(Watch overload resolution: `const char*` silently **wins over** `std::string_view` for string literals via standard array-to-pointer decay! Marking a `TlsClient(const char*, uint16_t)` constructor `[[deprecated]]` would fire deprecation warnings on every `"literal"` caller—prefer a named `[[deprecated]] static from_c_host` factory or an un-deprecated null-safe `const char*` delegating constructor!)*

## 4. Mandatory Tool-First C++ Verification Sequence

Always execute these real commands in the project build directory (or `/tmp/<scratch>` for standalone files) before reporting completion:

### Step 1: Probe Toolchain & Build Config

```bash
which g++ clang++ clang-tidy cmake ninja ctest || true
```

### Step 2: Multi-TU Strict Compilation + Sanitizer Probe

Always compile library `.cpp` and test `.cpp` as separate translation units to check header self-sufficiency (`IWYU`) and `PIMPL` incomplete-type rules:

```bash
# 1. Try ASan + UBSan first:
g++ -std=c++20 -O1 -g -fno-omit-frame-pointer \
  -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion -Werror \
  -fsanitize=address,undefined \
  lib.cpp lib_test.cpp -o lib_test && ./lib_test

# 2. Fallback ONLY if libasan/libubsan shared libraries are not installed on host:
g++ -std=c++20 -O1 -g -D_GLIBCXX_ASSERTIONS \
  -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion -Werror \
  lib.cpp lib_test.cpp -o lib_test && ./lib_test
```

### Step 3: `clang-tidy` Execution (With Explicit Checks When No `.clang-tidy` Exists)

```bash
clang-tidy lib.cpp lib_test.cpp \
  --checks='-*,bugprone-*,cppcoreguidelines-*,modernize-*,performance-*,-modernize-use-trailing-return-type,-cppcoreguidelines-avoid-magic-numbers' \
  --warnings-as-errors='*' \
  -- -std=c++20 -I.
```

Fix every warning reported on your code, such as uninitialized fields, missing `noexcept`, narrowing conversions, or missing `<bit>` and `<utility>` headers. Re-run until exit code `0`.
