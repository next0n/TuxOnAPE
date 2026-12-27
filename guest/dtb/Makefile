# SPDX-License-Identifier: BSD-3-Clause

include ../../scripts/checkout-path.mk
DTC ?= dtc
PROJECT_DIR := $(abspath ../..)
BUILD_DIR ?= $(PROJECT_DIR)/build/guest/dtb
DTB := $(BUILD_DIR)/tegra210-ape.dtb

.PHONY: all clean

all: $(DTB)

$(BUILD_DIR):
	mkdir -p $@

$(DTB): tegra210-ape.dts | $(BUILD_DIR)
	$(DTC) -I dts -O dtb -o $@ $<

clean:
	@set -e; . "$(PROJECT_DIR)/scripts/lib/build-output.sh"; \
		check_build_output_path "$(BUILD_DIR)" "$(PROJECT_DIR)"; \
		$(RM) -- "$(DTB)"
