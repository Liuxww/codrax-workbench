"""Collect bounded, read-only Linux upload diagnostics without application imports."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit


def origin(value):
    parts = urlsplit(value)
    if (parts.scheme not in ('http', 'https') or not parts.hostname
            or parts.username or parts.password or parts.query or parts.fragment
            or parts.path not in ('', '/')):
        raise ValueError('Expected http(s)://host[:port] without credentials or paths')
    _ = parts.port
    return value.rstrip('/')


def command(args, timeout=5):
    try:
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=timeout, check=False)
        return f'exit={result.returncode}\n' + result.stdout.decode('utf-8', 'replace')[:18000]
    except subprocess.TimeoutExpired as exc:
        raw = exc.stdout or b''
        return f'TIMEOUT after {timeout}s\n' + raw.decode('utf-8', 'replace')[:18000]
    except OSError as exc:
        return f'UNAVAILABLE: {exc}'


def health(url, host=None):
    args = ['curl', '--noproxy', '*', '--connect-timeout', '4', '--max-time', '6',
            '-sS', '--max-filesize', '4096', '-w',
            '\nHTTP=%{http_code} DNS=%{time_namelookup}s TCP=%{time_connect}s '
            'TLS=%{time_appconnect}s first=%{time_starttransfer}s total=%{time_total}s\n']
    if host:
        args.extend(['-H', 'Host: ' + host])
    return command(args + [url + '/health'], timeout=8)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--url', help='Actual browser origin, if different from deployment config')
    args = parser.parse_args()
    if not sys.platform.startswith('linux'):
        parser.error('Run this collector on the production Linux server')
    root = args.root.resolve()
    try:
        config = json.loads((root / 'runtime/config/deployment.json').read_text(encoding='utf-8'))
        host = config['allowed_hosts'][0]
        if not isinstance(host, str) or any(c in host for c in '\r\n'):
            raise ValueError('Invalid configured Host')
        configured = origin(config['allowed_origins'][0])
        actual = origin(args.url) if args.url else configured
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        parser.error(f'Cannot read deployment address: {exc}')
    stamp = datetime.now().astimezone().strftime('%Y%m%d-%H%M%S%z')
    destination = root / 'runtime/logs' / f'upload-diagnostic-{stamp}-{os.getpid()}.txt'
    if not destination.parent.is_dir():
        parser.error('runtime/logs does not exist; confirm --root')
    try:
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as exc:
        parser.error(f'Cannot create private diagnostic file: {exc}')
    with os.fdopen(fd, 'w', encoding='utf-8') as report:
        def record(title, value):
            print(f'\n[{title}]\n{value}', file=report, flush=True)
            print(f'Collected: {title}', flush=True)

        record('context', f'time={stamp}\nconfigured_origin={configured}\n'
               f'actual_origin={actual}\nhost={host}\n'
               'Server probes bypass explicit proxy settings. No login or uploads performed.\n'
               'Report contains internal addresses and process metadata; do not commit it.')
        pid_result = command(['systemctl', 'show', 'perfsage', '-p', 'MainPID', '--value'])
        pid = pid_result.splitlines()[-1].strip()
        jobs = [
            ('revision', ['git', '-C', str(root), 'rev-parse', '--short', 'HEAD']),
            ('services', ['systemctl', 'show', 'perfsage', 'nginx', '-p', 'ActiveState',
                          '-p', 'SubState', '-p', 'MainPID', '-p', 'NRestarts',
                          '-p', 'TasksCurrent', '-p', 'TasksMax', '-p', 'LimitNOFILE']),
            ('listeners', ['ss', '-lnt']),
            ('socket_summary', ['ss', '-s']),
            ('connection_states', ['sh', '-c', "ss -tanH | awk '{n[$1]++} END {for (s in n) print s,n[s]}'"]),
            ('network_counters', ['nstat', '-az', 'TcpExtListenOverflows', 'TcpExtListenDrops', 'TcpRetransSegs']),
            ('memory', ['free', '-h']),
            ('vmstat', ['vmstat', '1', '3']),
            ('disk_io', ['iostat', '-xz', '1', '3']),
            ('disk_space', ['df', '-h', str(root / 'runtime/data')]),
            ('disk_inodes', ['df', '-i', str(root / 'runtime/data')]),
            ('filesystem', ['findmnt', '-T', str(root / 'runtime/data/service.sqlite')]),
        ]
        if pid.isdigit() and int(pid) > 0:
            jobs.append(('service_usage', ['pidstat', '-dru', '-p', pid, '1', '3']))
            try:
                record('service_fd', f'pid={pid}\nfd_count={len(list(Path(f"/proc/{pid}/fd").iterdir()))}\n'
                       + Path(f'/proc/{pid}/limits').read_text())
            except OSError as exc:
                record('service_fd', f'UNAVAILABLE: {exc}')
        # Short read-only SQL in a subprocess so even filesystem waits have a deadline.
        sql_probe = '''import sqlite3,sys,time
from pathlib import Path
from contextlib import closing
p=Path(sys.argv[1]).resolve(strict=True)
with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
    for label,sql in [("journal_mode","PRAGMA journal_mode"),("dataset","SELECT status FROM datasets ORDER BY created DESC,id DESC LIMIT 1"),("job","SELECT status FROM jobs ORDER BY created DESC,id DESC LIMIT 1")]:
        t=time.perf_counter();rows=db.execute(sql).fetchall()
        print(label,"ms=",round((time.perf_counter()-t)*1000,3),"rows=",rows,flush=True)
'''
        jobs.append(('readonly_sql', [sys.executable, '-c', sql_probe,
                                     str(root / 'runtime/data/service.sqlite')]))
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [(name, pool.submit(command, argv)) for name, argv in jobs]
            for name, future in futures:
                record(name, future.result())
        # Two rounds distinguish one refused connection from a repeatable condition.
        for sample in range(1, 3):
            with ThreadPoolExecutor(max_workers=3) as pool:
                probes = [
                    ('backend', pool.submit(health, 'http://127.0.0.1:8765', host)),
                    ('configured_entry', pool.submit(health, configured)),
                ]
                if actual != configured:
                    probes.append(('browser_entry', pool.submit(health, actual)))
                for name, future in probes:
                    record(f'health_{sample}_{name}', future.result())
        print(f'\nSaved: {destination}\nSend this file for review after checking internal addresses.\n'
              'UNAVAILABLE means missing tools or permissions, not a confirmed service fault.', flush=True)


if __name__ == '__main__':
    main()
