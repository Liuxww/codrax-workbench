"""CPU explanations share function self-Running; stage totals are context."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('window', [None, 200])
@pytest.mark.parametrize('family', ['oh', 'oh_below', 'gc', 'gc_below',
                                  'oh_layout', 'oh_layout_below', 'oh_build', 'oh_build_below',
                                  'oh_render', 'oh_render_below', 'oh_animation', 'oh_animation_below',
                                  'oh_input', 'oh_input_below', 'oh_transaction', 'oh_transaction_below',
                                  'network', 'network_below', 'commit', 'commit_below',
                                  'fault', 'fault_below', 'reclaim', 'reclaim_below'])
def test_cpu_explanations_exclude_observed_children(tmp_path, format, window, family):
    below = family.endswith('_below')
    family = family.removesuffix('_below')
    oh = family.startswith('oh')
    parent, mechanism = {
        'oh': ('H:FlushDirtyNodeUpdate', 'oh_ui_update_execution'),
        'oh_layout': ('H:FlushLayoutTask', 'oh_ui_layout_execution'),
        'oh_build': ('H:CustomNode:BuildItem', 'oh_ui_build_execution'),
        'oh_render': ('H:FlushRenderTask', 'oh_ui_render_task_execution'),
        'oh_animation': ('H:FlushAnimation', 'oh_ui_animation_execution'),
        'oh_input': ('H:FlushTouchEvents', 'oh_ui_input_execution'),
        'oh_transaction': ('H:FlushMessages', 'oh_ui_transaction_execution'),
        'gc': ('concurrent copying GC', 'gc_execution'),
        'network': ('HttpExec::RequestCallback', 'network_processing'),
        'commit': ('SQLiteSession#endTransaction', 'database_commit'),
        'fault': ('handle_mm_fault', 'memory_page_fault'),
        'reclaim': ('try_to_free_pages', 'memory_direct_reclaim'),
    }[family]
    frame = 'H:OnVsyncEvent now:1000000000 vsyncId:42' if oh else 'Choreographer#doFrame 42'
    events = [(-20, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120'),
              (-1, 'print: B|100|' + frame.replace('1000000000', '999000000').replace('42', '41')),
              (0, 'print: E'), (0, 'print: B|100|' + frame),
              (10, 'print: B|100|' + parent),
              (12 if below else 11, 'print: B|100|BusinessChild'),
              (88 if below else 81, 'print: E'),
              (90, 'print: E'), (100, 'print: E'),
              (110, 'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')]
    if format == 'text_ftrace':
        path = tmp_path/'work.ftrace'
        path.write_text(''.join(f'com.example.app-100 (100) [000] .... {1+ms/1000:.9f}: {body}\n'
                                for ms, body in events), encoding='utf8')
    else:
        rows = []
        for ms, body in events:
            kind, body = body.split(': ', 1)
            fields = {'buf': body} if kind == 'print' else {
                k: int(v) if v.lstrip('-').isdigit() else v
                for k, v in re.findall(r'(\w+)=([^\s]+)', body)}
            rows.append((1_000_000_000+ms*1_000_000, kind, 100, fields))
        path = capture(tmp_path/'work.sys', rows, names={100: 'com.example.app'}, processes={100: 100})
    source = _source('work', path, format=format, platform='openharmony' if oh else 'all',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config(); config['frame_platform'] = 'harmony' if oh else 'guest'
    data = _request(dict(run_id='self-running', config=config, sources=[source], metrics=[], local_scopes=[]),
                    'self-running', 'self-running', native_unit.implementation_identity(), output_profile='report')
    data.update(final_frame_results=True, frame_cards_only=True,
                input_assets=[dict(source, cache_directory=str(tmp_path/'facts'))])
    if window is not None:
        data['frame_fact_window_ms'] = window
    finding = next(f for f in native_unit.execute(data)['analysis']['findings'] if f['metric_kind'] == 'jank')
    causes = {c['root_cause_id']: c for c in finding.get('native_frame_explanations', [])}
    if family == 'oh_build':
        # Both producers prove the same single call. Keep the original specific
        # root while preserving its self-Running and threshold behavior.
        assert mechanism not in causes
        mechanism = 'harmony_custom_build'
    if below:
        assert mechanism not in causes
    else:
        cause = causes[mechanism]
        assert cause['impact_duration_ns'] == 10_000_000
        assert cause['measurement_basis'] == 'exclusive_running'
        assert cause['scheduler_state'] == 'running'
        assert cause['impact_is_additive'] is False
    assert 'oh_frame_diagnosis' not in finding
    assert 'native_oh_dependency_facts' not in finding


def test_stage_context_survives_saved_frame_projection_without_becoming_a_root():
    from perfsage.vnext.legacy_report_adapter import independent_frame_page
    context = dict(root_cause_id='presentation_render', root_cause='渲染阶段',
                   context_only=True, impact_admission='context_only',
                   stage_elapsed_ns=80_000_000, thread_id=100)
    primary = dict(mechanism='function_load', root_cause='业务函数高负载',
                   status='supported', impact_duration_ns=10_000_000, state='running')
    finding = dict(observation_id='context-projection', side='target', metric_kind='jank',
                   thread_id=100, start_ns=0, end_ns=100_000_000, scope={},
                   primary_conclusion=primary, hypotheses=[primary],
                   native_frame_explanations=[], native_frame_explanation_evidence=[context])
    page = independent_frame_page(finding, dict(has_baseline=False), {}, {})
    assert page['target']['stage_context'] == [context]
    assert all(row.get('root_cause_id') != 'presentation_render'
               for row in page['target']['analysis_results'])


def test_retired_oh_context_is_removed_from_new_and_historical_cards():
    from perfsage.vnext.frame_card_records import visible_card
    from perfsage.vnext.frame_card_report import SavedFrameCards
    page = dict(frame_key='legacy', target=dict(analysis_results=[]),
                oh_frame_diagnosis=dict(stages=[dict(id='old', exclusive_states_ns={'running': 80})]))
    assert 'oh_frame_diagnosis' not in visible_card(page)
    cards = SavedFrameCards.__new__(SavedFrameCards)
    cards.projection = None
    assert 'oh_frame_diagnosis' not in cards._project(page)
    assert 'oh_frame_diagnosis' in page
