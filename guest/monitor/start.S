/* SPDX-License-Identifier: BSD-3-Clause */
/* Architecture: ../../docs/architecture/a9-boot-monitor.md#private-low-memory-ownership */

	.syntax unified
	.cpu cortex-a9
	.arm

	.equ APE_TEST_RESULT, 0x80000f00
	.equ APE_TEST_MAGIC,  0x41504521
	.equ APE_TEST_STACK,  0x8000f000

	.section .text.start, "ax", %progbits
	.align 2
	.global _start
	.type _start, %function
_start:
	b	reset_entry
	b	monitor_undefined
	b	monitor_svc
	b	monitor_prefetch_abort
	b	monitor_data_abort
	b	monitor_reserved
	b	monitor_irq
	b	monitor_fiq

reset_entry:
	cpsid	if
	mrc	p15, 0, r0, c1, c0, 0
	bic	r0, r0, #1
	bic	r0, r0, #4
	bic	r0, r0, #0x1000
	mcr	p15, 0, r0, c1, c0, 0
	dsb	sy
	isb
	bl	monitor_invalidate_l1
	mov	r0, #0
	mcr	p15, 0, r0, c8, c7, 0
	mcr	p15, 0, r0, c7, c5, 0
	mcr	p15, 0, r0, c7, c5, 6
	dsb	sy
	isb
	ldr	sp, =APE_TEST_STACK
	bl	monitor_setup_mode_stacks
	ldr	r0, =APE_TEST_RESULT
	ldr	r1, =APE_TEST_MAGIC
	str	r1, [r0]
	dsb	sy
	bl	monitor_main

1:
	b	1b
	.size _start, . - _start

	/*
	 * Invalidate, rather than clean, potentially stale L1 data from a
	 * previous A9 run. Cleaning it could overwrite the new host image.
	 */
	.type monitor_invalidate_l1, %function
monitor_invalidate_l1:
	mov	r0, #0
	mcr	p15, 2, r0, c0, c0, 0
	isb
	mrc	p15, 1, r0, c0, c0, 0
	movw	r3, #0x3ff
	and	r3, r3, r0, lsr #3
	clz	r1, r3
	mov	r2, #1
	mov	r3, r3, lsl r1
	movs	r1, r2, lsl r1
	moveq	r1, #1
	and	r2, r0, #7
	add	r2, r2, #4
2:
	movw	ip, #0x7fff
	and	r0, ip, r0, lsr #13
3:
	mov	ip, r0, lsl r2
	orr	ip, ip, r3
	mcr	p15, 0, ip, c7, c6, 2
	subs	r0, r0, #1
	bpl	3b
	subs	r3, r3, r1
	bcc	4f
	mrc	p15, 1, r0, c0, c0, 0
	b	2b
4:
	dsb	st
	isb
	bx	lr
	.size monitor_invalidate_l1, . - monitor_invalidate_l1
