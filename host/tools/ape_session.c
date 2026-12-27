// SPDX-License-Identifier: BSD-3-Clause

#define _GNU_SOURCE

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "ape_control_host.h"
#include "ape_console_host.h"
#include "ape_crash_host.h"
#include "ape_crash_log.h"
#include "ape_device.h"
#include "ape_linux.h"
#include "ape_metrics.h"
#include <ape_net.h>
#include "ape_services_host.h"
#include "ape_session.h"
#include "ape_status.h"
#include "ape_tap.h"
#include "ape_terminal.h"
#include "linux_image.h"

#define APE_SHUTDOWN_TIMEOUT_MS 10000U
#define APE_START_GATE_TIMEOUT_MS 30000U
#define APE_GUEST_CRASH_EXIT 70

static volatile sig_atomic_t console_stop;
static volatile sig_atomic_t console_reset;
static uint64_t monotonic_milliseconds(void);

/**
 * Hold the first reset release until the frontend has prepared Host services.
 *
 * @param path One-shot gate pathname, or NULL to boot immediately.
 * @return 0 when the gate exists, or -1 after cancellation, timeout, or an
 * access error.
 */
static int wait_for_start_gate(const char *path)
{
	const struct timespec delay = { .tv_nsec = 10 * 1000 * 1000 };
	uint64_t deadline;

	if (!path)
		return 0;
	deadline = monotonic_milliseconds() + APE_START_GATE_TIMEOUT_MS;
	while (access(path, F_OK)) {
		if (errno != ENOENT) {
			fprintf(stderr, "cannot inspect APE start gate %s: %s\n",
				path, strerror(errno));
			return -1;
		}
		if (console_stop) {
			errno = EINTR;
			return -1;
		}
		if (monotonic_milliseconds() >= deadline) {
			fprintf(stderr, "timed out waiting for APE start gate %s\n",
				path);
			errno = ETIMEDOUT;
			return -1;
		}
		nanosleep(&delay, NULL);
	}
	return 0;
}

enum ape_session_state {
	APE_SESSION_INITIALIZING,
	APE_SESSION_BACKENDS_READY,
	APE_SESSION_MONITOR_READY,
	APE_SESSION_RUNNING,
	APE_SESSION_REBOOTING,
	APE_SESSION_STOPPING,
	APE_SESSION_STOPPED,
	APE_SESSION_FAILED,
};

struct ape_image_policy {
	const char *monitor_path;
	const char *kernel_path;
	const char *dtb_path;
	const char *initrd_path;
	const char *command_line;
	const char *nfs_export_path;
	const char *nfs_root_path;
	const char *crash_log_path;
	uint32_t timer_rate_hz;
};

struct ape_generation {
	struct ape_linux_image_layout layout;
	struct ape_control_host control;
	struct ape_control_snapshot control_snapshot;
	struct ape_services_host services;
	struct ape_crash_host crash;
	uint64_t shutdown_deadline;
	uint32_t number;
	uint32_t shutdown_sequence;
	uint32_t control_event_sequence;
	bool control_attached;
	bool console_established;
	bool lifecycle_ready;
	bool shutdown_requested;
	bool guest_stopped;
};

struct ape_session {
	struct ape_linux_info info;
	struct ape_device *device;
	struct ape_terminal *terminal;
	struct ape_tap *tap;
	struct ape_crash_snapshot *crash_snapshot;
	void *mapping;
};

static const char *session_state_name(enum ape_session_state state)
{
	static const char *const names[] = {
		[APE_SESSION_INITIALIZING] = "initializing",
		[APE_SESSION_BACKENDS_READY] = "backends-ready",
		[APE_SESSION_MONITOR_READY] = "monitor-ready",
		[APE_SESSION_RUNNING] = "running",
		[APE_SESSION_REBOOTING] = "rebooting",
		[APE_SESSION_STOPPING] = "stopping",
		[APE_SESSION_STOPPED] = "stopped",
		[APE_SESSION_FAILED] = "failed",
	};

	if ((unsigned int)state >= sizeof(names) / sizeof(names[0]))
		return "failed";
	return names[state];
}

static int publish_status(const struct ape_session_options *options,
			  enum ape_session_state state, uint32_t generation,
			  const char *reason)
{
	if (!ape_status_publish(options->status_path, session_state_name(state),
				generation, reason))
		return 0;
	fprintf(stderr, "cannot publish APE worker status: %s\n",
		strerror(errno));
	return -1;
}

static int publish_metrics(const struct ape_session_options *options,
			   const struct ape_session *session,
			   const struct ape_generation *generation)
{
	struct ape_device_activity activity;
	struct ape_runtime_metrics metrics;

	if (!options->metrics_path)
		return 0;
	ape_device_get_activity(session->device, &activity);
	if (ape_metrics_collect(&metrics, &activity, &session->info,
				session->mapping, ape_device_size(session->device),
				generation->number))
		goto fail;
	metrics.lifecycle_ready = generation->lifecycle_ready;
	if (!ape_metrics_publish(options->metrics_path, &metrics))
		return 0;

fail:
	fprintf(stderr, "cannot publish APE runtime metrics: %s\n", strerror(errno));
	return -1;
}

/**
 * Record an asynchronous request for orderly session termination.
 *
 * @param signal_number Delivered signal number; intentionally ignored.
 */
static void console_signal(int signal_number)
{
	(void)signal_number;
	console_stop = 1;
}

/**
 * Record an asynchronous request for a retained-session A9 reset.
 *
 * @param signal_number Delivered signal number; intentionally ignored.
 */
static void console_reset_signal(int signal_number)
{
	(void)signal_number;
	console_reset = 1;
}

static int install_session_signals(bool linux_session)
{
	struct sigaction action = { 0 };

	action.sa_handler = console_signal;
	sigemptyset(&action.sa_mask);
	if (sigaction(SIGINT, &action, NULL) ||
	    sigaction(SIGTERM, &action, NULL) ||
	    sigaction(SIGHUP, &action, NULL))
		return -1;
	action.sa_handler = linux_session ? console_reset_signal : SIG_IGN;
	return sigaction(SIGUSR1, &action, NULL);
}

/**
 * Read CLOCK_MONOTONIC for lifecycle deadlines.
 *
 * @return Monotonic milliseconds, or zero on clock failure.
 */
static uint64_t monotonic_milliseconds(void)
{
	struct timespec now;

	if (clock_gettime(CLOCK_MONOTONIC, &now))
		return 0;
	return (uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

/**
 * Deliver or retain combined mailbox bits and report device errors.
 *
 * @param device Running APE device.
 * @param events APE_LINUX_MBOX_* bits published by protocol helpers.
 * @return 0 when delivered or queued for event-loop retry, or -1 on error.
 */
static int ape_kick_a9(struct ape_device *device, uint32_t events)
{
	if (!ape_device_kick(device, events))
		return 0;
	fprintf(stderr, "APE doorbell kick failed: %s\n", strerror(errno));
	return -1;
}

/**
 * Print the monitor crash record or rejected boot-descriptor status.
 *
 * @param mapping Base of the complete A9 allocation mapping.
 */
static void report_monitor_failure(void *mapping, uint64_t size)
{
	volatile struct ape_linux_boot_desc *descriptor =
		mapping + APE_LINUX_BOOT_DESC_OFFSET;
	volatile struct ape_linux_crash_record *crash =
		mapping + APE_LINUX_CRASH_OFFSET;
	unsigned int i;

	if (size >= APE_LINUX_CRASH_OFFSET + sizeof(*crash) &&
	    ape_monitor_exception_valid(crash)) {
		fprintf(stderr,
			"A9 exception %" PRIu32 ": pc=%08" PRIx32
			" lr=%08" PRIx32 " cpsr=%08" PRIx32 " sp=%08" PRIx32 "\n",
			crash->exception, crash->pc, crash->lr, crash->cpsr, crash->sp);
		for (i = 0; i < 13; i++)
			fprintf(stderr, " r%-2u=%08" PRIx32 "%c", i,
				crash->registers[i], (i % 4 == 3) ? '\n' : ' ');
		fprintf(stderr,
			"\n dfsr=%08" PRIx32 " dfar=%08" PRIx32
			" ifsr=%08" PRIx32 " ifar=%08" PRIx32 "\n",
			crash->dfsr, crash->dfar, crash->ifsr, crash->ifar);
	} else if (size >= APE_LINUX_BOOT_DESC_OFFSET + sizeof(*descriptor) &&
		   ape_monitor_boot_rejected(descriptor)) {
		fprintf(stderr, "monitor reported Linux boot descriptor error: %" PRIu32
			"\n", descriptor->error);
	} else {
		fprintf(stderr, "monitor failure: early diagnostic details unavailable\n");
	}
}

/**
 * @ingroup ape_service_functions
 *
 * Load images and prepare the shared channels while reset is asserted.
 * Initialize and attach control, time/entropy and crash reporting in order
 * with the same nonzero generation. The caller prepares Ethernet separately
 * and binds the console after monitor readiness. On failure discard partial
 * views and keep the guest in reset.
 *
 * @param mapping Writable base of the complete A9 allocation.
 * @param allocation_size Size of @p mapping in bytes.
 * @param iova_base A9-visible base address corresponding to @p mapping.
 * @param images Immutable image paths and guest boot policy.
 * @param generation Supplies the generation number and receives the three views.
 * @return 0 with all three views attached, or -1 on load or protocol failure.
 */
static int ape_linux_prepare_shared(
	void *mapping, uint64_t allocation_size, uint64_t iova_base,
	const struct ape_image_policy *images,
	struct ape_generation *generation)
{
	ape_monitor_invalidate(mapping, allocation_size);
	if (ape_linux_image_load(mapping, allocation_size,
				 iova_base, images->monitor_path, images->kernel_path,
				 images->dtb_path, images->initrd_path,
				 images->command_line,
				 images->nfs_export_path, images->nfs_root_path,
				 images->timer_rate_hz,
				 &generation->layout))
		return -1;
	if (ape_control_host_initialize(mapping, allocation_size,
					generation->number) ||
	    ape_control_host_attach(&generation->control, mapping,
				    allocation_size)) {
		fprintf(stderr, "cannot initialize APE control channel: %s\n",
			strerror(errno));
		return -1;
	}
	if (ape_services_host_initialize(mapping, allocation_size,
					 generation->number) ||
	    ape_services_host_attach(&generation->services, mapping,
				     allocation_size)) {
		fprintf(stderr, "cannot initialize APE time/entropy services: %s\n",
			strerror(errno));
		return -1;
	}
	if (ape_crash_host_initialize(mapping, allocation_size,
				      generation->number) ||
	    ape_crash_host_attach(&generation->crash, mapping,
				  allocation_size)) {
		fprintf(stderr, "cannot initialize APE crash reporting: %s\n",
			strerror(errno));
		return -1;
	}
	generation->control_attached = true;
	return 0;
}

/**
 * @ingroup ape_service_functions
 *
 * Confirm reset and capture final bytes without notifying the stopped guest.
 *
 * @param session Retained device, mapping and terminal.
 * @param established Whether this generation successfully bound its console.
 * @return 0 after capture or an uninitialized early console, otherwise -1.
 */
static int stop_and_capture(struct ape_session *session, bool established)
{
	uint32_t ignored_kicks = 0;

	if (ape_device_stop(session->device) < 0) {
		fprintf(stderr, "STOP failed: %s; retrying before final capture\n",
			strerror(errno));
		if (ape_device_stop(session->device) < 0) {
			fprintf(stderr, "STOP retry failed: %s\n", strerror(errno));
			return -1;
		}
	}
	if (!session->terminal)
		return 0;
	if (ape_terminal_bind(session->terminal, session->mapping,
			      ape_device_size(session->device))) {
		/* A guest that failed very early may have no console header. */
		if (errno != ENODATA)
			return -1;
		if (!established)
			return 0;
		errno = EPROTO;
		return -1;
	}
	return ape_terminal_capture(session->terminal, &ignored_kicks) < 0 ? -1 : 0;
}

static void final_crash_observation(struct ape_session *session,
				    struct ape_generation *generation,
				    const char *path)
{
	if (!generation->crash.shared)
		return;
	if (__atomic_load_n(&generation->crash.shared->sequence, __ATOMIC_ACQUIRE) & 1U) {
		fprintf(stderr, "APE crash publication interrupted by reset\n");
		return;
	}
	ape_crash_log_process(&generation->crash, session->crash_snapshot, path);
}

/**
 * @ingroup ape_service_functions
 *
 * Stop the A9, capture remaining output and flush queued PTY input before
 * advancing the nonzero generation (wrap to one). Drain old eventfd wakeups,
 * reload images, reattach the
 * shared channels and discard TAP traffic on a best-effort basis. Clear pending shutdown
 * state. Keep the device, allocation, PTY and TAP descriptors. The caller
 * must abort on any failure and publish running only after the next boot.
 *
 * @param session Retained device, allocation, terminal and TAP resources.
 * @param images Immutable image and guest boot policy.
 * @param generation Advanced after STOP, final capture and PTY flush succeed.
 * @return 0 when the next generation is prepared, or -1 on failure.
 */
static int restart_generation(struct ape_session *session,
			      const struct ape_image_policy *images,
			      struct ape_generation *generation)
{
	int result = stop_and_capture(session, generation->console_established);

	if (ape_device_reset_confirmed(session->device))
		final_crash_observation(session, generation, images->crash_log_path);
	if (result || ape_terminal_discard_input(session->terminal))
		return -1;
	generation->console_established = false;
	generation->lifecycle_ready = false;
	generation->number++;
	if (!generation->number)
		generation->number = 1;
	if (ape_device_drain_events(session->device) ||
	    ape_linux_prepare_shared(session->mapping,
				     ape_device_size(session->device),
				     ape_device_iova(session->device), images,
				     generation) ||
	    ape_tap_reset(session->tap, session->mapping,
			  ape_device_size(session->device), generation->number))
		return -1;
	generation->control_event_sequence = 0;
	generation->shutdown_requested = false;
	generation->shutdown_sequence = 0;
	return 0;
}

/**
 * @ingroup ape_service_functions
 *
 * Boot one prepared generation and attach its retained terminal frontend.
 *
 * @param session Retained session resources used for boot and console I/O.
 * @param options Immutable session policy including the status destination.
 * @param images Image policy identifying Linux versus monitor-only operation.
 * @param generation Prepared generation and loaded image layout.
 * @return 0 after publishing running state, or -1 on boot/setup failure.
 */
static int boot_generation(struct ape_session *session,
			   const struct ape_session_options *options,
			   const struct ape_image_policy *images,
			   struct ape_generation *generation)
{
	uint32_t terminal_kicks = 0;
	bool retained_frontend;

	if (ape_device_boot(session->device, ape_device_iova(session->device),
			    images->kernel_path ? session->info.timer_rate_hz : 0) < 0) {
		fprintf(stderr, "BOOT failed: %s\n", strerror(errno));
		return -1;
	}
	if (ape_device_wait_monitor(session->device, 2000)) {
		if (errno == EPROTO)
			fprintf(stderr, "monitor reported a boot failure\n");
		else
			fprintf(stderr, "waiting for monitor-ready failed: %s\n",
				strerror(errno));
		report_monitor_failure(session->mapping, ape_device_size(session->device));
		return -1;
	}
	if (publish_status(options, APE_SESSION_MONITOR_READY,
			   generation->number, NULL) ||
	    ape_terminal_bind(session->terminal, session->mapping,
			      ape_device_size(session->device)))
		return -1;
	generation->console_established = true;
	retained_frontend = ape_terminal_frontend_open(session->terminal);
	if (!retained_frontend &&
	    ape_terminal_open_frontend(session->terminal))
		return -1;
	if (retained_frontend) {
		printf("APE guest rebooted in apectl PID %ld (generation %" PRIu32 ")\n",
		       (long)getpid(), generation->number);
	} else {
		if (ape_terminal_capture(session->terminal, &terminal_kicks) < 0 ||
		    (terminal_kicks &&
		     ape_kick_a9(session->device, terminal_kicks)))
			return -1;
		printf("APE console PTY: %s\n",
		       ape_terminal_slave_path(session->terminal));
		printf("Convenience link: %s\n",
		       ape_terminal_link_path(session->terminal));
		printf("Connect with: screen %s\n",
		       ape_terminal_link_path(session->terminal));
		if (images->kernel_path) {
			printf("Linux zImage: 0x%08" PRIx32 " (%zu bytes)\n",
			       generation->layout.kernel_iova,
			       generation->layout.kernel_size);
			printf("Linux DTB:    0x%08" PRIx32 " (%zu bytes)\n",
			       generation->layout.dtb_iova,
			       generation->layout.dtb_size);
			if (generation->layout.initrd_size)
				printf("Linux initrd: 0x%08" PRIx32
				       " (%zu bytes)\n",
				       generation->layout.initrd_iova,
				       generation->layout.initrd_size);
			printf("APE network:  0x%08" PRIx64
			       " (%u bytes, generation %" PRIu32 ")\n",
			       ape_device_iova(session->device) + APE_NET_OFFSET,
			       APE_NET_REGION_SIZE, generation->number);
			if (ape_tap_enabled(session->tap))
				printf("APE TAP:      %s\n",
				       ape_tap_name(session->tap));
		}
	}
	fflush(stdout);
	return publish_status(options, APE_SESSION_RUNNING,
			      generation->number, NULL);
}

enum ape_generation_action {
	APE_GENERATION_CONTINUE,
	APE_GENERATION_RESTART,
	APE_GENERATION_STOPPED,
};

/**
 * @ingroup ape_service_functions
 *
 * Interpret a newly published guest lifecycle state, if any.
 *
 * @param generation Current shared control view and sequence state.
 * @return An ape_generation_action value, or -1 for guest-reported failure.
 */
static int process_control_state(struct ape_generation *generation)
{
	if (!generation->control_attached)
		return APE_GENERATION_CONTINUE;
	ape_control_host_snapshot(&generation->control,
				  &generation->control_snapshot);
	if (!generation->control_snapshot.event_sequence ||
	    generation->control_snapshot.event_sequence ==
	    generation->control_event_sequence)
		return APE_GENERATION_CONTINUE;
	generation->control_event_sequence =
		generation->control_snapshot.event_sequence;
	if (generation->control_snapshot.state == APE_CONTROL_STATE_READY)
		generation->lifecycle_ready = true;
	if (generation->control_snapshot.state == APE_CONTROL_STATE_FAILED) {
		fprintf(stderr, "APE control channel failed: error %" PRIu32 "\n",
			generation->control_snapshot.error);
		return -1;
	}
	if (generation->control_snapshot.state == APE_CONTROL_STATE_POWEROFF) {
		if (generation->shutdown_requested &&
		    generation->control_snapshot.acknowledged_sequence !=
		    generation->shutdown_sequence)
			fprintf(stderr,
				"warning: guest poweroff did not acknowledge request %" PRIu32 "\n",
				generation->shutdown_sequence);
		fprintf(stderr, "APE guest completed orderly poweroff\n");
		generation->guest_stopped = true;
		return APE_GENERATION_STOPPED;
	}
	if (generation->control_snapshot.state == APE_CONTROL_STATE_RESTART) {
		fprintf(stderr, "APE guest requested retained-session restart\n");
		return APE_GENERATION_RESTART;
	}
	return APE_GENERATION_CONTINUE;
}

/**
 * @ingroup ape_service_functions
 *
 * Begin orderly shutdown without taking resources away from the event loop.
 *
 * @param session Retained device used to ring the control doorbell.
 * @param options Immutable policy used to publish stopping state.
 * @param generation Current lifecycle channel and shutdown deadline state.
 * @return 0 when waiting for acknowledgement, 1 when none is needed, or -1.
 */
static int request_shutdown(struct ape_session *session,
			    const struct ape_session_options *options,
			    struct ape_generation *generation)
{
	if (publish_status(options, APE_SESSION_STOPPING, generation->number,
			   NULL))
		return -1;
	if (!generation->control_attached)
		return 1;
	if (ape_control_host_request(&generation->control,
		APE_CONTROL_COMMAND_POWEROFF, &generation->shutdown_sequence) ||
	    ape_kick_a9(session->device, APE_LINUX_MBOX_CONTROL)) {
		fprintf(stderr, "cannot request orderly APE shutdown\n");
		return -1;
	}
	generation->shutdown_requested = true;
	generation->shutdown_deadline = monotonic_milliseconds() +
		APE_SHUTDOWN_TIMEOUT_MS;
	fprintf(stderr, "Requested orderly APE poweroff (sequence %" PRIu32 ")\n",
		generation->shutdown_sequence);
	return 0;
}

/* Each backend handles its own backpressure without blocking the other. */
static int drain_runtime_output(struct ape_session *session)
{
	uint32_t kicks = 0;
	bool progressed;
	int captured;

	if ((session->tap && ape_tap_drain(session->tap, &kicks)) ||
	    (kicks && ape_kick_a9(session->device, kicks)))
		return -1;
	progressed = kicks != 0;
	kicks = 0;
	captured = ape_terminal_capture(session->terminal, &kicks);
	if (captured < 0 ||
	    (kicks && ape_kick_a9(session->device, kicks)))
		return -1;
	return progressed || captured > 0;
}

int ape_session_run(const struct ape_session_options *options)
{
	struct ape_image_policy images = {
		.monitor_path = options ? options->monitor_path : NULL,
		.kernel_path = options ? options->kernel_path : NULL,
		.dtb_path = options ? options->dtb_path : NULL,
		.initrd_path = options ? options->initrd_path : NULL,
		.command_line = options ? options->command_line : NULL,
		.nfs_export_path = options ? options->nfs_export_path : NULL,
		.nfs_root_path = options ? options->nfs_root_path : NULL,
		.crash_log_path = options ? options->crash_log_path : NULL,
	};
	struct ape_generation generation = { .number = 1 };
	struct ape_session session = { 0 };
	struct pollfd pollfds[4];
	uint64_t required_size;
	uint64_t next_metrics_update = 0;
	uint64_t size = options ? options->ram_size : 0;
	int ret = EXIT_FAILURE;
	bool reset_confirmed;
	int crash_result;
	uint32_t terminal_kicks;
	uint32_t tap_kicks;
	const char *failure_reason = "setup-failed";

	if (!images.monitor_path || !size ||
	    (images.kernel_path && !images.dtb_path)) {
		fprintf(stderr, "invalid APE session options\n");
		return EXIT_FAILURE;
	}
	if (publish_status(options, APE_SESSION_INITIALIZING, 0, NULL))
		return EXIT_FAILURE;
	if (images.kernel_path && ape_linux_image_required_size(
						 images.monitor_path,
						 images.kernel_path,
						 images.dtb_path,
						 images.initrd_path,
						 &required_size)) {
		publish_status(options, APE_SESSION_FAILED, 0, "image-invalid");
		return EXIT_FAILURE;
	}
	if (images.kernel_path && size < required_size) {
		fprintf(stderr,
			"RAM size %" PRIu64 " is smaller than required %" PRIu64
			" bytes\n", size, required_size);
		publish_status(options, APE_SESSION_FAILED, 0, "ram-too-small");
		return EXIT_FAILURE;
	}
	if (images.kernel_path) {
		session.crash_snapshot = calloc(1, sizeof(*session.crash_snapshot));
		if (!session.crash_snapshot) {
			fprintf(stderr, "cannot allocate crash snapshot buffer\n");
			publish_status(options, APE_SESSION_FAILED, 0, "setup-failed");
			return EXIT_FAILURE;
		}
	}

	session.device = ape_device_open();
	if (!session.device) {
		fprintf(stderr, "cannot open /dev/ape-linux: %s\n",
			strerror(errno));
		free(session.crash_snapshot);
		publish_status(options, APE_SESSION_FAILED, 0,
			       "device-open-failed");
		return EXIT_FAILURE;
	}
	if (images.kernel_path) {
		if (ape_device_get_info(session.device, &session.info) < 0) {
			fprintf(stderr, "GET_INFO failed: %s\n", strerror(errno));
			goto out_backends;
		}
		if (session.info.abi_version != APE_LINUX_ABI_VERSION ||
		    !(session.info.features & APE_LINUX_FEATURE_CLOCK_INFO) ||
		    !(session.info.features & APE_LINUX_FEATURE_CLOCK_CONFIG) ||
		    !(session.info.features &
		      APE_LINUX_FEATURE_CONTROL_DOORBELL) ||
		    !(session.info.features &
		      APE_LINUX_FEATURE_SERVICES_DOORBELL) ||
		    !(session.info.features & APE_LINUX_FEATURE_CRASH_REPORTING) ||
		    !session.info.timer_rate_hz ||
		    session.info.timer_rate_hz > UINT32_MAX) {
			fprintf(stderr,
				"driver does not provide the required clock/control contract\n");
			goto out_device;
		}
		printf("APE clock contract: ape=%" PRIu64 " adsp=%" PRIu64
		       " a9=%" PRIu64 " neon=%" PRIu64 " apb=%" PRIu64
		       " timer=%" PRIu64 " emc=%" PRIu64 " emc_floor=%" PRIu64
		       "\n",
		       (uint64_t)session.info.clock_rate_hz[APE_LINUX_CLOCK_APE],
		       (uint64_t)session.info.clock_rate_hz[APE_LINUX_CLOCK_ADSP],
		       (uint64_t)session.info.clock_rate_hz[
			       APE_LINUX_CLOCK_ADSP_CPU_ABUS],
		       (uint64_t)session.info.clock_rate_hz[
			       APE_LINUX_CLOCK_ADSP_NEON],
		       (uint64_t)session.info.clock_rate_hz[APE_LINUX_CLOCK_APB2APE],
		       (uint64_t)session.info.timer_rate_hz,
		       (uint64_t)session.info.emc_rate_hz,
		       (uint64_t)session.info.emc_floor_hz);
		fflush(stdout);
		images.timer_rate_hz = session.info.timer_rate_hz;
	}
	if (ape_device_allocate(session.device, size) < 0) {
		fprintf(stderr, "ALLOC_RAM failed: %s\n", strerror(errno));
		goto out_device;
	}
	session.mapping = ape_device_mapping(session.device);
	if (images.kernel_path) {
		if (ape_linux_prepare_shared(session.mapping,
					     ape_device_size(session.device),
					     ape_device_iova(session.device),
					     &images, &generation))
			goto out_device;
		session.tap = ape_tap_create(session.mapping,
					     ape_device_size(session.device),
					     generation.number,
					     options->tap_name);
		if (!session.tap)
			goto out_backends;
	} else {
		size_t loaded;

		ape_monitor_invalidate(session.mapping, ape_device_size(session.device));
		if (ape_raw_image_load(images.monitor_path, session.mapping,
				       ape_device_size(session.device), &loaded))
			goto out_backends;
	}
	session.terminal = ape_terminal_create(options->console_link_path,
					       options->console_log_path);
	if (!session.terminal)
		goto out_backends;
	ape_terminal_limit_log(session.terminal, options->console_log_path,
			       options->console_log_limit);

	if (ape_device_enable_events(session.device, APE_LINUX_EVENT_ALL) < 0) {
		fprintf(stderr, "SET_EVENTFD failed: %s\n", strerror(errno));
		goto out_backends;
	}
	console_stop = 0;
	console_reset = 0;
	if (install_session_signals(images.kernel_path != NULL)) {
		fprintf(stderr, "cannot install session signal handlers: %s\n", strerror(errno));
		goto out_link;
	}
	if (publish_status(options, APE_SESSION_BACKENDS_READY,
			   generation.number, NULL))
		goto out_link;
	if (wait_for_start_gate(options->start_gate_path))
		goto out_link;
	goto boot_linux;

restart_linux:
	if (publish_status(options, APE_SESSION_REBOOTING, generation.number,
			   NULL) ||
	    restart_generation(&session, &images, &generation))
		goto out_link;

boot_linux:
	if (boot_generation(&session, options, &images, &generation))
		goto out_stop;
	if (images.kernel_path && publish_metrics(options, &session, &generation))
		goto out_link;
	next_metrics_update = monotonic_milliseconds() + 1000;

	for (;;) {
		struct ape_linux_event event;
		nfds_t poll_count = 3;
		int action_result;
		int poll_timeout;
		int pending_kicks;
		bool entropy_published = false;
		uint64_t now = monotonic_milliseconds();

		if (images.kernel_path && now >= next_metrics_update) {
			if (publish_metrics(options, &session, &generation))
				goto out_link;
			next_metrics_update = now + 1000;
		}

		if (ape_device_monitor_failed(session.device)) {
			report_monitor_failure(session.mapping, ape_device_size(session.device));
			goto out_link;
		}

		if (console_reset) {
			console_reset = 0;
			fprintf(stderr,
				"Host requested retained-session APE reset\n");
			failure_reason = "reset-failed";
			goto restart_linux;
		}

		if (images.kernel_path &&
		    (ape_services_host_update_time(&generation.services) ||
		     ape_services_host_refill_entropy(&generation.services,
					       &entropy_published))) {
			fprintf(stderr, "cannot update APE time/entropy services: %s\n",
				strerror(errno));
			goto out_link;
		}
		if (images.kernel_path) {
			crash_result = ape_crash_log_process(&generation.crash,
					session.crash_snapshot,
					options->crash_log_path);
			if (crash_result < 0)
				goto out_link;
			if (crash_result > 0) {
				ret = APE_GUEST_CRASH_EXIT;
				failure_reason = "guest-crash";
				goto out_link;
			}
		}
		if (entropy_published &&
		    ape_kick_a9(session.device, APE_LINUX_MBOX_SERVICES)) {
			fprintf(stderr, "cannot notify A9 of entropy refill\n");
			goto out_link;
		}

		action_result = process_control_state(&generation);
		if (action_result < 0)
			goto out_link;
		if (action_result == APE_GENERATION_STOPPED) {
			ret = EXIT_SUCCESS;
			goto out_link;
		}
		if (action_result == APE_GENERATION_RESTART) {
			failure_reason = "restart-failed";
			goto restart_linux;
		}
		if (console_stop && !generation.shutdown_requested) {
			action_result = request_shutdown(&session, options,
						 &generation);
			if (action_result < 0)
				goto out_link;
			if (action_result > 0) {
				ret = EXIT_SUCCESS;
				goto out_link;
			}
		}
		if (generation.shutdown_requested &&
		    monotonic_milliseconds() >= generation.shutdown_deadline) {
			fprintf(stderr,
				"warning: APE poweroff timed out; forcing reset\n");
			ret = EXIT_SUCCESS;
			goto out_link;
		}

		action_result = drain_runtime_output(&session);
		if (action_result < 0)
			goto out_link;
		pollfds[0].fd = ape_terminal_master_fd(session.terminal);
		if (ape_terminal_poll_events(session.terminal, &pollfds[0].events))
			goto out_link;
		pollfds[1].fd = ape_device_event_fd(session.device);
		pollfds[1].events = POLLIN;
		pollfds[2].fd = ape_terminal_watch_fd(session.terminal);
		pollfds[2].events = POLLIN;
		if (ape_tap_enabled(session.tap)) {
			pollfds[3].fd = ape_tap_fd(session.tap);
			if (ape_tap_poll_events(session.tap, &pollfds[3].events))
				goto out_link;
			poll_count = 4;
		}
		/* Earlycon and the monitor poll before Linux enables its IRQ. */
		poll_timeout = generation.shutdown_requested ? 100 :
			(ape_terminal_irq_ready(session.terminal) ?
			 1000 : 20);
		pending_kicks = ape_device_flush_kicks(session.device);
		if (pending_kicks < 0) {
			fprintf(stderr, "APE doorbell retry failed: %s\n",
				strerror(errno));
			goto out_link;
		}
		/* Mailbox consumption has no host wakeup. Retry only unsent hints. */
		if (action_result > 0)
			poll_timeout = 0;
		else if (pending_kicks)
			poll_timeout = 1;
		if (poll(pollfds, poll_count, poll_timeout) < 0) {
			if (errno == EINTR)
				continue;
			fprintf(stderr, "PTY poll failed: %s\n", strerror(errno));
			goto out_link;
		}
		if (pollfds[1].revents & POLLIN) {
			if (ape_device_take_event(session.device, &event) < 0)
				goto out_link;
			if (event.events & APE_LINUX_EVENT_MONITOR_CRASH) {
				report_monitor_failure(session.mapping, ape_device_size(session.device));
				goto out_link;
			}
			if (event.events & APE_LINUX_EVENT_CRASH) {
				crash_result = ape_crash_log_process(
					&generation.crash, session.crash_snapshot,
					options->crash_log_path);
				if (crash_result < 0)
					goto out_link;
				if (crash_result > 0) {
					ret = APE_GUEST_CRASH_EXIT;
					failure_reason = "guest-crash";
					goto out_link;
				}
			}
		}
		if (ape_terminal_handle_watch(session.terminal,
					      pollfds[2].revents))
			goto out_link;
		tap_kicks = 0;
		if ((ape_tap_enabled(session.tap) &&
		     ape_tap_handle(session.tap, pollfds[3].revents,
				    &tap_kicks)) ||
		    (tap_kicks && ape_kick_a9(session.device, tap_kicks)))
			goto out_link;
		terminal_kicks = 0;
		if (ape_terminal_handle_master(session.terminal,
					       pollfds[0].revents,
					       &terminal_kicks) ||
		    (terminal_kicks &&
		     ape_kick_a9(session.device, terminal_kicks)))
			goto out_link;
	}
	ret = EXIT_SUCCESS;

out_link:
	if (session.tap && !generation.guest_stopped) {
		tap_kicks = 0;
		ape_tap_mark_failed(session.tap, &tap_kicks);
		if (tap_kicks && ape_device_running(session.device))
			ape_kick_a9(session.device, tap_kicks);
	}
out_stop:
	if (stop_and_capture(&session, generation.console_established))
		ret = EXIT_FAILURE;
	if (ape_device_reset_confirmed(session.device))
		final_crash_observation(&session, &generation, options->crash_log_path);
out_backends:
	ape_tap_destroy(session.tap);
	ape_terminal_destroy(session.terminal);
out_device:
	reset_confirmed = ape_device_reset_confirmed(session.device);
	if (ape_device_close(session.device) < 0) {
		fprintf(stderr, "APE device cleanup failed: %s\n",
			strerror(errno));
		ret = EXIT_FAILURE;
	}
	free(session.crash_snapshot);
	if (ape_status_publish_final(options->status_path,
				     ret == EXIT_SUCCESS ? "stopped" : "failed",
				     generation.number,
				     ret == EXIT_SUCCESS ? NULL : failure_reason,
				     reset_confirmed))
		ret = EXIT_FAILURE;
	return ret;
}

