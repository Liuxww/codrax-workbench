"""Global row spill retains conflict markers, scope identity and sorted order."""
import hashlib
import json

import pytest

from perfsage import native_unit
from test_native_version_memory import request


def scope_request(tmp_path,count=3,rows=4):
    data=request(tmp_path,count,1,comparison=True)
    data['reduction_workspace']=str(tmp_path)
    for ordinal,ref in enumerate(data['receipts']):
        from pathlib import Path
        path=Path(ref['path']);value=json.loads(path.read_bytes())
        scopes=[{'source_id':'source-'+str(ordinal),'observation_id':f'obs-{ordinal}-{i}',
                 'source_index':0,'side':ref['source_identities'][0]['side'],'metric_kind':'jank','scope':{},
                 'measurement_status':'measured','extension':{'proof':['evidence'*100]*4},
                 'comparison':None} for i in range(rows)]
        value['receipt']['payload']['scope_views']=scopes
        value['analysis']['scope_views']=scopes
        raw=json.dumps(value,separators=(',',':')).encode();path.write_bytes(raw)
        ref.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
    return data


def test_global_scope_spill_keeps_every_extension_and_rebases_source(tmp_path):
    data=scope_request(tmp_path)
    result=native_unit.reduce(data)
    views=result.get('native_scope_measurements',result['scope_views'])
    assert len(views)==12
    assert [r['observation_id'] for r in views]==[f'obs-{unit}-{i}' for unit in range(3) for i in range(4)]
    assert all(r['extension']=={'proof':['evidence'*100]*4} for r in views)
    assert [r['source_index'] for r in views]==[i for i in range(3) for _ in range(4)]
    assert not list(tmp_path.glob('perfsage-reduce-*.tmp'))


def test_scope_spill_invalid_workspace_fails_without_deleting_inputs(tmp_path):
    data=scope_request(tmp_path/'input')
    data['reduction_workspace']=str(tmp_path/'missing')
    with pytest.raises(native_unit.NativeUnitRejected,match='snapshot|workspace|storage'):
        native_unit.reduce(data)
    from pathlib import Path
    assert all(Path(row['path']).is_file() for row in data['receipts'])
