#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/../..")
# The source path is resolved from the script directory.
# shellcheck disable=SC1090
. "$project_dir/guest/versions.env"
buildroot_src=${BUILDROOT_SRC:-"$project_dir/external/buildroot"}
buildroot_ref=${BUILDROOT_REF_OVERRIDE:-$BUILDROOT_REF}
buildroot_commit=${BUILDROOT_COMMIT_OVERRIDE:-$BUILDROOT_COMMIT}

# shellcheck source=scripts/lib/pinned-source.sh
. "$project_dir/scripts/lib/pinned-source.sh"
ensure_pinned_source buildroot "$buildroot_src" "$BUILDROOT_REPOSITORY" "$buildroot_ref" "$buildroot_commit" clean
