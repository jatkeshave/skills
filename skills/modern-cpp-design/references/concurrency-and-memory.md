# Concurrency, Cooperative Cancellation, Memory Ordering, and Low-Latency Arenas

Use this guide whenever `C++17`, `C++20`, or `C++23` code spawns threads, coordinates mutexes or condition variables, shares `std::atomic` state, pads contended cache lines, or allocates temporary containers on hot paths.

## 1. Cooperative Cancellation (`C++20` `std::jthread` vs `C++17` Scoped Worker)

Never call `.detach()` on a worker thread referencing object members, and never poll an unguarded `std::atomic<bool>` with `sleep_for` loops.

### Primary (`C++20` `std::jthread` + `std::stop_token` + `std::stop_callback`)

1. **Declare `std::jthread` as the final data member** of the owning class (`Rule of Zero`). C++ destroys members in reverse declaration order, so `~jthread()` calls `request_stop()` and `join()` **before** sibling mutexes, condition variables, or queues are destroyed.
2. **Wait via `std::condition_variable_any::wait(lock, stoken, pred)`.** Unlock the mutex **before** calling `notify_one()` / `notify_all()` to avoid waking the worker straight into a held lock.
3. **Bridge blocking OS handles with `std::stop_callback`.** Register a stack-scoped `std::stop_callback` inside the worker to interrupt blocking `::poll`, socket `::shutdown`, or timer waits the instant stop is requested.

```cpp
// std: c++20
#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <deque>
#include <memory>
#include <mutex>
#include <stop_token>
#include <string>
#include <thread>
#include <utility>

class AsyncBatchSink {
public:
    using CancelHook = void (*)() noexcept;

    explicit AsyncBatchSink(CancelHook on_stop = nullptr)
        : on_stop_(on_stop),
          worker_([this](const std::stop_token& stoken) { run_loop(stoken); }) {}

    void submit(std::unique_ptr<std::string> payload) {
        if (!payload) {
            return;
        }
        {
            std::scoped_lock lock{mtx_};
            inbox_.push_back(std::move(payload));
        }
        cv_.notify_one();
    }

    [[nodiscard]] std::uint64_t drained_count() const noexcept {
        return drained_.load(std::memory_order_acquire);
    }

private:
    void run_loop(const std::stop_token& stoken) {
        std::stop_callback wake_external{stoken, [hook = on_stop_]() noexcept {
            if (hook != nullptr) {
                hook();
            }
        }};
        std::deque<std::unique_ptr<std::string>> batch;
        while (true) {
            {
                std::unique_lock<std::mutex> lock{mtx_};
                const bool has_work = cv_.wait(lock, stoken, [this]() noexcept {
                    return !inbox_.empty();
                });
                if (!has_work && inbox_.empty()) {
                    return;
                }
                batch.swap(inbox_);
            }
            drained_.fetch_add(batch.size(), std::memory_order_release);
            batch.clear();
        }
    }

    CancelHook on_stop_{nullptr};
    mutable std::mutex mtx_;
    std::condition_variable_any cv_;
    std::deque<std::unique_ptr<std::string>> inbox_;
    std::atomic<std::uint64_t> drained_{0};
    std::jthread worker_;  // Declared last -> requests stop and joins first!
};
```

### `C++17` Fallback (`std::thread` + `std::condition_variable` Predicate)

When `CMakeLists.txt` pins `C++17` (`std::jthread` and `<stop_token>` unavailable):

- Guard `bool stopping_{false}` under the **same** `std::mutex` as the work queue (an atomic `stopping_` flag checked outside the mutex still races with `cv_.wait` and loses wakeups!).
- Keep `std::thread worker_` as the **final** member, delete copy and move operations (since `this` is bound by the running thread), set `stopping_ = true` under `std::scoped_lock`, call `cv_.notify_all()`, and `join()` inside `~Worker() noexcept`.

```cpp
// std: c++17
#include <condition_variable>
#include <cstddef>
#include <deque>
#include <mutex>
#include <string>
#include <thread>
#include <utility>

class Cpp17Worker {
public:
    Cpp17Worker() : worker_(&Cpp17Worker::run_loop, this) {}
    Cpp17Worker(const Cpp17Worker&) = delete;
    Cpp17Worker& operator=(const Cpp17Worker&) = delete;
    Cpp17Worker(Cpp17Worker&&) = delete;
    Cpp17Worker& operator=(Cpp17Worker&&) = delete;

    ~Cpp17Worker() noexcept {
        {
            std::scoped_lock lock{mtx_};
            stopping_ = true;
        }
        cv_.notify_all();
        if (worker_.joinable()) {
            worker_.join();
        }
    }

    void push(std::string item) {
        {
            std::scoped_lock lock{mtx_};
            queue_.push_back(std::move(item));
        }
        cv_.notify_one();
    }

private:
    void run_loop() {
        while (true) {
            std::unique_lock<std::mutex> lock{mtx_};
            cv_.wait(lock, [this]() noexcept { return stopping_ || !queue_.empty(); });
            if (queue_.empty() && stopping_) {
                return;
            }
            queue_.pop_front();
        }
    }

    std::mutex mtx_;
    std::condition_variable cv_;
    std::deque<std::string> queue_;
    bool stopping_{false};
    std::thread worker_;
};
```

## 2. Multi-Mutex Deadlock Avoidance and Shared-State Ownership

1. **Multi-Mutex Acquisition (`std::scoped_lock`):** Never lock two `std::mutex` instances sequentially (`lock_guard lk1(a); lock_guard lk2(b);`), which deadlocks under concurrent `f(a, b)` and `f(b, a)` calls. Guard self-aliasing first (`if (&a == &b) return ...;`), then acquire all locks atomically with `std::scoped_lock lock{a.mtx, b.mtx};`.
2. **Message Passing Over Shared Mutable State (`std::unique_ptr` vs `std::shared_ptr`):** Never wrap single-consumer queue payloads in `std::shared_ptr<T>`. Every enqueue/dequeue or copy bounces an atomic reference-count cache line across cores. Move `T` by value (ring buffer / `std::deque<T>`) or transfer exclusive heap ownership via `std::unique_ptr<T>`. Reserve `std::shared_ptr<const T>` strictly for immutable snapshots read concurrently by multiple asynchronous lifetimes.

## 3. Memory Ordering, False Sharing, and `std::pmr` Hot-Path Arenas

### A. Atomic Memory Ordering Discipline

- **Default to `std::mutex` or `seq_cst`, and use `memory_order_release` / `memory_order_acquire` pairs** when an atomic index or flag publishes non-atomic payload memory from a producer thread to a consumer thread.
- **Ban unverified `memory_order_relaxed` synchronization flags:** `memory_order_relaxed` provides **zero** happens-before ordering for non-atomic fields (`shared_payload_ = x; ready_.store(true, relaxed)` is a C++ data-race UB bug!). Use `memory_order_relaxed` **only** for standalone monotonic telemetry counters (`rx_packets.fetch_add(1, std::memory_order_relaxed)`) that never gate access to other memory.

### B. False-Sharing Isolation (`alignas(64)` vs `-Werror=interference-size`)

- Placing independent producer-hot and consumer-hot `std::atomic` counters adjacent in one `struct` puts them on the same 64-byte cache line, causing core-to-core invalidation stalls.
- **GCC `-Werror=interference-size` Trap:** Using `alignas(std::hardware_destructive_interference_size)` inside a header fails `g++ -Wall -Wextra -Werror` because its value varies with `-mtune` / `-mcpu` flags and breaks public `ABI` layout stability.
- **Portable Rule:** Define an explicit project constant `inline constexpr std::size_t kCacheLineSize = 64;` and annotate independent contended members with `alignas(kCacheLineSize)`, verified via `static_assert(offsetof(Stats, consumer_count) >= kCacheLineSize)`.

### C. Hot-Path `std::pmr` Stack Arenas (`<memory_resource>`)

- Never allocate fresh heap node containers (`std::unordered_map`, `std::unordered_set`) on every hot-loop frame, and avoid unbounded `thread_local` containers that hoard peak heap memory forever.
- Back per-frame scratch maps, sets, or vectors with a stack `std::array<std::byte, N>` and `std::pmr::monotonic_buffer_resource` (`C++17` `<memory_resource>`): small frames do **zero** `malloc`/`free` calls, oversized bursts spill safely to upstream heap and release cleanly at scope exit, and zero state leaks across calls.

```cpp
// std: c++20
#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <memory_resource>
#include <mutex>
#include <span>
#include <string_view>
#include <unordered_set>

inline constexpr std::size_t kCacheLineSize = 64;

struct ContendedQueueStats {
    alignas(kCacheLineSize) std::atomic<std::uint64_t> producer_frames{0};
    alignas(kCacheLineSize) std::atomic<std::uint64_t> consumer_frames{0};
};
static_assert(offsetof(ContendedQueueStats, consumer_frames) >= kCacheLineSize);

struct LedgerBucket {
    std::mutex mtx;
    std::int64_t balance_cents{0};
};

[[nodiscard]] inline bool transfer_atomic(
    LedgerBucket& from, LedgerBucket& to, std::int64_t cents) {
    if (cents <= 0 || &from == &to) {
        return false;
    }
    std::scoped_lock lock{from.mtx, to.mtx};
    if (from.balance_cents < cents) {
        return false;
    }
    from.balance_cents -= cents;
    to.balance_cents += cents;
    return true;
}

[[nodiscard]] inline std::size_t count_distinct_frame_symbols(
    std::span<const std::string_view> symbols) {
    std::array<std::byte, 2048> arena_buf{};
    std::pmr::monotonic_buffer_resource arena{arena_buf.data(), arena_buf.size()};
    std::pmr::unordered_set<std::string_view> seen{&arena};
    seen.reserve(symbols.size());
    for (const std::string_view sym : symbols) {
        seen.insert(sym);
    }
    return seen.size();
}
```

## 4. ThreadSanitizer (`-fsanitize=thread`) Verification Gate

ASan and UBSan do **not** detect data races, lock-order inversions, or broken `memory_order_relaxed` visibility! Whenever touched C++ code uses threads, mutexes, condition variables, or `std::atomic`:

1. **Run a separate ThreadSanitizer binary build** (never combine `-fsanitize=thread` with `-fsanitize=address` in one compiler invocation — they are mutually exclusive):

   ```bash
   g++ -std=c++20 -O1 -g -fno-omit-frame-pointer -pthread \
     -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion -Werror \
     -fsanitize=thread \
     worker.cpp worker_test.cpp -o worker_tsan && ./worker_tsan
   ```

2. **Fallback When `libtsan` Is Missing on Host:** If the linker reports `cannot find libtsan` (or `libtsan.so`), record the exact linker output in `Tool Blockers` and run `-D_GLIBCXX_ASSERTIONS -O1 -g -pthread` (plus `-fsanitize=undefined -fsanitize-trap=undefined` if `libubsan.so` is also absent) against multi-thread `std::latch` stress and rapid teardown tests.
