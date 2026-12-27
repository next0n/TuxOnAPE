#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
launcher=$project_dir/scripts/ape-linux
runtime_dir=/run/tuxonape
control_fifo=$runtime_dir/control
service_pid_file=$runtime_dir/service.pid
apectl_pid_file=$runtime_dir/apectl.pid
console_link=/run/tuxonape/ape-console
service_log=/var/log/tuxonape/ape-linux-service.log
console_log=/var/log/tuxonape/ape-console.log
crash_log=/var/log/tuxonape/ape-crash.log
tap_name=${APE_TEST_TAP:-ape0}
service_owned=0
output=
fake_bin=
sudo_marker=

cleanup()
{
	status=$?
	trap - EXIT HUP INT TERM
	if [ "$service_owned" -eq 1 ]; then
		if ! "$launcher" stop; then
			[ "$status" -ne 0 ] || status=1
		fi
	fi
	if [ "$status" -ne 0 ] && [ -n "$output" ]; then
		cat "$output" >&2
	fi
	[ -z "$output" ] || rm -f "$output"
	[ -z "$sudo_marker" ] || rm -f "$sudo_marker"
	[ -z "$fake_bin" ] || rm -rf -- "$fake_bin"
	exit "$status"
}

read_pid()
{
	pid=$(sed -n '1p' "$1")
	case $pid in
	''|*[!0-9]*) return 1 ;;
	esac
	printf '%s\n' "$pid"
}

last_generation()
{
	sed -n 's/.*generation \([0-9][0-9]*\).*/\1/p' "$service_log" |
		tail -n 1
}

expect_output()
{
	pattern=$1
	if ! grep -Fq "$pattern" "$output"; then
		echo "lifecycle output did not explain: $pattern" >&2
		cat "$output" >&2
		return 1
	fi
}

assert_service_running()
{
	if ! "$launcher" _service-running; then
		echo "APE service stopped during privilege-boundary test" >&2
		return 1
	fi
}

login_count()
{
	count=$(grep -F -c 'ape login:' "$console_log" 2>/dev/null || true)
	printf '%s\n' "${count:-0}"
}

wait_for_login_count()
{
	expected=$1
	attempt=0
	while [ "$attempt" -lt 200 ]; do
		if [ "$(login_count)" -ge "$expected" ]; then
			return 0
		fi
		assert_service_running || return 1
		attempt=$((attempt + 1))
		sleep 0.1
	done
	echo "A9 Linux did not reach login prompt $expected" >&2
	return 1
}

assert_observation_access()
{
	for path in "$service_log" "$console_log" "$crash_log"; do
		[ -r "$path" ] || {
			echo "invoking user cannot read $path" >&2
			exit 1
		}
	done
	if [ ! -r "$console_link" ] || [ ! -w "$console_link" ]; then
		echo "invoking user cannot access the console PTY" >&2
		exit 1
	fi

	echo "Checking observation commands do not invoke sudo"
	APE_FAKE_SUDO_MARKER=$sudo_marker \
		PATH="$fake_bin:$PATH" "$launcher" status >/dev/null
	APE_FAKE_SUDO_MARKER=$sudo_marker \
		PATH="$fake_bin:$PATH" "$launcher" log service >/dev/null
	[ ! -e "$sudo_marker" ] || {
		echo "an observation command attempted privilege elevation" >&2
		exit 1
	}
}

include_restart=0
[ "$#" -le 1 ] || {
	echo "usage: $0 [--restart]" >&2
	exit 2
}
case ${1:-} in
'') ;;
--restart) include_restart=1 ;;
*)
	echo "usage: $0 [--restart]" >&2
	exit 2
	;;
esac
if [ "$(id -u)" -eq 0 ]; then
	echo "run this test as the ordinary host user, not through sudo" >&2
	exit 1
fi
if ! sudo -n true; then
	echo "cached noninteractive sudo authorization is required; run sudo -v" >&2
	exit 1
fi
if "$launcher" _service-running; then
	echo "ape-linux service is running; stop it before testing" >&2
	exit 1
fi
if grep -q '^nvadsp ' /proc/modules || grep -q '^ape_linux_host ' /proc/modules; then
	echo "an APE owner is already loaded; refusing ambiguous ownership" >&2
	exit 1
fi

trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

output=$(mktemp "${TMPDIR:-/tmp}/ape-privilege-output.XXXXXX")
fake_bin=$(mktemp -d "${TMPDIR:-/tmp}/ape-privilege-bin.XXXXXX")
sudo_marker=$(mktemp "${TMPDIR:-/tmp}/ape-privilege-sudo.XXXXXX")
rm -f "$sudo_marker"
cat >"$fake_bin/sudo" <<'EOF'
#!/bin/sh
: >"$APE_FAKE_SUDO_MARKER"
exit 99
EOF
chmod 0755 "$fake_bin/sudo"

echo "Starting service through the public privilege gateway"
service_owned=1
if ! "$launcher" start --no-nat buildroot >"$output" 2>&1; then
	exit 1
fi
expect_output "Starting the APE Service requires root privileges"
wait_for_login_count 1

[ -p "$control_fifo" ] || {
	echo "root lifecycle control FIFO was not created" >&2
	exit 1
}
[ "$(stat -c '%u:%g:%a' "$control_fifo")" = 0:0:600 ] || {
	echo "control FIFO is not root:root mode 0600" >&2
	exit 1
}
assert_observation_access

echo "Checking direct unprivileged lifecycle entry points are rejected"
if "$launcher" _reboot >/dev/null 2>&1 ||
   "$launcher" _stop >/dev/null 2>&1; then
	echo "an internal lifecycle operation accepted an unprivileged caller" >&2
	exit 1
fi
assert_service_running

service_pid=$(read_pid "$service_pid_file")
apectl_pid=$(read_pid "$apectl_pid_file")
before_generation=$(last_generation)
before_login_count=$(login_count)
case $before_generation in
''|*[!0-9]*) before_generation=0 ;;
esac

echo "Rebooting the guest through the public privilege gateway"
if ! "$launcher" reboot >"$output" 2>&1; then
	cat "$output" >&2
	exit 1
fi
expect_output "Rebooting the A9 requires root privileges"
if [ "$(read_pid "$service_pid_file")" != "$service_pid" ] ||
   [ "$(read_pid "$apectl_pid_file")" != "$apectl_pid" ]; then
	echo "retained reboot replaced ape-linux or apectl" >&2
	exit 1
fi
after_generation=$(last_generation)
case $after_generation in
''|*[!0-9]*) after_generation=0 ;;
esac
[ "$after_generation" -gt "$before_generation" ] || {
	echo "retained reboot did not advance the shared generation" >&2
	exit 1
}
wait_for_login_count $((before_login_count + 1))

if [ "$include_restart" -eq 1 ]; then
	echo "Restarting the complete service through the public privilege gateway"
	if ! "$launcher" restart >"$output" 2>&1; then
		cat "$output" >&2
		exit 1
	fi
	expect_output "Restarting the APE Service requires root privileges"
	new_service_pid=$(read_pid "$service_pid_file")
	[ "$new_service_pid" != "$service_pid" ] || {
		echo "full restart retained the old service PID" >&2
		exit 1
	}
	assert_service_running
	wait_for_login_count 1
	[ "$(stat -c '%u:%g:%a' "$control_fifo")" = 0:0:600 ] || {
		echo "restarted control FIFO lost root-only ownership" >&2
		exit 1
	}
	assert_observation_access
fi

echo "Stopping the service through the public privilege gateway"
if ! "$launcher" stop >"$output" 2>&1; then
	cat "$output" >&2
	exit 1
fi
service_owned=0
expect_output "Stopping the APE Service requires root privileges"
if "$launcher" _service-running || [ -e "$control_fifo" ] ||
   [ -d "/sys/class/net/$tap_name" ] || grep -q '^ape_linux_host ' /proc/modules;
then
	echo "privileged stop left owned APE resources behind" >&2
	exit 1
fi

echo "APE lifecycle privilege boundary: passed"
