/* SPDX-License-Identifier: BSD-3-Clause */

	.syntax unified
	.cpu cortex-a9
	.arm

	.equ CONSOLE,            0x80001000
	.equ RX_PRODUCER,        (CONSOLE + 192)
	.equ RX_RING,            (CONSOLE + 0x600)
	.equ AMISC_MAILBOX0,     0x702ec058
	.equ MBOX_CONSOLE_BOOT,  0x80000009
	.equ PRIVATE_BASE,       0x00c00000
	.equ GICC_BASE,          (PRIVATE_BASE + 0x100)
	.equ TWD_BASE,           (PRIVATE_BASE + 0x600)
	.equ GICD_BASE,          (PRIVATE_BASE + 0x1000)
	.equ TIMER_PPI_BIT,      (1 << 29)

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

	/* Disable/clear the private timer before configuring its PPI. */
	ldr	r4, =TWD_BASE
	mov	r0, #0
	str	r0, [r4, #8]
	mov	r0, #1
	str	r0, [r4, #12]

	ldr	r5, =GICD_BASE
	ldr	r0, =TIMER_PPI_BIT
	str	r0, [r5, #0x180]	/* GICD_ICENABLER0 */
	mov	r0, #0x80
	strb	r0, [r5, #(0x400 + 29)]
	ldr	r0, =TIMER_PPI_BIT
	str	r0, [r5, #0x100]	/* GICD_ISENABLER0 */
	mov	r0, #1
	str	r0, [r5, #0]		/* GICD_CTLR: group 0 */

	ldr	r6, =GICC_BASE
	mov	r0, #0xff
	str	r0, [r6, #4]		/* GICC_PMR */
	mov	r0, #1
	str	r0, [r6, #0]		/* GICC_CTLR: group 0 */

	ldr	r0, =0x00100000
	str	r0, [r4, #0]		/* TWD load */
	mov	r0, #5			/* IRQ enable | timer enable */
	str	r0, [r4, #8]
	dsb	sy
	isb
	ldr	r0, =armed
	bl	puts
	bl	notify_host
	cpsie	i

	/* A working PPI vectors to the monitor IRQ handler before this expires. */
	ldr	r7, =5000000
1:
	subs	r7, r7, #1
	bne	1b
	cpsid	i
	ldr	r0, =no_irq
	bl	puts
	ldr	r1, [r4, #12]		/* TWD interrupt status */
	ldr	r0, =status_label
	bl	put_value
	ldr	r1, [r5, #0x200]	/* GICD_ISPENDR0 */
	ldr	r0, =pending_label
	bl	put_value
	bl	notify_host
2:
	wfi
	b	2b

put_value:
	push	{r1, lr}
	bl	puts
	pop	{r0, lr}
	push	{lr}
	bl	puthex
	ldr	r0, =newline
	bl	puts
	pop	{pc}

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
	.asciz	"APE private-timer IRQ test\r\n"
armed:
	.asciz	"Private timer PPI 29 armed\r\n"
no_irq:
	.asciz	"No IRQ vector observed\r\n"
status_label:
	.asciz	"TWD STATUS = 0x"
pending_label:
	.asciz	"GIC PENDING= 0x"
newline:
	.asciz	"\r\n"
	.size _start, . - _start
