"""Actual native batch publication from final records, never legacy checkpoints."""
from contextlib import nullcontext
import copy
import json
from pathlib import Path
import pytest

from perfsage import native_unit
from perfsage.vnext import completed_frames
from perfsage.vnext.completed_reports import CompletedReportSource
from perfsage.vnext.frame_card_records import prepare,visible_card
from perfsage.vnext.frame_card_report import compose as _compose_completed
from perfsage.vnext.native_checkpoints import _save_outcome
from test_native_operation_detail_demand import scoped_request
from test_native_frame_matching_m02 import actual_m02_candidate


def case(tmp_path,name):
    tmp_path.mkdir()
    request=scoped_request(tmp_path)
    def rename(value):
        if isinstance(value,dict):
            for key,item in value.items():
                if key in ('source_id','target_source_id','baseline_source_id') and isinstance(item,str):value[key]=name+'-'+item
                else:rename(item)
        elif isinstance(value,list):
            for item in value:rename(item)
    rename(request)
    request.update(unit_identity=name,analysis_fingerprint='batch-fingerprint',output_profile='report')
    for scope in request['manifest'].get('local_scopes',[]):
        scope.update(test_case_name=name,test_case_execution_id=name)
    return request


def legacy_cards_with_saved_context(analysis,manifest):
    """Compare original visible decisions plus the exact saved context extension."""
    from perfsage.vnext.native_result_projection import trace_result
    from perfsage.vnext.legacy_report_adapter import adapt
    from perfsage.vnext.paired_frame_report import frame_comparison
    by_id={row['observation_id']:row for row in analysis['findings']}
    cards=[visible_card(row) for row in adapt(trace_result(analysis,manifest))['frame']['items']]
    for page in cards:
        row=by_id[page['frame_key']]
        baseline_id=frame_comparison(row.get('comparison')).get('baseline_observation_id')
        for name,finding in (('target',row),('baseline',by_id.get(baseline_id,{}))):
            context=finding.get('summary_context')
            if context and isinstance(page.get(name),dict):page[name]['summary_context']=context
    return cards


@pytest.mark.parametrize('history',[False,True])
@pytest.mark.parametrize('workers',[1,4])
def test_native_batch_final_results_preserve_roots_and_statistics(tmp_path,history,workers):
    requests=[case(tmp_path/name,name) for name in ('first','second')]
    manifest=copy.deepcopy(requests[0]['manifest'])
    manifest['sources']=[source for request in requests for source in request['manifest']['sources']]
    manifest['local_scopes']=[scope for request in requests for scope in request['manifest']['local_scopes']]
    legacy=[];finished=[]
    for request in requests:
        original=native_unit.execute(request)
        legacy.append(_save_outcome(tmp_path/'oracle',request,original,nullcontext,lambda:False))
        request.update(final_frame_results=True,frame_cards_only=True)
        outcome=prepare(native_unit.execute(request),request['manifest'])
        finished.append(completed_frames.save(tmp_path,request,outcome,nullcontext,lambda:False))
    frozen=dict(manifest=manifest,kind='trace',analysis_fingerprint='batch-fingerprint',
        implementation=requests[0]['implementation'],output_profile='report')
    if history:
        from test_history_h02 import envelope
        historical=envelope()
        frozen['history_summary_input']=historical
    else:historical=None
    expected=native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=legacy,frozen_input=frozen))
    actual=_compose_completed(manifest,finished,'batch-fingerprint',requests[0]['implementation'],
        cancelled=lambda:False,workers=workers)
    try:
        rows=list(actual['findings'])
        from perfsage.vnext.native_result_projection import trace_result
        from perfsage.vnext.legacy_report_adapter import adapt
        expected_cards=legacy_cards_with_saved_context(expected,manifest)
        assert [row['frame_card'] for row in rows if row['side']=='target']==expected_cards
        assert actual['unit_count']==2
        assert not {'ledgers','groups','formal_groups','hypothesis_validation','frame_inventory',
                    'history_reviews','comparison_contract','completed_population_summary'}.intersection(actual)
    finally:
        actual['findings'].close()
    # Exercise the same cross-process object delivery used by version batches.
    # Report assembly must succeed with the original Trace files removed.
    from io import BytesIO
    from perfsage.runtime.artifacts import LocalArtifactStore
    from perfsage.runtime.analysis_child import deliver_assets
    from perfsage.runtime.case_results import validate_case_receipts
    from perfsage.runtime.source_materialization import read_descriptor
    # Include CAS sidecar/long-path behavior even under a short pytest root.
    objects=LocalArtifactStore(tmp_path/'objects'/('sealed-snapshot-'+'x'*100))
    parent=objects.put(BytesIO(b'{}'),schema_version='test-request/1',access_domain='project')
    (tmp_path/'analysis.json').write_text('{}',encoding='utf8')
    (tmp_path/'import.json').write_text(json.dumps(dict(config=manifest['config'])),encoding='utf8')
    (tmp_path/'case-receipts.json').write_text(json.dumps(dict(schema='native-analysis-unit-order/1',
        analysis_fingerprint='batch-fingerprint',implementation=requests[0]['implementation'],receipts=finished)),encoding='utf8')
    exported=deliver_assets(objects,parent,tmp_path,manifest['run_id'],'succeeded',
        {'analysis.json':tmp_path/'analysis.json'},1)
    delivered=read_descriptor(objects,exported,access_domain='project')
    references=validate_case_receipts(objects,delivered,'project')
    for source in manifest['sources']:Path(source['path']).unlink()
    replay=_compose_completed(manifest,[item.load() for item in references],'batch-fingerprint',
        requests[0]['implementation'],cancelled=lambda:False)
    try:
        assert list(replay['findings'])==rows
        assert replay['overview']==actual['overview']
    finally:replay['findings'].close()


def test_completed_report_refuses_legacy_input(tmp_path):
    source=CompletedReportSource([{'schema':'native-analysis-unit-reference/1'}],lambda:False)
    with source,pytest.raises(native_unit.NativeUnitRejected,match='legacy'):
        source.read(0,[])


@pytest.mark.parametrize('cards_only',[False,True])
def test_owned_tool_path_finalizes_the_same_frame_results(tmp_path,cards_only):
    def stable(value, parent=''):
        if isinstance(value,dict):
            # This is query execution time, not measured Trace duration.
            return {key:stable(item,key) for key,item in value.items()
                    if not (parent=='runnable_contention' and key=='elapsed_ns')}
        if isinstance(value,list):return [stable(item,parent) for item in value]
        return value
    request=case(tmp_path/'case','owned')
    if cards_only:request['frame_cards_only']=True
    direct=native_unit.execute(dict(request,final_frame_results=True))
    with native_unit.execute_owned(dict(request,final_frame_results=True,defer_frame_explanations=True)) as owner:
        finalized=owner.finalize_frames(request['manifest'],lambda:False)
    for key in ('findings','coverage','ledgers','groups','frame_inventory','frame_result_schema'):
        assert stable(finalized['analysis'].get(key))==stable(direct['analysis'].get(key)),key
    with native_unit.execute_owned(dict(request,final_frame_results=True,defer_frame_explanations=True,
            completed_frame_results=direct['analysis']['findings'])) as owner:
        reused=owner.finalize_frames(request['manifest'],lambda:False)
    assert reused['diagnostics']['investigation']['completed_frames_reused']==reused['diagnostics']['scopes']
    for actual,expected in zip(reused['analysis']['findings'],direct['analysis']['findings']):
        for key in ('observation_id','primary_conclusion','hypotheses','native_frame_explanations'):
            assert actual.get(key)==expected.get(key),key


def test_native_result_reader_cancellation_releases_database_and_row_sink(tmp_path,monkeypatch):
    request=case(tmp_path/'case','cancelled')
    request.update(final_frame_results=True,frame_cards_only=True)
    outcome=prepare(native_unit.execute(request),request['manifest'])
    ref=completed_frames.save(tmp_path,request,outcome,nullcontext,lambda:False)
    readers=[]
    def stop(self,*args):
        readers.append(self)
        raise native_unit.NativeUnitCancelled('controlled result read cancellation')
    monkeypatch.setattr(CompletedReportSource,'read_case',stop)
    with pytest.raises(native_unit.NativeUnitCancelled,match='controlled result read cancellation'):
        _compose_completed(request['manifest'],[ref],request['analysis_fingerprint'],request['implementation'],
            cancelled=lambda:False)
    assert readers and all(not reader.connections for reader in readers)
    assert completed_frames.load(tmp_path,request)[0] is not None


def test_batch_excludes_independent_render_service_results_without_ui_anomalies(tmp_path):
    from test_native_oh_rs_frames import request as oh_request
    requests=[oh_request(tmp_path/name,source_id=name) for name in ('first-rs','second-rs')]
    manifest=copy.deepcopy(requests[0]['manifest'])
    manifest['sources']=[s for request in requests for s in request['manifest']['sources']]
    legacy=[];finished=[]
    for request in requests:
        request['output_profile']='report'
        legacy.append(_save_outcome(tmp_path/'oracle',request,native_unit.execute(request),nullcontext,lambda:False))
        request.update(final_frame_results=True,frame_cards_only=True)
        finished.append(completed_frames.save(tmp_path,request,prepare(native_unit.execute(request),request['manifest']),nullcontext,lambda:False))
    frozen=dict(manifest=manifest,kind='trace',analysis_fingerprint=requests[0]['analysis_fingerprint'],
        implementation=requests[0]['implementation'],output_profile='report')
    expected=native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=legacy,frozen_input=frozen))
    actual=_compose_completed(manifest,finished,frozen['analysis_fingerprint'],frozen['implementation'],
        cancelled=lambda:False)
    try:
        assert not list(actual['findings'])
        assert 'oh_rs_analysis' not in actual
        assert 'oh_rs_analysis' not in expected
        assert 'frame_inventory' not in actual
        assert actual['frame_page_overview']['target_frame_count']==0
    finally:actual['findings'].close()
