#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/../..")
# shellcheck disable=SC1090
. "$project_dir/guest/ubuntu/version.env"
download_dir=${UBUNTU_BASE_DL:-"$project_dir/build/ubuntu-downloads"}
output_dir=${UBUNTU_ROOTFS_OUT:-"$project_dir/build/ubuntu-rootfs"}
archive="$download_dir/ubuntu-base-$UBUNTU_BASE_VERSION-base-$UBUNTU_BASE_ARCH.tar.gz"
host_ca_bundle=/etc/ssl/certs/ca-certificates.crt
operation=prepare
case $# in
0) ;;
1)
	case "$1" in
	--clean) operation=clean ;;
	--provision-in-mount-namespace) operation=provision ;;
	*) echo "usage: $0 [--clean]" >&2; exit 2 ;;
	esac ;;
*) echo "usage: $0 [--clean]" >&2; exit 2 ;;
esac

if [ "$operation" = clean ]; then
	# Cleanup owns the conventional root only. Leave custom roots and backups
	# for their operator and refuse redirection through a checkout symlink.
	output_dir="$project_dir/build/ubuntu-rootfs"
	# shellcheck source=scripts/lib/build-output.sh
	. "$project_dir/scripts/lib/build-output.sh"
	check_fixed_build_path "$output_dir"
	check_fixed_build_path "$project_dir/build/.ubuntu-rootfs.lock"
fi

# Preserve pathname bytes, then strip realpath's one output delimiter.
output_dir=$(realpath -m -- "$output_dir" && printf '.')
output_dir=${output_dir%.}
output_dir=${output_dir%'
'}
case "$output_dir" in
*'
'*) echo "refusing Ubuntu output path containing a newline" >&2; exit 1 ;;
"$project_dir"/build/ubuntu-rootfs*/*) echo "refusing nested Ubuntu output path: $output_dir" >&2; exit 1 ;;
"$project_dir"/build/ubuntu-rootfs*) ;;
*) echo "refusing unsafe Ubuntu output path: $output_dir" >&2; exit 1 ;;
esac
mkdir -p "$project_dir/build"
exec 9>"$project_dir/build/.ubuntu-rootfs.lock"
flock 9
mount_present()
{
	# mountinfo escapes whitespace and backslashes as octal byte values.
	python3 - "$1" "$2" <<'PYTHON'
import os
import re
import sys

tree = os.path.realpath(os.fsencode(sys.argv[1]))
prefix = tree.rstrip(b"/") + b"/"
try:
    with open("/proc/self/mountinfo", "rb") as stream:
        records = stream.read().splitlines()
    if not records:
        raise ValueError("empty mount table")
    targets = []
    for record in records:
        fields = record.split()
        if len(fields) < 10 or b"-" not in fields[6:]:
            raise ValueError("invalid mount table")
        separator = fields.index(b"-", 6)
        # Bind-mounted namespace handles can have a synthetic root, such as
        # mnt:[4026532979], while the mount point remains an absolute path.
        namespace_root = (len(fields) > separator + 1 and
                          fields[separator + 1] == b"nsfs" and
                          re.fullmatch(rb"[a-z]+:\[[0-9]+\]", fields[3]))
        if (len(fields) != separator + 4 or
                not all(field.isdigit() for field in fields[:2]) or
                not re.fullmatch(rb"[0-9]+:[0-9]+", fields[2]) or
                (not fields[3].startswith(b"/") and not namespace_root) or
                not fields[4].startswith(b"/") or
                re.search(rb"\\(?!040|011|012|134)", fields[4])):
            raise ValueError("invalid mount table fields")
        targets.append(re.sub(rb"\\([0-7]{3})",
                              lambda m: bytes([int(m[1], 8)]), fields[4]))
except (OSError, ValueError) as error:
    print("Cannot inspect Ubuntu provisioning mounts: {}".format(error), file=sys.stderr)
    sys.exit(2)
sys.exit(0 if any(target == tree or
                  (sys.argv[2] == "tree" and target.startswith(prefix))
                  for target in targets) else 3)
PYTHON
}

require_unmounted()
{
	if mount_present "$1" tree; then
		echo "Mounts remain in $1; leaving the tree intact" >&2
	else
		[ "$?" -ne 3 ] || return 0
		echo "Mount state uncertain at $1; leaving the tree intact" >&2
	fi
	return 1
}

if [ "$operation" = clean ]; then
	[ -e "$output_dir" ] || exit 0
	if "$project_dir/scripts/ape-linux" _service-running; then
		echo "Stop the APE Service before cleaning the Ubuntu root" >&2
		exit 1
	elif [ "$?" -ne 1 ]; then
		echo "Could not check the APE Service; leaving the Ubuntu root intact" >&2
		exit 1
	fi
	require_unmounted "$output_dir"
	if [ "$(id -u)" -ne 0 ]; then
		echo "Removing the Ubuntu NFS root requires root access to delete guest-owned files." >&2
		flock -u 9
		exec 9>&-
		exec sudo -- "$0" --clean
	fi
	rm -rf --one-file-system -- "$output_dir"
	exit 0
fi

completed_root()
{
	[ -f "$1/build-info" ] && [ -s "$1/build-info" ] &&
		[ -f "$1/packages.manifest" ] && [ -s "$1/packages.manifest" ]
}

if [ -e "$output_dir" ]; then
	metadata="$output_dir/usr/share/tuxonape"
	if completed_root "$metadata"; then
		echo "Using existing Ubuntu root without changing its contents: $output_dir"
		exit 0
	fi
	# Older provisioning can leave metadata behind a root-only directory.
	# Distinguish an incomplete root from a failed privilege request.
	if [ "$(id -u)" -ne 0 ] && [ ! -x "$metadata" ]; then
		echo "Checking whether the existing Ubuntu root finished provisioning requires root access."
		inspection=0
		sudo -- sh -c '
			test -f "$1/build-info" && test -s "$1/build-info" &&
				test -f "$1/packages.manifest" && test -s "$1/packages.manifest" || exit 3
		' sh "$metadata" || inspection=$?
		case "$inspection" in
		0) echo "Using existing Ubuntu root without changing its contents: $output_dir"; exit 0 ;;
		3) ;;
		*) exit "$inspection" ;;
		esac
	fi
	echo "Ubuntu root provisioning is incomplete; the existing tree will be kept as a backup."
fi

# Record provisioning inputs for provenance. A later build can reuse a
# completed root independently of its guest kernel and current provisioning pins.
inputs_sha256=$(sha256sum "$0" "$project_dir/guest/ubuntu/version.env" |
	awk '{print $1}' | sha256sum | awk '{print $1}')
case "$UBUNTU_APT_SNAPSHOT" in
[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z) ;;
*) echo "invalid Ubuntu APT snapshot: $UBUNTU_APT_SNAPSHOT" >&2; exit 1 ;;
esac

if [ "$(id -u)" -ne 0 ]; then
	UBUNTU_BASE_DL="$download_dir" "$script_dir/fetch.sh"
	echo "Preparing Ubuntu NFS root requires root privileges to preserve the" >&2
	echo "archive's numeric users, groups, modes, and device metadata." >&2
	flock -u 9
	exec 9>&-
	exec sudo -- env "UBUNTU_BASE_DL=$download_dir" \
		"UBUNTU_ROOTFS_OUT=$output_dir" "$0"
fi
if [ "$operation" != provision ]; then
	# Keep chroot bind mounts private even if sudo or the build is killed
	# before the provisioner can run its cleanup trap.
	flock -u 9
	exec 9>&-
	exec unshare --mount --propagation private -- "$0" --provision-in-mount-namespace
fi
if [ ! -f "$archive" ]; then
	UBUNTU_BASE_DL="$download_dir" "$script_dir/fetch.sh"
fi
[ -r "$host_ca_bundle" ] || {
	echo "missing host CA bundle: $host_ca_bundle" >&2
	exit 1
}
stage=
backup=
verified_archive=

detach_staging_mounts()
{
	for mountpoint in dev/pts dev proc sys; do
		if mount_present "$stage/$mountpoint" exact; then
			umount "$stage/$mountpoint" || true
		elif [ "$?" -ne 3 ]; then
			return 1
		fi
	done
	require_unmounted "$stage"
}

cleanup()
{
	status=$?
	# A foreground interrupt can reach both sudo and its child. Finish
	# unmounting even if sudo forwards a second signal during cleanup.
	trap '' HUP INT TERM
	trap - EXIT
	if [ -n "$backup" ]; then
		if [ ! -e "$output_dir" ] && [ -e "$backup/root" ]; then
			mv -T -- "$backup/root" "$output_dir" ||
				echo "Previous Ubuntu root retained at $backup/root" >&2
		fi
		rmdir -- "$backup" 2>/dev/null || true
	fi
	if [ -n "$stage" ]; then
		if detach_staging_mounts; then
			rm -rf --one-file-system -- "$stage" || { [ "$status" -ne 0 ] || status=1; }
		else
			echo "Ubuntu staging cleanup incomplete at $stage; leaving the tree intact" >&2
			[ "$status" -ne 0 ] || status=1
		fi
	fi
	if [ -n "$verified_archive" ]; then
		rm -f -- "$verified_archive" || status=1
	fi
	exit "$status"
}
trap cleanup EXIT
trap 'trap "" HUP INT TERM; exit 129' HUP
trap 'trap "" HUP INT TERM; exit 130' INT
trap 'trap "" HUP INT TERM; exit 143' TERM
stage=$(mktemp -d "$output_dir.tmp.XXXXXX")
verified_archive=$(mktemp)
cp -- "$archive" "$verified_archive"
if ! printf '%s  %s\n' "$UBUNTU_BASE_SHA256" "$verified_archive" | sha256sum -c --status; then
	echo "Ubuntu Base checksum mismatch: $archive" >&2
	exit 1
fi
tar --numeric-owner --xattrs --acls -xzf "$verified_archive" -C "$stage"
rm -f -- "$verified_archive"
verified_archive=
[ "$(stat -c %u "$stage")" -eq 0 ] || {
	echo "Ubuntu root ownership was not preserved; run outside a root-mapping sandbox" >&2
	exit 1
}

# Ubuntu Ports does not advertise the automatic snapshot endpoint in its
# Release metadata. Point the staged root at the signed archive snapshot
# explicitly so armhf package resolution is stable across preparations.
cat > "$stage/etc/apt/sources.list.d/ubuntu.sources" <<EOF
Types: deb
URIs: http://snapshot.ubuntu.com/ubuntu/$UBUNTU_APT_SNAPSHOT
Suites: $UBUNTU_BASE_SERIES $UBUNTU_BASE_SERIES-updates $UBUNTU_BASE_SERIES-backports $UBUNTU_BASE_SERIES-security
Components: main universe restricted multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
EOF
# Ubuntu Base intentionally omits ca-certificates. Bootstrap the host's trust
# bundle for the snapshot service's HTTP-to-HTTPS redirect; the signed
# ca-certificates package installed below subsequently owns the guest bundle.
mkdir -p "$stage/etc/ssl/certs"
cp "$host_ca_bundle" "$stage/etc/ssl/certs/ca-certificates.crt"

if ! chroot "$stage" /usr/bin/true; then
	echo "the host cannot execute armhf binaries; install qemu-user-static" >&2
	exit 1
fi

printf '#!/bin/sh\nexit 101\n' > "$stage/usr/sbin/policy-rc.d"
chmod 0755 "$stage/usr/sbin/policy-rc.d"
cp /etc/resolv.conf "$stage/etc/resolv.conf"
for mountpoint in proc sys dev dev/pts; do
	if [ "$mountpoint" = dev/pts ]; then
		[ -d "$stage/$mountpoint" ]
	else
		mkdir -p "$stage/$mountpoint"
	fi
	mount --bind "/$mountpoint" "$stage/$mountpoint"
done

chroot "$stage" /usr/bin/env DEBIAN_FRONTEND=noninteractive \
	apt-get update
chroot "$stage" /usr/bin/env DEBIAN_FRONTEND=noninteractive \
	apt-get install -y --no-install-recommends \
	systemd-sysv systemd-resolved udev openssh-server iproute2 ca-certificates
chroot "$stage" apt-get clean
rm -f "$stage/usr/sbin/policy-rc.d"

printf 'tuxonape-a9\n' > "$stage/etc/hostname"
printf '127.0.0.1 localhost\n127.0.1.1 tuxonape-a9\n' > "$stage/etc/hosts"
printf 'hvc0\n' >> "$stage/etc/securetty"
printf '[Match]\nName=eth0\n\n[Network]\nAddress=192.168.77.2/30\nGateway=192.168.77.1\nDNS=1.1.1.1 8.8.8.8\n' \
	> "$stage/etc/systemd/network/10-ape.network"
mkdir -p "$stage/etc/systemd/system/multi-user.target.wants" \
	"$stage/etc/systemd/system/getty.target.wants" \
	"$stage/etc/ssh/sshd_config.d"
ln -sf /usr/lib/systemd/system/systemd-networkd.service \
	"$stage/etc/systemd/system/multi-user.target.wants/systemd-networkd.service"
ln -sf /usr/lib/systemd/system/systemd-resolved.service \
	"$stage/etc/systemd/system/multi-user.target.wants/systemd-resolved.service"
ln -sf /usr/lib/systemd/system/ssh.service \
	"$stage/etc/systemd/system/multi-user.target.wants/ssh.service"
cat > "$stage/etc/systemd/system/tuxonape-getty.service" <<'EOF'
[Unit]
Description=TuxOnAPE hvc0 console login
After=systemd-user-sessions.service getty-pre.target
Before=getty.target

[Service]
ExecStart=-/sbin/agetty -o '-p -- \\u' --keep-baud 115200,57600,38400,9600 hvc0 $TERM
Type=idle
Restart=always
UtmpIdentifier=hvc0

[Install]
WantedBy=getty.target
EOF
ln -sf ../tuxonape-getty.service \
	"$stage/etc/systemd/system/getty.target.wants/tuxonape-getty.service"
# console=hvc0 makes systemd-getty-generator request the stock template. Mask
# that instance because its TTYPath creates an implicit udev device dependency.
ln -sf /dev/null "$stage/etc/systemd/system/serial-getty@hvc0.service"
ln -sf /usr/lib/systemd/system/multi-user.target \
	"$stage/etc/systemd/system/default.target"
# Block-device maintenance is inapplicable to the NFS-root development image.
ln -sf /dev/null "$stage/etc/systemd/system/e2scrub_reap.service"
rm -f "$stage/etc/systemd/system/timers.target.wants/e2scrub_all.timer" \
	"$stage/etc/systemd/system/timers.target.wants/fstrim.timer"
cat > "$stage/etc/ssh/sshd_config.d/10-tuxonape.conf" <<'EOF'
PermitRootLogin yes
PermitEmptyPasswords yes
PasswordAuthentication yes
EOF
chroot "$stage" passwd -d root
: > "$stage/etc/machine-id"
ln -sf /run/systemd/resolve/stub-resolv.conf "$stage/etc/resolv.conf"

mkdir -p "$stage/usr/share/tuxonape"
write_package_manifest()
{
	manifest="$stage/usr/share/tuxonape/packages.manifest"
	package_list="$manifest.unsorted"
	# The dpkg-query format is interpreted inside the chroot.
	# shellcheck disable=SC2016
	if ! chroot "$stage" dpkg-query -W '-f=${binary:Package}\t${Version}\n' > "$package_list" ||
	   [ ! -s "$package_list" ]; then
		rm -f -- "$package_list"
		echo "Cannot collect the Ubuntu package manifest" >&2
		return 1
	fi
	LC_ALL=C sort "$package_list" > "$manifest" && rm -f -- "$package_list"
}
write_package_manifest || exit 1
{
	printf 'ubuntu_base_version=%s\n' "$UBUNTU_BASE_VERSION"
	printf 'ubuntu_base_arch=%s\n' "$UBUNTU_BASE_ARCH"
	printf 'ubuntu_base_sha256=%s\n' "$UBUNTU_BASE_SHA256"
	printf 'ubuntu_apt_snapshot=%s\n' "$UBUNTU_APT_SNAPSHOT"
	printf 'provision_inputs_sha256=%s\n' "$inputs_sha256"
} > "$stage/usr/share/tuxonape/build-info"

# The development root is exported with no_root_squash.  Check the ownership
# contract before publishing it: PID 1 and account policy must remain root-owned.
for path in / /sbin/init /etc/passwd /etc/shadow; do
	[ "$(stat -c %u "$stage$path")" -eq 0 ] || {
		echo "Ubuntu root ownership check failed: $path" >&2
		exit 1
	}
done

# mktemp creates the staging root with mode 0700. Publish the standard
# searchable root and readable provisioning metadata explicitly.
chmod 0755 "$stage" "$stage/usr/share/tuxonape"
chmod 0644 "$stage/usr/share/tuxonape/build-info" "$stage/usr/share/tuxonape/packages.manifest"
detach_staging_mounts
if [ -e "$output_dir" ]; then
	require_unmounted "$output_dir"
	backup=$(mktemp -d "$output_dir.previous.XXXXXX")
	mv -T -- "$output_dir" "$backup/root"
fi
mv -T -- "$stage" "$output_dir"
stage=
if [ -n "$backup" ]; then
	echo "Ubuntu root published; previous tree retained at $backup" >&2
fi
trap - EXIT HUP INT TERM
echo "Ubuntu NFS root: $output_dir"
