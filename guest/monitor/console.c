// SPDX-License-Identifier: BSD-3-Clause

#include <stdint.h>

#include "ape_linux.h"

#define APE_RAM_BASE 0x80000000U
#define APE_FDT_MAGIC_LE 0xedfe0dd0U
#define AMISC_MAILBOX0 0x702ec058U
#define AMISC_MAILBOX1 0x702ec05cU
#define RING_WAIT_LIMIT 100000U

static volatile struct ape_linux_console_shared *const console =
	(void *)(APE_RAM_BASE + APE_LINUX_CONSOLE_OFFSET);
static volatile struct ape_linux_boot_desc *const boot_desc =
	(void *)(APE_RAM_BASE + APE_LINUX_BOOT_DESC_OFFSET);
static volatile struct ape_linux_crash_record *const crash_record =
	(void *)(APE_RAM_BASE + APE_LINUX_CRASH_OFFSET);
static volatile uint32_t *const mailbox0 = (void *)AMISC_MAILBOX0;
static volatile uint32_t *const mailbox1 = (void *)AMISC_MAILBOX1;

/**
 * @ingroup guest_boot_monitor_functions
 *
 * monitor_enter_linux() - Establish the ARM boot convention and enter zImage.
 * @param kernel A9-visible address of the Linux zImage.
 * @param machine_type Legacy ARM machine identifier, normally ~0 for DT boot.
 * @param dtb A9-visible address of the flattened device tree.
 *
 * This assembly handoff does not return.
 */
extern void monitor_enter_linux(uint32_t kernel, uint32_t machine_type,
				uint32_t dtb) __attribute__((noreturn));

static inline void barrier(void)
{
	__asm__ volatile("dsb sy" : : : "memory");
}

/**
 * @ingroup guest_boot_monitor_functions
 *
 * ring_host() - Publish shared state and send an A9-to-host mailbox hint.
 * @param events Monitor mailbox event bits to combine with the valid bit.
 */
static void ring_host(uint32_t events)
{
	barrier();
	/*
	 * Always publish the hint. A read-before-write coalescing check races a
	 * posted host clear and can otherwise suppress the only new doorbell.
	 * Keep READY set on later monitor notifications so an immediate Linux
	 * handoff cannot overwrite the transition before the host sees it.
	 */
	if (console->flags & APE_LINUX_CONSOLE_FLAG_READY)
		events |= APE_LINUX_MBOX_MONITOR_READY;
	*mailbox0 = APE_LINUX_MBOX_VALID | events;
	barrier();
}

/**
 * @ingroup guest_boot_monitor_functions
 *
 * rx_put() - Append one byte to the monitor-to-host console ring.
 * @param byte Byte to publish.
 *
 * @return 1 when the byte was queued or 0 when a full or malformed ring
 * caused it to be counted as dropped.
 */
static int rx_put(uint8_t byte)
{
	volatile uint8_t *ring = (void *)console + console->rx_offset;
	uint32_t producer;
	uint32_t consumer;
	uint32_t spins = RING_WAIT_LIMIT;

	do {
		producer = console->rx_producer;
		consumer = console->rx_consumer;
		if (producer - consumer < console->rx_size)
			break;
		if (producer - consumer > console->rx_size)
			spins = 0;
		barrier();
	} while (spins--);
	if (producer - consumer >= console->rx_size) {
		console->rx_dropped++;
		return 0;
	}
	ring[producer & (console->rx_size - 1)] = byte;
	barrier();
	console->rx_producer = producer + 1;
	return 1;
}

/**
 * @ingroup guest_boot_monitor_functions
 *
 * rx_write() - Append a NUL-terminated diagnostic string to the RX ring.
 * @param text Monitor-owned string to publish.
 */
static void rx_write(const char *text)
{
	while (*text)
		rx_put((uint8_t)*text++);
}

/**
 * range_valid() - Validate one nonempty image range without integer overflow.
 * @param address First A9-visible byte of the image.
 * @param size Image length in bytes.
 * @param ram_base First byte of the advertised allocation.
 * @param ram_size Allocation length in bytes.
 *
 * @return 1 when the complete range lies in RAM, otherwise 0.
 */
static int range_valid(uint32_t address, uint32_t size, uint32_t ram_base,
		       uint32_t ram_size)
{
	if (!size || address < ram_base || size > ram_size)
		return 0;
	return address - ram_base <= ram_size - size;
}

/**
 * boot_error() - Publish a terminal boot-descriptor validation failure.
 * @param error APE_LINUX_BOOT_ERROR_* value recorded for the host.
 */
static void boot_error(uint32_t error)
{
	boot_desc->error = error;
	barrier();
	boot_desc->state = APE_LINUX_BOOT_ERROR;
	barrier();
	ring_host(APE_LINUX_MBOX_MONITOR_CRASH);
}

/**
 * @ingroup guest_boot_monitor_functions
 *
 * maybe_boot_linux() - Validate a ready descriptor and enter its Linux image.
 *
 * A non-ready descriptor is ignored.  Invalid ready descriptors are moved to
 * the error state and reported to the host; a valid descriptor never returns.
 */
static void maybe_boot_linux(void)
{
	volatile uint32_t *dtb_magic;

	barrier();
	if (boot_desc->state != APE_LINUX_BOOT_READY)
		return;
	if (boot_desc->magic != APE_LINUX_BOOT_MAGIC ||
	    boot_desc->version != APE_LINUX_BOOT_VERSION ||
	    boot_desc->header_size != sizeof(*boot_desc) ||
	    boot_desc->flags != APE_LINUX_BOOT_FLAG_LINUX) {
		boot_error(APE_LINUX_BOOT_ERROR_HEADER);
		return;
	}
	if (boot_desc->ram_base != APE_RAM_BASE ||
	    boot_desc->ram_size < APE_LINUX_MIN_BOOT_RAM ||
	    boot_desc->ram_size - 1U > UINT32_MAX - boot_desc->ram_base ||
	    (boot_desc->kernel_iova & (sizeof(uint32_t) - 1)) ||
	    !range_valid(boot_desc->kernel_iova, boot_desc->kernel_size,
			 boot_desc->ram_base, boot_desc->ram_size) ||
	    !range_valid(boot_desc->dtb_iova, boot_desc->dtb_size,
			 boot_desc->ram_base, boot_desc->ram_size) ||
	    (boot_desc->initrd_size &&
	     !range_valid(boot_desc->initrd_iova, boot_desc->initrd_size,
			  boot_desc->ram_base, boot_desc->ram_size))) {
		boot_error(APE_LINUX_BOOT_ERROR_RANGE);
		return;
	}
	if (boot_desc->dtb_size < sizeof(*dtb_magic) ||
	    (boot_desc->dtb_iova & (sizeof(*dtb_magic) - 1))) {
		boot_error(APE_LINUX_BOOT_ERROR_DTB);
		return;
	}
	dtb_magic = (void *)(uintptr_t)boot_desc->dtb_iova;
	if (*dtb_magic != APE_FDT_MAGIC_LE) {
		boot_error(APE_LINUX_BOOT_ERROR_DTB);
		return;
	}

	rx_write("Entering Linux\r\n");
	boot_desc->error = APE_LINUX_BOOT_ERROR_NONE;
	barrier();
	boot_desc->state = APE_LINUX_BOOT_ENTERED;
	barrier();
	ring_host(APE_LINUX_MBOX_CONSOLE_RX |
		  APE_LINUX_MBOX_LINUX_BOOT);
	monitor_enter_linux(boot_desc->kernel_iova,
			    boot_desc->machine_type,
			    boot_desc->dtb_iova);
}

/**
 * @ingroup guest_boot_monitor_functions
 *
 * monitor_exception() - Publish reset-stage exception state and halt.
 * @param exception Monitor exception-vector identifier.
 * @param registers Saved r0-r12 followed by the exception link register.
 * @param cpsr Saved program status at exception entry.
 *
 * The function commits the exception record by publishing its magic after
 * the payload. It leaves the boot descriptor unchanged, notifies the host,
 * and does not return.
 */
void monitor_exception(uint32_t exception, const uint32_t *registers,
		       uint32_t cpsr)
{
	uint32_t i;
	uint32_t value;

	crash_record->magic = 0;
	crash_record->version = APE_LINUX_CRASH_VERSION;
	crash_record->exception = exception;
	crash_record->cpsr = cpsr;
	for (i = 0; i < 13; i++)
		crash_record->registers[i] = registers[i];
	crash_record->sp = (uint32_t)(uintptr_t)(registers + 14);
	crash_record->lr = registers[13];
	crash_record->pc = registers[13];
	__asm__ volatile("mrc p15, 0, %0, c5, c0, 0" : "=r" (value));
	crash_record->dfsr = value;
	__asm__ volatile("mrc p15, 0, %0, c5, c0, 1" : "=r" (value));
	crash_record->ifsr = value;
	__asm__ volatile("mrc p15, 0, %0, c6, c0, 0" : "=r" (value));
	crash_record->dfar = value;
	__asm__ volatile("mrc p15, 0, %0, c6, c0, 2" : "=r" (value));
	crash_record->ifar = value;
	for (i = 0; i < sizeof(crash_record->reserved) / sizeof(uint32_t); i++)
		crash_record->reserved[i] = 0;
	barrier();
	crash_record->magic = APE_LINUX_CRASH_MAGIC;
	barrier();
	ring_host(APE_LINUX_MBOX_MONITOR_CRASH);
	for (;;)
		__asm__ volatile("wfi");
}

/**
 * console_init() - Initialize the shared monitor console and announce ready.
 */
static void console_init(void)
{
	volatile uint32_t *words = (void *)console;
	uint32_t i;

	for (i = 0; i < sizeof(*console) / sizeof(*words); i++)
		words[i] = 0;

	console->magic = APE_LINUX_CONSOLE_MAGIC;
	console->version = APE_LINUX_CONSOLE_VERSION;
	console->header_size = sizeof(*console);
	console->tx_offset = APE_LINUX_CONSOLE_TX_OFFSET;
	console->tx_size = APE_LINUX_CONSOLE_RING_SIZE;
	console->rx_offset = APE_LINUX_CONSOLE_RX_OFFSET;
	console->rx_size = APE_LINUX_CONSOLE_RING_SIZE;
	rx_write("APE monitor ready\r\n");
	barrier();
	console->flags = APE_LINUX_CONSOLE_FLAG_READY;
	barrier();
	ring_host(APE_LINUX_MBOX_MONITOR_READY |
		  APE_LINUX_MBOX_CONSOLE_RX);
}

/**
 * @ingroup guest_boot_monitor_functions
 *
 * consume_tx() - Echo all available host-to-monitor console bytes.
 *
 * The consumer index is published after the bytes have been consumed; one
 * coalesced notification reports both output and newly available TX space.
 */
static void consume_tx(void)
{
	volatile uint8_t *ring = (void *)console + APE_LINUX_CONSOLE_TX_OFFSET;
	uint32_t consumer = console->tx_consumer;
	uint32_t producer;
	int produced = 0;

	barrier();
	producer = console->tx_producer;
	if (producer - consumer > APE_LINUX_CONSOLE_RING_SIZE)
		return;
	while (consumer != producer) {
		rx_put(ring[consumer & (APE_LINUX_CONSOLE_RING_SIZE - 1)]);
		consumer++;
		produced = 1;
	}
	barrier();
	console->tx_consumer = consumer;
	barrier();
	if (produced)
		ring_host(APE_LINUX_MBOX_CONSOLE_RX |
			  APE_LINUX_MBOX_CONSOLE_TX_SPACE);
}

/**
 * @ingroup guest_boot_monitor_functions
 *
 * monitor_main() - Initialize reset-stage services and process host hints.
 *
 * This is the C entry point called by start.S.  It initializes the console,
 * attempts a prepared Linux handoff, and otherwise services mailbox input
 * forever.
 */
void monitor_main(void)
{
	uint32_t message;

	console_init();
	maybe_boot_linux();
	for (;;) {
		message = *mailbox1;
		if (!(message & APE_LINUX_MBOX_VALID))
			continue;
		*mailbox1 = 0;
		barrier();
		if (message & 1U)
			consume_tx();
	}
}
