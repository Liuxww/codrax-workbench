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
