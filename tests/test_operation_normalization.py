from perfsage.operation_normalization import normalize_operations, logical_operations


def row(name, ident, start, execution='one', case='case'):
    return dict(operation_name=name, operation_id=ident, operation_index=99,
                operation_start_time_us=start, operation_duration_s=1,
                test_case_name=case, test_case_execution_id=execution)


def test_enclosed_fragments_sorted_and_renumbered():
    original = [row('A','3',2000000), row('B','4',3000000),
                row('A','1',0), row('xxx','2',1000000)]
    result = normalize_operations(original)
    assert [(r['operation_id'],r['operation_name'],r['operation_index']) for r in result] == [
        ('1','A',1),('2','A',1),('3','A',1),('4','B',2)]
    assert result[1]['source_operation_name']=='xxx'
    assert all(r['operation_index']==99 for r in original)
    logical=list(logical_operations(result))
    assert len(logical)==2
    assert logical[0]['source_operation_ids']==['1','2','3']


def test_isolation_and_union_duration():
    result=normalize_operations([row('A','1',0),row('A','2',500000),
                                row('A','3',3000000),row('A','4',0,'two'),
                                row('A','5',0,case='other')])
    logical=list(logical_operations(result))
    assert len(logical)==3
    assert logical[0]['operation_duration_s']==2.5
    assert logical[0]['operation_segments_us']==[[0,1500000],[3000000,4000000]]


def test_canonical_names_merge_all_occurrences_but_do_not_swallow_other_operation():
    original=[row(name,str(i),i*1000000) for i,name in enumerate(
        ['prefix& A ', 'unknown x', 'other&A', 'unmatched transition', 'B', 'third&A'])]
    result=normalize_operations(list(reversed(original)))
    assert [r['operation_name'] for r in result]==['A','A','A','unmatched transition','B','A']
    assert [r['operation_index'] for r in result]==[1,1,1,2,3,1]
    assert [r['operation_id'] for r in result]==[str(i) for i in range(6)]
    a=list(logical_operations(result))[0]
    assert a['source_operation_ids']==['0','1','2','5']
    assert a['operation_segments_us']==[[0,3000000],[5000000,6000000]]
    assert all(r['operation_start_time_us']==0 and r['operation_end_time_us']==6000000
               and r['operation_duration_s']==4 for r in result if r['operation_name']=='A')
    assert normalize_operations(result)==result
    assert original[0]['operation_name']=='prefix& A '


def test_unmatched_between_different_names_never_merges_them():
    result=normalize_operations([row(n,str(i),i*1000000) for i,n in enumerate(
        ['A','unmatched xxx','B','unmatched xxx','C'])])
    assert [r['operation_name'] for r in result]==['A','unmatched xxx','B','unmatched xxx','C']
    assert result[1]['operation_index']==result[3]['operation_index']
    assert len({r['operation_index'] for r in result if r['operation_name'] in ('A','B','C')})==3


def test_ampersand_suffix_and_execution_isolation():
    result=normalize_operations([row('p&x& A ','1',0),row('q&A','2',1000000),
                                row('p&A','3',0,execution='two'),
                                row('p&A','4',0,case='other')])
    assert len(list(logical_operations(result)))==3
    assert all(r['operation_name']=='A' for r in result)
