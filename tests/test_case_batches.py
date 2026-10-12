from perfsage.vnext.case_batches import source_batches
from perfsage.vnext import engine
from perfsage.vnext.run_pipeline import AnalysisContext,ParsedSources


def source(identity,root,side='target'):
    return dict(source_id=identity,path=str(root/(identity+'.ftrace')),
                data_directory=str(root),side=side,status='observed',format='text_ftrace')


def test_cases_keep_both_sides_together_and_unknown_separate(tmp_path):
    rows=[source('a',tmp_path/'a'),source('b',tmp_path/'b'),
          source('ref',tmp_path/'ref','baseline'),source('unknown',tmp_path/'other')]
    scopes=[dict(test_case_name='A',side='target',data_directory=str(tmp_path/'a')),
            dict(test_case_name='B',side='target',data_directory=str(tmp_path/'b')),
            dict(test_case_name='A',side='baseline',data_directory=str(tmp_path/'ref'))]
    batches=source_batches(rows,scopes)
    assert [[row['source_id'] for row in batch['sources']] for batch in batches]==[['a','ref'],['b'],['unknown']]
    assert [batch['ownership'] for batch in batches]==['case','case','unassigned']


def test_shared_trace_cases_are_connected_without_repeated_sources(tmp_path):
    rows=[source('a',tmp_path/'a'),source('b',tmp_path/'b')]
    scopes=[dict(test_case_name=name,side='target',data_directory=str(tmp_path/root))
            for root,name in [('a','A'),('a','B'),('b','B')]]
    batches=source_batches(rows,scopes)
    assert len(batches)==1 and batches[0]['cases']==['A','B']
    assert batches[0]['sources']==rows and batches[0]['ownership']=='shared_cases'


def test_parse_completes_case_batch_before_next_and_restores_input_order(tmp_path,monkeypatch):
    rows=[source('a',tmp_path/'a'),source('b',tmp_path/'b'),source('ref',tmp_path/'ref','baseline')]
    scopes=[dict(test_case_name=name,side=row['side'],data_directory=row['data_directory'])
            for row,name in zip(rows,['A','B','A'])]
    manifest=dict(run_id='test',sources=rows,local_scopes=scopes)
    context=AnalysisContext(tmp_path,manifest,{},2,'python','fingerprint',None,0)
    calls=[]
    def parse(batch_context,**kwargs):
        batch=batch_context.manifest['sources'];calls.append([s['source_id'] for s in batch])
        return ParsedSources({},32,[(s,{}, {}) for s in batch])
    monkeypatch.setattr(engine,'_parse_source_batch',parse)
    monkeypatch.setattr(engine,'append_event',lambda *a,**kw:None)
    result=engine._parse_run_sources(context)
    assert calls==[['a','ref'],['b']]
    assert [s['source_id'] for s,_,_ in result.parsed]==['a','b','ref']


def test_no_catalog_uses_unchanged_parse_path(tmp_path,monkeypatch):
    context=AnalysisContext(tmp_path,dict(sources=[source('a',tmp_path)]),{},1,'python','fingerprint',None,0)
    marker=object()
    monkeypatch.setattr(engine,'_parse_source_batch',lambda actual: marker if actual is context else None)
    assert engine._parse_run_sources(context) is marker


def test_non_trace_and_unsupported_entries_never_inflate_parse_progress(tmp_path,monkeypatch,caplog):
    rows=[dict(source('notes',tmp_path),path=str(tmp_path/'notes.txt'),status='discovered'),
          dict(source('bad',tmp_path),status='unsupported'),
          dict(source('valid',tmp_path),status='observed',format='text_ftrace',sha256='abc')]
    manifest=dict(run_id='test',sources=rows,cache_scope='run')
    from pathlib import Path
    from perfsage.trace_pipeline_vnext import file_digest
    Path(rows[-1]['path']).write_bytes(b'synthetic')
    rows[-1]['sha256']=file_digest(rows[-1]['path'])
    context=AnalysisContext(tmp_path,manifest,{},1,'python','fingerprint',None,0)
    monkeypatch.setattr(engine,'_validated_source',lambda row:row)
    hits=[];events=[]
    monkeypatch.setattr(engine,'_parse_cache_hit',lambda task:hits.append(task[0]['source_id']))
    monkeypatch.setattr(engine,'_parse_source',lambda task:(task[0],{},dict(stage='parse',cache_hit=False)))
    monkeypatch.setattr(engine,'append_event',lambda *a,**kw:events.append(kw))
    result=engine._parse_run_sources(context)
    assert hits==['valid']
    progress=[row for row in events if row['stage']=='parse']
    assert progress[0]['finished']==0 and progress[0]['total']==1
    assert progress[-1]['finished']==1 and progress[-1]['total']==1
    assert [s['source_id'] for s,_,_ in result.parsed]==['notes','bad','valid']
    assert [m['stage'] for _,_,m in result.parsed]==['import_filter','import_filter','parse']


def test_no_eligible_trace_never_reports_diagnostics_as_parse_hits(tmp_path,monkeypatch):
    rows=[dict(source('notes',tmp_path),path=str(tmp_path/'notes.txt'),status='discovered')]
    context=AnalysisContext(tmp_path,dict(run_id='test',sources=rows,cache_scope='run'),{},1,'python','fingerprint',None,0)
    events=[]
    monkeypatch.setattr(engine,'append_event',lambda *a,**kw:events.append(kw))
    monkeypatch.setattr(engine,'_parse_cache_hit',lambda task: (_ for _ in ()).throw(AssertionError('diagnostic lookup')))
    result=engine._parse_run_sources(context)
    assert result.parsed[0][0]['status']=='unsupported'
    assert all(row.get('total',0)==0 for row in events if row['stage']=='parse')


def test_hitrace_directory_pairs_exact_case_execution_and_keeps_all_operations(tmp_path):
    from perfsage.vnext.case_identity import from_trace_path
    rows=[]
    for side,case,operation in [('target','点击_滑动_101','a'),('target','点击_滑动_101','b'),
                                ('target','点击_滑动_102','c'),('baseline','点击_滑动_101','d'),
                                ('baseline','点击_滑动_102','e')]:
        root=tmp_path/side/case/'hitrace'
        rows.append(source(operation,root,side))
    assert from_trace_path(rows[0]['path'])['test_case_name']=='点击_滑动'
    assert from_trace_path(rows[0]['path'])['test_case_execution_id']=='101'
    batches=source_batches(rows,[])
    assert [[row['source_id'] for row in batch['sources']] for batch in batches]==[['a','b','d'],['c','e']]
    assert [batch['case_identities'][0]['test_case_execution_id'] for batch in batches]==['101','102']


def test_stepinfo_execution_ids_do_not_merge_repeated_cases(tmp_path):
    rows=[source(str(index),tmp_path/str(index),'baseline' if index>=2 else 'target') for index in range(4)]
    scopes=[dict(test_case_name='case',test_case_execution_id=str(index%2),
                 side=row['side'],data_directory=row['data_directory']) for index,row in enumerate(rows)]
    batches=source_batches(rows,scopes)
    assert [[row['source_id'] for row in batch['sources']] for batch in batches]==[['0','2'],['1','3']]


def test_directory_without_valid_separator_has_no_invented_case_identity(tmp_path):
    from perfsage.vnext.case_identity import from_trace_path
    assert from_trace_path(tmp_path/'plain'/'hitrace'/'a.ftrace') is None
    assert from_trace_path(tmp_path/'case_'/'hitrace'/'a.ftrace') is None
    assert from_trace_path(tmp_path/'case_id'/'not-hitrace'/'a.ftrace') is None


def test_batch_logs_current_identity_and_count_only_summary(tmp_path,monkeypatch,caplog):
    rows=[source('a',tmp_path/'target'/'点击_滑动_101'/'hitrace'),
          source('ref',tmp_path/'baseline'/'点击_滑动_101'/'hitrace','baseline'),
          source('b',tmp_path/'target'/'其他_102'/'hitrace')]
    scopes=[dict(test_case_name='catalog',side='target',source_id='a')]
    context=AnalysisContext(tmp_path,dict(run_id='test',sources=rows,local_scopes=scopes),{},2,'python','fp',None,0)
    monkeypatch.setattr(engine,'append_event',lambda *a,**k:None)
    monkeypatch.setattr(engine,'_parse_source_batch',lambda ctx,**k:ParsedSources({},32,[(s,{}, {}) for s in ctx.manifest['sources']]))
    engine._parse_run_sources(context)
    messages=[r.getMessage() for r in caplog.records if 'stage=case_batch' in r.getMessage()]
    summary=[m for m in messages if 'status=planned' in m]
    assert len(summary)==1 and 'cases=2 executions=2' in summary[0]
    assert '点击' not in summary[0] and '其他' not in summary[0]
    current=[m for m in messages if 'status=running' in m]
    assert len(current)==2
    assert 'test_case_name="点击_滑动" test_case_execution_id="101"' in current[0]
    assert '其他' not in current[0]
    assert 'test_case_name="其他" test_case_execution_id="102"' in current[1]


def test_shared_batch_log_does_not_dump_all_case_names(caplog):
    engine._log_current_case_batch('run','running',dict(batch=1,batches=1,cases=50,
        executions=50,ownership='shared_cases',sources=2))
    message=caplog.records[-1].getMessage()
    assert 'cases=50 executions=50' in message
    assert 'test_case_name="" test_case_execution_id=""' in message


def test_broad_source_does_not_bridge_precise_case_batches(tmp_path):
    root=tmp_path/'version'
    rows=[source(str(i),root/('case_%s'%i)/'hitrace') for i in range(137)]
    for row in rows:row['data_directory']=str(root)
    rows.append(source('loose',root))
    scopes=[dict(test_case_name='case',execution_id=str(i),side='target',
                 data_directory=str(root)) for i in range(137)]
    batches=source_batches(rows,scopes)
    assert len(batches)==138
    assert all(b['ownership']=='case' and len(b['case_identities'])==1 for b in batches[:-1])
    assert batches[-1]['ownership']=='unassigned'
    assert sum(len(b['sources']) for b in batches)==138


def test_non_trace_files_never_connect_batches(tmp_path):
    rows=[source('a',tmp_path/'a'),source('b',tmp_path/'b'),
          dict(source('bridge',tmp_path),path=str(tmp_path/'stepinfo.json'))]
    scopes=[dict(test_case_name=name,side='target',source_id=identity)
            for identity,name in [('a','A'),('b','B'),('bridge','A'),('bridge','B')]]
    batches=source_batches(rows,scopes)
    assert [b['cases'] for b in batches]==[['A'],['B']]
    assert [s['source_id'] for b in batches for s in b['sources']]==['a','b']


def test_two_thousand_target_and_baseline_keep_twenty_trace_execution_batches(tmp_path):
    rows=[]
    for side in ('target','baseline'):
        for execution in range(200):
            root=tmp_path/side/('case_name_%03d'%execution)/'hitrace'
            for operation in range(10):
                rows.append(source('%s-%03d-%02d'%(side,execution,operation),root,side))
        rows.append(dict(source(side+'-aux',tmp_path/side,side),path=str(tmp_path/side/'stepinfo.json')))
    # A broad catalog must not merge precise directory identities together.
    scopes=[dict(test_case_name='case_name',execution_id='%03d'%execution,
                 side=side,data_directory=str(tmp_path/side))
            for side in ('target','baseline') for execution in range(200)]
    batches=source_batches(rows,scopes)
    assert len(batches)==200
    assert sum(len(batch['sources']) for batch in batches)==4000
    assert len({row['source_id'] for batch in batches for row in batch['sources']})==4000
    for execution,batch in enumerate(batches):
        assert batch['ownership']=='case'
        assert batch['case_identities']==[dict(test_case_name='case_name',test_case_execution_id='%03d'%execution)]
        assert sorted(row['side'] for row in batch['sources'])==['baseline']*10+['target']*10
