<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Repository Licensing

Project-authored userspace tools, scripts, build support, shared protocol
headers, monitor and diagnostic code, device tree, configuration, and
documentation are licensed under the BSD 3-Clause License unless an individual
file says otherwise. The conventional top-level `LICENSE` contains this
default license; the identical canonical text is retained as
`LICENSES/BSD-3-Clause.txt` for SPDX-oriented license discovery.

The out-of-tree host kernel module under `host/module/` is licensed under
GPL-2.0-only. The patches under `guest/kernel/patches/` modify Linux and are
licensed according to the license of each affected Linux file; newly added
in-kernel files are GPL-2.0-only. The GPL version 2 license text is provided in
`GPL-2.0-only.txt`.

## Third-party code included in the repository

- **Doxygen Awesome CSS 2.5.0** uses the MIT License. Its copyright and
  license text are in `docs/theme/LICENSE.MIT`.
- **Mermaid 12.2.0** uses the MIT License. Its copyright and license text are
  in `docs/vendor/mermaid/LICENSE.MIT`. The unmodified browser bundle
  `docs/vendor/mermaid/mermaid.min.js` also retains its embedded third-party
  notices, including MIT notices for Lodash and code used by Cytoscape.
  The bundle includes DOMPurify 3.4.12 under its upstream Apache-2.0 or
  MPL-2.0 terms. This repository relies on the Apache-2.0 option and
  provides the text in `LICENSES/Apache-2.0.txt`. Retain these notices when
  redistributing the generated documentation.
- **NVIDIA EMC bandwidth-manager declarations** in
  `host/module/tegra_bwmgr_compat.h` retain the NVIDIA copyright notice
  and are included in the GPL-2.0-only host module.

## Fetched and installed dependencies

Linux, Buildroot, and the BSD-licensed UNFS3 server are fetched into
`external/`. The Buildroot and Ubuntu guest packages and installed host
dependencies, including libfdt and libtirpc, retain their upstream licenses.
The source release distributes the configurations and build recipes.
For redistribution of generated images or binaries, consult the licenses
and notices for the actual packages shipped. Buildroot provides the
`legal-info` target, and Ubuntu records package notices in
`/usr/share/doc/<package>/copyright`.

The kernel modifications are distributed on GPL-2.0 terms as described
above. The browser assets ship separately from the GPL-2.0-only kernel
code and execute in the documentation viewer. Apache-2.0 code would be
incompatible if combined with GPL-2.0-only code into a single work. The
Mermaid bundle is used only in the documentation.

The TuxOnAPE logo features Tux, the Linux penguin, originally created by
Larry Ewing. Tux may be used, including commercially, with appropriate
attribution (https://www.kernel.org/faq.html). The logo was created with
the assistance of OpenAI's image generation tools. The repository's
default BSD 3-Clause License does not extend to third-party rights in
the Tux character.
