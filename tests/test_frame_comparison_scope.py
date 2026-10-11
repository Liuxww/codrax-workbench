from perfsage.vnext.frame_comparison_scope import explicit_source_pairs
from perfsage.vnext.legacy_frame_matching import plan


def test_explicit_pair_does_not_invent_business_or_pair_multiple_sources():
    sources=[dict(source_id='t',side='target'),dict(source_id='b',side='baseline')]
    assert explicit_source_pairs(sources,[{}])[0]['scope']=='frame_only'
    assert explicit_source_pairs(sources,[dict(operation_name='scroll')])==[]
    assert explicit_source_pairs(sources+[dict(source_id='other',side='baseline')],[])==[]
    assert explicit_source_pairs(sources[:1],[])==[]


def test_frame_only_pair_uses_normal_baseline_population_without_fake_jank(monkeypatch):
    from test_vnext_legacy_frame_matching import _raw,_observation
    target=_observation('tj','target','tm','t',1_000_000,2_000_000)
    target['scope']=dict(application='reader')
    sources={s:dict(source_id=s,side=side,path=s+'.ftrace') for s,side in [('t','target'),('b','baseline')]}
    contract=dict(method='raw_counts_only',matched_pairs=[],
                  frame_source_pairs=explicit_source_pairs(list(sources.values()),[{}]))
    calls=[]
    def match(self,targets,baselines,selected,*events):
        calls.append((targets,baselines))
        assert len(baselines)==2
        return [dict(alignment=dict(matches=[dict(target_frame_key='t::Choreographer#doFrame 101',
            baseline_frame_key='b::Choreographer#doFrame 101',score=.9,quality='high')]))]
    monkeypatch.setattr('perfsage.vnext.legacy_frame_matching.InteractionFrameMatcher.match_target_frames',match)
    result=plan([target],{'t':_raw('reader'),'b':_raw('reader')},sources,contract)
    assert len(calls)==1
    assert result['counts']==dict(baseline_normal=1,baseline_jank=0,unmatched=0)
    reference=result['baseline_references'][0]
    assert reference['count']==0 and reference['scope']==dict(application='reader')
    assert contract['matched_pairs']==[] and contract['method']=='raw_counts_only'


def test_engine_two_traces_without_operations_enters_shared_matcher(tmp_path,monkeypatch):
    from perfsage.vnext.engine import create_run,analyze_run
    from copy import deepcopy
    from perfsage.vnext import legacy_frame_matching
    monkeypatch.setenv('PERFSAGE_DISABLE_NATIVE','1')
    called=[]
    def match(self,target,baseline,selected,*events):
        called.append((deepcopy(target),deepcopy(baseline)))
        return [dict(alignment=dict(matches=[dict(
            target_frame_key=target[0]['trace_path_id']+'::'+target[0]['function_name'],
            baseline_frame_key=baseline[0]['trace_path_id']+'::'+baseline[0]['function_name'],
            score=.9,quality='high')]))]
    monkeypatch.setattr(legacy_frame_matching.InteractionFrameMatcher,'match_target_frames',match)
    def trace(path,duration):
        path.write_text('test.app-10 ( 10) [000] .... 1.000000: sched_switch: prev_pid=0 prev_state=R ==> next_pid=10\n'
            'test.app-10 ( 10) [000] .... 1.010000: print: B|10|Choreographer#doFrame 101\n'
            'test.app-10 ( 10) [000] .... %.6f: print: E\n' % (1.01+duration),encoding='utf-8')
    target=tmp_path/'target.ftrace';baseline=tmp_path/'baseline.ftrace'
    trace(target,.05);trace(baseline,.01)
    run=create_run([target],tmp_path/'workspace',baseline=[baseline],jank_mode='frame_duration',
                   workers=1,backend='python',tool_dir=tmp_path/'missing-tools')
    result=analyze_run(run,workers=1)
    assert called
    assert result['comparison_contract']['frame_matching']['counts']['baseline_normal']==1
    assert not any((f.get('scope') or {}).get('operation_name') for f in result['findings'])
