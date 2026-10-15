"""Target-driven pruning must not turn unknown data into healthy evidence."""
import re
import pytest
from perfsage.vnext import engine
from perfsage.vnext.target_admission import plan, enabled
from test_case_execution_pipeline import make_run


def normal(path):
    text=path.read_text(encoding='utf-8')
    text=re.sub(r'1\.(\d{6}):',lambda m:'1.%06d:'%(int(m.group(1))//1000),text)
    path.write_text(text,encoding='utf-8')


def test_empty_target_still_detects_all_baselines_and_reports_improvement(tmp_path,monkeypatch):
    run,traces=make_run(tmp_path)
    for path in traces:
        if 'target' in path.parts:normal(path)
    # Reimport changed fixture bytes, rather than bypassing immutable identity.
    run=engine.create_run([tmp_path/'target'],tmp_path/'empty-workspace',baseline=[tmp_path/'baseline'],
        workers=2,backend='python',jank_mode='frame_duration')
    original=engine._parse_source_batch;parsed=[]
    def record(context,*args,**kwargs):
        parsed.extend(row['side'] for row in context.manifest['sources'])
        return original(context,*args,**kwargs)
    monkeypatch.setattr(engine,'_parse_source_batch',record)
    roots=[];calculate=engine._calculate_run_roots
    def record_roots(context,facts):
        result=calculate(context,facts)
        roots.extend(result.observations)
        return result
    monkeypatch.setattr(engine,'_calculate_run_roots',record_roots)
    result=engine.analyze_run(run,workers=2,backend='python')
    assert parsed.count('target')==2 and parsed.count('baseline')==2
    assert result['status']=='succeeded'
    assert len(result['metrics'])==4 and all(row['side']=='baseline' for row in result['metrics'])
    assert not roots
    assert all(not row['hypotheses'] for row in result['findings'])
    assert result['analysis_pruning']['baseline_traces_not_analyzed']==0
    assert result['analysis_pruning']['target_traces_without_jank']==2
    assert all(s['status']=='observed' and not s.get('analysis_skipped') for s in result['sources'] if s['side']=='baseline')
    assert result['coverage']['baseline_not_analyzed']==0
    baseline=sum(row['count'] for row in result['metrics'])
    assert baseline>0 and result['ledgers']['overall']['baseline']==baseline
    assert result['ledgers']['overall']['target']==0 and result['ledgers']['overall']['delta']==-baseline
    assert result['analysis_pruning']['baseline_statistics_scope']=='complete'
    assert all(path.is_file() for path in traces)
    assert not (run/'case-caches').exists()
    report=(run/'codrax-report.html').read_text(encoding='utf-8')
    assert '未分析的基线范围不代表零丢帧' not in report
    assert '检测证据不足，不能据此判定无丢帧' not in report
    from perfsage.vnext.legacy_report_adapter import adapt
    overview=adapt(result)['overview']['version_comparison']
    assert overview.get('baseline_analyzed',True) is True and overview['frame_count_delta']==-baseline
    from perfsage.vnext.result_store import read_result
    assert read_result(run/'analysis.json',('metrics',))['metrics']==list(result['metrics'])


def test_both_normal_sides_detect_without_fact_queries(tmp_path,monkeypatch):
    _,traces=make_run(tmp_path)
    for path in traces:normal(path)
    run=engine.create_run([tmp_path/'target'],tmp_path/'both-normal',baseline=[tmp_path/'baseline'],
        workers=1,backend='python',jank_mode='frame_duration')
    def unexpected(*args,**kwargs):pytest.fail('normal frames need no root fact queries')
    monkeypatch.setattr(engine,'query_snapshot',unexpected)
    result=engine.analyze_run(run,workers=1,backend='python')
    assert result['status']=='succeeded' and result['metrics']==[] and result['findings']==[]
    assert all(source['status']=='observed' for source in result['sources'])
    assert result['analysis_pruning']['baseline_traces_not_analyzed']==0


def test_unknown_target_does_not_skip_baseline(tmp_path,monkeypatch):
    run,traces=make_run(tmp_path)
    for path in traces:
        if 'target' in path.parts:
            path.write_text(path.read_text(encoding='utf-8').replace('Choreographer#doFrame','unknownFrame'),encoding='utf-8')
    run=engine.create_run([tmp_path/'target'],tmp_path/'unknown-workspace',baseline=[tmp_path/'baseline'],
        workers=1,backend='python',jank_mode='frame_duration')
    original=engine._parse_source_batch;parsed=[]
    def record(context,*args,**kwargs):
        parsed.extend(row['side'] for row in context.manifest['sources'])
        return original(context,*args,**kwargs)
    monkeypatch.setattr(engine,'_parse_source_batch',record)
    result=engine.analyze_run(run,workers=1,backend='python')
    assert parsed.count('baseline')==2
    assert result['analysis_pruning']['baseline_traces_not_analyzed']==0
    assert result['analysis_pruning']['targets_detection_unconfirmed']==2


def source(identity,side):
    return dict(source_id=identity,side=side,path='/'+side+'/case_1/hitrace/'+identity+'.ftrace',status='observed')


def scope(identity,side,index,start,end):
    return dict(source_id=identity,side=side,test_case_name='case',test_case_execution_id='1',
                operation_index=index,operation_name='scroll',start_us=start,end_us=end,time_domain='trace')


def test_all_baselines_are_admitted_even_without_target_problem_operations():
    target=source('t','target');a=source('a','baseline');b=source('b','baseline')
    metrics=[dict(source_id='t',side='target',metric_kind='jank',scope={},
                  locations=[dict(unit='ns',start=110000,end=120000)])]
    scopes=[scope('t','target',1,0,100),scope('t','target',2,100,200),
            scope('a','baseline',1,0,100),scope('b','baseline',2,0,100)]
    result=plan([(target,{}, {})],metrics,[target,a,b],scopes,'frame_duration')
    assert result['needed_baselines']==[a,b]
    assert result['skipped_baselines']==[]
    # Directory-wide operations are not proof of a file's coverage.
    for row in scopes[2:]:row.pop('source_id')
    assert plan([(target,{}, {})],metrics,[target,a,b],scopes,'frame_duration')['needed_baselines']==[a,b]


def test_partial_baseline_policy_checkpoint_is_not_reused(monkeypatch):
    from perfsage.vnext import target_admission
    manifest=dict(sources=[],metrics=[])
    current=engine._analysis_fingerprint(manifest,'python')
    monkeypatch.setattr(target_admission,'VERSION','target-demand/1')
    assert engine._analysis_fingerprint(manifest,'python')!=current


def test_baseline_metrics_outside_target_problem_operation_are_retained(tmp_path):
    _,traces=make_run(tmp_path)
    for path in traces:
        if 'target' not in path.parts:continue
        def shorten_second(match):
            stamp=int(match.group(1))*1000000+int(match.group(2))
            if stamp>=1100000:stamp=1100000+(stamp-1100000)//1000
            return '%d.%06d:'%divmod(stamp,1000000)
        path.write_text(re.sub(r'(\d+)\.(\d{6}):',shorten_second,path.read_text(encoding='utf-8')),encoding='utf-8')
    run=engine.create_run([tmp_path/'target'],tmp_path/'op',baseline=[tmp_path/'baseline'],
        run_id='op',workers=1,backend='python',jank_mode='frame_duration')
    manifest=engine.read_json(run/'import.json')
    manifest['local_scopes']=[dict(source_id=source['source_id'],side=source['side'],
        test_case_name='启动',test_case_execution_id=source['test_case_execution_id'],
        operation_index=index,operation_name=name,start_us=start,end_us=end,time_domain='trace')
        for source in manifest['sources']
        for index,name,start,end in ((1,'first',1000000,1100000),(2,'second',1100000,1200000))]
    engine.write_json(run/'import.json',manifest)
    result=engine.analyze_run(run,workers=1,backend='python')
    assert len([row for row in result['metrics'] if row['side']=='target'])==2
    assert len([row for row in result['metrics'] if row['side']=='baseline'])==4
    second=[row for row in result['findings'] if row.get('scope',{}).get('operation_name')=='second']
    assert len(second)==2 and all(row['side']=='baseline' for row in second)
    assert all(not row['hypotheses'] for row in second)
    assert result['analysis_pruning']['baseline_statistics_scope']=='complete'
    assert result['ledgers']['overall']['delta']==sum(row['count']*(1 if row['side']=='target' else -1) for row in result['metrics'])
    from perfsage.vnext.legacy_report_adapter import adapt
    report=adapt(result)
    assert sum(row['baseline_count'] for row in report['overview']['application_distribution'])==sum(row['count'] for row in result['metrics'] if row['side']=='baseline')


def test_missing_clock_or_unscoped_jank_retains_baseline_and_external_startup_is_unchanged():
    target=source('t','target');baseline=source('b','baseline')
    metric=dict(source_id='t',side='target',metric_kind='jank',scope={},
                locations=[dict(unit='ns',start=1,end=2)])
    result=plan([(target,{}, {})],[metric],[target,baseline],[],'frame_duration')
    assert result['needed_baselines']==[baseline]
    assert not enabled(dict(jank_detection=dict(mode='external')),[])
    assert not enabled(dict(jank_detection=dict(mode='frame_duration')),[dict(metric_kind='startup')])


def test_baseline_is_support_not_an_independent_root_investigation(tmp_path):
    run,_=make_run(tmp_path)
    result=engine.analyze_run(run,workers=2,backend='python')
    baseline=[row for row in result['findings'] if row.get('side')=='baseline']
    target=[row for row in result['findings'] if row.get('side')=='target' and row.get('metric_kind')=='jank']
    assert target and baseline
    assert all(not row['hypotheses'] and row['analysis_purpose']=='baseline_frame_reference' for row in baseline)
    assert any(row['hypotheses'] for row in target)


def test_target_first_root_preserved_against_unpruned_pipeline(tmp_path,monkeypatch):
    from perfsage.vnext import target_admission
    run,_=make_run(tmp_path)
    enabled_before=target_admission.enabled
    monkeypatch.setattr(target_admission,'enabled',lambda *args:False)
    before=engine.analyze_run(run,workers=1,backend='python')
    # The second run replaces the same durable result generation. Capture the
    # reference rows before replacement instead of reading a stale lazy view.
    before['findings']=list(before['findings'])
    monkeypatch.setattr(target_admission,'enabled',enabled_before)
    after=engine.analyze_run(run,workers=1,backend='python')
    def first_roots(result):
        return {row['observation_id']:(row.get('top_function'),row.get('hypotheses',[])[:1])
                for row in result['findings'] if row.get('side')=='target' and row.get('metric_kind')=='jank'}
    assert first_roots(after)==first_roots(before)


def test_malformed_radar_and_platform_mismatch_are_not_proven_empty():
    from perfsage.vnext.target_admission import detection_complete
    target=source('t','target')
    raw=dict(thread_names={'10':'com.example.app'},functions={'10':[dict(id=1,name='Choreographer#doFrame 42',
        start_ns=0,end_ns=1000,parent_id=None)]})
    assert detection_complete(target,raw,'frame_duration')
    target['jank_detection']=dict(invalid_fields=1)
    assert not detection_complete(target,raw,'jank_event_sync')
    target['jank_detection']={};target['analysis_platform']='harmony'
    assert not detection_complete(target,raw,'frame_duration')
    target['analysis_platform']='aosp';target['jank_detection']=dict(detected_frames=1)
    raw['functions']['10'][0]['marker_complete']=False
    assert not detection_complete(target,raw,'frame_duration')


def test_problem_operation_can_match_normal_baseline_frames(tmp_path):
    _,traces=make_run(tmp_path)
    for path in traces:
        if 'baseline' in path.parts:normal(path)
        # A shared frame-entry name is only a locator. Supply actual business
        # evidence for this positive normal-baseline correspondence fixture.
        prefix=('com.example.app-10 ( 100) [000] .... 0.999000: tracing_mark_write: B|100|OperationCheckpoint\n'
                'com.example.app-10 ( 100) [000] .... 0.999500: tracing_mark_write: E\n')
        path.write_text(prefix+path.read_text(encoding='utf-8'),encoding='utf-8')
    run=engine.create_run([tmp_path/'target'],tmp_path/'nb',baseline=[tmp_path/'baseline'],
        workers=2,backend='python',jank_mode='frame_duration')
    manifest=engine.read_json(run/'import.json')
    manifest['local_scopes']=[dict(source_id=s['source_id'],side=s['side'],
        test_case_name='启动',test_case_execution_id=s['test_case_execution_id'],operation_index=1,
        operation_name='open',start_us=0,end_us=10000000,time_domain='trace') for s in manifest['sources']]
    engine.write_json(run/'import.json',manifest)
    result=engine.analyze_run(run,workers=2,backend='python')
    references=[f for f in result['findings'] if f.get('metric_kind')=='jank_reference']
    assert references, result['case_comparison_contracts']
    assert all(f['match_status']=='baseline_normal' for f in references)
    assert all(f['scope']['operation_name']=='open' for f in references)


def test_operation_projection_discards_unrelated_operations_before_enrichment():
    from test_vnext_operation_report import fixture
    from perfsage.vnext.operation_report import project_frames
    from perfsage.vnext.target_admission import operation_key
    raw,sources,scopes,metrics=fixture()
    second=[]
    for row in scopes:
        row['end_us']=1100000
        second.append(dict(row,operation_index=2,operation_name='next',start_us=1100000,end_us=1300000))
    projected=project_frames(raw,sources,scopes+second,metrics,'frame_duration',
                             problem_operations={operation_key(scopes[0])})
    assert len(projected['rows'])==3
    assert all(r['scope']['operation_index']==1 for r in projected['rows'])


def test_normal_baseline_operation_pair_requires_exact_clock_alignment():
    from perfsage.vnext.frame_comparison_scope import operation_source_pairs
    offset=1700000000000000
    scope=dict(source_id='b',side='baseline',test_case_name='case',test_case_execution_id='1',
        operation_index=1,operation_name='open',start_us=offset+10,end_us=offset+20,time_domain='unix')
    target=dict(source_id='t',side='target',metric_kind='jank',scope=scope)
    baseline=source('b','baseline')
    baseline['clock_alignment']=dict(status='aligned',offset_ns=offset*1000,uncertainty_ns=0)
    pairs=operation_source_pairs([baseline],[scope],[target])
    assert len(pairs)==1
    assert pairs[0]['baseline_scope']['operation_start_us']==10
    assert pairs[0]['baseline_scope']['operation_end_us']==20
    baseline['clock_alignment']['uncertainty_ns']=1000
    assert not operation_source_pairs([baseline],[scope],[target])
