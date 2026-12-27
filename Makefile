# SPDX-License-Identifier: BSD-3-Clause

include scripts/checkout-path.mk
.DEFAULT_GOAL := buildroot

.PHONY: all help host buildroot ubuntu diagnostic docs traceability verify verify-case verify-system verify-hardware verify-all \
	verification-report verification-list \
	verification-results host-module host-tools host-test-tools unfs3 monitor dtb diagnostic-probes \
	diagnostic-rootfs kernel buildroot-rootfs nfsroot-initramfs ubuntu-rootfs ubuntu ubuntu-manifest buildroot-manifest check \
	check-host check-guest check-abi check-build check-docs check-traceability check-shell check-nfs check-unfs3 check-patches check-tree \
	fetch-kernel fetch-buildroot fetch-unfs3 fetch-ubuntu verify-sources kernel-menuconfig \
	buildroot-menuconfig kernel-defconfig buildroot-defconfig \
	host-clean host-module-clean host-tools-clean unfs3-clean monitor-clean dtb-clean docs-clean \
	diagnostic-clean manifest-clean kernel-clean \
	buildroot-clean kernel-distclean buildroot-distclean clean distclean
.PHONY: clean-host clean-kernel clean-buildroot clean-ubuntu

all: host buildroot ubuntu diagnostic host-test-tools

host: host-module host-tools unfs3

buildroot: host buildroot-manifest

diagnostic: host monitor dtb kernel diagnostic-rootfs diagnostic-probes

help:
	@echo "TuxOnAPE (default: buildroot):"
	@echo "  buildroot | ubuntu     fetch/build one complete runnable configuration"
	@echo "  diagnostic             host components, diagnostic guest, and probes"
	@echo "  all                    both configurations, diagnostics, and test helpers"
	@echo "  host                   host module, apectl, and project-local UNFS3"
	@echo "  host-module | host-tools | host-test-tools | unfs3"
	@echo "  monitor | kernel | dtb | buildroot-rootfs | ubuntu-rootfs"
	@echo "  nfsroot-initramfs | diagnostic-rootfs | diagnostic-probes"
	@echo "                         build individual components (fetch missing inputs)"
	@echo "  buildroot-manifest | ubuntu-manifest"
	@echo "                         build profile artifacts and record their identities"
	@echo "  fetch-kernel | fetch-buildroot | fetch-unfs3 | fetch-ubuntu"
	@echo "                         obtain/reuse pinned sources without replacing local changes"
	@echo "  kernel-menuconfig | buildroot-menuconfig"
	@echo "                         edit/save tracked minimal configuration"
	@echo "  kernel-defconfig | buildroot-defconfig"
	@echo "                         reset output configuration from tracked inputs"
	@echo "  check                  development consistency checks, without A9 execution"
	@echo "  verify-all HARDWARE=1  run every automated verification case in one report"
	@echo "  verify                 hardware-free component verification and report"
	@echo "  verify-hardware HARDWARE=1"
	@echo "                         prepare/run ALL hardware cases, including KMD validation"
	@echo "  verify-system HARDWARE=1"
	@echo "                         prepare/run default system cases only"
	@echo "  verify-case CASE=ID [HARDWARE=1]"
	@echo "                         prepare/run one case"
	@echo "  verification-list | verification-results | docs | traceability"
	@echo "  docs                   HTML documentation (requires Doxygen and Graphviz)"
	@echo "  verify-sources         obtain/verify the complete pinned source checkout"
	@echo "  clean                  remove build outputs and Ubuntu root; keep sources and downloads"
	@echo "  clean-host | clean-kernel | clean-buildroot | clean-ubuntu"
	@echo "                         remove only the selected component output"
	@echo "  distclean              alias for clean"

host-module:
	$(MAKE) -C host/module

host-tools:
	$(MAKE) -C host/tools

# Serialize recursive makes which share build/host/tools. This also ensures
# that a complete `all` build includes apectl and every test helper.
host-test-tools: host-tools
	$(MAKE) -C host/tools test-tools

unfs3: fetch-unfs3
	+./host/unfs3/build.sh

monitor:
	$(MAKE) -C guest/monitor

dtb:
	$(MAKE) -C guest/dtb

diagnostic-probes:
	$(MAKE) -C diagnostic probes

diagnostic-rootfs:
	$(MAKE) -C diagnostic diagnostic-rootfs

kernel: fetch-kernel
	+./guest/kernel/build.sh

buildroot-rootfs: fetch-buildroot
	+./guest/buildroot/build.sh

nfsroot-initramfs: buildroot-rootfs
	./guest/buildroot/make-nfsroot-initramfs.sh

ubuntu-rootfs:
	./guest/ubuntu/prepare.sh

ubuntu: host ubuntu-manifest

ubuntu-manifest: monitor dtb kernel unfs3 ubuntu-rootfs
	./guest/ubuntu/image-manifest.sh

buildroot-manifest: monitor dtb kernel buildroot-rootfs nfsroot-initramfs
	./guest/image-manifest.sh

check: check-host check-guest check-abi check-build check-docs check-shell check-nfs check-patches check-tree \
	verify-sources

check-host: host-tools check-build
	$(MAKE) -C host/tools check
	python3 tests/check_crash_reports_test.py
	python3 tests/check_kmd_lifecycle_test.py
	python3 tests/check_runtime_dispatch_test.py
	python3 tests/check_outbound_nat_cleanup.py

check-abi:
	python3 tests/check_abi.py

check-guest:
	python3 tests/check_guest_transports.py
	python3 tests/check_monitor_descriptor.py
	python3 tests/check_guest_services_test.py
	python3 tests/check_guest_crash_publisher.py
	python3 tests/check_guest_lifecycle_test.py
	python3 tests/check_shared_ordering.py

check-build:
	python3 tests/check_build_profiles.py
	python3 tests/check_source_fetch_test.py
	python3 tests/check_ubuntu_cache_test.py

check-docs: check-traceability
	python3 tests/check_feature_dependencies.py
	python3 tests/check_docs.py
	python3 tests/check_interface_inventory.py
	python3 tests/check_render_html.py
	python3 tests/check_verification_test.py

check-traceability:
	python3 docs/generate_traceability.py --check
	python3 tests/run_verification.py --check

check-shell:
	shellcheck -x scripts/ape-linux scripts/lib/*.sh guest/*.sh guest/kernel/*.sh guest/ubuntu/*.sh \
		guest/buildroot/*.sh \
		guest/buildroot/nfsroot-init \
		guest/buildroot/rootfs-overlay/etc/init.d/* tests/*.sh \
		host/tools/tests/*.sh

check-nfs: check-unfs3
	./tests/ape-nfs-init-test.sh
	./tests/ape-nfsroot-init-test.sh

check-unfs3: unfs3
	./tests/ape-unfs3-test.sh

check-patches: fetch-kernel
	python3 tests/check_kernel_patch_application.py
	./tests/check_kernel_patches.sh

check-tree:
	./tests/check_tree.sh

fetch-kernel:
	./guest/kernel/fetch.sh

fetch-buildroot:
	./guest/buildroot/fetch.sh

fetch-unfs3:
	./host/unfs3/fetch.sh

fetch-ubuntu:
	./guest/ubuntu/fetch.sh

verify-sources: fetch-kernel fetch-buildroot fetch-unfs3
	./guest/verify-sources.sh

traceability:
	python3 docs/generate_traceability.py --write

verification-report:
	+python3 tests/run_verification.py --suite component

verify: verification-report

verify-case:
	@test -n "$(CASE)" || { \
		echo "usage: make verify-case CASE=verification.NAME [HARDWARE=1]" >&2; \
		exit 2; \
	}
	+python3 tests/run_verification.py --case "$(CASE)" $(if $(filter 1,$(HARDWARE)),--hardware,)

verify-system:
	@test "$(HARDWARE)" = 1 || { \
		echo "verify-system runs disruptive A9 tests; repeat with HARDWARE=1" >&2; \
		exit 2; \
	}
	+python3 tests/run_verification.py --suite system --hardware

verify-all:
	@test "$(HARDWARE)" = 1 || { \
		echo "verify-all runs disruptive A9 tests; repeat with HARDWARE=1" >&2; exit 2; }
	+python3 tests/run_verification.py --all --hardware

verify-hardware:
	@test "$(HARDWARE)" = 1 || { \
		echo "verify-hardware runs all disruptive hardware cases; repeat with HARDWARE=1" >&2; exit 2; }
	+python3 tests/run_verification.py --all-hardware --hardware

verification-list:
	python3 tests/run_verification.py --list

verification-results:
	@. "$(CURDIR)/scripts/lib/build-output.sh"; check_fixed_build_path "$(CURDIR)/build/docs"
	@mkdir -p build/docs
	python3 tests/run_verification.py --doxygen-results \
		build/docs/verification-results.dox

docs: check-traceability verification-results
	@command -v doxygen >/dev/null 2>&1 || { \
		echo "doxygen is required for 'make docs'; install: sudo apt-get install doxygen graphviz" >&2; exit 1; }
	@command -v dot >/dev/null 2>&1 || { \
		echo "Graphviz (dot) is required for 'make docs'; install: sudo apt-get install graphviz" >&2; exit 1; }
	@set -e; . "$(CURDIR)/scripts/lib/build-output.sh"; \
		check_fixed_build_path "$(CURDIR)/build/docs/html"; \
		$(RM) -r --one-file-system -- build/docs/html
	doxygen docs/Doxyfile
	python3 docs/render_html.py build/docs/html

kernel-menuconfig: fetch-kernel
	+./guest/kernel/configure.sh menuconfig

buildroot-menuconfig: fetch-buildroot
	+./guest/buildroot/configure.sh menuconfig

kernel-defconfig: fetch-kernel
	+./guest/kernel/configure.sh defconfig

buildroot-defconfig: fetch-buildroot
	+./guest/buildroot/configure.sh defconfig

host-clean: host-module-clean host-tools-clean unfs3-clean

host-module-clean:
	$(MAKE) -C host/module clean

host-tools-clean:
	$(MAKE) -C host/tools clean

unfs3-clean:
	./host/unfs3/build.sh --clean

monitor-clean:
	$(MAKE) -C guest/monitor clean

dtb-clean:
	$(MAKE) -C guest/dtb clean

diagnostic-clean:
	$(MAKE) -C diagnostic clean

manifest-clean:
	@set -e; . "$(CURDIR)/scripts/lib/build-output.sh"; \
		check_fixed_build_path "$(CURDIR)/build"; \
		$(RM) -- build/ape-image-manifest.txt build/ape-image-manifest-ubuntu.txt

docs-clean:
	@set -e; . "$(CURDIR)/scripts/lib/build-output.sh"; \
		check_fixed_build_path "$(CURDIR)/build/docs"; \
		$(RM) -r --one-file-system -- build/docs

kernel-clean:
	@. "$(CURDIR)/scripts/lib/build-output.sh"; check_fixed_build_path "$(CURDIR)/build/linux-6.12"
	@mkdir -p build
	@flock -n -E 75 build/.kernel-output.lock $(MAKE) -C external/linux-6.12 \
		O=$(CURDIR)/build/linux-6.12 ARCH=arm \
		CROSS_COMPILE=arm-linux-gnueabihf- clean || { \
		status=$$?; [ $$status -ne 75 ] || echo "kernel output is busy" >&2; \
		exit $$status; }

buildroot-clean:
	@. "$(CURDIR)/scripts/lib/build-output.sh"; check_fixed_build_path "$(CURDIR)/build/buildroot"
	@mkdir -p build
	@flock -n -E 75 build/.buildroot-output.lock $(MAKE) -C external/buildroot \
		O=$(CURDIR)/build/buildroot clean || { \
		status=$$?; [ $$status -ne 75 ] || echo "Buildroot output is busy" >&2; \
		exit $$status; }

clean-host: host-clean

clean-kernel: kernel-distclean

clean-buildroot: buildroot-distclean

clean-ubuntu:
	./guest/ubuntu/prepare.sh --clean
	@set -e; . "$(CURDIR)/scripts/lib/build-output.sh"; \
		check_fixed_build_path "$(CURDIR)/build"; \
		$(RM) -- build/ape-image-manifest-ubuntu.txt

clean: clean-ubuntu
	$(MAKE) clean-host clean-kernel clean-buildroot monitor-clean dtb-clean diagnostic-clean manifest-clean docs-clean
	@set -e; . "$(CURDIR)/scripts/lib/build-output.sh"; \
		check_fixed_build_path "$(CURDIR)/build/guest/nfsroot"; \
		$(RM) -r --one-file-system -- build/guest/nfsroot

kernel-distclean:
	@. "$(CURDIR)/scripts/lib/build-output.sh"; check_fixed_build_path "$(CURDIR)/build/linux-6.12"
	@mkdir -p build
	@flock -n -E 75 build/.kernel-output.lock $(RM) -r --one-file-system -- build/linux-6.12 || { \
		status=$$?; [ $$status -ne 75 ] || echo "kernel output is busy" >&2; \
		exit $$status; }

buildroot-distclean:
	@. "$(CURDIR)/scripts/lib/build-output.sh"; check_fixed_build_path "$(CURDIR)/build/buildroot"
	@mkdir -p build
	@flock -n -E 75 build/.buildroot-output.lock $(RM) -r --one-file-system -- build/buildroot || { \
		status=$$?; [ $$status -ne 75 ] || echo "Buildroot output is busy" >&2; \
		exit $$status; }

distclean: clean
