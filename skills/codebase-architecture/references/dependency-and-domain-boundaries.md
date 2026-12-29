# Dependency Direction, Co-Change Coupling, and Domain Boundaries

Use this guide to interpret git co-change hotspots, align dependencies with Architecture Decision Records (`ADR`s) and domain glossaries, and plan low-risk boundary migrations.

## 1. Interpreting `git-hotspots.py` and `module-graph.py` Evidence

Run both bundled analyzers during Stage 1 (adding `--subdir <prefix>` when auditing a monorepo subsystem so unrelated packages do not drown out target signals):

```bash
python3 <skill-dir>/scripts/git-hotspots.py --repo <target-repo> [--subdir <prefix>] --min-cochanges 3 --top 15
python3 <skill-dir>/scripts/module-graph.py --root <target-repo> [--subdir <prefix>] --top 25
```

### A. Historical Churn and Split Co-Change Tables (`git-hotspots.py`)

1. **High Churn + Large Line Count (`Top Churn Hotspots`):** Indicates a **God Module / Divergent Change** magnet absorbing multiple unrelated responsibilities. Candidate for splitting along independent axes of change (such as inbound HTTP transport vs core domain policy vs SQL storage).
2. **High Cross-Directory Co-Change (`Cross-Directory Seam Leakage Pairs`, `Jaccard >= 0.35`):** Strong empirical proof of a **Leaky Seam** or **Misplaced Responsibility** between packages (for example, `src/orders/checkout.py` and `src/billing/discounts.py` changing together on 75% of commits). With `--subdir <prefix>`, this table retains pairs where **at least one** file lies inside `<prefix>`, exposing leaks between your target subtree and sibling packages.
3. **High Same-Directory Co-Change across Tiny Files (`Same-Directory Shallow Fragmentation Pairs`):** Separating same-directory pairs into their own top-`N` table prevents noisy cross-directory pairs from crowding out local `12–25`-line micro-files that change in lockstep (`Jaccard >= 0.60`) and should be **consolidated inward** into one deep module.

### B. Static Cycles, Coupling Instability, and Depth Ratios (`module-graph.py`)

Even when git history is shallow, squashed (`1` commit), or unavailable, `module-graph.py` deterministically computes static graph metrics across Python, TypeScript/JavaScript (including `tsconfig.json` `paths` and NodeNext `.js` -> `.ts`), and C/C++ (pairing matching `foo.hpp` + `foo.cpp` stems into one logical module unit):

1. **Circular Dependencies (`Tarjan SCCs`):** Reports every 2-node, multi-hop, or self-loop cycle, including Python cycles disguised behind `if TYPE_CHECKING:` or lazy function-level imports. Run `module-graph.py --fail-on-cycles` in Stage 4 to prove all cycles are eliminated.
2. **Afferent / Efferent Coupling (`Ca`, `Ce`) and Instability (`I = Ce / (Ca + Ce)`):**
   - **Stable Foundation / Domain Sinks (`Ca` high, `I -> 0.0`):** Shared domain value kernels and immutable ledger/audit sinks depended on by many callers must keep `Ce` near `0` (Stable Dependencies Principle: depend in the direction of stability, never from `I = 0.2` into `I = 0.9`).
   - **Thin Entry Adapters / Orchestrators (`Ca = 0`, `I = 1.0`):** Inbound CLI/HTTP controllers naturally sit at `I = 1.0` and coordinate downward into stable deep modules.
3. **Module Depth Heuristic (`depth_ratio = impl_lines / max(1, public_symbols)`):**
   - `barrel-reexport` (`>= 80%` re-exported symbols, `<= 15` implementation lines): `__init__.py` or `index.ts` re-exporting internal micro-helpers (`HmacSigner`, `parse_cart`, `round_tax`). Strip internal helpers from public exports!
   - `shallow-passthrough` (`depth_ratio < 5.0` and `< 25` implementation lines): Pass-through wrappers or extracted-for-mocking micro-files; collapse inward into the owning deep module.
   - `leaked-surface` (`>= 8` public symbols with `depth_ratio < 8.0`): Wide, chatty interface exposing internal mechanics instead of 1–3 narrow entry points.
   - `deep` (`depth_ratio >= 20.0`): Narrow public interface hiding substantial domain/protocol complexity.

## 2. Resolving Circular Dependencies and Misplaced Domain Logic

Never resolve a package import cycle (`A <-> B`) with `if TYPE_CHECKING:` or inline lazy `import` statements when the underlying domain responsibility is misplaced.

### Three Legitimate Cycle-Breaking Topologies

```text
1. Move Misplaced Logic to Its ADR Owner (Clean Cut):
   Before: orders/checkout.py <---> billing/discounts.py  (violates ADR: billing = ledger only)
   After:  orders/checkout.py ----> orders/discounts.py
           orders/checkout.py ----> billing/ledger.py     (strict one-way post-checkout edge)

2. Extract a Zero-Dependency Pure Leaf Module (Shared Value/Policy Kernel):
   Before: orders/checkout.py <---> billing/discounts.py  (plus quote_preview/ needs discounts)
   After:  orders/checkout.py ----> pricing/discounts.py  (pure value types in -> MoneyCents out)
           quote_preview/api.py --> pricing/discounts.py  (pricing imports NEITHER orders NOR billing)

3. Invert an Outbound Infrastructure Seam (Dependency Inversion / Ports & Adapters):
   Before: domain/order_service.py ---> infra/postgres_repo.py ---> domain/order_service.py
   After:  domain/order_service.py defines OrderStore Protocol (zero infra imports)
           infra/postgres_repo.py implements OrderStore and imports domain types one-way
```

### Critical Shim Trap to Check

When migrating `src/billing/discounts.py` into `src/orders/discounts.py`:

- Leaving a compatibility re-export shim inside `src/billing/discounts.py` (`from src.orders.discounts import compute_promo_discount`) while `src/orders/checkout.py` imports `src/billing/ledger.py` **keeps a package-level `orders <-> billing` cycle** (`orders/__init__` <-> `billing/__init__`)!
- If external callers require a staged deprecation shim in `src/billing/discounts.py`, extract to a **pure leaf package** (`src/pricing/discounts.py`) so both `orders` and the temporary `billing.discounts` shim point downward into `pricing` with zero cycles!

## 3. Aligning with ADRs and Domain Glossaries

1. Always search for `docs/adr/`, `adr/`, `ARCHITECTURE.md`, `CONTEXT.md`, and `GLOSSARY.md` during Stage 1.
2. Quote the governing `ADR` rule verbatim in Section 1 of your Stage 3 Architecture Report.
3. Eliminate cross-package access to private `_fields` or in-place mutation of another module's draft entities (`draft._discount_cents = ...`). Pass immutable domain values across package seams and return explicit result values.

## 4. Strangler-Fig Incremental Migration Slices (Stage 4)

After the human approves a boundary option:

1. **Slice 1 — Pin the Outer Seam:** Write characterization tests (`unit-test-design`) against the highest surviving public entry point (`Controller.postNotification`, `checkout_order`, or public package API). Verify tests pass before moving a single file.
2. **Slice 2 — Introduce the Deep Module / Pure Leaf:** Build the consolidated module with narrow public types and unexported private helpers.
3. **Slice 3 — Cut Over Callers:** Switch internal and external callers to the new narrow interface; verify cycle-free imports and full test suite pass.
4. **Slice 4 — Delete Obsolete Shallow Files & Brittle Internal Mocks:** Remove dead pass-through layers and solitary internal mock suites only after sociable boundary tests cover every branch, boundary, and error-rollback contract.
