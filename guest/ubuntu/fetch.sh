#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/../..")
# shellcheck disable=SC1090
. "$project_dir/guest/ubuntu/version.env"
download_dir=${UBUNTU_BASE_DL:-"$project_dir/build/ubuntu-downloads"}
base_url="https://cdimage.ubuntu.com/ubuntu-base/releases/$UBUNTU_BASE_SERIES/release"
archive="ubuntu-base-$UBUNTU_BASE_VERSION-base-$UBUNTU_BASE_ARCH.tar.gz"
keyring=${UBUNTU_ARCHIVE_KEYRING:-/usr/share/keyrings/ubuntu-archive-keyring.gpg}

for command in curl gpgv sha256sum; do
	command -v "$command" >/dev/null 2>&1 || {
		echo "$command is required to fetch Ubuntu Base" >&2
		exit 1
	}
done
[ -r "$keyring" ] || {
	echo "Ubuntu archive keyring is unavailable at $keyring" >&2
	exit 1
}
mkdir -p "$download_dir"

fetch()
{
	name=$1
	temporary="$download_dir/$name.tmp.$$"
	trap 'rm -f "$temporary"' EXIT HUP INT TERM
	curl -fL --retry 3 -o "$temporary" "$base_url/$name"
	mv -fT "$temporary" "$download_dir/$name"
	trap - EXIT HUP INT TERM
}

exec 9>"$download_dir/.fetch.lock"
flock 9
if [ ! -f "$download_dir/SHA256SUMS" ] || [ ! -f "$download_dir/SHA256SUMS.gpg" ]; then
	fetch SHA256SUMS
	fetch SHA256SUMS.gpg
fi
gpgv --keyring "$keyring" "$download_dir/SHA256SUMS.gpg" \
	"$download_dir/SHA256SUMS"

if [ ! -f "$download_dir/$archive" ]; then
	fetch "$archive"
fi
actual=$(sha256sum "$download_dir/$archive" | awk '{print $1}')
[ "$actual" = "$UBUNTU_BASE_SHA256" ] || {
	echo "Ubuntu Base checksum mismatch: $archive" >&2
	exit 1
}
grep -F -q "$UBUNTU_BASE_SHA256 *$archive" "$download_dir/SHA256SUMS" || {
	echo "signed Ubuntu checksum list does not contain the pinned archive" >&2
	exit 1
}
echo "Ubuntu Base archive: $download_dir/$archive"
