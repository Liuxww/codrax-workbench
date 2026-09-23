"""IO focus and tables consume converted observations, never opaque cells."""
from copy import deepcopy
import json
import pandas as pd

from test_provider_v2 import Provider
from test_operation_first import prepared
from perfsage.provider_v2 import ProviderSession
from perfsage.provider_v2_bridge import engine_contexts
from perfsage.operation_investigation import resource_steps, resource_findings
from perfsage.system_perspectives import compare_system_observations
from perfsage.scoped_preview import system_tables
from perfsage.scope_evidence import compact_evidence


def converted_context(fail_baseline=False, empty_baseline=False):
    provider = Provider()
    session = ProviderSession(provider)
    case = session.load_case('case', mode='optimization')
    template = deepcopy(case['target']['frames'][0])
    case['baseline'] = deepcopy(case['target'])
    payloads = {}
    calls = []
    for side in ('target', 'baseline'):
        rows = []
        for index, counts in enumerate(([2, 3], [], [25]) if side == 'target' else
                                       ([], [], []) if empty_baseline else ([2], [2], [2])):
            raw = 'OPAQUE_%s_%s' % (side, index)
            payloads[raw] = [dict(file_name='/converted/cache.db', access_count=n) for n in counts]
            rows.append(dict(template, trace_id=side, frame_id=str(index), analysis_frame_id=str(index),
                             frame_start_time_us=index*150000, io_file_data=raw))
        case[side]['frames'] = rows
        case[side]['jank_frames'] = deepcopy(rows)

    def convert(raw_value):
        calls.append(raw_value)
        if fail_baseline and 'baseline' in raw_value:
            raise ValueError('conversion unavailable')
        return pd.DataFrame(payloads[raw_value], columns=['file_name', 'access_count'])

    provider.convert_io_file_data = convert
    return engine_contexts(case, session)['A'], calls


def test_focus_uses_converter_output_and_same_io_count_as_resource_table():
    context, calls = converted_context()
    observations = context['system_observations']
    _, audit = resource_steps(observations, prepared(context))
    finding = next(p for p in resource_findings(audit) if p['resource_comparison']['metric'] == 'io')
    view = next(v for v in compare_system_observations(observations) if v['kind'] == 'io')
    entry = view['entries'][0]
    comparison = finding['resource_comparison']
    assert len(calls) == 6
    assert comparison['object'] == entry['name'] == '/converted/cache.db'
    assert comparison['target'] == entry['target'] == 30
    assert comparison['baseline'] == entry['baseline'] == 6
    assert isinstance(entry['target'], int) and isinstance(entry['delta'], int)
    assert comparison['coverage'] == {'target': 3, 'baseline': 3}
    assert comparison['statistic'] == 'collected_access_count'
    assert finding['impact']['affected_frames'] == 2
    assert '增加 24 次' in finding['title']
    assert 'OPAQUE_' not in json.dumps(finding)
    assert 'OPAQUE_' not in system_tables(observations)
    assert '/converted/cache.db' in system_tables(observations)
    assert '<td>30</td><td>6</td><td>+24</td>' in system_tables(observations)
    html=compact_evidence(finding)
    assert '<b>30</b>' in html and '<b>6</b>' in html and '+24</span>' in html


def test_conversion_failure_never_falls_back_to_raw_io_or_zero():
    context, _ = converted_context(fail_baseline=True)
    _, audit = resource_steps(context['system_observations'], prepared(context))
    assert not resource_findings(audit)
    assert next(a for a in audit if a['metric'] == 'io')['baseline'] is None
    assert 'OPAQUE_' not in json.dumps(context)


def test_successfully_converted_empty_baseline_means_zero_in_both_views():
    context, _ = converted_context(empty_baseline=True)
    _, audit = resource_steps(context['system_observations'], prepared(context))
    finding = resource_findings(audit)[0]
    view = next(v for v in compare_system_observations(context['system_observations']) if v['kind'] == 'io')
    assert finding['resource_comparison']['baseline'] == view['entries'][0]['baseline'] == 0
