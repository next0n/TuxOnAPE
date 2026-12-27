#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/..")
test_dir=$(mktemp -d "${TMPDIR:-/tmp}/ape-launcher-lifecycle.XXXXXX")
trap 'rm -rf -- "$test_dir"' EXIT

# Load the real launcher functions with an isolated runtime and no dispatch.
sed '/^cd "$project_dir"$/,$d' "$project_dir/scripts/ape-linux" |
	sed -e "s|^project_dir=.*|project_dir=\$TUX_LAUNCHER_TEST_PROJECT|" \
		-e "s|^runtime_dir=/run/tuxonape$|runtime_dir='$test_dir/runtime'|" \
		-e "s|^log_dir=/var/log/tuxonape$|log_dir='$test_dir/runtime'|" \
		-e "s|/proc/sys/net/ipv4/ip_forward|$test_dir/ip_forward|g" \
		> "$test_dir/launcher.sh"
export TUX_LAUNCHER_TEST_PROJECT="$project_dir"
# shellcheck source=scripts/ape-linux
. "$test_dir/launcher.sh"
[ "${runtime_dir:-}" = "$test_dir/runtime" ] || exit 1
mkdir -p "$runtime_dir"
console_link=$runtime_dir/console-link
service_log=$runtime_dir/service.log

# Record publishers must leave a pre-existing predictable temporary alias alone.
test_policy=$test_dir/policy
printf '%s\n' keep > "$test_dir/canary"
ln -s "$test_dir/canary" "$test_policy.tmp.$$"
original_state_file=$state_file
state_file=$test_policy
write_state example
state_file=$original_state_file
[ "$(cat "$test_dir/canary")" = keep ]
[ -L "$test_policy.tmp.$$" ]
[ "$(sed -n '1p' "$test_policy")" = example ]

# Retain a known identity for retry when stopping a child cannot be confirmed.
(
	owner_fixture=$test_dir/child.owner
	stop_owned_helper() { [ "$1:$2" = 52:102 ] || exit 99; return 1; }
	if stop_recorded_child "$owner_fixture" 52 102 'fixture child'; then
		exit 1
	fi
	[ "$(cat "$owner_fixture")" = '52 102' ]
	stop_owned_helper() { exit 99; }
	stop_recorded_child "$owner_fixture" '' '' 'fixture child'
	[ "$(cat "$owner_fixture")" = '52 102' ]
)

# Module arguments are normalized without changing the caller's clock policy.
(
	insmod() { printf '%s\n' "$*"; }
	requested_a9=max
	requested_ape=inherited
	options=$(insert_service_module "$requested_a9" "$requested_ape" auto fixture.ko)
	[ "$options" = 'fixture.ko a9_rate_hz=0 ape_rate_hz=0' ]
	[ "$requested_a9:$requested_ape" = max:inherited ]
	options=$(insert_service_module 844800000 408000000 0 fixture.ko)
	[ "$options" = 'fixture.ko a9_rate_hz=844800000 ape_rate_hz=408000000 emc_floor_auto=0 emc_floor_hz=0' ]
)

# Refuse a redirected log directory before trying to open or prepare any log.
mkdir "$test_dir/other-logs"
ln -s "$test_dir/other-logs" "$test_dir/log-alias"
if (log_dir=$test_dir/log-alias; prepare_log_dir); then
	echo "accepted redirected service log directory" >&2
	exit 1
fi

# This test never opens the host's real APE controller.
confirm_ape_reset() { return 0; }

fail()
{
	echo "ape-launcher-lifecycle: $*" >&2
	exit 1
}

if [ -n "${STATUS_PUBLISHER:-}" ]; then
	(
		terminal_record=$test_dir/terminal-worker
		fixture_pid=$("$STATUS_PUBLISHER" "$terminal_record" unknown)
		[ "$(worker_status_file=$terminal_record worker_status_snapshot "$fixture_pid")" = 'failed 7' ] ||
			fail "worker reader rejected the terminal writer's unknown-reset record"
		if worker_status_file=$terminal_record worker_reset_confirmed "$fixture_pid"; then fail "accepted unknown reset"; fi
		fixture_pid=$("$STATUS_PUBLISHER" "$terminal_record" confirmed)
		[ "$(worker_status_file=$terminal_record worker_status_snapshot "$fixture_pid")" = 'failed 7' ] ||
			fail "worker reader rejected the terminal writer's confirmed-reset record"
		worker_status_file=$terminal_record worker_reset_confirmed "$fixture_pid" || fail "rejected published reset evidence"
		cp -- "$terminal_record" "$test_dir/terminal-original"
		for mutation in '/^generation=/d' '/^reason=/d' '/^generation=/p' \
			's/^generation=.*/generation=bad/' 's/^reason=.*/reason=bad=field/'; do
			sed "$mutation" "$test_dir/terminal-original" > "$terminal_record"
			if worker_status_file=$terminal_record worker_status_snapshot "$fixture_pid" || worker_status_file=$terminal_record worker_reset_confirmed "$fixture_pid"; then
				fail "a worker reader accepted a malformed terminal record"
			fi
		done
		rm -- "$terminal_record"
		ln -s "$test_dir/terminal-original" "$terminal_record"
		if worker_status_file=$terminal_record worker_reset_confirmed "$fixture_pid"; then fail "accepted linked reset evidence"; fi
	)
fi

for publisher in state network nat helper pid exit; do
	(
		destination="$test_dir/publish-$publisher"
		publish_fixture() {
			case "$publisher" in
			state) state_file=$destination write_state buildroot ;;
			network)
				network_status_file=$destination tap_name='' share_path='' nfs_root_path='' \
					service_identity='42 100' write_network_status ;;
			nat) nat_cleanup_file=$destination nat_tap=tap0 record_live_nat_cleanup ;;
			helper) record_helper "$destination" 42 100 ;;
			pid) publish_pid "$destination" 42 100 ;;
			exit) last_status_file=$destination write_last_status 0 requested-stop confirmed ;;
			esac
		}
		mkdir -- "$destination"
		if publish_fixture 2>/dev/null; then fail "$publisher published into a directory"; fi
		rmdir -- "$destination"
		printf 'old record\n' > "$destination"
		if (mv() { return 1; }; publish_fixture 2>/dev/null); then
			fail "$publisher hid a replacement error"
		fi
		[ "$(cat "$destination")" = 'old record' ] || fail "$publisher damaged the old record"
		publish_fixture || fail "$publisher failed exact replacement"
	)
done

# The launcher functions read variables in this isolated fixture.
# shellcheck disable=SC2030,SC2031
(
	nat_uplink=testuplink
	tap_name=testtap
	share_path=
	nfs_root_path=
	service_identity='42 100'
	for nat_active in 0 1; do
		write_network_status || fail "could not publish NAT status $nat_active"
		read_network_status "$service_identity" || fail "rejected published NAT status $nat_active"
		[ "$network_active" = "$nat_active" ] || fail "changed the published NAT flag"
		if [ "$nat_active" -eq 0 ]; then
			[ -z "$network_uplink" ] || fail "published an uplink with NAT disabled"
		else
			[ "$network_uplink" = "$nat_uplink" ] || fail "lost the active uplink"
		fi
	done
	printf '0\ntestuplink\ntesttap\n\n\n%s\n' "$service_identity" > "$network_status_file"
	if read_network_status "$service_identity"; then fail "accepted an uplink with NAT disabled"; fi
	rm -- "$network_status_file"
)

(
	default_uplink() { printf 'eth+0\n'; }
	iptables() { : > "$test_dir/invalid-uplink-mutated"; return 0; }
	ip() { return 0; }
	printf '0\n' > "$test_dir/ip_forward"
	if configure_nat testtap ''; then fail "unsupported automatic uplink enabled NAT"; fi
	[ "$(cat "$test_dir/ip_forward")" = 0 ] || fail "invalid uplink changed forwarding"
	[ ! -e "$test_dir/invalid-uplink-mutated" ] || fail "invalid uplink changed firewall rules"
	[ ! -e "$nat_cleanup_file" ] || fail "invalid uplink published recovery state"
)

(
	ip() {
		case "$*" in
		'-4 route show default') printf 'default via 192.0.2.1 dev testuplink\n' ;;
		'link show dev testuplink') : ;;
		*) fail "unexpected automatic-uplink lookup: $*" ;;
		esac
	}
	nat_rule_state() { return 1; }
	iptables() {
		case "$*" in
		'-w -I FORWARD 1 -i testtap -o testuplink '*)
			printf 'outbound\n' ;;
		'-w -I FORWARD 1 -i testuplink -o testtap '*)
			printf 'inbound\n' ;;
		'-w -t nat -A POSTROUTING '*' -o testuplink '*' -j MASQUERADE')
			printf 'masquerade\n' ;;
		'-w -t filter -D FORWARD -i testtap -o testuplink '*)
			printf 'outbound\n' ;;
		'-w -t filter -D FORWARD -i testuplink -o testtap '*)
			printf 'inbound\n' ;;
		'-w -t nat -D POSTROUTING '*' -o testuplink '*' -j MASQUERADE')
			printf 'masquerade\n' ;;
		*) fail "unexpected automatic-uplink firewall operation: $*" ;;
		esac >> "$test_dir/auto-nat-$phase"
	}
	printf '0\n' > "$test_dir/ip_forward"
	phase=setup
	(configure_nat testtap '') || fail "automatic NAT setup failed"
	[ "$(cat "$test_dir/auto-nat-setup")" = "$(printf 'outbound\ninbound\nmasquerade')" ] ||
		fail "automatic NAT setup did not install all three rules"
	[ "$(cat "$test_dir/ip_forward")" = 1 ] || fail "automatic NAT did not enable forwarding"
	phase=recovery
	ip() { fail "NAT recovery redetected the uplink"; }
	recover_stopped_guest || fail "could not recover NAT from the automatically selected uplink record"
	[ "$(cat "$test_dir/auto-nat-recovery")" = "$(printf 'masquerade\ninbound\noutbound')" ] ||
		fail "automatic NAT recovery did not remove all three rules"
	[ "$(cat "$test_dir/ip_forward")" = 0 ] || fail "automatic NAT recovery did not restore forwarding"
	[ ! -e "$nat_cleanup_file" ] || fail "automatic NAT recovery left an ownership record"
)

(
	process_start_time() { printf '101\n'; }
	process_is_service() { return 0; }
	process_is_apectl() { return 0; }
	publish_pid "$service_pid_file" 41 100
	publish_pid "$apectl_pid_file" 42 100
	service_pid && fail "matched a reused supervisor PID"
	[ "$?" -eq 1 ] || fail "PID reuse was not confirmed"
	apectl_pid && fail "matched a reused worker PID"
	[ "$?" -eq 1 ] || fail "worker PID reuse was not confirmed"
	printf '41\n' > "$service_pid_file"
	service_pid && fail "accepted an unverified legacy PID"
	[ "$?" -eq 2 ] || fail "legacy PID identity was not unknown"
	publish_pid "$service_pid_file" 41 101
	[ "$(service_pid)" = 41 ] || fail "lost a matching supervisor identity"
	printf '41\n101\ntrailing\n' > "$service_pid_file"
	pid_result=0
	service_pid || pid_result=$?
	[ "$pid_result" -eq 2 ] || fail "treated an overlong supervisor record as absent"
	printf '41\n101' > "$service_pid_file"
	pid_result=0
	service_pid || pid_result=$?
	[ "$pid_result" -eq 2 ] || fail "treated a partial supervisor record as absent"
	printf '42 101\ntrailing\n' > "$control_owner_file"
	helper_result=0
	live_helper "$control_owner_file" || helper_result=$?
	[ "$helper_result" -eq 2 ] || fail "treated overlong helper record as valid or absent"
	rm -f "$control_owner_file"
	ln -s "$apectl_pid_file" "$control_owner_file"
	helper_result=0
	live_helper "$control_owner_file" || helper_result=$?
	[ "$helper_result" -eq 2 ] || fail "followed a linked helper owner record"
	rm -f "$control_owner_file"
	rm -f "$service_pid_file" "$apectl_pid_file"
)

# Inject the real stop handler after acquisition and before recording ownership.
for stage in module worker control nfs; do
	(
		ape_module_loaded() { return 1; }
		insmod() { service_stop_signal; }
		control_loop() { exec sleep 15; }
		python3() {
			[ "$1" != -c ] || exec sleep 15
			command python3 "$@"
		}
		record_helper() {
			service_stop_signal
			service_stop_signal
			[ "$acquisition_phase" = stop-pending ] || fail "repeated stop changed deferred state"
			printf '%s %s\n' "$2" "$3" > "$1"
		}
		cleanup_injection() {
			case "$stage" in
			worker) child_pid=$apectl_pid; owner_record=$apectl_owner_file ;;
			control) child_pid=$control_pid; owner_record=$control_owner_file ;;
			nfs) child_pid=$nfs_pid; owner_record=$nfs_owner_file ;;
			esac
			if [ "$stage" = module ]; then
				[ "$module_owned" -eq 1 ] && [ -f "$module_owner_file" ] ||
					fail "cancellation lost module ownership"
			else
				kill -TERM "$child_pid" 2>/dev/null || true
				wait "$child_pid" 2>/dev/null || true
				[ -s "$owner_record" ] || fail "cancellation lost $stage ownership"
			fi
			[ "$acquisition_phase" = stopping ] || fail "cancellation was not deferred"
			printf '%s\n' "$stage" > "$test_dir/cancelled"
		}
		trap cleanup_injection EXIT
		exec 9>/dev/null
		case "$stage" in
		module) load_service_module max inherited auto ;;
		worker) start_apectl sleep 15 ;;
		control) apectl_pid=$$; start_control ;;
		nfs) unfsd=/bin/true; nfs_log="$test_dir/nfs.log"
			start_nfs_share "$test_dir" "$(id -un)" ignored ;;
		esac
		fail "continued after cancellation during $stage acquisition"
	) || exit 1
	[ "$(cat "$test_dir/cancelled")" = "$stage" ] || fail "missing $stage cancellation"
	rm -f "$module_owner_file" "$apectl_owner_file" "$apectl_pid_file" \
		"$control_owner_file" "$control_fifo" "$nfs_owner_file" "$nfs_exports_file"
done

# A failed owner-record write must fail startup and leave the in-memory owner
# available to the same teardown paths used by the supervisor.
for stage in module worker control nfs; do
	(
		ape_module_loaded() { return 1; }
		insmod() { return 0; }
		rmmod() { [ "$*" = ape_linux_host ] && : > "$test_dir/unloaded"; }
		printf() {
			[ "$stage:$*" != 'module:%s\n ape_linux_host' ] || return 1
			command printf "$@"
		}
		record_helper() { return 1; }
		control_loop() { exec sleep 15; }
		python3() {
			[ "$1" != -c ] || exec sleep 15
			command python3 "$@"
		}
		apectl_pid=
		exec 9>/dev/null
		case "$stage" in
		module)
			if load_service_module max inherited auto; then
				fail "module owner-record failure accepted"
			fi
			[ "$module_owned" -eq 1 ] || fail "lost unrecorded module ownership"
			release_owned_module live "$module_owner_file" || fail "could not unload unrecorded module"
			[ -f "$test_dir/unloaded" ] || fail "did not unload unrecorded module"
			;;
		worker)
			if start_apectl sleep 15; then fail "worker owner-record failure accepted"; fi
			child_pid=$apectl_pid
			[ -n "$apectl_start" ] || fail "lost unrecorded worker identity"
			stop_owned_helper "$apectl_pid" "$apectl_start"
			;;
		control)
			apectl_pid=$$
			if start_control; then fail "control owner-record failure accepted"; fi
			child_pid=$control_pid
			stop_control "$control_pid" "$control_start" "$control_owner_file" "$control_fifo" "$control_ready_file" || fail "could not stop unrecorded control helper"
			;;
		nfs)
			unfsd=/bin/true; nfs_log="$test_dir/nfs.log"
			if start_nfs_share "$test_dir" "$(id -un)" ignored; then
				fail "NFS owner-record failure accepted"
			fi
			child_pid=$nfs_pid
			stop_nfs_share "$nfs_pid" "$nfs_start" "$nfs_owner_file" "$nfs_server_owner_file" "$nfs_exports_file" || fail "could not stop unrecorded NFS helper"
			;;
		esac
		if [ "$stage" != module ] && kill -0 "$child_pid" 2>/dev/null; then
			fail "leaked unrecorded $stage process"
		fi
	)
done

# Exercise the same lease lookup used by the detached service.
(
	startup_request=$(mktemp -d "$runtime_dir/startup.XXXXXX")
	exec 6>"$startup_request/lease"
	flock -n 6 || fail "could not establish foreground lease"
	exec 5< "$startup_request/lease"
	startup_request_required || fail "active foreground lease was not observed"
	exec 6>&-
	if startup_request_required; then fail "lost foreground lease authorized startup"; fi
	[ "$service_reason" = startup-cancelled ] || fail "unreported startup cancellation"
	rm -f -- "$startup_request/lease"
	rmdir -- "$startup_request"
)

(
	service_pid() { return 1; }
	apectl_pid() { return 1; }
	id() { printf '0\n'; }
	: > "$legacy_controller_pid_file"
	rm() { return 1; }
	if clean_stale_runtime; then fail "ignored failed stale record removal"; fi
	[ -f "$legacy_controller_pid_file" ] || fail "stale-record fixture disappeared"
	command rm -f -- "$legacy_controller_pid_file"
)

mkdir -p "$test_dir/checkout/build/host/tools"
printf '#!/bin/sh\nexit 0\n' > "$test_dir/checkout/build/host/tools/apectl"
chmod +x "$test_dir/checkout/build/host/tools/apectl"

# Drive the real foreground and detached lifecycle functions, with a file
# standing in for module ownership. No fixture command can open the APE.
export TUX_LAUNCHER_TEST_DIR="$test_dir"
cat > "$test_dir/transaction-launcher" <<'EOF'
#!/bin/sh
set -eu
. "$TUX_LAUNCHER_TEST_DIR/launcher.sh"
project_dir=$TUX_LAUNCHER_TEST_DIR/checkout
script_path=$TUX_LAUNCHER_TEST_DIR/transaction-launcher
service_log=$runtime_dir/transaction.log
console_log=$runtime_dir/console.log
nfs_log=$runtime_dir/nfs.log
crash_log=$runtime_dir/crash.log
console_link=$runtime_dir/console-link
id() {
	if [ "$*" = "-u" ]; then printf '0\n'; else command id "$@"; fi
}
chown() { :; }
prepare_runtime_dir() { [ -d "$runtime_dir" ]; }
prepare_log_dir() { [ -d "$log_dir" ]; }
require_file() { :; }
process_is_service() { :; }
process_is_apectl() { :; }
confirm_ape_reset() {
	: > "$runtime_dir/reset-attempted"
	[ "$TUX_LAUNCHER_TEST_FAULT" != reset-failed ]
}
ape_module_loaded() {
	[ "$TUX_LAUNCHER_TEST_FAULT" != module-inspection ] || return 2
	[ -f "$runtime_dir/fixture-module" ]
}
insmod() {
	: > "$runtime_dir/module-acquired"
	: > "$runtime_dir/fixture-module"
	pause_before worker
}
rmmod() {
	[ "$TUX_LAUNCHER_TEST_FAULT" != unload ] || return 1
	rm -- "$runtime_dir/fixture-module"
}
mv() {
	for destination; do :; done
	if [ "$TUX_LAUNCHER_TEST_FAULT" = commit-write-failure ] &&
	   [ "$destination" = "$state_file" ]; then
		return 1
	fi
	if [ "$TUX_LAUNCHER_TEST_FAULT" = supervisor-record ] &&
	   [ "$destination" = "$service_pid_file" ]; then
		: > "$runtime_dir/record-write-failed"
		return 1
	fi
	command mv "$@"
}
read() {
	case "$TUX_LAUNCHER_TEST_FAULT" in owner-read|exit-read) return 1 ;; esac
	command read "$@"
}
cat() {
	if [ "$TUX_LAUNCHER_TEST_FAULT" = owner-read ] && [ "$1" = "$module_owner_file" ]; then
		return 1
	fi
	command cat "$@"
}
pause_before() {
	case "$TUX_LAUNCHER_TEST_FAULT:$1" in
	"before-$1:$1"|commit-foreground-loss:ack)
		: > "$runtime_dir/pause-reached"
		for _ in $(seq 250); do
			[ ! -f "$runtime_dir/continue-start" ] || return 0
			sleep 0.02
		done
		exit 1
		;;
	esac
}
sync() {
	: > "$runtime_dir/module-stage"
	pause_before module
}
start_apectl() {
	: > "$runtime_dir/worker-acquired"
	[ "$TUX_LAUNCHER_TEST_FAULT" != unload ] || return 1
	apectl_pid=$$
	apectl_status=0
	printf 'version=1\npid=%s\nstate=backends-ready\ngeneration=1\nreason=\n' "$$" > "$worker_status_file"
	case "$TUX_LAUNCHER_TEST_FAULT" in
	commit-worker-failure) return 1 ;;
	commit-*)
		apectl_start=$(process_start_time "$apectl_pid") || return 1
		publish_pid "$apectl_pid_file" "$apectl_pid" "$apectl_start" || return 1
		(
			for _ in $(seq 250); do
				if [ -f "$boot_gate_file" ]; then
					printf 'version=1\npid=%s\nstate=running\ngeneration=1\nreason=\n' \
						"$$" > "$worker_status_file.tmp"
					mv -fT -- "$worker_status_file.tmp" "$worker_status_file"
					ln -s fixture-console "$console_link"
					exit
				fi
				sleep 0.02
			done
		) 9>&- 5<&- &
		;;
	esac
	pause_before control
}
start_control() {
	: > "$runtime_dir/control-acquired"
	case "$TUX_LAUNCHER_TEST_FAULT" in
	commit-*)
		sleep 60 9>&- 5<&- &
		control_pid=$!
		control_start=$(process_start_time "$control_pid") || return 1
		record_helper "$control_owner_file" "$control_pid" "$control_start"
		;;
	esac
}
touch() {
	case "$*:$TUX_LAUNCHER_TEST_FAULT" in
	*/committed:commit-ack-failure) : > "$runtime_dir/ack-attempted"; return 1 ;;
	*/committed:commit-foreground-loss) pause_before ack ;;
	esac
	command touch "$@"
}
configure_host_network() { pause_before nfs; }
start_nfs_share() {
	: > "$runtime_dir/nfs-acquired"
	pause_before nat
}
configure_nat() { : > "$runtime_dir/nat-acquired"; return 1; }
rm() {
	for path; do
		if [ "$path" = "$boot_gate_file" ] && [ -f "$path" ]; then
			: > "$runtime_dir/gate-opened"
		fi
	done
	command rm "$@"
}
case "$1" in
start) start_guest buildroot testtap 1 testuplink "$default_ram_size" \
	"$default_a9_rate" "$default_ape_rate" "$default_emc_floor" "$runtime_dir" ;;
_serve) shift; serve_guest "$@" ;;
stop) stop_guest ;;
status) show_status ;;
running) fixture_service=$(service_pid) && startup_ready "$fixture_service" ;;
esac
EOF
chmod +x "$test_dir/transaction-launcher"

printf 'previous restart policy\n' > "$state_file"
for fault in before-module before-worker before-control before-nfs before-nat supervisor-record unload; do
	rm -f -- "$last_status_file" "$runtime_dir/pause-reached" "$runtime_dir/continue-start" \
		"$runtime_dir/"*-acquired "$runtime_dir/record-write-failed" "$runtime_dir/gate-opened"
	TUX_LAUNCHER_TEST_FAULT=$fault "$test_dir/transaction-launcher" start \
		> "$test_dir/transaction-$fault.log" 2>&1 &
	foreground_pid=$!
	if [ "${fault#before-}" != "$fault" ]; then
		stage=${fault#before-}
		for _ in $(seq 250); do
			[ ! -f "$runtime_dir/pause-reached" ] || break
			sleep 0.02
		done
		[ -f "$runtime_dir/pause-reached" ] || fail "supervisor never reached $stage boundary"
		kill -TERM "$foreground_pid"
		if wait "$foreground_pid"; then fail "cancelled start returned success"; fi
		: > "$runtime_dir/continue-start"
	elif wait "$foreground_pid"; then
		fail "start accepted $fault failure"
	fi
	for _ in $(seq 250); do
		if [ -f "$last_status_file" ] && [ ! -e "$service_pid_file" ]; then break; fi
		sleep 0.02
	done
	if [ ! -s "$last_status_file" ] || [ -e "$service_pid_file" ]; then
		fail "$fault failure left no terminal result"
	fi
	[ "$(sed -n '2p' "$last_status_file")" = 1 ] || fail "lost $fault failure status"
	if [ -e "$boot_gate_file" ] || [ -e "$runtime_dir/gate-opened" ]; then
		fail "$fault failure opened the boot gate"
	fi
	[ "$(cat "$state_file")" = "previous restart policy" ] || fail "$fault changed restart policy"
	if [ "$fault" = supervisor-record ]; then
		[ -f "$runtime_dir/record-write-failed" ] || fail "did not exercise supervisor record failure"
		[ ! -e "$runtime_dir/module-acquired" ] || fail "record failure reached module acquisition"
	elif [ "${fault#before-}" != "$fault" ]; then
		[ "$(sed -n '3p' "$last_status_file")" = startup-cancelled ] ||
			fail "supervisor did not report $stage cancellation"
		[ ! -e "$runtime_dir/$stage-acquired" ] || fail "cancellation reached $stage acquisition"
	fi
	if [ "$fault" = unload ]; then
		if [ ! -f "$runtime_dir/fixture-module" ] || [ ! -f "$module_owner_file" ]; then
			fail "failed supervisor cleanup lost module ownership"
		fi
		TUX_LAUNCHER_TEST_FAULT=none "$test_dir/transaction-launcher" stop \
			>> "$test_dir/transaction-$fault.log" 2>&1 ||
			fail "later stop could not finish supervisor cleanup"
	fi
	if [ -e "$runtime_dir/fixture-module" ] || [ -e "$module_owner_file" ]; then
		fail "$fault left module ownership behind"
	fi
done

# Real lease and acknowledgement protocol with simulated guest endpoints.
for fault in commit-normal commit-worker-failure commit-write-failure commit-ack-failure \
	commit-foreground-loss commit-control-loss; do
	printf 'previous restart policy\n' > "$state_file"
	rm -f -- "$last_status_file" "$runtime_dir/pause-reached" "$runtime_dir/continue-start" \
		"$runtime_dir/ack-attempted"
	TUX_LAUNCHER_TEST_FAULT=$fault "$test_dir/transaction-launcher" start \
		> "$test_dir/transaction-$fault.log" 2>&1 &
	foreground_pid=$!
	case "$fault" in
	commit-worker-failure|commit-write-failure)
		if wait "$foreground_pid"; then fail "$fault reported startup success"; fi
		[ "$(cat "$state_file")" = 'previous restart policy' ] || fail "$fault changed policy"
		[ ! -e "$module_owner_file" ] || fail "$fault kept module ownership"
		continue
		;;
	commit-ack-failure)
		if wait "$foreground_pid"; then fail "$fault reported startup success"; fi
		[ -f "$runtime_dir/ack-attempted" ] || fail "$fault did not reach acknowledgement"
		grep -Fq 'timed out waiting for startup acknowledgement; check APE service status' \
			"$test_dir/transaction-$fault.log" || fail "$fault did not report the acknowledgement timeout"
		grep -Fq 'APE startup committed, but acknowledgement was unavailable' "$runtime_dir/transaction.log" ||
			fail "$fault hid the supervisor acknowledgement failure"
		TUX_LAUNCHER_TEST_FAULT=$fault "$test_dir/transaction-launcher" running || fail "$fault left no live running service"
		;;
	commit-foreground-loss)
		boundary=$runtime_dir/pause-reached
		for _ in $(seq 250); do
			[ ! -f "$boundary" ] || break
			sleep 0.02
		done
		[ -f "$boundary" ] || fail "$fault did not reach acknowledgement"
		kill -TERM "$foreground_pid"
		if wait "$foreground_pid"; then fail "$fault reported a delivered acknowledgement"; fi
		: > "$runtime_dir/continue-start"
		;;
	*) wait "$foreground_pid" || fail "$fault did not acknowledge startup" ;;
	esac
	[ "$(sed -n '1p' "$state_file")" = buildroot ] || fail "$fault did not commit the policy"
	[ -f "$boot_gate_file" ] || fail "$fault tore down a committed guest"
	case "$fault" in
	commit-control-loss)
		read -r fixture_control _ < "$control_owner_file"
		kill -TERM "$fixture_control"
		for _ in $(seq 250); do
			[ -e "$service_pid_file" ] || break
			sleep 0.02
		done
		[ "$(sed -n '3p' "$last_status_file")" = control-helper-lost ] ||
			fail "control-helper loss did not unwind the committed service"
		;;
	*)
			TUX_LAUNCHER_TEST_FAULT=none "$test_dir/transaction-launcher" stop \
				> "$test_dir/transaction-stop.log" 2>&1 || fail "$fault could not stop committed guest"
		;;
	esac
	[ ! -e "$module_owner_file" ] || fail "$fault teardown kept module ownership"
done

(
	exec 8>"$lock_file"
	flock -n 8 || fail "could not hold the simulated supervisor lock"
	printf 'ape_linux_host\n' > "$module_owner_file"
	if TUX_LAUNCHER_TEST_FAULT=none "$test_dir/transaction-launcher" stop 8>&-; then
		fail "stopped recovery ran while the supervisor owned the service lock"
	fi
	[ -f "$module_owner_file" ] || fail "competing recovery changed module ownership"
	rm -- "$module_owner_file"
)

# The start and stop entry points must both preserve untrustworthy records.
for owner_record in "$service_pid_file" "$apectl_pid_file" "$apectl_owner_file" \
	"$control_owner_file" "$nfs_owner_file" "$nfs_server_owner_file" \
	"$nat_cleanup_file" "$module_owner_file"; do
	for invalid_record in malformed symlink unreadable; do
		fault=none
		case "$invalid_record" in
		malformed) printf 'invalid owner\n' > "$owner_record" ;;
		symlink) ln -s "$runtime_dir/nonexistent-owner" "$owner_record" ;;
		unreadable)
			fault=owner-read
			case "$owner_record" in
			"$service_pid_file"|"$apectl_pid_file") printf '42\n1\n' ;;
			"$module_owner_file") printf 'ape_linux_host\n' ;;
			"$nat_cleanup_file") printf 'testtap\ntestuplink\n1\n0\n0\n0\n' ;;
			*) printf '42 1\n' ;;
			esac > "$test_dir/owner-original"
			cp -- "$test_dir/owner-original" "$owner_record"
			;;
		esac
		for operation in start stop; do
			if TUX_LAUNCHER_TEST_FAULT=$fault "$test_dir/transaction-launcher" "$operation" \
				> "$test_dir/transaction-invalid.log" 2>&1; then
				fail "$operation accepted $invalid_record $owner_record"
			fi
			case "$invalid_record" in
			malformed) [ "$(cat "$owner_record")" = "invalid owner" ] ;;
			symlink) [ -L "$owner_record" ] ;;
			unreadable) cmp -s -- "$test_dir/owner-original" "$owner_record" ;;
			esac || fail "$operation discarded $invalid_record $owner_record"
			[ ! -e "$runtime_dir/fixture-module" ] || fail "$operation acquired a module"
		done
		case "$owner_record" in
		"$service_pid_file") expected_status='^service:[[:space:]]+unknown' ;;
		"$apectl_pid_file") expected_status='^apectl:[[:space:]]+unknown' ;;
		*) expected_status= ;;
		esac
		if [ -n "$expected_status" ]; then
			TUX_LAUNCHER_TEST_FAULT=$fault "$test_dir/transaction-launcher" status \
				> "$test_dir/transaction-status.log"
			if ! grep -Eq "$expected_status" "$test_dir/transaction-status.log"; then
				cat "$test_dir/transaction-status.log" >&2
				fail "status did not report unknown ownership for $invalid_record $owner_record"
			fi
		fi
		rm -- "$owner_record"
	done
done
TUX_LAUNCHER_TEST_FAULT=module-inspection "$test_dir/transaction-launcher" status \
	> "$test_dir/transaction-status.log"
grep -Fq 'host module: unknown' "$test_dir/transaction-status.log" ||
	fail "status did not report unknown module state"
rm -f -- "$state_file" "$last_status_file" "$runtime_dir/module-acquired"

# A malformed exit must never stand in for reset evidence. The first four
# fields alone were a valid legacy exit, so check that case with a loaded KMD.
for fault in bad-token bad-status extra-line partial-line symlink unreadable legacy unknown pending; do
	rm -f -- "$last_status_file" "$reset_pending_file" "$runtime_dir/reset-attempted" \
		"$runtime_dir/module-stage"
	printf 'now\n1\nreset-unconfirmed\n42\n' > "$test_dir/exit-record"
	injection=none
	case "$fault" in
	bad-token) printf 'unrecognized\n' >> "$test_dir/exit-record" ;;
	bad-status) printf 'now\n256\nreset-unconfirmed\n42\nconfirmed\n' > "$test_dir/exit-record" ;;
	extra-line) printf 'confirmed\ntrailing data\n' >> "$test_dir/exit-record" ;;
	partial-line) printf 'confirmed' >> "$test_dir/exit-record" ;;
	unknown) printf 'unknown\n' >> "$test_dir/exit-record" ;;
	symlink) ln -s "$test_dir/exit-record" "$last_status_file" ;;
	unreadable) injection=exit-read; printf 'confirmed\n' >> "$test_dir/exit-record" ;;
	pending) printf 'confirmed\n' >> "$test_dir/exit-record"; : > "$reset_pending_file" ;;
	esac
	[ "$fault" = symlink ] || cp -- "$test_dir/exit-record" "$last_status_file"
	if [ "$fault" = legacy ]; then : > "$runtime_dir/fixture-module"; fi
	TUX_LAUNCHER_TEST_FAULT=$injection "$test_dir/transaction-launcher" status \
		> "$test_dir/exit-status.out"
	if TUX_LAUNCHER_TEST_FAULT=$injection "$test_dir/transaction-launcher" start \
		> "$test_dir/rejected-start.out" 2>&1; then
		fail "start accepted $fault reset evidence"
	fi
	[ ! -e "$runtime_dir/module-stage" ] || fail "start reached module acquisition with $fault reset evidence"
	: > "$runtime_dir/fixture-module"
	printf 'ape_linux_host\n' > "$module_owner_file"
	case "$fault" in
	legacy|unknown|pending) injection=reset-failed ;;
	*) grep -Fq 'last reset:  unknown (invalid exit record)' "$test_dir/exit-status.out" ||
		fail "status accepted $fault reset evidence" ;;
	esac
	if TUX_LAUNCHER_TEST_FAULT=$injection "$test_dir/transaction-launcher" stop \
		> "$test_dir/rejected-stop.out" 2>&1; then
		fail "stop accepted $fault reset evidence"
	fi
	[ -f "$runtime_dir/fixture-module" ] || fail "stop unloaded the module with $fault reset evidence"
	[ -f "$module_owner_file" ] || fail "stop lost the module ownership record"
	cmp -s -- "$test_dir/exit-record" "$last_status_file" ||
		fail "stop rewrote the $fault exit record"
	case "$fault" in
	legacy|unknown|pending)
		[ -f "$runtime_dir/reset-attempted" ] || fail "stop skipped $fault reset recovery"
		TUX_LAUNCHER_TEST_FAULT=none "$test_dir/transaction-launcher" stop \
			> "$test_dir/recovered-stop.out" 2>&1 || fail "$fault reset recovery failed"
		[ ! -e "$reset_pending_file" ] || fail "successful recovery kept reset pending"
		[ ! -e "$module_owner_file" ] || fail "successful recovery kept module ownership"
		[ "$(printf '%s\n' "$(last_status_snapshot)" | sed -n '5p')" = confirmed ] ||
			fail "successful recovery did not publish confirmed reset"
		;;
	*) [ ! -e "$runtime_dir/reset-attempted" ] || fail "stop acted on $fault exit record" ;;
	esac
	rm -f -- "$module_owner_file" "$runtime_dir/fixture-module"
done
rm -f -- "$last_status_file" "$reset_pending_file"

# A legacy record left by an unloaded module is safe to keep across upgrade.
printf 'now\n0\nrequested-stop\n42\n' > "$last_status_file"
rm -f -- "$runtime_dir/reset-attempted"
TUX_LAUNCHER_TEST_FAULT=none "$test_dir/transaction-launcher" stop >/dev/null ||
	fail "legacy exit with no loaded module blocked idempotent stop"
[ ! -e "$runtime_dir/reset-attempted" ] || fail "legacy exit required confirmation without a module"
rm -f -- "$last_status_file"

# A failed terminal publication can leave an older confirmed exit in place.
# The pending marker must survive independently of that historical record.
exit_result=0
(
	printf 'now\n0\nrequested-stop\n42\nconfirmed\n' > "$last_status_file"
	: > "$reset_pending_file"
	(exit 37) &
	apectl_pid=$!
	matches_helper() { return 1; }
	worker_reset_confirmed() { return 1; }
	confirm_ape_reset() { return 1; }
	mv() { return 1; }
	service_cleanup
) > "$test_dir/failed-exit-publication.out" 2>&1 || exit_result=$?
[ "$exit_result" -eq 37 ] || fail "failed exit publication lost the primary worker failure"
grep -Fq 'Could not publish the APE service exit record' "$test_dir/failed-exit-publication.out" ||
	fail "terminal exit publication failure was not reported"
[ -f "$reset_pending_file" ] || fail "failed exit publication lost reset uncertainty"
[ "$(reset_recovery_state)" = unknown ] || fail "older exit overrode pending reset"
if service_exit_reset_confirmed 42 100; then fail "accepted an older confirmed exit while reset is pending"; fi
rm -f -- "$last_status_file" "$reset_pending_file"

# Once teardown is in progress, further catchable signals must not interrupt
# the last ownership update or its result publication.
sh -c '
	. "$1/launcher.sh"
	stop_control() {
		: > "$runtime_dir/teardown-entered"
		for _ in $(seq 100); do
			[ ! -f "$runtime_dir/teardown-finish" ] || return 0
			sleep 0.02
		done
		return 1
	}
	service_cleanup
' "$0" "$test_dir" > "$test_dir/repeated-cancellation.out" 2>&1 &
cleanup_pid=$!
for _ in $(seq 100); do
	[ ! -f "$runtime_dir/teardown-entered" ] || break
	sleep 0.02
done
[ -f "$runtime_dir/teardown-entered" ] || fail "teardown did not reach the controlled boundary"
cleanup_start=$(process_start_time "$cleanup_pid")
kill -TERM "$cleanup_pid"
kill -HUP "$cleanup_pid"
: > "$runtime_dir/teardown-finish"
wait "$cleanup_pid" || fail "repeated cancellation interrupted teardown"
service_exit_succeeded "$cleanup_pid" "$cleanup_start" || fail "repeated cancellation lost teardown evidence"
rm -f -- "$last_status_file"

# A helper that dies before opening its FIFO cannot authorize boot.
(
	control_loop() { return 1; }
	apectl_pid=$$
	if start_control; then fail "dead helper authorized startup"; fi
	wait "$control_pid" 2>/dev/null || true
	rm -f -- "$control_fifo" "$control_owner_file"
)

if (
	mkfifo() { return 1; }
	control_loop() { :; }
	start_control
); then
	fail "failed FIFO creation was accepted during startup"
fi

(
	control_pid=51
	control_start=100
	: > "$control_fifo"
	process_start_time() { return 2; }
	kill() { fail "signalled control helper without confirmed ownership"; }
	if stop_control "$control_pid" "$control_start" "$control_owner_file" "$control_fifo" "$control_ready_file"; then
		fail "control cleanup accepted failed inspection"
	fi
	[ -f "$control_fifo" ] || fail "control cleanup removed its endpoint"
	[ "$(cat "$control_owner_file")" = "51 100" ] ||
		fail "control cleanup did not preserve the original identity"
	process_start_time() { printf '101\n'; }
	stop_control "$control_pid" "$control_start" "$control_owner_file" "$control_fifo" "$control_ready_file" || fail "control cleanup rejected confirmed PID reuse"
	[ ! -e "$control_owner_file" ] || fail "control cleanup retained a stale record"
)

mkfifo "$control_fifo"
if request_control stop > "$test_dir/control.out" 2>&1; then
	fail "stop was delivered to a FIFO without a reader"
fi
grep -Fq 'could not deliver APE lifecycle request: stop' "$test_dir/control.out"
cat "$control_fifo" > "$test_dir/control-request" &
reader=$!
if ! request_control reboot; then
	kill "$reader" 2>/dev/null || true
	fail "control request was not delivered to the live reader"
fi
wait "$reader"
[ "$(cat "$test_dir/control-request")" = reboot ] || fail "wrong control request"
rm "$control_fifo"

# Control teardown retires only the endpoints supplied by its caller.
(
	fixture_fifo=$test_dir/owned.control
	fixture_ready=$test_dir/owned.ready
	fixture_owner=$test_dir/owned.control-owner
	mkfifo "$fixture_fifo"
	: > "$fixture_ready"
	: > "$fixture_owner"
	: > "$control_ready_file"
	stop_control '' '' "$fixture_owner" "$fixture_fifo" "$fixture_ready"
	for fixture_path in "$fixture_fifo" "$fixture_ready" "$fixture_owner"; do
		[ ! -e "$fixture_path" ] || fail "control teardown did not retire a supplied path"
	done
	[ -f "$control_ready_file" ] || fail "control teardown retired another instance's readiness"
	rm -f -- "$control_ready_file"
)

# Verify failed helper startup and the distinction between absent and unknown.
(
	unfsd=$test_dir/fake-unfsd
	printf '#!/bin/sh\nexit 0\n' > "$unfsd"
	chmod +x "$unfsd"
	require_file() { test -f "$1"; }
	python3() { return 1; }
	sleep() { :; }
	if start_nfs_share "$test_dir" "$(id -un)" share; then
		fail "an immediately exiting UNFS3 process was accepted"
	fi
	[ -f "$nfs_exports_file" ] || fail "startup failure lost export evidence"
	stop_nfs_share "$nfs_pid" "$nfs_start" "$nfs_owner_file" "$nfs_server_owner_file" "$nfs_exports_file" || fail "confirmed absent NFS wrapper did not clean up"
	[ ! -e "$nfs_exports_file" ] || fail "confirmed absence left an export file"
)
(
	printf '39 45\n' > "$nfs_server_owner_file"
	: > "$nfs_exports_file"
	process_start_time() { return 2; }
	if stop_nfs_share "$nfs_pid" "$nfs_start" "$nfs_owner_file" "$nfs_server_owner_file" "$nfs_exports_file"; then
		fail "unknown NFS ownership was treated as absent"
	fi
	if [ ! -f "$nfs_server_owner_file" ] || [ ! -f "$nfs_exports_file" ]; then
		fail "unknown NFS ownership lost its records"
	fi
	process_start_time() { printf '45\n'; }
	if stop_nfs_share "$nfs_pid" "$nfs_start" "$nfs_owner_file" "$nfs_server_owner_file" "$nfs_exports_file"; then
		fail "live NFS server was treated as absent"
	fi
	process_start_time() { printf '46\n'; }
	stop_nfs_share "$nfs_pid" "$nfs_start" "$nfs_owner_file" "$nfs_server_owner_file" "$nfs_exports_file" || fail "reused PID held ownership of the old NFS server"
	if [ -e "$nfs_server_owner_file" ] || [ -e "$nfs_exports_file" ]; then
		fail "confirmed absence left NFS records behind"
	fi
)

# Teardown consumes the supplied instance record paths.
(
	fixture_export=$test_dir/owned.exports
	fixture_owner=$test_dir/owned.nfs
	fixture_legacy=$test_dir/owned.legacy
	: > "$fixture_export"
	printf '39 45\n' > "$fixture_owner"
	: > "$nfs_exports_file"
	process_start_time() { printf '46\n'; }
	stop_nfs_share '' '' "$fixture_owner" "$fixture_legacy" "$fixture_export"
	if [ -e "$fixture_export" ] || [ -e "$fixture_owner" ]; then
		fail "teardown did not use the supplied NFS paths"
	fi
	[ -f "$nfs_exports_file" ] || fail "teardown removed a different instance's export"
	rm -f -- "$nfs_exports_file"
)


publish_worker()
{
	printf 'version=1\npid=%s\nstate=%s\ngeneration=%s\nreason=\n' \
		"${3:-42}" "$1" "$2" > "$worker_status_file.tmp"
	mv "$worker_status_file.tmp" "$worker_status_file"
}

# Fixed process identities and no access to the real device or service.
service_pid() { printf '41\n'; }
apectl_pid() { printf '42\n'; }
process_is_apectl() { return 1; }
stop_screen() { :; }

publish_worker running 2
printf '41\n' > "$ready_file"
startup_ready 41 || fail "own running service was not accepted"
if (
	id() { printf '0\n'; }
	start_guest
) >"$test_dir/repeated-start.out" 2>&1; then
	fail "duplicate start reported success"
fi
grep -Fq 'APE service already exists (PID 41)' "$test_dir/repeated-start.out"
printf 'last successful configuration\n' > "$state_file"
if (
	mv() { return 1; }
	write_state "new configuration"
); then
	fail "failed configuration replacement reported success"
fi
[ "$(cat "$state_file")" = "last successful configuration" ] ||
	fail "failed configuration replacement lost the previous state"
(
	stop_guest() { : > "$test_dir/restart-stopped"; }
	start_guest() { printf '%s\n' "$@" > "$test_dir/restart-policy"; }
	sleep() { :; }
	preflight_start() { [ "$ram_size" != bad-ram ]; }
	state_time=2026-12-08T00:00:00+0200

	for fault in truncated invalid-nat invalid-ram invalid-uplink; do
		case "$fault" in
		truncated) printf 'buildroot\n' ;;
		invalid-nat) printf '%s\n' buildroot /image tap0 bogus '' 256M "$state_time" ;;
		invalid-ram) printf '%s\n' buildroot /image tap0 0 '' bad-ram "$state_time" ;;
		invalid-uplink) printf '%s\n' buildroot /image tap0 1 eth+0 256M "$state_time" ;;
		esac > "$state_file"
		if restart_guest 2>/dev/null; then fail "restart accepted $fault policy"; fi
		[ ! -e "$test_dir/restart-stopped" ] || fail "restart stopped the guest for $fault policy"
	done
	printf '%s\n' buildroot /image tap0 1 eth0 192M "$state_time" > "$state_file"
	restart_guest || fail "restart rejected the seven-line legacy policy"
	[ "$(sed -n '6p' "$test_dir/restart-policy")" = "$default_a9_rate" ] ||
		fail "legacy restart did not apply the historical clock default"
	rm -f -- "$test_dir/restart-stopped"
	write_state buildroot /image tap0 1 eth0 192M 422400000 inherited auto /share ''
	restart_guest || fail "restart rejected the current policy"
	[ -f "$test_dir/restart-stopped" ] || fail "valid restart did not stop the old guest"
	[ "$(sed -n '9p' "$test_dir/restart-policy")" = /share ] ||
		fail "current restart did not replay the share"
)
# Sourced launcher functions set and read the policy inside this fixture.
# shellcheck disable=SC2030,SC2031
(
	# Run the real CLI normalization, saved decoder and image preflight.
	# Substitute the image checker, guest launch and guest stop at their boundaries.
	project_dir=$test_dir/policy-project
	monitor=$project_dir/monitor
	kernel=$project_dir/kernel
	dtb=$project_dir/dtb
	module=$project_dir/module
	unfsd=$project_dir/unfsd
	buildroot_rootfs=$project_dir/buildroot
	diagnostic_rootfs=$project_dir/diagnostic
	nfsroot_rootfs=$project_dir/recovery
	ubuntu_rootfs=$project_dir/ubuntu
	export_dir=$project_dir/export
	custom_image=$project_dir/custom
	mkdir -p "$project_dir/build/host/tools" "$ubuntu_rootfs" "$export_dir"
	ln -s "$export_dir" "$project_dir/export-alias"
	newline='
'
	mkdir -- "$export_dir$newline" "$ubuntu_rootfs$newline"
	ln -s -- "$export_dir$newline" "$project_dir/newline-export"
	ln -s -- "$ubuntu_rootfs$newline" "$project_dir/newline-ubuntu"
	touch "$monitor" "$kernel" "$dtb" "$module" "$unfsd" "$buildroot_rootfs" \
		"$diagnostic_rootfs" "$nfsroot_rootfs" "$custom_image"
	cat > "$project_dir/build/host/tools/apectl" <<'EOF'
#!/bin/sh
[ "$1" = check-image ] && [ "$2" = --ram-size ] && [ "$3" != bad-ram ]
EOF
	chmod +x "$project_dir/build/host/tools/apectl"
	id() { if [ "$*" = -u ]; then printf '0\n'; else command id "$@"; fi; }
	service_pid() { return 1; }
	sleep() { :; }
	stop_guest() { : > "$test_dir/policy-stopped"; }
	launch_start_request() {
		state_file=$test_dir/policy-launched write_state "$rootfs_spec" "$rootfs" "$tap_name" \
			"$nat_requested" "$uplink_requested" "$ram_size" "$a9_rate" "$ape_rate" \
			"$emc_floor" "$share_path" "$nfs_root_path"
	}
	for policy in buildroot private share share-alias nfs-root ubuntu diagnostic custom normalized legacy-ram timer-max \
		newline-share newline-nfs-root newline-ubuntu-root \
		no-ubuntu-network dual-export diagnostic-root custom-root disabled-nat-uplink \
		invalid-ram missing-export zero-a9 zero-ape odd-a9 large-timer overflow-ape overflow-emc \
		wrong-a9-mode wrong-ape-mode wrong-emc-mode signed-rate spaced-rate hex-rate suffixed-rate; do
		profile=buildroot tap=$default_tap nat=1 uplink='' ram=$default_ram_size
		a9=max ape=$default_ape_rate emc=auto share='' nfs_root=
		ubuntu_rootfs=$project_dir/ubuntu
		set -- buildroot
		accepted=1
		case "$policy" in
		buildroot) ;;
		private) tap='' nat=0; set -- --no-network buildroot ;;
		share) share=$export_dir; set -- --share "$share" buildroot ;;
		share-alias) share=$project_dir/export-alias; set -- --share "$share" buildroot ;;
		nfs-root) nfs_root=$export_dir; set -- --nfs-root "$nfs_root" buildroot ;;
		ubuntu) profile=ubuntu nfs_root=$ubuntu_rootfs; set -- ubuntu ;;
		diagnostic) profile=diagnostic tap='' nat=0; set -- diagnostic ;;
		custom) profile=$custom_image tap='' nat=0; set -- "$custom_image" ;;
		newline-share)
			accepted=0 share=$project_dir/newline-export; set -- --share "$share" buildroot ;;
		newline-nfs-root)
			accepted=0 nfs_root=$project_dir/newline-export; set -- --nfs-root "$nfs_root" buildroot ;;
		newline-ubuntu-root)
			accepted=0 profile=ubuntu ubuntu_rootfs=$project_dir/newline-ubuntu
			nfs_root=$ubuntu_rootfs; set -- ubuntu ;;
		normalized)
			a9=0422400000 ape=0408000000 emc=000
			set -- --a9-rate "$a9" --ape-rate "$ape" --emc-floor "$emc" buildroot ;;
		legacy-ram) ram=010M; set -- --ram-size "$ram" buildroot ;;
		timer-max) a9=8589934590; set -- --a9-rate "$a9" buildroot ;;
		no-ubuntu-network)
			accepted=0 profile=ubuntu tap='' nat=0 nfs_root=$ubuntu_rootfs
			set -- --no-network ubuntu ;;
		dual-export)
			accepted=0 share=$export_dir nfs_root=$export_dir
			set -- --share "$share" --nfs-root "$nfs_root" buildroot ;;
		diagnostic-root|custom-root)
			accepted=0 nat=0 nfs_root=$export_dir profile=diagnostic
			[ "$policy" = diagnostic-root ] || profile=$custom_image
			set -- --nfs-root "$nfs_root" "$profile" ;;
		disabled-nat-uplink)
			accepted=0 nat=0 uplink=eth0; set -- --no-nat --uplink "$uplink" buildroot ;;
		invalid-ram) accepted=0 ram=bad-ram; set -- --ram-size "$ram" buildroot ;;
		signed-rate|spaced-rate|hex-rate|suffixed-rate)
			accepted=0
			case "$policy" in
			signed-rate) a9=+422400000 ;; spaced-rate) a9=' 422400000' ;;
			hex-rate) a9=0x10000000 ;; suffixed-rate) a9=422M ;;
			esac
			set -- --a9-rate "$a9" buildroot ;;
		missing-export)
			accepted=0 share=$project_dir/missing; set -- --share "$share" buildroot ;;
		zero-a9|odd-a9|large-timer|wrong-a9-mode)
			accepted=0
			case "$policy" in
			zero-a9) a9=000 ;; odd-a9) a9=422400001 ;;
			large-timer) a9=8589934592 ;; wrong-a9-mode) a9=inherited ;;
			esac
			set -- --a9-rate "$a9" buildroot ;;
		zero-ape|overflow-ape|wrong-ape-mode)
			accepted=0
			case "$policy" in
			zero-ape) ape=000 ;; overflow-ape) ape=18446744073709551616 ;;
			wrong-ape-mode) ape=max ;;
			esac
			set -- --ape-rate "$ape" buildroot ;;
		overflow-emc|wrong-emc-mode)
			accepted=0 emc=18446744073709551616
			[ "$policy" = overflow-emc ] || emc=max
			set -- --emc-floor "$emc" buildroot ;;
		esac
		rm -f -- "$test_dir/policy-launched" "$test_dir/policy-stopped"
		cli_result=0
		(parse_start "$@") > "$test_dir/policy-cli.out" 2>&1 || cli_result=$?
		if [ "$accepted" -eq 1 ]; then
			[ "$cli_result" -eq 0 ] || fail "public start rejected $policy"
			mv -fT -- "$test_dir/policy-launched" "$test_dir/policy-cli-record"
		else
			if [ "$cli_result" -eq 0 ] || [ -e "$test_dir/policy-launched" ]; then
				fail "public start accepted $policy"
			fi
		fi
		write_state "$profile" "$(resolve_rootfs "$profile" "$nfs_root")" "$tap" "$nat" \
			"$uplink" "$ram" "$a9" "$ape" "$emc" "$share" "$nfs_root"
		restart_result=0
		(restart_guest) > "$test_dir/policy-restart.out" 2>&1 || restart_result=$?
		if [ "$accepted" -eq 1 ]; then
			if [ "$restart_result" -ne 0 ] || [ ! -e "$test_dir/policy-stopped" ]; then
				fail "saved-policy restart rejected $policy"
			fi
			head -n 11 "$test_dir/policy-cli-record" > "$test_dir/policy-cli-fields"
			head -n 11 "$test_dir/policy-launched" > "$test_dir/policy-restart-fields"
			cmp -s "$test_dir/policy-cli-fields" "$test_dir/policy-restart-fields" ||
				fail "public start and restart normalized $policy differently"
			if [ "$policy" = normalized ]; then
				[ "$(sed -n '7,9p' "$test_dir/policy-launched")" = \
					"$(printf '422400000\n408000000\n0')" ] || fail "noncanonical clock values survived preflight"
			fi
			if [ "$policy" = legacy-ram ]; then
				[ "$(sed -n '6p' "$test_dir/policy-launched")" = "$ram" ] ||
					fail "launcher changed the size token before apectl could parse it"
			fi
			if [ "$policy" = share-alias ]; then
				[ "$(sed -n '10p' "$test_dir/policy-launched")" = "$export_dir" ] ||
					fail "noncanonical export path survived preflight"
			fi
		else
			if [ "$restart_result" -eq 0 ] || [ -e "$test_dir/policy-stopped" ] ||
			   [ -e "$test_dir/policy-launched" ]; then
				fail "invalid $policy reached restart or stop"
			fi
			case "$policy" in
			newline-*)
				grep -Fq 'NFS export paths may not contain newlines' "$test_dir/policy-cli.out" ||
					fail "$policy did not reject the resolved CLI path"
				grep -Fq 'NFS export paths may not contain newlines' "$test_dir/policy-restart.out" ||
					fail "$policy did not reject the resolved restart path" ;;
			esac
		fi
	done
	for ubuntu_export in '' "$export_dir"; do
		write_state ubuntu '' "$default_tap" 1 '' "$default_ram_size" max inherited auto '' "$ubuntu_export"
		if (restart_guest) > "$test_dir/policy-restart.out" 2>&1; then
			fail "restart accepted a missing or substituted Ubuntu root"
		fi
		[ ! -e "$test_dir/policy-stopped" ] || fail "invalid Ubuntu root stopped the service"
	done
	ubuntu_rootfs=$project_dir/newline-ubuntu
	write_state ubuntu '' "$default_tap" 1 '' "$default_ram_size" max inherited auto '' "$project_dir/ubuntu"
	if (restart_guest) > "$test_dir/policy-restart.out" 2>&1; then
		fail "restart accepted a sibling of the prepared Ubuntu root"
	fi
	grep -Fq 'NFS export paths may not contain newlines' "$test_dir/policy-restart.out" ||
		fail "restart did not reject the resolved prepared path"
	[ ! -e "$test_dir/policy-stopped" ] || fail "substituted Ubuntu root stopped the service"
	rm -f -- "$state_file"
)
if startup_ready 99; then
	fail "another launch's readiness was accepted"
fi
publish_worker monitor-ready 2
if startup_ready 41; then
	fail "monitor-ready was accepted as running"
fi
publish_worker running 0
if startup_ready 41; then
	fail "running worker with generation zero was accepted"
fi
publish_worker running '2=extra'
if startup_ready 41; then
	fail "malformed generation was accepted"
fi

for extra in version=1 pid=42 state=running generation=2; do
	publish_worker running 2
	printf '%s\n' "$extra" >> "$worker_status_file"
	if worker_status_snapshot 42; then
		fail "duplicate status field was accepted: $extra"
	fi
done
for invalid in 4294967296 01 -1; do
	publish_worker running "$invalid"
	if worker_status_snapshot 42; then
		fail "invalid generation was accepted: $invalid"
	fi
done

request_control()
{
	if [ "$1" = reboot ]; then
		publish_worker monitor-ready "$next_generation"
	fi
}

sleep()
{
	printf 'waited\n' > "$test_dir/reboot-waited"
	publish_worker "$next_state" "$next_generation"
}

publish_worker running 2
next_state=running
next_generation=3
reboot_guest > "$test_dir/reboot.out" || fail "running reboot did not complete"
[ -f "$test_dir/reboot-waited" ] || fail "reboot returned at monitor-ready"
grep -Fq 'A9 reboot complete (generation 3)' "$test_dir/reboot.out"

publish_worker running 2
next_state=failed
if reboot_guest > "$test_dir/reboot.out" 2>&1; then
	fail "failed generation was reported as a successful reboot"
fi
publish_worker running 4294967295
next_state=running
next_generation=1
reboot_guest > "$test_dir/reboot.out" || fail "wrapped generation did not complete"
grep -Fq 'A9 reboot complete (generation 1)' "$test_dir/reboot.out"

publish_worker running 3 99
if worker_status_snapshot 42; then
	fail "another worker's record was accepted"
fi

missing_nat_rule()
{
	echo 'iptables: Bad rule (does a matching rule exist in that chain?).' >&2
	return 1
}

# Each subshell checks only the ownership changed by its own fixture.
# Exercise the real setup and rollback with a pre-existing outbound rule.
# The forwarding sysctl is already enabled. No host files or rules are changed.
# shellcheck disable=SC2030,SC2031
for fail_at in 1 2 3; do
	(
		cat() {
			if [ "$1" = "$test_dir/ip_forward" ]; then
				printf '1\n'
			else
				command cat "$@"
			fi
		}
		ip() { return 0; }
		added=0
		recorded=0
		deleted=0
		iptables() {
			case " $* " in
			*" -C "*" -i testtap "*) return 0 ;;
			*" -S "*) printf '%s\n' "-P $5 ACCEPT" ;;
			*" -C "*) missing_nat_rule ;;
			*" -I "*|*" -A "*)
				added=$((added + 1))
				[ "$fail_at" -ne "$added" ]
				;;
			*" -D "*" -i testtap "*) fail "deleted pre-existing outbound rule" ;;
			*" -D "*) deleted=$((deleted + 1)); return 0 ;;
			*) return 1 ;;
			esac
		}
		record_nat_cleanup() {
			recorded=$((recorded + 1))
			# The third scenario fails recording the last successful change.
			[ "$fail_at" -ne 3 ] || [ "$recorded" -ne 2 ]
		}
		if configure_nat testtap testuplink; then
			fail "NAT setup ignored injected failure $fail_at"
		fi
		[ "$deleted" -eq "$((fail_at - 1))" ] ||
			fail "NAT rollback did not reverse every owned rule for failure $fail_at"
		[ "$nat_forward_out_added:$nat_forward_in_added:$nat_masquerade_added:$ip_forward_changed" = 0:0:0:0 ] ||
			fail "successful rollback retained ownership"
	) || exit 1
done

# Redirect forwarding changes to a fixture, including failed writes.
# shellcheck disable=SC2030,SC2031
(
	ip() { return 0; }
	iptables() { return 0; }
	printf '0\n' > "$test_dir/ip_forward"
	record_nat_cleanup() {
		[ "$(cat "$test_dir/ip_forward")" = 1 ] || fail "forwarding was not enabled"
		return 1
	}
	if configure_nat testtap testuplink; then
		fail "forwarding ownership record failure was ignored"
	fi
	[ "$(cat "$test_dir/ip_forward"):$ip_forward_changed" = 0:0 ] ||
		fail "failed ownership record did not restore forwarding"

)

(
	ip() { return 0; }
	iptables() { return 0; }
	mv "$test_dir/ip_forward" "$test_dir/forwarding.saved"
	mkdir "$test_dir/ip_forward"
	cat() {
		if [ "$1" = "$test_dir/ip_forward" ] && [ -d "$1" ]; then
			printf '0\n'
		else
			command cat "$@"
		fi
	}
	if configure_nat testtap testuplink 2>/dev/null; then
		fail "failed forwarding enable was accepted"
	fi
	# shellcheck disable=SC2031
	[ "$ip_forward_changed" = 0 ] || fail "claimed ownership of failed write"

	ip_forward_changed=1
	nat_tap=testtap
	nat_uplink=testuplink
	if cleanup_live_nat 2>/dev/null; then
		fail "failed forwarding restoration was accepted"
	fi
	[ -s "$nat_cleanup_file" ] || fail "lost forwarding ownership on failure"
	rmdir "$test_dir/ip_forward"
	mv "$test_dir/forwarding.saved" "$test_dir/ip_forward"
	printf '1\n' > "$test_dir/ip_forward"
	cleanup_live_nat || fail "retry of forwarding restore failed"
	[ "$(cat "$test_dir/ip_forward")" = 0 ] || fail "forwarding remained enabled"
	[ ! -e "$nat_cleanup_file" ] || fail "retry retained forwarding record"
)

# A failed rule inspection must not create a rule on the affected chain.
(
	printf '1\n' > "$test_dir/ip_forward"
	ip() { return 0; }
	iptables() {
		case " $* " in
		*" -I "*|*" -A "*) fail "mutated rules after failed inspection" ;;
		*" -C "*|*" -S "*) return 1 ;;
		esac
	}
	nat_result=0
	configure_nat testtap testuplink 2>/dev/null || nat_result=$?
	[ "$nat_result" -eq 1 ] || fail "unreadable chain reported successful NAT"
	[ ! -e "$nat_cleanup_file" ] || fail "unreadable chain acquired ownership"
)

# A readable chain does not turn a failed check into a confirmed non-match.
(
	iptables() {
		case " $* " in
		*" -C "*) echo 'iptables: temporary inspection failure' >&2; return 1 ;;
		*" -S "*) printf '%s\n' "-P $5 ACCEPT" ;;
		esac
	}
	nat_rule_state filter FORWARD -j ACCEPT 2>/dev/null && fail "failed check succeeded"
	[ "$?" -eq 2 ] || fail "failed check against a readable chain reported absence"
)

# Legacy iptables uses an ambiguous diagnostic, even for an absent rule.
(
	iptables() {
		case " $* " in
		*" -C "*) echo 'iptables: No chain/target/match by that name.' >&2; return 1 ;;
		*" -S "*) printf '%s\n' '-P FORWARD ACCEPT' \
			'-A FORWARD -d 192.168.77.0/30 -i wan -o tap -m conntrack --ctstate ESTABLISHED,RELATED -m comment --comment "tuxonape" -j ACCEPT' ;;
		esac
	}
	nat_rule_state filter FORWARD -i wan -o tap -d 192.168.77.0/30 \
		-m conntrack --ctstate RELATED,ESTABLISHED -m comment --comment tuxonape -j ACCEPT ||
		fail "legacy check duplicated an already listed rule"
	nat_rule_state filter FORWARD -j DROP && fail "legacy check found an absent rule"
	[ "$?" -eq 1 ] || fail "legacy listing did not establish absence"
)

for listing in '' '-P OUTPUT ACCEPT' '-P FORWARD ACCEPT trailing' +	'-A FORWARD -j DROP' "$(printf '%s\n' '-P FORWARD ACCEPT' 'truncated record')"; do
	(
		iptables() {
			case " $* " in
			*" -C "*) missing_nat_rule ;;
			*" -S "*) printf '%s\n' "$listing" ;;
			esac
		}
		if nat_rule_state filter FORWARD -j ACCEPT; then
			fail "malformed listing confirmed a rule"
		elif [ "$?" -ne 2 ]; then
			fail "malformed listing confirmed absence"
		fi
	)
done


# Stopped-instance recovery passes recorded ownership independently of live
# ownership and current startup policy.
# shellcheck disable=SC2030,SC2031
(
	tap_name=policytap
	uplink_requested=policyuplink
	nat_tap=ownedtap
	nat_uplink=ownedwan
	nat_forward_in_added=1
	remove_nat_rule() {
		case "$*" in
		"nat POSTROUTING -s $ape_subnet -o recoveredwan "*) ;;
		"filter FORWARD -i recoveredtap -o recoveredwan "*) ;;
		*) fail "NAT recovery removed a rule outside the recorded ownership" ;;
		esac
		printf '%s\n' "$*" >> "$test_dir/recovered-rules"
	}
	printf '%s\n' recoveredtap recoveredwan 1 0 1 0 > "$nat_cleanup_file"
	recover_nat_cleanup || fail "valid NAT recovery record rejected"
	[ "$(wc -l < "$test_dir/recovered-rules")" -eq 2 ] || fail "did not retire both recorded rules"
	[ "$tap_name:$uplink_requested:$nat_tap:$nat_uplink:$nat_forward_in_added" = policytap:policyuplink:ownedtap:ownedwan:1 ] ||
		fail "NAT recovery overwrote live ownership or startup policy"
	printf '%s\n' wrongtap wrongwan 0 invalid 0 0 > "$nat_cleanup_file"
	if recover_nat_cleanup; then fail "malformed NAT ownership accepted"; fi
	[ "$(wc -l < "$test_dir/recovered-rules")" -eq 2 ] ||
		fail "malformed record authorized cleanup"
	rm -f -- "$nat_cleanup_file"
)

# Exercise all four acquisition boundaries for forwarding and each rule.
# shellcheck disable=SC2030,SC2031
for stage in forwarding outbound inbound masquerade; do
	for fault in before cancelled record cleanup; do
		(
			retrying=0
			ip() { return 0; }
			nat_rule_state() { return 1; }
			mutation() {
				[ "$1" = "$stage" ] || return 0
				case "$fault" in
				before) return 1 ;;
				cancelled) service_stop_signal ;;
				esac
			}
			printf() {
				if [ "$#" -eq 1 ]; then
					case "$1" in
					'1\n')
						if ! mutation forwarding; then
							command printf '0\n' > "$test_dir/ip_forward"
							return 1
						fi ;;
					'0\n')
						if [ "$stage:$fault:$retrying" = forwarding:cleanup:0 ]; then
							command printf '1\n' > "$test_dir/ip_forward"
							return 1
						fi ;;
					esac
				fi
				command printf "$@"
			}
			iptables() {
				case " $* " in
				*" -I FORWARD 1 -i testtap "*) mutation outbound ;;
				*" -I FORWARD 1 -i testuplink "*) mutation inbound ;;
				*" -A POSTROUTING "*) mutation masquerade ;;
				*) return 1 ;;
				esac
			}
			remove_nat_rule() {
				case "$1:$2:$3:$4" in
				nat:POSTROUTING:*) deleting=masquerade ;;
				filter:FORWARD:-i:testtap) deleting=outbound ;;
				filter:FORWARD:-i:testuplink) deleting=inbound ;;
				*) return 1 ;;
				esac
				[ "$fault:$retrying" != cleanup:0 ] || [ "$stage" != "$deleting" ]
			}
			record_attempt=0
			mv() {
				if [ "$fault" = record ]; then
					record_attempt=$((record_attempt + 1))
					case "$stage:$record_attempt" in
					forwarding:1|outbound:2|inbound:3|masquerade:4) return 1 ;;
					esac
				fi
				command mv "$@"
			}
			command printf '0\n' > "$test_dir/ip_forward"
			ip_forward_changed=0
			if [ "$fault" = cancelled ]; then
				trap 'if [ -z "$(validated_nat_cleanup)" ] ||
					[ "$acquisition_phase:$ip_forward_changed:$nat_forward_out_added:$nat_forward_in_added:$nat_masquerade_added" != stopping:1:1:1:1 ]; then
					fail "cancelled NAT $stage setup lost ownership"
				fi
				printf "%s\n" "$stage" > "$test_dir/nat-cancelled"' EXIT
				configure_nat testtap testuplink
				trap - EXIT
				fail "pending NAT $stage cancellation was ignored"
			elif [ "$fault" = cleanup ]; then
				configure_nat testtap testuplink || fail "could not set up NAT cleanup fixture"
				if cleanup_live_nat; then fail "lost NAT $stage cleanup failure"; fi
				validated_nat_cleanup >/dev/null || fail "lost NAT $stage recovery record"
				case "$stage" in
				forwarding) [ "$ip_forward_changed" -eq 1 ] ;;
				outbound) [ "$nat_forward_out_added" -eq 1 ] ;;
				inbound) [ "$nat_forward_in_added" -eq 1 ] ;;
				masquerade) [ "$nat_masquerade_added" -eq 1 ] ;;
				esac || fail "lost ownership of NAT $stage after failed cleanup"
				retrying=1
				recover_nat_cleanup || fail "NAT $stage cleanup retry failed"
				# Verify the supervisor can also retry from its in-memory ownership.
				cleanup_live_nat || fail "NAT $stage live retry failed"
			elif configure_nat testtap testuplink; then
				fail "NAT $stage setup accepted $fault failure"
			fi
			[ ! -e "$nat_cleanup_file" ] || fail "NAT $stage rollback kept a recovery record"
			[ "$(cat "$test_dir/ip_forward")" -eq 0 ] || fail "NAT $stage rollback leaked forwarding"
			[ "$ip_forward_changed:$nat_forward_out_added:$nat_forward_in_added:$nat_masquerade_added" = 0:0:0:0 ] ||
				fail "NAT $stage rollback leaked rule ownership"
		)
		if [ "$fault" = cancelled ]; then
			[ "$(cat "$test_dir/nat-cancelled")" = "$stage" ] || fail "NAT $stage cancellation was not tested"
		fi
		rm -f -- "$nat_cleanup_file"
	done
done

(
	clean_stale_runtime() { return 0; }
	service_pid() { return 1; }
	cleanup_nat() { fail "malformed record authorized recovery"; }
	printf '%s\n' tap0 uplink0 1 0 unknown 0 > "$nat_cleanup_file"
	if stop_guest; then fail "malformed recovery record reported success"; fi
	[ -s "$nat_cleanup_file" ] || fail "malformed record was discarded"
	rm -f -- "$nat_cleanup_file"
)

# An absent recovery record must not turn failed rollback into safe fallback.
# shellcheck disable=SC2030,SC2031
(
	printf '1\n' > "$test_dir/ip_forward"
	ip() { return 0; }
	inserted=0
	iptables() {
		case " $* " in
		*" -I "*) inserted=1; return 0 ;;
		*" -S "*) printf '%s\n' "-P $5 ACCEPT" ;;
		*" -C "*) [ "$inserted" -eq 1 ] || missing_nat_rule ;;
		*) return 1 ;;
		esac
	}
	record_nat_cleanup() { return 1; }
	nat_result=0
	configure_nat testtap testuplink 2>/dev/null || nat_result=$?
	[ "$nat_result" -eq 2 ] || fail "incomplete rollback reported safe fallback"
	[ ! -e "$nat_cleanup_file" ] || fail "unexpected recovery record"
	[ "$nat_forward_out_added" -eq 1 ] || fail "lost unresolved rule ownership"
)

# Restored host state can still leave an obsolete ownership record.
(
	nat_tap=testtap
	nat_uplink=testuplink
	record_live_nat_cleanup
	rm() {
		if [ "$*" = "-f $nat_cleanup_file" ]; then
			return 1
		fi
		command rm "$@"
	}
	if cleanup_live_nat 2>/dev/null; then
		fail "failed ownership record deletion was ignored"
	fi
	[ -s "$nat_cleanup_file" ] || fail "expected obsolete cleanup record"
	unset -f rm
	cleanup_live_nat || fail "retry of obsolete record removal failed"
	[ ! -e "$nat_cleanup_file" ] || fail "obsolete record remained"
)

# A failed NAT rule deletion must preserve the rule for a later retry.
iptables()
{
	case "$*" in
	*" -D "*) [ "$nat_delete_succeeds" -eq 1 ] ;;
	*) return 0 ;;
	esac
}
nat_delete_succeeds=0
nat_masquerade_added=1
nat_tap=testtap
nat_uplink=testuplink
if cleanup_live_nat 2> "$test_dir/nat.out"; then
	fail "failed NAT cleanup reported success"
fi
[ -s "$nat_cleanup_file" ] || fail "failed NAT cleanup lost ownership"
nat_delete_succeeds=1
cleanup_live_nat || fail "retry of NAT cleanup failed"
[ ! -e "$nat_cleanup_file" ] || fail "completed NAT cleanup retained ownership"

cleanup_live_nat() { :; }
if (
	(exit 37) &
	apectl_pid=$!
	matches_helper() { return 1; }
	service_reason=requested-stop
	service_cleanup
); then
	fail "service cleanup swallowed worker failure"
else
	[ "$?" -eq 37 ] || fail "service cleanup did not preserve worker status"
fi
[ "$(sed -n '3p' "$last_status_file")" = worker-stop-failed ] ||
	fail "service cleanup did not label worker failure"

rmmod() { return 1; }
printf 'ape_linux_host\n' > "$module_owner_file"
if (
	module_owned=1
	service_reason=requested-stop
	service_cleanup
) > "$test_dir/unload.out" 2>&1; then
	fail "service cleanup swallowed module unload failure"
fi
[ "$(sed -n '3p' "$last_status_file")" = module-unload-failed ] ||
	fail "service cleanup did not label module unload failure"

[ -f "$module_owner_file" ] || fail "failed unload discarded module ownership"
(
	module_owned=1
	grep() { return 2; }
	rmmod() { fail "unload attempted with unknown module state"; }
	if release_owned_module recovered "$module_owner_file"; then
		fail "unreadable module inventory reported successful cleanup"
	fi
	[ -f "$module_owner_file" ] || fail "unknown module state erased ownership"
)

(
	module_owned=0
	grep() { return 0; }
	rmmod() { [ "$*" = ape_linux_host ]; }
	release_owned_module recovered "$module_owner_file"
	[ ! -e "$module_owner_file" ] || fail "successful retry left stale ownership"
)

# The worker exit code and the reset outcome are independent.
for recovery in normal confirmed reopened unknown; do
	expected_exit=37
	[ "$recovery" != normal ] || expected_exit=0
	service_exit=0
	(
		confirm_ape_reset() { [ "$recovery" = reopened ]; }
		matches_helper() { return 1; }
		module_owned=1
		release_owned_module() { : > "$test_dir/released-module"; }
		stop_nfs_share() { : > "$test_dir/withdrew-nfs"; }
		rm -f -- "$test_dir/released-module" "$test_dir/withdrew-nfs" "$worker_status_file"
		(exit "$expected_exit") &
		apectl_pid=$!
		case "$recovery" in
		normal|confirmed)
			terminal_state=failed
			[ "$recovery" != normal ] || terminal_state=stopped
			printf 'version=1\npid=%s\nstate=%s\ngeneration=1\nreason=\nreset=confirmed\n' \
				"$apectl_pid" "$terminal_state" > "$worker_status_file"
			;;
		esac
		service_cleanup
	) > "$test_dir/reset-case.log" 2>&1 || service_exit=$?
	[ "$service_exit" -eq "$expected_exit" ] || fail "wrong $recovery teardown status"
	[ -f "$test_dir/withdrew-nfs" ] || fail "teardown did not withdraw backend"
	if [ "$recovery" = unknown ]; then
		[ "$(sed -n '5p' "$last_status_file")" = unknown ] ||
			fail "lost unconfirmed reset outcome"
		[ ! -e "$test_dir/released-module" ] || fail "unconfirmed reset authorized module release"
	else
		[ "$(sed -n '5p' "$last_status_file")" = confirmed ] ||
			fail "lost confirmed reset outcome"
		[ -f "$test_dir/released-module" ] || fail "confirmed reset did not permit module release"
	fi
done
rm -f -- "$last_status_file"

service_pid()
{
	if [ "$stop_finished" -eq 1 ]; then
		# The actual PID reader clears its scratch variable when the file is gone.
		pid=
		return 1
	fi
	if [ "${1:-}" = identity ]; then printf '41 100\n'; else printf '41\n'; fi
}

apectl_pid()
{
	[ "$stop_finished" -eq 0 ] && printf '42\n'
}

wait_for_service_stop()
{
	printf 'now\n%s\nrequested-stop\n%s\n%s\n%s\n' "$stop_status" "$exit_service" \
		"${stop_reset:-confirmed}" "${exit_start_time:-100}" \
		> "$last_status_file"
	stop_finished=1
}
stop_finished=0
stop_status=0
exit_service=41
stop_guest > "$test_dir/stop.out" || fail "clean stop returned an error"
grep -Fq 'A9 is in reset' "$test_dir/stop.out"
stop_finished=0
stop_status=1
if stop_guest > "$test_dir/stop.out" 2>&1; then
	fail "failed stop was reported as successful"
fi
if grep -Fq 'A9 is in reset' "$test_dir/stop.out"; then
	fail "failed stop claimed the A9 was in reset"
fi
stop_finished=0
stop_status=0
exit_service=99
if stop_guest > "$test_dir/stop.out" 2>&1; then
	fail "another service's clean exit was accepted"
fi
stop_finished=0
exit_service=41
exit_start_time=200
if stop_guest > "$test_dir/stop.out" 2>&1; then
	fail "a reused supervisor PID authorized successful stop"
fi
unset exit_start_time

stop_finished=0
stop_status=0
stop_reset=unknown
exit_service=41
if stop_guest > "$test_dir/stop.out" 2>&1; then
	fail "unconfirmed reset reported successful"
fi
grep -Fq 'with A9 reset unconfirmed' "$test_dir/stop.out"
unset stop_reset
rm -f -- "$last_status_file"

# A verified worker without a supervisor must not be erased or reported stopped.
stop_finished=1
apectl_pid() { printf '42\n'; }
printf '42\n' > "$apectl_pid_file"
if stop_guest > "$test_dir/orphan.out" 2>&1; then
	fail "orphaned worker reported stopped"
fi
[ -e "$apectl_pid_file" ] || fail "orphaned worker PID was erased"

# A surviving helper alone is enough to block stale-state cleanup.
apectl_pid() { return 1; }
command sleep 30 &
test_helper=$!
if ! record_helper "$nfs_owner_file" "$test_helper" "$(process_start_time "$test_helper")"; then
	kill "$test_helper"
	fail "could not record the helper fixture"
fi
if stop_guest > "$test_dir/helper.out" 2>&1; then
	kill "$test_helper"
	fail "orphaned helper reported stopped"
fi
grep -Fq 'APE helper is still running' "$test_dir/helper.out"
[ -e "$nfs_owner_file" ] || fail "orphaned helper ownership was erased"
kill "$test_helper"
wait "$test_helper" 2>/dev/null || true
stop_guest > "$test_dir/helper.out" || fail "exited helper prevented cleanup"

# A conditional caller must see failure at every individual TAP setup step.
ip()
{
	[ "$*" != "$failed_ip_arguments" ]
}
for failed_ip_arguments in 'link set dev testtap mtu 1500' \
	'-4 address replace 192.168.77.1/30 dev testtap' 'link set dev testtap up'; do
	if configure_host_network testtap > "$test_dir/network.out"; then
		fail "TAP setup masked $failed_ip_arguments failure"
	fi
done

require_root_operation() { :; }
prepare_runtime_dir() { :; }
exec 6>"$lifecycle_lock_file"
flock -n 6
if (
	exec 6>&-
	run_lifecycle touch "$test_dir/competing-command"
) > "$test_dir/lock.out" 2>&1; then
	fail "a second command acquired the lifecycle lock"
fi
[ ! -e "$test_dir/competing-command" ] || fail "competing command changed state"
exec 6>&-
run_lifecycle touch "$test_dir/next-command"
[ -f "$test_dir/next-command" ] || fail "command did not run after lock release"

[ "$(show_lifecycle_readiness 2 1 1)" = "lifecycle:   awaiting current generation metrics" ] ||
	fail "previous generation READY leaked into status"
[ "$(show_lifecycle_readiness 2 2 '')" = "lifecycle:   information unavailable" ] ||
	fail "legacy record was treated as explicit zero"
[ "$(show_lifecycle_readiness 2 2 0)" = "lifecycle:   guest READY not observed" ] ||
	fail "explicit zero readiness was not shown"
[ "$(show_lifecycle_readiness 2 2 1)" = "lifecycle:   guest READY observed" ] ||
	fail "current generation READY was not shown"

(
	service_pid() { printf '41\n'; }
	apectl_pid() { printf '42\n'; }
	screen_exists() { return 1; }
	publish_worker running 2
	printf 'version=1\ngeneration=1\nboots=8\nclock_a9_hz=123\n' > "$metrics_file"
	show_status > "$test_dir/old-metrics.out"
	grep -q 'activity:.*boots 8' "$test_dir/old-metrics.out"
	grep -q 'awaiting current generation metrics' "$test_dir/old-metrics.out"
	if grep -Eq '^(actual clock:|network:|console:.*host->A9)' "$test_dir/old-metrics.out"; then
		fail "generation-local transport or clock metrics leaked into status"
	fi
	printf 'version=1\ngeneration=2\nboots=8\nclock_a9_hz=123\n' > "$metrics_file"
	show_status > "$test_dir/current-metrics.out"
	grep -q 'actual clock: A9 123' "$test_dir/current-metrics.out"
	grep -q '^network: .*A9->host' "$test_dir/current-metrics.out"
	printf '%s\n' 'console_tx_pending=0' 'console_tx_pending_state=1' \
		'console_rx_pending=0' 'console_rx_pending_state=2' 'net_counters_state=0' >> "$metrics_file"
	show_status > "$test_dir/qualified-metrics.out"
	grep -q '^console: .*host->A9.*(0 pending,.*A9->host.*(invalid,' "$test_dir/qualified-metrics.out"
	grep -q '^network: *counters unavailable$' "$test_dir/qualified-metrics.out"
)
# The status fixture and the previous metrics fixture use separate subshells.
# shellcheck disable=SC2030,SC2031
(
	service_pid() { printf '41 200\n'; }
	apectl_pid() { return 1; }
	screen_exists() { return 1; }
	ip() { printf '7: livetap inet 192.168.77.1/30 scope global livetap\n'; }
	status_output=$test_dir/network-observation.out
	expect_status() {
		grep -Fqx "$1" "$status_output" || fail "status omitted: $1"
	}

	service_identity='41 100' write_state buildroot /image '' 0 '' 256M max inherited auto '' ''
	tap_name=livetap share_path='' nfs_root_path=/ubuntu nat_active=1 nat_uplink=livewan \
		service_identity='41 200' write_network_status
	show_status > "$status_output"
	expect_status 'Last committed configuration:'
	expect_status '  Image: buildroot'
	expect_status '  TAP: disabled'
	expect_status '  NAT policy: disabled'
	expect_status 'startup:     commitment unavailable for this service'
	expect_status 'live TAP:    livetap'
	expect_status 'host IPv4:   192.168.77.1/30'
	expect_status 'NFS root:    /ubuntu -> /'
	expect_status 'NAT:         active via livewan'
	if grep -q 'differs from the committed configuration' "$status_output"; then
		fail "status compared policy and network from different lifetimes"
	fi

	printf 'corrupted restart record\n' > "$state_file"
	show_status > "$status_output"
	expect_status 'Last committed configuration: unknown (invalid restart configuration)'
	expect_status 'NAT:         active via livewan'
	rm -- "$state_file"
	show_status > "$status_output"
	expect_status 'Last committed configuration: unavailable'
	expect_status 'NAT:         active via livewan'

	service_identity='41 200' write_state buildroot /image livetap 0 '' 256M max inherited auto '' ''
	show_status > "$status_output"
	expect_status 'startup:     committed'
	expect_status 'live network: observation differs from the committed configuration'
	expect_status 'Network configuration established at startup (backend health not checked):'
	for requested_uplink in requestedwan livewan ''; do
		service_identity='41 200' write_state buildroot /image livetap 1 "$requested_uplink" \
			256M max inherited auto '' ''
		tap_name=livetap share_path='' nfs_root_path='' nat_active=1 nat_uplink=livewan \
			service_identity='41 200' write_network_status
		show_status > "$status_output"
		expect_status 'NAT:         active via livewan'
		if [ "$requested_uplink" = requestedwan ]; then
			expect_status 'live network: observation differs from the committed configuration'
		elif grep -q 'differs from the committed configuration' "$status_output"; then
			fail "status reported a mismatch for a matching or automatic uplink"
		fi
	done
	service_identity='41 200' write_state buildroot /image livetap 0 '' 256M max inherited auto '' ''
	tap_name=livetap share_path='' nfs_root_path='' nat_active=0 \
		service_identity='41 200' write_network_status
	show_status > "$status_output"
	expect_status 'NAT:         inactive'
	service_identity='41 200' write_state buildroot /image livetap 1 requestedwan 256M max inherited auto '' ''
	show_status > "$status_output"
	expect_status 'NAT:         requested, inactive'
	if grep -q 'differs from the committed configuration' "$status_output"; then
		fail "status reported an uplink mismatch for inactive NAT"
	fi

	service_identity='41 200' write_state buildroot /image livetap 0 '' 256M max inherited auto '' ''
	for record in absent malformed old-instance; do
		case "$record" in
		absent) rm -- "$network_status_file" ;;
		malformed) printf '0\nlivewan\nlivetap\n\n\n41 200\n' > "$network_status_file" ;;
		old-instance)
			tap_name=livetap share_path='' nfs_root_path='' nat_active=1 nat_uplink=livewan \
				service_identity='41 100' write_network_status ;;
		esac
		show_status > "$status_output"
		expect_status 'live network: unknown (no valid observation for this service)'
		if grep -q '^NAT:' "$status_output"; then fail "$record reported live NAT"; fi
	done

	service_pid() { return 1; }
	show_status > "$status_output"
	expect_status 'service:     stopped'
	expect_status 'Last committed configuration:'
	if grep -Eq '^live (network|TAP):|^NAT:|^NFS (root|share):' "$status_output"; then
		fail "status reported live backends for a stopped service"
	fi
	rm -- "$state_file" "$network_status_file"
)
(
	apectl_pid=52
	apectl_start=102
	service_start=100
	: > "$apectl_pid_file"
	: > "$boot_gate_file"
	process_start_time() { return 2; }
	cleanup_live_nat() { fail "removed worker backends with unknown owner"; }
	kill() { fail "signalled an unconfirmed worker"; }
	service_cleanup
) > "$test_dir/worker-inspection.out" 2>&1 && fail "worker inspection error passed cleanup"
[ -e "$apectl_pid_file" ] || fail "worker inspection error erased identity"
[ "$(cat "$apectl_owner_file")" = '52 102' ] ||
	fail "worker inspection error did not preserve the start identity"
[ -e "$boot_gate_file" ] || fail "worker inspection error erased the boot gate"
grep -q worker-inspection-failed "$last_status_file"

(
	# shellcheck source=tests/verification-start-state.sh
	. "$project_dir/tests/verification-start-state.sh"
	TMPDIR=$test_dir
	export TMPDIR
	printf 'original policy\n' > "$runtime_dir/start.state"
	verification_root() { fail "changed restart policy after incomplete capture"; }
	(
		cp() { return 1; }
		if save_start_state; then
			fail "failed snapshot reported success"
		fi
		restore_start_state
		[ "$(cat "$runtime_dir/start.state")" = 'original policy' ] ||
			fail "incomplete capture changed restart policy"
	) || exit 1
	save_start_state
	verification_root() { return 1; }
	if restore_start_state; then
		fail "failed restart policy restore reported success"
	fi
	[ "$(cat "$start_state_backup")" = 'original policy' ] ||
		fail "failed restore erased the original restart policy"
)

echo "ape-launcher-lifecycle: passed"
