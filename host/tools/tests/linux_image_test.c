// SPDX-License-Identifier: BSD-3-Clause

#include "ape_linux.h"
#include "linux_image.h"

#include <errno.h>
#include <libfdt.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#define TEST_DTB_SIZE 16384U

static int fail(const char *message)
{
	fprintf(stderr, "linux-image-selftest: %s\n", message);
	return EXIT_FAILURE;
}

static int create_test_dtb(void *dtb)
{
	fdt32_t value;
	int chosen;
	int clock;
	int memory;
	int timer;
	int ret;

	ret = fdt_create_empty_tree(dtb, TEST_DTB_SIZE);
	if (ret)
		return ret;
	ret = fdt_setprop_u32(dtb, 0, "#address-cells", 1);
	if (ret)
		return ret;
	ret = fdt_setprop_u32(dtb, 0, "#size-cells", 1);
	if (ret)
		return ret;
	chosen = fdt_add_subnode(dtb, 0, "chosen");
	if (chosen < 0)
		return chosen;
	ret = fdt_setprop_string(dtb, chosen, "bootargs", "original=yes");
	if (ret)
		return ret;
	memory = fdt_add_subnode(dtb, 0, "memory@0");
	if (memory < 0)
		return memory;
	ret = fdt_setprop_string(dtb, memory, "device_type", "memory");
	if (ret)
		return ret;
	clock = fdt_add_subnode(dtb, 0, "clock");
	if (clock < 0)
		return clock;
	ret = fdt_setprop_u32(dtb, clock, "phandle", 1);
	if (ret)
		return ret;
	timer = fdt_add_subnode(dtb, 0, "timer");
	if (timer < 0)
		return timer;
	ret = fdt_setprop_string(dtb, timer, "compatible",
				 "arm,cortex-a9-global-timer");
	if (ret)
		return ret;
	value = cpu_to_fdt32(1);
	return fdt_setprop(dtb, timer, "clocks", &value, sizeof(value));
}

static int write_image(const char *path, const void *data, size_t size)
{
	FILE *file = fopen(path, "wb");
	int ret;

	if (!file)
		return -1;
	ret = fwrite(data, 1, size, file) == size ? 0 : -1;
	return fclose(file) ? -1 : ret;
}

static int check_complete_load(void)
{
	char directory[] = "/tmp/ape-linux-image.XXXXXX";
	char monitor_path[128], kernel_path[128], dtb_path[128], initrd_path[128], fifo_path[128];
	uint8_t monitor[64] = { 0x55 };
	uint8_t kernel[64] = { [0x24] = 0x18, [0x25] = 0x28,
			       [0x26] = 0x6f, [0x27] = 0x01 };
	uint8_t source[TEST_DTB_SIZE];
	const char initrd[] = "initramfs fixture";
	const uint64_t base = 0x80000000U;
	struct ape_linux_image_layout layout;
	struct ape_linux_boot_desc *descriptor;
	const fdt32_t *end;
	void *final_dtb;
	uint8_t *memory = MAP_FAILED;
	uint64_t size;
	size_t loaded;
	int chosen;
	int length;
	int status = -1;

	if (!mkdtemp(directory))
		return -1;
	snprintf(monitor_path, sizeof(monitor_path), "%s/monitor", directory);
	snprintf(kernel_path, sizeof(kernel_path), "%s/kernel", directory);
	snprintf(dtb_path, sizeof(dtb_path), "%s/dtb", directory);
	snprintf(initrd_path, sizeof(initrd_path), "%s/initrd", directory);
	snprintf(fifo_path, sizeof(fifo_path), "%s/image-fifo", directory);
	if (mkfifo(fifo_path, 0600) ||
	    ape_image_read_file(fifo_path, monitor, sizeof(monitor), &loaded) != -1 ||
	    errno != EINVAL ||
	    ape_image_read_file("/dev/null", monitor, sizeof(monitor), &loaded) != -1 ||
	    errno != EINVAL)
		goto out;
	if (create_test_dtb(source) ||
	    write_image(monitor_path, monitor, sizeof(monitor)) ||
	    write_image(kernel_path, kernel, sizeof(kernel)) ||
	    write_image(dtb_path, source, sizeof(source)) ||
	    write_image(initrd_path, initrd, sizeof(initrd)) ||
	    ape_linux_image_required_size(monitor_path, kernel_path, dtb_path,
					  initrd_path, &size))
		goto out;
	memory = mmap(NULL, size, PROT_READ | PROT_WRITE,
		      MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	if (memory == MAP_FAILED)
		goto out;
	if (ape_linux_image_load(memory, size, base, monitor_path, kernel_path,
				 dtb_path, initrd_path, "console=hvc0", NULL,
				 NULL, 153600000, &layout))
		goto out;
	descriptor = (void *)(memory + APE_LINUX_BOOT_DESC_OFFSET);
	final_dtb = memory + APE_LINUX_DTB_OFFSET;
	chosen = fdt_path_offset(final_dtb, "/chosen");
	end = fdt_getprop(final_dtb, chosen, "linux,initrd-end", &length);
	if (descriptor->state != APE_LINUX_BOOT_READY ||
	    descriptor->magic != APE_LINUX_BOOT_MAGIC ||
	    descriptor->dtb_size != fdt_totalsize(final_dtb) ||
	    descriptor->dtb_iova != base + APE_LINUX_DTB_OFFSET ||
	    descriptor->initrd_iova != layout.initrd_iova ||
	    !end || length != sizeof(*end) ||
	    fdt32_to_cpu(*end) != layout.initrd_iova + sizeof(initrd) ||
	    memcmp(memory, monitor, sizeof(monitor)) ||
	    memcmp(memory + APE_LINUX_KERNEL_OFFSET, kernel, sizeof(kernel)) ||
	    memcmp(memory + (layout.initrd_iova - base), initrd, sizeof(initrd)))
		goto out;
	if (!ape_linux_image_load(memory, size - 1, base, monitor_path, kernel_path,
				  dtb_path, initrd_path, NULL, NULL, NULL,
				  153600000, &layout) || descriptor->state != 0)
		goto out;
	status = 0;
out:
	if (memory != MAP_FAILED)
		munmap(memory, size);
	unlink(fifo_path);
	unlink(monitor_path);
	unlink(kernel_path);
	unlink(dtb_path);
	unlink(initrd_path);
	rmdir(directory);
	return status;
}

int main(void)
{
	const char *export_path = "/tmp/ape-share";
	const char *root_path = "/tmp/ape-root";
	const char *property;
	const fdt32_t *values;
	uint64_t reserved_address;
	uint64_t reserved_size;
	uint64_t required_size;
	uint8_t dtb[TEST_DTB_SIZE];
	int chosen;
	int clock;
	int length;
	int memory;

	if (check_complete_load())
		return fail("complete image load or descriptor publication failed");
	if (ape_linux_image_required_size(NULL, "kernel", "dtb", NULL,
					  &required_size) != -1 || errno != EINVAL)
		return fail("invalid image request did not set errno");
	if (create_test_dtb(dtb))
		return fail("cannot create synthetic DTB");
	if (ape_linux_image_patch_dtb(dtb, sizeof(dtb), 0x81000000U,
				    0x0f000000U, 0xfffff000U, 0x1000U,
				    NULL, NULL, NULL, 153600000U) != -FDT_ERR_BADVALUE)
		return fail("unrepresentable initrd end was accepted");
	if (ape_linux_image_patch_dtb(dtb, sizeof(dtb), 0x81000000U,
				      0x0f000000U, 0x8a000000U,
				      0x00100000U, "console=hvc0",
				      export_path, root_path, 153600000U))
		return fail("synthetic DTB patch failed");

	chosen = fdt_path_offset(dtb, "/chosen");
	if (chosen < 0)
		return fail("chosen node was lost");
	property = fdt_getprop(dtb, chosen, "tuxonape,nfs-export", &length);
	if (!property || length != (int)strlen(export_path) + 1 ||
	    strcmp(property, export_path))
		return fail("NFS export path was not preserved");
	property = fdt_getprop(dtb, chosen, "tuxonape,nfs-root", &length);
	if (!property || length != (int)strlen(root_path) + 1 ||
	    strcmp(property, root_path))
		return fail("NFS root path was not preserved");
	property = fdt_getprop(dtb, chosen, "bootargs", &length);
	if (!property || strcmp(property, "console=hvc0"))
		return fail("boot argument override did not replace the DT command line");
	values = fdt_getprop(dtb, chosen, "linux,initrd-start", &length);
	if (!values || length != sizeof(*values) ||
	    fdt32_to_cpu(*values) != 0x8a000000U)
		return fail("initrd start was not patched");
	memory = fdt_node_offset_by_prop_value(dtb, -1, "device_type",
					       "memory", sizeof("memory"));
	values = fdt_getprop(dtb, memory, "reg", &length);
	if (!values || length != 2 * (int)sizeof(*values) ||
	    fdt32_to_cpu(values[0]) != 0x81000000U ||
	    fdt32_to_cpu(values[1]) != 0x0f000000U)
		return fail("memory range was not patched");
	clock = fdt_path_offset(dtb, "/clock");
	values = fdt_getprop(dtb, clock, "clock-frequency", &length);
	if (!values || fdt32_to_cpu(*values) != 153600000U)
		return fail("timer clock was not patched");
	if (fdt_num_mem_rsv(dtb) != 1 ||
	    fdt_get_mem_rsv(dtb, 0, &reserved_address, &reserved_size) ||
	    reserved_address != 0x80000000U ||
	    reserved_size != 0x01000000U)
		return fail("low shared-memory reservation is incorrect");

	if (ape_linux_image_patch_dtb(dtb, sizeof(dtb), 0x81000000U,
				      0x0f000000U, 0, 0, NULL, NULL, NULL,
				      153600000U))
		return fail("second synthetic DTB patch failed");
	chosen = fdt_path_offset(dtb, "/chosen");
	if (fdt_getprop(dtb, chosen, "tuxonape,nfs-export", NULL) ||
	    fdt_getprop(dtb, chosen, "tuxonape,nfs-root", NULL) ||
	    fdt_getprop(dtb, chosen, "linux,initrd-start", NULL) ||
	    fdt_getprop(dtb, chosen, "linux,initrd-end", NULL))
		return fail("optional DT properties were not removed");
	property = fdt_getprop(dtb, chosen, "bootargs", NULL);
	if (!property || strcmp(property, "console=hvc0"))
		return fail("omitting the override did not preserve the DT command line");
	if (ape_linux_image_patch_dtb(dtb, sizeof(dtb), 0x81000000U,
				      0x0f000000U, 0, 0, "", NULL, NULL,
				      153600000U))
		return fail("empty override was rejected");
	chosen = fdt_path_offset(dtb, "/chosen");
	property = fdt_getprop(dtb, chosen, "bootargs", NULL);
	if (!property || strcmp(property, "console=hvc0"))
		return fail("empty override erased the DT command line");

	memset(dtb, 0, sizeof(fdt32_t));
	if (!ape_linux_image_patch_dtb(dtb, sizeof(dtb), 0x81000000U,
				       0x0f000000U, 0, 0, NULL, NULL, NULL,
				       153600000U))
		return fail("malformed DTB was accepted");

	puts("linux-image-selftest: passed");
	return EXIT_SUCCESS;
}
