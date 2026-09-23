import json
import re

import pytest

from perfsage.scoped_preview import generate_scope_previews


@pytest.mark.parametrize('with_baseline', [True, False])
def test_operation_cards_and_ranking_use_delta_then_target_then_baseline(tmp_path, with_baseline):
    counts = [('small', 3, 1), ('improved', 1, 3), ('large', 5, 3),
              ('largest_delta', 4, 0), ('same', 5, 3)]
    operations = [dict(test_case_name='case', test_case_execution_id='1', operation_id=name,
        operation_name=name, operation_index=i, operation_start_time_us=i*1000000,
        operation_duration_s=1) for i, (name, _, _) in enumerate(counts)]
    raw = {}
    for side, column in [('target', 1)] + ([('baseline', 2)] if with_baseline else []):
        frames = [dict(op, application_name='app', trace_id=side, frame_id=op['operation_id']+str(j),
            frame_start_time_us=op['operation_start_time_us']+j*150000,
            frame_duration_ms=120, function_name='doFrame')
            for op, counts_row in zip(operations, counts) for j in range(counts_row[column])]
        raw[side] = dict(operations=operations, frames=frames, jank=list(frames), events=[])
    generate_scope_previews(tmp_path, raw_tables=raw, analysis_results=[])
    pages = json.loads((tmp_path/'scope_fragments.json').read_text(encoding='utf-8'))['pages']
    expected = (['largest_delta', 'large', 'same', 'small', 'improved'] if with_baseline
                else ['large', 'same', 'largest_delta', 'small', 'improved'])
    cards = re.findall(r'<article\b[^>]*><h2>(.*?)</h2>', pages['operation'])
    assert cards == expected
    # The first overview is the all-app/all-case ranking, in the same order.
    ranking = re.findall(r'class="chart-label">(.*?)</div>', pages['operation'])[:len(expected)]
    assert ranking == ['app / case / '+name for name in expected]
    assert '目标丢帧 <strong>18</strong> 帧' in pages['test-case']
