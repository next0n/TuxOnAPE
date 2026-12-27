<!-- SPDX-License-Identifier: BSD-3-Clause -->

# Networking and Remote Access

The default private link uses ordinary Ethernet and IPv4 at both endpoints:

| Endpoint | Interface and address |
|---|---|
| Cortex-A57 host | `ape0`, `192.168.77.1/30` |
| Cortex-A9 guest | `eth0`, `192.168.77.2/30` |

After starting the guest, test the link or open a shell with:

```sh
ping -c 3 192.168.77.2
ssh root@192.168.77.2
```

The development image permits blank-password root SSH. Treat the private link
as trusted development infrastructure, not a security boundary.

## TAP and NAT policy

By default, the APE Service creates TAP `ape0`, configures the private subnet,
and adds outbound NAT through the host's default IPv4 route. It does not add
inbound port forwarding.

Pass the network options to `ape-linux start`. Use `--no-nat` for a host-only
link, `--no-network` to omit TAP networking,
`--tap NAME` to select another TAP, or `--uplink NAME` to override uplink
discovery. Ubuntu and both NFS modes need the private TAP link. They support
`--no-nat` to keep that link without outbound translation. Cleanup removes only the exact rules installed by that service and
restores IPv4 forwarding if the service changed it. No persistent network or
firewall configuration files are modified.

## SSH host identity

The Buildroot post-build step creates one Dropbear ECDSA host key under
`build/ape-host-keys/` and reuses it across guest resets and clean rootfs
builds. Removing that ignored directory intentionally rotates the identity on
the next build. Set `APE_DROPBEAR_KEY_DIR` to place the persistent key
elsewhere. The host must provide `dropbearkey`, normally from Ubuntu's
`dropbear-bin` package.

Ubuntu uses the OpenSSH host keys stored in its provisioned NFS-root tree.
Normal Ubuntu preparation reuses `build/ubuntu-rootfs/` and keeps its keys.
Cleaning the Ubuntu root with `make clean-ubuntu` and provisioning it again
can generate new keys. Buildroot and Ubuntu use different keys at the same guest IP, so
switching profiles can also trigger a changed-key warning. See
[Troubleshooting](troubleshooting.md#ssh-reports-a-changed-host-key).

The transport design is described in
[Architecture — Ethernet Transport](../architecture/system.md#ethernet-transport).
