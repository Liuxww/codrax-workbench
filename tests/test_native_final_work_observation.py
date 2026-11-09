"""Final publication of measured sparse Running across both frame entries."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.frame_card_records import prepare
from perfsage.vnext.problem_overview import displayed_frame_problem
from test_native_frame_local_conclusion import trace
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('linked,known_root', [(False, False), (True, False), (True, True)])
def test_final_sparse_running_and_specific_root_priority(tmp_path, format, linked, known_root):
    path = trace(tmp_path / 'work.ftrace', leaf=known_root,
                 work=() if known_root else [(1_000_000, 2_000_000, 'smallWork')])
    lines = path.read_text(encoding='utf8').splitlines()
    if linked:
        # The renderer has a measured callback but no recorded scheduler rows.
        # Its Unknown remains factual; the known main Running still supports
        # a coverage observation. No CPU time is invented for the renderer.
        lines += ['RenderThread-101 (100) [000] .... 1.050000000: print: B|100|DrawFrame 42',
                  'RenderThread-101 (100) [000] .... 1.051000000: print: E']
    lines.sort(key=lambda line: float(line.split('.... ')[1].split(':')[0]))
    if format == 'text_ftrace':
        path.write_text('\n'.join(lines) + '\n', encoding='utf8')
    else:
        events = []
        for line in lines:
            tid, stamp, kind, body = re.search(r'-(\d+) \(\d+\).*? ([\d.]+): (\w+): (.*)', line).groups()
            fields = {'buf': body} if kind == 'print' else {
                key: int(value) if value.lstrip('-').isdigit() else value
                for key, value in re.findall(r'(\w+)=([^\s]+)', body)}
            events.append((round(float(stamp)*1e9), kind, int(tid), fields))
        path = capture(tmp_path / 'work.sys', events,
                       names={100: 'com.example.app', 101: 'RenderThread'}, processes={100: 100, 101: 100})
    source = _source('s', path, format=format, platform='all',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config(); config['frame_platform'] = 'guest'
    manifest = dict(run_id='final-work', config=config, sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'final-work', 'final-work', native_unit.implementation_identity(), output_profile='report')
    request.update(final_frame_results=True, frame_cards_only=True,
                   input_assets=[dict(source, cache_directory=str(tmp_path / 'facts'))])
    result = prepare(native_unit.execute(request), manifest)
    row = next(f for f in result['analysis']['findings'] if f['frame_card']['target']['vsync_id'] == 42)
    card = row['frame_card']; visible = displayed_frame_problem(card)
    if known_root:
        assert visible['label'] == 'measure高负载'
        assert not card['target'].get('frame_local_observation')
    else:
        assert visible['mechanism'] == 'unknown_cpu_execution'
        observation = card['target']['frame_local_observation']
        assert observation['observed_work_ns'] == 100_000_000
        assert observation['covered_running_ns'] == 1_000_000
        assert observation['unexplained_running_ns'] == 99_000_000
        assert observation['impact_duration_ns'] is None and observation['causal_claim'] is False
        if linked:
            assert {p['thread_id'] for p in observation['participants']} == {100, 101}
            assert next(p for p in observation['participants'] if p['thread_id'] == 101)['observed_running_ns'] == 0
