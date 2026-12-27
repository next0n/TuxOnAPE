#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
launcher=$project_dir/scripts/ape-linux
namespace=tnat-$$
uplink=tnu$$
peer=tnp$$
tap=tnt$$
host_address=198.18.254.1
server_address=198.18.254.2
guest_address=192.168.77.2
service_owned=0
namespace_owned=0
link_owned=0
sentinel_owned=0
listener=

sentinel()
{
	sudo -n iptables -w "$1" FORWARD -o "$uplink" -d "$server_address/32" \
		-p tcp --dport 1 -m comment --comment "$namespace" -j ACCEPT
}

resource_present()
{
	case $1 in
	sentinel)
		listing=$(sudo -n iptables -w -S FORWARD) || return 2
		printf '%s\n' "$listing" | awk -v marker="$namespace" '
			$1 == "-A" && $2 == "FORWARD" {
				for (i = 3; i < NF; i++)
					if ($i == "--comment" &&
					    ($(i+1) == marker || $(i+1) == "\"" marker "\""))
						found=1
			}
			END { exit !found }'
		;;
	link)
		listing=$(ip -o link show) || return 2
		printf '%s\n' "$listing" | awk -v expected="$uplink" '
			{ split($2, name, /[@:]/); if (name[1] == expected) found=1 }
			END { exit !found }'
		;;
	namespace)
		listing=$(sudo -n ip netns list) || return 2
		printf '%s\n' "$listing" | awk -v expected="$namespace" '
			$1 == expected { found=1 } END { exit !found }'
		;;
	*) return 2 ;;
	esac
}

require_absent()
{
	if resource_present "$1"; then
		echo "Test $1 already exists" >&2
	else
		[ "$?" -ne 1 ] || return 0
		echo "Cannot inspect test $1 before acquisition" >&2
	fi
	return 1
}

remove_owned()
{
	resource=$1
	shift
	if resource_present "$resource"; then
		"$@" && return 0
		echo "Cannot remove owned test $resource" >&2
	else
		[ "$?" -ne 1 ] || return 0
		echo "Cannot inspect owned test $resource; cleanup is uncertain" >&2
	fi
	return 1
}

cleanup()
{
	status=$?
	trap - EXIT HUP INT TERM
	if [ -n "$listener" ]; then
		wait "$listener" || true
	fi
	if [ "$service_owned" -eq 1 ]; then
		"$launcher" stop || { [ "$status" -ne 0 ] || status=1; }
	fi
	if [ "$sentinel_owned" -eq 1 ]; then
		remove_owned sentinel sentinel -D || { [ "$status" -ne 0 ] || status=1; }
	fi
	if [ "$link_owned" -eq 1 ]; then
		remove_owned link sudo -n ip link delete "$uplink" || { [ "$status" -ne 0 ] || status=1; }
	fi
	if [ "$namespace_owned" -eq 1 ]; then
		remove_owned namespace sudo -n ip netns delete "$namespace" || { [ "$status" -ne 0 ] || status=1; }
	fi
	if [ "$status" -ne 0 ] && [ -s "$test_dir/server.json" ]; then
		echo "--- NAT listener output ---" >&2
		cat "$test_dir/server.json" >&2
	fi
	rm -rf -- "$test_dir"
	exit "$status"
}

guest_command()
{
	env SSH_ASKPASS=/bin/true SSH_ASKPASS_REQUIRE=force DISPLAY=:0 \
		timeout 12 setsid -w ssh -o ConnectTimeout=2 -o LogLevel=ERROR \
		-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
		-o PreferredAuthentications=password -o PubkeyAuthentication=no \
		-o NumberOfPasswordPrompts=1 root@"$guest_address" "$@"
}

scoped_rules()
{
	# Capture root command output in the invoking user’s temporary directory.
	# shellcheck disable=SC2024
	sudo -n iptables-save > "$test_dir/rules" || return 1
	awk -v uplink="$uplink" -v tap="$tap" '
		{ for (i = 1; i <= NF; i++)
			if ($i == uplink || $i == tap) { print; break } }' "$test_dir/rules"
}

[ "$(id -u)" -ne 0 ] || { echo "Run as the ordinary host user" >&2; exit 1; }
sudo -n true
if "$launcher" _service-running || grep -Eq '^(nvadsp|ape_linux_host) ' /proc/modules; then
	echo "Stop the APE Service and unload the APE drivers before testing" >&2
	exit 1
fi
for command in ip iptables iptables-save iperf3 python3 setsid ssh ss timeout; do
	command -v "$command" >/dev/null || { echo "Missing $command" >&2; exit 1; }
done
# Preserve any route already using the test subnet.
matching_routes=$(ip -4 route show match 198.18.254.0/30)
nested_routes=$(ip -4 route show root 198.18.254.0/30)
if [ -n "$(printf '%s\n' "$matching_routes" | sed '/^default /d')" ] ||
   [ -n "$nested_routes" ]; then
	echo "Test subnet 198.18.254.0/30 is already routed" >&2
	exit 1
fi
forwarding=$(cat /proc/sys/net/ipv4/ip_forward)
test_dir=$(mktemp -d)
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

# Check the case-specific names and sentinel marker before acquiring anything.
require_absent namespace
require_absent link
require_absent sentinel
namespace_owned=1
sudo -n ip netns add "$namespace"
link_owned=1
sudo -n ip link add "$uplink" type veth peer name "$peer" netns "$namespace"
sudo -n ip addr add "$host_address/30" dev "$uplink"
sudo -n ip link set "$uplink" up
sudo -n ip -n "$namespace" addr add "$server_address/30" dev "$peer"
sudo -n ip -n "$namespace" link set "$peer" up
sentinel_owned=1
sentinel -A
scoped_rules > "$test_dir/before"

service_owned=1
"$launcher" start --tap "$tap" --uplink "$uplink" buildroot
status_output=$("$launcher" status)
if ! printf '%s\n' "$status_output" | grep -Fxq 'startup:     committed' ||
   ! printf '%s\n' "$status_output" | grep -Fxq "live TAP:    $tap" ||
   ! printf '%s\n' "$status_output" | grep -Fxq "NAT:         active via $uplink"; then
	echo "Live status did not report the committed NAT configuration" >&2
	printf '%s\n' "$status_output" >&2
	exit 1
fi
sudo -n iptables -w -t nat -C POSTROUTING -s 192.168.77.0/30 \
	-o "$uplink" -m comment --comment tuxonape -j MASQUERADE
attempt=0
until guest_command true >/dev/null 2>&1; do
	attempt=$((attempt + 1))
	[ "$attempt" -lt 30 ] || { echo "Guest SSH did not become ready" >&2; exit 1; }
	sleep 0.1
done

# shellcheck disable=SC2024
sudo -n ip netns exec "$namespace" timeout 20 iperf3 -s -1 -J \
	-B "$server_address" > "$test_dir/server.json" &
listener=$!
attempt=0
until sudo -n ip netns exec "$namespace" ss -ltn 'sport = :5201' |
	grep -Fq "$server_address:5201"; do
	attempt=$((attempt + 1))
	[ "$attempt" -lt 30 ] || { echo "TCP listener did not become ready" >&2; exit 1; }
	sleep 0.1
done
guest_command "iperf3 -c $server_address -t 1"
wait "$listener"
listener=
python3 - "$test_dir/server.json" "$host_address" <<'PYTHON'
import json
import sys

with open(sys.argv[1]) as report:
    result = json.load(report)
peers = {connection["remote_host"] for connection in result["start"]["connected"]}
if peers != {sys.argv[2]} or result["end"]["sum_received"]["bytes"] <= 0:
    sys.exit("Expected TCP payload from the translated host uplink address")
PYTHON

"$launcher" stop
service_owned=0
scoped_rules > "$test_dir/after"
cmp "$test_dir/before" "$test_dir/after"
sentinel -C
[ "$(cat /proc/sys/net/ipv4/ip_forward)" = "$forwarding" ] || {
	echo "IPv4 forwarding was not restored" >&2
	exit 1
}
echo "APE outbound NAT and cleanup: passed"
