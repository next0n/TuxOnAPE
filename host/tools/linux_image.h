/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_LINUX_IMAGE_H
#define APE_LINUX_IMAGE_H

#include <stddef.h>
#include <stdint.h>

/* Read a stable regular image into a fixed-capacity buffer. */
int ape_image_read_file(const char *path, void *destination, size_t capacity,
			size_t *loaded);

/* Shared raw-payload contract for run-test, console and pty. */
int ape_raw_image_validate(const char *path, uint64_t capacity);
int ape_raw_image_load(const char *path, void *destination, size_t capacity,
		       size_t *loaded);

/** @ingroup ape_service_functions
 * Sizes and A9-visible addresses produced by a successful image load. */
struct ape_linux_image_layout {
	/** Boot-monitor bytes loaded at the allocation base. */
	size_t monitor_size;
	/** ARM zImage bytes loaded. */
	size_t kernel_size;
	/** Final packed DTB size after patching. */
	size_t dtb_size;
	/** Initramfs size, or zero when none was selected. */
	size_t initrd_size;
	/** A9-visible zImage address. */
	uint32_t kernel_iova;
	/** A9-visible DTB address. */
	uint32_t dtb_iova;
	/** A9-visible initramfs address, or zero when absent. */
	uint32_t initrd_iova;
};

/**
 * @ingroup ape_service_functions
 *
 * Expand and patch dynamic memory, timer, boot, initramfs, and NFS DT data.
 *
 * A supplied initramfs must have a representable 32-bit exclusive end.
 * The DTB may be partially modified on failure.
 *
 * @param dtb Writable flattened device tree, modified in place.
 * @param capacity Total writable bytes available at @p dtb.
 * @param ram_base A9-visible base of Linux-managed RAM.
 * @param ram_size Size of Linux-managed RAM in bytes.
 * @param initrd_iova A9-visible initramfs address when @p initrd_size is set.
 * @param initrd_size Initramfs size, or zero to remove initrd properties.
 * @param command_line Optional nonempty kernel command line.
 * @param nfs_export_path Optional nonempty development-export path.
 * @param nfs_root_path Optional nonempty NFS-root export path.
 * @param timer_rate_hz Effective A9 global-timer input rate.
 * @return 0 on success or a negative libfdt error value on failure.
 */
int ape_linux_image_patch_dtb(void *dtb, size_t capacity,
			      uint32_t ram_base, uint32_t ram_size,
			      uint32_t initrd_iova, uint32_t initrd_size,
			      const char *command_line,
			      const char *nfs_export_path,
			      const char *nfs_root_path,
			      uint32_t timer_rate_hz);

/**
 * @ingroup ape_service_functions
 *
 * Validate image sizes and boot headers for the stock A9 aperture.
 *
 * Use readable regular files that remain stable through loading.
 * The input DTB must describe the supported guest topology.
 *
 * @param monitor_path Path to the required A9 boot monitor.
 * @param kernel_path Path to the required ARM zImage.
 * @param dtb_path Path to the required guest DTB.
 * @param initrd_path Optional initramfs path, or NULL.
 * @param required_size Receives the required allocation size in bytes.
 * @return 0 on success, or -1 with errno set after reporting the failure.
 */
int ape_linux_image_required_size(const char *monitor_path,
				  const char *kernel_path,
				  const char *dtb_path,
				  const char *initrd_path,
				  uint64_t *required_size);

/**
 * @ingroup ape_service_functions
 *
 * Validate and publish a complete boot monitor and Linux image set.
 *
 * The caller must hold the A9 in confirmed reset and own the mapping
 * exclusively. Supply stable regular files and a trusted guest DTB with the
 * supported topology. The function invalidates an old ready state before
 * construction, fills @p layout, and publishes the new descriptor last.
 * A failed load can leave partial image or DT bytes. The caller must not
 * release reset or consume @p layout until a complete load succeeds.
 *
 * @param mapping Writable base of the complete A9 allocation.
 * @param allocation_size Size of @p mapping in bytes.
 * @param iova_base A9-visible base address corresponding to @p mapping.
 * @param monitor_path Path to the required A9 boot monitor.
 * @param kernel_path Path to the required ARM zImage.
 * @param dtb_path Path to the required guest DTB.
 * @param initrd_path Optional initramfs path, or NULL.
 * @param command_line Optional nonempty kernel command line.
 * @param nfs_export_path Optional nonempty development-export path.
 * @param nfs_root_path Optional nonempty NFS-root export path.
 * @param timer_rate_hz Nonzero effective A9 global-timer input rate.
 * @param layout Receives loaded sizes and A9-visible addresses.
 * @return 0 on success, or -1 with errno set after reporting the failure.
 */
int ape_linux_image_load(void *mapping, uint64_t allocation_size,
			 uint64_t iova_base, const char *monitor_path,
			 const char *kernel_path, const char *dtb_path,
			 const char *initrd_path, const char *command_line,
			 const char *nfs_export_path,
			 const char *nfs_root_path,
			 uint32_t timer_rate_hz,
			 struct ape_linux_image_layout *layout);

#endif /* APE_LINUX_IMAGE_H */
