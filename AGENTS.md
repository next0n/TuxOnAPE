# Repository guidance

- Follow [Documentation Approach](docs/documentation-style.md) when changing
  interfaces, behavior, diagrams, traceability, or verification.
- When a finding reveals a recurring pattern, inspect every applicable instance
  across components, channels, or operations. Fix confirmed gaps within the
  task scope and report any exceptions or unverified cases.
- Review affected contracts in both directions. Check invocation and observable
  behavior against the code, and follow each exposed operation back to its
  contract and applicable verification. Check failure, recovery, ownership,
  ordering, and progress where observable.
- Run the relevant checks. For documentation changes, run `make check-docs`
  and use `make docs` to validate generated links and navigation.
