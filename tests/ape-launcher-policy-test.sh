#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
launcher=$project_dir/scripts/ape-linux
tmpdir=$(mktemp -d "${TMPDIR:-/tmp}/ape-launcher-policy.XXXXXX")
fake_bin=$tmpdir/bin
sudo_record=$tmpdir/sudo.record
output=$tmpdir/output

cleanup()
{
	rm -rf "$tmpdir"
}

trap cleanup EXIT HUP INT TERM

fail()
{
	echo "ape-launcher-policy: $*" >&2
	exit 1
}

expect_privileged()
{
	operation=$1
	reason=$2
	shift 2
	rm -f "$sudo_record"
	set +e
	APE_FAKE_SUDO_RECORD=$sudo_record PATH="$fake_bin:$PATH" \
		"$launcher" "$operation" "$@" >"$output" 2>&1
	status=$?
	set -e
	[ "$status" -eq 99 ] || fail "$operation did not stop at the sudo boundary"
	grep -F -q "$reason" "$output" ||
		fail "$operation did not explain its privilege requirement"
	grep -F -q -- "-- $launcher _$operation" "$sudo_record" ||
		fail "$operation did not preserve the internal privilege gateway"
}

mkdir "$fake_bin"
cat >"$fake_bin/id" <<'EOF'
#!/bin/sh
if [ "$#" -eq 1 ] && [ "$1" = -u ]; then
	echo 1000
	exit 0
fi
exec /usr/bin/id "$@"
EOF
cat >"$fake_bin/sudo" <<'EOF'
#!/bin/sh
printf '%s\n' "$*" >"$APE_FAKE_SUDO_RECORD"
exit 99
EOF
chmod 0755 "$fake_bin/id" "$fake_bin/sudo"

expect_privileged start "Starting the APE Service requires root privileges" \
	--no-network diagnostic
grep -F -q -- "_start --no-network diagnostic" "$sudo_record" ||
	fail "start options were not passed through the privilege gateway"
expect_privileged reboot "Rebooting the A9 requires root privileges"
expect_privileged restart "Restarting the APE Service requires root privileges"
expect_privileged stop "Stopping the APE Service requires root privileges"

echo "Checking observation commands remain outside the sudo boundary"
rm -f "$sudo_record"
# Evaluate the real status implementation with a private runtime directory.
sed '/^cd "$project_dir"$/,$d' "$launcher" |
	sed "s|^runtime_dir=/run/tuxonape$|runtime_dir='$tmpdir/runtime'|; s|^project_dir=.*|project_dir='$project_dir'|" 		>"$tmpdir/status.sh"
printf '\nshow_status\n' >>"$tmpdir/status.sh"
APE_FAKE_SUDO_RECORD=$sudo_record PATH="$fake_bin:$PATH" 	sh "$tmpdir/status.sh" >"$output"
[ ! -e "$sudo_record" ] || fail "status attempted privilege elevation"
grep -F -q 'apectl:      stopped' "$output" ||
	fail "status did not identify the apectl process"
if grep -F -q 'controller:' "$output"; then
	fail "status exposed the obsolete controller process name"
fi
rm -f "$sudo_record"
# The log may not exist in a fresh tree; only privilege behavior matters here.
APE_FAKE_SUDO_RECORD=$sudo_record PATH="$fake_bin:$PATH" \
	"$launcher" log service >/dev/null 2>&1 || true
[ ! -e "$sudo_record" ] || fail "log attempted privilege elevation"

echo "Checking internal lifecycle entry points reject an ordinary user"
for operation in _start _reboot _restart _stop; do
	if PATH="$fake_bin:$PATH" "$launcher" "$operation" >/dev/null 2>&1; then
		fail "$operation accepted an ordinary user"
	fi
done

echo "ape-launcher-policy: passed"
