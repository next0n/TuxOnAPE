#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
init_script="$project_dir/guest/buildroot/rootfs-overlay/etc/init.d/S41ape-nfs"
temporary_dir=$(mktemp -d "${TMPDIR:-/tmp}/ape-nfs-init.XXXXXX")
trap 'rm -rf -- "$temporary_dir"' EXIT HUP INT TERM

mkdir -p "$temporary_dir/bin" "$temporary_dir/mnt"
property="$temporary_dir/nfs-export"
mounts="$temporary_dir/mounts"
log="$temporary_dir/commands"
printf 'rootfs / rootfs rw 0 0\n' > "$mounts"
printf '/srv/ape-share\000' > "$property"

cat > "$temporary_dir/bin/mount" <<'EOF'
#!/bin/sh
printf 'mount %s\n' "$*" >> "$APE_NFS_TEST_LOG"
exit "${APE_NFS_TEST_MOUNT_RESULT:-0}"
EOF
cat > "$temporary_dir/bin/umount" <<'EOF'
#!/bin/sh
printf 'umount %s\n' "$*" >> "$APE_NFS_TEST_LOG"
EOF
chmod +x "$temporary_dir/bin/mount" "$temporary_dir/bin/umount"

run_init()
{
	APE_NFS_PROPERTY=$property \
	APE_NFS_MOUNTPOINT="$temporary_dir/mnt" \
	APE_NFS_MOUNTS=$mounts \
	APE_NFS_RETRY_DELAY=0 \
	APE_NFS_TEST_MOUNT_RESULT="${2:-0}" \
	APE_NFS_TEST_LOG=$log \
	PATH="$temporary_dir/bin:$PATH" \
		sh "$init_script" "$1"
}

run_init start
expected="mount -t nfs -o vers=3,proto=tcp,mountproto=tcp,port=3049,mountport=3050,nolock,noacl 192.168.77.1:/srv/ape-share $temporary_dir/mnt"
if [ "$(sed -n '1p' "$log")" != "$expected" ]; then
	echo "NFS init self-test: unexpected mount command" >&2
	exit 1
fi

printf '192.168.77.1:/srv/ape-share %s nfs rw 0 0\n' \
	"$temporary_dir/mnt" > "$mounts"
run_init start
if [ "$(wc -l < "$log")" -ne 1 ]; then
	echo "NFS init self-test: mounted share was mounted twice" >&2
	exit 1
fi
run_init stop
if [ "$(sed -n '2p' "$log")" != "umount $temporary_dir/mnt" ]; then
	echo "NFS init self-test: unexpected unmount command" >&2
	exit 1
fi

# Unrelated mounts at the same target are neither replaced nor unmounted.
printf 'tmpfs %s tmpfs rw 0 0\n' "$temporary_dir/mnt" > "$mounts"
run_init start 2>/dev/null
run_init stop
[ "$(wc -l < "$log")" -eq 2 ]

rm -f "$property"
printf 'rootfs / rootfs rw 0 0\n' > "$mounts"
run_init start
if [ "$(wc -l < "$log")" -ne 2 ]; then
	echo "NFS init self-test: absent DT property triggered a mount" >&2
	exit 1
fi

: > "$log"
printf '/srv/ape-share\000' > "$property"
printf 'rootfs / rootfs rw 0 0\n' > "$mounts"
run_init start 1 2>"$temporary_dir/stderr"
[ "$(wc -l < "$log")" -eq 10 ]
grep -Fq 'warning: host development share is unavailable' "$temporary_dir/stderr"

: > "$log"
printf '/srv/share with spaces\000' > "$property"
printf '%s %s nfs rw 0 0\n' '192.168.77.1:/srv/share\040with\040spaces' \
	"$temporary_dir/mnt" > "$mounts"
run_init stop
grep -Fxq "umount $temporary_dir/mnt" "$log"

rm "$mounts"
: > "$log"
for action in start stop restart; do
	if run_init "$action" 2>"$temporary_dir/stderr"; then
		echo "NFS init self-test: mount inspection failure was accepted" >&2
		exit 1
	fi
	grep -Fq 'Cannot inspect development NFS mounts' "$temporary_dir/stderr"
done
[ ! -s "$log" ]

echo "NFS init self-test: passed"
