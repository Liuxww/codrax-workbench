import json
from pathlib import Path
import pytest

from perfsage.vnext.summary_codrax_inputs import write_inputs
from perfsage.vnext.summary_statistics import execution_coverage


def test_trace_metadata_keeps_host_semantics_separate_from_application_frames():
    from perfsage.vnext.summary_codrax_inputs import trace_context
    config=dict(frame_platform_by_side=dict(target='guest',baseline='aosp'))
    target=trace_context(dict(side='target',format='text_ftrace'),config)
    assert target['platform']=='donghu' and target['trace_flavor']=='harmony_hitrace'
    assert target['frame_platform']=='guest'
    baseline=trace_context(dict(side='baseline',format='text_ftrace',platform='aosp'),config)
    assert baseline['frame_platform']=='aosp' and 'platform' not in baseline
    actual=trace_context(dict(side='baseline',format='openharmony_sys'),config)
    assert actual['platform']=='harmony' and actual['frame_platform']=='aosp'
    unknown=trace_context(dict(trace_platform='auto',trace_flavor='auto',path='harmony.ftrace'),{})
    assert 'platform' not in unknown and 'trace_flavor' not in unknown
    explicit=trace_context(dict(side='target',format='text_ftrace',trace_platform='android'),config)
    assert explicit['platform']=='android' and explicit['trace_flavor']=='android_atrace'
    assert explicit['authority']=='source_metadata'
    detected=trace_context(dict(side='target',format='text_ftrace',analysis_platform='aosp'),dict(frame_platform='guest'))
    assert detected['platform']=='android' and detected['frame_platform']=='aosp'
    assert detected['authority']=='native_application_platform_detection'
    with pytest.raises(ValueError,match='conflict'):
        trace_context(dict(trace_platform='android',trace_flavor='harmony_hitrace'),{})


def test_trace_metadata_binds_only_declared_physical_paths_and_retains_full_sources(tmp_path):
    from perfsage.vnext.summary_codrax_inputs import write_trace_metadata
    first=tmp_path/'one'/'frame.ftrace';second=tmp_path/'two'/'frame.ftrace'
    original=tmp_path/'whole.ftrace'
    for path in (first,second,original):
        path.parent.mkdir(exist_ok=True);path.write_text('untouched')
    def trace(path,context,**extra):
        return dict(trace_context=context,operation_windows=[dict(text=dict(path=str(path)))],**extra)
    path=write_trace_metadata(tmp_path,[
        trace(first,dict(platform='donghu',trace_flavor='harmony_hitrace'),full_text_path=str(original)),
        trace(second,dict(platform='android',trace_flavor='android_atrace')),
        trace(tmp_path/'unknown.ftrace',{}),
        trace(first.parent/'..'/'one'/'frame.ftrace',dict(platform='donghu',trace_flavor='harmony_hitrace'))])
    metadata=json.loads(Path(path).read_text('utf8'))
    assert metadata['schema']=='codrax-trace-source-metadata/1'
    rows={r['path']:r for r in metadata['sources']}
    assert len(rows)==3 and rows[str(first.resolve())]['platform']=='donghu'
    assert rows[str(original.resolve())]['platform']=='donghu'
    assert rows[str(second.resolve())]['platform']=='android'
    assert all(p.read_text()=='untouched' for p in (first,second,original))
    with pytest.raises(ValueError,match='conflicting Trace metadata'):
        write_trace_metadata(tmp_path,[trace(first,dict(platform='donghu')),
                                       trace(first,dict(platform='android'))])
    assert write_trace_metadata(tmp_path,[trace(first,{})]) is None


def test_trace_platform_manifest_reaches_cli_without_global_flavor_override(tmp_path):
    from perfsage.vnext.summary_codrax import _arguments
    metadata=tmp_path/'trace-source-metadata.json'
    packet=dict(investigation_id='i',question='why',traces=[],evidence_path='facts',
                navigation_path='navigation',trace_source_metadata_path=str(metadata))
    args=_arguments(dict(args=['--request','{request_prompt}','--trace-source-metadata=stale']),
                    packet,tmp_path/'answer.html',tmp_path/'answer.md',tmp_path/'request.json')
    assert args[args.index('--trace-source-metadata')+1]==str(metadata)
    assert sum(a.startswith('--trace-source-metadata') for a in args)==1
    assert '--trace-flavor' not in args and '--htrace' not in args
    assert str(metadata) in args[args.index('--request')+1]


def handoff(tmp_path, rows):
    sources=[dict(source_id=side,side=side,test_case_name='case',test_case_execution_id='execution',sha256='saved-'+side)
        for side in ('target','baseline')]
    operation=dict(operation_id='op',has_baseline=True,baseline_count=1)
    coverage=execution_coverage(rows,sources,lambda:None)
    paths=write_inputs(tmp_path,[operation],sources,[],rows,{'op':coverage},'why',lambda:None)
    roots=[json.loads(line) for line in tmp_path.joinpath('root-comparisons.jsonl').read_text('utf8').splitlines()]
    return paths,roots


def frame(side, identity, start, causes):
    return dict(observation_id=identity,operation_id='op',source_id=side,side=side,
        metric_kind='jank',count=1,thread_id=1,start_ns=start,end_ns=start+100,conclusions=causes)


def cause(name, kind, duration):
    return dict(root_cause=name,root_cause_id=kind,function=name,impact_duration_ns=duration,impact_caliber='running')


def test_root_groups_reuse_native_deduplication_and_keep_evidence_aliases(tmp_path):
    rows=[frame('target','t1',100,[cause('layout','function_load',100),cause('IO','io',20)]),
        frame('target','t1-alias',100,[cause('layout','function_load',100)]),
        frame('target','t2',300,[cause('layout','function_load',50)]),
        frame('baseline','b1',100,[cause('layout','function_load',80),cause('IO','io',30)])]
    paths,roots=handoff(tmp_path,rows)
    assert len(roots)==2
    layout=next(root for root in roots if root['title']=='layout')
    assert layout['target']==dict(affected_frames=2,known_impact_ns=150,unquantified_roots=0)
    assert layout['baseline']==dict(affected_frames=1,known_impact_ns=80,unquantified_roots=0)
    assert layout['frame_delta']==1
    detail=[json.loads(s) for s in tmp_path.joinpath('root-evidence.jsonl').read_text('utf8').splitlines()]
    evidence=detail[layout['evidence']['first_line']:layout['evidence']['last_line']]
    assert {e['observation_id'] for e in evidence}=={'t1','t1-alias','t2','b1'}
    assert all(e['facts_path'] for e in evidence)
    io=next(root for root in roots if root['title']=='IO')
    assert io['target']['affected_frames']==1 and io['frame_delta']==0
    briefing=json.loads(tmp_path.joinpath('briefing.json').read_text('utf8'))
    assert briefing['read_next']['root_comparisons']==paths['root_comparisons_path']
    index=[json.loads(line) for line in tmp_path.joinpath('facts-index.jsonl').read_text('utf8').splitlines()]
    assert {row['original_trace_sha256'] for row in index}=={'saved-target','saved-baseline'}
    assert 'no host causal conclusion' in briefing['investigation_note'].lower()
    first_line=tmp_path.joinpath('root-comparisons.jsonl').read_text('utf8').splitlines()[0]
    assert 'baseline_comparison' not in first_line and 'baseline_root_coverage' not in first_line
    assert first_line.index('"target"')<first_line.index('"title"')


def test_unknown_impact_and_incomplete_baseline_are_not_zero_difference(tmp_path):
    estimated=dict(cause('layout','function_load',100),impact_kind='estimated')
    _,roots=handoff(tmp_path,[frame('target','t',100,[estimated]),frame('baseline','b',100,[])])
    assert roots[0]['target']['known_impact_ns'] is None
    assert roots[0]['frame_delta'] is None
    briefing=json.loads(tmp_path.joinpath('briefing.json').read_text('utf8'))
    assert not briefing['operation_baseline_root_fact_coverage']['op']['complete']


def test_empty_roots_still_deliver_an_input_packet(tmp_path):
    paths,roots=handoff(tmp_path,[frame('target','t',100,[]),frame('baseline','b',100,[])])
    assert not roots and paths['briefing_path']


def test_optional_frame_catalog_error_keeps_operation_inputs(tmp_path, monkeypatch):
    def fail(*args):
        raise ValueError('conflicting frame identity')
    monkeypatch.setattr('perfsage.vnext.summary_frame_comparisons.write_catalog', fail)
    paths, roots = handoff(tmp_path, [frame('target', 't', 100, [])])
    assert paths['briefing_path'] and not roots
    assert 'frame_comparison_input_path' not in paths
    assert paths['frame_comparison_diagnostics'][0]['step'] == 'frame_comparison_input'


def test_same_frame_analysis_roles_are_explicit_without_changing_union_statistics(tmp_path):
    main=frame('baseline','main',100,[cause('ART锁','lock',20)])
    reference=dict(frame('baseline','reference',100,[cause('Java锁','java',15)]),metric_kind='jank_reference')
    rows=[frame('target','target',100,[cause('ART锁','lock',20)]),main,reference]
    before=json.dumps(rows,ensure_ascii=False)
    _,roots=handoff(tmp_path,rows)
    root=next(r for r in roots if r['title']=='Java锁')
    assert root['target']['affected_frames']==0 and root['baseline']['affected_frames']==1
    all_details=[json.loads(s) for s in tmp_path.joinpath('root-evidence.jsonl').read_text('utf8').splitlines()]
    details=all_details[root['evidence']['first_line']:root['evidence']['last_line']]
    assert {(r['observation_id'],r['evidence_role'],r['relation']) for r in details}=={
        ('main','baseline_analysis','same_frame_other_analysis'),
        ('reference','paired_baseline_reference','asserts_root_group')}
    assert next(r for r in details if r['observation_id']=='main')['asserted_cause_refs']==[]
    assert before==json.dumps(rows,ensure_ascii=False)
    saved=[json.loads(s) for p in tmp_path.joinpath('source-facts').glob('*.jsonl') for s in p.read_text('utf8').splitlines()[1:]]
    assert sorted(saved,key=lambda r:r['observation_id'])==sorted(rows,key=lambda r:r['observation_id'])
    pairs=[json.loads(s) for s in tmp_path.joinpath('execution-pairs.jsonl').read_text('utf8').splitlines()]
    assert pairs[0]['execution_label']=='执行 1'


def test_embedded_baseline_reference_points_to_its_actual_parent_record(tmp_path):
    baseline=dict(observation_id='reference',source_id='baseline',thread_id=1,start_ns=100,end_ns=200,
        frame_status='jank',analysis_results=[cause('Java锁','java',15)])
    row=dict(frame('target','target',100,[cause('ART锁','lock',20)]),baseline=baseline,comparison=dict(matched=True))
    _,roots=handoff(tmp_path,[row])
    detail=[json.loads(s) for s in tmp_path.joinpath('root-evidence.jsonl').read_text('utf8').splitlines()]
    ref=next(r for r in detail if r.get('observation_id')=='reference')
    assert ref['evidence_role']=='paired_baseline_reference' and ref['embedded_baseline_of']=='target'
    target_file=next(json.loads(s)['facts_path'] for s in tmp_path.joinpath('facts-index.jsonl').read_text('utf8').splitlines()
        if json.loads(s)['side']=='target')
    assert ref['facts_path']==target_file
