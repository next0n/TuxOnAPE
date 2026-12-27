#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Verify the outbound NAT case's resource decisions without changing networking."""

import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "tests/ape-outbound-nat-test.sh").read_text()
FUNCTIONS = SOURCE[SOURCE.index("sentinel()"):SOURCE.index("guest_command()")]
MOCKS = """
namespace=tnat-test
uplink=tnu-test
server_address=198.18.254.2
service_owned=0
listener=
sentinel_owned=1
link_owned=1
namespace_owned=1

sudo()
{
    shift
    case "$*" in
    "iptables -w -S FORWARD")
        [ "$mode" != firewall-inspection ] || return 7
        [ "$mode" != absent ] || return 0
        echo '-A FORWARD -d 198.18.254.2/32 -o tnu-test -p tcp -m tcp --dport 1 -m comment --comment "tnat-test" -j ACCEPT'
        ;;
    "iptables -w -D FORWARD "*)
        echo remove-sentinel
        [ "$mode" != deletion ] || return 1
        ;;
    "ip netns list")
        [ "$mode" != namespace-inspection ] || return 7
        [ "$mode" != absent ] || return 0
        echo "tnat-test (id: 3)"
        ;;
    "ip netns delete tnat-test") echo remove-namespace ;;
    "ip link delete tnu-test") echo remove-link ;;
    *) return 99 ;;
    esac
}

ip()
{
    [ "$*" = "-o link show" ] || return 99
    [ "$mode" != link-inspection ] || return 7
    [ "$mode" != absent ] || return 0
    echo "2: tnu-test@if3: <UP>"
}
"""


def exercise(mode, primary=0, action='trap cleanup EXIT; exit "$primary"'):
    with TemporaryDirectory() as directory:
        test_dir = Path(directory) / "case"
        test_dir.mkdir()
        return subprocess.run(
            ["sh", "-eu"], input=MOCKS + FUNCTIONS + action, encoding="utf-8",
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=dict(os.environ, mode=mode, primary=str(primary), test_dir=str(test_dir)),
            check=False)


def main():
    resources = {"sentinel", "namespace", "link"}
    for mode, failed in (("normal", None), ("absent", None),
                         ("firewall-inspection", "sentinel"),
                         ("namespace-inspection", "namespace"),
                         ("link-inspection", "link"), ("deletion", "sentinel")):
        result = exercise(mode)
        expected = set() if mode == "absent" else resources - ({failed} if "inspection" in mode else set())
        assert set(result.stdout.splitlines()) == {"remove-" + name for name in expected}, result
        assert result.returncode == bool(failed), result
        if failed:
            assert failed in result.stderr, result
            assert exercise(mode, primary=143).returncode == 143

    for mode, status in (("normal", 1), ("absent", 0), ("firewall-inspection", 1)):
        result = exercise(mode, action="require_absent sentinel")
        assert result.returncode == status and not result.stdout, result
    print("Outbound NAT cleanup and ownership checks: passed")


if __name__ == "__main__":
    main()
