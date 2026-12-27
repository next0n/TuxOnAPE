# SPDX-License-Identifier: BSD-3-Clause
# shellcheck shell=sh
# shellcheck disable=SC2154

# Runtime identity helpers shared by the ape-linux command and service paths.
# The caller supplies the runtime record paths and screen_session.

# Only ESRCH proves absence when procfs does not expose a PID.
missing_process()
{
	[ ! -d "/proc/$1" ] || return 2
	python3 - "$1" <<'PYTHON'
import os
import sys

try:
    os.kill(int(sys.argv[1]), 0)
except ProcessLookupError:
    sys.exit(1)
except (OSError, ValueError, OverflowError):
    pass
sys.exit(2)
PYTHON
}

# Return 0 for a matching process, 1 for confirmed absence, 2 if inspection fails.
pid_from_file()
{
	record_directory=$(dirname -- "$1")
	[ -x "$record_directory" ] || {
		[ -e "$record_directory" ] && return 2
		return 1
	}
	[ -e "$1" ] || { [ ! -L "$1" ] && return 1; return 2; }
	[ -f "$1" ] && [ ! -L "$1" ] || return 2
	{
		IFS= read -r record_pid || return 2
		if IFS= read -r record_start; then
			case "$record_start" in
			''|*[!0-9]*) return 2 ;;
			esac
			if IFS= read -r record_extra || [ -n "$record_extra" ]; then
				return 2
			fi
		elif [ -n "$record_start" ]; then
			return 2
		fi
	} < "$1" || return 2
	case "$record_pid" in
	''|0*|*[!0-9]*) return 2 ;;
	esac
	# Legacy one-line records may be removed once the old PID is gone.
	matches_helper "$record_pid" "$record_start" || return "$?"
	if [ "${2:-}" = identity ]; then
		printf '%s %s\n' "$record_pid" "$record_start"
	else
		printf '%s\n' "$record_pid"
	fi
}

process_command()
{
	proc_command_path="/proc/$1/cmdline"
	if tr '\000' ' ' < "$proc_command_path"; then
		return 0
	fi
	missing_process "$1"
}

process_is_service()
{
	command=$(process_command "$1" 2>/dev/null) || return "$?"
	case "$command" in
	*"/scripts/ape-linux _serve "*) return 0 ;;
	*) return 1 ;;
	esac
}

process_is_apectl()
{
	command=$(process_command "$1" 2>/dev/null) || return "$?"
	case "$command" in
	*"/build/host/tools/apectl boot-linux "*) return 0 ;;
	*) return 1 ;;
	esac
}

service_pid()
{
	identity=$(pid_from_file "$service_pid_file" identity) || return "$?"
	pid=${identity%% *}
	process_is_service "$pid" || return "$?"
	if [ "${1:-}" = identity ]; then
		printf '%s\n' "$identity"
	else
		printf '%s\n' "$pid"
	fi
}

apectl_pid()
{
	pid=$(pid_from_file "$apectl_pid_file") || return "$?"
	process_is_apectl "$pid" || return "$?"
	printf '%s\n' "$pid"
}

process_start_time()
{
	case "$1" in
	''|*[!0-9]*|0) return 2 ;;
	esac
	if ! process_stat=$(cat "/proc/$1/stat" 2>/dev/null); then
		missing_process "$1"
		return "$?"
	fi
	[ -n "$process_stat" ] || return 2
	# Remove the process name (which can contain whitespace and parentheses).
	printf '%s\n' "$process_stat" | awk '{
		sub(/^.*\) /, "");
		if ($1 == "Z" || $1 == "X") exit 1;
		if ($20 !~ /^[0-9]+$/) exit 2;
		print $20;
	}'
}

# A private FIFO connects the writer to its reader. Unlink it once connected.
# The reader releases the startup lease and service lock but inherits the
# diagnostic writer lock on fd 3.
# Even after supervisor death it must finish before another owner truncates logs.
open_log_stream()
{
	log_pipe_dir=$(mktemp -d -- "$2/log.XXXXXX") || return 1
	if ! mkfifo -m 0600 -- "$log_pipe_dir/input"; then
		rmdir -- "$log_pipe_dir"
		return 1
	fi
	command python3 "$3" "$1" < "$log_pipe_dir/input" 5<&- 9>&- &
	# The launcher stores this PID in the corresponding service resource.
	# shellcheck disable=SC2034
	log_stream_pid=$!
	exec 8> "$log_pipe_dir/input"
	rm -f -- "$log_pipe_dir/input"
	rmdir -- "$log_pipe_dir"
}

# Drain after closing the producers. If they cannot reach EOF promptly, the
# writer retains the lock until it exits. Report incomplete teardown.
drain_log_stream()
{
	[ -n "$1" ] || return 0
	log_drain_attempt=0
	while kill -0 "$1" 2>/dev/null; do
		log_drain_attempt=$((log_drain_attempt + 1))
		[ "$log_drain_attempt" -lt 60 ] || return 1
		sleep 0.05
	done
	wait "$1"
}

# Publish only after the record writer and permission change both succeed.
publish_runtime_record()
{
	record_destination=$1
	record_mode=$2
	shift 2
	record_tmp=$(mktemp -- "$record_destination.tmp.XXXXXX") || return 1
	if "$@" > "$record_tmp" &&
	   chmod "$record_mode" "$record_tmp" &&
	   mv -fT -- "$record_tmp" "$record_destination"; then
		return 0
	fi
	rm -f -- "$record_tmp"
	return 1
}

record_helper()
{
	publish_runtime_record "$1" 0600 printf '%s %s\n' "$2" "$3"
}

# Return 2 when procfs cannot identify the child, 1 when publication fails.
# Retain the sampled start time for live cleanup even if publication fails.
# The caller names its identity variable so publication stays in the supervisor.
identify_owned_child()
{
	if child_start=$(process_start_time "$2"); then
		IFS= command read -r "$3" <<EOF
$child_start
EOF
		record_helper "$1" "$2" "$child_start"
	else
		IFS= command read -r "$3" <<EOF

EOF
		record_helper "$1" "$2" unknown || true
		return 2
	fi
}

matches_helper()
{
	observed_start=$(process_start_time "$1") || return "$?"
	[ -n "$2" ] || return 2
	[ "$observed_start" = "$2" ]
}

publish_pid()
{
	publish_runtime_record "$1" 0644 printf '%s\n%s\n' "$2" "$3"
}

# Wait only for our child identity. Do not treat inspection failure as exit.
stop_owned_helper()
{
	helper_attempt=0
	while :; do
		if matches_helper "$1" "$2"; then
			if [ "$helper_attempt" -eq 0 ]; then
				kill -TERM "$1" 2>/dev/null || true
			fi
		elif [ "$?" -eq 1 ]; then
			wait "$1" 2>/dev/null || true
			return 0
		else
			return 1
		fi
		helper_attempt=$((helper_attempt + 1))
		[ "$helper_attempt" -lt 60 ] || return 1
		sleep 0.05
	done
}

# Stop a child owned by this supervisor. Keep a recovery record if its
# exit cannot be confirmed. The caller owns retirement of its resources.
stop_recorded_child()
{
	[ -n "$2" ] || return 0
	if stop_owned_helper "$2" "$3"; then
		return 0
	fi
	echo "Cannot confirm $4 exit (PID $2)" >&2
	record_helper "$1" "$2" "${3:-unknown}" || true
	return 1
}

live_helper()
{
	record_directory=$(dirname -- "$1")
	[ -x "$record_directory" ] || {
		[ -e "$record_directory" ] && return 2
		return 1
	}
	[ -e "$1" ] || { [ ! -L "$1" ] && return 1; return 2; }
	[ -f "$1" ] && [ ! -L "$1" ] || return 2
	{
		IFS=' ' read -r helper_pid helper_start || return 2
		if IFS= read -r record_extra || [ -n "$record_extra" ]; then
			return 2
		fi
	} < "$1" || return 2
	case "$helper_pid" in
	''|0*|*[!0-9]*) return 2 ;;
	esac
	case "$helper_start" in
	unknown) helper_start= ;;
	''|*[!0-9]*) return 2 ;;
	esac
	matches_helper "$helper_pid" "$helper_start"
}

worker_status_record()
{
	# Validate one complete publication for both runtime and reset decisions.
	[ -f "$worker_status_file" ] && [ ! -L "$worker_status_file" ] || return 1
	awk -F= -v expected="$1" '
		NF != 2 || $1 !~ /^(version|pid|state|generation|reason|reset)$/ { invalid = 1 }
		seen[$1]++ { invalid = 1 }
		{ value[$1] = $2 }
		END {
			state = value["state"]
			generation = value["generation"]
			reset = value["reset"]
			if (invalid || value["version"] !~ /^1$/ ||
			    value["pid"] !~ /^[1-9][0-9]*$/ || value["pid"] != expected ||
			    state !~ /^(initializing|backends-ready|monitor-ready|running|rebooting|stopping|stopped|failed)$/ ||
			    generation !~ /^(0|[1-9][0-9]*)$/ || generation + 0 > 4294967295 ||
			    (generation == "0" && state !~ /^(initializing|failed)$/) ||
			    !seen["reason"] || value["reason"] !~ /^[a-z0-9-]*$/ ||
			    (seen["reset"] && (state !~ /^(stopped|failed)$/ ||
			                      reset !~ /^(confirmed|unknown)$/)))
				exit 1
			print state, generation, (seen["reset"] ? reset : "unavailable")
		}' "$worker_status_file" 2>/dev/null
}

worker_status_snapshot()
{
	worker_record=$(worker_status_record "$1") || return 1
	printf '%s\n' "${worker_record% *}"
}

worker_is_in_state()
{
	snapshot=$(worker_status_snapshot "$1") || return 1
	[ "${snapshot%% *}" = "$2" ]
}

worker_reset_confirmed()
{
	worker_record=$(worker_status_record "$1") || return 1
	[ "${worker_record##* }" = confirmed ]
}

service_exit_succeeded()
{
	service_exit_reset_confirmed "$1" "$2" 0
}

last_status_snapshot()
(
	# Return 1 only for absence. Read one inode and reject partial records.
	record_directory=$(dirname -- "$last_status_file")
	[ -x "$record_directory" ] || {
		[ -e "$record_directory" ] && return 2
		return 1
	}
	[ -e "$last_status_file" ] || { [ ! -L "$last_status_file" ] && return 1; return 2; }
	[ -f "$last_status_file" ] && [ ! -L "$last_status_file" ] || return 2
	{
		exit_start=unavailable
		IFS= read -r exit_time && IFS= read -r exit_status &&
			IFS= read -r exit_reason && IFS= read -r exit_pid || return 2
		if IFS= read -r exit_reset; then
			case "$exit_reset" in confirmed|unknown) ;; *) return 2 ;; esac
			if IFS= read -r saved_start; then
				case "$saved_start" in ''|*[!0-9]*) return 2 ;; esac
				exit_start=$saved_start
				if IFS= read -r extra || [ -n "$extra" ]; then return 2; fi
			elif [ -n "$saved_start" ]; then
				return 2
			fi
		elif [ -n "$exit_reset" ]; then
			return 2
		else
			exit_reset=legacy
		fi
	} < "$last_status_file" || return 2
	[ -n "$exit_time" ] || return 2
	case "$exit_status" in
	0|[1-9]|[1-9][0-9]|[1-9][0-9][0-9]) ;;
	*) return 2 ;;
	esac
	[ "$exit_status" -le 255 ] || return 2
	case "$exit_reason" in ''|*[!a-z0-9-]*) return 2 ;; esac
	case "$exit_pid" in ''|0*|*[!0-9]*) return 2 ;; esac
	printf '%s\n' "$exit_time" "$exit_status" "$exit_reason" "$exit_pid" "$exit_reset" "$exit_start"
)

service_exit_reset_confirmed()
{
	[ ! -e "$reset_pending_file" ] && [ ! -L "$reset_pending_file" ] || return 1
	exit_snapshot=$(last_status_snapshot) || return 1
	printf '%s\n' "$exit_snapshot" | awk -v expected="$1" -v expected_start="$2" \
		-v wanted_status="${3:-}" '
		NR == 2 { status = $0 }
		NR == 4 { pid = $0 }
		NR == 5 { reset = $0 }
		NR == 6 { start_time = $0 }
		END { exit !(pid == expected && start_time == expected_start &&
			(wanted_status == "" || status == wanted_status) &&
			reset == "confirmed") }
	'
}

screen_details()
{
	screen -ls "$screen_session" 2>/dev/null || true
}

screen_exists()
{
	screen_details | grep "[.]$screen_session[[:space:]]" |
		grep -Eq '\((Attached|Detached)\)'
}

wipe_dead_screen()
{
	screen -wipe "$screen_session" >/dev/null 2>&1 || true
}
