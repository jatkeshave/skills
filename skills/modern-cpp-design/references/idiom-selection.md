# Problem-to-Idiom Selection Guide

Use this guide when a C++ task states a design problem rather than an existing code smell. Match the observable problem below before choosing a polymorphism tier.

## 1. Problem-to-Idiom Table

| Observable Problem | Default Idiom | Fallback or Prerequisite | Do Not Pick |
| --- | --- | --- | --- |
| Few objects on a cold path with a runtime choice | Plain `virtual` interface (`std::ostream&` or `NVI` base) or `std::function` | `std::unique_ptr<Base>` when the caller owns a heap sink | `std::variant` + `Overloaded`, `DOD`, `Type Erasure` triad, or `CRTP` |
| Many objects of few types in a hot loop | Per-type `std::vector<T>` columns (`DOD` / `SoA`) after a profile proves a cache or dispatch bottleneck | Keep `virtual` or `std::variant` until a profile proves the bottleneck, and state the profile step | `DOD` or `SoA` without a profile gate |
| Load implementations from shared libraries at runtime | `extern "C"` create and destroy pair + `std::unique_ptr` with a custom deleter | Destroy the plugin object in the plugin module before unloading the library handle | `delete` across module boundaries, raw handle classes, or C++ symbols in the `ABI` |
| One process-wide instance is unavoidable in legacy code | Function-local static (`Meyers`) in immortal storage (`NoDestroy`) + an explicit plan to inject `const T&` | Add `const T&` overloads first so new and touched callers migrate off the global accessor | Raw `new` globals, non-immortal statics with `atexit` order risk, or a permanent singleton |

## 2. Cold-Path Simplicity Exit

Do not climb the 4-tier dispatch matrix for cold-path configuration choices such as a CLI logger that writes 50 lines per run. Use an existing base such as `std::ostream&` or a small `NVI` `virtual` interface owned by `std::unique_ptr`.

```cpp
// std: c++17
#include <cstddef>
#include <fstream>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>

class Logger {
public:
    static Logger to_stderr() noexcept { return Logger{std::cerr, nullptr}; }

    static Logger to_file(const std::string& path) {
        auto file = std::make_unique<std::ofstream>(path, std::ios::app);
        if (!file->is_open()) {
            throw std::runtime_error("cannot open log file");
        }
        auto& stream = *file;
        return Logger{stream, std::move(file)};
    }

    void log(std::string_view line) { (*out_) << line << '\n'; }
    void log(std::nullptr_t) = delete;

private:
    Logger(std::ostream& out, std::unique_ptr<std::ofstream> owned) noexcept
        : owned_(std::move(owned)), out_(&out) {}

    std::unique_ptr<std::ofstream> owned_;
    std::ostream* out_;
};
```

## 3. Process-Wide Static Fix and Injection Plan

When frozen legacy signatures prevent immediate `const T&` injection from `main`, replace a raw global pointer with a thread-safe function-local static inside aligned storage that skips destruction at `atexit`. Pair the fix with a `const T&` overload and state the migration plan to dependency injection.

```cpp
// std: c++17
#include <array>
#include <cstddef>
#include <cstdint>
#include <new>
#include <utility>

struct AppConfig {
    std::uint32_t timeout_ms{2500};
};

template <typename T>
class NoDestroy {
public:
    template <typename... Args>
    explicit NoDestroy(std::in_place_t /*tag*/, Args&&... args)
        : ptr_(::new (static_cast<void*>(storage_.data())) T(std::forward<Args>(args)...)) {}
    NoDestroy() = delete;
    NoDestroy(const NoDestroy&) = delete;
    NoDestroy& operator=(const NoDestroy&) = delete;
    NoDestroy(NoDestroy&&) = delete;
    NoDestroy& operator=(NoDestroy&&) = delete;
    ~NoDestroy() = default;
    [[nodiscard]] const T& get() const noexcept { return *ptr_; }

private:
    alignas(T) std::array<std::byte, sizeof(T)> storage_{};
    const T* ptr_;
};

[[nodiscard]] inline const AppConfig& global_config() {
    static const NoDestroy<AppConfig> instance{std::in_place};
    return instance.get();
}

// Migration target: new callers inject const AppConfig& from main().
[[nodiscard]] inline std::uint32_t effective_timeout(const AppConfig& cfg) noexcept {
    return cfg.timeout_ms;
}
```

## 4. Plugin ABI Boundary

C++ `vtable` layouts, exceptions, and allocators vary across compiler versions. Export a versioned `extern "C"` function table with `create` and `destroy` callbacks. Hold the library and opaque context in separate `std::unique_ptr` members so `ctx` destroys before `lib` unloads, even if `create` returns `nullptr`.

```cpp
// std: c++17
#include <cstdint>
#include <memory>

extern "C" {
struct CodecCtx;

struct CodecApiV1 {
    std::uint32_t abi_version;
    const char* name;
    CodecCtx* (*create)() noexcept;
    void (*destroy)(CodecCtx*) noexcept;
};
}

using CloseLibFn = void (*)(void*) noexcept;

struct LibDeleter {
    CloseLibFn close_lib{nullptr};
    void operator()(void* lib) const noexcept {
        if (close_lib != nullptr) {
            close_lib(lib);
        }
    }
};
using LibHandle = std::unique_ptr<void, LibDeleter>;

struct CodecDeleter {
    void (*destroy)(CodecCtx*) noexcept {nullptr};
    void operator()(CodecCtx* ctx) const noexcept {
        if (destroy != nullptr) {
            destroy(ctx);
        }
    }
};
using CodecHandle = std::unique_ptr<CodecCtx, CodecDeleter>;

struct LoadedCodec {
    LibHandle lib;    // Declared 1st -> unloaded 2nd (also unloads if ctx is nullptr).
    CodecHandle ctx;  // Declared 2nd -> destroyed inside plugin 1st.
};
```
