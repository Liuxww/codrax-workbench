"""Read execution logs without reading Trace, receipts or private configuration.

Durations from concurrent units are accumulated work, not end-to-end wall time.
Run with the service's combined stdout/stderr log to include native phases.
"""
import argparse
from collections import Counter
import json
import re


FIELDS = re.compile(r'\b([a-z_]+)=([^\s]+)')
SUMMARY_LOAD = re.compile(r'\[native_summary_(shared_store_build|preanalysis_facts|behavior_catalogue|profile_catalogue|profile_windows)\]')


def summarize(lines, *, scheduling_only=False):
    phases = {}
    windows = []
    waits = {}
    builds = Counter()
    summary = {}
    publication = {}
    writers = {}
    scheduling = []
    active = {}
    for line in lines:
        if scheduling_only and not ('stage=analysis_progress ' in line or 'stage=case_admission' in line
                                    or 'stage=execution_window ' in line or 'stage=unit_phase status=running' in line):
            continue
        values = dict(FIELDS.findall(line))
        stage = values.get('stage')
        run = values.get('run_id')
        status = values.get('status')
        if stage == 'analysis_progress' and status == 'started' and run:
            # Each pass owns a separate window, including retries of the same run.
            active[run] = dict(run_id=run, execution_pass=values['execution_pass'], status='incomplete',
                               total_traces=int(values['total_traces']), native_grants={},
                               admission_wait_seconds={})
            scheduling.append(active[run])
        current = active.get(run)
        if current is not None:
            if stage == 'case_admission':
                for key in ('jobs','capacity','input_workers','max_job_slots','main_ceiling','max_sources',
                            'unassigned_groups','unassigned_sources','case_groups','shared_groups','admitted','peak_reserved_slots'):
                    if key in values:
                        current[key] = int(values[key])
                current['parallel'] = values['parallel'] == 'True'
            elif stage == 'unit_phase' and values.get('phase') == 'native_execute' and status == 'running':
                grants = current['native_grants']
                width = values['workers']
                grants[width] = grants.get(width, 0) + 1
            elif stage == 'case_admission_wait' and status == 'ended':
                reasons = current['admission_wait_seconds']
                reason = values['reason']
                reasons[reason] = reasons.get(reason, 0.) + float(values['elapsed_s'])
            elif stage == 'execution_window' and 'granted_slot_s' in values:
                for key in ('wall_s','cpu_s','granted_slot_s','wait_slot_s','max_wait_s','tail_s','tail_slot_s'):
                    current[key] = float(values[key])
                current['allocated_workers'] = int(values['allocated_workers'])
                current['peak_granted'] = int(values['peak_granted'])
                wall = current['wall_s']
                if wall:
                    current['mean_cpu_cores'] = current['cpu_s'] / wall
                    current['mean_granted'] = current['granted_slot_s'] / wall
                if current['tail_s']:
                    current['tail_mean_granted'] = current['tail_slot_s'] / current['tail_s']
                if wall > current['tail_s']:
                    current['before_tail_mean_granted'] = (
                        (current['granted_slot_s'] - current['tail_slot_s']) / (wall - current['tail_s']))
                if 'tail_cpu_s' in values:
                    current['tail_cpu_s'] = float(values['tail_cpu_s'])
                    if current['tail_s']:
                        current['tail_mean_cpu_cores'] = current['tail_cpu_s'] / current['tail_s']
                    if wall > current['tail_s']:
                        current['before_tail_mean_cpu_cores'] = (
                            (current['cpu_s'] - current['tail_cpu_s']) / (wall - current['tail_s']))
            elif stage == 'analysis_progress' and status in ('completed', 'failed'):
                current['status'] = status
                del active[run]
        if scheduling_only:
            continue
        load = SUMMARY_LOAD.search(line)
        if load and 'wall_ms' in values:
            kind = load[1]
            if kind == 'shared_store_build' and 'source' in values:
                builds[values['source']] += 1
            row = summary.setdefault(kind, dict(calls=0, work_seconds=0.))
            row['calls'] += 1
            row['work_seconds'] += float(values['wall_ms']) / 1000
            if float(values.get('thread_cpu_ms', -1)) >= 0:
                row['thread_cpu_seconds'] = row.get('thread_cpu_seconds', 0.) + float(values['thread_cpu_ms']) / 1000
        elif '[native_summary_fact_cache]' in line and 'status' in values:
            kind = 'cache_' + values['status']
            if kind == 'cache_hit':
                kind += '_' + values.get('storage', 'unspecified')
            row = summary.setdefault(kind, dict(calls=0))
            row['calls'] += 1
            if kind == 'cache_resident' and 'total_bytes' in values:
                row['peak_resident_bytes'] = max(row.get('peak_resident_bytes', 0), int(values['total_bytes']))
            elif 'bytes' in values:
                row['bytes'] = row.get('bytes', 0) + int(values['bytes'])
            if 'wall_ms' in values:
                row['work_seconds'] = row.get('work_seconds', 0.) + float(values['wall_ms']) / 1000
        elif stage in ('analysis_persistence','result_encoding','analysis_render','artifact_publication',
                       'summary_native_query','summary_source_lock','result_writer'):
            if stage == 'result_writer':
                role = 'unscoped' if values.get('unit') == 'None' else 'unit'
                key = values['device'] + '.' + role
                row = writers.setdefault(key, dict(calls=0))
            elif stage.startswith('summary_'):
                row = summary.setdefault(stage, dict(calls=0))
            else:
                key = stage
                if 'terminal' in values:
                    key += '.terminal' if values['terminal'] == 'True' else '.intermediate'
                row = publication.setdefault(key, dict(calls=0))
                if 'bytes' in values and values.get('device') not in (None, 'None'):
                    device = values['device']
                    sizes = row.setdefault('bytes_by_device', {})
                    sizes[device] = sizes.get(device, 0) + int(values['bytes'])
            row['calls'] += 1
            for field, value in values.items():
                if field.endswith('_s'):
                    row[field] = row.get(field, 0.) + float(value)
                elif field in ('bytes','findings','pool_records'):
                    row[field] = row.get(field, 0) + int(value)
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
    if scheduling_only:
        return scheduling
    return dict(schema='comparison-timing-summary/1',
                duration_semantics='summed_work_overlapping_units_not_wall_time; native phases nested in unit.native_execute',
                publication=publication, writers_by_device=writers, summary=summary,
                shared_store_sources=dict(distinct=len(builds), repeated=sum(n>1 for n in builds.values()),
                                          additional_builds=sum(builds.values())-len(builds)),
                timing_notes='result_encoding is part of analysis_persistence; writer holds include rendering; '
                             'native queries include loads and cache IO; repeated source IDs alone do not prove redundant builds',
                execution_windows_seconds=windows,
                scheduling=scheduling,
                admission_wait_seconds=waits,
                phases=dict(sorted(phases.items(), key=lambda item: -item[1]['work_seconds'])),
                native_phase_logs_present=any(key.startswith('native.') for key in phases))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scheduling-only', action='store_true', help='Only print per-pass admission, grant and CPU statistics')
    parser.add_argument('log', nargs='+', help='Combined execution logs, each read once')
    args = parser.parse_args()

    def lines():
        for path in args.log:
            with open(path, encoding='utf8', errors='replace') as stream:
                yield from stream

    print(json.dumps(summarize(lines(), scheduling_only=args.scheduling_only), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
