<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Documentation build

The repository Markdown is the reviewable architecture source. The HTML build
combines the system and component architecture with concise Doxygen API
documentation and symbol search. Source citations in the HTML link to the relevant Source Guide or Code
Reference when one is available. Standalone source listings, function call
graphs, and caller/reference relations are disabled.

The rationale, deliberate SPICE-inspired tailoring, and traceability policy
are described in the
[Documentation Approach](documentation-style.md#documentation-approach).

## Dependencies and build

The HTML build requires GNU Make, Python 3 (standard library only), Git,
Doxygen, and Graphviz (`dot`). On the tested Ubuntu host, Graphviz comes from
`universe`. Enable that component if needed by following
[Install host packages](guides/getting-started.md#install-host-packages),
then install the documentation tools:

```sh
sudo apt-get update
sudo apt-get install make python3 git doxygen graphviz
```

No pip packages, Node.js, npm, or Mermaid installation are required; the
browser renderer and theme are included in the repository.

Generate it from the repository root:

```sh
make docs
```

Open `build/docs/html/index.html`. Generated output is ignored and is not part
of normal builds. `make all` builds runnable configurations and test helpers;
use `make -j2 all docs` to build those and the documentation. Documentation
generation displays existing verification results. To run the full suite and
produce evidence for the HTML build, follow
[Update verification reports](../tests/README.md#update-verification-reports)
before running `make docs`. The build fails if a generated internal HTML page or anchor is missing,
including links stored in the sidebar hierarchy and navigation indexes.
Traceability validation likewise resolves every relationship, implementation
link, interface definition, hardware contract, and repository-local test
command. Citations in the dedicated external hardware-reference catalogue are
the deliberate exception because the cited manuals are not distributed with
the project.

The sidebar opens the current page's ancestor branches and remembers explicit
branch expansion/collapse across page navigation in the same browser tab.
Choices are scoped to this documentation location and stored in session
storage. If storage is unavailable, active-page navigation still works but
choices cannot survive a page reload. Function and data-member indexes are
not expanded into the page hierarchy.

The generated pages render the repository's Mermaid blocks with a vendored
Mermaid 12.2.0 browser bundle. The resulting HTML is self-contained and does
not require network access. Figures use a uniform 80% scale with preserved
aspect ratio; wide sequence diagrams still scroll rather than being fitted
individually to the window. If browser execution fails, the readable Mermaid
source remains in the page. The unmodified bundle and its MIT license live
under `docs/vendor/mermaid/`.

The left navigation starts with practical Guides, followed by Architecture
and Verification as complementary design views. Code Reference defines implementation contracts, while the following
top-level Development Reference collects source, performance, and documentation
maintenance material. Repository Licensing remains a distinct top-level document.

## Theme and browser compatibility

The generated HTML uses `doxygen-awesome.css` and
`doxygen-awesome-sidebar-only.css` from Doxygen Awesome v2.5.0. The vendored
files are unmodified and retain their MIT license. Project colors,
traceability disclosures, navigation behavior, and Mermaid presentation live
in `traceability.css`, which must remain last in `HTML_EXTRA_STYLESHEET` so
project overrides win the cascade.

The project fixes the content pane to light mode while retaining the dark navy
sidebar. Doxygen Awesome officially targets Doxygen 1.9.1 and newer, but the
base and sidebar styles are also tested with the Jetson's Doxygen 1.8.13.
Optional theme JavaScript extensions are deliberately disabled. The HTML
postprocessor normalizes heading labels across those Doxygen versions, and
`TOC_INCLUDE_HEADINGS = 0` prevents newer releases from injecting uncurated
heading branches into the project navigation.

## Maintaining the documentation

Authoring rules, architecture structure, API selection, and traceability
maintenance are documented in
[Documentation Approach](documentation-style.md#architecture-document-structure).
