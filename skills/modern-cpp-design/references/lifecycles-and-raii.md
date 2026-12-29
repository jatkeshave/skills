# Lifecycles, RAII Ownership, and the Scoped Rule of Seven Audit

Use this guide to design leak-free, exception-safe, zero-overhead C++ types by combining C++ Core Guidelines **`Rule of Zero` (`C.20`)** with a strict **7-slot `Rule of Seven` lifecycle audit** (`MarioGalindoQ/Modern-CPP-Design-Patterns`) on low-level `RAII` handles.

## 1. Rule of Zero Default (`C.20`) vs Scoped Rule of Five/Seven (`C.21`)

Never write custom destructors, copy constructors, move constructors, or assignment operators on domain or application classes (`TelemetrySession`, `OrderBook`, `HttpClientConfig`).

- **Why:** Compose `std::string`, `std::vector`, `std::unique_ptr`, and single-resource `RAII` wrappers so the compiler generates memberwise `noexcept` moves and destruction. Adding a new data member later never goes stale in hand-written move constructors.
- **Making `Rule of Zero` Explicit in Headers:** When a team guide asks for explicit lifecycle visibility, add **compile-time `static_assert` trait declarations** beneath the `Rule of Zero` class. Never hand-write redundant special members:

```cpp
#include <memory>
#include <string>
#include <type_traits>
#include <utility>

class TelemetrySession {
public:
    explicit TelemetrySession(std::string id) noexcept
        : id_(std::move(id)) {}

private:
    std::string id_;
    std::unique_ptr<int> handle_{};
};

static_assert(!std::is_default_constructible_v<TelemetrySession>);
static_assert(!std::is_copy_constructible_v<TelemetrySession>);
static_assert(!std::is_copy_assignable_v<TelemetrySession>);
static_assert(std::is_nothrow_move_constructible_v<TelemetrySession>);
static_assert(std::is_nothrow_move_assignable_v<TelemetrySession>);
static_assert(std::is_nothrow_destructible_v<TelemetrySession>);
```

## 2. The 7-Slot `Rule of Seven` Audit (Strictly for RAII Handles & PIMPL)

When a class owns a raw handle (`POSIX int fd`, `SOCKET`, `FILE*`, `mmap` region, with named sentinel `static constexpr int kInvalidFd = -1;`) or `std::unique_ptr<Impl>`, audit all **seven** lifecycle functions explicitly:

| Slot | Code | Lifecycle Member | Rule for Exclusive OS / C Resource Handle | Rule for `PIMPL` (`std::unique_ptr<Impl>`) |
| --- | --- | --- | --- | --- |
| **1** | `DC` | Default Constructor (`T()`) | `= delete` if no valid empty state exists (`C.41`). Use `std::optional<T>` at call sites for deferred init | `= delete` unless a meaningful default domain instance exists (if supported, define in `.cpp`) |
| **2** | `CC` | Copy Constructor (`T(const T&)`) | `= delete` (never implicitly `dup()` a kernel descriptor inside copy. Expose explicit fallible `.duplicate()` if needed) | `= delete` for unique handles. Deep-copy `*other.impl_` in `.cpp` if value-copyable |
| **3** | `MC` | Move Constructor (`T(T&&) noexcept`) | Must be `noexcept`! Transfer via `std::exchange(other.fd_, kInvalidFd)` | Declare `T(T&&) noexcept;` in `.hpp` and define `= default;` **in `.cpp`** |
| **4** | `CA` | Copy Assignment (`operator=(const T&)`) | `= delete` | `= delete` (or Copy-and-Swap in `.cpp` if value-copyable) |
| **5** | `MA` | Move Assignment (`operator=(T&&) noexcept`) | Must be `noexcept` and **self-move safe**: `if (this != &other) { close(); fd_ = std::exchange(other.fd_, kInvalidFd); }` | Declare `T& operator=(T&&) noexcept;` in `.hpp` and define `= default;` **in `.cpp`** |
| **6** | `De` | Destructor (`~T() noexcept`) | Implicitly or explicitly `noexcept`. Releases handle if valid and **never** throws | Declare `~T();` in `.hpp` and define `~T() = default;` **in `.cpp`** after `Impl` is complete |
| **7** | `PC` | Parametric Constructor (`explicit T(...)`) | Mark `explicit` (`C.46`) and enforce valid invariant or throw/return factory error (`O_CLOEXEC` on POSIX FDs) | Mark `explicit` (even 2-arg constructors when implicit `{host, port}` conversion is undesirable). Allocate `std::make_unique<Impl>(...)` in `.cpp` |

### Why `noexcept` Move Is Non-Negotiable

`std::vector<T>` uses `std::move_if_noexcept` during buffer growth. If `T(T&&)` omits `noexcept`:

- Copyable `T` silently falls back to expensive deep copies on every `vector::push_back` reallocation.
- Move-only `T` fails to compile or loses strong exception guarantees.

Always assert `static_assert(std::is_nothrow_move_constructible_v<T> && std::is_nothrow_move_assignable_v<T>);`.

### POSIX File Descriptor Sharp Edges

1. Always pass `O_CLOEXEC` (`::open(..., flags | O_CLOEXEC, mode)`) and `F_DUPFD_CLOEXEC` so descriptors do not leak across `fork`/`exec`.
2. Retry `::open` on `errno == EINTR`, **but NEVER retry `::close(fd)` on `EINTR`**. On **Linux**, the kernel closes `fd` unconditionally before returning `EINTR`; under **POSIX.1-2008**, the state of `fd` after `EINTR` is left unspecified (POSIX.1-2024 introduces `posix_close()`). In both cases, retrying `::close(fd)` in a multithreaded process risks closing a recycled descriptor already assigned to another thread.
3. **Loop `::write` until all bytes drain:** `::write(fd, ptr, remaining)` may return a partial byte count (`0 < n < remaining`) on pipes, sockets, or signals. Advance `ptr += n` and `remaining -= static_cast<std::size_t>(n)` in a loop, retrying `-1` on `errno == EINTR` (and polling/handling `EAGAIN` on non-blocking descriptors) rather than wrapping a single `::write` call in `do/while (errno == EINTR)`.
4. Note for `clang-tidy`: `::open` and `::fcntl` are C variadic functions and trigger `cppcoreguidelines-pro-type-vararg`. Isolate the single syscall line with `// NOLINT(cppcoreguidelines-pro-type-vararg)` and an explanation, rather than disabling `cppcoreguidelines-*` globally.

## 3. Smart Pointers and Non-Owning Vocabulary Types

| Intent | Modern C++ Type | Anti-Pattern Replaced | Lifetime & UB Trap to Guard |
| --- | --- | --- | --- |
| Unique heap / polymorphic ownership | `std::unique_ptr<T>` (`std::make_unique<T>`) | Raw `new`/`delete`, owning `T*` | Never pass `std::unique_ptr<T>` unless transferring ownership. Pass `T&` or `const T&` to non-owning callees (`R.30`) |
| Shared ownership across asynchronous lifetimes | `std::shared_ptr<const T>` | Manual refcounting or leaked raw pointers | Never use `shared_ptr` out of laziness on single-owner hot paths (atomic refcount + heap overhead) |
| Read-only borrowed text | `std::string_view` | `const char*` or `const std::string&` (avoids temporary `std::string` allocation) | **1. `std::string_view(nullptr)` is UB!** Delete `nullptr_t` overloads (`f(std::nullptr_t) = delete;`) and guard runtime-null `const char*` in C bridges (`ptr ? std::string_view{ptr} : std::string_view{}`). **2.** Never store `std::string_view` as a class member outliving a temporary caller string—store `std::string` inside the owning class! |
| Contiguous borrowed byte or element slice | `std::span<const std::byte>` / `std::span<const std::uint8_t>` | `(const uint8_t* data, size_t len)` buffer pairs | `span` does not own backing memory. Do not return a `span` to a local stack array |
