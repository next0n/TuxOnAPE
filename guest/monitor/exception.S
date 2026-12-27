/* SPDX-License-Identifier: BSD-3-Clause */

	.syntax unified
	.cpu cortex-a9
	.arm

	.equ STACK_UNDEFINED, 0x8000e000
	.equ STACK_ABORT,     0x8000e400
	.equ STACK_IRQ,       0x8000e800
	.equ STACK_FIQ,       0x8000ec00
	.equ STACK_SVC,       0x8000f000

	.text
	.align 2
	.global monitor_setup_mode_stacks
	.type monitor_setup_mode_stacks, %function
monitor_setup_mode_stacks:
	mrs	r3, cpsr
	cpsid	if
	cps	#0x1b
	ldr	sp, =STACK_UNDEFINED
	cps	#0x17
	ldr	sp, =STACK_ABORT
	cps	#0x12
	ldr	sp, =STACK_IRQ
	cps	#0x11
	ldr	sp, =STACK_FIQ
	cps	#0x13
	ldr	sp, =STACK_SVC
	msr	cpsr_c, r3
	bx	lr
	.size monitor_setup_mode_stacks, . - monitor_setup_mode_stacks

	.macro exception_handler name, number, correction
	.global \name
	.type \name, %function
\name:
	sub	lr, lr, #\correction
	stmdb	sp!, {r0-r12, lr}
	mrs	r2, spsr
	mov	r0, #\number
	mov	r1, sp
	bl	monitor_exception
1:
	b	1b
	.size \name, . - \name
	.endm

	exception_handler monitor_undefined, 1, 4
	exception_handler monitor_svc, 2, 0
	exception_handler monitor_prefetch_abort, 3, 4
	exception_handler monitor_data_abort, 4, 8
	exception_handler monitor_reserved, 5, 0
	exception_handler monitor_irq, 6, 4
	exception_handler monitor_fiq, 7, 4

	.global monitor_enter_linux
	.type monitor_enter_linux, %function
monitor_enter_linux:
	mov	r4, r0
	mov	r5, r1
	mov	r6, r2
	cpsid	if
	cps	#0x13
	mrc	p15, 0, r3, c1, c0, 0
	bic	r3, r3, #1
	bic	r3, r3, #4
	mcr	p15, 0, r3, c1, c0, 0
	dsb	sy
	isb
	mov	r0, #0
	mov	r1, r5
	mov	r2, r6
	bx	r4
	.size monitor_enter_linux, . - monitor_enter_linux
