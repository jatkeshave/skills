# Pragmatic SOLID, Object Design, and Design Patterns

Apply `SOLID` principles and Gang of Four (`GoF`) patterns to reduce coupling and cognitive load without introducing shallow wrapper sprawl or speculative ceremony.

## 1. Depth Over Ravioli Micro-Extraction

Rigid line-count dogma (such as "every function must be `<= 8` or `<= 10` lines") actively harms code quality when applied mechanically:

- **Shallow Extraction Anti-Pattern:** Splitting a cohesive 30-line state transition into five 6-line helpers that forward `(order, payload, audit_log, now)` forces readers to jump across five signatures to check ordering invariants while reducing zero complexity.
- **Deep Extraction Rule:** Extract a function or class **only** when:
  1. Its signature is meaningfully simpler than its body (fewer inputs, narrower types, clear postcondition).
  2. It isolates one distinct level of abstraction (for example, separating **wire parsing** from **pure domain transition**).
  3. It eliminates real duplication or isolates side effects (clock, network, filesystem, database) from pure policy.

## 2. Actionable SOLID Diagnostics

| Principle | Violation Symptom | Concrete Fix | Over-Application Trap to Avoid |
| --- | --- | --- | --- |
| **Single Responsibility (`SRP`)** | One module parses HTTP headers, computes tax discounts, and runs SQL `INSERT` queries (multiple actors/axes of change) | Separate **boundary parsing**, **pure domain calculation**, and **I/O persistence** | Splitting one cohesive domain calculation into 6 tiny classes that always change together |
| **Open/Closed (`OCP`)** | Adding every new tax code or rule requires editing 4 branching functions | Use a typed **Data/Rule Table** (for data-driven rates) or a narrow **Policy Callable/Interface** (when behavior truly varies across plugins) | Wrapping every simple function in an interface "in case it changes later" |
| **Liskov Substitution (`LSP`)** | Callers must inspect `isinstance(x, SpecialSub)` or catch unexpected `NotImplementedError` from subtypes | Replace broken inheritance with composition or narrow role protocols where every implementation honors all postconditions | Deep class hierarchies sharing mutable protected base state |
| **Interface Segregation (`ISP`)** | A consumer needing only `get_user(id)` depends on a 18-method `DatabaseManager` interface | Depend on a minimal consumer-owned `UserReader` protocol/callable | Creating 1-method interfaces for internal concrete classes with a single implementation |
| **Dependency Inversion (`DIP`)** | Core domain policy imports `requests`, `boto3`, `psycopg`, or `datetime.now()` directly | Pass parsed values (such as `now: datetime`) or inject a narrow domain port at the I/O boundary | Injecting abstract factories for pure in-memory domain value objects |

## 3. Object Design Rules (`Tell-Don't-Ask`, `Law of Demeter`, Value Objects)

1. **Value Objects First:** Wrap domain primitives with invariants (`MoneyCents`, `EmailAddress`, `SeatCount`, `TaxRegion`, `TrackingNumber`) into immutable (`frozen=True` / `readonly`) value types. Equality is structural, and construction guarantees validity.
2. **Tell-Don't-Ask:** Instead of querying `if order.state != "delivered": order.state = "in_transit"; order.tracking = t`, call `updated_order = order.dispatch(tracking, occurred_at)` so the domain object enforces its own state guards.
3. **Law of Demeter (Principle of Least Knowledge):** Pass a function the exact value it needs (`discount_policy: DiscountPolicy` or `subtotal_cents: int`), not an outer root graph (`account.org.billing.plan`).

## 4. Pragmatic GoF Pattern Selection Matrix

Use a `GoF` pattern **only** when its trigger condition holds today. Prefer the simpler alternative whenever variation is closed, data-only, or speculative.

| Problem Shape | Simpler First Choice (Prefer When Sufficient) | GoF Pattern (Use When Trigger Holds) | Trigger That Justifies the Pattern |
| --- | --- | --- | --- |
| Rates, multipliers, or constant rules keyed by region/tier | Immutable lookup `dict` / map or pure rule tuple table | **Strategy** (first-class function or protocol) | Algorithms differ in structure or external dependencies across 2+ real implementations |
| Constructing valid domain objects from messy inputs | Named classmethod constructors (`InvoiceRequest.from_mapping(...)`) | **Builder** or **Factory Method** | Multi-step staged assembly with complex cross-field defaults, or runtime subtype selection across open plugins |
| Integrating a clunky third-party SDK or legacy client | Thin module function translating inputs/outputs | **Adapter** / **Facade** | Isolating core domain code from an unstable external library across multiple operations |
| Lifecycle behavior changes completely per state (`Created`, `InTransit`, `Delivered`) | Tagged union / discriminated dataclasses + exhaustive `match` | **State** pattern | Open set of states with many polymorphic operations per state |
| Cross-cutting retry, metrics, or caching around an I/O port | Higher-order function wrapper | **Decorator** | Composing multiple optional wrappers dynamically around a shared multi-method port interface |
| Undoable operations, queued jobs, or audit-replayed mutations | Immutable event/intent dataclasses (`DispatchedEvent`) | **Command** | Queuing, serializing, retrying, or undoing heterogeneous actions uniformly |
| Reviewer requests `AbstractFactory` + `Strategy` for "future gRPC/Kafka next year" | **Push back:** keep transport decoding at the future inbound adapter edge and keep core domain pure | None (`YAGNI`) | Never add transport factories inside domain logic, and never build multi-class hierarchies for zero current implementations |
