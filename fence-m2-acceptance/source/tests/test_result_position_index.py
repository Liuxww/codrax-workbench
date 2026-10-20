from copy import deepcopy
import pytest
from perfsage.vnext.result_store import ResultReader,write_result


def reference(reader,position,fields=None):
    index=reader._record_index();identity,start,length=index['findings'][position]
    with reader._open() as stream:row=reader._read_span(stream,(start,length))
    paths=[['finding']+path[2:] for path in index['paths'] if len(path)>2 and path[:2]==['findings',position]]
    paths=reader._project_finding(row,paths,reader._result_fields(fields))
    if paths:reader._hydrate({'finding':row},paths)
    return row


def value():
    return {'findings':[{'observation_id':'same','result':{'functions':[{'value':i}],
        'nested':{'events':[{'name':'event'+str(i)}]},'unused':5}} for i in range(20)]}


@pytest.mark.parametrize('fields',[None,('functions',),('unused',),()])
def test_random_positions_duplicate_ids_and_projection_keep_original_behavior(tmp_path,fields):
    path=tmp_path/'result.json';write_result(path,value());left,right=ResultReader(path),ResultReader(path)
    for position in (8,0,19,3,8,-1,True):
        assert left.finding_at(position,result_fields=fields)==reference(right,position,fields)
    row=left.finding_at(0);row['result']['functions'][0]['value']=999
    assert left.finding_at(0)['result']['functions'][0]['value']==0


def test_path_population_is_scanned_once_for_random_reads(tmp_path):
    path=tmp_path/'result.json';write_result(path,value());reader=ResultReader(path)
    class Counted(list):
        visits=0
        def __iter__(self):
            self.visits+=1
            return super().__iter__()
    paths=Counted(reader._record_index()['paths']);reader._index['paths']=paths
    for position in range(20):reader.finding_at(position)
    assert paths.visits==1
    list(reader.iter_findings())
    assert reader._position_paths is None
    for position in range(20):reader.finding_at(position)
    assert paths.visits==2


def test_unused_unhashable_path_does_not_expand_random_read_validation(tmp_path):
    path=tmp_path/'result.json';write_result(path,value());reader=ResultReader(path)
    reader._record_index()['paths'].insert(0,['findings',[9],'result','functions'])
    assert reader.finding_at(0)['result']['functions']==[{'value':0}]
    # Full iteration retains its original globally invalid path-key failure.
    with pytest.raises(TypeError):list(reader.iter_findings())


def test_file_change_is_rejected_even_after_position_cache(tmp_path):
    path=tmp_path/'result.json';write_result(path,value());reader=ResultReader(path);reader.finding_at(0)
    modified=deepcopy(value());modified['tail']='changed'
    write_result(path,modified)
    with pytest.raises(ValueError,match='changed'):reader.finding_at(1)
