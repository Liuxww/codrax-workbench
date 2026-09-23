import json
import re

from perfsage.operation_normalization import normalize_operations
from perfsage.scoped_preview import generate_scope_previews


def test_only_remaining_unresolved_operations_hide_timeline_without_losing_janks(tmp_path):
    names = ['open', 'prefix&unknown', 'open', 'prefix&UNMATCHED', 'close', 'Unknown']
    operations = normalize_operations([dict(test_case_name='case', test_case_execution_id='1',
        operation_id=str(i), operation_name=name, operation_index=i,
        operation_start_time_us=i*1000000, operation_duration_s=1)
        for i, name in enumerate(names)])
    assert operations[1]['operation_name'] == 'open'
    frames = [dict(op, application_name='app', trace_id='trace', frame_id=str(i),
        frame_start_time_us=i*1000000+1000, frame_duration_ms=120, function_name='doFrame')
        for i, op in enumerate(operations)]
    raw = {'target': dict(operations=operations, frames=frames, jank=list(frames), events=[])}
    generate_scope_previews(tmp_path, raw_tables=raw, analysis_results=[])
    pages = json.loads((tmp_path/'scope_fragments.json').read_text(encoding='utf-8'))['pages']
    cards = {re.search(r'<h2>(.*?)</h2>', card).group(1): card
             for card in re.findall(r'<article\b.*?</article>', pages['operation'], re.S)}
    for name in ('UNMATCHED', 'Unknown'):
        assert '目标丢帧 <strong>1</strong> 帧' in cards[name]
        assert 'frame-timeline' not in cards[name]
        assert '帧耗时时间轴' not in cards[name]
        assert '具体问题' not in cards[name]
    assert 'frame-timeline' in cards['open']
    assert '目标 3 帧' in cards['open']  # the repaired unknown fragment remains included
    assert 'frame-timeline' in cards['close']
    for level in ('application', 'test-case'):
        assert '目标丢帧 <strong>6</strong> 帧' in pages[level]
    assert 'UNMATCHED' in pages['test-case'] and 'Unknown' in pages['test-case']
