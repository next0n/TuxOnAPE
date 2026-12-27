# SPDX-License-Identifier: BSD-3-Clause

ifeq ($(shell . "$(dir $(lastword $(MAKEFILE_LIST)))lib/checkout-path.sh" && checkout_root . >/dev/null 2>&1 && printf ok),)
$(error TuxOnAPE checkout paths must not contain whitespace)
endif
