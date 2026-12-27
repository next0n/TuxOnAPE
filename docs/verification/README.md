<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Verification

The verification designs describe what each test checks and how it decides
whether the behavior passes. The [Test Execution Guide](../../tests/README.md#test-execution-guide)
explains how to run the tests and update the reports.

- [System Verification Design](system.md#system-verification-design)
- [Component Verification Design](components.md#component-verification-design)

<div hidden style="display: none">
@subpage verification_system_design "System Verification Design"
@subpage verification_component_design "Component Verification Design"
@subpage verification_results "Verification Results"
</div>

## Tested baseline

See [Tested Platform](../guides/getting-started.md#tested-platform) for the
board, host software, and guest versions used for verification.

Select **Verification Results** in the generated documentation sidebar for the
latest clean run that passed every current automated case and the latest
retained execution of each individual case. The documentation build derives
both views from the reports under `build/test-results/`. See the
[Test Execution Guide](../../tests/README.md#traceable-result-reports) for
revision-specific reports and logs.
