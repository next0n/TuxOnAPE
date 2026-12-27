/* SPDX-License-Identifier: BSD-3-Clause */
OUTPUT_ARCH(arm)
ENTRY(_start)

SECTIONS
{
	. = 0x82000000;
	.text : ALIGN(4)
	{
		KEEP(*(.text.start))
		*(.text*)
		*(.rodata*)
	}
	/DISCARD/ :
	{
		*(.comment)
		*(.note*)
		*(.ARM.attributes)
	}
}
