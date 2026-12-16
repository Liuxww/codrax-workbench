"""Independent window distributions and claim binding, including native comparisons."""
import pytest

from perfsage import native_unit
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.trace_evidence import TraceEvidence


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
def test_native_group_direction_and_review(platform):
    evidence=TraceEvidence()
    evidence.record(page(platform,[(1,'target',11_000_000,1,True),(2,'target',3_000_000,2,True),
                                   (3,'target',0,3,True),(4,'target',21_000_000,3,False),
                                   (5,'baseline',15_000_000,1,True)]),['other/name'])
    result=evidence.summarize(group_by=['test_case','observed_calls'])
    line=next(v for v in result['measurements'].values() if '排他运行' in v and '每窗调用 1 次' in v)
    assert '目标中位数低于基线' in line and '-4.000 ms' in line
    assert len(result['comparisons'])==2
    token,comparison=next(iter(result['comparisons'].items()))
    assert '3 个可量化组' in comparison and '每窗调用 1 次' in comparison
    assert '高于每窗调用 3 次' in comparison and '中位数差 11.000 ms' in comparison
    assert '21.000' not in comparison and '基线' not in comparison
    assert comparison in evidence.review(evidence.lines[line])
    assert evidence.render(token,[],True)==comparison
    assert not evidence.review('未引用任何组')
    evidence.report_sides={1:'target',5:'baseline'}
    assert '[1]目标、[5]基线' in evidence.review('基线[1]和目标[5]')
    assert not evidence.review('只引用该组[1]')
    assert '。、' not in evidence.render(token+'、'+token,[],True)


def test_matching_levels_keep_sides_and_fixed_conditions_separate():
    evidence=TraceEvidence()
    for case,rows in [('A',[(1,'target',0,1,True),(2,'target',0,2,True)]),
                      ('B',[(3,'baseline',99,1,True),(4,'target',200,2,True)])]:
        p=page('guest',rows)
        p['groups'][0]['test_case']=case
        evidence.record(p,['other/name'])
    pairs=evidence.summarize(group_by=['test_case','observed_calls'])['comparisons']
    assert any('等于' in line and 'test_case=A' in line for line in pairs.values())
    assert all('基线' not in line and '[3]' not in line for line in pairs.values())


def test_single_visible_anchor_after_missed_selection_is_not_distribution_evidence():
    evidence=TraceEvidence()
    evidence.quick[8]='sample'
    assert not evidence.sampling_review()
    evidence.missed_selection=True
    assert '一个报告锚点' in evidence.sampling_review()
    assert '筛选未命中' in evidence.decision_context()
    evidence.quick[9]='different sample'
    assert not evidence.sampling_review()


def test_pair_claim_can_prompt_read_only_match_check():
    evidence=TraceEvidence()
    sources=[dict(reference=2,text='版本总结｜代表帧对有差异')]
    assert 'read_frame_match' in evidence.sampling_review('相同条件下有差异[2]',sources)
    assert not evidence.sampling_review('没有找到配对[3]',sources)
    evidence.pages['S1']=1
    evidence.matches[1]='fallback'
    assert '仅 0 个确认对应' in evidence.decision_context()
    assert not evidence.sampling_review('帧对只能参考[2]',sources)
    review=evidence.review('这是可比样本[1][2]',sources)
    assert '[1] fallback' in review and '[2] 版本总结' in review


def page(platform, rows):
    refs = {}
    results = []
    for ref, side, ns, calls, complete in rows:
        oid = f'item-{ref}'
        refs[oid] = ref
        fact = dict(observation_id=oid, side=side, source_id='file'+str(ref), thread_id=42,
                    start_ns=10, end_ns=50_000_010, vsync=19, function='other/name',
                    exclusive_running_ns=ns, summed_clipped_wall_ns=ns, complete=complete,
                    observed_calls=calls)
        results.append(dict(evidence=fact))
    return dict(report_frame_references=refs,groups=[dict(platform=platform,application='app',
                test_case='A',operation='task',measurements=dict(results=results))])


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
def test_scans_keep_typed_scopes_and_deduplicate_repeated_pages(platform):
    receipts=TraceEvidence()
    p=page(platform,[(1,'target',1_000_000,1,True),(2,'target',9_000_000,1,True),
                     (3,'target',45_000_000,2,False)])
    receipts.record(p,['other/name'])
    receipts.record(p,['other/name'])
    receipts.record(page(platform,[(4,'baseline',2_000_000,1,True)]),['other/name'])
    lines=receipts.summarize()['measurements']
    token=next(k for k,v in lines.items() if '排他运行' in v)
    assert '目标可量化 2/3' in lines[token] and '中位数 5.000 ms' in lines[token]
    assert '范围 1.000 ms[1] 至 9.000 ms[2]' in lines[token]
    assert '中位数差（目标减基线）+3.000 ms' in lines[token]
    assert '45.000' not in lines[token]
    split=receipts.summarize(group_by='observed_calls')['measurements']
    assert any('调用次数未知' in line and '可量化 0/1' in line and '中位数' not in line for line in split.values())
    assert receipts.summarize(observation_ids=['unknown'])['status']=='not_measured'
    assert receipts.render(token,[],True)==lines[token]
    with pytest.raises(WorkbenchError,match='范围'):
        receipts.render('波动为 1–5 ms。',[],True)
    assert '1–5' not in receipts.render('波动为 1–5 ms。',[],False)
    with pytest.raises(WorkbenchError):
        receipts.render('{{M9999}}',[],True)


def test_cross_frame_citations_and_rounded_values():
    receipts=TraceEvidence()
    receipts.quick[7]='VSync 221，running 3.456 ms'
    sources=[dict(reference=7,text='{"vsync_id":221}'),dict(reference=8,text='代表帧 VSync 222，其他记录')]
    with pytest.raises(WorkbenchError):
        receipts.render('VSync 221 的运行证据[8]。',sources,True)
    assert 'VSync 221' in receipts.render('VSync 221 运行 3.46 ms[7]。',sources,True)
    with pytest.raises(WorkbenchError):
        receipts.render('该窗口的运行时间为 12.3 ms[7]。',sources,True)
    receipts.windows[7]='20.03 ms'
    reply=receipts.render('VSync 221 窗口 20 ms[7]。\nVSync 221 运行 12.3 ms[8]。',sources,False)
    assert '20 ms[7]' in reply and '12.3' not in reply


def test_group_same_thread_ids_by_source_and_keep_measured_zero():
    receipts=TraceEvidence()
    receipts.record(page('guest',[(1,'target',0,0,True),(2,'target',9_000_000,1,True)]),['other/name'])
    selected=receipts.summarize(group_by='thread_id')['measurements']
    assert len(selected)==4
    assert any('source_id=file1' in line and '0.000 ms[1]' in line for line in selected.values())
    assert all('1/1 窗' in line for line in selected.values())


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
def test_contrast_dimensions_keep_cohorts_separate(platform):
    evidence=TraceEvidence()
    assert '当前尚无已选窗口' in evidence.decision_context()
    evidence.pages['S2']=3
    evidence.candidates.update({f'item-{i}':dict(primary_cause=name,metric_kind='frame')
                                for i,name in enumerate(('alpha','beta','alpha'),1)})
    assert 'S2=3' in evidence.decision_context()
    left=page(platform,[(1,'target',6_000_000,2,True),(2,'target',2_000_000,1,True)])
    right=page(platform,[(3,'baseline',4_000_000,2,True)])
    right['groups'][0]['operation']='different'
    evidence.record(left,['other/name'])
    evidence.record(right,['other/name'])
    totals=evidence.summarize()
    assert totals['varying_fields']==dict(primary_cause=2,operation=2,observed_calls=2,source_id=3,thread_id=3)
    evidence.note_scan('scan_frame_functions',dict(distribution=totals,next_page=dict(offset=12),gaps=[{}]),12.3)
    assert '12.3 秒' in evidence.decision_context()
    assert evidence.pending_contrasts()==['observed_calls','operation','primary_cause']
    assert 'summarize_trace_samples' in evidence.decision_context()
    assert '未读页' in evidence.decision_context() and '1 个窗口不可用' in evidence.decision_context()
    same=evidence.summarize(group_by=['primary_cause','observed_calls'])
    assert same['grouped_by']==['primary_cause','observed_calls']
    assert any('primary_cause=alpha / 每窗调用 2 次' in v and '+2.000 ms' in v
               for v in same['measurements'].values())
    separated=evidence.summarize(group_by=['primary_cause','operation'])
    assert len(separated['measurements'])==6
    assert not any('中位数差' in v for v in separated['measurements'].values())
    subset=evidence.summarize(group_by='primary_cause',observation_ids=['item-2'])
    assert not subset['varying_fields']
    assert not subset['contrast_fields']
    assert all('primary_cause=beta' in v and '基线' not in v for v in subset['measurements'].values())


def test_contrast_does_not_count_missing_cross_platform_or_duplicate_evidence():
    evidence=TraceEvidence()
    for platform,rows in [('guest',[(1,'target',8000,2,True),(2,'target',0,1,False)]),
                          ('harmony',[(3,'target',7000,1,True),(4,'target',8000,1,True)])]:
        p=page(platform,rows)
        evidence.record(p,['other/name'])
        evidence.record(p,['other/name'])
    assert evidence.summarize()['contrast_fields']==[]
    assert not TraceEvidence().pending_contrasts()


def test_resource_details_and_quick_views_share_their_frame_reference():
    receipts=TraceEvidence()
    token=receipts.record_quick(2,dict(scheduler='VSync 120，running 8.10 ms。'))
    receipts.record_window(dict(report_frame_references={'frame':2},groups=[dict(measurements=[
        dict(observation_id='frame',window=dict(evidence=dict(durations=dict(wait='1.219 ms'))),
             results=[dict(status='unavailable')])])]))
    receipts.record_quantities(2,[dict(detail='子调用 2.041 ms')])
    text='可见等待 1.22 ms，子调用 2.04 ms[2]。'
    assert receipts.render(text,[],True)==text
    assert receipts.quick[2] in receipts.render(token,[],True)
    assert '8.1 ms' in receipts.render('执行约 8.1 ms，'+token,[],True)
    with pytest.raises(WorkbenchError):
        receipts.render('VSync 121 执行 8.1 ms，'+token,[],True)
    with pytest.raises(WorkbenchError):
        receipts.render('VSync 121 执行 8.1 ms[3]。'+token,[],True)
    with pytest.raises(WorkbenchError):
        receipts.render(text.replace('[2]','[3]'),[],True)
    fallback=receipts.render('无法核验 3.4 ms[3]。',[],False)
    assert receipts.quick[2] in fallback and '3.4' not in fallback


def test_existing_operation_distribution_retains_median_and_order():
    rows=[dict(id=i,side=side,running_ns=amount) for i,(side,amount) in enumerate(
        [('target',9),('baseline',4),('target',2),('target',9),('target',4)])]
    result=native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',records=rows))
    metric=result['metrics'][0]
    assert metric['target']==dict(count=4,ns=6.5,min_ns=2,max_ns=9,representative=0,largest=3)
    assert metric['delta_ns']==2.5


def test_scan_continuation_preserves_selection_order_and_rechecks_bounds(monkeypatch):
    import asyncio
    from perfsage.workbench import frame_trace_queries
    scope=frame_trace_queries.TraceScope()
    ids=[f'id-{k}' for k in reversed(range(18))]
    scope.anchors.update({name:k for k,name in enumerate(ids)})
    requests=[]
    class Session:
        def read(self,job_id,question,trace_frames):
            requests.append(list(trace_frames))
            return dict(status='ready',frames={key:{} for key in trace_frames})
    async def measured(*args):
        return dict(page=[row['observation_id'] for row in args[5]])
    monkeypatch.setattr(frame_trace_queries,'query_windows',measured)
    def scan(limit,observation_ids=(),**arguments):
        return asyncio.run(scope.query(None,None,None,None,dict(id='job'),Session(),'question',
                           limit,None,'scan_frame_functions',observation_ids,'补查',allow_intervals=True,**arguments))
    first=scan(18,ids,offset=0,functions=['work'])
    assert first['page']==ids[:12]
    assert first['next_page']==dict(scope_ids=['S1'],offset=12,functions=['work'])
    assert scan(12,**first['next_page'])['status']=='sample_limit'
    last=scan(18,**first['next_page'])
    assert last['page']==ids[12:] and last['next_offset'] is None
    assert requests==[ids]*3
