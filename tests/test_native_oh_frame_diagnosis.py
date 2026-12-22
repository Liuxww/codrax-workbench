"""Source-shaped OH stage evidence through the production native ABI."""
import hashlib
from contextlib import nullcontext

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source


def pipeline_request(tmp_path, *, sync=True, render_parent='RenderFrame',
                     transaction='[pid:100, index:1]', lost=False, unknown=False, with_frequency=False,
                     dependencies=False, selection='[100,1] [200,2]',
                     deferred='cache[100,1] cache[200,2]', deferred_cycles=1,
                     cache_wait_blocked=False, submit_in_ui=False, record_wakeup=True,
                     build_spans=((1.003, 1.022, 'CustomNode:BuildItem Example'),)):
    events=[]
    names={100:'com.first.app',200:'com.second.app',300:'render_service',301:'UniRender'}
    cpus={tid:i for i,tid in enumerate(names)}
    def event(t,tid,payload):
        pid=300 if tid==301 else tid
        events.append((t,len(events),f'{names[tid]}-{tid} ({pid}) [{cpus[tid]:03d}] .... {t:.9f}: {payload}\n'))
    def span(tid,a,b,name):
        event(a,tid,f'print: B|{300 if tid==301 else tid}|H:{name}')
        event(b,tid,'print: E')
    for tid in names:
        if not unknown or tid!=301:
            event(.9,tid,f'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm={names[tid]} next_pid={tid} next_prio=120')
        if with_frequency:
            for stamp in (.89, 1.31):
                event(stamp, tid, f'cpu_frequency: state=2000000 cpu_id={cpus[tid]}')
        # Explicit process identity is independent of scheduler coverage.
        span(tid,.91,.911,'identity')
    span(100,1.,1.1,'ReceiveVsync name:WM_100 now:1000000000 vsyncId:41')
    span(100,1.0001,1.0999,'OnVsyncEvent now:1000000000')
    span(100,1.001,1.099,'UIVsyncTask[timestamp:1000000000][vsyncID:41][instanceID:6]')
    span(100,1.002,1.024,'FlushDirtyNodeUpdate')
    for begin, end, name in build_spans:
        span(100, begin, end, name)
    span(100,1.025,1.085,'UITaskScheduler::FlushTask')
    span(100,1.026,1.065,'FlushLayoutTask')
    span(100,1.027,1.043,'Measure[Text][self:7][parent:2]')
    span(100,1.045,1.060,'Layout[Text][self:7][parent:2]')
    span(100,1.067,1.084,'FlushRenderTask 90')
    span(100,1.068,1.082,'FrameNode[Text][id:7][parentId:2]::RenderTask')
    span(200,1.,1.004,'ReceiveVsync name:WM_200 now:1000000000 vsyncId:41')
    span(200,1.0001,1.0039,'OnVsyncEvent now:1000000000')
    span(300,1.009,1.091,'ReceiveVsync name:rs now:1009000000 vsyncId:99')
    span(300,1.010,1.090,'RSMainThread::DoComposition')
    span(300,1.012,1.042,'RSMainThread::ProcessCommandUni '+selection)
    span(300,1.013,1.025,transaction)
    span(300,1.026,1.035,'[pid:200, index:2]')
    span(300,1.044,1.070,'QuickPrepareSurfaceRenderNode nodeId[429496729601]')
    span(300,1.071,1.080,'Animate [nodeSize, totalAnimationSize] is [1, 2]')
    if sync:
        span(301,1.1,1.180,render_parent)
        span(301,1.101,1.130,'Sync')
        span(301,1.131,1.132,'UnlockMainThread')
    span(301,1.135,1.148,'Render vsyncId: 99')
    span(301,1.136,1.147,'RSSurfaceRenderNodeDrawable::OnDraw[app](0, 0, 2, 2), id:1')
    span(301,1.140,1.145,'RSSurfaceRenderNodeDrawable::OnDraw[hidden](0, 0, 2, 2) occlusion skip, id:2')
    if dependencies:
        span(100,1.005 if submit_in_ui else .94,1.006 if submit_in_ui else .941,
             'MarshRSTransactionData transactionFlag:[100,1] timestamp:940000000')
        span(200,.942,.943,'MarshRSTransactionData transactionFlag:[200,2] timestamp:942000000')
        for cycle in range(deferred_cycles):
            offset=.02*cycle
            span(300,.959+offset,.969+offset,f'ReceiveVsync name:rs now:{959000000+20000000*cycle} vsyncId:{97+cycle}')
            span(300,.960+offset,.968+offset,'RSMainThread::DoComposition')
            span(300,.961+offset,.967+offset,'RSMainThread::ProcessCommandUni '+deferred)
        span(301,1.1362,1.1385,'RSSubThread::DrawableCache [surface] id:[429496729601]')
        span(301,1.137,1.138,'RsSubThreadCache::SubDraw[surface] 429496729601, w:2.0 h:2.0, isHigh:0')
        span(301,1.1388,1.1392,'HandleSubThreadNode wait 0 429496729601')
        span(301,1.1393,1.1395,'HandleSubThreadNode wait 1 429496729601')
        if cache_wait_blocked:
            event(1.13885,301,'sched_switch: prev_comm=UniRender prev_pid=301 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
            if record_wakeup:
                event(1.13915,300,'sched_wakeup: comm=UniRender pid=301 prio=120 target_cpu=3')
            event(1.13915,301,'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=UniRender next_pid=301 next_prio=120')
    if sync and not unknown:
        event(1.105,301,'sched_switch: prev_comm=UniRender prev_pid=301 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
        if record_wakeup:
            event(1.125,300,'sched_wakeup: comm=UniRender pid=301 prio=120 target_cpu=3')
        event(1.125,301,'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=UniRender next_pid=301 next_prio=120')
    for tid in names:
        if not unknown or tid!=301:
            event(1.3,tid,f'sched_switch: prev_comm={names[tid]} prev_pid={tid} prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path=tmp_path/'pipeline.ftrace'
    path.write_text(('# LOST 2 EVENTS\n' if lost else '')+''.join(e[2] for e in sorted(events)),encoding='utf8')
    source=_source('target',path,platform='openharmony',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='harmony'
    request=_request(dict(run_id='oh-pipeline',config=config,sources=[source],metrics=[],local_scopes=[]),
                     'oh-pipeline','oh-pipeline',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    return request


def execute(tmp_path,**options):
    return native_unit.execute(pipeline_request(tmp_path,**options))


def build_card_roots(tmp_path, spans):
    from perfsage.vnext.frame_card_records import prepare
    request = pipeline_request(tmp_path, build_spans=spans)
    request.update(output_profile='report', final_frame_results=True, frame_cards_only=True)
    result = prepare(native_unit.execute(request), request['manifest'])
    finding, = [row for row in result['analysis']['findings'] if row['thread_id'] == 100]
    return {row['root_cause_id']: row for row in finding['frame_card']['target']['analysis_results']}


def test_build_item_component_contributions_in_frame_card(tmp_path):
    # The first marker has no name. A nested call contributes to its own
    # component, including when the reuse ID and parent have different names.
    def marker(name, node):
        return (f'CustomNode:BuildItem [{name}][self:{node}][parent:9][frameRound:1]'
                '[reuseId:Pool][parentCustomNode:Screen[9]]')
    roots = build_card_roots(tmp_path, [
        (1.003, 1.022, 'CustomNode:BuildItem'),
        (1.004, 1.014, marker('TileV3', 10)), (1.005, 1.011, marker('Badge', 11)),
        (1.015, 1.021, marker('TileV3', 12))])
    for key in ('harmony_custom_build', 'oh_ui_build_execution'):
        row = roots[key]
        assert row['impact_duration_ns'] == 19_000_000
        assert row['root_cause'].startswith('构建 TileV3、Badge 等组件')
        assert '19.00 ms' in row['evidence']
        assert 'TileV3 10.00 ms' in row['evidence'] and 'Badge 6.00 ms' in row['evidence']
        assert '未识别组件 3.00 ms' in row['evidence']
        assert 'Pool' not in row['root_cause'] and 'Screen' not in row['root_cause']
        assert [(item['component'], item['calls'], item['running_us']) for item in row['build_items']] == [
            ('TileV3', 2, 10000), ('Badge', 1, 6000)]


def test_build_item_top_five_before_marker_cap(tmp_path):
    spans = [(1.003+i*.001, 1.0035+i*.001,
              f'CustomNode:BuildItem [Item{i % 6}][self:{i}][parent:9]') for i in range(17)]
    spans.append((1.020, 1.023, 'CustomNode:BuildItem [Last][self:21][parent:9]'))
    frame = next(f for f in execute(tmp_path, with_frequency=True, build_spans=spans)['analysis']['findings']
                 if f['thread_id'] == 100)
    fn = next(row for row in frame['frame_attribution']['functions'] if row.get('specialty') == 'harmony_custom_build')
    assert fn['calls'] == 18
    assert [item['component'] for item in fn['build_items']] == ['Last', 'Item0', 'Item1', 'Item2', 'Item3']
    assert fn['build_items'][1] == dict(component='Item0', calls=3, running_us=1500, load_us=1500)


@pytest.mark.parametrize('marker,expected', [
    ('PartialGC::Mark', 'gc_execution'), ('glCompileShader', 'shader_compile'),
    ('ShaderCache::Miss', 'shader_cache_miss'),
    ('shader_cache: load/compile shaders, use_cache:0', 'shader_cache_cpu'),
    ('shader_cache: load/compile shaders, use_cache:1', 'shader_cache_cpu'),
])
def test_runtime_issue_specialty(tmp_path, marker, expected):
    result = execute(tmp_path, with_frequency=True, build_spans=[(1.003, 1.022, marker)])
    frame = next(f for f in result['analysis']['findings'] if f['thread_id'] == 100)
    assert any(row.get('specialty') == expected and row['running_us'] == 19000
               for row in frame['frame_attribution']['functions'])


def test_build_item_keeps_unrelated_build_work_separate(tmp_path):
    roots = build_card_roots(tmp_path, [
        (1.003, 1.014, 'CustomNode:BuildItem [Card][self:1][parent:0]'),
        (1.015, 1.022, 'Build')])
    specific = roots['harmony_custom_build']
    assert specific['root_cause'] == '构建 Card 组件高负载'
    assert specific['impact_duration_ns'] == 11_000_000
    generic = roots['oh_ui_build_execution']
    assert generic['impact_duration_ns'] == 18_000_000
    assert 'Card 11.00 ms' in generic['evidence']
    assert '其他构建 7.00 ms' in generic['evidence']


def test_oh_load_nested_work_and_overhead(tmp_path):
    roots = build_card_roots(tmp_path, [
        (1.003, 1.013, 'CustomNodeUpdate name:ProductCardV3,id:42'),
        (1.014, 1.022, 'CustomNodeUpdate name:CartItem,id:44')])
    update = roots['oh_ui_update_execution']
    assert update['root_cause'] == '更新 ProductCardV3、CartItem 等组件高负载'
    assert '更新 ProductCardV3 10.00 ms，更新 CartItem 8.00 ms，状态刷新 4.00 ms' in update['evidence']
    layout = roots['oh_ui_layout_execution']
    assert '测量 Text 16.00 ms，布局 Text 15.00 ms，布局调度 8.00 ms' in layout['evidence']
    assert '渲染更新 Text 14.00 ms，渲染更新调度 3.00 ms' in roots['oh_ui_render_task_execution']['evidence']
    for key, ms in [('oh_ui_update_execution', 22), ('oh_ui_layout_execution', 39),
                    ('oh_ui_render_task_execution', 17), ('harmony_dirty_layout', 8)]:
        row = roots[key]
        assert row['root_cause'].endswith('高负载')
        assert row['impact_duration_ns'] == ms * 1_000_000
        assert f'排他 Running {ms:.2f} ms，等效大核 {ms:.2f} ms' in row['evidence']
        assert '缺频点未折算）' in row['evidence']
        assert f'影响时长 {ms:.2f} ms' in row['evidence']


@pytest.mark.parametrize('first,second,key,title', [
    ('FlushAnimation', 'FlushAnimationClosure', 'oh_ui_animation_execution', 'UI动画'),
    ('FlushTouchEvents [A]', 'FlushTouchEvents [B]', 'oh_ui_input_execution', 'UI输入处理'),
    ('FlushMessages [A]', 'FlushMessages [B]', 'oh_ui_transaction_execution', 'UI事务提交'),
    ('Builder:BuildLazyItem', 'ListLayoutAlgorithm::MeasureListItem', 'harmony_lazy_build', '列表项构建与测量'),
    ('CustomNode:BuildRecycle [Card][self:1][parent:7][reuseId:pool]',
     'CustomNode:BuildItem [Tile][self:2][parent:7]', 'oh_ui_build_execution', 'UI组件构建（Card、Tile）'),
])
def test_oh_load_combined_calls(tmp_path, first, second, key, title):
    roots = build_card_roots(tmp_path, [(1.003, 1.013, first), (1.014, 1.022, second)])
    assert roots[key]['root_cause'] == title + '高负载'
    assert '调用 2 次，影响时长 18.00 ms' in roots[key]['evidence']
    if key == 'harmony_lazy_build':
        assert '列表项按需构建 10.00 ms，列表项测量 8.00 ms' in roots[key]['evidence']
    if key == 'oh_ui_build_execution':
        assert '复用构建 Card 10.00 ms，构建 Tile 8.00 ms' in roots[key]['evidence']


@pytest.mark.parametrize('marker,action', [('JSView: ExecuteRerender', '组件重新渲染'), ('aboutToAppear', '组件出现回调')])
def test_oh_load_bound_callback(tmp_path, marker, action):
    roots = build_card_roots(tmp_path, [
        (1.003, 1.022, 'CustomNodeUpdate name:ProductCardV3,id:42'),
        (1.004, 1.021, marker)])
    row = roots['function_load']
    assert row['root_cause'] == action + '（关联 ProductCardV3）高负载'
    assert '已绑定 17.000 ms' in row['evidence']


def test_oh_load_partial_binding_keeps_total_separate(tmp_path):
    roots = build_card_roots(tmp_path, [
        (1.003, 1.014, 'CustomNodeUpdate name:ProductCardV3,id:42'),
        (1.004, 1.013, 'aboutToAppear'),
        (1.015, 1.023, 'aboutToAppear')])
    row = roots['function_load']
    assert row['root_cause'] == '组件出现回调（部分关联 ProductCardV3）高负载'
    assert '影响时长 17.00 ms' in row['evidence']
    assert '已绑定 9.000 ms' in row['evidence']


def test_build_item_without_name_does_not_use_metadata(tmp_path):
    roots = build_card_roots(tmp_path, [
        (1.003, 1.022, 'CustomNode:BuildItem [self:7][parent:3][reuseId:Pool]')])
    assert 'oh_ui_build_execution' not in roots
    row = roots['harmony_custom_build']
    assert row['root_cause'] == '构建自定义组件（名称未识别）高负载'
    assert '未识别组件 19.00 ms' in row['evidence']


@pytest.mark.parametrize("selection, transaction, expected", [
    ("[100,1]", "[pid:100, index:1]", True),
    ("cache[100,1]", "[pid:100, index:1]", False),
    ("[100,1]", "[pid:100, index:3]", False),
    ("[909,1]", "[pid:909, index:1]", False),
])
def test_rs_ledger_requires_batch_identity_and_observed_process(tmp_path, selection, transaction, expected):
    analysis = execute(tmp_path, with_frequency=True, selection=selection, transaction=transaction)["analysis"]
    ledger = next(r["frame_attribution"] for r in analysis["findings"] if r["thread_id"] == 300)
    items = [row for row in ledger["functions"] if row.get("specialty") == "oh_rs_transaction_handling"]
    assert sum(ledger["totals_us"].values()) == ledger["duration_us"]
    assert bool(items) is expected
    if expected:
        assert items[0]["load_us"] == 12000
        assert "com.first.app" in items[0]["condition_evidence"]
        assert "pid:200" not in items[0]["condition_evidence"]


def test_ui_stages_preserve_ui_statistics_and_primary(tmp_path):
    analysis=execute(tmp_path)['analysis']
    assert analysis['frame_inventory']['frame_count']==3
    assert analysis['frame_inventory']['observed_anomaly_frame_count']==2
    frames={row['frame_attribution']['domain']:row for row in analysis['findings']}
    assert frames['rs']['thread_id']==300 and frames['rs']['scope']['vsync_id']==99
    finding=frames['ui']
    assert finding['thread_id']==100 and finding['scope']['vsync_id']==41
    assert 'oh_frame_diagnosis' not in finding
    assert 'native_oh_dependency_facts' not in finding
    assert finding['primary_conclusion']['impact_duration_ns']>0
    causes={c['root_cause_id']:c for c in finding['native_frame_explanations']}
    assert 'harmony_custom_build' in causes
    assert 'oh_ui_build_execution' not in causes
    assert causes['harmony_custom_build']['measurement_basis']=='exclusive_running'


def test_capture_loss_does_not_publish_confirmed_stage_explanations(tmp_path):
    analysis=execute(tmp_path,lost=True)['analysis']
    for finding in analysis['findings']:
        assert 'oh_frame_diagnosis' not in finding
        assert not any(c.get('source')=='deterministic_oh_frame_stage' and c.get('status')=='supported'
                       for c in finding['native_frame_explanations'])


def test_fact_reopen_preserves_ui_stage_measurements(tmp_path):
    data=pipeline_request(tmp_path,dependencies=True)
    first=native_unit.execute(data)
    data['input_assets']=first['continuation']['assets']
    second=native_unit.execute(data)
    def diagnoses(result):
        a=result['analysis']
        return [f['native_frame_explanations'] for f in a['findings']]
    assert diagnoses(first)==diagnoses(second)


def test_saved_native_unit_reduction_keeps_stage_evidence(tmp_path):
    from perfsage.vnext.native_checkpoints import _save_outcome
    from perfsage.vnext.native_execution import _reduce
    data=pipeline_request(tmp_path,dependencies=True);out=native_unit.execute(data)
    (tmp_path/'units').mkdir()
    reference=_save_outcome(tmp_path/'units',data,out,lambda:nullcontext(),lambda:False)
    reduced=_reduce(data['manifest'],[reference],'oh-pipeline',native_unit.implementation_identity(),cancelled=lambda:False)
    assert 'oh_frame_diagnosis' not in reduced['findings'][0]
    assert 'oh_frame_diagnosis' not in out['analysis']['findings'][0]
    assert 'oh_rs_analysis' not in reduced


def test_dependency_collection_does_not_change_ui_metrics_or_primary(tmp_path):
    baseline=tmp_path/'baseline';baseline.mkdir()
    enriched=tmp_path/'enriched';enriched.mkdir()
    before=execute(baseline)['analysis']
    after=execute(enriched,dependencies=True,deferred_cycles=0)['analysis']
    # These inputs deliberately contain different numbers of evidence events;
    # raw source_fact_inventory is not a UI frame statistic. Exact inventory
    # compatibility is separately checked with old/new libraries on ONE Trace.
    ui_stats=lambda a:{k:v for k,v in a['frame_inventory'].items() if k!='source_fact_inventory'}
    assert ui_stats(before)==ui_stats(after)
    assert [s['application_frame_count'] for s in before['frame_inventory']['source_fact_inventory']]==[
        s['application_frame_count'] for s in after['frame_inventory']['source_fact_inventory']]
    assert before['metrics']==after['metrics']
    def original_primary(analysis):
        return [{k:v for k,v in f['primary_conclusion'].items()
                 if k in {'id','cause','name','root_cause','root_cause_id','impact_duration_ns','impact_duration_ms','mechanism'}}
                for f in analysis['findings']]
    assert original_primary(before)==original_primary(after)
    deferred=tmp_path/'deferred';deferred.mkdir()
    extra=execute(deferred,dependencies=True,deferred_cycles=1)['analysis']
    assert extra['frame_inventory']['frame_count']==after['frame_inventory']['frame_count']+1
    assert extra['frame_inventory']['observed_anomaly_frame_count']==after['frame_inventory']['observed_anomaly_frame_count']
    assert original_primary(extra)==original_primary(after)


def test_no_dedicated_oh_context_products_are_generated(tmp_path):
    result=execute(tmp_path,dependencies=True,submit_in_ui=True,deferred_cycles=0)['analysis']
    assert result['frame_inventory']['frame_count']==3
    assert {(row['thread_id'],row['scope']['vsync_id']) for row in result['findings']}=={(100,41),(300,99)}
    for finding in result['findings']:
        assert 'oh_frame_diagnosis' not in finding
        assert 'native_oh_dependency_facts' not in finding
        assert all('stage_running_ns' not in cause.get('measurement_context', {})
                   for cause in finding.get('native_frame_explanations', []))
