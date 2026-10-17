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
