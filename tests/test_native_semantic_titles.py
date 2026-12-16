"""Semantic titles through the production ABI and final report projection."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.frame_card_records import prepare
from test_native_oh_frame_diagnosis import pipeline_request


CASES = [
    ('measure', '测量高负载'),
    ('H:Measure[Text][self:7][parent:2]', 'Text组件测量高负载'),
    ('H:Layout[Text][self:7][parent:2]', 'Text组件布局高负载'),
    ('H:CustomNodeUpdate name:ProductCard,id:7', 'ProductCard组件状态更新高负载'),
    ('H:CustomNode:BuildItem[ProductCardV3][self:7][parent:2]', '构建 ProductCardV3 组件高负载'),
    ('H:CustomNode:BuildRecycle[ProductCard][self:7][parent:2]', 'ProductCard组件复用构建高负载'),
    ('H:FrameNode[Image][id:7][parentId:2]::RenderTask', 'Image组件渲染更新高负载'),
    ('H:FlushAnimation', 'UI动画处理高负载'),
    ('H:FlushAnimationClosure', '动画回调处理高负载'),
    ('H:FlushTouchEvents', '触摸事件处理高负载'),
    ('H:FlushMessages', 'UI事务提交高负载'),
    ('H:FlushLayoutTask', 'UI布局任务高负载'),
    ('H:TextLayoutAlgorithm::MeasureContent', '文本内容测量高负载'),
    ('H:Builder:BuildLazyItem', '列表项按需构建高负载'),
    ('H:Et:123,1000000,1000000,RefreshProduct,1,[page.cpp(Update:20)]',
     'RefreshProduct事件回调处理（提交自 page.cpp::Update）高负载'),
    ('H:Et:123,1000000,1000000,42,1,[page.cpp(Update:20)]', '事件处理（提交自 page.cpp::Update）高负载'),
    ('UnknownBusinessWork', 'UnknownBusinessWork高负载'),
    ('measureCustomScore', 'measureCustomScore高负载'),
    ('H:ETCustomTask', 'H:ETCustomTask高负载'),
    ('H:Measure[Text][self:bad]', 'H:Measure[Text][self:bad]高负载'),
    ('H:CreateTaskMeasure[Text][self:7]', 'H:CreateTaskMeasure[Text]高负载'),
]


@pytest.fixture(scope='module')
def semantic_result(tmp_path_factory):
    directory = tmp_path_factory.mktemp('semantic-titles')
    request = pipeline_request(directory)
    events = []
    def event(t, body):
        events.append((t, len(events),
            f'app-100 (100) [000] .... {t:.9f}: {body}\n'))
    def span(a, b, name):
        event(a, f'print: B|100|{name}')
        event(b, 'print: E')
    event(.9, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R '
              '==> next_comm=app next_pid=100 next_prio=120')
    for index, (name, _) in enumerate(CASES):
        start = 1 + index * .2
        span(start, start + .1, f'H:ReceiveVsync name:WM_100 now:{int(start*1e9)} vsyncId:{index+1}')
        span(start + .0001, start + .0999, f'H:OnVsyncEvent now:{int(start*1e9)}')
        span(start + .001, start + .099, name)
    event(1 + len(CASES)*.2, 'sched_switch: prev_comm=app prev_pid=100 prev_prio=120 prev_state=S '
          '==> next_comm=swapper next_pid=0 next_prio=120')
    path = directory / 'pipeline.ftrace'
    path.write_text(''.join(row[2] for row in sorted(events)), encoding='utf8')
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    for source in (request['input_assets'][0], request['manifest']['sources'][0]):
        source['sha256'] = digest
    request.update(output_profile='report', final_frame_results=True, frame_cards_only=True)
    outcome = native_unit.execute(request)
    return prepare(outcome, request['manifest'])


@pytest.mark.parametrize('index,case', enumerate(CASES))
def test_known_aliases_unknown_fallback_and_final_card(semantic_result, index, case):
    raw, expected = case
    findings = sorted(semantic_result['analysis']['findings'], key=lambda row: row['start_ns'])
    finding = findings[index]
    causes = finding['frame_card']['target']['analysis_results']
    assert len(causes) == 1, causes
    primary = causes[0]
    assert primary['root_cause'] == expected, primary
    chart = finding['frame_card']['trace_evidence']['target']
    assert raw in {event.get('name') for track in chart['tracks'] for event in track['events']}
    assert primary['impact_duration_ns'] == 98_000_000
    # A translation must not leave an extra root with the same original call.
    primary_refs = {(m.get('thread_id'), m.get('start_ns'), m.get('end_ns'))
                    for m in primary.get('primary_function_markers', [])}
    for other in causes[1:]:
        if other.get('source') != 'deterministic_oh_frame_stage':
            continue
        refs = {(m.get('thread_id'), m.get('start_ns'), m.get('end_ns'))
                for m in other.get('trace_markers', [])}
        assert not primary_refs or refs != primary_refs, (primary, other)
