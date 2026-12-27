// SPDX-License-Identifier: BSD-3-Clause

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <libfdt.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "ape_linux.h"
#include "linux_image.h"

#define APE_STOCK_IOVA_BASE 0x80000000U
#define APE_MONITOR_VECTOR_BYTES 32U
#define APE_DTB_SLACK 0x10000U
#define ARM_ZIMAGE_MAGIC 0x016f2818U
#define ARM_ZIMAGE_MAGIC_OFFSET 0x24U

_Static_assert(sizeof(struct ape_linux_boot_desc) == 128,
	       "boot descriptor size mismatch");
_Static_assert(sizeof(struct ape_linux_crash_record) == 128,
	       "crash record size mismatch");

static uint64_t align_up(uint64_t value, uint64_t alignment)
{
	return (value + alignment - 1) & ~(alignment - 1);
}

static int file_size(const char *path, uint64_t *size)
{
	struct stat status;

	if (!path || !size) {
		errno = EINVAL;
		return -1;
	}
	if (stat(path, &status) < 0) {
		fprintf(stderr, "cannot stat %s: %s\n", path, strerror(errno));
		return -1;
	}
	if (!S_ISREG(status.st_mode) || status.st_size < 0) {
		fprintf(stderr, "%s must be a regular image file\n", path);
		errno = EINVAL;
		return -1;
	}
	*size = status.st_size;
	return 0;
}

int ape_linux_image_required_size(const char *monitor_path,
				  const char *kernel_path,
				  const char *dtb_path,
				  const char *initrd_path,
				  uint64_t *required_size)
{
	uint64_t monitor_size;
	uint64_t kernel_size;
	uint64_t dtb_size;
	uint64_t initrd_size = 0;
	uint64_t dtb_capacity;
	uint64_t initrd_offset;
	uint64_t required;
	uint32_t zimage_magic;
	size_t loaded;
	void *source_dtb;
	struct stat kernel_status;
	int kernel;
	int ret;

	if (!monitor_path || !kernel_path || !dtb_path || !required_size) {
		errno = EINVAL;
		return -1;
	}

	if (file_size(monitor_path, &monitor_size) ||
	    file_size(kernel_path, &kernel_size) ||
	    file_size(dtb_path, &dtb_size) ||
	    (initrd_path && file_size(initrd_path, &initrd_size)))
		return -1;
	if (monitor_size < APE_MONITOR_VECTOR_BYTES) {
		fprintf(stderr, "%s lacks a complete monitor vector table\n", monitor_path);
		errno = EINVAL;
		return -1;
	}
	if (monitor_size > APE_LINUX_CONSOLE_OFFSET) {
		fprintf(stderr, "%s overlaps the shared console\n", monitor_path);
		errno = EFBIG;
		return -1;
	}
	if (kernel_size < ARM_ZIMAGE_MAGIC_OFFSET + sizeof(uint32_t) ||
	    kernel_size > APE_LINUX_DTB_OFFSET - APE_LINUX_KERNEL_OFFSET) {
		fprintf(stderr, "%s does not fit in the kernel image region\n",
			kernel_path);
		errno = EFBIG;
		return -1;
	}
	if (dtb_size < sizeof(struct fdt_header) || dtb_size > APE_DTB_SLACK) {
		fprintf(stderr, "%s has an invalid DTB staging size\n",
			dtb_path);
		errno = EINVAL;
		return -1;
	}
	kernel = open(kernel_path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
	if (kernel < 0)
		return -1;
	ret = fstat(kernel, &kernel_status);
	if (!ret && (!S_ISREG(kernel_status.st_mode) ||
		     kernel_status.st_size != (off_t)kernel_size)) {
		errno = EINVAL;
		ret = -1;
	}
	if (!ret && pread(kernel, &zimage_magic, sizeof(zimage_magic),
			  ARM_ZIMAGE_MAGIC_OFFSET) != sizeof(zimage_magic)) {
		errno = EIO;
		ret = -1;
	}
	if (ret) {
		int error = errno;

		close(kernel);
		errno = error;
		return -1;
	}
	close(kernel);
	if (zimage_magic != ARM_ZIMAGE_MAGIC) {
		fprintf(stderr, "%s does not contain the ARM zImage magic\n",
			kernel_path);
		errno = EINVAL;
		return -1;
	}

	source_dtb = malloc(dtb_size);
	if (!source_dtb)
		return -1;
	if (ape_image_read_file(dtb_path, source_dtb, dtb_size, &loaded)) {
		free(source_dtb);
		return -1;
	}
	ret = fdt_check_header(source_dtb);
	if (!ret && fdt_totalsize(source_dtb) > loaded)
		ret = -FDT_ERR_TRUNCATED;
	free(source_dtb);
	if (ret) {
		fprintf(stderr, "invalid DTB %s: %s\n", dtb_path,
			fdt_strerror(ret));
		errno = EINVAL;
		return -1;
	}
	dtb_capacity = align_up(dtb_size + APE_DTB_SLACK, 0x10000U);
	initrd_offset = align_up(APE_LINUX_DTB_OFFSET + dtb_capacity,
				 APE_LINUX_INITRD_ALIGN);
	if (initrd_size > UINT32_MAX - APE_STOCK_IOVA_BASE - initrd_offset) {
		fprintf(stderr, "%s is too large for the A9 address space\n",
			initrd_path);
		errno = EOVERFLOW;
		return -1;
	}
	required = initrd_offset + initrd_size;
	if (required < APE_LINUX_MIN_BOOT_RAM)
		required = APE_LINUX_MIN_BOOT_RAM;
	*required_size = required;
	return 0;
}

int ape_image_read_file(const char *path, void *destination, size_t capacity,
		     size_t *loaded)
{
	struct stat status;
	uint8_t *output = destination;
	ssize_t result;
	size_t done = 0;
	int saved_errno;
	int fd;

	fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
	if (fd < 0) {
		fprintf(stderr, "cannot open %s: %s\n", path, strerror(errno));
		return -1;
	}
	if (fstat(fd, &status) < 0) {
		fprintf(stderr, "cannot inspect %s: %s\n", path, strerror(errno));
		close(fd);
		return -1;
	}
	if (!S_ISREG(status.st_mode) || status.st_size < 0) {
		fprintf(stderr, "%s must be a regular image file\n", path);
		close(fd);
		errno = EINVAL;
		return -1;
	}
	if ((uint64_t)status.st_size > capacity) {
		fprintf(stderr, "%s does not fit in its A9 memory region\n", path);
		close(fd);
		errno = EFBIG;
		return -1;
	}
	while (done < (size_t)status.st_size) {
		result = read(fd, output + done, status.st_size - done);
		if (result < 0 && errno == EINTR)
			continue;
		if (result <= 0) {
			saved_errno = result ? errno : EIO;
			fprintf(stderr, "cannot read %s: %s\n", path,
				result ? strerror(errno) : "unexpected EOF");
			close(fd);
			errno = saved_errno;
			return -1;
		}
		done += result;
	}
	close(fd);
	*loaded = done;
	return 0;
}

int ape_raw_image_validate(const char *path, uint64_t capacity)
{
	uint64_t size;

	if (file_size(path, &size))
		return -1;
	if (size < APE_MONITOR_VECTOR_BYTES || size > capacity) {
		fprintf(stderr, "%s does not contain a complete reset vector table within the allocation\n",
			path);
		errno = EINVAL;
		return -1;
	}
	return 0;
}

int ape_raw_image_load(const char *path, void *destination, size_t capacity,
		       size_t *loaded)
{
	if (ape_image_read_file(path, destination, capacity, loaded))
		return -1;
	if (*loaded < APE_MONITOR_VECTOR_BYTES) {
		fprintf(stderr, "%s lacks a complete reset vector table\n", path);
		errno = EINVAL;
		return -1;
	}
	return 0;
}

int ape_linux_image_patch_dtb(void *dtb, size_t capacity, uint32_t ram_base,
			      uint32_t ram_size, uint32_t initrd_iova,
			      uint32_t initrd_size,
			      const char *command_line,
			      const char *nfs_export_path,
			      const char *nfs_root_path,
			      uint32_t timer_rate_hz)
{
	const fdt32_t *clocks;
	fdt32_t memory_reg[2];
	int address_cells;
	int size_cells;
	int memory;
	int timer;
	int timer_clock;
	int length;
	int chosen;
	int ret;

	if (initrd_size && initrd_size > UINT32_MAX - initrd_iova)
		return -FDT_ERR_BADVALUE;
	ret = fdt_open_into(dtb, dtb, capacity);
	if (ret)
		return ret;
	address_cells = fdt_address_cells(dtb, 0);
	size_cells = fdt_size_cells(dtb, 0);
	if (address_cells != 1 || size_cells != 1)
		return -FDT_ERR_BADNCELLS;

	memory = fdt_node_offset_by_prop_value(dtb, -1, "device_type",
					       "memory", sizeof("memory"));
	if (memory < 0)
		return memory;
	memory_reg[0] = cpu_to_fdt32(ram_base);
	memory_reg[1] = cpu_to_fdt32(ram_size);
	ret = fdt_setprop(dtb, memory, "reg", memory_reg, sizeof(memory_reg));
	if (ret)
		return ret;

	timer = fdt_node_offset_by_compatible(dtb, -1,
					      "arm,cortex-a9-global-timer");
	if (timer < 0)
		return timer;
	clocks = fdt_getprop(dtb, timer, "clocks", &length);
	if (!clocks || length < (int)sizeof(*clocks))
		return -FDT_ERR_BADVALUE;
	timer_clock = fdt_node_offset_by_phandle(dtb, fdt32_to_cpu(clocks[0]));
	if (timer_clock < 0)
		return timer_clock;
	ret = fdt_setprop_u32(dtb, timer_clock, "clock-frequency",
			      timer_rate_hz);
	if (ret)
		return ret;

	chosen = fdt_path_offset(dtb, "/chosen");
	if (chosen == -FDT_ERR_NOTFOUND)
		chosen = fdt_add_subnode(dtb, 0, "chosen");
	if (chosen < 0)
		return chosen;
	if (command_line && *command_line) {
		ret = fdt_setprop_string(dtb, chosen, "bootargs", command_line);
		if (ret)
			return ret;
	}
	if (nfs_export_path && *nfs_export_path) {
		ret = fdt_setprop_string(dtb, chosen, "tuxonape,nfs-export",
					 nfs_export_path);
		if (ret)
			return ret;
	} else {
		fdt_delprop(dtb, chosen, "tuxonape,nfs-export");
	}
	if (nfs_root_path && *nfs_root_path) {
		ret = fdt_setprop_string(dtb, chosen, "tuxonape,nfs-root",
					 nfs_root_path);
		if (ret)
			return ret;
	} else {
		fdt_delprop(dtb, chosen, "tuxonape,nfs-root");
	}
	if (initrd_size) {
		ret = fdt_setprop_u32(dtb, chosen, "linux,initrd-start",
				      initrd_iova);
		if (ret)
			return ret;
		ret = fdt_setprop_u32(dtb, chosen, "linux,initrd-end",
				      initrd_iova + initrd_size);
		if (ret)
			return ret;
	} else {
		fdt_delprop(dtb, chosen, "linux,initrd-start");
		fdt_delprop(dtb, chosen, "linux,initrd-end");
	}
	ret = fdt_add_mem_rsv(dtb,
			ram_base - APE_LINUX_GUEST_RAM_OFFSET,
			APE_LINUX_LOW_RESERVED_SIZE);
	if (ret && ret != -FDT_ERR_EXISTS)
		return ret;
	return fdt_pack(dtb);
}

int ape_linux_image_load(void *mapping, uint64_t allocation_size,
			 uint64_t iova_base, const char *monitor_path,
			 const char *kernel_path, const char *dtb_path,
			 const char *initrd_path, const char *command_line,
			 const char *nfs_export_path,
			 const char *nfs_root_path,
			 uint32_t timer_rate_hz,
			 struct ape_linux_image_layout *layout)
{
	struct ape_linux_boot_desc *descriptor;
	uint8_t *memory = mapping;
	uint64_t dtb_capacity;
	uint64_t initrd_offset;
	uint64_t required_size;
	uint32_t zimage_magic;
	size_t source_dtb_size;
	void *source_dtb;
	int ret;

	if (!mapping || !monitor_path || !kernel_path || !dtb_path || !layout) {
		errno = EINVAL;
		return -1;
	}
	memset(layout, 0, sizeof(*layout));
	if (!timer_rate_hz) {
		fprintf(stderr, "Linux boot requires a non-zero timer rate\n");
		errno = EINVAL;
		return -1;
	}
	if (iova_base == APE_STOCK_IOVA_BASE &&
	    allocation_size >= APE_LINUX_BOOT_DESC_OFFSET + sizeof(*descriptor)) {
		descriptor = (void *)(memory + APE_LINUX_BOOT_DESC_OFFSET);
		__atomic_store_n(&descriptor->state, 0, __ATOMIC_RELEASE);
	}
	if (ape_linux_image_required_size(monitor_path, kernel_path, dtb_path,
					  initrd_path, &required_size))
		return -1;
	if (iova_base != APE_STOCK_IOVA_BASE || allocation_size < required_size ||
	    allocation_size > (uint64_t)UINT32_MAX + 1 - APE_STOCK_IOVA_BASE) {
		fprintf(stderr, "Linux boot RAM must start at 0x80000000 and have at least "
			"%" PRIu64 " bytes\n", required_size);
		errno = ERANGE;
		return -1;
	}
	if (ape_image_read_file(monitor_path, memory, APE_LINUX_CONSOLE_OFFSET,
		      &layout->monitor_size))
		return -1;
	if (layout->monitor_size < APE_MONITOR_VECTOR_BYTES) {
		errno = EINVAL;
		return -1;
	}
	if (ape_image_read_file(kernel_path, memory + APE_LINUX_KERNEL_OFFSET,
		      APE_LINUX_DTB_OFFSET - APE_LINUX_KERNEL_OFFSET,
		      &layout->kernel_size))
		return -1;
	if (layout->kernel_size < ARM_ZIMAGE_MAGIC_OFFSET + sizeof(uint32_t)) {
		fprintf(stderr, "%s is too small to be an ARM zImage\n", kernel_path);
		errno = EINVAL;
		return -1;
	}
	memcpy(&zimage_magic, memory + APE_LINUX_KERNEL_OFFSET +
		       ARM_ZIMAGE_MAGIC_OFFSET, sizeof(zimage_magic));
	if (zimage_magic != ARM_ZIMAGE_MAGIC) {
		fprintf(stderr, "%s does not contain the ARM zImage magic\n",
			kernel_path);
		errno = EINVAL;
		return -1;
	}

	dtb_capacity = APE_DTB_SLACK;
	source_dtb = malloc(dtb_capacity);
	if (!source_dtb)
		return -1;
	ret = ape_image_read_file(dtb_path, source_dtb, dtb_capacity, &source_dtb_size);
	if (ret)
		goto out_dtb;
	ret = fdt_check_header(source_dtb);
	if (!ret && fdt_totalsize(source_dtb) > source_dtb_size)
		ret = -FDT_ERR_TRUNCATED;
	if (ret) {
		fprintf(stderr, "invalid DTB %s: %s\n", dtb_path,
			fdt_strerror(ret));
		errno = EINVAL;
		ret = -1;
		goto out_dtb;
	}
	dtb_capacity = align_up(source_dtb_size + APE_DTB_SLACK, 0x10000U);
	initrd_offset = align_up(APE_LINUX_DTB_OFFSET + dtb_capacity,
				 APE_LINUX_INITRD_ALIGN);
	if (initrd_offset > allocation_size) {
		fprintf(stderr, "DTB layout exceeds the A9 RAM allocation\n");
		errno = EFBIG;
		ret = -1;
		goto out_dtb;
	}
	memcpy(memory + APE_LINUX_DTB_OFFSET, source_dtb, source_dtb_size);
	if (initrd_path) {
		ret = ape_image_read_file(initrd_path, memory + initrd_offset,
				allocation_size - initrd_offset,
				&layout->initrd_size);
		if (ret)
			goto out_dtb;
	}
	ret = ape_linux_image_patch_dtb(memory + APE_LINUX_DTB_OFFSET,
			dtb_capacity,
			(uint32_t)iova_base + APE_LINUX_GUEST_RAM_OFFSET,
			(uint32_t)allocation_size -
				APE_LINUX_GUEST_RAM_OFFSET,
			(uint32_t)(iova_base + initrd_offset),
			layout->initrd_size, command_line, nfs_export_path,
			nfs_root_path,
			timer_rate_hz);
	if (ret) {
		fprintf(stderr, "cannot update DTB: %s\n", fdt_strerror(ret));
		errno = EINVAL;
		ret = -1;
		goto out_dtb;
	}
	layout->dtb_size = fdt_totalsize(memory + APE_LINUX_DTB_OFFSET);

	layout->kernel_iova = iova_base + APE_LINUX_KERNEL_OFFSET;
	layout->dtb_iova = iova_base + APE_LINUX_DTB_OFFSET;
	layout->initrd_iova = layout->initrd_size ?
		iova_base + initrd_offset : 0;
	descriptor = (void *)(memory + APE_LINUX_BOOT_DESC_OFFSET);
	memset(descriptor, 0, sizeof(*descriptor));
	descriptor->magic = APE_LINUX_BOOT_MAGIC;
	descriptor->version = APE_LINUX_BOOT_VERSION;
	descriptor->header_size = sizeof(*descriptor);
	descriptor->flags = APE_LINUX_BOOT_FLAG_LINUX;
	descriptor->ram_base = iova_base;
	descriptor->ram_size = allocation_size;
	descriptor->kernel_iova = layout->kernel_iova;
	descriptor->kernel_size = layout->kernel_size;
	descriptor->dtb_iova = layout->dtb_iova;
	descriptor->dtb_size = layout->dtb_size;
	descriptor->initrd_iova = layout->initrd_iova;
	descriptor->initrd_size = layout->initrd_size;
	descriptor->machine_type = UINT32_MAX;
	__sync_synchronize();
	descriptor->state = APE_LINUX_BOOT_READY;
	__sync_synchronize();
	ret = 0;

out_dtb:
	free(source_dtb);
	return ret;
}
