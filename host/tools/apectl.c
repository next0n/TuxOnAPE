// SPDX-License-Identifier: BSD-3-Clause

#include <errno.h>
#include <getopt.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "ape_log_file.h"
#include "ape_diagnostics.h"
#include "ape_linux.h"
#include "ape_session.h"
#include "linux_image.h"

#define APE_DEFAULT_BOOT_RAM (256U << 20)

static int parse_size(const char *text, uint64_t *size);

static void usage(FILE *stream, const char *program)
{
	fprintf(stream,
		"Usage:\n"
		"  %s info\n"
		"  %s read-reg BLOCK OFFSET\n"
		"  %s alloc SIZE\n"
		"  %s run-test FILE [SIZE]\n"
		"  %s console [--log FILE] FILE [SIZE]\n"
		"  %s pty [--log FILE] FILE [SIZE [LINK]]\n"
		"  %s check-image [--ram-size SIZE] MONITOR ZIMAGE DTB [INITRAMFS]\n"
		"  %s boot-linux [--log FILE] [--tap NAME] [--ram-size SIZE]\n"
		"       [--bootargs TEXT] [--start-gate FILE] [--console-link PATH]\n"
		"       [--console-log-limit SIZE]\n"
		"       [--nfs-export DIR] [--nfs-root DIR] [--crash-log FILE]\n"
		"       [--status-file FILE]\n"
		"       [--metrics-file FILE]\n"
		"       MONITOR ZIMAGE DTB [INITRAMFS]\n"
		"\n"
		"SIZE accepts positive byte counts with an optional K, M, G, KiB, MiB, or GiB suffix.\n"
		"SIZE and OFFSET accept decimal, 0x hexadecimal, or leading-zero octal.\n"
		"BLOCK is one of: amc, amisc, abridge\n",
		program, program, program, program, program, program, program,
		program);
}

/* Keep the existing size and offset syntax, including leading-zero octal. */
static int parse_unsigned_number(const char *text, uint64_t *value, char **end)
{
	if (!text || text[0] < '0' || text[0] > '9')
		return -1;
	errno = 0;
	*value = strtoull(text, end, 0);
	return errno || *end == text ? -1 : 0;
}

static int parse_size(const char *text, uint64_t *size)
{
	char *end;
	uint64_t multiplier = 1;
	uint64_t value;

	if (parse_unsigned_number(text, &value, &end))
		return -1;
	if (*end) {
		if (!strcasecmp(end, "k") || !strcasecmp(end, "kib"))
			multiplier = 1U << 10;
		else if (!strcasecmp(end, "m") || !strcasecmp(end, "mib"))
			multiplier = 1U << 20;
		else if (!strcasecmp(end, "g") || !strcasecmp(end, "gib"))
			multiplier = 1U << 30;
		else
			return -1;
	}
	if (!value || value > UINT64_MAX / multiplier)
		return -1;
	*size = value * multiplier;
	return 0;
}

static bool parse_block(const char *name, uint32_t *block)
{
	if (!strcmp(name, "amc"))
		*block = APE_LINUX_REG_AMC;
	else if (!strcmp(name, "amisc"))
		*block = APE_LINUX_REG_AMISC;
	else if (!strcmp(name, "abridge"))
		*block = APE_LINUX_REG_ABRIDGE;
	else
		return false;
	return true;
}

static int parse_u32(const char *text, uint32_t *value)
{
	char *end;
	uint64_t parsed;

	if (parse_unsigned_number(text, &parsed, &end) || *end ||
	    parsed > UINT32_MAX)
		return -1;
	*value = parsed;
	return 0;
}

#define APE_MAX_COMMAND_ARGUMENTS 4
#define APE_COMMAND_USAGE (-1)

enum ape_option_flag {
	APE_OPTION_LOG = 1U << 0,
	APE_OPTION_TAP = 1U << 1,
	APE_OPTION_RAM_SIZE = 1U << 2,
	APE_OPTION_NFS_EXPORT = 1U << 3,
	APE_OPTION_CRASH_LOG = 1U << 4,
	APE_OPTION_STATUS_FILE = 1U << 5,
	APE_OPTION_METRICS_FILE = 1U << 6,
	APE_OPTION_NFS_ROOT = 1U << 7,
	APE_OPTION_BOOTARGS = 1U << 8,
	APE_OPTION_START_GATE = 1U << 9,
	APE_OPTION_CONSOLE_LINK = 1U << 10,
	APE_OPTION_CONSOLE_LOG_LIMIT = 1U << 11,
};

struct ape_command_arguments {
	const char *value[APE_MAX_COMMAND_ARGUMENTS];
	size_t count;
	const char *log_path;
	const char *console_link_path;
	const char *console_log_limit;
	const char *tap_name;
	const char *ram_size;
	const char *command_line;
	const char *start_gate_path;
	const char *nfs_export_path;
	const char *nfs_root_path;
	const char *crash_log_path;
	const char *status_path;
	const char *metrics_path;
};

static int set_option(const char *command, unsigned int allowed,
		      unsigned int flag, const char *name, const char *value,
		      const char **destination)
{
	if (!(allowed & flag)) {
		fprintf(stderr, "--%s is not valid with %s\n", name, command);
		return -1;
	}
	if (*destination) {
		fprintf(stderr, "--%s may only be specified once\n", name);
		return -1;
	}
	*destination = value;
	return 0;
}

static int parse_command_arguments(int argc, char **argv,
				   unsigned int allowed, size_t minimum,
				   size_t maximum,
				   struct ape_command_arguments *arguments)
{
	static const struct option options[] = {
		{ "log", required_argument, NULL, 0 },
		{ "tap", required_argument, NULL, 0 },
		{ "ram-size", required_argument, NULL, 0 },
		{ "bootargs", required_argument, NULL, 0 },
		{ "start-gate", required_argument, NULL, 0 },
		{ "nfs-export", required_argument, NULL, 0 },
		{ "nfs-root", required_argument, NULL, 0 },
		{ "crash-log", required_argument, NULL, 0 },
		{ "status-file", required_argument, NULL, 0 },
		{ "metrics-file", required_argument, NULL, 0 },
		{ "console-link", required_argument, NULL, 0 },
		{ "console-log-limit", required_argument, NULL, 0 },
		{ 0 }
	};
	static const unsigned int option_flags[] = {
		APE_OPTION_LOG,
		APE_OPTION_TAP,
		APE_OPTION_RAM_SIZE,
		APE_OPTION_BOOTARGS,
		APE_OPTION_START_GATE,
		APE_OPTION_NFS_EXPORT,
		APE_OPTION_NFS_ROOT,
		APE_OPTION_CRASH_LOG,
		APE_OPTION_STATUS_FILE,
		APE_OPTION_METRICS_FILE,
		APE_OPTION_CONSOLE_LINK,
		APE_OPTION_CONSOLE_LOG_LIMIT,
	};
	const char **destinations[] = {
		&arguments->log_path,
		&arguments->tap_name,
		&arguments->ram_size,
		&arguments->command_line,
		&arguments->start_gate_path,
		&arguments->nfs_export_path,
		&arguments->nfs_root_path,
		&arguments->crash_log_path,
		&arguments->status_path,
		&arguments->metrics_path,
		&arguments->console_link_path,
		&arguments->console_log_limit,
	};
	int option_index = 0;
	int option;

	_Static_assert(sizeof(options) / sizeof(options[0]) ==
		       sizeof(option_flags) / sizeof(option_flags[0]) + 1,
		       "option metadata mismatch");
	_Static_assert(sizeof(destinations) / sizeof(destinations[0]) ==
		       sizeof(option_flags) / sizeof(option_flags[0]),
		       "option destination mismatch");

	memset(arguments, 0, sizeof(*arguments));
	opterr = 0;
	optind = 1;
	while ((option = getopt_long(argc, argv, "-", options,
				     &option_index)) != -1) {
		if (option == 1) {
			if (arguments->count == maximum) {
				fprintf(stderr, "too many command arguments\n");
				return -1;
			}
			arguments->value[arguments->count++] = optarg;
			continue;
		}
		if (option == '?') {
			fprintf(stderr, "unknown or incomplete option: %s\n",
				optind > 0 ? argv[optind - 1] : argv[0]);
			return -1;
		}
		if (option || option_index < 0 ||
		    (size_t)option_index >= sizeof(option_flags) /
					    sizeof(option_flags[0])) {
			fprintf(stderr, "internal option parser error\n");
			return -1;
		}
		if (set_option(argv[0], allowed, option_flags[option_index],
			       options[option_index].name, optarg,
			       destinations[option_index]))
			return -1;
	}

	/* getopt stops returning operands after --; collect that tail here. */
	while (optind < argc) {
		if (arguments->count == maximum) {
			fprintf(stderr, "too many command arguments\n");
			return -1;
		}
		arguments->value[arguments->count++] = argv[optind++];
	}
	if (arguments->count < minimum) {
		fprintf(stderr, "not enough command arguments\n");
		return -1;
	}
	return 0;
}

static int command_info(int argc, char **argv)
{
	(void)argv;
	if (argc != 1)
		return APE_COMMAND_USAGE;
	return ape_diagnostics_info();
}

static int command_read_reg(int argc, char **argv)
{
	uint32_t block;
	uint32_t offset;

	if (argc != 3)
		return APE_COMMAND_USAGE;
	if (!parse_block(argv[1], &block) || parse_u32(argv[2], &offset)) {
		fprintf(stderr, "invalid register block or offset\n");
		return APE_COMMAND_USAGE;
	}
	return ape_diagnostics_read_reg(block, offset);
}

static int command_alloc(int argc, char **argv)
{
	uint64_t size;

	if (argc != 2)
		return APE_COMMAND_USAGE;
	if (parse_size(argv[1], &size)) {
		fprintf(stderr, "invalid allocation size: %s\n", argv[1]);
		return APE_COMMAND_USAGE;
	}
	return ape_diagnostics_alloc(size);
}

static int command_run_test(int argc, char **argv)
{
	uint64_t size = 4U << 20;

	if (argc != 2 && argc != 3)
		return APE_COMMAND_USAGE;
	if (argc == 3 && parse_size(argv[2], &size)) {
		fprintf(stderr, "invalid allocation size: %s\n", argv[2]);
		return APE_COMMAND_USAGE;
	}
	if (ape_raw_image_validate(argv[1], size))
		return EXIT_FAILURE;
	return ape_diagnostics_run_monitor(argv[1], size);
}

static int command_console(int argc, char **argv)
{
	struct ape_command_arguments arguments;
	uint64_t size = 4U << 20;

	if (parse_command_arguments(argc, argv, APE_OPTION_LOG, 1, 2,
				    &arguments))
		return APE_COMMAND_USAGE;
	if (arguments.count == 2 &&
	    parse_size(arguments.value[1], &size)) {
		fprintf(stderr, "invalid allocation size: %s\n",
			arguments.value[1]);
		return APE_COMMAND_USAGE;
	}
	if (ape_raw_image_validate(arguments.value[0], size))
		return EXIT_FAILURE;
	return ape_diagnostics_console(arguments.value[0], size,
				       arguments.log_path);
}

static int command_pty(int argc, char **argv)
{
	struct ape_command_arguments arguments;
	struct ape_session_options session = { 0 };

	if (parse_command_arguments(argc, argv, APE_OPTION_LOG, 1, 3,
				    &arguments))
		return APE_COMMAND_USAGE;
	session.monitor_path = arguments.value[0];
	session.console_link_path = arguments.count == 3 ?
		arguments.value[2] : NULL;
	session.console_log_path = arguments.log_path;
	session.console_log_limit = APE_CONSOLE_LOG_LIMIT;
	session.ram_size = 4U << 20;
	if (arguments.count >= 2 &&
	    parse_size(arguments.value[1], &session.ram_size)) {
		fprintf(stderr, "invalid allocation size: %s\n",
			arguments.value[1]);
		return APE_COMMAND_USAGE;
	}
	if (ape_raw_image_validate(session.monitor_path, session.ram_size))
		return EXIT_FAILURE;
	return ape_session_run(&session);
}

static int command_check_image(int argc, char **argv)
{
	struct ape_command_arguments arguments;
	uint64_t size = APE_DEFAULT_BOOT_RAM;

	if (parse_command_arguments(argc, argv, APE_OPTION_RAM_SIZE, 3, 4,
				    &arguments))
		return APE_COMMAND_USAGE;
	if (arguments.ram_size && parse_size(arguments.ram_size, &size)) {
		fprintf(stderr, "invalid RAM size: %s\n", arguments.ram_size);
		return APE_COMMAND_USAGE;
	}
	return ape_diagnostics_check_image(arguments.value[0],
		arguments.value[1], arguments.value[2],
		arguments.count == 4 ? arguments.value[3] : NULL, size);
}

static int command_boot_linux(int argc, char **argv)
{
	const unsigned int allowed = APE_OPTION_LOG | APE_OPTION_TAP |
		APE_OPTION_RAM_SIZE | APE_OPTION_NFS_EXPORT |
		APE_OPTION_NFS_ROOT | APE_OPTION_BOOTARGS |
		APE_OPTION_START_GATE |
		APE_OPTION_CRASH_LOG | APE_OPTION_STATUS_FILE |
		APE_OPTION_METRICS_FILE | APE_OPTION_CONSOLE_LINK | APE_OPTION_CONSOLE_LOG_LIMIT;
	struct ape_command_arguments arguments;
	struct ape_session_options session = { 0 };

	if (parse_command_arguments(argc, argv, allowed, 3, 4, &arguments))
		return APE_COMMAND_USAGE;
	session.monitor_path = arguments.value[0];
	session.kernel_path = arguments.value[1];
	session.dtb_path = arguments.value[2];
	session.initrd_path = arguments.count == 4 ? arguments.value[3] : NULL;
	session.command_line = arguments.command_line;
	session.start_gate_path = arguments.start_gate_path;
	session.console_log_path = arguments.log_path;
	session.console_log_limit = APE_CONSOLE_LOG_LIMIT;
	session.tap_name = arguments.tap_name;
	session.nfs_export_path = arguments.nfs_export_path;
	session.nfs_root_path = arguments.nfs_root_path;
	session.crash_log_path = arguments.crash_log_path;
	session.status_path = arguments.status_path;
	session.metrics_path = arguments.metrics_path;
	session.console_link_path = arguments.console_link_path;
	if (arguments.console_log_limit && (!arguments.log_path ||
	    parse_size(arguments.console_log_limit, &session.console_log_limit) ||
	    session.console_log_limit < 512)) {
		fprintf(stderr, "--console-log-limit requires --log and at least 512 bytes\n");
		return APE_COMMAND_USAGE;
	}
	session.ram_size = APE_DEFAULT_BOOT_RAM;
	if (arguments.ram_size &&
	    parse_size(arguments.ram_size, &session.ram_size)) {
		fprintf(stderr, "invalid RAM size: %s\n", arguments.ram_size);
		return APE_COMMAND_USAGE;
	}
	return ape_session_run(&session);
}

struct ape_command {
	const char *name;
	int (*run)(int argc, char **argv);
};

int main(int argc, char **argv)
{
	static const struct ape_command commands[] = {
		{ "info", command_info },
		{ "read-reg", command_read_reg },
		{ "alloc", command_alloc },
		{ "run-test", command_run_test },
		{ "console", command_console },
		{ "pty", command_pty },
		{ "check-image", command_check_image },
		{ "boot-linux", command_boot_linux },
	};
	size_t index;
	int result;

	if (argc >= 2) {
		for (index = 0; index < sizeof(commands) / sizeof(commands[0]);
		     index++) {
			if (strcmp(argv[1], commands[index].name))
				continue;
			result = commands[index].run(argc - 1, argv + 1);
			if (result != APE_COMMAND_USAGE)
				return result;
			break;
		}
	}

	usage(stderr, argv[0]);
	return EXIT_FAILURE;
}
