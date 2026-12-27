/* SPDX-License-Identifier: BSD-3-Clause */

	.syntax unified
	.cpu cortex-a9
	.arm

	.equ CONSOLE,            0x80001000
	.equ RX_PRODUCER,        (CONSOLE + 192)
	.equ RX_RING,            (CONSOLE + 0x600)
	.equ AMISC_MAILBOX0,     0x702ec058
	.equ MBOX_CONSOLE_BOOT,  0x80000009

	.section .text.start, "ax", %progbits
	.align 2
	.global _start
	.type _start, %function
_start:
	b	start
	.space	0x20
	.word	0x016f2818

start:
	cpsid	if
	ldr	sp, =0x8000d000
	ldr	r0, =banner
	bl	puts

	mrc	p15, 0, r1, c0, c0, 0	/* MIDR */
	ldr	r0, =midr_label
	bl	put_value
	mrc	p15, 0, r1, c0, c0, 5	/* MPIDR */
	ldr	r0, =mpidr_label
	bl	put_value
	mrc	p15, 0, r1, c1, c0, 0	/* SCTLR */
	ldr	r0, =sctlr_label
	bl	put_value
	mrc	p15, 0, r1, c12, c0, 0	/* VBAR */
	ldr	r0, =vbar_label
	bl	put_value
	mrc	p15, 4, r1, c15, c0, 0	/* Cortex-A9 CBAR */
	mov	r8, r1
	ldr	r0, =cbar_label
	bl	put_value

	/* Enable and reset the PMU cycle counter, then prove that it advances. */
	mrc	p15, 0, r1, c9, c12, 0	/* PMCR */
	orr	r1, r1, #(1 << 0)
	orr	r1, r1, #(1 << 2)
	mcr	p15, 0, r1, c9, c12, 0
	mov	r1, #(1 << 31)
	mcr	p15, 0, r1, c9, c12, 1	/* PMCNTENSET */
	isb
	mrc	p15, 0, r6, c9, c13, 0
	ldr	r7, =10000
1:
	subs	r7, r7, #1
	bne	1b
	mrc	p15, 0, r7, c9, c13, 0
	ldr	r0, =pmccntr0_label
	mov	r1, r6
	bl	put_value
	ldr	r0, =pmccntr1_label
	mov	r1, r7
	bl	put_value
	sub	r1, r7, r6
	ldr	r0, =pmcdelta_label
	bl	put_value
	bl	notify_host

	/* CBAR identifies the MPCore private-peripheral region. */
	bic	r8, r8, #0xff
	bic	r8, r8, #0xf00
	ldr	r1, [r8, #0x000]	/* SCU control */
	ldr	r0, =scu_ctrl_label
	bl	put_value
	ldr	r1, [r8, #0x004]	/* SCU configuration */
	ldr	r0, =scu_config_label
	bl	put_value
	ldr	r1, [r8, #0x200]	/* global timer count low */
	ldr	r0, =global_lo_label
	bl	put_value
	ldr	r1, [r8, #0x600]	/* private timer load */
	ldr	r0, =twd_load_label
	bl	put_value
	ldr	r1, [r8, #0x604]	/* private timer counter */
	ldr	r0, =twd_count_label
	bl	put_value
	ldr	r1, [r8, #0x608]	/* private timer control */
	ldr	r0, =twd_ctrl_label
	bl	put_value
	ldr	r1, [r8, #0x60c]	/* private timer IRQ status */
	ldr	r0, =twd_status_label
	bl	put_value

	/* Run the private timer without its interrupt enabled. */
	mvn	r1, #0
	str	r1, [r8, #0x600]
	mov	r1, #1
	str	r1, [r8, #0x608]
	dsb	sy
	ldr	r6, [r8, #0x604]
	ldr	r7, =10000
7:
	subs	r7, r7, #1
	bne	7b
	ldr	r7, [r8, #0x604]
	mov	r1, #0
	str	r1, [r8, #0x608]
	sub	r1, r6, r7
	ldr	r0, =twddelta_label
	bl	put_value

	/* Probe the standard Cortex-A9 MPCore GIC offsets behind CBAR. */
	ldr	r1, [r8, #0x100]
	ldr	r0, =gicc_ctrl_label
	bl	put_value
	ldr	r1, [r8, #0x104]
	ldr	r0, =gicc_pmr_label
	bl	put_value
	ldr	r1, [r8, #0x1fc]
	ldr	r0, =gicc_iidr_label
	bl	put_value
	add	r9, r8, #0x1000
	ldr	r1, [r9, #0x000]
	ldr	r0, =gicd_ctrl_label
	bl	put_value
	ldr	r1, [r9, #0x004]
	ldr	r0, =gicd_typer_label
	bl	put_value
	ldr	r1, [r9, #0x008]
	ldr	r0, =gicd_iidr_label
	bl	put_value
	bl	notify_host

	/* Compare the documented system-bus AGIC distributor/CPU windows. */
	ldr	r9, =0x702f9000
	ldr	r1, [r9, #0x000]
	ldr	r0, =agicd_ctrl_label
	bl	put_value
	ldr	r1, [r9, #0x004]
	ldr	r0, =agicd_typer_label
	bl	put_value
	ldr	r1, [r9, #0x008]
	ldr	r0, =agicd_iidr_label
	bl	put_value
	ldr	r9, =0x702fa000
	ldr	r1, [r9, #0x000]
	ldr	r0, =agicc0_ctrl_label
	bl	put_value
	ldr	r1, [r9, #0x004]
	ldr	r0, =agicc0_pmr_label
	bl	put_value
	ldr	r1, [r9, #0x0fc]
	ldr	r0, =agicc0_iidr_label
	bl	put_value
	ldr	r9, =0x702fb000
	ldr	r1, [r9, #0x000]
	ldr	r0, =agicc1_ctrl_label
	bl	put_value
	ldr	r1, [r9, #0x004]
	ldr	r0, =agicc1_pmr_label
	bl	put_value
	ldr	r1, [r9, #0x0fc]
	ldr	r0, =agicc1_iidr_label
	bl	put_value
	bl	notify_host

2:
	wfi
	b	2b

/* r0 = label, r1 = value */
put_value:
	push	{r1, lr}
	bl	puts
	pop	{r0, lr}
	push	{lr}
	bl	puthex
	ldr	r0, =newline
	bl	puts
	pop	{pc}

/* r0 = NUL-terminated text */
puts:
	push	{r4-r7, lr}
	mov	r4, r0
	ldr	r5, =RX_PRODUCER
	ldr	r6, [r5]
	ldr	r7, =RX_RING
3:
	ldrb	r0, [r4], #1
	cmp	r0, #0
	beq	4f
	ubfx	r1, r6, #0, #10
	strb	r0, [r7, r1]
	add	r6, r6, #1
	b	3b
4:
	dsb	sy
	str	r6, [r5]
	dsb	sy
	pop	{r4-r7, pc}

/* r0 = 32-bit value */
puthex:
	push	{r4-r7, lr}
	mov	r4, r0
	ldr	r5, =RX_PRODUCER
	ldr	r6, [r5]
	ldr	r7, =RX_RING
	mov	r2, #8
5:
	lsr	r0, r4, #28
	cmp	r0, #10
	addlt	r0, r0, #'0'
	addge	r0, r0, #('a' - 10)
	ubfx	r1, r6, #0, #10
	strb	r0, [r7, r1]
	add	r6, r6, #1
	lsl	r4, r4, #4
	subs	r2, r2, #1
	bne	5b
	dsb	sy
	str	r6, [r5]
	dsb	sy
	pop	{r4-r7, pc}

notify_host:
	push	{r0-r2, lr}
	ldr	r0, =AMISC_MAILBOX0
6:
	ldr	r1, [r0]
	cmp	r1, #0
	bne	6b
	ldr	r1, =MBOX_CONSOLE_BOOT
	dsb	sy
	str	r1, [r0]
	dsb	sy
	pop	{r0-r2, pc}

banner:
	.asciz	"APE Cortex-A9 CPU probe\r\n"
midr_label:
	.asciz	"MIDR       = 0x"
mpidr_label:
	.asciz	"MPIDR      = 0x"
sctlr_label:
	.asciz	"SCTLR      = 0x"
vbar_label:
	.asciz	"VBAR       = 0x"
cbar_label:
	.asciz	"CBAR       = 0x"
pmccntr0_label:
	.asciz	"PMCCNTR(0) = 0x"
pmccntr1_label:
	.asciz	"PMCCNTR(1) = 0x"
pmcdelta_label:
	.asciz	"PMU delta  = 0x"
scu_ctrl_label:
	.asciz	"SCU CTRL   = 0x"
scu_config_label:
	.asciz	"SCU CONFIG = 0x"
global_lo_label:
	.asciz	"GTIMER LOW = 0x"
twd_load_label:
	.asciz	"TWD LOAD   = 0x"
twd_count_label:
	.asciz	"TWD COUNT  = 0x"
twd_ctrl_label:
	.asciz	"TWD CTRL   = 0x"
twd_status_label:
	.asciz	"TWD STATUS = 0x"
twddelta_label:
	.asciz	"TWD delta  = 0x"
gicc_ctrl_label:
	.asciz	"CBAR GICC CTRL  = 0x"
gicc_pmr_label:
	.asciz	"CBAR GICC PMR   = 0x"
gicc_iidr_label:
	.asciz	"CBAR GICC IIDR  = 0x"
gicd_ctrl_label:
	.asciz	"CBAR GICD CTRL  = 0x"
gicd_typer_label:
	.asciz	"CBAR GICD TYPER = 0x"
gicd_iidr_label:
	.asciz	"CBAR GICD IIDR  = 0x"
agicd_ctrl_label:
	.asciz	"AGICD CTRL = 0x"
agicd_typer_label:
	.asciz	"AGICD TYPER= 0x"
agicd_iidr_label:
	.asciz	"AGICD IIDR = 0x"
agicc0_ctrl_label:
	.asciz	"AGICC0 CTRL= 0x"
agicc0_pmr_label:
	.asciz	"AGICC0 PMR = 0x"
agicc0_iidr_label:
	.asciz	"AGICC0 IIDR= 0x"
agicc1_ctrl_label:
	.asciz	"AGICC1 CTRL= 0x"
agicc1_pmr_label:
	.asciz	"AGICC1 PMR = 0x"
agicc1_iidr_label:
	.asciz	"AGICC1 IIDR= 0x"
newline:
	.asciz	"\r\n"
	.size _start, . - _start
