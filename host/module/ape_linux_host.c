// SPDX-License-Identifier: GPL-2.0-only
/*
 * Host-side owner for running Linux on the Tegra 210 APE Cortex-A9.
 *
 * This driver intentionally binds to the same platform device as nvadsp.
 * They are mutually exclusive: nvadsp must be unbound before this module is
 * loaded. It owns reset, clocks, DMA-backed guest RAM, boot control, mailbox
 * events, and allowlisted diagnostics. Image loading and service policy remain
 * in host userspace.
 */

#include <linux/capability.h>
#include <linux/atomic.h>
#include <linux/clk.h>
#include <linux/dma-buf.h>
#include <linux/dma-mapping.h>
#include <linux/eventfd.h>
#include <linux/file.h>
#include <linux/fs.h>
#include <linux/io.h>
#include <linux/interrupt.h>
#include <linux/irq.h>
#include <linux/irqchip/arm-gic.h>
#include <linux/irqchip/tegra-agic.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mm.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/of_address.h>
#include <linux/of_device.h>
#include <linux/platform_device.h>
#include <linux/poll.h>
#include <linux/reset.h>
#include <linux/slab.h>
#include <linux/spinlock.h>
#include <linux/uaccess.h>

#include "ape_linux.h"
#include "tegra_bwmgr_compat.h"

#define APE_DRV_NAME "ape-linux-host"
#define APE_MISC_NAME "ape-linux"

#define APE_DT_EVP_PROPERTY "nvidia,adsp-evp-base"
#define APE_EVP_WORDS 16
#define APE_EVP_VECTOR_WORDS 8
#define APE_ARM_LDR_PC_VECTOR 0xe59ff018U
#define APE_AMISC_MAILBOX0 0x058
#define APE_AMISC_MAILBOX1 0x05c
#define APE_MAILBOX_INVALID 0U
#define APE_IRQ_HOST_MAILBOX_FULL 1
#define APE_IRQ_A9_MAILBOX_FULL 7
#define APE_APB2APE_RATE_HZ 19200000UL
#define APE_EMC_THRESHOLD_HZ 204800000UL
#define APE_EMC_FLOOR_HZ 102000000UL

enum ape_resource_index {
	APE_RESOURCE_AMC = 0,
	APE_RESOURCE_AMISC = 1,
	APE_RESOURCE_ABRIDGE = 2,
	APE_RESOURCE_COUNT = 3,
};

struct ape_clock_desc {
	const char *name;
	struct clk *clk;
	unsigned long original_rate_hz;
	bool enabled;
};

struct ape_linux_ram {
	struct device *dev;
	void *cpu_addr;
	dma_addr_t dma_addr;
	size_t size;
};

struct ape_linux_dev {
	struct device *dev;
	struct miscdevice miscdev;
	/* Serializes state changes, register reads, and exclusive open. */
	struct mutex lock;
	bool open;
	struct dma_buf *ram_dmabuf;
	wait_queue_head_t event_wait;
	spinlock_t event_lock;
	struct eventfd_ctx *eventfd;
	u32 eventfd_mask;
	u32 pending_events;
	u32 last_mailbox;
	u64 event_epoch;
	int mailbox_route_failed;
	atomic64_t crash_events;
	int recv_irq;
	bool recv_irq_enabled;
	int send_irq;
	bool send_irq_enabled;
	void __iomem *agic_dist;

	void __iomem *regs[APE_RESOURCE_COUNT];
	resource_size_t reg_base[APE_RESOURCE_COUNT];
	resource_size_t reg_size[APE_RESOURCE_COUNT];

	struct ape_clock_desc clocks[APE_LINUX_CLOCK_COUNT];
	struct tegra_bwmgr_client *bwmgr;
	unsigned long emc_floor_hz;
	struct reset_control *reset;
	bool reset_asserted;

	u32 evp_base;
	u32 evp_size;
	enum ape_linux_state state;
};

static bool assert_reset_on_probe = true;
module_param(assert_reset_on_probe, bool, 0444);
MODULE_PARM_DESC(assert_reset_on_probe,
		 "Assert ADSP reset during probe and keep it asserted (default: true)");

static unsigned int default_ram_mb = 64;
module_param(default_ram_mb, uint, 0444);
MODULE_PARM_DESC(default_ram_mb,
		 "Default A9 RAM allocation size in MiB (default: 64)");

static unsigned int max_ram_mb = 512;
module_param(max_ram_mb, uint, 0444);
MODULE_PARM_DESC(max_ram_mb,
		 "Maximum A9 RAM allocation size in MiB (default: 512)");

static unsigned long a9_iova_base = 0x80000000UL;
module_param(a9_iova_base, ulong, 0444);
MODULE_PARM_DESC(a9_iova_base,
		 "Base IOVA for the A9 RAM window (default: 0x80000000)");

static unsigned long a9_rate_hz;
module_param(a9_rate_hz, ulong, 0444);
MODULE_PARM_DESC(a9_rate_hz,
		 "Exact A9 CPU/bus clock rate in Hz, or 0 for maximum (default: 0)");

static unsigned long ape_rate_hz = 408000000UL;
module_param(ape_rate_hz, ulong, 0444);
MODULE_PARM_DESC(ape_rate_hz,
		 "Exact APE interconnect clock rate in Hz, or 0 to retain it (default: 408000000)");

static bool emc_floor_auto = true;
module_param(emc_floor_auto, bool, 0444);
MODULE_PARM_DESC(emc_floor_auto,
		 "Derive the EMC floor from the A9 rate using NVIDIA's ADSP policy (default: true)");

static unsigned long emc_floor_hz = APE_EMC_FLOOR_HZ;
module_param(emc_floor_hz, ulong, 0444);
MODULE_PARM_DESC(emc_floor_hz,
		 "Explicit EMC floor in Hz when emc_floor_auto is false (default: 102000000)");

static bool diagnostic_markers;
module_param(diagnostic_markers, bool, 0444);
MODULE_PARM_DESC(diagnostic_markers,
		 "Emit persistent probe/remove stage markers (default: false)");

#define ape_diagnostic_stage(ape, stage) do { \
	if (unlikely(diagnostic_markers)) \
		dev_emerg((ape)->dev, "APE diagnostic stage: %s\n", (stage)); \
} while (0)

static struct sg_table *ape_dmabuf_map(struct dma_buf_attachment *attachment,
				       enum dma_data_direction direction)
{
	/* Phase 2 exports RAM to userspace, not to other host devices. */
	return ERR_PTR(-EOPNOTSUPP);
}

static void ape_dmabuf_unmap(struct dma_buf_attachment *attachment,
			     struct sg_table *table,
			     enum dma_data_direction direction)
{
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_dmabuf_release() - Free the backing allocation after its last reference.
 * @param dmabuf Export whose controller, file, and mapping references are gone.
 *
 * Frees coherent DMA memory and drops the device and module references held
 * by the export. Reset and controller detach have already been handled by
 * the control-device lifetime. The callback has no return value.
 */
static void ape_dmabuf_release(struct dma_buf *dmabuf)
{
	struct ape_linux_ram *ram = dmabuf->priv;

	dma_free_coherent(ram->dev, ram->size, ram->cpu_addr, ram->dma_addr);
	put_device(ram->dev);
	kfree(ram);
	module_put(THIS_MODULE);
}

static void *ape_dmabuf_kmap(struct dma_buf *dmabuf, unsigned long page)
{
	struct ape_linux_ram *ram = dmabuf->priv;

	if (page >= ram->size >> PAGE_SHIFT)
		return NULL;
	return ram->cpu_addr + (page << PAGE_SHIFT);
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_dmabuf_mmap() - Map the exported A9 allocation into controller userspace.
 * @param dmabuf Exported A9 RAM object whose reference pins the allocation.
 * @param vma Requested userspace mapping and page offset.
 *
 * @return 0 on success, -EINVAL for a range outside the allocation, or the
 * negative DMA API mapping error.
 */
static int ape_dmabuf_mmap(struct dma_buf *dmabuf, struct vm_area_struct *vma)
{
	struct ape_linux_ram *ram = dmabuf->priv;
	unsigned long requested = vma->vm_end - vma->vm_start;
	unsigned long offset = vma->vm_pgoff << PAGE_SHIFT;

	if (offset > ram->size || requested > ram->size - offset)
		return -EINVAL;

	return dma_mmap_coherent(ram->dev, vma, ram->cpu_addr,
				 ram->dma_addr, ram->size);
}

static void *ape_dmabuf_vmap(struct dma_buf *dmabuf)
{
	struct ape_linux_ram *ram = dmabuf->priv;

	return ram->cpu_addr;
}

static const struct dma_buf_ops ape_dmabuf_ops = {
	.map_dma_buf = ape_dmabuf_map,
	.unmap_dma_buf = ape_dmabuf_unmap,
	.release = ape_dmabuf_release,
	.kmap_atomic = ape_dmabuf_kmap,
	.kmap = ape_dmabuf_kmap,
	.mmap = ape_dmabuf_mmap,
	.vmap = ape_dmabuf_vmap,
};

/**
 * @ingroup ape_kmd_functions
 *
 * ape_stop_locked() - Assert A9 reset and update the device state.
 * @param ape APE device whose mutex is held by the caller.
 *
 * @return 0 when reset is asserted or was already asserted; otherwise a
 * negative errno.  RAM allocation in progress is reported as -EBUSY.
 */
static int ape_stop_locked(struct ape_linux_dev *ape)
{
	int ret;

	if (ape->state == APE_LINUX_STATE_RAM_ALLOCATING)
		return -EBUSY;
	if (ape->reset_asserted)
		return 0;

	ret = reset_control_assert(ape->reset);
	if (ret) {
		dev_err(ape->dev, "failed to assert ADSP reset: %d\n", ret);
		return ret;
	}

	ape->reset_asserted = true;
	ape->state = ape->ram_dmabuf ? APE_LINUX_STATE_RAM_ALLOCATED :
					     APE_LINUX_STATE_RESET;
	return 0;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_drop_ram() - Stop the A9 and release the controller's DMA-buf reference.
 * @param ape APE device owning the optional guest allocation.
 *
 * Exported DMA-buf file descriptors retain their own references after the
 * controller drops ownership.
 *
 * @return 0 on success or the reset-control error returned by
 * ape_stop_locked().
 */
static int ape_drop_ram(struct ape_linux_dev *ape)
{
	struct dma_buf *dmabuf;
	int ret;

	mutex_lock(&ape->lock);
	ret = ape_stop_locked(ape);
	if (ret) {
		mutex_unlock(&ape->lock);
		return ret;
	}
	dmabuf = ape->ram_dmabuf;
	ape->ram_dmabuf = NULL;
	if (ape->state == APE_LINUX_STATE_RAM_ALLOCATED)
		ape->state = APE_LINUX_STATE_RESET;
	mutex_unlock(&ape->lock);

	if (dmabuf)
		dma_buf_put(dmabuf);
	return 0;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_reg_offset_allowed() - Check the passive register-read allowlist.
 * @param block UAPI register-block selector.
 * @param offset Byte offset within the selected block.
 *
 * @return true only for a read-only diagnostic register exposed by the ABI.
 */
static bool ape_reg_offset_allowed(u32 block, u32 offset)
{
	/*
 * Keep diagnostic access limited to passive configuration,
	 * status, error-address, aperture, and timestamp registers.  Mailboxes,
	 * interrupt-clear registers, EVP, and RAM windows are excluded.
	 */
	static const u16 amc_offsets[] = { 0x000, 0x004, 0x008, 0x014, 0x028 };
	static const u16 amisc_offsets[] = { 0x000, 0x010, 0x014, 0x048 };
	const u16 *offsets;
	size_t count;
	size_t i;

	switch (block) {
	case APE_LINUX_REG_AMC:
		offsets = amc_offsets;
		count = ARRAY_SIZE(amc_offsets);
		break;
	case APE_LINUX_REG_AMISC:
		offsets = amisc_offsets;
		count = ARRAY_SIZE(amisc_offsets);
		break;
	default:
		return false;
	}

	for (i = 0; i < count; i++)
		if (offsets[i] == offset)
			return true;

	return false;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_mailbox_rx_irq() - Receive and publish an A9-to-host mailbox hint.
 * @param irq Host mailbox-full interrupt number.
 * @param data APE device registered as the interrupt cookie.
 *
 * The handler acknowledges mailbox 0, merges decoded bits into the pending
 * event mask, signals a matching eventfd, and wakes poll waiters.
 *
 * @return IRQ_HANDLED.
 */
static irqreturn_t ape_mailbox_rx_irq(int irq, void *data)
{
	struct ape_linux_dev *ape = data;
	struct eventfd_ctx *eventfd;
	unsigned long flags;
	u32 mailbox;

	mailbox = readl(ape->regs[APE_RESOURCE_AMISC] + APE_AMISC_MAILBOX0);
	writel(APE_MAILBOX_INVALID,
	       ape->regs[APE_RESOURCE_AMISC] + APE_AMISC_MAILBOX0);
	/* Flush the posted clear before publishing the event to userspace. */
	readl(ape->regs[APE_RESOURCE_AMISC] + APE_AMISC_MAILBOX0);
	if (!(mailbox & APE_LINUX_MBOX_VALID))
		return IRQ_HANDLED;

	spin_lock_irqsave(&ape->event_lock, flags);
	ape->last_mailbox = mailbox;
	ape->pending_events |= APE_LINUX_EVENT_MAILBOX_RX;
	if (mailbox & APE_LINUX_MBOX_CONSOLE_RX)
		ape->pending_events |= APE_LINUX_EVENT_CONSOLE_RX;
	if (mailbox & APE_LINUX_MBOX_MONITOR_READY)
		ape->pending_events |= APE_LINUX_EVENT_MONITOR_READY;
	if (mailbox & APE_LINUX_MBOX_MONITOR_CRASH)
		ape->pending_events |= APE_LINUX_EVENT_MONITOR_CRASH;
	if (mailbox & APE_LINUX_MBOX_LINUX_BOOT)
		ape->pending_events |= APE_LINUX_EVENT_LINUX_BOOT;
	if (mailbox & APE_LINUX_MBOX_CONSOLE_TX_SPACE)
		ape->pending_events |= APE_LINUX_EVENT_CONSOLE_TX_SPACE;
	if (mailbox & APE_LINUX_MBOX_NET_TX)
		ape->pending_events |= APE_LINUX_EVENT_NET_TX;
	if (mailbox & APE_LINUX_MBOX_NET_RX_SPACE)
		ape->pending_events |= APE_LINUX_EVENT_NET_RX_SPACE;
	if (mailbox & APE_LINUX_MBOX_NET_STATE)
		ape->pending_events |= APE_LINUX_EVENT_NET_STATE;
	if (mailbox & APE_LINUX_MBOX_CONTROL)
		ape->pending_events |= APE_LINUX_EVENT_CONTROL;
	if (mailbox & APE_LINUX_MBOX_SERVICES)
		ape->pending_events |= APE_LINUX_EVENT_SERVICES;
	if (mailbox & APE_LINUX_MBOX_CRASH) {
		atomic64_inc(&ape->crash_events);
		ape->pending_events |= APE_LINUX_EVENT_CRASH;
	}
	eventfd = ape->eventfd;
	if (eventfd && (ape->eventfd_mask & ape->pending_events))
		eventfd_signal(eventfd, 1);
	spin_unlock_irqrestore(&ape->event_lock, flags);

	wake_up_interruptible(&ape->event_wait);
	return IRQ_HANDLED;
}

static irqreturn_t ape_unexpected_a9_irq(int irq, void *data)
{
	struct ape_linux_dev *ape = data;
	unsigned long flags;

	dev_err_ratelimited(ape->dev,
			    "A9 mailbox interrupt %d reached the host CPU\n", irq);
	if (!xchg(&ape->mailbox_route_failed, 1)) {
		disable_irq_nosync(irq);
		spin_lock_irqsave(&ape->event_lock, flags);
		if (ape->eventfd)
			eventfd_signal(ape->eventfd, 1);
		spin_unlock_irqrestore(&ape->event_lock, flags);
		wake_up_interruptible(&ape->event_wait);
	}
	return IRQ_HANDLED;
}

static ssize_t crash_events_show(struct device *dev,
				 struct device_attribute *attribute, char *buffer)
{
	struct ape_linux_dev *ape = dev_get_drvdata(dev);

	return scnprintf(buffer, PAGE_SIZE, "%lld\n",
			 (long long)atomic64_read(&ape->crash_events));
}
static DEVICE_ATTR_RO(crash_events);

/**
 * ape_set_a9_mailbox_irq() - Enable or disable the A9-targeted AGIC source.
 * @param ape APE device with a mapped AGIC distributor.
 * @param enable true to enable mailbox-full1, false to disable it.
 */
static void ape_set_a9_mailbox_irq(struct ape_linux_dev *ape, bool enable)
{
	u32 offset = enable ? GIC_DIST_ENABLE_SET : GIC_DIST_ENABLE_CLEAR;
	u32 register_offset = (INT_T210_AMISC_MBOX_FULL1 / 32) * sizeof(u32);
	u32 bit = BIT(INT_T210_AMISC_MBOX_FULL1 % 32);

	writel_relaxed(bit, ape->agic_dist + offset + register_offset);
	/* Complete the distributor write before touching AMISC or reset. */
	readl_relaxed(ape->agic_dist + GIC_DIST_ENABLE_SET + register_offset);
}

/**
 * ape_clear_a9_mailbox_irq() - Clear pending and active A9 mailbox state.
 * @param ape APE device with a mapped AGIC distributor.
 */
static void ape_clear_a9_mailbox_irq(struct ape_linux_dev *ape)
{
	u32 register_offset = (INT_T210_AMISC_MBOX_FULL1 / 32) * sizeof(u32);
	u32 bit = BIT(INT_T210_AMISC_MBOX_FULL1 % 32);

	writel_relaxed(bit, ape->agic_dist + GIC_DIST_PENDING_CLEAR +
		       register_offset);
	writel_relaxed(bit, ape->agic_dist + GIC_DIST_ACTIVE_CLEAR +
		       register_offset);
	readl_relaxed(ape->agic_dist + GIC_DIST_ACTIVE_SET + register_offset);
}

/**
 * ape_clear_eventfd() - Detach and release the registered eventfd context.
 * @param ape APE device whose event registration is cleared.
 */
static void ape_clear_eventfd(struct ape_linux_dev *ape)
{
	struct eventfd_ctx *eventfd;
	unsigned long flags;

	spin_lock_irqsave(&ape->event_lock, flags);
	eventfd = ape->eventfd;
	ape->eventfd = NULL;
	ape->eventfd_mask = 0;
	spin_unlock_irqrestore(&ape->event_lock, flags);

	if (eventfd)
		eventfd_ctx_put(eventfd);
}

/**
 * ape_enable_clocks() - Acquire, enable, and snapshot all required clocks.
 * @param ape APE device receiving the clock handles and inherited rates.
 *
 * @return 0 on success or a negative clock-framework error.  A partial
 * acquisition is unwound before an error is returned.
 */
static int ape_enable_clocks(struct ape_linux_dev *ape)
{
	int i;
	int ret;

	for (i = 0; i < APE_LINUX_CLOCK_COUNT; i++) {
		ape->clocks[i].clk = devm_clk_get(ape->dev,
						       ape->clocks[i].name);
		if (IS_ERR(ape->clocks[i].clk)) {
			ret = PTR_ERR(ape->clocks[i].clk);
			ape->clocks[i].clk = NULL;
			dev_err(ape->dev, "failed to get clock %s: %d\n",
				ape->clocks[i].name, ret);
			goto err_disable;
		}

		ret = clk_prepare_enable(ape->clocks[i].clk);
		if (ret) {
			dev_err(ape->dev, "failed to enable clock %s: %d\n",
				ape->clocks[i].name, ret);
			goto err_disable;
		}
		ape->clocks[i].enabled = true;
		ape->clocks[i].original_rate_hz =
			clk_get_rate(ape->clocks[i].clk);
	}

	return 0;

err_disable:
	while (--i >= 0) {
		if (!ape->clocks[i].enabled)
			continue;
		clk_disable_unprepare(ape->clocks[i].clk);
		ape->clocks[i].enabled = false;
	}
	return ret;
}

/**
 * ape_disable_clocks() - Disable acquired clocks in reverse order.
 * @param ape APE device whose enabled clocks are released.
 */
static void ape_disable_clocks(struct ape_linux_dev *ape)
{
	int i;

	for (i = APE_LINUX_CLOCK_COUNT - 1; i >= 0; i--) {
		if (!ape->clocks[i].enabled)
			continue;
		clk_disable_unprepare(ape->clocks[i].clk);
		ape->clocks[i].enabled = false;
	}
}

static u64 ape_timer_rate_hz(struct ape_linux_dev *ape);

/**
 * @ingroup ape_kmd_functions
 *
 * ape_restore_clock_rates() - Restore rates changed by the driver.
 * @param ape APE device held in reset during restoration.
 *
 * Restoration failures are logged because this cleanup helper cannot report
 * an error to its caller.
 */
static void ape_restore_clock_rates(struct ape_linux_dev *ape)
{
	static const enum ape_linux_clock changed_clocks[] = {
		APE_LINUX_CLOCK_ADSP_CPU_ABUS,
		APE_LINUX_CLOCK_APE,
	};
	static const enum ape_linux_clock dependent_clocks[] = {
		APE_LINUX_CLOCK_ADSP,
		APE_LINUX_CLOCK_ADSP_NEON,
	};
	struct ape_clock_desc *clock;
	unsigned long actual;
	int ret;
	int i;

	if (!ape->reset_asserted) {
		dev_err(ape->dev,
			"cannot restore clock rates while A9 reset is not asserted\n");
		return;
	}
	ape_diagnostic_stage(ape, "clock restore begin");

	for (i = 0; i < ARRAY_SIZE(changed_clocks); i++) {
		clock = &ape->clocks[changed_clocks[i]];
		if (!clock->clk || !clock->enabled || !clock->original_rate_hz ||
		    clk_get_rate(clock->clk) == clock->original_rate_hz)
			continue;

		if (diagnostic_markers)
			dev_emerg(ape->dev,
				  "APE diagnostic stage: restoring %s to %lu Hz\n",
				  clock->name, clock->original_rate_hz);
		ret = clk_set_rate(clock->clk, clock->original_rate_hz);
		if (ret) {
			dev_err(ape->dev,
				"failed to restore %s clock to %lu: %d\n",
				clock->name, clock->original_rate_hz, ret);
			continue;
		}
		actual = clk_get_rate(clock->clk);
		if (actual != clock->original_rate_hz)
			dev_err(ape->dev,
				"restored %s clock readback %lu, expected %lu\n",
				clock->name, actual, clock->original_rate_hz);
	}
	for (i = 0; i < ARRAY_SIZE(dependent_clocks); i++) {
		clock = &ape->clocks[dependent_clocks[i]];
		if (!clock->clk || !clock->enabled || !clock->original_rate_hz)
			continue;

		actual = clk_get_rate(clock->clk);
		if (actual != clock->original_rate_hz)
			dev_err(ape->dev,
				"dependent %s clock readback %lu, expected %lu\n",
				clock->name, actual, clock->original_rate_hz);
	}
	ape_diagnostic_stage(ape, "clock restore complete");
}

/**
 * ape_set_exact_clock_rate() - Program and verify one exact clock rate.
 * @param ape APE device owning the clock.
 * @param index Clock selector in the advertised clock array.
 * @param requested Required rate in hertz.
 *
 * @return 0 when rounding and readback both match the requested rate; otherwise a
 * negative clock-framework error, -EINVAL, or -ERANGE.
 */
static int ape_set_exact_clock_rate(struct ape_linux_dev *ape,
				    enum ape_linux_clock index,
				    unsigned long requested)
{
	struct ape_clock_desc *clock = &ape->clocks[index];
	unsigned long actual;
	long rounded;
	int ret;

	if (!requested)
		return -EINVAL;

	rounded = clk_round_rate(clock->clk, requested);
	if (rounded < 0) {
		dev_err(ape->dev, "cannot round %s clock rate %lu: %ld\n",
			clock->name, requested, rounded);
		return rounded;
	}
	if ((unsigned long)rounded != requested) {
		dev_err(ape->dev,
			"unsupported %s clock rate %lu (nearest %ld)\n",
			clock->name, requested, rounded);
		return -ERANGE;
	}

	ret = clk_set_rate(clock->clk, requested);
	if (ret) {
		dev_err(ape->dev, "failed to set %s clock to %lu: %d\n",
			clock->name, requested, ret);
		return ret;
	}

	actual = clk_get_rate(clock->clk);
	if (actual != requested) {
		dev_err(ape->dev,
			"%s clock readback %lu does not match requested %lu\n",
			clock->name, actual, requested);
		return -ERANGE;
	}

	return 0;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_configure_clocks() - Apply the boot-time A9, APE, timer, and EMC policy.
 * @param ape APE device held in reset while clocks are changed.
 *
 * @return 0 after exact rates and the EMC floor are verified; otherwise a
 * negative errno.  Live reconfiguration while the A9 runs is rejected.
 */
static int ape_configure_clocks(struct ape_linux_dev *ape)
{
	long rounded_rate;
	unsigned long resolved_a9_rate = a9_rate_hz;
	unsigned long resolved_ape_rate = ape_rate_hz;
	unsigned long emc_rate;
	unsigned long adsp_rate;
	unsigned long neon_rate;
	unsigned long apb_rate;
	int ret;

	if (!ape->reset_asserted)
		return -EBUSY;
	ape_diagnostic_stage(ape, "clock policy begin");

	if (!resolved_a9_rate) {
		rounded_rate = clk_round_rate(
			ape->clocks[APE_LINUX_CLOCK_ADSP_CPU_ABUS].clk,
			ULONG_MAX);
		if (rounded_rate <= 0) {
			dev_err(ape->dev, "failed to resolve maximum A9 rate: %ld\n",
				rounded_rate);
			return rounded_rate ? (int)rounded_rate : -ERANGE;
		}
		resolved_a9_rate = rounded_rate;
	}
	if (resolved_ape_rate) {
		ret = ape_set_exact_clock_rate(ape, APE_LINUX_CLOCK_APE,
					       resolved_ape_rate);
		if (ret)
			return ret;
	} else {
		resolved_ape_rate = clk_get_rate(
			ape->clocks[APE_LINUX_CLOCK_APE].clk);
		if (!resolved_ape_rate) {
			dev_err(ape->dev, "inherited APE clock rate is zero\n");
			return -ERANGE;
		}
	}
	ape_diagnostic_stage(ape, "APE clock policy applied");
	ret = ape_set_exact_clock_rate(ape, APE_LINUX_CLOCK_ADSP_CPU_ABUS,
				       resolved_a9_rate);
	if (ret)
		return ret;
	ape_diagnostic_stage(ape, "A9 clock policy applied");

	adsp_rate = clk_get_rate(ape->clocks[APE_LINUX_CLOCK_ADSP].clk);
	neon_rate = clk_get_rate(ape->clocks[APE_LINUX_CLOCK_ADSP_NEON].clk);
	apb_rate = clk_get_rate(ape->clocks[APE_LINUX_CLOCK_APB2APE].clk);
	if (adsp_rate != resolved_a9_rate || neon_rate != resolved_a9_rate ||
	    apb_rate != APE_APB2APE_RATE_HZ) {
		dev_err(ape->dev,
			"clock contract mismatch: A9 %lu, ADSP %lu, NEON %lu, APB %lu\n",
			resolved_a9_rate, adsp_rate, neon_rate, apb_rate);
		return -ERANGE;
	}
	if (!ape_timer_rate_hz(ape)) {
		dev_err(ape->dev, "A9 rate %lu has no integral timer rate\n",
			resolved_a9_rate);
		return -ERANGE;
	}

	if (emc_floor_auto)
		ape->emc_floor_hz = resolved_a9_rate >= APE_EMC_THRESHOLD_HZ ?
					APE_EMC_FLOOR_HZ : 0;
	else
		ape->emc_floor_hz = emc_floor_hz;
	ret = tegra_bwmgr_set_emc(ape->bwmgr, ape->emc_floor_hz,
				  TEGRA_BWMGR_SET_EMC_FLOOR);
	if (ret) {
		dev_err(ape->dev, "failed to request EMC floor %lu: %d\n",
			ape->emc_floor_hz, ret);
		return ret;
	}
	ape_diagnostic_stage(ape, "EMC floor applied");
	emc_rate = tegra_bwmgr_get_emc_rate();
	if (emc_rate < ape->emc_floor_hz) {
		dev_err(ape->dev, "EMC rate %lu is below requested floor %lu\n",
			emc_rate, ape->emc_floor_hz);
		return -ERANGE;
	}

	dev_info(ape->dev,
		 "clock contract: A9 %lu Hz, APE %lu Hz, timer %llu Hz, EMC >= %lu Hz (actual %lu Hz)\n",
		 resolved_a9_rate, resolved_ape_rate, ape_timer_rate_hz(ape),
		 ape->emc_floor_hz, emc_rate);
	ape_diagnostic_stage(ape, "clock policy complete");
	return 0;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_release_bwmgr() - Remove the EMC floor and unregister its client.
 * @param ape APE device owning the optional bandwidth-manager client.
 */
static void ape_release_bwmgr(struct ape_linux_dev *ape)
{
	int ret;

	if (!ape->bwmgr)
		return;
	ape_diagnostic_stage(ape, "EMC floor release begin");
	ret = tegra_bwmgr_set_emc(ape->bwmgr, 0,
				  TEGRA_BWMGR_SET_EMC_FLOOR);
	if (ret)
		dev_err(ape->dev, "failed to release EMC floor: %d\n", ret);
	tegra_bwmgr_unregister(ape->bwmgr);
	ape->bwmgr = NULL;
	ape->emc_floor_hz = 0;
	ape_diagnostic_stage(ape, "EMC floor release complete");
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_timer_rate_hz() - Derive the A9 private-timer input frequency.
 * @param ape APE device whose A9 clock is queried.
 *
 * @return The divided timer rate in hertz, or zero if the A9 clock is zero or
 * cannot be divided exactly by the hardware timer divider.
 */
static u64 ape_timer_rate_hz(struct ape_linux_dev *ape)
{
	u64 cpu_rate;

	cpu_rate = clk_get_rate(
		ape->clocks[APE_LINUX_CLOCK_ADSP_CPU_ABUS].clk);
	if (!cpu_rate || cpu_rate % APE_LINUX_A9_TIMER_DIVIDER)
		return 0;
	return cpu_rate / APE_LINUX_A9_TIMER_DIVIDER;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_open() - Acquire exclusive state-changing access to the APE device.
 * @param inode Device inode supplied by the VFS.
 * @param file File whose private data is replaced with the APE device.
 *
 * @return 0 on success, -EBUSY when another controller owns the device, or a
 * negative error when recovery of an abandoned session fails.
 */
static int ape_open(struct inode *inode, struct file *file)
{
	struct miscdevice *misc = file->private_data;
	struct ape_linux_dev *ape = container_of(misc, struct ape_linux_dev,
						 miscdev);
	bool recover = false;
	int ret = 0;

	mutex_lock(&ape->lock);
	if (ape->open)
		ret = -EBUSY;
	else {
		ape->open = true;
		recover = !ape->reset_asserted || ape->ram_dmabuf;
	}
	mutex_unlock(&ape->lock);

	if (ret)
		return ret;

	/* A failed final release retains memory until reset can be confirmed. */
	if (recover) {
		if (!capable(CAP_SYS_RAWIO)) {
			ret = -EPERM;
			goto release_owner;
		}
		ret = ape_drop_ram(ape);
		if (ret)
			goto release_owner;
	}
	file->private_data = ape;
	ret = nonseekable_open(inode, file);
	if (!ret)
		return 0;

release_owner:
	mutex_lock(&ape->lock);
	ape->open = false;
	mutex_unlock(&ape->lock);
	return ret;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_release() - Tear down all resources owned by the controller file.
 * @param inode Device inode supplied by the VFS.
 * @param file Controller file containing the APE device pointer.
 *
 * The release path detaches event notification, asserts reset, drops the
 * controller's RAM reference on success. After a reset failure it retains
 * RAM and lets the next open retry stop and release before taking ownership.
 *
 * @return 0 after reset-safe cleanup or the reset error. Callers needing
 * confirmation must use STOP or FREE_RAM before close.
 */
static int ape_release(struct inode *inode, struct file *file)
{
	struct ape_linux_dev *ape = file->private_data;
	int ret;

	ape_clear_eventfd(ape);
	ret = ape_drop_ram(ape);
	mutex_lock(&ape->lock);
	ape->open = false;
	mutex_unlock(&ape->lock);
	return ret;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_ioctl_get_info() - Snapshot the advertised ABI and hardware state.
 * @param ape APE device being queried.
 * @param arg Userspace pointer to struct ape_linux_info.
 *
 * @return 0 on success or -EFAULT if the snapshot cannot be copied out.
 */
static long ape_ioctl_get_info(struct ape_linux_dev *ape, unsigned long arg)
{
	struct ape_linux_info info = { 0 };
	int i;

	mutex_lock(&ape->lock);
	info.abi_version = APE_LINUX_ABI_VERSION;
	info.state = ape->state;
	info.features = APE_LINUX_FEATURE_REG_READ |
			APE_LINUX_FEATURE_RAM_DMABUF |
			APE_LINUX_FEATURE_BOOT |
			APE_LINUX_FEATURE_EVENTFD |
			APE_LINUX_FEATURE_CONSOLE |
			APE_LINUX_FEATURE_VECTOR_TABLE |
			APE_LINUX_FEATURE_NET_DOORBELL |
			APE_LINUX_FEATURE_CLOCK_INFO |
			APE_LINUX_FEATURE_CLOCK_CONFIG |
			APE_LINUX_FEATURE_CONTROL_DOORBELL |
			APE_LINUX_FEATURE_SERVICES_DOORBELL |
			APE_LINUX_FEATURE_CRASH_REPORTING;
	info.dma_mask = ape->dev->coherent_dma_mask;
	info.evp_base = ape->evp_base;
	info.evp_size = ape->evp_size;
	for (i = 0; i < APE_RESOURCE_COUNT; i++) {
		info.register_base[i] = ape->reg_base[i];
		info.register_size[i] = ape->reg_size[i];
	}
	for (i = 0; i < APE_LINUX_CLOCK_COUNT; i++)
		info.clock_rate_hz[i] = clk_get_rate(ape->clocks[i].clk);
	info.timer_rate_hz = ape_timer_rate_hz(ape);
	info.emc_rate_hz = tegra_bwmgr_get_emc_rate();
	info.emc_floor_hz = ape->emc_floor_hz;
	mutex_unlock(&ape->lock);

	if (copy_to_user((void __user *)arg, &info, sizeof(info)))
		return -EFAULT;
	return 0;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_ioctl_alloc_ram() - Allocate and export the fixed A9 IOVA window.
 * @param ape APE device in the reset state.
 * @param arg In/out userspace pointer to struct ape_linux_alloc_ram.
 *
 * The transient RAM_ALLOCATING state reserves ownership while coherent DMA
 * allocation and DMA-buf export run without the device mutex.
 *
 * @return 0 with a DMA-buf fd and resolved size/IOVA, or a negative errno.
 */
static long ape_ioctl_alloc_ram(struct ape_linux_dev *ape, unsigned long arg)
{
	struct ape_linux_alloc_ram request;
	struct ape_linux_ram *ram;
	struct dma_buf *dmabuf;
	DEFINE_DMA_BUF_EXPORT_INFO(export_info);
	dma_addr_t dma_addr;
	u64 requested;
	u64 maximum;
	int fd;
	int ret;

	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	if (copy_from_user(&request, (void __user *)arg, sizeof(request)))
		return -EFAULT;
	if (request.flags || request.dmabuf_fd || request.iova_base ||
	    memchr_inv(request.reserved, 0, sizeof(request.reserved)))
		return -EINVAL;

	requested = request.size;
	if (!requested)
		requested = (u64)default_ram_mb << 20;
	maximum = (u64)max_ram_mb << 20;
	requested = PAGE_ALIGN(requested);
	if (!requested || requested > maximum || requested > SIZE_MAX)
		return -EINVAL;
	if (!IS_ALIGNED(a9_iova_base, PAGE_SIZE) ||
	    a9_iova_base > U32_MAX ||
	    requested > (u64)U32_MAX + 1 - a9_iova_base)
		return -ERANGE;

	mutex_lock(&ape->lock);
	if (ape->state != APE_LINUX_STATE_RESET || ape->ram_dmabuf) {
		mutex_unlock(&ape->lock);
		return -EBUSY;
	}
	ape->state = APE_LINUX_STATE_RAM_ALLOCATING;
	mutex_unlock(&ape->lock);

	ram = kzalloc(sizeof(*ram), GFP_KERNEL);
	if (!ram) {
		ret = -ENOMEM;
		goto err_reservation;
	}

	ram->dev = get_device(ape->dev);
	ram->size = requested;
	dma_addr = a9_iova_base;
	ram->cpu_addr = dma_alloc_at_coherent(ram->dev, ram->size,
					      &dma_addr, GFP_KERNEL);
	if (!ram->cpu_addr) {
		ret = -ENOMEM;
		goto err_device;
	}
	ram->dma_addr = dma_addr;
	if (ram->dma_addr != a9_iova_base) {
		dev_err(ape->dev, "requested IOVA %#lx, received %pad\n",
			a9_iova_base, &ram->dma_addr);
		ret = -ERANGE;
		goto err_dma;
	}

	export_info.ops = &ape_dmabuf_ops;
	export_info.size = ram->size;
	export_info.flags = O_RDWR;
	export_info.priv = ram;
	if (!try_module_get(THIS_MODULE)) {
		ret = -ENODEV;
		goto err_dma;
	}
	dmabuf = dma_buf_export(&export_info);
	if (IS_ERR(dmabuf)) {
		ret = PTR_ERR(dmabuf);
		module_put(THIS_MODULE);
		goto err_dma;
	}

	fd = get_unused_fd_flags(O_CLOEXEC);
	if (fd < 0) {
		ret = fd;
		goto err_dmabuf;
	}

	request.size = ram->size;
	request.iova_base = ram->dma_addr;
	request.dmabuf_fd = fd;
	if (copy_to_user((void __user *)arg, &request, sizeof(request))) {
		ret = -EFAULT;
		goto err_fd;
	}

	/* The controller holds a reference in addition to the returned fd. */
	get_dma_buf(dmabuf);
	mutex_lock(&ape->lock);
	ape->ram_dmabuf = dmabuf;
	fd_install(fd, dmabuf->file);
	ape->state = APE_LINUX_STATE_RAM_ALLOCATED;
	mutex_unlock(&ape->lock);

	dev_info(ape->dev, "allocated %llu bytes of A9 RAM at IOVA %#llx\n",
		 (unsigned long long)request.size,
		 (unsigned long long)request.iova_base);
	return 0;

err_fd:
	put_unused_fd(fd);
err_dmabuf:
	dma_buf_put(dmabuf);
	goto err_reservation;
err_dma:
	dma_free_coherent(ram->dev, ram->size, ram->cpu_addr, dma_addr);
err_device:
	put_device(ram->dev);
	kfree(ram);
err_reservation:
	mutex_lock(&ape->lock);
	if (ape->state == APE_LINUX_STATE_RAM_ALLOCATING)
		ape->state = APE_LINUX_STATE_RESET;
	mutex_unlock(&ape->lock);
	return ret;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_ioctl_free_ram() - Stop the A9 and drop the controller RAM reference.
 * @param ape APE device whose allocation is released.
 *
 * @return 0 on success, -EPERM without CAP_SYS_RAWIO, or a reset error.
 */
static long ape_ioctl_free_ram(struct ape_linux_dev *ape)
{
	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;

	return ape_drop_ram(ape);
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_ioctl_boot() - Validate the entry point, program EVP, and release reset.
 * @param ape APE device with a live allocation and asserted reset.
 * @param arg Userspace pointer to struct ape_linux_boot.
 *
 * @return 0 after entering RUNNING, or a negative permission, validation,
 * state, stale-clock, range, or reset-control error.
 */
static long ape_ioctl_boot(struct ape_linux_dev *ape, unsigned long arg)
{
	struct ape_linux_boot request;
	struct ape_linux_ram *ram;
	resource_size_t evp_offset;
	u32 entry;
	unsigned long event_flags;
	int i;
	int ret;

	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	if (copy_from_user(&request, (void __user *)arg, sizeof(request)))
		return -EFAULT;
	if ((request.flags & ~APE_LINUX_BOOT_USE_VECTOR_TABLE) ||
	    memchr_inv(request.reserved, 0, sizeof(request.reserved)))
		return -EINVAL;
	if (request.entry_iova > U32_MAX ||
	    !IS_ALIGNED(request.entry_iova, sizeof(u32)))
		return -EINVAL;

	mutex_lock(&ape->lock);
	if (READ_ONCE(ape->mailbox_route_failed)) {
		ret = -EIO;
		goto out_unlock;
	}
	if (ape->state != APE_LINUX_STATE_RAM_ALLOCATED ||
	    !ape->ram_dmabuf || !ape->reset_asserted) {
		ret = -EBUSY;
		goto out_unlock;
	}
	if (request.timer_rate_hz) {
		u64 timer_rate = ape_timer_rate_hz(ape);

		if (!timer_rate || timer_rate > U32_MAX ||
		    timer_rate != request.timer_rate_hz) {
			dev_err(ape->dev,
				"timer clock changed: image %u Hz, hardware %llu Hz\n",
				request.timer_rate_hz, timer_rate);
			ret = -ESTALE;
			goto out_unlock;
		}
	}

	ram = ape->ram_dmabuf->priv;
	if (request.entry_iova < ram->dma_addr ||
	    request.entry_iova >= ram->dma_addr + ram->size) {
		ret = -ERANGE;
		goto out_unlock;
	}
	if ((request.flags & APE_LINUX_BOOT_USE_VECTOR_TABLE) &&
	    (u64)request.entry_iova +
		    (APE_EVP_VECTOR_WORDS - 1) * sizeof(u32) >=
		    ram->dma_addr + ram->size) {
		ret = -ERANGE;
		goto out_unlock;
	}

	if (ape->evp_base < ape->reg_base[APE_RESOURCE_AMC]) {
		ret = -ERANGE;
		goto out_unlock;
	}
	evp_offset = ape->evp_base - ape->reg_base[APE_RESOURCE_AMC];
	if (ape->evp_size != APE_EVP_WORDS * sizeof(u32) ||
	    evp_offset + ape->evp_size > ape->reg_size[APE_RESOURCE_AMC]) {
		ret = -ERANGE;
		goto out_unlock;
	}

	entry = request.entry_iova;
	/* Drain the previous generation before clearing its mailbox events. */
	disable_irq(ape->recv_irq);
	writel(APE_MAILBOX_INVALID,
	       ape->regs[APE_RESOURCE_AMISC] + APE_AMISC_MAILBOX0);
	writel(APE_MAILBOX_INVALID,
	       ape->regs[APE_RESOURCE_AMISC] + APE_AMISC_MAILBOX1);
	ape_clear_a9_mailbox_irq(ape);
	spin_lock_irqsave(&ape->event_lock, event_flags);
	ape->pending_events = 0;
	ape->last_mailbox = 0;
	ape->event_epoch++;
	spin_unlock_irqrestore(&ape->event_lock, event_flags);
	readl(ape->regs[APE_RESOURCE_AMISC] + APE_AMISC_MAILBOX0);
	enable_irq(ape->recv_irq);

	for (i = 0; i < APE_EVP_VECTOR_WORDS; i++)
		writel(APE_ARM_LDR_PC_VECTOR,
		       ape->regs[APE_RESOURCE_AMC] + evp_offset + i * 4);
	for (i = 0; i < APE_EVP_VECTOR_WORDS; i++) {
		u32 handler = entry;

		if (request.flags & APE_LINUX_BOOT_USE_VECTOR_TABLE)
			handler += i * sizeof(u32);
		writel(handler, ape->regs[APE_RESOURCE_AMC] + evp_offset +
		       (APE_EVP_VECTOR_WORDS + i) * 4);
	}

	/* Drain EVP writes before allowing the A9 to fetch its reset vector. */
	readl(ape->regs[APE_RESOURCE_AMC] + evp_offset +
	      (APE_EVP_WORDS - 1) * 4);
	/* Publish coherent-DMA image writes before the A9 can fetch them. */
	dma_wmb();

	/* A failed deassertion does not provide confirmation of reset. */
	ape->reset_asserted = false;
	ret = reset_control_deassert(ape->reset);
	if (ret) {
		dev_err(ape->dev, "failed to release ADSP reset: %d\n", ret);
		goto out_unlock;
	}

	ape->state = APE_LINUX_STATE_RUNNING;
	dev_info(ape->dev, "started A9 at IOVA %#x\n", entry);

out_unlock:
	mutex_unlock(&ape->lock);
	return ret;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_ioctl_stop() - Assert reset while preserving the guest allocation.
 * @param ape APE device to stop.
 *
 * @return 0 on success, -EPERM without CAP_SYS_RAWIO, or a reset error.
 */
static long ape_ioctl_stop(struct ape_linux_dev *ape)
{
	int ret;

	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;

	mutex_lock(&ape->lock);
	ret = ape_stop_locked(ape);
	mutex_unlock(&ape->lock);
	return ret;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_ioctl_set_eventfd() - Replace or clear asynchronous event notification.
 * @param ape APE device whose event registration is changed.
 * @param arg Userspace pointer to struct ape_linux_eventfd.
 *
 * @return 0 on success or a negative permission, copy, validation, or eventfd
 * lookup error.
 */
static long ape_ioctl_set_eventfd(struct ape_linux_dev *ape,
				  unsigned long arg)
{
	struct ape_linux_eventfd request;
	struct eventfd_ctx *new_ctx = NULL;
	struct eventfd_ctx *old_ctx;
	unsigned long flags;

	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	if (copy_from_user(&request, (void __user *)arg, sizeof(request)))
		return -EFAULT;
	if (request.events & ~APE_LINUX_EVENT_ALL)
		return -EINVAL;
	if (request.eventfd < -1)
		return -EINVAL;
	if (request.eventfd >= 0) {
		if (!request.events)
			return -EINVAL;
		new_ctx = eventfd_ctx_fdget(request.eventfd);
		if (IS_ERR(new_ctx))
			return PTR_ERR(new_ctx);
	}

	spin_lock_irqsave(&ape->event_lock, flags);
	old_ctx = ape->eventfd;
	ape->eventfd = new_ctx;
	ape->eventfd_mask = new_ctx ? request.events : 0;
	spin_unlock_irqrestore(&ape->event_lock, flags);

	if (old_ctx)
		eventfd_ctx_put(old_ctx);
	return 0;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_ioctl_get_event() - Transfer one retry-safe pending-event snapshot.
 * @param ape APE device whose coalesced events are consumed.
 * @param arg Userspace pointer to struct ape_linux_event.
 *
 * A failed copy merges the snapshot back with concurrently arrived events and
 * restores readiness only in the same boot epoch. A successful copy can
 * complete after the epoch advances and still returns its original snapshot.
 *
 * @return 0 on success, -EIO after a mailbox routing fault, or -EFAULT if
 * the snapshot cannot be copied.
 */
static long ape_ioctl_get_event(struct ape_linux_dev *ape, unsigned long arg)
{
	struct ape_linux_event event = { 0 };
	struct eventfd_ctx *eventfd;
	unsigned long flags;
	u64 epoch;

	spin_lock_irqsave(&ape->event_lock, flags);
	if (READ_ONCE(ape->mailbox_route_failed)) {
		spin_unlock_irqrestore(&ape->event_lock, flags);
		return -EIO;
	}
	epoch = ape->event_epoch;
	event.events = ape->pending_events;
	event.mailbox_data = ape->last_mailbox;
	ape->pending_events = 0;
	spin_unlock_irqrestore(&ape->event_lock, flags);

	if (copy_to_user((void __user *)arg, &event, sizeof(event))) {
		/*
		 * GET_EVENT is destructive only after userspace receives the
		 * snapshot.  Merge it back with events which arrived during the
		 * copy, and restore the readiness hints consumed by the caller.
		 */
		spin_lock_irqsave(&ape->event_lock, flags);
		if (epoch != ape->event_epoch) {
			spin_unlock_irqrestore(&ape->event_lock, flags);
			return -EFAULT;
		}
		ape->pending_events |= event.events;
		eventfd = ape->eventfd;
		if (eventfd && (ape->eventfd_mask & event.events))
			eventfd_signal(eventfd, 1);
		spin_unlock_irqrestore(&ape->event_lock, flags);
		wake_up_interruptible(&ape->event_wait);
		return -EFAULT;
	}
	return 0;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_kick() - Publish a validated host-to-A9 mailbox hint.
 * @param ape Running APE device to notify.
 * @param events Nonzero mask of APE_LINUX_MBOX_HOST_EVENTS bits.
 *
 * @return 0 on success; otherwise -EPERM, -EINVAL, -EPIPE, or -EBUSY.
 * @see [APE_LINUX_IOC_KICK_TX](group__shared__abi__host__control__contract.html#ioctl-kick-tx)
 */
static long ape_kick(struct ape_linux_dev *ape, u32 events)
{
	u32 mailbox;
	int ret = 0;

	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	if (!events || events & ~APE_LINUX_MBOX_HOST_EVENTS)
		return -EINVAL;

	mutex_lock(&ape->lock);
	if (READ_ONCE(ape->mailbox_route_failed)) {
		ret = -EIO;
		goto out_unlock;
	}
	if (ape->state != APE_LINUX_STATE_RUNNING) {
		ret = -EPIPE;
		goto out_unlock;
	}

	mailbox = readl(ape->regs[APE_RESOURCE_AMISC] + APE_AMISC_MAILBOX1);
	if (mailbox != APE_MAILBOX_INVALID) {
		ret = -EBUSY;
		goto out_unlock;
	}

	/* Publish userspace's ring writes before ringing the A9 doorbell. */
	wmb();
	writel(APE_LINUX_MBOX_VALID | events,
	       ape->regs[APE_RESOURCE_AMISC] + APE_AMISC_MAILBOX1);

out_unlock:
	mutex_unlock(&ape->lock);
	return ret;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_ioctl_kick() - Decode a generic doorbell request and notify the A9.
 * @param ape Running APE device to notify.
 * @param arg Userspace pointer to struct ape_linux_kick.
 *
 * @return 0 on success or a negative copy, validation, state, or mailbox
 * availability error.
 */
static long ape_ioctl_kick(struct ape_linux_dev *ape, unsigned long arg)
{
	struct ape_linux_kick request;

	if (copy_from_user(&request, (void __user *)arg, sizeof(request)))
		return -EFAULT;
	if (request.reserved)
		return -EINVAL;
	return ape_kick(ape, request.events);
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_ioctl_read_reg() - Read one allowlisted passive diagnostic register.
 * @param ape APE device whose mapped register block is read.
 * @param arg In/out userspace pointer to struct ape_linux_reg_read.
 *
 * @return 0 on success or a negative permission, copy, validation, or range
 * error.
 * @see [APE_LINUX_IOC_READ_REG](group__shared__abi__host__control__contract.html#ioctl-read-reg)
 */
static long ape_ioctl_read_reg(struct ape_linux_dev *ape, unsigned long arg)
{
	struct ape_linux_reg_read request;
	u32 value;

	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	if (copy_from_user(&request, (void __user *)arg, sizeof(request)))
		return -EFAULT;
	if (request.reserved)
		return -EINVAL;
	if (request.block >= APE_RESOURCE_COUNT)
		return -EINVAL;
	if (!ape_reg_offset_allowed(request.block, request.offset))
		return -EPERM;
	if ((resource_size_t)request.offset + sizeof(u32) >
	    ape->reg_size[request.block])
		return -ERANGE;

	mutex_lock(&ape->lock);
	value = readl(ape->regs[request.block] + request.offset);
	mutex_unlock(&ape->lock);

	request.value = value;
	if (copy_to_user((void __user *)arg, &request, sizeof(request)))
		return -EFAULT;
	return 0;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_ioctl() - Dispatch the versioned APE userspace control ABI.
 * @param file Exclusive controller file.
 * @param cmd APE_LINUX_IOC_* command.
 * @param arg Command-specific userspace argument.
 *
 * @return The selected operation's result, or -ENOTTY for an unknown ABI
 * magic or command.
 */
static long ape_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
	struct ape_linux_dev *ape = file->private_data;

	if (_IOC_TYPE(cmd) != APE_LINUX_IOC_MAGIC)
		return -ENOTTY;

	switch (cmd) {
	case APE_LINUX_IOC_GET_INFO:
		return ape_ioctl_get_info(ape, arg);
	case APE_LINUX_IOC_READ_REG:
		return ape_ioctl_read_reg(ape, arg);
	case APE_LINUX_IOC_ALLOC_RAM:
		return ape_ioctl_alloc_ram(ape, arg);
	case APE_LINUX_IOC_FREE_RAM:
		return ape_ioctl_free_ram(ape);
	case APE_LINUX_IOC_BOOT:
		return ape_ioctl_boot(ape, arg);
	case APE_LINUX_IOC_STOP:
		return ape_ioctl_stop(ape);
	case APE_LINUX_IOC_SET_EVENTFD:
		return ape_ioctl_set_eventfd(ape, arg);
	case APE_LINUX_IOC_GET_EVENT:
		return ape_ioctl_get_event(ape, arg);
	case APE_LINUX_IOC_KICK_TX:
		return ape_kick(ape, APE_LINUX_MBOX_CONSOLE_RX);
	case APE_LINUX_IOC_KICK:
		return ape_ioctl_kick(ape, arg);
	default:
		return -ENOTTY;
	}
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_poll() - Report whether coalesced A9 events are pending.
 * @param file Exclusive controller file.
 * @param wait Poll table used to register the event waitqueue.
 *
 * @return POLLERR after a routing fault, POLLIN | POLLRDNORM when events
 * are pending, or zero.
 */
static unsigned int ape_poll(struct file *file, poll_table *wait)
{
	struct ape_linux_dev *ape = file->private_data;
	unsigned long flags;
	unsigned int mask = 0;

	poll_wait(file, &ape->event_wait, wait);
	spin_lock_irqsave(&ape->event_lock, flags);
	if (READ_ONCE(ape->mailbox_route_failed))
		mask = POLLERR;
	else if (ape->pending_events)
		mask = POLLIN | POLLRDNORM;
	spin_unlock_irqrestore(&ape->event_lock, flags);
	return mask;
}

static const struct file_operations ape_fops = {
	.owner = THIS_MODULE,
	.open = ape_open,
	.release = ape_release,
	.unlocked_ioctl = ape_ioctl,
#ifdef CONFIG_COMPAT
	.compat_ioctl = ape_ioctl,
#endif
	.poll = ape_poll,
	.llseek = no_llseek,
};

/**
 * ape_map_registers() - Map and record all DT-provided APE register windows.
 * @param pdev Platform device supplying ordered memory resources.
 * @param ape APE device receiving virtual addresses and physical extents.
 *
 * @return 0 on success or a negative resource/mapping error.
 */
static int ape_map_registers(struct platform_device *pdev,
			     struct ape_linux_dev *ape)
{
	struct resource *resource;
	int i;

	for (i = 0; i < APE_RESOURCE_COUNT; i++) {
		resource = platform_get_resource(pdev, IORESOURCE_MEM, i);
		if (!resource) {
			dev_err(ape->dev, "missing register resource %d\n", i);
			return -ENODEV;
		}

		ape->regs[i] = devm_ioremap_resource(ape->dev, resource);
		if (IS_ERR(ape->regs[i]))
			return PTR_ERR(ape->regs[i]);

		ape->reg_base[i] = resource->start;
		ape->reg_size[i] = resource_size(resource);
	}

	return 0;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_probe() - Acquire the APE platform and publish its control device.
 * @param pdev Platform device matching nvidia,tegra210-adsp.
 *
 * Probe maps hardware, enables and configures clocks, asserts reset, routes
 * mailbox interrupts, and registers /dev/ape-linux. Failures unwind acquired
 * policy. If reset assertion succeeded, later failures leave reset asserted.
 *
 * @return 0 on success or a negative probe error.
 */
static int ape_probe(struct platform_device *pdev)
{
	struct ape_linux_dev *ape;
	struct device_node *agic_node;
	struct resource agic_resource;
	u32 evp[2];
	int ret;

	ape = devm_kzalloc(&pdev->dev, sizeof(*ape), GFP_KERNEL);
	if (!ape)
		return -ENOMEM;

	ape->dev = &pdev->dev;
	ape_diagnostic_stage(ape, "probe begin");
	ape->state = APE_LINUX_STATE_OFF;
	mutex_init(&ape->lock);
	init_waitqueue_head(&ape->event_wait);
	spin_lock_init(&ape->event_lock);
	atomic64_set(&ape->crash_events, 0);
	ape->clocks[APE_LINUX_CLOCK_APE].name = "adsp.ape";
	ape->clocks[APE_LINUX_CLOCK_ADSP].name = "adsp";
	ape->clocks[APE_LINUX_CLOCK_ADSP_CPU_ABUS].name = "adsp_cpu_abus";
	ape->clocks[APE_LINUX_CLOCK_ADSP_NEON].name = "adspneon";
	ape->clocks[APE_LINUX_CLOCK_APB2APE].name = "adsp.apb2ape";

	platform_set_drvdata(pdev, ape);

	ret = of_property_read_u32_array(pdev->dev.of_node,
					 APE_DT_EVP_PROPERTY, evp,
					 ARRAY_SIZE(evp));
	if (ret) {
		dev_err(&pdev->dev, "missing %s: %d\n",
			APE_DT_EVP_PROPERTY, ret);
		return ret;
	}
	ape->evp_base = evp[0];
	ape->evp_size = evp[1];

	ret = ape_map_registers(pdev, ape);
	if (ret)
		return ret;
	if (ape->evp_base < ape->reg_base[APE_RESOURCE_AMC] ||
	    ape->evp_size != APE_EVP_WORDS * sizeof(u32) ||
	    (u64)ape->evp_base - ape->reg_base[APE_RESOURCE_AMC] +
		    ape->evp_size > ape->reg_size[APE_RESOURCE_AMC] ||
	    ape->reg_size[APE_RESOURCE_AMISC] < APE_AMISC_MAILBOX1 + sizeof(u32))
		return -ERANGE;
	ape_diagnostic_stage(ape, "register mapping complete");

	ret = ape_enable_clocks(ape);
	if (ret)
		return ret;
	ape_diagnostic_stage(ape, "clock enable complete");

	ape->reset = devm_reset_control_get(&pdev->dev, "adspall");
	if (IS_ERR(ape->reset)) {
		ret = PTR_ERR(ape->reset);
		ape->reset = NULL;
		dev_err(&pdev->dev, "failed to acquire adspall reset: %d\n",
			ret);
		goto err_clocks;
	}
	if (!assert_reset_on_probe) {
		dev_err(&pdev->dev,
			"assert_reset_on_probe=0 is unsupported; safe ownership requires reset\n");
		ret = -EINVAL;
		goto err_clocks;
	}
	ret = reset_control_assert(ape->reset);
	if (ret) {
		dev_err(&pdev->dev, "failed to assert ADSP reset: %d\n", ret);
		goto err_clocks;
	}
	ape->reset_asserted = true;
	ape->state = APE_LINUX_STATE_RESET;
	ape_diagnostic_stage(ape, "reset assert complete");

	ape->bwmgr = tegra_bwmgr_register(TEGRA_BWMGR_CLIENT_APE_ADSP);
	if (IS_ERR_OR_NULL(ape->bwmgr)) {
		ret = ape->bwmgr ? PTR_ERR(ape->bwmgr) : -ENODEV;
		ape->bwmgr = NULL;
		dev_err(&pdev->dev, "failed to register EMC client: %d\n", ret);
		goto err_clocks;
	}
	ret = ape_configure_clocks(ape);
	if (ret)
		goto err_clocks;

	agic_node = of_find_compatible_node(NULL, NULL,
					    "nvidia,tegra210-agic");
	if (!agic_node) {
		ret = -ENODEV;
		dev_err(&pdev->dev, "cannot find the Tegra 210 AGIC\n");
		goto err_clocks;
	}
	ret = of_address_to_resource(agic_node, 0, &agic_resource);
	of_node_put(agic_node);
	if (ret) {
		dev_err(&pdev->dev, "cannot resolve the AGIC distributor: %d\n",
			ret);
		goto err_clocks;
	}
	if (resource_size(&agic_resource) < GIC_DIST_ACTIVE_CLEAR +
	    (INT_T210_AMISC_MBOX_FULL1 / 32 + 1) * sizeof(u32)) {
		ret = -ERANGE;
		goto err_clocks;
	}
	ape->agic_dist = devm_ioremap(&pdev->dev, agic_resource.start,
				      resource_size(&agic_resource));
	if (!ape->agic_dist) {
		ret = -ENOMEM;
		goto err_clocks;
	}

	ape->send_irq = platform_get_irq(pdev, APE_IRQ_A9_MAILBOX_FULL);
	if (ape->send_irq < 0) {
		ret = ape->send_irq;
		dev_err(&pdev->dev, "failed to get A9 mailbox IRQ: %d\n",
			ret);
		goto err_clocks;
	}
	ret = tegra_agic_route_interrupt(INT_T210_AMISC_MBOX_FULL1,
					 TEGRA_AGIC_T210_ADSP);
	if (ret) {
		dev_err(&pdev->dev,
			"failed to route mailbox-full1 to the A9: %d\n", ret);
		goto err_clocks;
	}

	writel(APE_MAILBOX_INVALID,
	       ape->regs[APE_RESOURCE_AMISC] + APE_AMISC_MAILBOX0);
	writel(APE_MAILBOX_INVALID,
	       ape->regs[APE_RESOURCE_AMISC] + APE_AMISC_MAILBOX1);
	ape_clear_a9_mailbox_irq(ape);

	/*
	 * Requesting the A9-targeted IRQ makes the host AGIC driver unmask it.
	 * IRQF_NOBALANCING prevents generic host affinity setup from changing
	 * the CPU-interface route selected above. The handler is a safety net;
	 * this interrupt must be delivered to the Cortex-A9, not the host CPUs.
	 */
	ret = devm_request_irq(&pdev->dev, ape->send_irq,
			       ape_unexpected_a9_irq, IRQF_NOBALANCING,
			       "ape-linux-mailbox-tx", ape);
	if (ret) {
		dev_err(&pdev->dev, "failed to enable A9 mailbox IRQ: %d\n",
			ret);
		goto err_clocks;
	}
	ape->send_irq_enabled = true;
	/* Generic GIC helpers refuse to unmask an IRQ for a remote CPU. */
	ape_set_a9_mailbox_irq(ape, true);

	ape->recv_irq = platform_get_irq(pdev, APE_IRQ_HOST_MAILBOX_FULL);
	if (ape->recv_irq < 0) {
		ret = ape->recv_irq;
		dev_err(&pdev->dev, "failed to get mailbox receive IRQ: %d\n",
			ret);
		goto err_clocks;
	}
	/* The live DT declares this mailbox-full signal as level-high. */
	ret = irq_set_irq_type(ape->recv_irq, IRQ_TYPE_LEVEL_HIGH);
	if (ret) {
		dev_err(&pdev->dev,
			"failed to configure mailbox receive IRQ: %d\n", ret);
		goto err_clocks;
	}
	ret = devm_request_irq(&pdev->dev, ape->recv_irq, ape_mailbox_rx_irq,
			       0,
			       "ape-linux-mailbox-rx", ape);
	if (ret) {
		dev_err(&pdev->dev, "failed to request mailbox receive IRQ: %d\n",
			ret);
		goto err_clocks;
	}
	ape->recv_irq_enabled = true;
	ape_diagnostic_stage(ape, "mailbox IRQ setup complete");

	ape->miscdev.minor = MISC_DYNAMIC_MINOR;
	ape->miscdev.name = APE_MISC_NAME;
	ape->miscdev.fops = &ape_fops;
	ape->miscdev.parent = &pdev->dev;

	ret = device_create_file(&pdev->dev, &dev_attr_crash_events);
	if (ret)
		goto err_clocks;
	ret = misc_register(&ape->miscdev);
	if (ret) {
		device_remove_file(&pdev->dev, &dev_attr_crash_events);
		goto err_clocks;
	}

	dev_info(&pdev->dev,
		 "bound; A9 held in reset, EVP %#x+%#x, ABI %u\n",
		 ape->evp_base, ape->evp_size, APE_LINUX_ABI_VERSION);
	ape_diagnostic_stage(ape, "probe complete");
	return 0;

err_clocks:
	if (ape->recv_irq_enabled)
		devm_free_irq(&pdev->dev, ape->recv_irq, ape);
	if (ape->send_irq_enabled) {
		ape_set_a9_mailbox_irq(ape, false);
		devm_free_irq(&pdev->dev, ape->send_irq, ape);
		ape->send_irq_enabled = false;
	}
	/* Keep reset asserted if that operation succeeded. */
	ape_release_bwmgr(ape);
	ape_restore_clock_rates(ape);
	ape_disable_clocks(ape);
	return ret;
}

/**
 * @ingroup ape_kmd_functions
 *
 * ape_remove() - Revoke userspace access and release the APE platform.
 * @param pdev Bound APE platform device.
 *
 * Removal disables notifications and attempts to assert reset. On success it
 * drops guest memory and restores inherited clock policy.
 *
 * @return 0; cleanup failures are logged because platform removal cannot be
 * retried through this callback.
 */
static int ape_remove(struct platform_device *pdev)
{
	struct ape_linux_dev *ape = platform_get_drvdata(pdev);
	int ret;

	ape_diagnostic_stage(ape, "remove begin");
	device_remove_file(&pdev->dev, &dev_attr_crash_events);
	misc_deregister(&ape->miscdev);
	ape_diagnostic_stage(ape, "userspace revoke complete");
	if (ape->recv_irq_enabled) {
		disable_irq(ape->recv_irq);
		ape->recv_irq_enabled = false;
	}
	if (ape->send_irq_enabled) {
		ape_set_a9_mailbox_irq(ape, false);
		if (!READ_ONCE(ape->mailbox_route_failed))
			disable_irq(ape->send_irq);
		ape->send_irq_enabled = false;
	}
	ape_diagnostic_stage(ape, "mailbox IRQ disable complete");
	ape_clear_eventfd(ape);
	ret = ape_drop_ram(ape);
	if (ret)
		ret = ape_drop_ram(ape);
	if (ret) {
		dev_err(&pdev->dev,
			"A9 reset not confirmed during removal, retaining RAM and clock policy: %d\n",
			ret);
		return 0;
	}
	ape_diagnostic_stage(ape, "reset and RAM release complete");

	ape->state = APE_LINUX_STATE_OFF;
	ape_release_bwmgr(ape);
	ape_restore_clock_rates(ape);
	ape_diagnostic_stage(ape, "clock disable begin");
	ape_disable_clocks(ape);
	dev_info(&pdev->dev, "removed with A9 in reset\n");
	ape_diagnostic_stage(ape, "remove complete");
	return 0;
}

static const struct of_device_id ape_of_match[] = {
	{ .compatible = "nvidia,tegra210-adsp" },
	{ }
};
MODULE_DEVICE_TABLE(of, ape_of_match);

static struct platform_driver ape_platform_driver = {
	.probe = ape_probe,
	.remove = ape_remove,
	.driver = {
		.name = APE_DRV_NAME,
		.of_match_table = ape_of_match,
		/* Manual unbind would bypass the open file and dma-buf pins. */
		.suppress_bind_attrs = true,
	},
};

module_platform_driver(ape_platform_driver);

MODULE_AUTHOR("Arto Merilainen <arto.merilainen@gmail.com>");
MODULE_DESCRIPTION("Host driver for Linux on the Tegra 210 APE Cortex-A9");
MODULE_LICENSE("GPL v2");
