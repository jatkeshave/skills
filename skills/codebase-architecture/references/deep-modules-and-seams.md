# Deep Modules, Shallow Sprawl, and Seam Consolidation

Inspired by John Ousterhout's *A Philosophy of Software Design* and AI-navigable codebase architecture principles, use this guide to spot shallow module sprawl and consolidate leaked internals into deep modules.

## 1. Deep vs Shallow Module Rubric

Picture each module as a rectangle: the **top edge** is its public interface complexity, and the **area** is the implementation complexity hidden beneath it.

| Dimension | Shallow Module (Structural Friction) | Deep Module (High Leverage & AI-Navigable) |
| --- | --- | --- |
| **Interface-to-body ratio** | Signature, constructor wiring, and exported types are almost as big as the 15-line body | 1–3 public entry points hide significant validation, state invariants, encoding, and retry coordination |
| **Parameter flow** | Pass-through methods forward `(tenantId, userId, templateId, channel, vars, traceId)` unchanged to the next file | Callers pass one focused command/value at the edge; internal steps take only the narrow values they transform |
| **Public exports (`__init__.py` / `index.ts`)** | Re-exports every internal helper (`HmacSigner`, `PayloadSerializer`, `BackoffPolicy`, `TemplateMapper`) | Exports **only** the deep coordinator, public domain value types, and external I/O port interfaces |
| **Test coupling** | 6 solitary mock-heavy test files assert internal call order (`expect(mapper.render).toHaveBeenCalledWith(...)`) | 1 sociable boundary test suite exercises real parsing, signing, templating, and retry rules against fake external I/O |
| **Cost of routine change** | Adding `locale` or `idempotencyKey` touches 6 source files and breaks 6 mock setups | Adding `locale` touches 1 module and 0 unrelated tests |

## 2. Four High-Frequency Shallow-Architecture Anti-Patterns

### Anti-Pattern A: Pass-Through Layer Chains ("Lasagna Architecture")

- **Symptom:** `Controller -> UseCase -> Service -> Manager -> Helper -> Repository`, where `UseCase.execute` and `Service.dispatch` have identical or near-identical parameter lists and add zero policy decisions.
- **Bad "Fix" (Stamp Coupling):** Bundling all 7 arguments into `NotificationContext` and passing `ctx` through all 6 files. Every layer still exists, mocks still break, and now string-templating helpers can secretly read `ctx.tenantId` or `ctx.traceId`.
- **Deepening Fix:** Collapse pass-through intermediaries (`UseCase`, `Service`, `Validator`, `TemplateMapper`, `ChannelManager`) into **one deep domain module** (for example, `NotificationSender` alongside a thin inbound `NotificationController`), keeping pure helpers (`parseCommand`, `renderTemplate`) **private (unexported)** inside that module.

### Anti-Pattern B: "Extracted-Only-for-Mocking" Micro-Files

- **Symptom:** Pure, fast, deterministic 10-line operations (HMAC-SHA256 signing, canonical JSON byte encoding, exponential backoff math, `{{var}}` string substitution) live in separate exported classes/interfaces solely so unit tests can mock them.
- **Why It Causes Production Bugs:** When `PayloadSerializer` and `HmacSigner` are mocked independently, every unit test passes even when production signs JSON string `A` while transmitting differently formatted JSON bytes `B` over HTTP!
- **Deepening Fix:** Keep deterministic pure logic inside the deep module and run it **for real** in every test. Extract ports/protocols **only** at genuine external non-deterministic or I/O seams:
  1. Network / HTTP / RPC transport (`HttpTransport`)
  2. Durable storage / queue / dead-letter persistence (`DeadLetterStore`, `AuditRepository`)
  3. Clock and sleep/timer primitives (`clock: Callable[[], float]`, `sleep: Callable[[float], None]`)

### Anti-Pattern C: Temporal Decomposition

- **Symptom:** Splitting code into three separate modules based on execution order (`Step1Reader`, `Step2Transformer`, `Step3Writer`) when all three share knowledge of the exact wire format, header schema, or invariants.
- **Deepening Fix:** Group by **knowledge hidden (information hiding)**, not execution order. Keep format knowledge encapsulated inside one module even if it spans both reading and writing.

### Anti-Pattern D: Leaking Private Helpers onto the Public Surface

- **Symptom:** Adding `export` (TS/JS) or top-level `__init__.py` exports (Python) to internal helpers like `renderTemplate` or `calculateBackoffDelay` "just in case a test wants to call it."
- **Deepening Fix:** Remove `export` / prefix `_` / omit from `__init__.py`. Verify every branch and boundary of the private helper through the deep module's public method (`unit-test-design` Equivalence Partitioning + 3-value `BVA`). If a pure rule genuinely serves **two or more independent subsystems**, extract it into its own deep domain value module with a stable contract—not an accidental helper leak.
