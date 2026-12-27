/* SPDX-License-Identifier: BSD-3-Clause */
/* Architecture: ../../docs/architecture/a9-boot-monitor.md#private-low-memory-ownership */
OUTPUT_ARCH(arm)
ENTRY(_start)

SECTIONS
{
	. = 0x80000000;

	.text : ALIGN(4)
	{
		KEEP(*(.text.start))
		*(.text*)
	}

	.rodata : ALIGN(4)
	{
		*(.rodata*)
	}

	.data : ALIGN(4)
	{
		*(.data*)
	}

	.bss (NOLOAD) : ALIGN(4)
	{
		__bss_start = .;
		*(.bss*)
		*(COMMON)
		__bss_end = .;
	}

	ASSERT(__bss_end <= 0x80000f00, "monitor overlaps readiness marker")

	/DISCARD/ :
	{
		*(.comment)
		*(.note*)
		*(.ARM.exidx*)
		*(.ARM.extab*)
		*(.ARM.attributes)
	}
}
