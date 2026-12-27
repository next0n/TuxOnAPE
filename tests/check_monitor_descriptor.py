#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Exercise reset-stage descriptor decisions with the reference monitor code."""

import os
from pathlib import Path
import shlex
import subprocess
from tempfile import TemporaryDirectory

from check_shared_ordering import ROOT, function


PRELUDE = r"""
#include <assert.h>
#include <stdint.h>
#include <sys/mman.h>
#include "ape_linux.h"
#define APE_RAM_BASE 0x80000000U
#define APE_FDT_MAGIC_LE 0xedfe0dd0U
static struct ape_linux_boot_desc descriptor;
static struct ape_linux_boot_desc *boot_desc = &descriptor;
static unsigned int error, entered;
static void barrier(void) {}
static void boot_error(uint32_t value) { error = value; }
static void ring_host(uint32_t mask) { (void)mask; }
static void rx_write(const char *text) { (void)text; }
static void monitor_enter_linux(uint32_t kernel, uint32_t machine, uint32_t dtb)
{
    assert(kernel == descriptor.kernel_iova &&
           machine == descriptor.machine_type && dtb == descriptor.dtb_iova);
    entered++;
}
"""

MAIN = r"""
int main(void)
{
    uint32_t *dtb = mmap((void *)0x82000000, 4096, PROT_READ | PROT_WRITE,
                         MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    assert(dtb == (void *)0x82000000);
    descriptor = (struct ape_linux_boot_desc){
        .magic = APE_LINUX_BOOT_MAGIC, .version = APE_LINUX_BOOT_VERSION,
        .header_size = sizeof(descriptor), .state = APE_LINUX_BOOT_READY,
        .flags = APE_LINUX_BOOT_FLAG_LINUX,
        .ram_base = APE_RAM_BASE, .ram_size = 0x10000000,
        .kernel_iova = 0x81000000, .kernel_size = 4096,
        .dtb_iova = (uintptr_t)dtb, .dtb_size = 4096,
    };
    #define REJECT(field, bad_value, expected) do { \
        struct ape_linux_boot_desc saved = descriptor; \
        descriptor.field = (bad_value); \
        error = 0; \
        maybe_boot_linux(); \
        assert(error == (expected) && !entered); \
        descriptor = saved; \
    } while (0)
    REJECT(state, 0, 0);
    REJECT(magic, 0, APE_LINUX_BOOT_ERROR_HEADER);
    REJECT(version, 0, APE_LINUX_BOOT_ERROR_HEADER);
    REJECT(header_size, 0, APE_LINUX_BOOT_ERROR_HEADER);
    REJECT(flags, 0, APE_LINUX_BOOT_ERROR_HEADER);
    REJECT(ram_base, 0, APE_LINUX_BOOT_ERROR_RANGE);
    REJECT(ram_size, 0, APE_LINUX_BOOT_ERROR_RANGE);
    REJECT(ram_size, UINT32_MAX, APE_LINUX_BOOT_ERROR_RANGE);
    REJECT(kernel_iova, 0x81000001, APE_LINUX_BOOT_ERROR_RANGE);
    REJECT(kernel_iova, 0x90000000, APE_LINUX_BOOT_ERROR_RANGE);
    REJECT(kernel_size, 0, APE_LINUX_BOOT_ERROR_RANGE);
    REJECT(dtb_iova, 0x90000000, APE_LINUX_BOOT_ERROR_RANGE);
    REJECT(dtb_size, 0, APE_LINUX_BOOT_ERROR_RANGE);
    REJECT(dtb_size, 1, APE_LINUX_BOOT_ERROR_DTB);
    REJECT(dtb_iova, 0x82000001, APE_LINUX_BOOT_ERROR_DTB);
    REJECT(initrd_size, 4096, APE_LINUX_BOOT_ERROR_RANGE);
    #undef REJECT
    error = 0;
    maybe_boot_linux();
    assert(error == APE_LINUX_BOOT_ERROR_DTB && !entered);
    *dtb = APE_FDT_MAGIC_LE;
    maybe_boot_linux();
    assert(descriptor.state == APE_LINUX_BOOT_ENTERED && entered == 1);
    assert(!munmap(dtb, 4096));
}
"""


def main():
    source = (ROOT / "guest/monitor/console.c").read_text()
    start = source.index("static int range_valid(")
    end = source.index("\n}", start) + len("\n}")
    handoff = "static void maybe_boot_linux(void) {" + function(source, "maybe_boot_linux") + "\n}"
    with TemporaryDirectory() as output:
        path = Path(output) / "descriptor.c"
        binary = path.with_suffix("")
        path.write_text(PRELUDE + source[start:end] + "\n" + handoff + "\n" + MAIN)
        subprocess.run([*shlex.split(os.environ.get("CC", "cc")), "-Wall", "-Wextra",
                        "-Werror", "-I", str(ROOT / "include/uapi"), str(path),
                        "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)
    print("Monitor descriptor validation: passed")


if __name__ == "__main__":
    main()
