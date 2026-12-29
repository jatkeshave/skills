# Async, I/O, and Production Reliability Smells

Classic object-oriented smell catalogs omit distributed-systems, concurrency, and I/O failure modes that trigger production outages, hung workers, and duplicate financial mutations. Scan every async, network, database, or filesystem function against all five rules below.

## 1. Five High-Blast-Radius Async & I/O Smells

| Reliability Smell | Observable Code Symptom | Surgical Fix | Guardrail |
| --- | --- | --- | --- |
| **1. Unbounded Concurrency Fan-Out** | `asyncio.gather(*(fetch(x) for x in items))`, `Promise.all(items.map(...))`, or spawning one thread/goroutine per input element without a cap | Bound concurrency with `asyncio.Semaphore(max_in_flight)` or a fixed worker pool (`asyncio.TaskGroup` / `ThreadPoolExecutor(max_workers=N)`) | Cancel in-flight sibling tasks cleanly on fatal failure or parent cancellation so orphan tasks never leak |
| **2. Missing Timeouts, Deadlines, & Cancellation** | Outbound HTTP, RPC, socket, or DB calls without explicit `timeout` / `asyncio.timeout(...)` / `context.WithTimeout`, or `except BaseException:` swallowing `asyncio.CancelledError` | Enforce an explicit per-request and/or overall deadline on every external I/O call, and re-raise `asyncio.CancelledError` immediately | Never use `except BaseException:` or bare `except:` around async `await` points |
| **3. Hidden `N+1` Query / RPC Loops** | `for item in items: row = await db.get_user(item.user_id)` inside a loop or comprehension | Deduplicate lookup IDs upfront and fetch in bounded chunks via batch endpoints (`await db.get_users_batch(chunk)`) | Chunk large batch `IN (...)` queries (for example, `500` IDs per query) so single batch payloads stay bounded |
| **4. Unsafe Retry Loops** | Retrying `POST` / mutating calls without an `idempotency_key`, retrying permanent `400`/`404`/`422` errors, using fixed `sleep(0.05)` delays, or sleeping after the final failed attempt | **1.** Require and pass a deterministic `idempotency_key` before retrying any non-idempotent mutation (or fail into reconciliation without retrying if the port lacks idempotency). **2.** Retry **only** transient faults (`408`, `429`, `5xx`, network timeouts). **3.** Use exponential backoff + jitter *between* attempts only | Never retry validation (`400`, `422`) or auth (`401`, `403`) errors, and never sleep after the last attempt |
| **5. `TOCTOU` (Time-of-Check to Time-of-Use) Races** | `if not marker.exists(): ... marker.write_text(...)`, `if key not in store:`, or `SELECT` followed by non-atomic `INSERT` / `UPDATE` across concurrent workers | Acquire state atomically at the storage/OS primitive (`os.open(path, os.O_CREAT \| os.O_EXCL)` + `os.replace`, `INSERT ... ON CONFLICT DO NOTHING`, or `UPDATE ... WHERE version = expected`) | Release uncommitted claim locks in `finally:` on failure so legitimate later retries can proceed |

## 2. Why Non-Idempotent Retries Still Double-Charge Behind a Local Lock

Holding a local file lock or in-process mutex prevents *two local workers* from starting simultaneously, **but it does NOT make a network retry safe**:

1. Attempt 1 sends `gateway.post_transfer(amount_cents=5000)` without an `idempotency_key`.
2. The remote payment server commits the $50.00 transfer, then a proxy timeout drops the HTTP response (`503` / `TimeoutError`).
3. Attempt 2 retries `gateway.post_transfer(amount_cents=5000)` without an `idempotency_key`, executing a **second** $50.00 transfer!

**Mandatory Rule:** Either pass an explicit `idempotency_key` (`payout_id`) through the outbound gateway port on every attempt, or—if the legacy gateway interface cannot accept an idempotency key—**do not auto-retry ambiguous post-send timeouts** (persist a `"pending_reconciliation"` state or surface the ambiguous error instead of re-sending blindly).

## 3. Reference Pattern: Bounded Async Fan-Out + Idempotent Jittered Retry + Atomic Claim

```python
from __future__ import annotations

import asyncio
import math
import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, Protocol, Sequence


class QuoteClient(Protocol):
    async def fetch_rate(self, currency: str) -> float: ...


async def fetch_rates_bounded(
    client: QuoteClient,
    currencies: Sequence[str],
    *,
    max_concurrency: int = 16,
    timeout_seconds: float = 2.0,
) -> dict[str, float]:
    if (
        isinstance(currencies, (str, bytes))
        or isinstance(max_concurrency, bool)
        or max_concurrency < 1
        or isinstance(timeout_seconds, bool)
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        raise ValueError("invalid fan-out policy or currencies sequence")
    unique_codes = tuple(dict.fromkeys(code.strip().upper() for code in currencies if code.strip()))
    semaphore = asyncio.Semaphore(max_concurrency)

    async def _fetch_one(code: str) -> tuple[str, float]:
        async with semaphore:
            async with asyncio.timeout(timeout_seconds):
                rate = await client.fetch_rate(code)
        if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not math.isfinite(rate) or rate <= 0:
            raise ValueError(f"invalid rate for {code}")
        return code, float(rate)

    async with asyncio.TaskGroup() as tg:
        tasks = [tg.create_task(_fetch_one(code)) for code in unique_codes]
    return dict(task.result() for task in tasks)


class HttpFault(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(f"{status_code}: {detail}")
        self.status_code = status_code
        self.detail = detail

    @property
    def is_transient(self) -> bool:
        return self.status_code in {408, 429} or 500 <= self.status_code <= 599


class IdempotentTransferPort(Protocol):
    def post_transfer(self, *, idempotency_key: str, amount_cents: int) -> str: ...


@contextmanager
def atomic_file_claim(lock_dir: Path, claim_id: str) -> Iterator[Path | None]:
    done_path = lock_dir / f"{claim_id}.done"
    claim_path = lock_dir / f"{claim_id}.claim"
    try:
        fd = os.open(claim_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        yield None
        return
    os.close(fd)
    committed = False
    try:
        if done_path.exists():
            yield None
            return
        yield claim_path
        committed = True
    finally:
        if not committed:
            claim_path.unlink(missing_ok=True)


def execute_idempotent_transfer(
    port: IdempotentTransferPort,
    lock_dir: Path,
    payout_id: str,
    amount_cents: int,
    *,
    max_attempts: int = 4,
    base_delay: float = 0.05,
    max_delay: float = 1.0,
    jitter_ratio: Callable[[], float] = lambda: 0.5,
    sleep_fn: Callable[[float], None] = lambda _: None,
) -> dict[str, str]:
    clean_id = payout_id.strip()
    if not clean_id or "/" in clean_id or ".." in clean_id or isinstance(amount_cents, bool) or amount_cents <= 0:
        raise ValueError("invalid payout_id or amount_cents")
    done_path = lock_dir / f"{clean_id}.done"
    with atomic_file_claim(lock_dir, clean_id) as claim_path:
        if claim_path is None:
            return {"status": "duplicate", "payout_id": clean_id}
        for attempt in range(max_attempts):
            try:
                tx_id = port.post_transfer(idempotency_key=clean_id, amount_cents=amount_cents)
                claim_path.write_text(tx_id, encoding="utf-8")
                os.replace(claim_path, done_path)
                return {"status": "sent", "tx_id": tx_id}
            except HttpFault as exc:
                if not exc.is_transient or attempt + 1 >= max_attempts:
                    raise
                cap = min(max_delay, base_delay * (2**attempt))
                sleep_fn(cap * max(0.0, min(1.0, jitter_ratio())))
    raise AssertionError("unreachable")


class _ReliabilityPatternSelfTest(unittest.TestCase):
    def test_idempotent_backoff_skips_422_and_deduplicates_claims(self) -> None:
        sleeps: list[float] = []
        calls: list[tuple[str, int]] = []

        class FakePort:
            def post_transfer(self, *, idempotency_key: str, amount_cents: int) -> str:
                calls.append((idempotency_key, amount_cents))
                if len(calls) < 3:
                    raise HttpFault(503, "gateway timeout")
                return "tx-99"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = execute_idempotent_transfer(
                FakePort(), root, "po-1", 2500, jitter_ratio=lambda: 1.0, sleep_fn=sleeps.append
            )
            dup = execute_idempotent_transfer(
                FakePort(), root, "po-1", 2500, jitter_ratio=lambda: 1.0, sleep_fn=sleeps.append
            )
            self.assertEqual(first, {"status": "sent", "tx_id": "tx-99"})
            self.assertEqual(dup, {"status": "duplicate", "payout_id": "po-1"})
            self.assertEqual(calls, [("po-1", 2500), ("po-1", 2500), ("po-1", 2500)])
            self.assertEqual(sleeps, [0.05, 0.10])

            bad_sleeps: list[float] = []
            bad_calls = 0

            class Permanent422Port:
                def post_transfer(self, *, idempotency_key: str, amount_cents: int) -> str:
                    nonlocal bad_calls
                    bad_calls += 1
                    if bad_calls == 1:
                        raise HttpFault(422, "unprocessable currency")
                    return f"tx-fixed-{idempotency_key}-{amount_cents}"

            port_422 = Permanent422Port()
            with self.assertRaises(HttpFault):
                execute_idempotent_transfer(
                    port_422, root, "po-422", 1000, sleep_fn=bad_sleeps.append
                )
            self.assertEqual(bad_calls, 1)
            self.assertEqual(bad_sleeps, [])
            recovered = execute_idempotent_transfer(
                port_422, root, "po-422", 1000, sleep_fn=bad_sleeps.append
            )
            self.assertEqual(recovered["status"], "sent")

            exhaust_sleeps: list[float] = []

            class Always503Port:
                def post_transfer(self, *, idempotency_key: str, amount_cents: int) -> str:
                    raise HttpFault(503, f"down-{idempotency_key}-{amount_cents}")

            with self.assertRaises(HttpFault):
                execute_idempotent_transfer(
                    Always503Port(),
                    root,
                    "po-503",
                    1000,
                    max_attempts=3,
                    jitter_ratio=lambda: 1.0,
                    sleep_fn=exhaust_sleeps.append,
                )
            self.assertEqual(exhaust_sleeps, [0.05, 0.10])

    def test_fetch_rates_bounded_deduplicates_and_rejects_non_finite_rates(self) -> None:
        class GoodClient:
            async def fetch_rate(self, currency: str) -> float:
                return {"USD": 1.0, "EUR": 0.92}[currency]

        rates = asyncio.run(fetch_rates_bounded(GoodClient(), [" usd ", "EUR", "USD"]))
        self.assertEqual(rates, {"USD": 1.0, "EUR": 0.92})

        for bad_rate in (float("nan"), float("inf"), float("-inf"), 0.0, -1.5, True):
            class BadClient:
                async def fetch_rate(self, currency: str) -> float:
                    return bad_rate  # type: ignore[return-value]

            with self.subTest(bad_rate=bad_rate), self.assertRaises(ExceptionGroup):
                asyncio.run(fetch_rates_bounded(BadClient(), ["USD"]))
```
