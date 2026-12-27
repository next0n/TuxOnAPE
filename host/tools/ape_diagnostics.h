/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_DIAGNOSTICS_H
#define APE_DIAGNOSTICS_H

#include <stdint.h>

/**
 * Print the APE KMD ABI, platform state, clock rates, and limits.
 *
 * @return EXIT_SUCCESS on success or EXIT_FAILURE on any device error.
 */
int ape_diagnostics_info(void);
/**
 * Read and print one permitted APE register through the diagnostic ioctl.
 *
 * @param block APE_LINUX_REG_* register-block selector.
 * @param offset Byte offset within the selected block.
 * @return EXIT_SUCCESS on success or EXIT_FAILURE on validation/device error.
 */
int ape_diagnostics_read_reg(uint32_t block, uint32_t offset);
/**
 * Allocate, map, write, and verify one temporary A9 RAM window.
 *
 * @param size Requested allocation size in bytes.
 * @return EXIT_SUCCESS after successful readback or EXIT_FAILURE on error.
 */
int ape_diagnostics_alloc(uint64_t size);
/**
 * Boot the diagnostic monitor and exercise events and console loopback.
 *
 * The allocation, mapping, A9 execution, and eventfd are temporary and are
 * torn down before this function returns.
 *
 * @param path Path to the diagnostic monitor image.
 * @param size Requested A9 allocation size in bytes.
 * @return EXIT_SUCCESS when every monitor probe passes, or EXIT_FAILURE.
 */
int ape_diagnostics_run_monitor(const char *path, uint64_t size);
/**
 * Boot the diagnostic monitor and bridge its console to this terminal.
 *
 * @param path Path to the diagnostic monitor image.
 * @param size Requested A9 allocation size in bytes.
 * @param log_path Optional path receiving a copy of console traffic.
 * @return EXIT_SUCCESS after normal termination or EXIT_FAILURE on error.
 */
int ape_diagnostics_console(const char *path, uint64_t size,
			    const char *log_path);
/**
 * Validate an image set and confirm that it fits the selected RAM size.
 *
 * @param monitor_path Path to the required A9 boot monitor.
 * @param kernel_path Path to the required ARM zImage.
 * @param dtb_path Path to the required guest DTB.
 * @param initrd_path Optional initramfs path, or NULL.
 * @param selected_size Proposed A9 allocation size in bytes.
 * @return EXIT_SUCCESS when the complete image set fits, or EXIT_FAILURE.
 */
int ape_diagnostics_check_image(const char *monitor_path,
				const char *kernel_path,
				const char *dtb_path,
				const char *initrd_path,
				uint64_t selected_size);

#endif /* APE_DIAGNOSTICS_H */
