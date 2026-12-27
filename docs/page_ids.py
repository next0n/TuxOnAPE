#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Stable Doxygen page identifiers for repository Markdown documents.

Doxygen's automatically derived Markdown identifiers changed between releases
(notably in how path separators are encoded). Keep the identifiers owned by
the project so navigation and generated links are portable across hosts.
"""


PAGE_IDS = {
	"LICENSES/README.md": "repository_licensing",
	"docs/README.md": "documentation_build",
	"docs/documentation-style.md": "documentation_approach",
	"docs/architecture/system.md": "architecture_system",
	"docs/architecture/host-nfs-server.md": "architecture_host_nfs_server",
	"docs/architecture/linux-kernel.md": "architecture_linux_kernel",
	"docs/architecture/ape-service.md": "architecture_ape_service",
	"docs/architecture/ape-kmd.md": "architecture_ape_kmd",
	"docs/architecture/shared-abi.md": "architecture_shared_abi",
	"docs/architecture/a9-boot-monitor.md": "architecture_a9_boot_monitor",
	"docs/architecture/a9-linux.md": "architecture_a9_linux",
	"docs/architecture/a9-userspace.md": "architecture_a9_userspace",
	"docs/architecture/ubuntu-userspace.md": "architecture_ubuntu_userspace",
	"docs/verification/README.md": "verification_documentation",
	"docs/verification/system.md": "verification_system_design",
	"docs/verification/components.md": "verification_component_design",
	"docs/guides/getting-started.md": "guide_getting_started",
	"docs/guides/building.md": "guide_building",
	"docs/guides/operating.md": "guide_operating",
	"docs/guides/networking.md": "guide_networking",
	"docs/guides/nfs.md": "guide_nfs",
	"docs/guides/performance.md": "guide_performance",
	"docs/guides/troubleshooting.md": "guide_troubleshooting",
	"docs/implementation/ape-linux.md": "implementation_ape_linux",
	"docs/implementation/diagnostics.md": "implementation_diagnostics",
	"docs/implementation/a9-linux.md": "implementation_a9_linux",
	"docs/implementation/a9-userspace.md": "implementation_a9_userspace",
	"docs/implementation/ubuntu-userspace.md":
		"implementation_ubuntu_userspace",
	"host/README.md": "source_ape_service",
	"host/tools/README.md": "source_ape_service_tools",
	"host/module/README.md": "source_ape_kmd",
	"guest/README.md": "source_a9_software",
	"guest/monitor/README.md": "source_a9_boot_monitor",
	"guest/kernel/README.md": "source_a9_linux",
	"guest/buildroot/README.md": "source_a9_userspace",
	"guest/ubuntu/README.md": "source_ubuntu_userspace",
	"diagnostic/README.md": "source_diagnostics",
	"tests/README.md": "test_execution_guide",
}


if len(set(PAGE_IDS.values())) != len(PAGE_IDS):
	raise RuntimeError("Doxygen page identifiers must be unique")


PAGE_SOURCES = {f"{identifier}.html": source
			for source, identifier in PAGE_IDS.items()}
