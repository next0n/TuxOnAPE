# SPDX-License-Identifier: BSD-3-Clause

include ../../scripts/checkout-path.mk
CC ?= cc
PROJECT_DIR := $(abspath ../..)
BUILD_DIR ?= $(PROJECT_DIR)/build/host/tools
TEST_DIR := tests
CPPFLAGS += -iquote . -I$(PROJECT_DIR)/include/uapi -I$(PROJECT_DIR)/include
CFLAGS ?= -O2 -g
CFLAGS += -Wall -Wextra -Werror
LDLIBS += -lfdt

APECTL := $(BUILD_DIR)/apectl
CONSOLE_SELFTEST := $(BUILD_DIR)/ape-console-selftest
NET_SELFTEST := $(BUILD_DIR)/ape-net-selftest
CONTROL_SELFTEST := $(BUILD_DIR)/ape-control-selftest
SERVICES_SELFTEST := $(BUILD_DIR)/ape-services-selftest
CRASH_SELFTEST := $(BUILD_DIR)/ape-crash-selftest
IMAGE_SELFTEST := $(BUILD_DIR)/linux-image-selftest
STATUS_SELFTEST := $(BUILD_DIR)/ape-status-selftest
METRICS_SELFTEST := $(BUILD_DIR)/ape-metrics-selftest
DIAGNOSTIC_SELFTEST := $(BUILD_DIR)/ape-diagnostic-console-selftest
DEVICE_SELFTEST := $(BUILD_DIR)/ape-device-selftest
ALLOC_RACE_TEST := $(BUILD_DIR)/ape-alloc-race-test
LIFETIME_TEST := $(BUILD_DIR)/ape-lifetime-test
IOCTL_FAULT_TEST := $(BUILD_DIR)/ape-ioctl-fault-test
CLI_SELFTEST := $(TEST_DIR)/ape_cli_test.sh
LAUNCHER_SELFTEST := $(PROJECT_DIR)/tests/ape-launcher-policy-test.sh

.PHONY: all test-tools check clean

all: $(APECTL)

test-tools: $(CONSOLE_SELFTEST) $(NET_SELFTEST) $(CONTROL_SELFTEST) \
	$(SERVICES_SELFTEST) $(CRASH_SELFTEST) $(IMAGE_SELFTEST) $(ALLOC_RACE_TEST) \
	$(STATUS_SELFTEST) $(LIFETIME_TEST) $(IOCTL_FAULT_TEST) $(DEVICE_SELFTEST)

$(BUILD_DIR):
	mkdir -p $@

$(APECTL): apectl.c ape_diagnostics.c ape_session.c ape_device.c \
		ape_terminal.c ape_tap.c linux_image.c \
		ape_console.c ape_net.c ape_control.c ape_services.c ape_crash.c ape_ring.h \
		ape_crash_log.c ape_status.c ape_metrics.c ape_record.c ape_record.h ape_diagnostics.h ape_session.h ape_device.h \
		ape_terminal.h ape_tap.h \
		linux_image.h \
		ape_console_host.h ape_net_host.h ape_control_host.h \
		ape_services_host.h ape_crash_host.h \
		ape_crash_log.h ape_log_file.h ape_status.h ape_metrics.h \
		$(PROJECT_DIR)/include/uapi/ape_linux.h \
		$(PROJECT_DIR)/include/ape_net.h \
		$(PROJECT_DIR)/include/ape_control.h \
		$(PROJECT_DIR)/include/ape_services.h \
		$(PROJECT_DIR)/include/ape_crash.h \
		$(PROJECT_DIR)/include/uapi/ape_linux.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ apectl.c ape_diagnostics.c \
		ape_session.c ape_device.c ape_terminal.c ape_tap.c linux_image.c \
		ape_console.c ape_net.c \
		ape_control.c ape_services.c ape_crash.c ape_crash_log.c ape_status.c \
		ape_metrics.c ape_record.c \
		$(LDLIBS)

$(CONSOLE_SELFTEST): $(TEST_DIR)/ape_console_test.c ape_console.c ape_terminal.c ape_terminal.h ape_log_file.h ape_ring.h \
		ape_console_host.h $(PROJECT_DIR)/include/uapi/ape_linux.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ \
		$(TEST_DIR)/ape_console_test.c ape_console.c ape_terminal.c

$(NET_SELFTEST) $(CONTROL_SELFTEST) $(SERVICES_SELFTEST) $(CRASH_SELFTEST): $(TEST_DIR)/ape_attach_test.h

$(NET_SELFTEST): $(TEST_DIR)/ape_net_test.c $(TEST_DIR)/ape_net_cases.h ape_net.c ape_net_host.h ape_ring.h \
		$(PROJECT_DIR)/include/ape_net.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ $(TEST_DIR)/ape_net_test.c ape_net.c

$(CONTROL_SELFTEST): $(TEST_DIR)/ape_control_test.c ape_control.c ape_control_host.h \
		$(PROJECT_DIR)/include/ape_control.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ $(TEST_DIR)/ape_control_test.c \
		ape_control.c

$(SERVICES_SELFTEST): $(TEST_DIR)/ape_services_test.c ape_services.c ape_ring.h \
		ape_services_host.h \
		$(PROJECT_DIR)/include/ape_services.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ $(TEST_DIR)/ape_services_test.c \
		ape_services.c

$(CRASH_SELFTEST): $(TEST_DIR)/ape_crash_test.c ape_crash.c ape_crash_host.h \
		ape_crash_log.c ape_crash_log.h ape_log_file.h \
		$(PROJECT_DIR)/include/ape_crash.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ $(TEST_DIR)/ape_crash_test.c \
		ape_crash.c ape_crash_log.c

$(IMAGE_SELFTEST): $(TEST_DIR)/linux_image_test.c linux_image.c linux_image.h \
		$(PROJECT_DIR)/include/uapi/ape_linux.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ $(TEST_DIR)/linux_image_test.c \
		linux_image.c $(LDLIBS)

$(STATUS_SELFTEST): $(TEST_DIR)/ape_status_test.c ape_status.c ape_status.h ape_record.c ape_record.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ $(TEST_DIR)/ape_status_test.c \
		ape_status.c ape_record.c

$(METRICS_SELFTEST): $(TEST_DIR)/ape_metrics_test.c ape_metrics.c ape_metrics.h ape_record.c ape_record.h ape_ring.h \
		ape_device.c ape_device.h ape_console.c ape_console_host.h ape_net.c ape_net_host.h \
		$(PROJECT_DIR)/include/ape_net.h \
		$(PROJECT_DIR)/include/uapi/ape_linux.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ $(TEST_DIR)/ape_metrics_test.c \
		ape_metrics.c ape_record.c ape_device.c ape_console.c ape_net.c

$(DIAGNOSTIC_SELFTEST): $(TEST_DIR)/ape_diagnostic_console_test.c ape_diagnostics.c \
		ape_diagnostics.h ape_log_file.h ape_device.c ape_device.h ape_console.c ape_console_host.h linux_image.c linux_image.h ape_ring.h \
		$(PROJECT_DIR)/include/uapi/ape_linux.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ $(TEST_DIR)/ape_diagnostic_console_test.c \
		ape_diagnostics.c ape_device.c ape_console.c linux_image.c $(LDLIBS) -Wl,--wrap=open -Wl,--wrap=ioctl -Wl,--wrap=write

$(DEVICE_SELFTEST): $(TEST_DIR)/ape_device_test.c ape_device.c ape_device.h ape_console.c ape_console_host.h ape_ring.h \
		$(PROJECT_DIR)/include/uapi/ape_linux.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ $(TEST_DIR)/ape_device_test.c \
		ape_device.c ape_console.c -Wl,--wrap=open -Wl,--wrap=ioctl

$(ALLOC_RACE_TEST): $(TEST_DIR)/ape_alloc_race_test.c \
		$(PROJECT_DIR)/include/uapi/ape_linux.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -pthread -o $@ \
		$(TEST_DIR)/ape_alloc_race_test.c

$(LIFETIME_TEST): $(TEST_DIR)/ape_lifetime_test.c \
		$(PROJECT_DIR)/include/uapi/ape_linux.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ \
		$(TEST_DIR)/ape_lifetime_test.c

$(IOCTL_FAULT_TEST): $(TEST_DIR)/ape_ioctl_fault_test.c \
		$(PROJECT_DIR)/include/uapi/ape_linux.h | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ \
		$(TEST_DIR)/ape_ioctl_fault_test.c


check: $(APECTL) $(CONSOLE_SELFTEST) $(NET_SELFTEST) $(CONTROL_SELFTEST) \
	$(SERVICES_SELFTEST) $(CRASH_SELFTEST) $(IMAGE_SELFTEST) $(STATUS_SELFTEST) \
	$(METRICS_SELFTEST) $(DEVICE_SELFTEST) $(DIAGNOSTIC_SELFTEST)
	APECTL=$(APECTL) sh $(CLI_SELFTEST)
	$(LAUNCHER_SELFTEST)
	STATUS_PUBLISHER=$(STATUS_SELFTEST) sh $(PROJECT_DIR)/tests/ape-launcher-lifecycle-test.sh
	$(CONSOLE_SELFTEST)
	$(NET_SELFTEST)
	$(CONTROL_SELFTEST)
	$(SERVICES_SELFTEST)
	$(CRASH_SELFTEST)
	$(IMAGE_SELFTEST)
	$(STATUS_SELFTEST)
	$(METRICS_SELFTEST)
	$(DEVICE_SELFTEST)
	$(DIAGNOSTIC_SELFTEST)

clean:
	@set -e; . "$(PROJECT_DIR)/scripts/lib/build-output.sh"; \
		check_build_output_path "$(BUILD_DIR)" "$(PROJECT_DIR)"; \
		$(RM) -- "$(APECTL)" "$(CONSOLE_SELFTEST)" "$(NET_SELFTEST)" "$(CONTROL_SELFTEST)" \
		"$(SERVICES_SELFTEST)" "$(CRASH_SELFTEST)" "$(IMAGE_SELFTEST)" "$(STATUS_SELFTEST)" \
		"$(METRICS_SELFTEST)" "$(DIAGNOSTIC_SELFTEST)" "$(DEVICE_SELFTEST)" "$(ALLOC_RACE_TEST)" \
		"$(LIFETIME_TEST)" "$(IOCTL_FAULT_TEST)"
