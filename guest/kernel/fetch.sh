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
kernel_src=${KERNEL_SRC:-"$project_dir/external/linux-6.12"}
kernel_ref=${KERNEL_REF_OVERRIDE:-$KERNEL_REF}
kernel_commit=${KERNEL_COMMIT_OVERRIDE:-$KERNEL_COMMIT}

# shellcheck source=scripts/lib/pinned-source.sh
. "$project_dir/scripts/lib/pinned-source.sh"
ensure_pinned_source kernel "$kernel_src" "$KERNEL_REPOSITORY" "$kernel_ref" "$kernel_commit" patched
