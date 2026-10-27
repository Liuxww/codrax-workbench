from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest
from perfsage.vnext.saved_report_inputs import _unit_measurements,frame_scopes

def test_saved_asset_hash_and_identity_are_verified_before_projecting(tmp_path):
    directory=tmp_path
    path=directory/'unit.json'
    value=dict(schema='native-analysis-unit-result/1',unit_identity='u',analysis=dict(comparison_contract=dict(comparison_measurements=dict(schema='comparison-measurements/1',causal_claim=False,measurements=[]))))
    path.write_text(json.dumps(value),'utf-8')
    ref=dict(path=str(path),unit_identity='u',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    assert _unit_measurements(ref)['schema']=='comparison-measurements/1'
    with pytest.raises(ValueError,match='identity'): _unit_measurements(dict(ref,unit_identity='other'))
    with pytest.raises(ValueError,match='digest'): _unit_measurements(dict(ref,sha256='0'*64))

@pytest.mark.parametrize('branch', ['io_objects','blocker_state_observation','state_hypothesis','merged_explanations'])
@pytest.mark.parametrize('depth', [0, 16])
def test_shared_operation_io_branches_preserve_private_object_identity(branch, depth):
    from perfsage.vnext.report_scope_projection import private_object_identities
    from perfsage.workbench.artifacts import _project
    findings=[]
    for index,path in enumerate(('/one/shared.db','/two/shared.db')):
        detail=dict(file=path,impact_duration_ns=1000000)
        child=dict(io_detail=detail)
        cause=dict(status='supported',mechanism='sleep_dependency')
        if branch=='io_objects':cause[branch]=[detail]
        elif branch=='blocker_state_observation':cause[branch]=dict(schema='native-blocker-state-observation/1',components=[child])
        elif branch=='state_hypothesis':cause[branch]=child
        else:cause[branch]=[child]
        # state_hypothesis and merged_explanations already consume one cause
        # level; sleep/root_cause wrappers must preserve the reader's limit.
        for _ in range(depth - (depth>0 and branch in ('state_hypothesis','merged_explanations'))):
            cause=dict(status='supported',mechanism='sleep_dependency',sleep_detail=dict(root_cause=cause))
        findings.append(dict(side='target',source_id='s',observation_id=str(index),
            scope=dict(application='app',test_case_name='case',operation_index=1,operation_name='tap'),hypotheses=[cause]))
    result=dict(findings=findings);before=deepcopy(result)
    clean=_project(private_object_identities(result))
    identities=[]
    def visit(value):
        if isinstance(value,dict):
            if value.get('report_file_identity'):identities.append(value['report_file_identity'])
            for child in value.values():visit(child)
        elif isinstance(value,list):
            for child in value:visit(child)
    visit(clean)
    assert len(identities)==2 and len(set(identities))==2
    assert result==before


def test_saved_jank_scope_binding_does_not_require_operation_inventory():
    finding=dict(source_id='trace',side='target',thread_id=1,start_ns=10,end_ns=20,
                 scope=dict(application='app',operation_name='scroll'))
    measurement=dict(frame_ref={key:finding[key] for key in ('source_id','thread_id','start_ns','end_ns')})
    result=dict(findings=[finding],sources=[])
    binding,=frame_scopes(result,[measurement]).values()
    assert binding['scope']==dict(application='app',application_name='app',operation_name='scroll')
    conflicting=dict(finding,scope=dict(application='other'))
    assert frame_scopes(dict(result,findings=[finding,conflicting]),[measurement])=={('trace',1,10,20):None}
