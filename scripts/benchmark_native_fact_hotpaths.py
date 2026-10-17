"""Fresh-process native build/recovery and optional Trace Streamer export audit.

Complete persisted facts must match the preserved first reference. Export cost
is a parser-stage comparison, not an equivalent complete analysis workload.
OS caches are not evicted; alternate before/after order across repetitions.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024**2), b''):
            result.update(block)
    return result.hexdigest()


def worker(request):
    os.environ['PERFSAGE_NATIVE_LIBRARY'] = request['library']
    os.environ['PERFSAGE_INTERVAL_LIBRARY'] = request['library']
    from perfsage.native_facts import NativeFacts
    started = time.perf_counter()
    cpu = time.process_time()
    if request['mode'] == 'build':
        facts = NativeFacts.build(request['source'], max_bytes=2 * 1024**3, max_events=20_000_000)
    else:
        facts = NativeFacts.open(request['source'])
    ready = time.perf_counter()
    ready_cpu = time.process_time()
    with facts:
        facts.save(request['facts'])
    saved = time.perf_counter()
    return dict(ready_seconds=ready-started, ready_cpu_seconds=ready_cpu-cpu,
                save_seconds=saved-ready, seconds=saved-started,
                cpu_seconds=time.process_time()-cpu)


def monitor(command, folder, cwd=ROOT):
    import psutil
    peak = 0
    started = time.perf_counter()
    with (folder / 'console.log').open('wb') as log:
        process = subprocess.Popen(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT)
        root = psutil.Process(process.pid)
        try:
            while process.poll() is None:
                if time.perf_counter()-started > 600:
                    raise TimeoutError('benchmark exceeded 600 seconds: ' + str(folder))
                try:
                    rss = 0
                    for member in [root, *root.children(recursive=True)]:
                        try:
                            rss += member.memory_info().rss
                        except psutil.Error:
                            pass
                    peak = max(peak, rss)
                except psutil.Error:
                    pass
                time.sleep(.05)
        finally:
            if process.poll() is None:
                try:
                    for member in root.children(recursive=True):
                        try:
                            member.kill()
                        except psutil.Error:
                            pass
                    root.kill()
                except psutil.Error:
                    pass
                process.wait()
    if process.returncode:
        raise RuntimeError('benchmark child failed: ' + str(folder / 'console.log'))
    return dict(wall_seconds=time.perf_counter()-started, peak_tree_rss_bytes=peak)


def native(source, library, folder, mode):
    folder.mkdir(parents=True)
    request = dict(source=str(source), library=str(library), mode=mode,
                   facts=str(folder / 'complete.psfacts'))
    write(folder / 'request.json', request)
    result = monitor([sys.executable, str(Path(__file__).resolve()),
                      '--worker', str(folder / 'request.json')], folder)
    result.update(json.loads((folder / 'result.json').read_text(encoding='utf-8')),
                  facts=request['facts'], fact_sha256=digest(Path(request['facts'])))
    write(folder / 'audit.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sources', nargs='*', type=Path)
    parser.add_argument('--before', type=Path)
    parser.add_argument('--after', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--repeats', type=int, default=2)
    parser.add_argument('--official', action='store_true')
    parser.add_argument('--recovery', action='store_true', help='Also measure recovery in a separate process')
    parser.add_argument('--worker', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        write(args.worker.parent / 'result.json', worker(json.loads(args.worker.read_text(encoding='utf-8'))))
        return 0
    if not args.sources or not args.before or not args.after or not args.output or args.repeats < 1:
        parser.error('sources, --before, --after, --output and positive --repeats are required')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    libraries = dict(before=args.before.resolve(), after=args.after.resolve())
    audit = dict(protocol='fresh processes; OS caches not evicted; 50 ms process-tree RSS',
                 libraries={key: dict(path=str(path), sha256=digest(path)) for key, path in libraries.items()},
                 runs=[])
    for index, source in enumerate(path.resolve() for path in args.sources):
        reference = None
        for repeat in range(args.repeats):
            row = dict(source=str(source), source_sha256=digest(source), repeat=repeat)
            for label in ('before', 'after') if repeat % 2 == 0 else ('after', 'before'):
                folder = output / str(index) / str(repeat) / label
                row[label] = native(source, libraries[label], folder / 'build', 'build')
                if reference is None:
                    reference = row[label]['fact_sha256']
                row[label]['byte_identical'] = row[label]['fact_sha256'] == reference
                if args.recovery:
                    restored = native(Path(row[label]['facts']), libraries[label], folder / 'restore', 'restore')
                    restored['byte_identical'] = restored['fact_sha256'] == reference
                    row[label]['restore'] = restored
            if args.official:
                from perfsage.trace_streamer import executable
                tool = executable(dict(enabled=True))
                if tool is None:
                    raise RuntimeError('Trace Streamer executable unavailable')
                folder = output / str(index) / str(repeat) / 'official'
                folder.mkdir(parents=True)
                command = [str(tool.resolve()), source.as_posix(), '-e', (folder / 'export.db').as_posix()]
                if sys.platform == 'win32':
                    command += ['-tn', '1']
                command += ['-l', 'E']
                row['official_export'] = monitor(command, folder, cwd=tool.parent)
                row['official_export']['executable_sha256'] = digest(tool)
            audit['runs'].append(row)
            write(output / 'audit.json', audit)
            print(json.dumps(row), flush=True)
    return 0 if all(row[label]['byte_identical'] and
                    (not args.recovery or row[label]['restore']['byte_identical'])
                    for row in audit['runs'] for label in libraries) else 1


if __name__ == '__main__':
    raise SystemExit(main())
