"""Read execution logs without reading Trace, receipts or private configuration.

Durations from concurrent units are accumulated work, not end-to-end wall time.
Run with the service's combined stdout/stderr log to include native phases.
"""
import argparse
import json
import re


FIELDS = re.compile(r'\b([a-z_]+)=([^\s]+)')


def summarize(lines):
    phases = {}
    windows = []
    waits = {}
    for line in lines:
        values = dict(FIELDS.findall(line))
        group = None
        if '[native_phase]' in line and values.get('status') in ('completed', 'failed'):
            group = 'native'
            seconds = float(values['elapsed_ms']) / 1000
        elif values.get('stage') == 'unit_phase' and values.get('status') in ('completed', 'failed'):
            group = 'unit'
            seconds = float(values['elapsed_s'])
        elif values.get('stage') == 'native_reduce' and values.get('status') == 'phase_completed':
            group = 'reduce'
            seconds = float(values['phase_elapsed_s'])
        elif values.get('stage') == 'execution_window':
            windows.append(float(values['wall_s']))
        elif values.get('stage') == 'case_admission_wait' and values.get('status') == 'ended':
            reason = values['reason']
            waits[reason] = waits.get(reason, 0.) + float(values['elapsed_s'])
        if group is not None:
            key = group + '.' + values['phase']
            row = phases.setdefault(key, dict(calls=0, failed=0, work_seconds=0., max_call_seconds=0.))
            row['calls'] += 1
            row['failed'] += values['status'] == 'failed'
            row['work_seconds'] += seconds
            row['max_call_seconds'] = max(row['max_call_seconds'], seconds)
            if group == 'unit' and 'sources' in values:
                row['source_visits'] = row.get('source_visits', 0) + int(values['sources'])
    return dict(schema='comparison-timing-summary/1',
                duration_semantics='summed_work_overlapping_units_not_wall_time; native phases nested in unit.native_execute',
                execution_windows_seconds=windows,
                admission_wait_seconds=waits,
                phases=dict(sorted(phases.items(), key=lambda item: -item[1]['work_seconds'])),
                native_phase_logs_present=any(key.startswith('native.') for key in phases))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', nargs='+', help='Combined execution logs, each read once')
    args = parser.parse_args()

    def lines():
        for path in args.log:
            with open(path, encoding='utf8', errors='replace') as stream:
                yield from stream

    print(json.dumps(summarize(lines()), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
