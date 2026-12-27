# SPDX-License-Identifier: BSD-3-Clause

include ../../scripts/checkout-path.mk
CROSS_COMPILE ?= arm-linux-gnueabihf-
CC := $(CROSS_COMPILE)gcc
LD := $(CROSS_COMPILE)ld
OBJCOPY := $(CROSS_COMPILE)objcopy
OBJDUMP := $(CROSS_COMPILE)objdump
PROJECT_DIR := $(abspath ../..)
BUILD_DIR ?= $(PROJECT_DIR)/build/guest/monitor

CFLAGS := -mcpu=cortex-a9 -marm -mfloat-abi=soft -O2 -ffreestanding \
	-fno-builtin -fno-pie -fno-stack-protector -nostdlib -Wall -Wextra \
	-Werror
ASFLAGS := $(CFLAGS)
LDFLAGS := -T $(CURDIR)/linker.ld -nostdlib

START_OBJ := $(BUILD_DIR)/start.o
EXCEPTION_OBJ := $(BUILD_DIR)/exception.o
CONSOLE_OBJ := $(BUILD_DIR)/console.o
MONITOR_ELF := $(BUILD_DIR)/monitor.elf
MONITOR_BIN := $(BUILD_DIR)/monitor.bin

.PHONY: all clean disassemble

all: $(MONITOR_ELF) $(MONITOR_BIN)

$(BUILD_DIR):
	mkdir -p $@

$(START_OBJ): start.S | $(BUILD_DIR)
	$(CC) $(ASFLAGS) -c -o $@ $<

$(CONSOLE_OBJ): console.c $(PROJECT_DIR)/include/uapi/ape_linux.h | $(BUILD_DIR)
	$(CC) $(CFLAGS) -I$(PROJECT_DIR)/include/uapi -c -o $@ $<

$(EXCEPTION_OBJ): exception.S | $(BUILD_DIR)
	$(CC) $(ASFLAGS) -c -o $@ $<

$(MONITOR_ELF): $(START_OBJ) $(EXCEPTION_OBJ) $(CONSOLE_OBJ) linker.ld
	$(LD) $(LDFLAGS) -o $@ $(START_OBJ) $(EXCEPTION_OBJ) $(CONSOLE_OBJ)

$(MONITOR_BIN): $(MONITOR_ELF)
	$(OBJCOPY) -O binary $< $@

disassemble: $(MONITOR_ELF)
	$(OBJDUMP) -d $<

clean:
	@set -e; . "$(PROJECT_DIR)/scripts/lib/build-output.sh"; \
		check_build_output_path "$(BUILD_DIR)" "$(PROJECT_DIR)"; \
		$(RM) -- "$(START_OBJ)" "$(EXCEPTION_OBJ)" "$(CONSOLE_OBJ)" "$(MONITOR_ELF)" "$(MONITOR_BIN)"
