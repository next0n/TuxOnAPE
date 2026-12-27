<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Performance Observations

<a id="performance-and-limitations"></a>

TuxOnAPE favors a small auditable shared-memory transport over peak
in-SoC throughput. The figures below are observations from the tested Jetson
Nano/L4T R32.7.1 system, not interface guarantees or acceptance thresholds.
They should be compared only with runs using equivalent clocks, packet sizes,
directions, and host power state.

## Measured behavior

| Workload | Observed result | Important condition |
|---|---:|---|
| Repeated small host-to-A9 ping | 0.268 ms average | 1,000 packets after enabling direct FIQ-to-SGI delivery |
| Repeated near-MTU host-to-A9 ping | 0.348 ms average | 500 packets after enabling direct FIQ-to-SGI delivery |
| Sparse guest-to-host ping | 1.5–2.8 ms | `schedutil`; host A57 observed at roughly 102–307 MHz |
| Sparse guest-to-host ping | about 0.4 ms | Host A57 observed at roughly 1.2–2.0 GHz |
| TCP host to A9 | 285 Mbit/s | Sustained transfer |
| TCP A9 to host | 167 Mbit/s | Sustained transfer |
| APE Service CPU, host-to-A9 TCP | about 28% of one A57 core | Charged to `apectl` |
| APE Service CPU, A9-to-host TCP | about 32% of one A57 core | Charged to `apectl` |

The earlier FIQ-to-SGI run retained packet counts, direction, size class, and
outcomes, but not its complete clock/governor state or exact command line. The
later DVFS investigation retained ping intervals, governor behavior, sampled
A57 clocks, scheduling and affinity experiments, throughput, and `apectl`
CPU observations; its complete traffic-generator command and sampling window
were not archived. These omissions are why the values remain observations
rather than reproducible acceptance thresholds.

The sparse-ping variation was correlated with host A57 DVFS. Raising the
`apectl` at nice -20 and pinning it did not remove the slow mode, while keeping
the host active or using the performance governor produced sub-millisecond
results. No persistent host governor or affinity override is applied by the
project.

## Current limitations

- The A9 is single-core and uses fixed-lifetime clock policy; live guest DVFS
  is unsupported.
- The Ethernet endpoint is a project-specific shared-slot device rather than
  virtio. Doorbells are coalescible hints and shared state is authoritative.
- TAP forwarding and shared-ring copying consume host A57 time. There is no
  vhost-style in-kernel data path.
- The APE AGIC mailbox interrupt has fixed host routing on the tested BSP;
  attempted host IRQ affinity changes were rejected.
- Buildroot normally uses an initramfs, while Ubuntu uses a direct NFS root.
  Neither NFS root nor the optional development share provides persistent
  block-storage semantics.
- The APE Service is a development process rather than an installed systemd
  service, and startup still requires privilege.
- Crash reporting persists guest oops and panic state, but no heartbeat or
  watchdog policy is enabled.

`virtio_ape` remains deferred until another device class can share its
infrastructure, measurements justify a vhost-style backend, or maintaining the
custom network endpoint becomes more expensive than adopting virtio. Repeatable
traffic coverage is described in
[Verification — Network Stress](../../tests/README.md#network-stress). The
table preserves pre-v0.1 observations whose complete measurement metadata was
not captured; use generated verification reports for release evidence.
