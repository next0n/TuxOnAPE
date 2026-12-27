/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * Minimal declarations from NVIDIA's L4T R32.7.1 EMC bandwidth-manager ABI.
 * The prepared Jetson headers omit emc_bwmgr.h, while the matching kernel
 * exports these GPL-only entry points for out-of-tree modules.
 *
 * Copyright (c) 2015-2018, NVIDIA CORPORATION. All rights reserved.
 */
#ifndef _TEGRA_BWMGR_COMPAT_H
#define _TEGRA_BWMGR_COMPAT_H

struct tegra_bwmgr_client;

enum tegra_bwmgr_client_id {
	TEGRA_BWMGR_CLIENT_APE_ADSP = 33,
};

enum tegra_bwmgr_request_type {
	TEGRA_BWMGR_SET_EMC_FLOOR = 0,
};

struct tegra_bwmgr_client *tegra_bwmgr_register(
		enum tegra_bwmgr_client_id client);
void tegra_bwmgr_unregister(struct tegra_bwmgr_client *handle);
unsigned long tegra_bwmgr_get_emc_rate(void);
int tegra_bwmgr_set_emc(struct tegra_bwmgr_client *handle, unsigned long val,
		enum tegra_bwmgr_request_type request);

#endif /* _TEGRA_BWMGR_COMPAT_H */
