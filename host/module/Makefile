# SPDX-License-Identifier: GPL-2.0-only

include ../../scripts/checkout-path.mk
KDIR ?= /lib/modules/$(shell uname -r)/build
PROJECT_DIR := $(abspath ../..)
BUILD_DIR ?= $(PROJECT_DIR)/build/host/module
MODULE_SOURCES := Kbuild ape_linux_host.c tegra_bwmgr_compat.h

.PHONY: all clean

all:
	+@set -e; \
	case "$(firstword $(MAKEFLAGS))" in \
		-*) ;; \
		*[nqt]*) exit 0 ;; \
	esac; \
	. "$(PROJECT_DIR)/scripts/lib/build-output.sh"; \
	lock_build_output "$(BUILD_DIR)" "$(PROJECT_DIR)" "$(KDIR)"; \
	resolve_build_path -f "$(KDIR)"; \
	context="$$build_path"; \
	test -d "$$context"; \
	reject_source_overlap "$$context" || { echo "module output overlaps selected kernel tree" >&2; exit 1; }; \
	require_build_output module "$(PROJECT_DIR)" build; \
	check_fixed_build_path "$$build_output/.tmp_versions"; \
	for source in $(MODULE_SOURCES); do \
		ln -sfnT -- "$(CURDIR)/$$source" "$$build_output/$$source"; \
	done; \
	record="$$build_output/kernel-build-path"; \
	if [ ! -f "$$record" ] || ! printf '%s\n' "$$context" | cmp -s - "$$record"; then \
		$(RM) "$$build_output/ape_linux_host.ko" "$$build_output/ape_linux_host.o" \
			"$$build_output/ape_linux_host.mod.o"; \
		temporary=$$(mktemp "$$record.XXXXXX"); \
		trap 'rm -f -- "$$temporary"' EXIT; \
		printf '%s\n' "$$context" > "$$temporary"; \
		mv -fT -- "$$temporary" "$$record"; \
	fi; \
	$(MAKE) -C "$$context" M="$$build_output" \
		APE_LINUX_UAPI_DIR=$(PROJECT_DIR)/include/uapi modules

clean:
	@set -e; \
	. "$(PROJECT_DIR)/scripts/lib/build-output.sh"; \
	lock_build_output "$(BUILD_DIR)" "$(PROJECT_DIR)" "$(KDIR)"; \
	require_build_output module "$(PROJECT_DIR)" clean; \
	$(RM) -r --one-file-system -- "$$build_output"
