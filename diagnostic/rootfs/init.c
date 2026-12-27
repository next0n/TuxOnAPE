// SPDX-License-Identifier: BSD-3-Clause

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/sysinfo.h>
#include <sys/utsname.h>
#include <unistd.h>

static void mount_one(const char *source, const char *target,
		      const char *type)
{
	if (mkdir(target, 0755) && errno != EEXIST)
		return;
	if (mount(source, target, type, 0, NULL) && errno != EBUSY)
		fprintf(stderr, "mount %s: %s\n", target, strerror(errno));
}

static void setup_console(void)
{
	int fd;

	mount_one("devtmpfs", "/dev", "devtmpfs");
	fd = open("/dev/console", O_RDWR);
	if (fd < 0)
		fd = open("/dev/hvc0", O_RDWR);
	if (fd < 0)
		return;
	dup2(fd, STDIN_FILENO);
	dup2(fd, STDOUT_FILENO);
	dup2(fd, STDERR_FILENO);
	if (fd > STDERR_FILENO)
		close(fd);
}

static void show_file(const char *path)
{
	char buffer[512];
	ssize_t count;
	ssize_t written;
	ssize_t offset;
	int fd = open(path, O_RDONLY);

	if (fd < 0) {
		printf("%s: %s\n", path, strerror(errno));
		return;
	}
	while ((count = read(fd, buffer, sizeof(buffer))) > 0) {
		for (offset = 0; offset < count; offset += written) {
			written = write(STDOUT_FILENO, buffer + offset,
					count - offset);
			if (written <= 0)
				break;
		}
	}
	close(fd);
}

static void show_uname(void)
{
	struct utsname name;

	if (!uname(&name))
		printf("%s %s %s %s\n", name.sysname, name.release,
		       name.machine, name.nodename);
}

static void show_uptime(void)
{
	struct sysinfo info;

	if (!sysinfo(&info))
		printf("uptime: %ld seconds\n", info.uptime);
}

int main(void)
{
	char line[256];
	char *end;

	setup_console();
	mount_one("proc", "/proc", "proc");
	mount_one("sysfs", "/sys", "sysfs");

	printf("\nLinux on Tegra APE reached userspace.\n");
	show_uname();
	printf("Type 'help' for built-in commands. Stop the service from the host.\n\n");

	for (;;) {
		printf("ape# ");
		fflush(stdout);
		if (!fgets(line, sizeof(line), stdin)) {
			clearerr(stdin);
			usleep(10000);
			continue;
		}
		end = line + strlen(line);
		while (end > line && (end[-1] == '\n' || end[-1] == '\r'))
			*--end = '\0';
		if (!strcmp(line, "help")) {
			puts("commands: help uname uptime meminfo interrupts mounts echo");
		} else if (!strcmp(line, "uname")) {
			show_uname();
		} else if (!strcmp(line, "uptime")) {
			show_uptime();
		} else if (!strcmp(line, "meminfo")) {
			show_file("/proc/meminfo");
		} else if (!strcmp(line, "interrupts")) {
			show_file("/proc/interrupts");
		} else if (!strcmp(line, "mounts")) {
			show_file("/proc/mounts");
		} else if (!strncmp(line, "echo ", 5)) {
			puts(line + 5);
		} else if (*line) {
			printf("unknown command: %s\n", line);
		}
	}
}
