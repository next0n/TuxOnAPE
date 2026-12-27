/* SPDX-License-Identifier: BSD-3-Clause */

	.syntax unified
	.cpu cortex-a9
	.arm

	.equ BOOT_DESC,        0x80002000
	.equ BOOT_RESULT,      (BOOT_DESC + 64)
	.equ CONSOLE,          0x80001000
	.equ RX_PRODUCER,      (CONSOLE + 192)
	.equ RX_RING,          (CONSOLE + 0x600)
	.equ AMISC_MAILBOX0,   0x702ec058
	.equ EXPECTED_DTB,     0x88000000
	.equ RESULT_MAGIC,     0x48414e44
	.equ RESULT_PASS,      0x50415353
	.equ RESULT_FAIL,      0x4641494c
	.equ MBOX_CONSOLE_BOOT, 0x80000009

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
	ldr	r4, =BOOT_RESULT
	ldr	r5, =RESULT_MAGIC
	str	r5, [r4, #0]
	str	r0, [r4, #4]
	str	r1, [r4, #8]
	str	r2, [r4, #12]
	cmp	r0, #0
	bne	failed
	cmn	r1, #1
	bne	failed
	ldr	r5, =EXPECTED_DTB
	cmp	r2, r5
	bne	failed
	ldr	r5, =RESULT_PASS
	ldr	r6, =pass_message
	b	publish

failed:
	ldr	r5, =RESULT_FAIL
	ldr	r6, =fail_message

publish:
	str	r5, [r4, #16]
	ldr	r7, =RX_PRODUCER
	ldr	r8, [r7]
	ldr	r9, =RX_RING

1:
	ldrb	r0, [r6], #1
	cmp	r0, #0
	beq	2f
	ubfx	r1, r8, #0, #10
	strb	r0, [r9, r1]
	add	r8, r8, #1
	b	1b

2:
	dsb	sy
	str	r8, [r7]
	dsb	sy
	ldr	r0, =AMISC_MAILBOX0
3:
	ldr	r1, [r0]
	cmp	r1, #0
	bne	3b
	ldr	r1, =MBOX_CONSOLE_BOOT
	str	r1, [r0]
	dsb	sy
4:
	wfi
	b	4b

pass_message:
	.asciz	"Linux handoff passed\r\n"
fail_message:
	.asciz	"Linux handoff FAILED\r\n"
	.size _start, . - _start
