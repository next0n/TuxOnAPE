#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Compile guest console, Ethernet validation, and mailbox code with fake I/O."""

import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

from check_abi import ROOT, patched_files


def extract(source, name):
    start = re.search(rf"^static [^\n]*\b{name}\([^;{{]*\)\s*\{{", source, re.M)
    return source[start.start():source.index("\n}", start.end()) + 2]


HARNESS = r'''
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>
#include "ape_net.h"
#include "ape_net_cases.h"

typedef uint32_t u32;
typedef uint8_t u8;
typedef int irqreturn_t;
typedef int netdev_tx_t;
struct net_device { struct ape_net *private; };
#define netdev_priv(netdev) ((netdev)->private)
#define NETDEV_TX_OK 0
#define NETDEV_TX_BUSY 1
#define smp_mb() ((void)0)
#define spin_lock_irqsave(lock, flags) ((void)(lock), (flags) = 0)
#define spin_unlock_irqrestore(lock, flags) ((void)(lock), (void)(flags))
#define IRQ_NONE 0
#define IRQ_HANDLED 1
#define __iomem
#define BIT(n) (1U << (n))
#define min(a,b) ((a) < (b) ? (a) : (b))
#define wmb() ((void)0)
#define rmb() ((void)0)
#define mb() ((void)0)

struct ape_doorbell { void *amisc; int clients; };
static u32 *mailbox;
static unsigned mailbox_reads, mailbox_clears, notifications;
static u32 readl(const void *p)
{
    u32 value;
    memcpy(&value, p, sizeof(value));
    if (p == mailbox)
        mailbox_reads++;
    return value;
}
#define readl_relaxed readl
static void writel(u32 value, void *p)
{
    if (p == mailbox) {
        assert(!value);
        mailbox_clears++;
    }
    memcpy(p, &value, sizeof(value));
}
#define writel_relaxed writel
static u8 readb_relaxed(const u8 *p) { return *p; }
static void writeb_relaxed(u8 value, u8 *p) { *p = value; }
static void atomic_notifier_call_chain(int *chain, u32 events, void *unused)
{
    assert(chain && !unused && events == 17);
    assert(mailbox_reads == 2 && mailbox_clears == 1 && *mailbox == 0);
    notifications++;
}

#define likely(value) (value)
#define unlikely(value) (value)
#define NET_IP_ALIGN 2
#define APE_DOORBELL_NET_TX BIT(5)
#define APE_DOORBELL_NET_RX_SPACE BIT(6)
#define APE_DOORBELL_NET_STATE BIT(7)
#define memcpy_fromio memcpy
#define memcpy_toio memcpy
#define container_of(ptr, type, member) ((type *)((char *)(ptr) - offsetof(type, member)))

struct napi_struct { bool completed; };
struct ape_net {
    struct ape_net_shared *shared;
    struct ape_net_desc *rx_desc, *tx_desc;
    u8 *rx_buffers, *tx_buffers;
    u32 generation;
    int tx_lock;
    struct napi_struct napi;
    void *netdev;
};
struct sk_buff { u8 bytes[APE_NET_BUFFER_SIZE + NET_IP_ALIGN], *data; int protocol; unsigned len; };
static struct sk_buff skb;
static bool fail_skb;
static unsigned delivered, drops, kicks;
static struct sk_buff *napi_alloc_skb(struct napi_struct *napi, size_t length)
{
    assert(length <= sizeof(skb.bytes));
    skb.data = skb.bytes;
    return fail_skb ? NULL : &skb;
}
static void skb_reserve(struct sk_buff *buffer, size_t bytes) { buffer->data += bytes; }
static void *skb_put(struct sk_buff *buffer, size_t length) { return buffer->data; }
static int eth_type_trans(struct sk_buff *buffer, void *dev)
{
    assert(buffer->data[0] == 42);
    return 17;
}
static void napi_gro_receive(struct napi_struct *napi, struct sk_buff *buffer)
{
    assert(buffer->protocol == 17);
    delivered++;
}
static bool napi_complete_done(struct napi_struct *napi, int work)
{
    napi->completed = true;
    return true;
}
static void napi_schedule(struct napi_struct *napi) { assert(false); }
static void netif_carrier_off(void *netdev) {}
static void netif_stop_queue(void *netdev) {}
static void ape_net_add_rx_stats(struct ape_net *ape, size_t len, bool failed)
{
    drops += failed;
}
static void netif_wake_queue(struct net_device *dev) { assert(dev); }
static void napi_enable(struct napi_struct *napi) { napi->completed = false; }
static void napi_disable(struct napi_struct *napi) { napi->completed = true; }
static unsigned tx_drops, skb_frees;
static void ape_net_add_tx_stats(struct ape_net *ape, size_t size, bool failed)
{ assert(ape); tx_drops += failed; }
static void dev_kfree_skb_any(struct sk_buff *skb) { assert(skb); skb_frees++; }
static int skb_linearize(struct sk_buff *skb) { assert(skb); return 0; }
static void ape_net_update_link(struct ape_net *ape) { assert(ape); }
static void ape_doorbell_ring(u32 event) { kicks |= event; }
struct resource { unsigned size; };
struct platform_device { int dev; };
struct hvc_struct { int irq_requested; };
static void *ape_console;
static struct hvc_struct *ape_hvc, hvc_test;
static struct ape_doorbell *ape_doorbell_instance, doorbell_test;
static struct resource console_resource = { 4096 };
static void *probe_region;
static int hvc_ape_ops, hvc_ape_notifier;
static bool bad_mapping, refuse_hvc, refuse_doorbell_irq, initialized;
static int notifier_error;
static unsigned hvc_removed, hvc_kicked;
#define GFP_KERNEL 0
#define IORESOURCE_MEM 0
#define IS_ERR(pointer) (!(pointer))
#define PTR_ERR(pointer) (-EIO)
#define READ_ONCE(value) (value)
#define ATOMIC_INIT_NOTIFIER_HEAD(pointer) (*(pointer) = 0)
#define dev_info(...) ((void)0)
#define dev_err_probe(dev, error, ...) ((void)(dev), (error))
#define resource_size(resource) ((resource)->size)
static struct resource *platform_get_resource_byname(struct platform_device *pdev, int type,
                                                     const char *name)
{
    assert(pdev && type == IORESOURCE_MEM && !strcmp(name, "console"));
    return &console_resource;
}
static void *devm_ioremap_resource(void *dev, struct resource *resource)
{
    assert(dev && resource);
    return bad_mapping ? NULL : probe_region;
}
static struct resource *platform_get_resource(struct platform_device *pdev, int type,
                                              int index)
{
    assert(pdev && type == IORESOURCE_MEM && !index);
    return &console_resource;
}
static struct ape_doorbell *devm_kzalloc(void *dev, size_t size, int flags)
{
    assert(dev && size == sizeof(doorbell_test) && flags == GFP_KERNEL);
    return &doorbell_test;
}
static int platform_get_irq(struct platform_device *pdev, int index)
{
    assert(pdev && !index);
    return 33;
}
static int devm_request_irq(void *dev, int irq, irqreturn_t (*handler)(int, void *),
                            int flags, const char *name, void *data)
{
    assert(dev && irq == 33 && handler && flags == 0 && name && data);
    initialized = !refuse_doorbell_irq;
    return initialized ? 0 : -EIO;
}
static struct ape_doorbell *cmpxchg(struct ape_doorbell **slot, void *empty,
                                    struct ape_doorbell *provider)
{
    assert(initialized && !*slot && !empty && provider->amisc == probe_region);
    *slot = provider;
    return NULL;
}
static struct hvc_struct *hvc_alloc(int vtermno, int data, const void *ops, int buffer)
{
    assert(!vtermno && !data && ops && buffer == 256 && ape_console == probe_region);
    return refuse_hvc ? NULL : &hvc_test;
}
static void hvc_remove(struct hvc_struct *hvc)
{
    assert(hvc == &hvc_test && !ape_hvc && ape_console == probe_region);
    hvc_removed++;
}
static int ape_doorbell_register(void *notifier)
{
    assert(notifier && ape_hvc);
    return ape_doorbell_instance ? notifier_error : -517;
}
static bool hvc_poll(struct hvc_struct *hvc)
{
    assert(hvc == &hvc_test && hvc->irq_requested);
    return true;
}
static void hvc_kick(void) { hvc_kicked++; }

'''

CASES = r'''
static void test_network(void)
{
    static u8 slots[APE_NET_QUEUE_SIZE * APE_NET_BUFFER_SIZE];
    static struct ape_net_desc descriptors[APE_NET_QUEUE_SIZE];
    struct ape_net_shared shared = {0};
    struct ape_net net = {
        .shared = &shared, .rx_desc = descriptors, .rx_buffers = slots, .generation = 1,
    };
    const u32 sequence = UINT32_MAX;
    const u32 slot = sequence & (APE_NET_QUEUE_SIZE - 1);

    slots[slot * APE_NET_BUFFER_SIZE] = 42;
    for (unsigned i = 0; i < sizeof(descriptor_cases) / sizeof(descriptor_cases[0]); i++) {
        const bool valid = descriptor_cases[i].valid;
        for (unsigned allocation = 0; allocation < 2; allocation++) {
            fail_skb = allocation;
            delivered = drops = kicks = 0;
            net.napi.completed = false;
            memset(&shared, 0, sizeof(shared));
            shared.generation = 1;
            shared.rx_consumer.value = sequence;
            descriptors[slot] = (struct ape_net_desc) {
                .length = descriptor_cases[i].length,
                .sequence = sequence - descriptor_cases[i].previous_sequence,
                .flags = descriptor_cases[i].flags,
                .reserved = descriptor_cases[i].reserved,
            };
            assert(ape_net_poll(&net.napi, 8) == (valid ? 1 : 0));
            assert(net.napi.completed);
            assert(shared.rx_consumer.value == (valid ? 0 : sequence));
            assert(shared.rx_consumer.packets == (valid ? 1U : 0U));
            assert(shared.rx_consumer.bytes == (valid ? descriptor_cases[i].length : 0));
            assert(delivered == (valid && !fail_skb ? 1U : 0U));
            assert(drops == (!valid || fail_skb ? 1U : 0U));
            assert(shared.rx_consumer.errors == drops);
            if (valid) {
                assert(!shared.guest_status.value && !descriptors[slot].flags);
                assert(kicks == APE_DOORBELL_NET_RX_SPACE);
            } else {
                assert(shared.guest_status.value == APE_NET_STATUS_FAILED);
                assert(kicks == APE_DOORBELL_NET_STATE);
                assert(ape_net_poll(&net.napi, 8) == 0);
                assert(shared.rx_consumer.errors == 1);
            }
        }
    }
}

static void test_network_generation(void)
{
    struct ape_net_shared shared = { .generation = 1 };
    struct ape_net net = { .shared = &shared, .generation = 1 };
    struct net_device dev = { .private = &net };
    struct sk_buff packet = { .len = APE_NET_MIN_FRAME_SIZE };

    net.netdev = &dev;
    assert(!ape_net_open(&dev));
    ape_net_fail(&net);
    assert(!ape_net_stop(&dev));
    assert(shared.guest_status.value == APE_NET_STATUS_FAILED);
    assert(ape_net_open(&dev) == -EIO);
    assert(ape_net_poll(&net.napi, 8) == 0);
    assert(ape_net_start_xmit(&packet, &dev) == NETDEV_TX_OK);
    assert(tx_drops == 1 && skb_frees == 1 && !shared.tx_producer.value);
    shared.generation = 2;
    shared.guest_status.value = 0;
    assert(ape_net_open(&dev) == -EIO);
    net.generation = 2;
    assert(!ape_net_open(&dev));
    assert(shared.guest_status.value == APE_NET_STATUS_GUEST_READY);
}
static void test_probe(void *base)
{
    struct platform_device platform = { 0 };

    probe_region = base;
    console_resource.size = 4;
    assert(hvc_ape_probe(&platform) == -EINVAL);
    assert(ape_doorbell_probe(&platform) == -EINVAL && !ape_doorbell_instance);
    console_resource.size = 4096;
    bad_mapping = true;
    assert(hvc_ape_probe(&platform) == -EIO);
    assert(ape_doorbell_probe(&platform) == -EIO && !ape_doorbell_instance);
    bad_mapping = false;
    refuse_hvc = true;
    assert(hvc_ape_probe(&platform) == -EIO && !ape_console && !ape_hvc);
    refuse_hvc = false;
    assert(hvc_ape_probe(&platform) == -517 && !ape_console && !ape_hvc);
    assert(hvc_removed == 1 && !hvc_kicked);
    assert(!(readl(base + APE_FLAGS) & APE_CONSOLE_FLAG_IRQ_READY));

    refuse_doorbell_irq = true;
    assert(ape_doorbell_probe(&platform) == -EIO && !ape_doorbell_instance);
    refuse_doorbell_irq = false;
    assert(!ape_doorbell_probe(&platform) && ape_doorbell_instance == &doorbell_test);
    assert(ape_doorbell_probe(&platform) == -EBUSY);
    notifier_error = -EIO;
    assert(hvc_ape_probe(&platform) == -EIO && hvc_removed == 2);
    assert(!ape_console && !ape_hvc && !hvc_kicked);
    assert(!(readl(base + APE_FLAGS) & APE_CONSOLE_FLAG_IRQ_READY));
    notifier_error = 0;
    assert(!hvc_ape_probe(&platform) && ape_hvc == &hvc_test && hvc_kicked == 1);
    assert(readl(base + APE_FLAGS) & APE_CONSOLE_FLAG_IRQ_READY);
    assert(hvc_ape_probe(&platform) == -EBUSY);
}

int main(void)
{
    u32 region[1024] = {0};
    void *base = region;
    const u8 input[] = {17, 29};
    u8 output[sizeof(input)] = {0};
    struct ape_doorbell doorbell = {base, 0};

    test_network();
    test_network_generation();
    writel(APE_CONSOLE_MAGIC, base + APE_MAGIC);
    writel(APE_CONSOLE_VERSION, base + APE_VERSION);
    writel(320, base + APE_HEADER_SIZE);
    writel(APE_CONSOLE_TX_OFFSET, base + APE_TX_OFFSET);
    writel(APE_CONSOLE_RX_OFFSET, base + APE_RX_OFFSET);
    writel(APE_CONSOLE_RING_SIZE, base + APE_TX_SIZE);
    writel(APE_CONSOLE_RING_SIZE, base + APE_RX_SIZE);
    assert(!ape_console_valid(base));
    writel(APE_CONSOLE_FLAG_READY, base + APE_FLAGS);
    assert(ape_console_valid(base));
    writel(4096, base + APE_RX_OFFSET);
    assert(!ape_console_valid(base));
    writel(APE_CONSOLE_RX_OFFSET, base + APE_RX_OFFSET);
    writel(0, base + APE_TX_SIZE);
    assert(!ape_console_valid(base));
    writel(APE_CONSOLE_RING_SIZE, base + APE_TX_SIZE);
    writel(UINT32_MAX, base + APE_RX_PRODUCER);
    writel(UINT32_MAX, base + APE_RX_CONSUMER);
    assert(ape_ring_put(base, input, sizeof(input)) == sizeof(input));
    assert(readl(base + APE_RX_PRODUCER) == 1);
    assert(readb_relaxed(base + APE_CONSOLE_RX_OFFSET + APE_CONSOLE_RING_SIZE - 1) == 17);
    assert(readb_relaxed(base + APE_CONSOLE_RX_OFFSET) == 29);
    writel(1 - APE_CONSOLE_RING_SIZE, base + APE_RX_CONSUMER);
    assert(ape_ring_put(base, input, sizeof(input)) == -EAGAIN);
    writel(UINT32_MAX, base + APE_TX_CONSUMER);
    writel(1, base + APE_TX_PRODUCER);
    writeb_relaxed(17, base + APE_CONSOLE_TX_OFFSET + APE_CONSOLE_RING_SIZE - 1);
    writeb_relaxed(29, base + APE_CONSOLE_TX_OFFSET);
    assert(ape_ring_get(base, output, sizeof(output)) == sizeof(output));
    assert(!memcmp(input, output, sizeof(output)));
    assert(readl(base + APE_TX_CONSUMER) == 1);
    writel(2 + APE_CONSOLE_RING_SIZE, base + APE_TX_PRODUCER);
    assert(ape_ring_get(base, output, sizeof(output)) == -EIO);

    test_probe(base);
    mailbox = base + APE_AMISC_MAILBOX1;
    assert(ape_doorbell_interrupt(0, &doorbell) == IRQ_NONE);
    assert(mailbox_reads == 1 && !mailbox_clears && !notifications);
    mailbox_reads = 0;
    *mailbox = 17;
    assert(ape_doorbell_interrupt(0, &doorbell) == IRQ_HANDLED);
    assert(!*mailbox && !notifications);
    mailbox_reads = mailbox_clears = 0;
    *mailbox = APE_DOORBELL_VALID | 17;
    assert(ape_doorbell_interrupt(0, &doorbell) == IRQ_HANDLED);
    assert(notifications == 1);
    puts("Guest console, Ethernet descriptor, and doorbell self-tests: passed");
}
'''


def check_shared_resource_guards():
    endpoints = {
        "drivers/soc/ape/ape-control.c": ("ape_control_probe", "APE_CONTROL_REGION_SIZE"),
        "drivers/soc/ape/ape-services.c": ("ape_services_probe", "APE_SERVICES_REGION_SIZE"),
        "drivers/soc/ape/ape-crash.c": ("ape_crash_probe", "APE_CRASH_REGION_SIZE"),
        "drivers/net/ethernet/ape/ape-net.c": ("ape_net_probe", "APE_NET_REGION_SIZE"),
    }
    sources = patched_files(endpoints)
    snippets = [r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include "ape_control.h"
#include "ape_crash.h"
#include "ape_net.h"
#include "ape_services.h"

struct resource { size_t size; };
struct platform_device { int dev; };
static struct resource window;
static bool missing;
#define IORESOURCE_MEM 0
#define resource_size(resource) ((resource)->size)
#define dev_err_probe(dev, error, ...) ((void)(dev), (error))

static struct resource *platform_get_resource(struct platform_device *pdev, int type,
                                              int index)
{
    assert(pdev && type == IORESOURCE_MEM && index == 0);
    return missing ? NULL : &window;
}
"""]
    for path, (probe, _) in endpoints.items():
        body = extract(sources[path], probe)
        guard = re.search(
            r"resource = platform_get_resource[^\n]*;\n"
            r"\s*if [^\n]+\n\s*return [^\n]+;", body)
        assert guard and body.index("ioremap_resource") > guard.end(), probe
        snippets.append(f"static int {probe}(struct platform_device *pdev) {{\n"
                        f"    struct resource *resource;\n{guard.group()}\n"
                        "    return 0;\n}")
    snippets.append("int main(void) { struct platform_device pdev = {0};")
    for probe, extent in endpoints.values():
        snippets.append(f"missing = true; assert({probe}(&pdev) == -EINVAL);\n"
                        f"missing = false; window.size = {extent} - 1;\n"
                        f"assert({probe}(&pdev) == -EINVAL);\n"
                        f"window.size++; assert({probe}(&pdev) == 0);")
    snippets.append("}")
    with tempfile.TemporaryDirectory() as work:
        source = Path(work) / "resource_guards.c"
        binary = source.with_suffix("")
        source.write_text("\n".join(snippets))
        subprocess.run(shlex.split(os.environ.get("CC", "cc")) + [
            "-std=gnu99", "-Wall", "-Wextra", "-Werror",
            "-I", str(ROOT / "include"), "-o", str(binary), str(source),
        ], check=True)
        subprocess.run([str(binary)], check=True)
    print("Guest shared-resource extent guards: passed")


def main():
    check_shared_resource_guards()
    console, net, doorbell = patched_files((
        "drivers/tty/hvc/hvc_ape.c",
        "drivers/net/ethernet/ape/ape-net.c",
        "drivers/soc/ape/ape-doorbell.c",
    )).values()
    config = (ROOT / "guest/kernel/ape.config").read_text().splitlines()
    for setting in ("CONFIG_MODULES=n", "CONFIG_APE_DOORBELL=y", "CONFIG_HVC_APE=y"):
        if setting not in config:
            raise AssertionError(f"fixed endpoint lifetime requires {setting}")
    for source in (console, doorbell):
        if not re.search(r"\.suppress_bind_attrs\s*=\s*true", source):
            raise AssertionError("fixed endpoint lifetime requires disabled sysfs rebinding")
    snippets = [HARNESS]
    for source, functions in (
        (console, ("ape_console_valid", "ape_ring_put", "ape_ring_get", "hvc_ape_probe")),
        (net, ("ape_net_fail", "ape_net_generation_valid", "ape_net_failed",
               "descriptor_valid", "ape_net_poll", "ape_net_open", "ape_net_stop", "ape_net_start_xmit")),
        (doorbell, ("ape_doorbell_interrupt", "ape_doorbell_probe")),
    ):
        snippets.extend(re.findall(r"^#define APE_[^\n]+", source, re.M))
        snippets.extend(extract(source, name) for name in functions)
    snippets.append(CASES)
    with tempfile.TemporaryDirectory() as work:
        source = Path(work) / "transports.c"
        binary = Path(work) / "transports"
        source.write_text("\n".join(snippets))
        subprocess.run(shlex.split(os.environ.get("CC", "cc")) + [
            "-std=gnu99", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
            "-I", str(ROOT / "include"), "-I", str(ROOT / "host/tools/tests"),
            "-o", str(binary), str(source),
        ], check=True)
        subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    main()
