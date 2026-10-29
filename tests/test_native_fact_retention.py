import json

import pytest
from perfsage.result_retention import clean_completed_run
from test_result_retention import published


def completed(tmp_path):
    root=tmp_path/'run';published(root)
    sources=[dict(source_id=key,side=side,sha256=key) for key,side in
             [('target','target'),('baseline','baseline'),('done','target'),('uncovered','target')]]
    refs=[dict(schema='native-analysis-unit-reference/1',source_identities=sources[:2],continuation_observation_ids=['obs']),
          dict(schema='native-analysis-unit-reference/1',source_identities=[sources[2]],continuation_observation_ids=[])]
    order=dict(schema='native-analysis-unit-order/1',receipts=refs)
    (root/'native-unit-order.json').write_text(json.dumps(order))
    (root/'import.json').write_text(json.dumps(dict(sources=sources)))
    for source in sources+[dict(source_id='unknown')]:
        folder=root/'native-facts'/source['source_id'];folder.mkdir(parents=True)
        (folder/'facts.psfacts').write_bytes(b'facts'*100)
    return root,order


def test_all_completed_covered_sources_are_released_and_report_is_untouched(tmp_path):
    root,order=completed(tmp_path)
    protected={name:(root/name).read_bytes() for name in ('result.json','report.html','native-unit-order.json','import.json')}
    receipt=clean_completed_run(root,'completed')
    assert receipt['removed_bytes']==1500
    assert set(receipt['removed'])=={'native-facts/target','native-facts/baseline','native-facts/done'}
    assert all(not (root/'native-facts'/key).exists() for key in ('target','baseline','done'))
    assert all((root/'native-facts'/key/'facts.psfacts').is_file() for key in ('uncovered','unknown'))
    assert all((root/name).read_bytes()==value for name,value in protected.items())
    assert clean_completed_run(root,'completed')==receipt


def test_completed_frame_references_release_only_their_owned_facts(tmp_path):
    root,order=completed(tmp_path)
    for ref in order['receipts']:
        ref.update(schema='completed-frame-result-reference/1',request_identity='a'*64,header_sha256='b'*64)
        ref.pop('continuation_observation_ids')
    (root/'native-unit-order.json').write_text(json.dumps(order))
    receipt=clean_completed_run(root,'completed')
    assert set(receipt['removed'])=={'native-facts/target','native-facts/baseline','native-facts/done'}
    assert (root/'native-facts/uncovered/facts.psfacts').is_file()
    # Frontier metadata does not justify retaining full events after publication.
    order['receipts'][0]['continuation_observation_ids']=[]
    (root/'native-unit-order.json').write_text(json.dumps(order))
    assert clean_completed_run(root,'completed')['removed_bytes']==1500
    assert (root/'native-facts/unknown/facts.psfacts').is_file()


@pytest.mark.parametrize('mutate',[
    lambda order:order.update(schema='future'),
    lambda order:order['receipts'][0].pop('source_identities'),
    lambda order:order['receipts'][0].pop('continuation_observation_ids'),
    lambda order:order['receipts'][0].update(continuation_observation_ids=[1]),
    lambda order:order['receipts'][0]['source_identities'][0].update(sha256='changed'),
    lambda order:order['receipts'][0]['source_identities'][0].update(source_id='../escape'),
])
def test_uncertain_metadata_preserves_all_facts(tmp_path,mutate):
    root,order=completed(tmp_path);mutate(order)
    (root/'native-unit-order.json').write_text(json.dumps(order))
    clean_completed_run(root,'completed')
    assert len(list((root/'native-facts').glob('*/facts.psfacts')))==5


def test_pending_continuation_prevents_all_work_cleanup(tmp_path):
    root,_=completed(tmp_path)
    (root/'native-continuation-pending.json').write_text('{}')
    (root/'official-traces').mkdir();(root/'official-traces/trace.db').write_bytes(b'recovery')
    assert clean_completed_run(root,'completed') is None
    assert (root/'official-traces/trace.db').read_bytes()==b'recovery'
    assert len(list((root/'native-facts').glob('*/facts.psfacts')))==5


def test_explicit_protected_asset_blocks_the_fact_tree(tmp_path):
    root,_=completed(tmp_path)
    path=root/'native-facts/done/facts.psfacts'
    clean_completed_run(root,'completed',protected_paths=[path])
    assert path.read_bytes()==b'facts'*100


def test_fact_cleanup_failure_is_pending_and_retryable(tmp_path,monkeypatch):
    from pathlib import Path
    root,_=completed(tmp_path);path=root/'native-facts/done/facts.psfacts';unlink=Path.unlink
    def fail(target,*args,**kwargs):
        if target==path:raise PermissionError('busy')
        return unlink(target,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',fail)
    assert clean_completed_run(root,'completed')['status']=='pending' and path.exists()
    monkeypatch.setattr(Path,'unlink',unlink)
    assert clean_completed_run(root,'completed')['status']=='completed' and not path.exists()


def test_active_execution_skips_cleanup_without_waiting_on_reversed_gate_order(tmp_path,monkeypatch):
    from perfsage.vnext import task_publication
    root,_=completed(tmp_path)
    def no_wait(*args):pytest.fail('cleanup must not wait while owning a workbench publication gate')
    monkeypatch.setattr(task_publication,'sleep',no_wait)
    with task_publication.PublicationGate(root.parent,root.name,filename='native-execution.lock').hold():
        assert clean_completed_run(root,'completed') is None
    assert (root/'native-facts/done/facts.psfacts').is_file()
    assert clean_completed_run(root,'completed')['removed_bytes']==1500


@pytest.mark.parametrize('identity',['target.','target ','../outside','CON'])
def test_ambiguous_source_directory_names_are_not_cleanup_proof(tmp_path,identity):
    import os
    if identity=='CON' and os.name!='nt':pytest.skip('Windows reserved path')
    root,order=completed(tmp_path)
    manifest=json.loads((root/'import.json').read_text())
    manifest['sources'][2]['source_id']=identity
    order['receipts'][1]['source_identities'][0]['source_id']=identity
    (root/'import.json').write_text(json.dumps(manifest))
    (root/'native-unit-order.json').write_text(json.dumps(order))
    clean_completed_run(root,'completed')
    assert (root/'native-facts/target/facts.psfacts').is_file()
    assert (root/'native-facts/done/facts.psfacts').is_file()


def test_windows_case_alias_cannot_delete_a_continuable_source(tmp_path):
    import os
    if os.name!='nt':pytest.skip('case-insensitive Windows path contract')
    root,order=completed(tmp_path)
    manifest=json.loads((root/'import.json').read_text())
    manifest['sources'][2]['source_id']='TARGET'
    order['receipts'][1]['source_identities'][0]['source_id']='TARGET'
    (root/'import.json').write_text(json.dumps(manifest))
    (root/'native-unit-order.json').write_text(json.dumps(order))
    clean_completed_run(root,'completed')
    assert (root/'native-facts/target/facts.psfacts').is_file()
