# SPDX-License-Identifier: BSD-3-Clause

include ../scripts/checkout-path.mk
CROSS_COMPILE ?= arm-linux-gnueabihf-
CC := $(CROSS_COMPILE)gcc
LD := $(CROSS_COMPILE)ld
OBJCOPY := $(CROSS_COMPILE)objcopy
INIT_CC := $(CROSS_COMPILE)gcc
PROJECT_DIR := $(abspath ..)
BUILD_DIR ?= $(PROJECT_DIR)/build/diagnostic
INIT := $(BUILD_DIR)/init
INITRAMFS := $(BUILD_DIR)/initramfs.cpio
PROBE_DIR := probes
override PROBE_BUILD_DIR := $(BUILD_DIR)/probes
check_probe_output = . "$(PROJECT_DIR)/scripts/lib/build-output.sh"; \
	check_build_output_path "$(BUILD_DIR)" "$(PROJECT_DIR)"; \
	check_fixed_build_path "$$build_output/probes"

ASFLAGS := -mcpu=cortex-a9 -marm -mfloat-abi=soft -ffreestanding -nostdlib

.PHONY: all clean probes diagnostic-rootfs initramfs check-probe-output

all: probes diagnostic-rootfs

probes: $(PROBE_BUILD_DIR)/handoff-test.bin \
	$(PROBE_BUILD_DIR)/fault-test.bin \
	$(PROBE_BUILD_DIR)/cpu-probe.bin \
	$(PROBE_BUILD_DIR)/timer-irq-test.bin

diagnostic-rootfs: $(INITRAMFS)

initramfs: diagnostic-rootfs

$(INIT): rootfs/init.c
	mkdir -p $(dir $@)
	$(INIT_CC) -Os -static -s -Wall -Wextra -o $@ $<

$(INITRAMFS): $(INIT)
	@set -e; \
	root=$$(mktemp -d "$(BUILD_DIR)/.initramfs-root.XXXXXX"); \
	trap 'rm -rf -- "$$root"' EXIT; \
	mkdir -p "$$root/dev" "$$root/proc" "$$root/sys"; \
	install -m 0755 "$(INIT)" "$$root/init"; \
	(cd "$$root" && find . -print | cpio -o -H newc) > "$(abspath $@)"

check-probe-output:
	@set -e; $(check_probe_output)

$(PROBE_BUILD_DIR): | check-probe-output
	mkdir -p "$@"

$(PROBE_BUILD_DIR)/handoff_test.o: $(PROBE_DIR)/handoff_test.S | $(PROBE_BUILD_DIR)
	$(CC) $(ASFLAGS) -c -o $@ $<

$(PROBE_BUILD_DIR)/handoff-test.elf: $(PROBE_BUILD_DIR)/handoff_test.o \
		$(PROBE_DIR)/handoff_test.ld
	$(LD) -T $(PROBE_DIR)/handoff_test.ld -nostdlib -o $@ \
		$(PROBE_BUILD_DIR)/handoff_test.o

$(PROBE_BUILD_DIR)/handoff-test.bin: $(PROBE_BUILD_DIR)/handoff-test.elf
	$(OBJCOPY) -O binary $< $@

$(PROBE_BUILD_DIR)/fault_test.o: $(PROBE_DIR)/fault_test.S | $(PROBE_BUILD_DIR)
	$(CC) $(ASFLAGS) -c -o $@ $<

$(PROBE_BUILD_DIR)/fault-test.elf: $(PROBE_BUILD_DIR)/fault_test.o \
		$(PROBE_DIR)/handoff_test.ld
	$(LD) -T $(PROBE_DIR)/handoff_test.ld -nostdlib -o $@ \
		$(PROBE_BUILD_DIR)/fault_test.o

$(PROBE_BUILD_DIR)/fault-test.bin: $(PROBE_BUILD_DIR)/fault-test.elf
	$(OBJCOPY) -O binary $< $@

$(PROBE_BUILD_DIR)/cpu_probe.o: $(PROBE_DIR)/cpu_probe.S | $(PROBE_BUILD_DIR)
	$(CC) $(ASFLAGS) -c -o $@ $<

$(PROBE_BUILD_DIR)/cpu-probe.elf: $(PROBE_BUILD_DIR)/cpu_probe.o \
		$(PROBE_DIR)/handoff_test.ld
	$(LD) -T $(PROBE_DIR)/handoff_test.ld -nostdlib -o $@ \
		$(PROBE_BUILD_DIR)/cpu_probe.o

$(PROBE_BUILD_DIR)/cpu-probe.bin: $(PROBE_BUILD_DIR)/cpu-probe.elf
	$(OBJCOPY) -O binary $< $@

$(PROBE_BUILD_DIR)/timer_irq_test.o: $(PROBE_DIR)/timer_irq_test.S | $(PROBE_BUILD_DIR)
	$(CC) $(ASFLAGS) -c -o $@ $<

$(PROBE_BUILD_DIR)/timer-irq-test.elf: $(PROBE_BUILD_DIR)/timer_irq_test.o \
		$(PROBE_DIR)/handoff_test.ld
	$(LD) -T $(PROBE_DIR)/handoff_test.ld -nostdlib -o $@ \
		$(PROBE_BUILD_DIR)/timer_irq_test.o

$(PROBE_BUILD_DIR)/timer-irq-test.bin: $(PROBE_BUILD_DIR)/timer-irq-test.elf
	$(OBJCOPY) -O binary $< $@

clean:
	@set -e; $(check_probe_output); \
		$(RM) -- "$(INIT)" "$(INITRAMFS)" \
		$(foreach probe,handoff-test fault-test cpu-probe timer-irq-test,"$$build_output/probes/$(probe).bin" "$$build_output/probes/$(probe).elf") \
		$(foreach probe,handoff_test fault_test cpu_probe timer_irq_test,"$$build_output/probes/$(probe).o")
