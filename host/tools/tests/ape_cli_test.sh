#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

apectl=${APECTL:?APECTL must name the session executable}
test_dir=$(mktemp -d)
status_file=$test_dir/status
trap 'rm -rf -- "$test_dir"' EXIT HUP INT TERM

fail()
{
	echo "ape-cli-selftest: $*" >&2
	exit 1
}

expect_usage()
{
	expected=$1
	shift
	if output=$(POSIXLY_CORRECT=1 "$apectl" "$@" 2>&1); then
		fail "unexpected success: $*"
	else
		[ "$?" -eq 1 ] || fail "usage error did not exit 1: $*"
	fi
	case $output in
		*"$expected"*) ;;
		*) fail "missing '$expected' for: $*" ;;
	esac
	case $output in
		*"Usage:"*) ;;
		*) fail "missing usage for: $*" ;;
	esac
}

expect_dispatch()
{
	expected=$1
	shift
	if output=$(POSIXLY_CORRECT=1 "$apectl" "$@" 2>&1); then
		fail "unexpected success: $*"
	fi
	case $output in
		*"$expected"*) ;;
		*) fail "command was not dispatched as expected: $*" ;;
	esac
	case $output in
		*"Usage:"*) fail "valid command printed usage: $*" ;;
	esac
}

expect_usage "not enough command arguments" console
expect_usage "--tap is not valid with console" console --tap ape0 monitor.bin
expect_usage "unknown or incomplete option: --log" console --log
expect_usage "--log may only be specified once" \
	console --log first.log --log second.log monitor.bin
expect_usage "unknown or incomplete option: --unknown" \
	console --unknown monitor.bin
expect_usage "too many command arguments" console monitor.bin 4M extra
expect_usage "--nfs-export is not valid with pty" \
	pty --nfs-export share monitor.bin
expect_usage "--nfs-root is not valid with pty" \
	pty --nfs-root root monitor.bin
expect_usage "--log is not valid with check-image" \
	check-image --log image.log monitor.bin zImage dtb
expect_usage "invalid RAM size: invalid" \
	check-image --ram-size invalid monitor.bin zImage dtb
for size in 0 +1M ' 1M' ' -1' '1M ' 08M 18446744073709551616 18446744073709551615K; do
	expect_usage "invalid RAM size:" \
		check-image "--ram-size=$size" monitor.bin zImage dtb
done
for size in 010M 0x10mIb 10MiB; do
	expect_dispatch "cannot stat monitor.bin" \
		check-image "--ram-size=$size" monitor.bin zImage dtb
done
for offset in ' 4' '4 ' +4 -0 08 1K 4294967296 0x100000000; do
	expect_usage "invalid register block or offset" read-reg amc "$offset"
done

# Reaching image validation proves getopt accepted permutation, equals syntax,
# every boot option, and -- termination without touching APE hardware.
expect_dispatch "cannot stat monitor.bin" \
	check-image monitor.bin --ram-size=1M zImage dtb
expect_dispatch "cannot stat --monitor.bin" \
	check-image -- --monitor.bin zImage dtb
expect_dispatch "cannot stat monitor.bin" \
	boot-linux monitor.bin zImage dtb --tap=ape0 --ram-size 256M \
	--bootargs='console=hvc0 root=/dev/nfs' \
	--start-gate=/run/tuxonape-test-gate \
	--nfs-export=share --nfs-root=root --crash-log crash.log \
	--status-file "$status_file" \
	--metrics-file metrics --log console.log --console-link console

: > "$test_dir/monitor"
: > "$test_dir/kernel"
: > "$test_dir/dtb"
expect_dispatch "lacks a complete monitor vector table" \
	check-image "$test_dir/monitor" "$test_dir/kernel" "$test_dir/dtb"

mkfifo "$test_dir/fifo"
for image in /dev/null "$test_dir/fifo"; do
	for command in run-test console pty; do
		expect_dispatch "must be a regular image file" "$command" "$image"
	done
	for command in boot-linux check-image; do
		expect_dispatch "must be a regular image file" "$command" "$image" "$test_dir/kernel" "$test_dir/dtb"
	done
done
for command in run-test console pty; do
	expect_dispatch "complete reset vector table" "$command" "$test_dir/monitor"
done

echo "ape-cli-selftest: passed"
