// SPDX-License-Identifier: BSD-3-Clause

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <linux/if.h>
#include <linux/if_tun.h>

#include "ape_linux.h"
#include "ape_net_host.h"
#include "ape_tap.h"

struct ape_tap {
	struct ape_net_host net;
	uint8_t pending[APE_NET_BUFFER_SIZE];
	size_t pending_length;
	char name[IFNAMSIZ];
	int fd;
	bool attached;
};

static int tap_open(const char *requested_name, char name[IFNAMSIZ])
{
	struct ifreq request = { 0 };
	int fd;

	fd = open("/dev/net/tun", O_RDWR | O_NONBLOCK | O_CLOEXEC);
	if (fd < 0) {
		fprintf(stderr, "cannot open /dev/net/tun: %s\n", strerror(errno));
		return -1;
	}
	request.ifr_flags = IFF_TAP | IFF_NO_PI | IFF_TUN_EXCL;
	if (requested_name && *requested_name) {
		if (strlen(requested_name) >= sizeof(request.ifr_name)) {
			fprintf(stderr, "TAP name is too long: %s\n", requested_name);
			close(fd);
			errno = ENAMETOOLONG;
			return -1;
		}
		strcpy(request.ifr_name, requested_name);
	}
	if (ioctl(fd, TUNSETIFF, &request) < 0) {
		fprintf(stderr, "cannot create TAP device: %s\n", strerror(errno));
		close(fd);
		return -1;
	}
	strcpy(name, request.ifr_name);
	return fd;
}

static int tap_discard_input(struct ape_tap *tap)
{
	uint8_t frame[APE_NET_BUFFER_SIZE];
	ssize_t result;
	unsigned int count;

	if (tap->fd < 0)
		return 0;
	for (count = 0; count < APE_NET_QUEUE_SIZE; count++) {
		result = read(tap->fd, frame, sizeof(frame));
		if (result >= 0)
			continue;
		if (errno == EINTR)
			continue;
		if (errno == EAGAIN)
			return 0;
		fprintf(stderr, "cannot drain TAP before reboot: %s\n",
			strerror(errno));
		return -1;
	}
	return 0;
}

static int tap_attach(struct ape_tap *tap, void *mapping,
		      size_t mapping_size, uint32_t generation)
{
	static const uint8_t net_mac[6] = {
		0x02, 0x41, 0x50, 0x45, 0x00, 0x01
	};

	if (ape_net_host_initialize(mapping, mapping_size, generation, net_mac) ||
	    ape_net_host_attach(&tap->net, mapping, mapping_size)) {
		fprintf(stderr, "cannot initialize APE network arena\n");
		return -1;
	}
	tap->attached = true;
	if (tap->fd >= 0 && ape_net_host_set_status(&tap->net,
		APE_NET_STATUS_HOST_READY | APE_NET_STATUS_LINK_UP))
		return -1;
	return 0;
}

static int tap_receive(struct ape_tap *tap, uint32_t *kick_events)
{
	uint8_t frame[APE_NET_BUFFER_SIZE];
	unsigned int processed = 0;
	unsigned int queued = 0;
	ssize_t length;
	int ret;
	bool writable;

	while (processed < APE_NET_QUEUE_SIZE) {
		ret = ape_net_host_rx_writable(&tap->net, &writable);
		if (ret) {
			fprintf(stderr, "invalid A9 network RX counters\n");
			return -1;
		}
		if (!writable)
			break;

		length = read(tap->fd, frame, sizeof(frame));
		if (length < 0 && (errno == EAGAIN || errno == EINTR))
			break;
		if (length < 0) {
			fprintf(stderr, "TAP read failed: %s\n", strerror(errno));
			return -1;
		}
		processed++;
		ret = ape_net_host_write(&tap->net, frame, length);
		if (ret < 0 && errno == EMSGSIZE)
			continue;
		if (ret) {
			fprintf(stderr, "cannot queue TAP packet for A9: %s\n",
				strerror(errno));
			return -1;
		}
		queued++;
	}
	if (queued)
		*kick_events |= APE_LINUX_MBOX_NET_RX;
	return 0;
}

struct ape_tap *ape_tap_create(void *mapping, size_t mapping_size,
			       uint32_t generation,
			       const char *requested_name)
{
	struct ape_tap *tap;

	tap = calloc(1, sizeof(*tap));
	if (!tap)
		return NULL;
	tap->fd = -1;
	if (tap_attach(tap, mapping, mapping_size, generation))
		goto fail;
	if (requested_name) {
		tap->fd = tap_open(requested_name, tap->name);
		if (tap->fd < 0)
			goto fail;
		if (ape_net_host_set_status(&tap->net,
			APE_NET_STATUS_HOST_READY | APE_NET_STATUS_LINK_UP))
			goto fail;
	}
	return tap;

fail:
	ape_tap_destroy(tap);
	return NULL;
}

int ape_tap_reset(struct ape_tap *tap, void *mapping, size_t mapping_size,
		  uint32_t generation)
{
	if (!tap || !mapping) {
		errno = EINVAL;
		return -1;
	}
	if (tap_discard_input(tap))
		return -1;
	tap->pending_length = 0;
	tap->attached = false;
	return tap_attach(tap, mapping, mapping_size, generation);
}

int ape_tap_drain(struct ape_tap *tap, uint32_t *kick_events)
{
	bool released = false;
	ssize_t length;
	unsigned int processed;

	if (!tap || !kick_events) {
		errno = EINVAL;
		return -1;
	}
	if (tap->fd < 0)
		return 0;
	for (processed = 0; processed < APE_NET_QUEUE_SIZE; processed++) {
		if (!tap->pending_length) {
			length = ape_net_host_read(&tap->net, tap->pending,
					   sizeof(tap->pending));
			if (!length)
				break;
			if (length < 0) {
				fprintf(stderr, "invalid A9 network TX ring: %s\n",
					strerror(errno));
				return -1;
			}
			tap->pending_length = length;
			released = true;
		}

		if (ape_net_host_failed(&tap->net)) {
			tap->pending_length = 0;
			errno = EPIPE;
			return -1;
		}
		length = write(tap->fd, tap->pending, tap->pending_length);
		if (length < 0 && (errno == EAGAIN || errno == EINTR))
			break;
		if (length < 0 || (size_t)length != tap->pending_length) {
			fprintf(stderr, "TAP write failed: %s\n",
				length < 0 ? strerror(errno) : "short packet write");
			return -1;
		}
		tap->pending_length = 0;
	}
	if (released)
		*kick_events |= APE_LINUX_MBOX_NET_TX_SPACE;
	return 0;
}

int ape_tap_poll_events(struct ape_tap *tap, short *events)
{
	bool writable;
	int ret;

	if (!tap || !events) {
		errno = EINVAL;
		return -1;
	}
	*events = 0;
	if (tap->fd < 0)
		return 0;
	if (tap->pending_length)
		*events |= POLLOUT;
	ret = ape_net_host_rx_writable(&tap->net, &writable);
	if (ret) {
		fprintf(stderr, "invalid A9 network RX counters\n");
		return -1;
	}
	if (writable)
		*events |= POLLIN;
	return 0;
}

int ape_tap_handle(struct ape_tap *tap, short revents,
		   uint32_t *kick_events)
{
	if (!tap || !kick_events) {
		errno = EINVAL;
		return -1;
	}
	if (revents & (POLLERR | POLLHUP | POLLNVAL)) {
		errno = EIO;
		return -1;
	}
	if ((revents & POLLOUT) && ape_tap_drain(tap, kick_events))
		return -1;
	if ((revents & POLLIN) && tap_receive(tap, kick_events))
		return -1;
	return 0;
}

void ape_tap_mark_failed(struct ape_tap *tap, uint32_t *kick_events)
{
	if (!tap || !tap->attached)
		return;
	ape_net_host_set_status(&tap->net, APE_NET_STATUS_FAILED);
	if (kick_events)
		*kick_events |= APE_LINUX_MBOX_NET_STATE;
}

int ape_tap_fd(const struct ape_tap *tap)
{
	return tap ? tap->fd : -1;
}

bool ape_tap_enabled(const struct ape_tap *tap)
{
	return tap && tap->fd >= 0;
}

const char *ape_tap_name(const struct ape_tap *tap)
{
	return tap ? tap->name : NULL;
}

void ape_tap_destroy(struct ape_tap *tap)
{
	if (!tap)
		return;
	if (tap->fd >= 0)
		close(tap->fd);
	free(tap);
}
