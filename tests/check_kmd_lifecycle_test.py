#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Exercise KMD reset and mailbox retry logic with deterministic fault stubs."""

import os
from pathlib import Path
import shlex
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def function(source, result, name):
    start = source.index("static {} {}(".format(result, name))
    end = source.index("\n}", start) + 2
    return source[start:end]


def main():
    driver = (ROOT / "host/module/ape_linux_host.c").read_text()
    functions = "\n".join(function(driver, result, name) for result, name in (
        ("int", "ape_stop_locked"), ("int", "ape_drop_ram"), ("int", "ape_open"),
        ("long", "ape_ioctl_alloc_ram"), ("long", "ape_ioctl_boot"),
        ("int", "ape_enable_clocks"), ("void", "ape_disable_clocks"),
        ("void", "ape_restore_clock_rates"), ("irqreturn_t", "ape_mailbox_rx_irq"),
        ("irqreturn_t", "ape_unexpected_a9_irq"), ("int", "ape_probe"),
        ("int", "ape_remove"), ("long", "ape_ioctl_set_eventfd"), ("long", "ape_ioctl_get_event"),
    ))
    constants = "\n".join(line for line in driver.splitlines() if
                         line.startswith(("#define APE_EVP", "#define APE_AMISC",
                                          "#define APE_MAILBOX_INVALID", "#define APE_ARM_LDR")))
    fixtures = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdlib.h>

typedef uint64_t u64;
typedef uint32_t u32;
typedef int irqreturn_t;
#define IRQ_HANDLED 1
#define atomic64_inc(count) (++*(count))
#define xchg(target, replacement) exchange_int(target, replacement)
static int exchange_int(int *value, int replacement)
{
    int old = *value;
    *value = replacement;
    return old;
}
typedef uint64_t resource_size_t;
typedef uint64_t dma_addr_t;
#define U32_MAX UINT32_MAX
#define APE_RESOURCE_AMC 0
#define APE_RESOURCE_AMISC 1
#define GFP_KERNEL 0
#define THIS_MODULE NULL
#define O_RDWR 2
#define O_CLOEXEC 1
#define IS_ALIGNED(value, alignment) ((value) % (alignment) == 0)
#define PAGE_SIZE 4096
#define PAGE_ALIGN(value) (((value) + PAGE_SIZE - 1) & ~(uint64_t)(PAGE_SIZE - 1))
#define dev_info(...) ((void)0)
#define __user
#define spin_lock_irqsave(lock, flags) ((void)(lock), (flags) = 0)
#define spin_unlock_irqrestore(lock, flags) ((void)(lock), (void)(flags))
#define mutex_lock(lock) ((void)(lock))
#define mutex_unlock(lock) ((void)(lock))
static unsigned int error_logs;
#define dev_err(...) ((void)++error_logs)
#define dev_err_ratelimited(...) dev_err(__VA_ARGS__)
#define dev_emerg(...) ((void)0)
#include "ape_linux.h"

struct ape_linux_ram { void *dev, *cpu_addr; size_t size; dma_addr_t dma_addr; };
struct dma_buf { int refs; struct ape_linux_ram *priv; void *file; };
struct export_info { const int *ops; int flags; size_t size; struct ape_linux_ram *priv; };
#define DEFINE_DMA_BUF_EXPORT_INFO(name) struct export_info name = { 0 }
static unsigned long a9_iova_base = 0x80000000;
static unsigned int default_ram_mb = 4, max_ram_mb = 16;
enum alloc_failure { ALLOC_OK, METADATA, DMA_MEMORY, WRONG_IOVA, MODULE,
                     EXPORT, FD_RESERVATION, COPY_OUT };
static enum alloc_failure alloc_failure;
static unsigned int dma_refs, device_refs, module_refs, uninstalled_fds;
static int ape_dmabuf_ops;
static struct dma_buf exported;
static struct ape_linux_dev *current_device;

static int memchr_inv(const void *start, int value, size_t size)
{
    const unsigned char *bytes = start;
    for (size_t i = 0; i < size; i++)
        if (bytes[i] != value)
            return 1;
    return 0;
}
static void *kzalloc(size_t size, int flags)
{
    (void)flags;
    return alloc_failure == METADATA ? NULL : calloc(1, size);
}
#define kfree free
static void *get_device(void *device) { device_refs++; return device; }
static void put_device(void *device) { assert(device && device_refs-- == 1); }
static void *dma_alloc_at_coherent(void *dev, size_t size, dma_addr_t *addr, int flags)
{
    (void)flags;
    assert(dev && size == PAGE_SIZE && *addr == a9_iova_base);
    if (alloc_failure == DMA_MEMORY)
        return NULL;
    if (alloc_failure == WRONG_IOVA)
        *addr += PAGE_SIZE;
    assert(++dma_refs == 1);
    return &exported;
}
static void dma_free_coherent(void *dev, size_t size, void *memory, dma_addr_t addr)
{
    assert(dev && size == PAGE_SIZE && memory == &exported);
    assert(addr == a9_iova_base || addr == a9_iova_base + PAGE_SIZE);
    assert(dma_refs-- == 1);
}
static bool try_module_get(void *module)
{
    (void)module;
    if (alloc_failure == MODULE)
        return false;
    assert(++module_refs == 1);
    return true;
}
static void module_put(void *module) { (void)module; assert(module_refs-- == 1); }
static struct dma_buf *dma_buf_export(struct export_info *info)
{
    if (alloc_failure == EXPORT)
        return NULL;
    exported = (struct dma_buf){ .refs = 1, .priv = info->priv, .file = &exported };
    return &exported;
}
static int get_unused_fd_flags(int flags)
{
    assert(flags == O_CLOEXEC);
    if (alloc_failure == FD_RESERVATION)
        return -EMFILE;
    assert(++uninstalled_fds == 1);
    return 5;
}
static void put_unused_fd(int fd) { assert(fd == 5 && uninstalled_fds-- == 1); }
static void get_dma_buf(struct dma_buf *buffer) { buffer->refs++; }
struct eventfd_ctx { int signals, releases; };
static struct eventfd_ctx replacement;
static bool privileged = true;
#define capable(capability) privileged
#define copy_from_user(dst, src, size) (memcpy(dst, src, size), 0)
#define IS_ERR(ctx) ((ctx) == NULL)
#define PTR_ERR(ctx) (-EBADF)
static struct eventfd_ctx *eventfd_ctx_fdget(int fd)
{
    return fd == 7 ? &replacement : NULL;
}
static void eventfd_ctx_put(struct eventfd_ctx *ctx)
{
    ctx->releases++;
}
struct file { void *private_data; };
struct inode { int unused; };
struct miscdevice { int minor; const char *name; void *fops, *parent; };
#define container_of(ptr, type, member) ((type *)((char *)(ptr) - offsetof(type, member)))
static int nonseekable_open(struct inode *inode, struct file *file)
{
    (void)inode;
    (void)file;
    return 0;
}
#define READ_ONCE(value) (value)
struct clk { unsigned long rate; int set_error; bool enabled; };
struct ape_clock_desc {
    const char *name;
    struct clk *clk;
    bool enabled;
    unsigned long original_rate_hz;
};
static bool diagnostic_markers;
static unsigned int restored_rates;
static unsigned long clk_get_rate(struct clk *clock) { return clock->rate; }
static int clk_set_rate(struct clk *clock, unsigned long rate)
{
    restored_rates++;
    if (clock->set_error)
        return clock->set_error;
    clock->rate = rate;
    return 0;
}
static struct clk provider_clocks[APE_LINUX_CLOCK_COUNT];
static unsigned int clocks_owned;
static int clock_get_failure = -1, clock_enable_failure = -1;
static struct clk *devm_clk_get(void *dev, const char *name)
{
    static const char *const names[] = {
        "adsp.ape", "adsp", "adsp_cpu_abus", "adspneon", "adsp.apb2ape"
    };
    assert(dev && name);
    for (int i = 0; i < APE_LINUX_CLOCK_COUNT; i++)
        if (!strcmp(name, names[i]))
            return i == clock_get_failure ? NULL : &provider_clocks[i];
    assert(false);
    return NULL;
}
static int clk_prepare_enable(struct clk *clock)
{
    if (clock_enable_failure >= 0 && clock == &provider_clocks[clock_enable_failure])
        return -EIO;
    assert(!clock->enabled);
    clocks_owned++;
    clock->enabled = true;
    return 0;
}
static void clk_disable_unprepare(struct clk *clock)
{
    assert(clock->enabled && clocks_owned);
    clocks_owned--;
    clock->enabled = false;
}
struct ape_linux_dev {
    struct miscdevice miscdev;
    bool open;
    int lock, event_lock, event_wait;
    void *reset;
    void *dev, *bwmgr, *agic_dist;
    struct ape_clock_desc clocks[5];
    int crash_events;
    uint8_t *regs[2];
    resource_size_t reg_base[2], reg_size[2], evp_base, evp_size;
    bool recv_irq_enabled, send_irq_enabled;
    int recv_irq, send_irq;
    enum ape_linux_state state;
    bool reset_asserted;
    int mailbox_route_failed;
    struct dma_buf *ram_dmabuf;
    unsigned int pending_events, last_mailbox, eventfd_mask;
    u64 event_epoch;
    struct eventfd_ctx *eventfd;
};

static struct ape_linux_dev *copy_device;
static int reset_error, deassert_error, wakeups;
static unsigned int boot_barriers, stop_attempts, detached, clock_cleanup;
static void fd_install(int fd, void *file)
{
    assert(file == &exported && exported.refs == 2 && current_device->ram_dmabuf == &exported);
    assert(current_device->state == APE_LINUX_STATE_RAM_ALLOCATING);
    put_unused_fd(fd);
}
static void writel(u32 value, void *addr) { memcpy(addr, &value, sizeof(value)); }
static u32 readl(void *addr) { u32 value; memcpy(&value, addr, sizeof(value)); return value; }
static void disable_irq(int irq) { assert(irq > 0); }
static unsigned int route_irq_masks;
static void disable_irq_nosync(int irq)
{
    assert(irq > 0);
    route_irq_masks++;
}
static void enable_irq(int irq) { assert(irq > 0); }
static void ape_clear_a9_mailbox_irq(struct ape_linux_dev *ape) { assert(ape); }
static void dma_wmb(void) { boot_barriers++; }
static u64 ape_timer_rate_hz(struct ape_linux_dev *ape) { assert(ape); return 153600000; }
static int reset_control_deassert(void *reset)
{
    (void)reset;
    assert(boot_barriers);
    return deassert_error;
}
struct platform_device { struct { void *of_node; } dev; struct ape_linux_dev *controller; };
#define platform_get_drvdata(pdev) ((pdev)->controller)
static int dev_attr_crash_events;
#define ape_diagnostic_stage(ape, msg) ((void)(ape))
#define device_remove_file(dev, attr) ((void)(dev), (void)(attr), attributes -= !!attributes)
static void misc_deregister(struct miscdevice *misc) { assert(misc); detached++; }
static unsigned int attributes;
static bool mailbox_enabled;
static void ape_set_a9_mailbox_irq(struct ape_linux_dev *ape, bool enabled)
{ assert(ape); mailbox_enabled = enabled; }
static void ape_clear_eventfd(struct ape_linux_dev *ape) { ape->eventfd = NULL; }
static void ape_release_bwmgr(struct ape_linux_dev *ape) { assert(ape); ape->bwmgr = NULL; clock_cleanup++; }

static bool fail_copy, change_epoch;

static int reset_control_assert(void *reset)
{
    (void)reset;
    stop_attempts++;
    return reset_error;
}

static void dma_buf_put(struct dma_buf *buffer)
{
    if (!--buffer->refs && buffer->priv) {
        struct ape_linux_ram *ram = buffer->priv;
        dma_free_coherent(ram->dev, ram->size, ram->cpu_addr, ram->dma_addr);
        put_device(ram->dev);
        module_put(THIS_MODULE);
        free(ram);
        buffer->priv = NULL;
    }
}

static void eventfd_signal(struct eventfd_ctx *counter, int count)
{
    counter->signals += count;
}

static void wake_up_interruptible(int *queue)
{
    (void)queue;
    wakeups++;
}

static bool inspect_alloc_reservation;
static int ape_drop_ram(struct ape_linux_dev *ape);
static long ape_ioctl_boot(struct ape_linux_dev *ape, unsigned long arg);

static int copy_to_user(void *target, const void *source, unsigned long length)
{
    if (inspect_alloc_reservation) {
        struct ape_linux_boot boot = { .entry_iova = 0x80000000 };
        assert(current_device->state == APE_LINUX_STATE_RAM_ALLOCATING);
        assert(!current_device->ram_dmabuf && uninstalled_fds == 1);
        assert(ape_drop_ram(current_device) == -EBUSY);
        assert(ape_ioctl_boot(current_device, (unsigned long)&boot) == -EBUSY);
        inspect_alloc_reservation = false;
    }
    if (change_epoch) {
        copy_device->event_epoch++;
        copy_device->pending_events = APE_LINUX_EVENT_MONITOR_READY;
        change_epoch = false;
    }
    if (!fail_copy && alloc_failure != COPY_OUT) {
        memcpy(target, source, length);
        return 0;
    }
    return 1;
}
struct resource { resource_size_t start, size; };
enum probe_failure {
    PROBE_OK, PROBE_METADATA, PROBE_DT, PROBE_MAP,
    PROBE_RESET_HANDLE, PROBE_RESET_ASSERT, PROBE_BWMGR, PROBE_CONFIGURE,
    PROBE_AGIC_NODE, PROBE_AGIC_RESOURCE, PROBE_AGIC_MAP, PROBE_SEND_IRQ,
    PROBE_ROUTE, PROBE_SEND_REQUEST, PROBE_RECV_IRQ, PROBE_IRQ_TYPE,
    PROBE_RECV_REQUEST, PROBE_CRASH_ATTRIBUTE, PROBE_MISC,
};
static enum probe_failure probe_failure;
static unsigned int acquired_irqs, freed_irqs;
static bool device_published, assert_reset_on_probe = true;
static struct ape_linux_dev probe_device;
static uint8_t probe_registers[2][128];
static int ape_fops;
static irqreturn_t ape_unexpected_a9_irq(int, void *);
static irqreturn_t ape_mailbox_rx_irq(int, void *);
#define ARRAY_SIZE(array) ((int)(sizeof(array) / sizeof((array)[0])))
#define IS_ERR_OR_NULL(pointer) (!(pointer))
#define APE_DT_EVP_PROPERTY "nvidia,adsp-evp-base"
#define APE_IRQ_A9_MAILBOX_FULL 7
#define APE_IRQ_HOST_MAILBOX_FULL 1
#define TEGRA_BWMGR_CLIENT_APE_ADSP 0
#define GIC_DIST_ACTIVE_CLEAR 0x380
#define INT_T210_AMISC_MBOX_FULL1 33
#define TEGRA_AGIC_T210_ADSP 1
#define IRQF_NOBALANCING 1
#define IRQ_TYPE_LEVEL_HIGH 4
#define MISC_DYNAMIC_MINOR 255
#define APE_MISC_NAME "ape-linux"
#define mutex_init(lock) ((void)(lock))
#define spin_lock_init(lock) ((void)(lock))
#define init_waitqueue_head(queue) ((void)(queue))
#define atomic64_set(pointer, value) (*(pointer) = (value))
#define platform_set_drvdata(pdev, data) ((pdev)->controller = (data))
#define of_node_put(node) ((void)(node))
#define resource_size(resource) ((resource)->size)

static void *devm_kzalloc(void *dev, size_t size, int flags)
{
    assert(dev && size == sizeof(probe_device) && flags == GFP_KERNEL);
    memset(&probe_device, 0, size);
    return probe_failure == PROBE_METADATA ? NULL : &probe_device;
}
static int of_property_read_u32_array(void *node, const char *name, u32 *values, size_t size)
{
    assert(!node && name && size == 2);
    values[0] = 0x1040;
    values[1] = 64;
    return probe_failure == PROBE_DT ? -EIO : 0;
}
static int ape_map_registers(struct platform_device *pdev, struct ape_linux_dev *ape)
{
    assert(pdev && ape);
    for (unsigned int i = 0; i < 2; i++) {
        ape->reg_base[i] = 0x1000 * (i + 1);
        ape->reg_size[i] = sizeof(probe_registers[i]);
        ape->regs[i] = probe_registers[i];
    }
    return probe_failure == PROBE_MAP ? -EIO : 0;
}
static void *devm_reset_control_get(void *dev, const char *name)
{
    assert(dev && !strcmp(name, "adspall"));
    return probe_failure == PROBE_RESET_HANDLE ? NULL : dev;
}
static void *tegra_bwmgr_register(int client)
{
    (void)client;
    return probe_failure == PROBE_BWMGR ? NULL : &probe_device;
}
static int ape_configure_clocks(struct ape_linux_dev *ape)
{
    assert(ape->reset_asserted && ape->bwmgr);
    return probe_failure == PROBE_CONFIGURE ? -EIO : 0;
}
static struct device_node *of_find_compatible_node(void *prev, void *type, const char *compatible)
{
    assert(!prev && !type && !strcmp(compatible, "nvidia,tegra210-agic"));
    return probe_failure == PROBE_AGIC_NODE ? NULL : (void *)&probe_device;
}
static int of_address_to_resource(void *node, int index, struct resource *resource)
{
    assert(node && index == 0);
    *resource = (struct resource){ .start = 0x3000, .size = 0x1000 };
    return probe_failure == PROBE_AGIC_RESOURCE ? -EIO : 0;
}
static void *devm_ioremap(void *dev, resource_size_t start, resource_size_t size)
{
    assert(dev && start == 0x3000 && size == 0x1000);
    return probe_failure == PROBE_AGIC_MAP ? NULL : dev;
}
static int platform_get_irq(struct platform_device *pdev, int index)
{
    assert(pdev);
    if (index == APE_IRQ_A9_MAILBOX_FULL)
        return probe_failure == PROBE_SEND_IRQ ? -EIO : index;
    assert(index == APE_IRQ_HOST_MAILBOX_FULL);
    return probe_failure == PROBE_RECV_IRQ ? -EIO : index;
}
static int tegra_agic_route_interrupt(int irq, int target)
{
    assert(irq == INT_T210_AMISC_MBOX_FULL1 && target == TEGRA_AGIC_T210_ADSP);
    return probe_failure == PROBE_ROUTE ? -EIO : 0;
}
static int devm_request_irq(void *dev, int irq, irqreturn_t (*handler)(int, void *), int flags,
                            const char *name, void *data)
{
    assert(dev && handler && name && data);
    if (irq == APE_IRQ_A9_MAILBOX_FULL) {
        assert(flags == IRQF_NOBALANCING);
        if (probe_failure == PROBE_SEND_REQUEST)
            return -EIO;
    } else {
        assert(irq == APE_IRQ_HOST_MAILBOX_FULL && !flags);
        if (probe_failure == PROBE_RECV_REQUEST)
            return -EIO;
    }
    acquired_irqs++;
    return 0;
}
static void devm_free_irq(void *dev, int irq, void *data)
{
    assert(dev && data && irq > 0);
    assert(++freed_irqs <= acquired_irqs);
}
static int irq_set_irq_type(int irq, int type)
{
    assert(irq == APE_IRQ_HOST_MAILBOX_FULL && type == IRQ_TYPE_LEVEL_HIGH);
    return probe_failure == PROBE_IRQ_TYPE ? -EIO : 0;
}
static int device_create_file(void *dev, void *attribute)
{
    assert(dev && attribute);
    if (probe_failure == PROBE_CRASH_ATTRIBUTE)
        return -EIO;
    attributes++;
    return 0;
}
static int misc_register(struct miscdevice *misc)
{
    assert(misc && attributes == 1 && acquired_irqs == 2 && mailbox_enabled);
    assert(probe_device.reset_asserted);
    if (probe_failure == PROBE_MISC)
        return -EIO;
    device_published = true;
    return 0;
}

"""
    assertions = r"""
static void check_probe(void)
{
    struct platform_device platform = { 0 };

    for (probe_failure = PROBE_METADATA; probe_failure <= PROBE_MISC; probe_failure++) {
        acquired_irqs = freed_irqs = 0;
        reset_error = probe_failure == PROBE_RESET_ASSERT ? -EIO : 0;
        assert(ape_probe(&platform) < 0);
        assert(!device_published && !attributes && !mailbox_enabled);
        assert(!clocks_owned && !probe_device.bwmgr && acquired_irqs == freed_irqs);
        if (probe_failure > PROBE_RESET_ASSERT)
            assert(probe_device.reset_asserted);
    }
    probe_failure = PROBE_OK;
    for (int i = 0; i < APE_LINUX_CLOCK_COUNT; i++) {
        clock_get_failure = i;
        assert(ape_probe(&platform) < 0 && !clocks_owned);
        clock_get_failure = -1;
        clock_enable_failure = i;
        assert(ape_probe(&platform) < 0 && !clocks_owned);
        clock_enable_failure = -1;
    }
    acquired_irqs = freed_irqs = 0;
    assert(!ape_probe(&platform));
    assert(device_published && attributes == 1 && mailbox_enabled);
    assert(clocks_owned == APE_LINUX_CLOCK_COUNT && probe_device.reset_asserted);
    assert(!ape_remove(&platform));
    assert(!clocks_owned && !attributes && !mailbox_enabled && !probe_device.bwmgr);
}

static void check_mailbox_irq(void)
{
    uint8_t amisc[128] = { 0 };
    struct eventfd_ctx eventfd = { 0 };
    struct ape_linux_dev ape = { .regs = { NULL, amisc },
        .eventfd = &eventfd, .eventfd_mask = APE_LINUX_EVENT_CONSOLE_RX };
    void *mailbox = amisc + APE_AMISC_MAILBOX0;
    int previous_wakeups = wakeups;
    const u32 unknown = 1U << 30;

    writel(APE_LINUX_MBOX_CONSOLE_RX, mailbox);
    assert(ape_mailbox_rx_irq(1, &ape) == IRQ_HANDLED);
    assert(!readl(mailbox) && !ape.pending_events && !ape.last_mailbox);
    assert(!eventfd.signals && wakeups == previous_wakeups);

    writel(APE_LINUX_MBOX_VALID | unknown, mailbox);
    assert(ape_mailbox_rx_irq(1, &ape) == IRQ_HANDLED);
    assert(!readl(mailbox) && ape.pending_events == APE_LINUX_EVENT_MAILBOX_RX);
    assert(ape.last_mailbox == (APE_LINUX_MBOX_VALID | unknown));
    assert(!eventfd.signals && wakeups == previous_wakeups + 1);

    writel(APE_LINUX_MBOX_VALID | APE_LINUX_MBOX_CONSOLE_RX, mailbox);
    assert(ape_mailbox_rx_irq(1, &ape) == IRQ_HANDLED);
    assert(!readl(mailbox) && (ape.pending_events & APE_LINUX_EVENT_CONSOLE_RX));
    assert(eventfd.signals == 1 && wakeups == previous_wakeups + 2);

    assert(ape_unexpected_a9_irq(2, &ape) == IRQ_HANDLED);
    assert(ape.mailbox_route_failed && route_irq_masks == 1);
    assert(eventfd.signals == 2 && wakeups == previous_wakeups + 3);
    assert(ape_unexpected_a9_irq(2, &ape) == IRQ_HANDLED);
    assert(route_irq_masks == 1 && eventfd.signals == 2);
}

static void check_transactions(void)
{
    uint8_t amc[128] = { 0 }, amisc[128] = { 0 };
    struct ape_linux_dev ape = {
        .state = APE_LINUX_STATE_RESET, .reset_asserted = true,
        .dev = &ape, .regs = { amc, amisc },
        .reg_base = { 0x1000, 0x2000 }, .reg_size = { sizeof(amc), sizeof(amisc) },
        .evp_base = 0x1040, .evp_size = 64, .recv_irq = 1, .send_irq = 2,
    };
    struct ape_linux_alloc_ram allocation;
    struct ape_linux_boot boot = { .entry_iova = 0x80000000, .timer_rate_hz = 153600000 };
    struct platform_device platform = { .controller = &ape };

    current_device = &ape;
    for (alloc_failure = METADATA; alloc_failure <= COPY_OUT; alloc_failure++) {
        allocation = (struct ape_linux_alloc_ram){ .size = 1 };
        assert(ape_ioctl_alloc_ram(&ape, (unsigned long)&allocation) < 0);
        assert(ape.state == APE_LINUX_STATE_RESET && !ape.ram_dmabuf);
        assert(!dma_refs && !device_refs && !module_refs && !uninstalled_fds);
    }
    alloc_failure = ALLOC_OK;
    allocation = (struct ape_linux_alloc_ram){ .size = 1 };
    inspect_alloc_reservation = true;
    assert(!ape_ioctl_alloc_ram(&ape, (unsigned long)&allocation));
    assert(!inspect_alloc_reservation);
    assert(ape.state == APE_LINUX_STATE_RAM_ALLOCATED && exported.refs == 2);
    assert(allocation.size == PAGE_SIZE && allocation.dmabuf_fd == 5);
    assert(allocation.iova_base == a9_iova_base && !uninstalled_fds);

    ape.pending_events = APE_LINUX_EVENT_CONSOLE_RX;
    boot.entry_iova++;
    assert(ape_ioctl_boot(&ape, (unsigned long)&boot) == -EINVAL);
    boot.entry_iova--;
    boot.timer_rate_hz++;
    assert(ape_ioctl_boot(&ape, (unsigned long)&boot) == -ESTALE);
    assert(!boot_barriers && ape.pending_events);
    boot.timer_rate_hz--;
    ape.mailbox_route_failed = 1;
    assert(ape_ioctl_boot(&ape, (unsigned long)&boot) == -EIO);
    ape.mailbox_route_failed = 0;
    deassert_error = -EIO;
    assert(ape_ioctl_boot(&ape, (unsigned long)&boot) == -EIO);
    assert(!ape.reset_asserted && ape.state == APE_LINUX_STATE_RAM_ALLOCATED);
    assert(boot_barriers == 1 && !ape.pending_events && ape.event_epoch == 1);
    assert(readl(amc + 0x60) == boot.entry_iova);
    assert(!ape_stop_locked(&ape));
    deassert_error = 0;
    assert(!ape_ioctl_boot(&ape, (unsigned long)&boot));

    stop_attempts = 0;
    reset_error = -EIO;
    assert(!ape_remove(&platform));
    assert(detached == 1 && stop_attempts == 2 && !clock_cleanup);
    assert(ape.ram_dmabuf == &exported && exported.refs == 2);
    reset_error = 0;
    struct clk cpu = { .rate = 20, .set_error = -EIO, .enabled = true };
    struct clk bus = { .rate = 20, .enabled = true }, neon = bus;
    clocks_owned = 3;
    ape.clocks[APE_LINUX_CLOCK_ADSP_CPU_ABUS] =
        (struct ape_clock_desc){ "cpu", &cpu, true, 10 };
    ape.clocks[APE_LINUX_CLOCK_APE] =
        (struct ape_clock_desc){ "bus", &bus, true, 10 };
    ape.clocks[APE_LINUX_CLOCK_ADSP_NEON] =
        (struct ape_clock_desc){ "neon", &neon, true, 10 };
    unsigned int errors_before = error_logs;
    assert(!ape_remove(&platform));
    assert(detached == 2 && stop_attempts == 3 && clock_cleanup == 1 && !clocks_owned);
    assert(cpu.rate == 20 && bus.rate == 10 && neon.rate == 20);
    assert(restored_rates == 2 && error_logs == errors_before + 2);
    assert(!ape.ram_dmabuf && ape.state == APE_LINUX_STATE_OFF);
    assert(exported.refs == 1 && dma_refs && module_refs);
    dma_buf_put(&exported);
    assert(!dma_refs && !device_refs && !module_refs);
}
int main(void)
{
    struct dma_buf buffer = { .refs = 1 };
    struct eventfd_ctx counter = { 0 };
    struct ape_linux_dev ape = {
        .state = APE_LINUX_STATE_RUNNING,
        .ram_dmabuf = &buffer,
        .pending_events = APE_LINUX_EVENT_CONSOLE_RX,
        .eventfd = &counter,
        .eventfd_mask = APE_LINUX_EVENT_CONSOLE_RX,
    };
    struct ape_linux_event event;
    unsigned long arg = (unsigned long)&event;

    reset_error = -EIO;
    assert(ape_drop_ram(&ape) == -EIO);
    assert(ape.ram_dmabuf == &buffer && buffer.refs == 1);
    assert(!ape.reset_asserted && ape.state == APE_LINUX_STATE_RUNNING);
    struct file file = { &ape.miscdev };
    privileged = false;
    assert(ape_open(NULL, &file) == -EPERM);
    assert(!ape.open && ape.ram_dmabuf == &buffer && buffer.refs == 1);
    privileged = true;
    assert(ape_open(NULL, &file) == -EIO);
    assert(!ape.open && ape.ram_dmabuf == &buffer && buffer.refs == 1);
    reset_error = 0;
    assert(ape_open(NULL, &file) == 0);
    assert(ape.open && file.private_data == &ape);
    file.private_data = &ape.miscdev;
    assert(ape_open(NULL, &file) == -EBUSY);
    assert(!ape.ram_dmabuf && buffer.refs == 0);
    assert(ape.reset_asserted && ape.state == APE_LINUX_STATE_RESET);

    copy_device = &ape;
    fail_copy = true;
    assert(ape_ioctl_get_event(&ape, arg) == -EFAULT);
    assert(ape.pending_events == APE_LINUX_EVENT_CONSOLE_RX);
    assert(wakeups == 1 && counter.signals == 1);
    change_epoch = true;
    assert(ape_ioctl_get_event(&ape, arg) == -EFAULT);
    assert(ape.pending_events == APE_LINUX_EVENT_MONITOR_READY);
    assert(wakeups == 1 && counter.signals == 1);
    fail_copy = false;
    ape.pending_events = APE_LINUX_EVENT_CONSOLE_RX;
    change_epoch = true;
    assert(ape_ioctl_get_event(&ape, arg) == 0);
    assert(event.events == APE_LINUX_EVENT_CONSOLE_RX);
    assert(ape.pending_events == APE_LINUX_EVENT_MONITOR_READY);
    ape.mailbox_route_failed = 1;
    assert(ape_ioctl_get_event(&ape, arg) == -EIO);
    assert(ape.pending_events == APE_LINUX_EVENT_MONITOR_READY);
    ape.mailbox_route_failed = 0;
    assert(ape_ioctl_get_event(&ape, arg) == 0);
    assert(event.events == APE_LINUX_EVENT_MONITOR_READY);
    assert(ape.pending_events == 0);

    struct ape_linux_eventfd request = { .eventfd = 8,
        .events = APE_LINUX_EVENT_MONITOR_READY };
    ape.pending_events = request.events;
    assert(ape_ioctl_set_eventfd(&ape, (unsigned long)&request) == -EBADF);
    assert(ape.eventfd == &counter && !counter.releases);
    assert(ape.eventfd_mask == APE_LINUX_EVENT_CONSOLE_RX);
    request.eventfd = 7;
    assert(!ape_ioctl_set_eventfd(&ape, (unsigned long)&request));
    assert(ape.eventfd == &replacement && counter.releases == 1);
    assert(ape.eventfd_mask == request.events && !replacement.signals);
    assert(ape.pending_events == request.events);
    request.eventfd = -1;
    assert(!ape_ioctl_set_eventfd(&ape, (unsigned long)&request));
    assert(!ape.eventfd && !ape.eventfd_mask && replacement.releases == 1);
    assert(!ape_ioctl_get_event(&ape, arg) && event.events == request.events);
    check_mailbox_irq();
    check_transactions();
    check_probe();
    return 0;
}
"""
    with tempfile.TemporaryDirectory(prefix="ape-kmd-lifecycle-") as directory:
        source = Path(directory) / "test.c"
        binary = source.with_suffix("")
        source.write_text(fixtures + constants + "\n" + functions + assertions)
        subprocess.check_call(shlex.split(os.environ.get("CC", "cc")) + [
            "-std=c99", "-Wno-unused-parameter", "-Wall", "-Wextra", "-Werror",
            "-I", str(ROOT / "include/uapi"), str(source), "-o", str(binary),
        ])
        subprocess.check_call([str(binary)])
    print("KMD reset and mailbox retry: passed")


if __name__ == "__main__":
    main()
