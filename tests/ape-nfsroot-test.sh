#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
launcher="$project_dir/scripts/ape-linux"
source_dir=${APE_NFS_ROOT_DIR:-"$project_dir/build/buildroot/target"}
root_dir=
target=${APE_TEST_TARGET:-192.168.77.2}
runtime_dir=/run/tuxonape
# shellcheck source=tests/verification-start-state.sh
. "$project_dir/tests/verification-start-state.sh"
service_owned=0

cleanup()
{
	status=$?
	trap - EXIT HUP INT TERM
	if [ "$service_owned" -eq 1 ]; then
		if ! "$launcher" stop; then
			echo "Could not confirm A9 stop; keeping test export $root_dir" >&2
			if [ -n "$start_state_backup" ]; then
				echo "Saved restart policy: $start_state_backup" >&2
			fi
			[ "$status" -ne 0 ] || status=1
			exit "$status"
		fi
	fi
	if ! restore_start_state; then
		[ "$status" -ne 0 ] || status=1
		exit "$status"
	fi
	if [ -n "$root_dir" ]; then
		if [ "$(id -u)" -eq 0 ]; then
			rm -rf --one-file-system -- "$root_dir" || { [ "$status" -ne 0 ] || status=1; }
		else
			sudo -n rm -rf --one-file-system -- "$root_dir" || { [ "$status" -ne 0 ] || status=1; }
		fi
	fi
	exit "$status"
}

guest_command()
{
	timeout 15 env SSH_ASKPASS=/bin/true SSH_ASKPASS_REQUIRE=force DISPLAY=:0 \
		setsid -w ssh -o ConnectTimeout=5 -o LogLevel=ERROR \
		-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
		-o PreferredAuthentications=password -o PubkeyAuthentication=no \
		-o NumberOfPasswordPrompts=1 root@"$target" "$@"
}

wait_for_nfs_root()
{
	attempt=1
	while [ "$attempt" -le 150 ]; do
		# The awk expression is intentionally interpreted by the guest shell.
		# shellcheck disable=SC2016
		if guest_command \
		   'awk '\''$2 == "/" && $3 ~ /^nfs/ { found = 1 } END { exit !found }'\'' /proc/mounts' \
		   >/dev/null 2>&1; then
			return 0
		fi
		attempt=$((attempt + 1))
		sleep 0.1
	done
	echo "A9 did not reach the NFS-root userspace" >&2
	return 1
}

[ "$#" -eq 0 ] || { echo "usage: $0" >&2; exit 2; }
[ -x "$source_dir/sbin/init" ] || {
	echo "Buildroot target is unavailable at $source_dir" >&2
	exit 1
}
if "$launcher" _service-running; then
	echo "APE Service is running; stop it before testing" >&2
	exit 1
fi
if grep -q '^nvadsp ' /proc/modules || grep -q '^ape_linux_host ' /proc/modules; then
	echo "an APE platform driver is already loaded; refusing ambiguous ownership" >&2
	exit 1
fi
if [ "$(id -u)" -ne 0 ] && ! sudo -n true; then
	echo "cached noninteractive sudo authorization is required; run sudo -v" >&2
	exit 1
fi
for command in setsid ssh timeout; do
	command -v "$command" >/dev/null 2>&1 || {
		echo "missing host test command: $command" >&2
		exit 1
	}
done

trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

save_start_state
root_dir=$(mktemp -d "${TMPDIR:-/tmp}/ape-recovery-root.XXXXXX")
cp -a --reflink=auto -- "$source_dir/." "$root_dir"
marker="$root_dir/.tuxonape-nfsroot-test.$$"
printf '%s\n' tuxonape-nfs-root > "$marker"
"$project_dir/guest/buildroot/make-nfsroot-initramfs.sh"
sync
service_owned=1
"$launcher" start --no-nat --nfs-root "$root_dir" buildroot
wait_for_nfs_root
guest_command "grep -qx tuxonape-nfs-root /${marker##*/}"
guest_command 'test -r /proc/device-tree/chosen/tuxonape,nfs-root'
grep -q 'Switching to NFS root' "/var/log/tuxonape/ape-console.log"
status_output=$("$launcher" status)
printf '%s\n' "$status_output" | grep -q '^NFS share:   disabled$'
printf '%s\n' "$status_output" | grep -F -q "NFS root:    $root_dir -> /"

"$launcher" stop
service_owned=0
if grep -q '^ape_linux_host ' /proc/modules || [ -d /sys/class/net/ape0 ]; then
	echo "A9 service resources remained after stop" >&2
	exit 1
fi

echo "APE NFS-root handoff hardware test: passed"
