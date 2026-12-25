"""Independent window distributions and claim binding, including native comparisons."""
import pytest

from perfsage import native_unit
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.trace_evidence import TraceEvidence


def test_quick_detail_preserves_multi_sentence_wakeup_and_actual_frame():
    e=TraceEvidence()
    e.record_quick(2,dict(scheduler='VSync 120，running 8.10 ms。'))
    token=e.quick_token(2,'worker[15] 睡眠 1.25 ms。TID 31 唤醒。不能证明持锁。')
    answer=e.render(token+'\n'+token,[],True)
    assert answer.count('TID 31 唤醒')==1 and '1.25 ms' in answer and '不能证明持锁' in answer
    assert '[2]' in answer and '[15]' not in answer
    assert e.render(token+'\n实测见 '+token+'。',[],True).endswith('实测见 [2]。')
    with pytest.raises(WorkbenchError):
        e.render('VSync 121 '+token,[],True)


def test_frame_cause_keeps_supporting_rows_and_distinct_evidence_tables():
    evidence=TraceEvidence()
    sources=[dict(reference=2,text='VSync 969，主因是同步等待')]
    total=evidence.quick_token(2,'整帧运行 238.179 ms')
    wait=evidence.quick_token(2,'等待 | 唤醒者\n113.038 ms | worker\n39.363 ms | other')
    stage=evidence.quick_token(2,'measure | 166387349000 | 166887323000')
    worker=evidence.quick_token(2,'state | n | dur\nrunnable | 5 | 102.079 ms\nrunning | 5 | 1.203 ms')
    miss=evidence.quick_token(2,'可见记录中没有命中。')
    draft=('主因是同步等待[2]。\n\n| 对象 | 实测 | 说明 |\n|---|---|---|\n'
           f'| 帧线程 | 睡眠 113.038 ms{wait}{stage} | 完整落在 measure 内 |\n'
           f'| worker | 等 CPU 102.079 ms，运行 1.203 ms{worker} | 同一等待窗的唤醒线程 |')
    answer=evidence.render(draft,sources,True,focused_cause=True)
    assert answer==draft.replace(wait+stage,'[2]').replace(worker,'[2]')
    assert '39.363' not in answer and '238.179' not in answer
    annotated=f'measure 内等待 113.038 ms{wait}{stage}。\n\n唤醒线程同期主要在等 CPU。\n{worker}'
    assert evidence.render(annotated,sources,True,focused_cause=True)==(
        'measure 内等待 113.038 ms[2]。\n\n唤醒线程同期主要在等 CPU。\n报告选帧 [2]，Trace 快查实测\n'
        'state | n | dur\nrunnable | 5 | 102.079 ms\nrunning | 5 | 1.203 ms')
    with pytest.raises(WorkbenchError,match='本句'):
        evidence.render(draft.replace(worker,wait),sources,True,focused_cause=True)
    dump='\n'.join([total,wait,stage,worker,miss])
    with pytest.raises(WorkbenchError,match='证据表'):
        evidence.render(draft+'\n'+dump,sources,True,focused_cause=True)
    assert '999 ms' not in evidence.render(f'等待 999 ms{wait}。',sources,False,focused_cause=True)
    assert '39.363 ms' in evidence.render(dump,sources,True)


def test_inquiry_repair_keeps_table_structure_only_for_verified_rows():
    evidence=TraceEvidence()
    token=evidence.quick_token(2,'measure 178.12 ms，基线 134.776 ms，差值 43.344 ms。')
    header='| 项目 | 目标 | 基线 | 判断 |\n|---|---:|---:|---|'
    measured=f'| measure 运行 | 178.12 ms | 134.776 ms | 增加 43.344 ms。实测{token} |'
    bad=f'| 未证实 | 999 ms | — | 不应保留。解释{token} |'
    draft=f'结论{token}。\n{header}\n{bad}\n{measured}\n\n{header}\n{measured}\n{bad}'
    with pytest.raises(WorkbenchError):
        evidence.render(draft,[],True,focused_cause=True)
    result=evidence.render(draft,[],False,focused_cause=True)
    assert header+'\n'+measured.replace(token,'[2]') in result
    assert '999' not in result and '不应保留' not in result and '解释[2]' not in result
    assert header not in evidence.render(header+'\n'+bad,[],False,focused_cause=True)
    assert header not in evidence.render(header.replace('目标','错误 999 ms')+'\n'+measured,[],False,focused_cause=True)


def test_independent_inquiry_requires_selected_trace_and_does_not_promote_report_labels():
    evidence=TraceEvidence()
    wait=evidence.quick_token(2,'VSync 969 帧线程睡眠 113.038 ms')
    worker=evidence.quick_token(2,'TID 11488 等 CPU 102.079 ms')
    other=evidence.quick_token(3,'VSync 970 等 CPU 2 ms')
    assert evidence.inquiry_issue('同步等待[2]。',2)
    assert evidence.inquiry_issue('只查到另一个窗口'+other,2)
    assert evidence.inquiry_issue('报告将调度延迟归为优先级反转[2]。'+worker,2)
    assert evidence.inquiry_issue('主因是布局负载[1]。同期唤醒线程等 CPU'+worker,2)
    assert evidence.inquiry_issue('优先级反转导致主线程阻塞。'+wait+worker,2)
    partial=evidence.quick_token(2,'无法确认优先级反转。',deep=True)
    verified=evidence.quick_token(2,'已核实依赖和双方优先级，存在优先级反转。',deep=True)
    assert evidence.inquiry_issue('存在优先级反转'+partial,2)
    assert not evidence.inquiry_issue('存在优先级反转'+verified,2)
    answer=f'帧线程等待 113.038 ms{wait}。唤醒线程同期等 CPU 102.079 ms{worker}。尚无法确认优先级反转。'
    assert not evidence.inquiry_issue(answer,2)
    with pytest.raises(WorkbenchError,match='本句'):
        evidence.render('运行 77 ms[2]'+wait,[dict(reference=2,text='布局 77 ms')],True,focused_cause=True)


def test_frame_set_prefix_requires_the_matching_table_and_cannot_support_savings():
    e=TraceEvidence()
    token=e.measurement('Trace 逐帧实测，剔除开头 20 ms')
    e.frame_set_skips[token]=20
    assert e.render('剔除开头 20 ms 后全有覆盖。\n'+token,[],True).startswith('剔除开头')
    for text in ['剔除开头 21 ms 后\n'+token,'剔除开头 20 ms 后省了 20 ms\n'+token,'剔除开头 20 ms 后']:
        with pytest.raises(WorkbenchError):
            e.render(text,[],True)


def test_empty_thread_search_cannot_exclude_process_activity():
    evidence=TraceEvidence()
    token=evidence.quick_token(1,'TID 123 可见记录中没有命中。')
    assert '未命中' in evidence.sampling_review('没有发生 GC。'+token)
    assert not evidence.sampling_review('所查线程未命中，不能排除其他线程活动。'+token)


def test_only_identical_echo_of_the_same_receipt_is_collapsed():
    e=TraceEvidence()
    token=e.quick_token(4,'VSync 123 · TID 67\ncpu | dur\n7 | 229.068 ms')
    receipt=next(iter(e.lines))
    draft='运行主要在核七。\n'+token+' '+receipt
    assert e.render(draft,[],True)=='运行主要在核七。\n'+receipt
    with pytest.raises(WorkbenchError):
        e.render(draft.replace('229.068','999'),[],True)


def test_comparison_requires_an_answer_in_addition_to_the_window_receipt():
    evidence=TraceEvidence()
    token=evidence.quick_token(1,'TID 123 运行 10 ms')
    question='与前一个窗口相比，是同一个调用吗？'
    assert '分别补查' in evidence.sampling_review(token,[],question)
    assert not evidence.sampling_review(token+'\n两次调用不同。',[],question)
    assert not evidence.sampling_review(token,[],'还是同一个唤醒者。它运行了多久？')


def test_quick_measurement_is_expanded_once_even_after_scope_repair():
    e=TraceEvidence()
    first=e.record_quick(34,dict(scheduler='VSync 879，TID 11430，runnable 5.834 ms。'))
    other=e.record_quick(35,dict(scheduler='VSync 880，TID 11430，runnable 5.834 ms。'))
    for draft in (first+'\n\n'+first+'。', first+'\n\n不支持 999 ms '+first):
        rendered=e.render(draft+'\n'+other,[],False)
        assert rendered.count('报告选帧 [34]')==rendered.count('报告选帧 [35]')==1
        assert '999 ms' not in rendered


def test_saved_cause_review_does_not_override_missing_evidence():
    e=TraceEvidence()
    sources=[dict(reference=3,text='帧内根因｜VSync 77，供给不足')]
    assert '复核报告 [3]' in e.sampling_review('存在供给损失[3]，目前原因未知。',sources)
    assert not e.sampling_review('供给损失主要来自核簇，温控上限未记录[3]。',sources)
    assert not e.sampling_review('原因未知[4]。',sources)


def test_dependency_question_reviews_anchor_only_answer():
    e=TraceEvidence()
    quick=e.record_quick(1,dict(scheduler='VSync 879，TID 11430，runnable 5.834 ms。'))
    sources=[dict(reference=2,text='依赖线程调度｜VSync 879\n#tp-default-109（TID 11627）Runnable 8.462 ms')]
    question='doFrame 879的#tp-default线程CPU调度延迟是什么原因导致的'
    assert '[2]' in e.sampling_review('无法判断。'+quick,sources,question)
    assert not e.sampling_review('该线程等待调度[2]。',sources,question)
    assert not e.sampling_review(quick,sources,'主线程运行多久')
    assert not e.sampling_review(quick,sources,'#tp-default-110 的调度延迟')


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
def test_saved_causes_keep_order_and_scoped_measurements(platform):
    from perfsage.workbench.report_index import _frame_causes
    occupant=dict(thread_name='runner',thread_id=56,occupied_ns=4000000)
    root=dict(status='supported',mechanism='cpu_supply',thread_id=12,source_id='s',side='target',
              supply_counterfactual=dict(cluster_saved_ns=1000000))
    causes=[dict(root_cause='锁等待',evidence='关联线程',
                 blocking_chain=[dict(thread_id=12,root_cause=root)],
                 investigation_detail=dict(wait_intervals=[dict(start_ns=10,end_ns=20)])),
            dict(root_cause='高算力核被占用',evidence='估算',investigation_detail=dict(
                top_occupants_by_cpu=[dict(cpu=6,threads=[occupant])],causal_limit='不代表整帧收益'))]
    row=dict(side='target',source_id='s',thread_id=10,frame_card=dict(target=dict(platform=platform,analysis_results=causes)))
    detail=_frame_causes(row,88)
    investigation=TraceEvidence()
    for draft in ('其他调用更长，所以可以排除锁等待。','锁等待不是主因。','预分析有误。'):
        assert '有直接反证就保留' in investigation.sampling_review(draft,preanalysis=[detail])
        assert not investigation.sampling_review(draft)
    assert not investigation.sampling_review('本次未查到持锁者，不能排除锁等待。',preanalysis=[detail])
    assert not investigation.sampling_review('同时还发现界面测量耗时增加。',preanalysis=[detail])
    assert detail.index('锁等待')<detail.index('高算力核被占用')
    assert all(s in detail for s in ('[10, 20)','核簇损失 1 ms','CPU 6','runner','4 ms','不代表整帧收益'))
    assert '核簇损失' not in _frame_causes(dict(row,side='baseline'),88)


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
def test_saved_worker_priority_in_frame_summary_and_chat(platform):
    from perfsage.vnext.report_conclusions import project_saved_conclusions,PreanalysisDetails
    from perfsage.workbench.report_index import _frame_causes
    old='；'.join(f'关联线程（TID {tid}，等待结束处唤醒推导）：CPU调度延迟；优先级 0，Runnable 2.00 ms'
                 for tid in (11,12,13))
    peers=[dict(thread_id=tid,root_cause=dict(thread_id=tid,status='supported',observed_ns=2000000,
                priority_detail=dict(selected_priority=p))) for tid,p in ((11,31),(12,0),(13,None))]
    cause=dict(root_cause='锁竞争',evidence=old,blocking_chain=peers)
    page=dict(target=dict(platform=platform,analysis_results=[cause],problem_causes=[dict(evidence=old)]))
    row=dict(frame_card=page,side='target',thread_id=1,source_id='s')
    frame=project_saved_conclusions(page)['target']
    expected=old.replace('优先级 0','优先级 31',1).replace('TID 13，等待结束处唤醒推导）：CPU调度延迟；优先级 0',
        'TID 13，等待结束处唤醒推导）：CPU调度延迟；优先级 未记录')
    assert frame['analysis_results'][0]['evidence']==frame['problem_causes'][0]['evidence']==expected
    assert expected in _frame_causes(row,1)
    overview=dict(agent_version_summary=dict(text='引用'+old))
    scan=PreanalysisDetails(overview)
    scan.add(row)
    assert scan.project(overview)['agent_version_summary']['text']=='引用'+expected
    assert cause['evidence']==old


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
def test_saved_scheduling_respects_thread_source_and_missing_coverage(platform):
    from perfsage.workbench.report_index import _dependency_schedule
    root=dict(status='supported',mechanism='cpu_scheduling_delay',source_id='s1',side='target',thread_id=42)
    resources=dict(runnable_contention=dict(thread_id=42,status='partial'),
                   summary=dict(runnable_same_cpu_running_ns={'worker':500000}))
    peer=dict(thread_name='worker-7',thread_id=42,root_cause=root,intervals=[dict(start_ns=10,end_ns=2000010)],
              result=dict(thread_id=42,states_ns=dict(runnable=2000000),resource_context=dict(resource_measurements=resources)))
    target=dict(platform=platform,analysis_results=[dict(root_cause='等待',blocking_chain=[peer])])
    row=dict(frame_card=dict(target=target),source_id='s1',side='target',thread_id=1)
    assert '部分覆盖' in _dependency_schedule(row,88)
    peer['owner_source']='wakeup_edge'
    target['analysis_results'][0]['lock_owners']=[dict(owner_source='wakeup_edge',thread_id=42,waiting_thread_id=1)]
    assert 'TID 42 是唤醒方，唤醒了TID 1' in _dependency_schedule(row,88)
    resources['runnable_contention']['thread_id']=1
    assert '缺少同核占用明细' in _dependency_schedule(row,88)
    assert not _dependency_schedule(dict(row,source_id='s2'),88)
    assert not _dependency_schedule(dict(row,side='baseline'),88)
    root['status']='unknown'
    assert not _dependency_schedule(row,88)


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
def test_native_group_direction_and_review(platform):
    evidence=TraceEvidence()
    evidence.record(page(platform,[(1,'target',11_000_000,1,True),(2,'target',3_000_000,2,True),
                                   (3,'target',0,3,True),(4,'target',21_000_000,3,False),
                                   (5,'baseline',15_000_000,1,True)]),['other/name'])
    result=evidence.summarize(group_by=['test_case','observed_calls'])
    line=next(v for v in result['measurements'].values() if '自身运行时间（不含子调用）' in v and '每窗调用 1 次' in v)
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
    token=next(k for k,v in lines.items() if '自身运行时间（不含子调用）' in v)
    assert any('各次调用在所选时段内的时长之和' in v for v in lines.values())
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


def test_frequency_receipt_separates_limits_from_observed_frequencies():
    receipts=TraceEvidence()
    fact=dict(vsync=12,thread_id=31,frequency_totals=[
        dict(relation='running_at_cap',object='2000000 kHz',duration_ns=2000000),
        dict(relation='running_at_frequency',object='1000000 kHz',duration_ns=1500000)])
    window=dict(observation_id='a',window=dict(evidence=fact))
    receipts.record_window(dict(report_frame_references={'a':7},groups=[dict(measurements=[window])]))
    text=receipts.render(window['frequency_token'],[],True)
    assert '[7]' in text and 'TID 31' in text
    assert '实际频点，1000000 kHz（1.5 ms）' in text
    assert '频率上限，2000000 kHz（2 ms）' in text


def test_launch_timeline_reports_observed_points_and_rejects_ambiguous_completion():
    evidence=TraceEvidence()
    points=[dict(kind=k,timestamp_ns=t) for k,t in zip(
        ['preceding_up','icon','bind','frame_start','frame_end','completed-cold'],
        [1_000_000,2_000_000,6_000_000,10_000_000,14_000_000,15_000_000])]
    def timeline():return evidence.startup_timeline(1,dict(vsync_id=7),dict(points=points))
    text=evidence.render(timeline()['timeline_token'],[],True)
    assert '时间关联' in text and '系统确认冷启动完成 | 0.015000 | 14.000' in text
    assert '[1]' in text and '选帧结束' in text
    points.append(dict(kind='completed-hot',timestamp_ns=17_000_000))
    assert 'timeline_token' not in timeline()
    del points[-2:]
    assert '无法确认' in timeline()['timeline']


def test_frame_brief_uses_role_and_selected_order_not_report_side():
    ev=TraceEvidence()
    for oid,ref,duration,wait,worker in [('old',1,15,7,42),('new',2,11,8,66)]:
        w=dict(vsync_id=ref,source_id=oid,platform='guest',side='target',start_ns=0,end_ns=duration*1000000)
        common=dict(application='app',operation='op',test_case='case',label=oid,frame_tid=1)
        ev.note_frame(oid,ref,dict(w,thread_id=1),dict(common,calls={'layout':3000000},wake=(wait*1000000,worker)))
        ev.note_frame(oid,ref,dict(w,thread_id=worker),dict(common,calls={f'DrawFrames {ref}':wait*1000000}))
        ev.note_frame(oid,ref,dict(w,thread_id=77),dict(common,calls={'layout':7000000}))
    ev.measured_frames['new']['calls'][1].clear()
    data=ev.frame_brief(['old','new'],['layout','DrawFrames'])
    text=ev.render(data['brief_token'],[],True)
    assert '15.000 | 11.000 | -4.000' in text and '7.000 | 8.000 | +1.000' in text
    assert '帧线程 layout | 3.000 | 缺测 | —' in text
    assert '唤醒线程 DrawFrames' in text and '非配对' in text
    assert '唤醒线程 DrawFrames' in ev.frame_brief(['old'],['layout'])['summary']
    fallback=ev.render('无法确认的 931 ms。\n'+data['brief_token'],[],False)
    assert '931' not in fallback and fallback.endswith(text)
    detail=ev.quick_token(1,'重复完整明细')
    other=ev.quick_token(3,'其他帧明细')
    answer=ev.render('布局'+detail+detail+'。\n'+detail+'\n'+data['brief_token']+'\n'+other,[],True)
    assert '布局[1]。' in answer and '重复完整明细' not in answer and '其他帧明细' in answer
    answer=ev.render(f'帧内调用见[{detail}]，最长等待见{detail}。\n帧内完整调用：{detail}\n'+data['brief_token'],[],True)
    assert '帧内完整调用' not in answer
    assert '帧内调用见[1]，最长等待见[1]。' in answer
    assert '重复完整明细' in ev.render(detail,[],True)
    assert '排除' in ev.sampling_review('耗时集中在绘制，而不是等 CPU 或阻塞锁。'+data['brief_token'])
    assert '排除' in ev.sampling_review('不能归因于调度或阻塞。'+data['brief_token'])
    repaired=ev.render('耗时集中在绘制和提交，不是锁或调度问题[1]。\n'+data['brief_token'],[],False)
    assert '无法排除锁竞争或调度影响[1]' in repaired and '不是锁' not in repaired
    assert '摘要' in ev.sampling_review('重复列举各阶段。'*40+data['brief_token'])
    assert not ev.sampling_review('耗时集中在绘制，仍不能排除锁竞争。'+data['brief_token'])
    assert ev.frame_brief(['old','old'],[])['status']=='different_scope'
    ev.measured_frames['new']['application']='other'
    assert ev.frame_brief(['old','new'],[])['status']=='different_scope'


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
