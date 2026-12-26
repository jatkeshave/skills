# Structural Coverage and White-Box Test Design

Use these white-box techniques after drafting specification tests to expose hidden branches, masked boolean operands, stale variable paths, and loop boundary bugs.

## 1. Statement Coverage (Line Coverage)

Statement Coverage (also called Line Coverage) measures which executable lines ran at least once.

1. Treat 100% Statement Coverage strictly as a dead-code floor, never as a completion target.
2. Remember that a single happy-path call can execute 100% of lines while leaving off-by-one operators, short-circuited boolean operands, and partial state mutations untested.

## 2. Branch Coverage (Decision Coverage)

Branch Coverage (also called Decision Coverage) requires every control-flow decision to evaluate to both `true` and `false`.

1. List every `if`, `else if`, ternary expression, `switch` or `match` arm, default fallthrough, early `return`, loop guard, and `catch` or error branch.
2. Write tests that force both the taken path and the not-taken path of each decision.
3. Check implicit branches such as short-circuit guards (`a && b`, `a || b`) and `nil` or empty-input early exits.

## 3. Condition Coverage and Multiple Condition Coverage

Condition Coverage requires each atomic boolean sub-expression inside a decision to evaluate to `true` at least once and `false` at least once.

1. Do not rely on Condition Coverage alone, because `A = true, B = false` and `A = false, B = true` flip both operands of `A || B` while keeping the overall decision `true` both times.
2. Apply Multiple Condition Coverage (all $2^N$ truth-table rows) when a high-risk decision combines $N \le 3$ atomic conditions (`4` or `8` rows).
3. When $N > 3$ or short-circuit evaluation makes $2^N$ rows redundant, apply `MC/DC`.

## 4. `MC/DC` (Modified Condition Decision Coverage)

Modified Condition Decision Coverage (`MC/DC`) proves that each atomic boolean condition independently changes the overall decision outcome while holding all other evaluated conditions fixed. `MC/DC` requires at least $N + 1$ test cases for $N$ conditions.

Follow this procedure for a decision such as `(A && B) || C`:

1. Write the truth table for all atomic conditions (`A`, `B`, `C`) and the decision result.
2. Pick a baseline row, such as `(A=T, B=T, C=F) -> true`.
3. Flip `A` alone to get `(A=F, B=T, C=F) -> false`. This pair proves `A` acts independently.
4. From `(A=T, B=T, C=F) -> true`, flip `B` alone to get `(A=T, B=F, C=F) -> false`. This pair proves `B` acts independently.
5. From `(A=F, B=T, C=F) -> false` (or `(T, F, F)`), flip `C` alone to get `(A=F, B=T, C=T) -> true`. This pair proves `C` acts independently.
6. Implement all four rows (`(T,T,F)`, `(F,T,F)`, `(T,F,F)`, `(F,T,T)`) and assert the observable output difference between each independence pair.

Without row `(T, F, F)`, a mutant that drops `B` (`A || C`) passes 100% statement and branch coverage undetected.

## 5. Control Flow Graph Testing, Cyclomatic Complexity, and Basis Path Testing

Use Control Flow Graph testing, Cyclomatic Complexity unit testing, and Basis Path Testing (Path Coverage) to bound independent execution paths.

1. Sketch the Control Flow Graph nodes (entry, basic blocks, decision splits, loop back-edges, early returns, and error exits).
2. Compute Cyclomatic Complexity $V(G) = E - N + 2P$, or count binary decision predicates plus `1` (counting `K - 1` for a `K`-arm `switch`).
3. Select $V(G)$ independent basis paths. Start with the simplest entry-to-exit path, then flip one new decision per path until every edge runs.
4. Write one unit test per basis path when feasible, and mark any structurally infeasible path explicitly.

## 6. Data Flow Testing (`Def-Use` Pairs)

Apply Data Flow Testing across `Def-Use` pairs whenever a function or stateful struct assigns variables across branches, loops, or sequential method calls.

1. Locate every definition site (`def`) where a variable, counter, map, or struct field gets an initial or updated value.
2. Locate every computational use (`c-use`, such as `total += x` or `balance += delta`) and every predicate use (`p-use`, such as `if strikes >= 3` or `if seen[id]`).
3. Write tests covering clear `def -> c-use` and `def -> p-use` paths with no intervening redefinition.
4. Check reset and rollback `Def-Use` paths explicitly:
   - After a state reset (such as `reinstate` clearing `StrikeCount = 0`), run a second sequence to that `p-use` (`StrikeCount >= 3`). This proves the reset occurred.
   - After an error return, retry every candidate ID (including the rejected ID with valid data) to prove maps stayed clean.

## 7. Loop Testing (Unit Test Level)

Apply Loop Testing to every `for`, `while`, iterator, and recursive accumulator:

1. **Simple bounded loop with limit `M`:**
   - `0` iterations (bypass loop completely).
   - `1` iteration (check single-pass initialization).
   - `2` iterations (check state carry-over between passes).
   - Typical middle count (`1 < k < M - 1`).
   - `M - 1`, `M`, and `M + 1` iterations (catch `<` versus `<=` cap mutations).
2. **Filtered loops (`continue` / `break`):** Place skipped items before reaching `M` counted items. Place invalid items before `M` (must error) and after `M` (must stop at `M`).
3. **Nested loops:** Test the inner loop across `0, 1, 2, typical, max` with the outer loop at `1`. Next, vary the outer loop with the inner loop at a typical count.
