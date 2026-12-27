#!/bin/sh
# SPDX-License-Identifier: BSD-3-Clause
set -eu

script_dir=${0%/*}
[ "$script_dir" != "$0" ] || script_dir=.
# shellcheck source=scripts/lib/checkout-path.sh
project_dir=$(. "$script_dir/../../scripts/lib/checkout-path.sh" && checkout_root "$script_dir/../..")
# shellcheck disable=SC1090
. "$project_dir/host/unfs3/version.env"
source_dir=${UNFS3_SRC:-"$project_dir/external/unfs3"}
source_ref=${UNFS3_REF_OVERRIDE:-$UNFS3_REF}
source_commit=${UNFS3_COMMIT_OVERRIDE:-$UNFS3_COMMIT}

# shellcheck source=scripts/lib/pinned-source.sh
. "$project_dir/scripts/lib/pinned-source.sh"
ensure_pinned_source unfs3 "$source_dir" "$UNFS3_REPOSITORY" "$source_ref" "$source_commit" clean
