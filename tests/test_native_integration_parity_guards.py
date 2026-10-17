"""Orchestration guards; root-cause decisions are tested through the real ABI."""
import importlib.util
from pathlib import Path

import pytest

from perfsage.vnext import native_execution


def test_report_does_not_promote_raw_validation_after_final_downgrade():
    from perfsage.analysis.results import _display_hypothesis
    from perfsage.vnext.legacy_report_adapter import _project_pending_cases,_aggregate_application_validation
    primary=dict(mechanism='unknown',status='insufficient',function=None)
    finding=dict(observation_id='obs',side='target',metric_kind='jank',count=3,
        scope=dict(application='sample'),hypotheses=[primary],
        validation_hypotheses=[dict(mechanism='function_load',status='supported',function='rawWork')])
    assert _display_hypothesis(finding) is primary
    pending=_project_pending_cases([dict(id='g',status='insufficient',members=['obs'])],[],{'obs':finding})
    assert len(pending)==1 and pending[0]['status']=='observation'
    assert pending[0]['impact']['affected_jank_frames']==0
    summary=_aggregate_application_validation([finding])['sample']
    assert summary['explained_target_frames']==0 and summary['unexplained_target_frames']==3


def test_completed_resume_checks_kernel_even_when_business_fingerprint_matches(tmp_path,monkeypatch):
    import json
    from perfsage import native_unit
    current=dict(abi=1,artifact_sha256='new-library')
    monkeypatch.setattr(native_unit,'implementation_identity',lambda:current)
    path=tmp_path/'native-unit-order.json'
    assert not native_execution.completed_kernel_matches(tmp_path)
    path.write_text(json.dumps(dict(schema='native-analysis-unit-order/1',
        implementation=dict(current,artifact_sha256='old-library'))),encoding='utf-8')
    assert not native_execution.completed_kernel_matches(tmp_path)
    path.write_text(json.dumps(dict(schema='native-analysis-unit-order/1',implementation=current)),encoding='utf-8')
    assert native_execution.completed_kernel_matches(tmp_path)


def test_full_diff_counts_are_not_limited_to_first_hundred():
    script=Path(__file__).resolve().parents[1]/'scripts'/'verify_native_unit_production.py'
    spec=importlib.util.spec_from_file_location('native_production_audit',script)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    before=dict(findings=list(range(252)),coverage=dict(checked=1),elapsed_ms=1)
    after=dict(findings=[-1]*252,coverage=dict(checked=0),elapsed_ms=99)
    summary=module.difference_summary(before,after)
    assert summary['difference_count']==253
    assert summary['differences_by_field']==dict(coverage=1,findings=252)
    assert len(summary['differences'])==100 and summary['differences_truncated']
    assert not summary['equivalent']


@pytest.mark.parametrize('with_decisions',[False,True])
def test_native_report_projects_saved_explanations_without_python_decisions(monkeypatch,tmp_path,with_decisions):
    from perfsage.analysis import pipeline,mechanisms
    from perfsage.vnext import frame_explanation_assets,legacy_report_adapter
    from perfsage.vnext.result_store import write_result,ResultReader
    def forbidden(*args,**kwargs):raise AssertionError('native report entered old Python analysis')
    monkeypatch.setattr(pipeline,'frame_mechanism_results',forbidden)
    monkeypatch.setattr(mechanisms,'build_frame_mechanism_context',forbidden)
    monkeypatch.setattr(legacy_report_adapter,'_project_frames',lambda *args,**kwargs:[])
    explanations=[dict(root_cause='已保存的追加解释',root_cause_id='saved',rank=2)] if with_decisions else []
    path=tmp_path/'analysis.json'
    write_result(path,dict(analysis_execution_contract='native-complete-unit/1',sources=[],
        groups=[dict(members=['obs'])],findings=[dict(observation_id='obs',side='target',metric_kind='jank',
            thread_id=100,start_ns=1,end_ns=10,count=1,scope={},result={},
            native_frame_explanations=explanations,native_frame_explanation_audit=[])]))
    output=frame_explanation_assets.prepare(path)
    assert list(ResultReader(output).iter_findings())[0]['causes']==explanations


def test_public_resume_handle_cannot_differ_from_native_receipt(monkeypatch,tmp_path):
    source=tmp_path/'trace.ftrace';source.write_text('facts')
    from perfsage.vnext import engine
    monkeypatch.setattr(engine,'_source_snapshot_error',lambda unused:None)
    receipt=dict(analysis=dict(findings=[dict(observation_id='obs',source_id='src',
                 result=dict(continuation=dict(continuation_token='original')))]))
    monkeypatch.setattr(native_execution,'_load_outcome',lambda reference:receipt)
    reference=dict(continuation_observation_ids=['obs'],source_identities=[dict(source_id='src')])
    class Reader:
        def iter_findings(self,identities,**options):
            assert set(identities)=={'obs'}
            yield dict(observation_id='obs',source_id='src',
                       result=dict(continuation=dict(continuation_token='tampered')))
    with pytest.raises(ValueError,match='token integrity'):
        native_execution._validate_continuation_inputs(Reader(),[reference],[dict(source_id='src')],[])


def test_changed_source_is_rejected_before_native_dispatch(monkeypatch):
    from perfsage.vnext import engine
    monkeypatch.setattr(engine,'_source_snapshot_error',lambda unused:'content changed')
    reference=dict(continuation_observation_ids=['obs'],source_identities=[dict(source_id='src')])
    with pytest.raises(ValueError,match='source snapshot changed'):
        native_execution._validate_continuation_inputs(None,[reference],[dict(source_id='src')],[])


@pytest.mark.parametrize('acquisition_failed',[False,True])
def test_reused_fact_assets_resolve_raw_trace_only_for_tool_transport(monkeypatch,tmp_path,acquisition_failed):
    from perfsage.vnext import native_tools,codrax_runner
    trace=tmp_path/'raw.ftrace';trace.write_text('original trace')
    facts=tmp_path/'facts.psfacts';facts.write_bytes(b'compiled facts')
    requested=[];executed=[]
    def call(action,outcome,cancelled,**fields):
        if action=='plan':
            return dict(state={},plan=dict(plan_identity='plan',codrax=[
                dict(id='obs',request=dict(trace=dict(source_id='src')))],io=dict(records=[])))
        assert fields['replies']['codrax'][0]['status']==('failed' if acquisition_failed else 'succeeded')
        return outcome
    monkeypatch.setattr(native_tools,'_native',call)
    def transport(endpoint,folder,request,timeout,cancelled):
        executed.append(request['trace']['path'])
        assert Path(request['trace']['path']).read_text()=='original trace'
        return {}
    monkeypatch.setattr(codrax_runner,'_execute',transport)
    def acquire(source_id):
        requested.append(source_id)
        if acquisition_failed:raise OSError('raw acquisition failed')
        return dict(source_id=source_id,path=str(trace),format='text_ftrace')
    config=dict(codrax=dict(executables=[{}],timeout_seconds=1))
    session=native_tools.ToolSession(tmp_path,config,lambda:False)
    conclusion=dict(analysis=dict(primary_conclusion='preserved'))
    assert session.run(0,conclusion,[dict(source_id='src',path=str(facts),format='native_facts')],
                       resolve_asset=acquire) is conclusion
    assert requested==['src']
    assert bool(executed) is not acquisition_failed
