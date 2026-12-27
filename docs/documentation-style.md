<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Documentation Approach

TuxOnAPE uses a lightweight, SPICE-inspired approach. Architecture describes
the design, traceability connects it to implementation and verification, and
test reports record the outcomes for a specific revision and configuration.
The project makes no conformance or qualification claims.

## Product and engineering terminology

Human-facing documentation identifies the board as **NVIDIA Jetson Nano** and
the SoC as **NVIDIA Tegra X1 (T210)** on first use in a standalone document.
Nearby references may shorten these to **Jetson Nano** and **Tegra X1**.
Engineering identifiers retain their native forms, including `T210`,
`tegra210`, compatible strings, filenames, and any NVIDIA BSP board codenames
or module/carrier identifiers quoted by the implementation. Product and
engineering names are not substituted inside source code or external APIs.

## Architectural naming

Architecture documents use one stable name for each element so that a reader
can follow it across context, deployment, sequence, and component views. The
canonical names are:

| Architectural element | Canonical name |
|---|---|
| Host userspace lifecycle and transport service | **Host APE Service** |
| Host kernel-mode APE owner | **Host APE Kernel Driver** |
| Versioned data exchanged across the processor boundary | **Host–Guest Shared ABI** |
| First code entered after guest reset | **Guest Boot Monitor** |
| Standard Linux instance running on the APE Cortex-A9 | **Guest Linux Kernel** |
| TuxOnAPE-specific drivers added to the guest kernel | **Guest Linux Drivers** |
| Buildroot-based guest userspace | **Guest Buildroot Userspace** |
| Ubuntu-based guest userspace | **Guest Ubuntu Userspace** |
| Host-side NFSv3 implementation | **Host NFS Server** |
| Standard facilities used in either kernel instance | **Linux Kernel** and the facility name used by upstream Linux documentation |
| Human or automation controlling the system | **Operator** or **Operator Terminal** |

Deployment containers are named **Host (Cortex-A57)** and **Guest (APE
Cortex-A9)**. A component may be shortened after its canonical name has been
introduced: for example, *the service*, *the driver*, *the shared ABI*, *the
monitor*, *the guest drivers*, or *the guest kernel*. Generic names such as
“APE Service”, “APE KMD”, “A9 Linux”, and “A9 Software” are not separate
architectural elements.

**Architectural element** is the umbrella term for anything represented in
the system model. A **component** is an active deployed software unit whose
behavior and design TuxOnAPE owns. Other elements are classified explicitly as
project configurations, external components, shared contracts, actors, or
hardware resources. Documents use *component* only for the first category;
tables and views that contain several categories use *element*.

Implementation identifiers remain appropriate in component-level design and
code references. These include `ape-linux`, `apectl`, `ape_linux_host.ko`,
source filenames, symbols, and command-line syntax. They should not replace
component names in system-level diagrams. Likewise, hardware expressions such
as *A9 reset*, *A9 clock*, *A9-visible IOVA*, and *Cortex-A9 timer* describe
physical resources rather than software components and retain their
engineering terminology.

## Tailored evidence model

The project keeps the parts of a SPICE-style evidence chain that materially
help implementation and debugging:

| Engineering concern | Project work product |
|---|---|
| Product intent and boundary | [Project Overview](../README.md#tuxonape) and [Architecture](architecture/system.md#architecture) |
| System and component structure | [Static Architecture](architecture/system.md#static-architecture) and component-context views |
| Runtime behavior | [Dynamic Architecture](architecture/system.md#dynamic-architecture) and feature sequence/state views |
| Allocation and decomposition | Relationship disclosures beside the [architecture features](architecture/system.md#dynamic-architecture), owned by `docs/traceability.json` |
| Interface contracts | [Host–Guest Shared ABI](architecture/shared-abi.md#hostguest-shared-abi), component HSI contracts, and component code references |
| Verification intent | [System](verification/system.md#system-verification-design) and [focused component](verification/components.md#component-verification-design) verification designs |
| Test execution | [Test Execution Guide](../tests/README.md#test-execution-guide) and implementations under `tests/` |
| Reproducibility | [Pinned sources, build configurations, and image manifest](guides/building.md#reproducibility-and-verification) |
| Historical development and hardware observations | Git history and revision-specific release evidence |
| Tested baseline | [Verification](verification/README.md#tested-baseline) |

## Architecture document structure

System and component pages follow the same order:

1. **Introduction:** scope and boundary.
2. **Static architecture:** context, interfaces, dependencies,
   structure, and owned state.
3. **Dynamic architecture:** behavior, transitions, and feature contracts.
4. **Hardware–software interface:** detailed hardware contracts where applicable.

In component static views, put context and interfaces first, then project
dependencies, external dependencies, and component-specific structure and
configuration. Omit sections with no applicable content. Document failures
with their owning behavior. A shared dynamic section can collect deadlines
or outcomes that span several features.

Under Dynamic architecture, use level-three headings in this order:

- **Interface-realizing features:** fragments directly named by an interface's
  `realized_by` relationship.
- **Supporting features:** the remaining dynamic features, including policies
  and failure contracts.

Individual features use level-four headings. Omit empty groups and keep a useful
reading order within each group. Validation checks membership and order against
existing interface relationships; no separate classification field is maintained.
Moving a feature between groups preserves its ID and anchor.

Use the dynamic feature as the main home for its inputs, configuration
policy, sequencing, failure behavior, and links to implementation and
verification. Static views retain high-level structure, interfaces, and
shared structural contracts. A feature that owns a layout or configuration
table can carry its traceability at the feature heading.

Assign each obligation an authoritative section. The system feature specifies
operator-visible behavior, the owning component specifies its decisions and
failure handling, the Shared ABI specifies the exchanged state and ordering,
and the hardware–software interface specifies hardware-visible operations.
Link across these sections when an obligation spans their boundaries.
Keep private data structures and synchronization mechanisms in Code Reference
or identify them as reference implementation choices. Preserve any mechanism
that independently replaceable parties must agree on in their interface contract.

For a complex feature, name the specific outcomes each linked test checks.
Record limits where evidence covers only a model, reference implementation,
or system-level outcome. Use existing verification links. Add a traced
subfeature only when the design has a distinct responsibility.

In system sequences, name the operator, architectural elements, and the
selected guest profile where it changes observable behavior. Keep the
mechanism and operation identifier on the arrow. Use component sequences
for internal units and direct neighbors, and hardware–software sequences
for the software owner and the relevant hardware endpoints. A private
helper belongs on a self-message only when its effect matters to the sequence.

A responsibility states what a component owns or protects. State component
scope in the introduction or context view. Describe each behavioral obligation
in its owning feature so it inherits that feature's traceability. Keep
ownership tables where they show how work is divided among components or units.
Static context/deployment views do not need
feature-style disclosures. Consumed static data contracts, such as the shared
memory map and field ownership, do carry traceability. Target the named
contract or interface anchor. Overview headings and context diagrams serve
as navigation.

### Interfaces and dependencies

The **Interfaces** section records contracts exposed by the element, with
stable anchors and **Realized by** links to their features or static contracts.
**Defined by** links onward to concrete curated definitions or source headers
where these exist; operational and configuration interfaces do not acquire
artificial header links.

The system catalogue lists interfaces crossing the project boundary.
When adding a callable command, operator-visible endpoint, or boot mode,
identify its owning architecture section and the verification that covers
its behavior. State any intentionally manual or untested parts in the
verification design. Keep these relationships in the traceability graph.
Interfaces between project components belong in their provider's
catalogue. Link interfaces to direct realizers, not every supporting feature
reachable through `requires`.

**Project dependencies** and **External dependencies** list required interfaces,
grouped by provider. Select the provider sections relevant to the consumed
contract, then follow the provider's links to implementation. A foreign function
or type is a dependency, not an implementation of its consumer.

External names identify APIs, ABIs, protocols, or CLIs using upstream terminology.
Use endpoint-specific names where needed, such as dma-buf API for an exporter
and dma-buf userspace ABI for a mapper.

Host–Guest Shared ABI defines data and protocol obligations, not an executing
intermediary. Static views place it outside execution boxes with dashed
**conforms to** links. Its diagrams define endpoint protocol ordering;
operational sequences belong to the components that execute them.

### Behavioral views

Use sequences for interactions and ordering, state diagrams for lifecycle
transitions, and flowcharts for decisions or data flow. Non-temporal layouts,
policies, and invariants may use prose or tables with a `dynamic-contract`
source marker. Do not add diagrams merely to satisfy a count.

Component sequences show direct neighbors; their internals belong in their own
pages. System sequences may show an end-to-end chain. Participants represent
components, relevant processes, actors, shared objects, or hardware endpoints.
Linux facilities use a Host or Guest Linux Kernel participant rather than
separate deployed framework participants.

Show relevant local work as self-actions. Use notes for informational constraints.
Use `Ref: Architecture — Feature Name` only at the point where another feature's
behavior occurs, with a matching `requires` edge. Describe profile-specific
conditions in the sequence or prose. Traceability lists the full dependencies.

#### Sequence diagram notation

Read boundary arrows as `Action<br/><i>Mechanism — Identifier</i>`. The action
explains what happens. The mechanism names the API, ABI, protocol, or hardware
contract. The identifier names the operation, such as an ioctl command, field,
function, or register. Use the actual boundary operation, such as
`open(2) — open("/dev/ape-linux", O_RDWR | O_CLOEXEC)`. Return arrows describe
the operation's result.

The generated catalogue below lists the exact mechanism terms used in the
diagrams. Follow **Defined by** to the authoritative contract for semantics,
ordering, ownership, and failure behavior.

```mermaid
flowchart LR
    Diagram[Sequence interaction] -->|mechanism term| Catalogue[Interaction catalogue]
    Catalogue --> Project[Project interface or implementation contract]
    Catalogue --> External[External API, ABI, CLI or protocol]
    Catalogue --> Hardware[Hardware-software interface contract]
```

<!-- interaction-interface-index -->

### Code Reference

The public headers under `include/` and the base guest DTS
(`guest/dtb/tegra210-ape.dts`) are normative inputs to an independent
implementation. The headers define wire identifiers, field layouts and
offsets. The DTS defines device identities, resource ranges and interrupt
assignments. Architecture defines ownership, ordering, lifetimes, errors,
and which DT values the loader may change. Check repeated literals against
the source of record when updating them.

Architecture and interface contracts specify observable requirements. The
applicable TRM, ARM architecture, Linux APIs and pinned dependency contracts
define external behavior these requirements rely on. Reference implementation
algorithms, helper decomposition and historical measurements are informative
unless the contract explicitly requires the corresponding behavior.

Curate meaningful interfaces, entry points, and types, including private callbacks
such as probe when they realize a documented architectural contract. C visibility
alone does not determine relevance. Omit incidental helpers, source listings,
file lists, and call graphs.

Each retained function describes its purpose, inputs, outputs or return status,
and relevant ownership, ordering, and failure behavior. Keep named architectural
types, such as device-state enums, and types needed to interpret those functions.
Document their caller-visible fields and lifetimes.

Use Doxygen comments for extracted C contracts and curated descriptions for
scripts and guest patch entry points. Each retained definition links back to
its precise architecture sections. Group introductions contain scope and prose,
not aggregate backlinks. Keep relationships generated rather than repeated in
source comments. Build and renderer details belong in
[Documentation build](README.md#documentation-build).

## Traceability and verification approach

Place a **Traceability** disclosure immediately below the heading for traced
architecture, authored Code Reference, and verification sections. Keep
result status and execution metadata visible outside that disclosure.
For individual Doxygen definitions, show **Implements** and **Required by**
inline after the description and before parameter, return, or field details.
Keep targets grouped by relationship in both layouts.

The project records behavior and constraints as **feature fragments**, which
also serve as architectural fragments. They explain the design rather than
claiming complete formal requirements coverage. System fragments allocate or
decompose behavior into component contributions; component fragments identify
their own implementations and required contracts.

### Traceability policy

`docs/traceability.json` owns the relationship graph. Fragments have stable IDs,
names, and locations. Maintain each relationship once; incoming links,
interface/dependency summaries, and disclosures are generated views. Direct and
reverse links replace a separately maintained feature matrix.

| Relationship | Meaning and target | Reverse view |
|---|---|---|
| `allocated_to` | Assign a feature intact to a downstream feature fragment; do not use it for a consumed interface. | Upstream — allocated from |
| `decomposed_to` | Split a feature into cooperating downstream feature fragments. | Upstream — decomposed from |
| `implemented_by` | Identify the implementation entry points or definitions that realize this fragment's own contribution. Targets are records in `implementation_targets`. | Implements on curated function definitions; data-definition rules are described below. |
| `requires` | Consume a project/external interface, or require an independent architectural feature. Interface dependencies select the relevant provider sections; feature dependencies render as Requires. | Required by on the provider interface, selected section, or required feature |
| `verified_by` | **Verified by** identifies a verification-design fragment whose scope tests this feature. Several features may share a test. | Upstream — verifies on the verification design |
| `exercised_by` | Link a component behavior to a system case whose observable oracle directly exercises it. Keep component verification under `verified_by`. | Upstream — exercises on the system verification design |
| `constrained_by` | **Constrained by** identifies a hardware contract that governs the feature. A feature may use a contract owned by another component, and the contract may link to its implementing source. | Constrains features on the HSI contract |
| Interface `realized_by` | Link an exposed interface to the provider's feature fragments, or a system interface to system feature fragments. | Realizes interfaces on the feature |
| Interface `defined_by` | Link the provider's interface to its concrete C definition or documented non-C contract. | Implements or Required by on curated data definitions, according to ownership |

Choose allocation for an intact contribution and decomposition for cooperating
contributions at the same downstream level. Use `implemented_by` for the
feature's own implementation and `requires` for a consumed contract. For a
feature dependency, use an explicit target such as
`{"feature": "system.doorbell-delivery"}`. Record direct dependencies only and
explain why they matter in the feature description.

### Dependency definition shortcuts

Project dependencies normally select relevant provider architecture sections:

```json
{
  "interface": "interface.kmd.host-control",
  "sections": ["kmd.a9-memory-allocation", "kmd.boot-and-reset-control"]
}
```

Select provider-owned realizing fragments or documented non-C contract anchors.
**Provider sections** and reverse **Required by** links derive from that selection.
Do not select every section of a broad interface. The route is consumer feature
→ provider interface → provider contract → code. This applies equally to Shared
ABI contracts and executing components.

Legacy `definitions` selectors for provider `defined_by` entries remain supported,
but the maintained graph uses architecture sections. Unknown, duplicate,
ambiguous, and foreign selectors fail validation.

Function backlinks derive from `implemented_by`. Data-definition backlinks use
concrete architecture forward links, including generated links, and graph
ownership: **Implements** for the owner and **Required by** for consumers.
Every curated definition must have an upstream relationship.

### Verification scope

Focused component tests verify independently meaningful contracts, validation,
transformations, lifetimes, or failure behavior. System scenarios exercise
cooperation between components and hardware, without a separate integration
catalogue. A component contribution without a useful isolated oracle may rely
on its parent system feature's verification. A component test does not replace
end-to-end verification when the behavior depends on several peers.

Verification designs define purpose, stimulus, observations, pass criteria, and
limitations. Link them to implementations or execution instructions, not merely
informational guides. Several features may share a design.

Conformance criteria express observable obligations of the architecture and
its interfaces. Identify reference regression checks that depend on local
source functions, ordering landmarks, or private placement. When a probe
needs implementation-specific expected values, supply those values as test
inputs. Interoperability checks exercise an implementation with unchanged peers.

Verification Results derives linkage for leaf fragments by following allocation
and decomposition to the nearest explicitly verified ancestor on each path.
Dependencies do not propagate verification. This describes declared scope, not
a passing result or proof of complete coverage. Missing ancestor linkage is
reported. Do not copy inherited system-test links into component disclosures
or maintain a second JSON list.

### Hardware–software interfaces

Place **Hardware–software interface** sections after the dynamic architecture for
components that program hardware or establish processor entry state. Link to
these contracts from the static **Hardware boundary** and relevant runtime views.

Describe the resources and initial state, their ownership, required operation
ordering and barriers, the state promised at handoff, and the safe failure
outcome. Cover only the portion the component owns. Link to the manual for
register layouts. Label HSI diagram arrows with hardware operations and
observable state. Put Linux APIs, callbacks, and software resource lifetimes
in the linked dynamic architecture.

Features link to `hardware_contracts` with `constrained_by`.
`hardware_references` identifies the relevant manual chapters and registers.
Use a Mermaid sequence view for contracts classified as `sequence`.

### Interface completeness

Describe the applicable contract in one place. Include who invokes the
interface, accepted inputs, preconditions, outputs, side effects, resource
ownership, permitted overlap, ordering, deadlines, failure, and recovery.
Use a transition table or sequence view when the order or interaction matters.
For shared channels, state what publication guarantees the reader gets.
For operations that acquire resources in steps, state what is rolled back,
what remains owned after failure, and how retry works. For runtime dispatch,
describe progress when notifications are missed or one channel is blocked.

Follow each exposed operation to its contract, implementation, and relevant
verification criteria. Check that the oracle covers the claimed behavior,
including significant failure paths. When a finding reveals a recurring
pattern, review every applicable instance and state any coverage limits.

### Authoring and validation workflow

1. Describe owned behavior and contracts in the appropriate architecture section.
2. Update graph relationships, preserving IDs and anchors where possible.
3. Document significant implementation entry points/types, including inputs,
   outputs, and lifecycle constraints; leave backlinks generated.
4. Run `make traceability`, `make check-docs`, and `make docs`. Review forward
   and reverse links and rendered diagrams.

The interface inventory checks KMD ioctls and module parameters and the
launcher and worker command and option tables, plus project Device Tree
identifiers and guest-exported symbols. It checks presence, while
review establishes whether the contract is accurate and complete.

Checks resolve graph targets, section selectors, implementation references,
HTML/navigation links, and feature-group membership. Hardware-manual citations
are external exceptions. Stable Doxygen page IDs live in `docs/page_ids.py`;
do not depend on Doxygen's version-specific automatic page names.

Validation does not prove semantic ownership, design completeness, or test
success. Review the documentation against the code. Building documentation
displays retained results; it does not execute verification.
`check_docs.py`, the traceability generator, and the verification runner's
metadata check guard documentation and graph integrity. The separate Shared
ABI Consistency case compares the public definitions to the final patched
guest definitions. Document a private helper through its owning contract
when its observable behavior matters. Give it a separate reference entry
when it forms an implementation interface or carries a distinct contract.

## Deliberate tailoring

For a single-person project, formal requirements databases, compliance matrices,
detailed project accounting, and formal review and release procedures would
add maintenance without helping readers understand the system. Record actual
limitations and risks in the relevant architecture, guide, or verification design.

## Supporting records

### Generated verification results

The [Test Execution Guide](../tests/README.md#traceable-result-reports) explains
how to produce and retain reports. Each timestamped report records the cases
executed for one revision and configuration. **Verification Results** links to
the latest retained evidence per case. Keep declared coverage, execution, and
pass status distinct.
