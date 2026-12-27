#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

target_dir=$1
script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/../..")
# shellcheck source=scripts/lib/build-output.sh
. "$project_dir/scripts/lib/build-output.sh"
resolve_build_path -f "$target_dir"
target_dir=$build_path
check_fixed_build_path "$target_dir/etc"
dropbear_init="$target_dir/etc/init.d/S50dropbear"
check_fixed_build_path "$dropbear_init"
key_dir=${APE_DROPBEAR_KEY_DIR:-"$project_dir/build/ape-host-keys"}
keygen=$(command -v dropbearkey || true)

if [ -z "$keygen" ]; then
	echo "dropbearkey is required to build the APE rootfs" >&2
	echo "Install it with: sudo apt-get install dropbear-bin" >&2
	exit 1
fi

umask 077
mkdir -p "$key_dir"

generate_key()
{
	type=$1
	key=$2

	if [ -s "$key" ]; then
		return
	fi
	tmp="$key.tmp.$$"
	trap 'rm -f "$tmp" "$tmp.pub"' EXIT HUP INT TERM
	"$keygen" -t "$type" -f "$tmp"
	chmod 0600 "$tmp"
	mv -fT "$tmp" "$key"
	rm -f "$tmp.pub"
	trap - EXIT HUP INT TERM
}

generate_key ecdsa "$key_dir/dropbear_ecdsa_host_key"

if [ -L "$target_dir/etc/dropbear" ]; then
	rm -f "$target_dir/etc/dropbear"
elif [ -e "$target_dir/etc/dropbear" ] &&
     [ ! -d "$target_dir/etc/dropbear" ]; then
	echo "$target_dir/etc/dropbear is not a directory" >&2
	exit 1
fi
mkdir -p "$target_dir/etc/dropbear"
rm -f "$target_dir/etc/dropbear/dropbear_rsa_host_key" \
	"$target_dir/etc/dropbear/dropbear_ed25519_host_key"
install -m 0600 "$key_dir/dropbear_ecdsa_host_key" \
	"$target_dir/etc/dropbear/dropbear_ecdsa_host_key"

# Buildroot enables delayed generation because its default key directory is
# volatile. We provide an explicit persistent key, so do not advertise and
# generate additional host-key algorithms at runtime.
# The dollar signs below intentionally match the literal shell variables in
# Buildroot's init script.
# shellcheck disable=SC2016
if [ ! -f "$dropbear_init" ]; then
	echo "Dropbear init script is missing: $dropbear_init" >&2
	exit 1
fi
# shellcheck disable=SC2016
if grep -Fq 'DROPBEAR_ARGS="$DROPBEAR_ARGS -R"' "$dropbear_init"; then
	sed -i '/DROPBEAR_ARGS="\$DROPBEAR_ARGS -R"/d' "$dropbear_init"
fi
if grep -Fq ' -R' "$dropbear_init"; then
	echo "Cannot disable delayed Dropbear host-key generation" >&2
	exit 1
fi
