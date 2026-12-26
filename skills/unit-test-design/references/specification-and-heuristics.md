# Specification and Heuristic Test Design

Use these black-box and heuristic techniques to derive unit tests from contracts, inputs, states, and failure patterns.

## Black-Box (Specification-Based) Techniques

### 1. Equivalence Partitioning (Equivalence Class Partitioning)

Split each input domain and output domain into disjoint valid and invalid partitions. Values inside one partition trigger identical contract behavior.

1. List every valid partition from the specification.
2. List every invalid partition (wrong type, out-of-range value, missing field, malformed token).
3. Write one test case for each valid partition.
4. Write one isolated negative test case for each invalid partition. Do not combine two invalid inputs in one case, or one error hides the other.

### 2. Boundary Value Analysis (`BVA` Test Design)

Defects cluster at partition edges where `<` changes to `<=`. Always apply 3-value Boundary Value Analysis on numeric, length, date, and quota limits.

1. Identify each closed boundary `[min, max]`.
2. Test `min - 1`, `min`, and `min + 1`.
3. Test `max - 1`, `max`, and `max + 1`.
4. Assert exact expected outputs at `min` and `max`, not only non-error execution.

### 3. Domain Analysis Testing

Apply Domain Analysis Testing when two or more numeric variables interact in linear inequalities or dependent ranges (such as `used + reserved <= limit`).

1. Pick `ON` points directly on the border equation.
2. Pick `OFF` points one unit onto the opposite side of the border from `ON`. That means the rejected side for `<=` or `>=`, and the accepted side for `<` or `>`.
3. Pick `IN` interior points well inside the valid region.
4. Pick `OUT` exterior points well outside the valid region.

### 4. Decision Table Testing and Cause-Effect Graphing

Apply Decision Table Testing and Cause-Effect Graphing when business rules depend on coupled boolean causes or multi-tier conditions.

1. Sketch a boolean graph linking input causes to output effects through `AND`, `OR`, `NOT`, and mask constraints.
2. Convert the graph into decision-table cause rows and output effect rule columns.
3. Collapse impossible cause combinations explicitly.
4. Write at least one test case for every remaining rule column.
5. Check stacked rules (for example, employee flag plus coupon flag active together) and suppression flags (such as blackout overrides).

### 5. State Transition Testing (State Diagram Testing)

Apply State Transition Testing and State Diagram modeling to stateful objects, reducers, queues, and lifecycle workflows.

1. Build a state-event table listing every `(current_state, event, guard)` tuple.
2. Test every valid 0-switch transition and assert both the next state and side effects.
3. Test 1-switch sequences (two consecutive transitions) such as `suspend -> reinstate -> suspend` to catch counter resets.
4. Test every forbidden event in every state (such as `activate` on a `closed` record). Assert the exact error and check that state fields stay unchanged.

### 6. Use Case Testing (Scenario-Based Testing)

Apply Use Case Testing and Scenario-based testing across multi-method caller workflows on a unit's public interface.

1. Write one test for the main success caller sequence from creation to teardown.
2. Write separate tests for alternate paths, retry sequences, partial failures, and cancellation paths.
3. Check state consistency across consecutive public calls rather than testing methods only in isolation.

### 7. Classification Tree Method

Apply the Classification Tree Method when inputs contain nested records, option structs, or hierarchical abstract syntax trees.

1. Split the input into orthogonal aspects (for example: authentication mode, payload shape, retry policy, compression).
2. Partition each aspect into disjoint leaf classes.
3. Combine leaf classes across aspects to cover every leaf and high-risk interaction pair.

### 8. Pairwise Testing (`All-Pairs` Testing) and Orthogonal Array Testing (`OATS` Testing)

Apply Pairwise Testing (`All-Pairs`) or Orthogonal Array Testing (`OATS`) when three or more independent discrete parameters create combinatorial explosion.

1. Use `All-Pairs` tables so every pair of parameter values appears together in at least one test row.
2. Use `OATS` balanced arrays so every pair of factor levels appears an equal number of times.
3. Pin any known high-risk 3-way combination as an explicit extra row alongside the pairwise table.

### 9. Syntax Testing

Apply Syntax Testing whenever a unit parses, formats, decodes, or checks structured strings, headers, paths, or byte frames.

1. Write the input grammar (delimiters, token order, character sets, length bounds, canonical digits).
2. Test minimal and maximal valid grammar strings.
3. Mutate one grammar rule per negative test. Test missing delimiters, extra trailing delimiters, wrong prefixes, empty tokens, leading zeros, plus signs, invalid characters, and integer overflow.
4. Check round-trip formatting (`parse(format(x)) == x` and `format(parse(raw)) == raw` for canonical strings).

---

## Experience-Based and Heuristic Techniques

### 10. Error Guessing

Target known fault magnets directly:

- `null`, `None`, `nil`, `undefined`, and uninitialized struct zero values.
- Empty strings, whitespace-only strings, multi-byte UTF-8, NUL bytes, and separator characters inside values.
- `0`, `-0`, `-1`, `1`, `NaN`, `Infinity`, signed integer overflow, and integer floor-division truncation.
- Duplicate keys, unsorted slices, aliased references, leap days, daylight-saving transitions, and negative durations.

### 11. `ZOMBIES` Unit Testing

Build test suites incrementally with `ZOMBIES` (**Z**ero, **O**ne, **M**any, **B**oundary, **I**nterface, **E**xception, **S**imple):

- **Zero:** Empty collection, zero count, `nil` slice, zero balance.
- **One:** Single element or single state step.
- **Many:** Multiple items, batches, and repeated transitions.
- **Boundary:** Exact threshold edges (`min - 1`, `min`, `max`, `max + 1`).
- **Interface:** Public signature types, return tuples, and caller ergonomics.
- **Exception:** Every error sentinel, rejected state, and rollback guarantee.
- **Simple:** Keep each test scenario focused on one behavioral claim.

### 12. `Right-BICEP` Unit Testing

Audit functional behavior with `Right-BICEP` (**R**ight, **B**oundary, **I**nverse, **C**ross-check, **E**rror, **P**erformance):

- **Right:** Does valid input produce the expected domain result?
- **Boundary:** Do all numeric, collection, and state edges behave as specified?
- **Inverse:** Does an inverse function restore the input (`decode(encode(x)) == x`, `credit` then `debit`)?
- **Cross-check:** Does a simple reference calculation match an optimized algorithm?
- **Error:** Do invalid inputs and failed preconditions return errors cleanly without partial state corruption?
- **Performance:** Do pathological inputs stay within linear or bounded step counts without hangs?

### 13. `CORRECT` Boundary Conditions

Check every parameter and field against `CORRECT` (**C**onformance, **O**rdering, **R**ange, **R**eference, **E**xistence, **C**ardinality, **T**ime):

- **Conformance:** Does the value match the required format or grammar?
- **Ordering:** Does behavior hold for sorted, reverse-sorted, and unsorted inputs?
- **Range:** Are values below minimum, at minimum, at maximum, and above maximum handled?
- **Reference:** What external state or prior call must exist first, and does a failed call leave references clean?
- **Existence:** What happens when an entry is missing, `nil`, empty, or zero?
- **Cardinality:** Does the unit obey the `0-1-N` rule?
- **Time:** Are ordering, timeouts, retries, and deterministic clock boundaries tested?

### 14. The `0-1-N` Rule

Never test only `0` and `1`, or jump straight to `N`:

1. Test `0` items (empty or `nil` input).
2. Test `1` item (catches off-by-one loop skips and fencepost separators).
3. Test `N` items (`N > 1`, including `max - 1`, `max`, `max + 1`, and duplicate items).

### 15. Exploratory Testing (Unit Level) and Checklist-Based Testing

Use unit-level Exploratory Testing on unfamiliar or legacy code. Form a specific fault hypothesis, write a focused unit probe, and keep tests that expose contract edges.

Finish with Checklist-Based Testing before completion:

- Every public return value, mutated state field, and error sentinel has a direct assertion.
- Failed calls prove full state rollback (including retrying the rejected ID or key with valid data).
- Tests call only public methods and never mock private or unexported helpers.
- Clock, randomness, filesystem, and network boundaries are deterministic.
