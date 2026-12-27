#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Verify console progress and orderly stop during simultaneous TCP traffic."""

import json
import os
import select
import subprocess as sp
import sys
import tempfile
import termios
import time
import tty
from pathlib import Path
from contextlib import ExitStack

from verification_artifacts import MANAGED_LOG_DIR, preserve_runtime_logs, runtime_log_snapshot
from verification_cleanup import Cancellation, cleanup_scope

root = Path(__file__).resolve().parents[1]
launcher = [str(root / 'scripts/ape-linux')]
target = os.environ.get('APE_TEST_TARGET', '192.168.77.2')
env = dict(os.environ, SSH_ASKPASS='/bin/true', SSH_ASKPASS_REQUIRE='force', DISPLAY=':0')


def guest(command):
    return sp.run(['setsid','-w','ssh','-o','ConnectTimeout=3','-o','LogLevel=ERROR',
                   '-o','StrictHostKeyChecking=no','-o','UserKnownHostsFile=/dev/null',
                   '-o','PreferredAuthentications=password','-o','PubkeyAuthentication=no',
                   '-o','NumberOfPasswordPrompts=1','root@'+target,command],
                  env=env, stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=6)


def reap(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=4)
        except sp.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=4)


def traffic(stack, output, label, duration, cancellation=None):
    cancellation = cancellation or Cancellation()
    runs = []
    for port, direction in [(5201, []), (5202, ['-R'])]:
        with cancellation.defer():
            handle = stack.enter_context((output / f'{label}-{port}.json').open('wb'))
            proc = sp.Popen(['iperf3', '-J', '-c', target, '-p', str(port),
                             '-t', str(duration)] + direction, stdout=handle, stderr=sp.STDOUT)
            stack.callback(reap, proc)
            runs.append(proc)
    return runs


def read_iperf(path):
    try:
        data = json.loads(path.read_text())
        intervals = data['intervals']
        data['start']['timestamp']['timesecs']
        if not intervals or not any(row['sum']['bytes'] > 0 for row in intervals):
            raise ValueError('no nonzero traffic intervals')
        for row in intervals:
            if row['sum']['start'] >= row['sum']['end']:
                raise ValueError('invalid interval bounds')
        return data
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise RuntimeError(f'No usable iperf interval evidence in {path}: {error}') from error


def require_overlap(result, samples, endpoint):
    """Cover each probe with host activity for every possible timestamp alignment."""
    base = result['start']['timestamp']['timesecs']
    spans = [(base + row['sum']['start'], base + row['sum']['end'])
             for row in result['intervals'] if row['sum']['bytes'] > 0]
    for sent, received in samples:
        covered = sent - 1
        for start, end in spans:
            if start <= covered <= end:
                covered = end
        if covered < received:
            raise RuntimeError(f'console probe or stop lacked interval activity at the {endpoint}')


def console(fd, number):
    marker='TUXFAIR%03d'%number
    cmd="printf '%s%s\\n' TUXFAIR %03d\n"%('%s','%s',number)
    sent = time.time()
    start=time.monotonic()
    os.write(fd,cmd.encode())
    buf=b''
    while time.monotonic()-start<3:
        if select.select([fd],[],[],0.1)[0]:
            try: buf+=os.read(fd,4096)
            except BlockingIOError: pass
            if marker.encode() in (line.strip() for line in buf.split(b'\n')[:-1]):
                return sent, time.time(), round((time.monotonic()-start)*1000,1)
    raise RuntimeError('console round trip timed out: '+repr(buf[-250:]))
def record_observation(output, event, **fields):
    try:
        with (output / 'observations.jsonl').open('a') as log:
            log.write(json.dumps(dict(event=event, **fields)) + '\n')
    except OSError as error:
        print(f'Cannot preserve fairness observation {event}: {error}', file=sys.stderr)


def probe_console(output, fd, number):
    record_observation(output, 'console-probe-start', probe=number, time=time.time())
    sent, received, latency = console(fd, number)
    record_observation(output, 'console-probe-reply', probe=number, sent=sent,
                       received=received, latency_ms=latency)
    return sent, received, latency


def stop_service(output, phase):
    record_observation(output, 'stop-start', phase=phase, time=time.time())
    try:
        sp.run(launcher + ['stop'], check=True, timeout=25)
    except BaseException as error:
        record_observation(output, 'stop-error', phase=phase, error=str(error))
        raise
    record_observation(output, 'stop-complete', phase=phase, exit_code=0)


def main():
    evidence = os.environ.get('TUXONAPE_VERIFY_CASE_DIAGNOSTICS')
    if evidence:
        output = Path(evidence)
        output.mkdir()
    else:
        output = Path(tempfile.mkdtemp(prefix='tuxonape-fairness-',
                                       dir=os.environ.get('TUXONAPE_VERIFY_ARTIFACTS')))
    cancellation = Cancellation()
    if os.geteuid() == 0:
        raise SystemExit('Run as an ordinary host user with cached sudo authorization')
    sp.run(['sudo', '-n', 'true'], check=True)
    if sp.run([str(root/'scripts/ape-linux'), '_service-running']).returncode == 0:
        raise SystemExit('Stop the existing APE service before the fairness test')
    if any(line.split()[0] in ('nvadsp', 'ape_linux_host')
           for line in Path('/proc/modules').read_text().splitlines()):
        raise SystemExit('Unload the existing APE or NVADSP module before testing')
    print('Fairness logs:', output, flush=True)
    runtime = MANAGED_LOG_DIR
    before = runtime_log_snapshot(runtime)
    with cleanup_scope(cancellation) as stack:
        cancellation.install(stack)
        # Snapshot after owned clients are reaped and service cleanup finishes.
        stack.callback(preserve_runtime_logs, runtime, before, output)
        # Register service cleanup before start, which can fail after launch.
        stop = stack.enter_context(ExitStack())
        stop.callback(stop_service, output, 'cleanup')
        sp.run(launcher + ['start', '--no-nat', 'buildroot'], check=True, timeout=60)
        for _ in range(30):
            if guest('true').returncode==0: break
            time.sleep(1)
        else: raise RuntimeError('guest SSH unavailable')
        if guest('iperf3 -s -D -p 5201 && iperf3 -s -D -p 5202').returncode:
            raise RuntimeError('could not start guest iperf servers')
        with cancellation.defer():
            fd = os.open("/run/tuxonape/ape-console", os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            stack.callback(os.close, fd)
        prior=termios.tcgetattr(fd)
        tty.setraw(fd)
        def expect(prompt):
            end=time.monotonic()+5
            data=b''
            while time.monotonic()<end:
                if select.select([fd],[],[],0.1)[0]:
                    data+=os.read(fd,4096)
                    if prompt in data: return
            raise RuntimeError('missing prompt '+repr(data[-180:]))
        os.write(fd,b'\n')
        expect(b'login:')
        os.write(fd,b'root\n')
        expect(b'# ')
        probe_console(output, fd, 0)
        samples = []
        with cleanup_scope(cancellation) as clients:
            trial = traffic(clients, output, 'trial', 10, cancellation)
            time.sleep(3)
            for sample in range(1, 6):
                samples.append(probe_console(output, fd, sample))
                time.sleep(1)
            for proc in trial:
                if proc.wait(timeout=20):
                    raise RuntimeError('iperf trial failed')
        with cleanup_scope(cancellation) as clients:
            active = traffic(clients, output, 'shutdown', 30, cancellation)
            time.sleep(4)
            last = probe_console(output, fd, 20)
            before_stop = time.time()
            if any(proc.poll() is not None for proc in active):
                raise RuntimeError('TCP traffic ended before shutdown')
            termios.tcsetattr(fd, termios.TCSANOW, prior)
            start = time.monotonic()
            stop_service(output, 'orderly')
            elapsed = time.monotonic() - start
            stop.pop_all()

        log = (runtime / 'ape-linux-service.log').read_text(encoding='utf-8', errors='backslashreplace')
        if 'APE guest completed orderly poweroff' not in log or 'forcing reset' in log:
            raise RuntimeError('guest did not power off before reset')
        raw = (runtime / 'ape-console.log').read_text(errors='replace')
        if 'reboot: Power down' not in raw:
            raise RuntimeError('final guest poweroff message missing from the raw log')
        rows = {}
        endpoints = {5201: 'host sender', 5202: 'host receiver'}
        for port, endpoint in endpoints.items():
            trial_data = read_iperf(output / f'trial-{port}.json')
            shutdown_data = read_iperf(output / f'shutdown-{port}.json')
            require_overlap(trial_data, [(sent, received) for sent, received, _ in samples], endpoint)
            require_overlap(shutdown_data, [(last[0], before_stop)], endpoint)
            rows[port] = round(trial_data['end']['sum_received']['bits_per_second'] / 1e6, 2)
            if rows[port] <= 0:
                raise RuntimeError(f'no receiver throughput on port {port}')
        result = dict(mbps=rows, interval_endpoints=endpoints,
                      console_ms=[sample[2] for sample in samples + [last]],
                      shutdown_seconds=round(elapsed, 3))
        (output / 'summary.json').write_text(json.dumps(result, indent=2) + '\n')
        print(result, flush=True)


if __name__ == '__main__':
    main()
