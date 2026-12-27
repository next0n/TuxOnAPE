/* SPDX-License-Identifier: BSD-3-Clause */

	.syntax unified
	.cpu cortex-a9
	.arm

	.section .text.start, "ax", %progbits
	.align 2
	.global _start
	.type _start, %function
_start:
	b	start
	.space	0x20
	.word	0x016f2818

start:
	udf	#0
1:
	b	1b
	.size _start, . - _start
