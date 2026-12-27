#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
init_script="$project_dir/guest/buildroot/nfsroot-init"
temporary_dir=$(mktemp -d "${TMPDIR:-/tmp}/ape-nfsroot-init.XXXXXX")
trap 'rm -rf -- "$temporary_dir"' EXIT HUP INT TERM

mkdir -p "$temporary_dir/bin" "$temporary_dir/net/eth0" \
	"$temporary_dir/newroot/sbin"
property="$temporary_dir/nfs-root"
log="$temporary_dir/commands"
: > "$log"
printf '/srv/ape-root\000' > "$property"
printf '#!/bin/sh\n' > "$temporary_dir/newroot/sbin/init"
chmod +x "$temporary_dir/newroot/sbin/init"

for command in ip mount mountpoint umount switch_root recovery-init; do
	cat > "$temporary_dir/bin/$command" <<'EOF'
#!/bin/sh
printf '%s %s\n' "${0##*/}" "$*" >> "$APE_NFS_ROOT_TEST_LOG"
if [ "${0##*/}" = mount ]; then
	if [ "${1:-}" = --move ] && [ "${2:-}" = "${APE_TEST_FAIL_MOVE:-}" ]; then
		exit 1
	fi
	exit "${APE_NFS_ROOT_TEST_MOUNT_RESULT:-0}"
fi
if [ "${0##*/}" = switch_root ]; then
	exit "${APE_NFS_ROOT_TEST_SWITCH_RESULT:-0}"
fi
if [ "${0##*/}" = umount ]; then
	exit "${APE_TEST_UMOUNT_RESULT:-0}"
fi
EOF
	chmod +x "$temporary_dir/bin/$command"
done

cat > "$temporary_dir/bin/mkdir" <<'EOF'
#!/bin/sh
if [ "$*" = "-p /proc /sys /dev" ]; then
	printf '%s\n' 'mkdir bootstrap' >> "$APE_NFS_ROOT_TEST_LOG"
	exit "${APE_TEST_BOOTSTRAP_MKDIR_RESULT:-0}"
fi
exec /bin/mkdir "$@"
EOF
chmod +x "$temporary_dir/bin/mkdir"

run_init()
{
	APE_NFS_ROOT_PROPERTY="$1" \
	APE_NFS_ROOT_MOUNTPOINT="$temporary_dir/newroot" \
	APE_NFS_ROOT_NETWORK_PATH="$temporary_dir/net/eth0" \
	APE_NFS_ROOT_RETRY_DELAY=0 \
	APE_NFS_ROOT_RETRY_COUNT=2 \
	APE_NFS_ROOT_RECOVERY_INIT="$temporary_dir/bin/recovery-init" \
	APE_NFS_ROOT_SKIP_PSEUDOFS="${4:-1}" \
	APE_NFS_ROOT_TEST_LOG="$log" \
	APE_TEST_FAIL_MOVE="${5:-}" \
	APE_TEST_BOOTSTRAP_MKDIR_RESULT="${7:-0}" \
	APE_TEST_UMOUNT_RESULT="${6:-0}" \
	APE_NFS_ROOT_TEST_MOUNT_RESULT="${2:-0}" \
	APE_NFS_ROOT_TEST_SWITCH_RESULT="${3:-0}" \
	PATH="$temporary_dir/bin:$PATH" \
		sh "$init_script"
}

run_init "$property"
grep -q '^ip link set dev eth0 up$' "$log"
grep -q '^ip -4 address replace 192.168.77.2/30 dev eth0$' "$log"
mount_options=vers=3,proto=tcp,mountproto=tcp,port=3049,mountport=3050,nolock,noacl
grep -Fqx "mount -t nfs -o $mount_options 192.168.77.1:/srv/ape-root $temporary_dir/newroot" "$log"
grep -q "^switch_root $temporary_dir/newroot /sbin/init$" "$log"

: > "$log"
run_init "$property" 0 0 0 "" 0 1
grep -Fxq 'mkdir bootstrap' "$log"
grep -Fxq 'recovery-init ' "$log"
if grep -Eq '^(mountpoint|mount|ip|switch_root) ' "$log"; then
	echo "NFS-root init self-test: continued after missing bootstrap mountpoints" >&2
	exit 1
fi

: > "$log"
run_init "$temporary_dir/absent"
grep -q '^recovery-init $' "$log"
if grep -q '^ip ' "$log"; then
	echo "NFS-root init self-test: missing property configured networking" >&2
	exit 1
fi

printf 'relative/path\000' > "$property"
: > "$log"
run_init "$property"
grep -q '^recovery-init $' "$log"

printf '/srv/ape-root\000' > "$property"
: > "$log"
run_init "$property" 1
[ "$(grep -c '^mount -t nfs ' "$log")" -eq 2 ]
grep -q '^recovery-init $' "$log"

: > "$log"
if run_init "$property" 0 1; then
	echo "NFS-root init self-test: failed switch_root reported success" >&2
	exit 1
fi
grep -q "^switch_root $temporary_dir/newroot /sbin/init$" "$log"
if grep -q '^recovery-init ' "$log"; then
	echo "NFS-root init self-test: recovery ran after switch_root took over" >&2
	exit 1
fi

: > "$log"
chmod -x "$temporary_dir/newroot/sbin/init"
run_init "$property"
grep -q "^umount $temporary_dir/newroot$" "$log"
grep -q '^recovery-init $' "$log"
if grep -q '^switch_root ' "$log"; then
	echo "NFS-root init self-test: accepted a non-executable target init" >&2
	exit 1
fi
: > "$log"
run_init "$property" 0 0 1 "" 1 2>"$temporary_dir/degraded"
grep -q 'Degraded NFS-root recovery: candidate remains mounted' "$temporary_dir/degraded"
grep -Fxq 'recovery-init ' "$log"

chmod +x "$temporary_dir/newroot/sbin/init"
: > "$log"
run_init "$property" 0 0 0 /sys
rollback_proc=$(grep -nFx "mount --move $temporary_dir/newroot/proc /proc" "$log")
rollback_dev=$(grep -nFx "mount --move $temporary_dir/newroot/dev /dev" "$log")
[ "${rollback_proc%%:*}" -lt "${rollback_dev%%:*}" ]
grep -Fxq "umount $temporary_dir/newroot" "$log"
grep -Fxq 'recovery-init ' "$log"
: > "$log"
run_init "$property" 0 0 0 /proc
grep -Fxq "mount --move $temporary_dir/newroot/dev /dev" "$log"
grep -Fxq "umount $temporary_dir/newroot" "$log"
grep -Fxq 'recovery-init ' "$log"
echo "NFS-root init self-test: passed"
