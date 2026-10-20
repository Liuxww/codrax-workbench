"""V01 observability, cache-proof and actual fixed native execution checks."""
import importlib.util
import json
import os
from pathlib import Path

import pytest


def module():
    path=Path(__file__).resolve().parents[1]/'scripts/workbench_benchmark.py'
    spec=importlib.util.spec_from_file_location('native_benchmark_v01',path)
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value)
    return value


def test_absent_or_unreadable_uss_never_reports_zero():
    benchmark=module()
    for samples in ([],[dict(process_count=0,uss_bytes=0)],
                    [dict(process_count=1,unmeasured_processes=1,uss_bytes=0,memory_sample_complete=False)]):
        observed=benchmark.summarize_uss(samples)
        assert observed['sampled_peak_uss_bytes'] is None
        assert observed['sampled_peak_complete_uss_bytes'] is None
    assert benchmark.summarize_uss([])['all_observed_samples_complete'] is None


def test_partial_uss_is_a_lower_bound_not_complete_or_rss():
    sample=[dict(process_count=2,unmeasured_processes=1,uss_bytes=321,rss_bytes=9999,memory_sample_complete=False),
            dict(process_count=1,unmeasured_processes=0,uss_bytes=123,rss_bytes=8888,memory_sample_complete=True)]
    observed=module().summarize_uss(sample)
    assert observed['sampled_peak_uss_bytes']==321
    assert observed['sampled_peak_complete_uss_bytes']==123
    assert observed['all_observed_samples_complete'] is False
    assert observed['complete_samples']==1 and observed['max_unmeasured_processes']==1


def test_fixed_native_binding_rejects_tamper_before_workspace_creation(tmp_path):
    benchmark=module();source=tmp_path/'kernel.cpp';source.write_text('synthetic source',encoding='utf-8')
    library=tmp_path/'synthetic.dll';library.write_bytes(b'identity-only; never loaded')
    sidecar=library.with_suffix('.dll.build.json')
    sidecar.write_text(json.dumps(dict(artifact_sha256=benchmark._sha(library),
        sources={str(source):benchmark._sha(source)})),encoding='utf-8')
    assert benchmark._candidate_binding(library)['source_count']==1
    source.write_text('changed',encoding='utf-8')
    with pytest.raises(ValueError,match='build sources changed'):
        benchmark.run_native_benchmark(tmp_path/'new',tmp_path/'report.json',native_library=library,sizes=(1,),repeats=2)
    assert not (tmp_path/'new').exists() and not (tmp_path/'report.json').exists()


def test_existing_workspace_and_one_sample_rejected(tmp_path):
    benchmark=module();root=tmp_path/'data';root.mkdir();(root/'keep').write_text('keep',encoding='utf-8')
    with pytest.raises(ValueError,match='new workspace'):
        benchmark.run_native_benchmark(root,tmp_path/'report',native_library='not loaded')
    assert (root/'keep').read_text(encoding='utf-8')=='keep'
    with pytest.raises(ValueError,match='two repetitions'):
        benchmark.run_native_benchmark(tmp_path/'new',tmp_path/'report',native_library='not loaded',repeats=1)


@pytest.mark.parametrize('kwargs',[{'timeout_seconds':float('nan')},{'timeout_seconds':float('inf')},
                                 {'sample_seconds':float('nan')},{'trace_files':1.5}])
def test_nonfinite_or_nonintegral_budget_rejected_before_loading(tmp_path,kwargs):
    with pytest.raises(ValueError):
        module().run_native_benchmark(tmp_path/'new',tmp_path/'report',native_library='not loaded',**kwargs)
    assert not (tmp_path/'new').exists()


def test_full_diff_preserves_missing_null_and_nested_root_changes():
    diff=module()._differences({'root':{'name':'A'},'unknown':None},{'root':{'name':'B'}})
    assert [row['path'] for row in diff]==['/root/name','/unknown']
    assert diff[1]['missing_after'] is True


@pytest.mark.parametrize('phase,path,before,after,classification',[
    ('fact_restore','/findings/0/result/source_status/diagnostics/recovery_status','saved','reused','cache_metadata_change'),
    ('fact_restore','/findings/0/source_status/diagnostics/recovery_status','saved','failed','business_or_unclassified_change'),
    ('fact_restore','/unrelated/diagnostics/recovery_status','saved','reused','business_or_unclassified_change'),
    ('checkpoint_restore','/findings/0/source_status/diagnostics/recovery_status','saved','reused','business_or_unclassified_change'),
    ('fact_restore','/frame_inventory/source_fact_inventory/0/source_id','source-A','source-B','business_or_unclassified_change'),
])
def test_cache_metadata_exception_requires_exact_path_phase_and_values(phase,path,before,after,classification):
    result=module().classify_native_differences(phase,[dict(path=path,before=before,after=after)])
    assert result==[dict(path=path,before=before,after=after,classification=classification)]


@pytest.fixture(scope='module')
def actual_benchmark(tmp_path_factory):
    candidate=os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    assert candidate,'V01 actual-path test requires an explicit verified candidate'
    root=tmp_path_factory.mktemp('v01')
    result=module().run_native_benchmark(root/'data',root/'benchmark.json',native_library=candidate,
        sizes=(2,7),trace_files=2,repeats=2,timeout_seconds=120,source=True)
    return root,result


def test_actual_native_cache_paths_and_full_output_equivalence(actual_benchmark):
    root,result=actual_benchmark
    assert result['status']=='passed',[(row['trial'].get('checks'),row['trial'].get('error')) for row in result['measurements']]
    assert len(result['measurements'])==4 and len(result['distributions'])==8
    assert result['configuration']['backend']=='cpp'
    assert result['environment']['sample_loop']['sleep_seconds']==.02
    assert result['native_stage_breakdown_complete'] is False
    assert result['candidate']['artifact_sha256']==module()._sha(os.environ['PERFSAGE_NATIVE_LIBRARY'])
    for measured in result['measurements']:
        assert measured['child_exit_code']==0
        phases={row['phase']:row for row in measured['trial']['phases']}
        assert len(phases)==4
        assert phases['cold_parse']['recovery_statuses']==['saved','saved']
        assert phases['fact_restore']['recovery_statuses']==['reused','reused']
        assert phases['checkpoint_restore']['stages']['native_execute']['calls']==0
        assert phases['checkpoint_restore']['stages']['global_reduce']['calls']==1
        assert phases['result_reuse']['stages']['native_execute']['calls']==0
        assert phases['result_reuse']['stages']['global_reduce']['calls']==0
        for name in ('checkpoint_restore','result_reuse'):
            assert phases[name]['frames_per_second'] is None and phases[name]['bytes_per_second'] is None
        assert measured['trial']['native_output_equal'] is False
        assert measured['trial']['checkpoint_output_equal'] is True
        assert measured['trial']['native_output_differences']['checkpoint_restore']==[]
        differences=measured['trial']['native_difference_classification']['fact_restore']
        assert differences and all(row['classification'] in ('cache_metadata_change','asset_relocation_metadata') for row in differences)
        assert all(row['before']=='saved' and row['after']=='reused' for row in differences if row['classification']=='cache_metadata_change')
        relocation=[row for row in differences if row['classification']=='asset_relocation_metadata']
        if relocation:
            proof=measured['trial']['native_asset_relocation_validation']['fact_restore']
            assert proof['status']=='verified' and len(proof['units'])==2
        assert measured['trial']['preimport_source_drift']==[]
        for phase in phases.values():
            assert phase['sources']==2 and phase['observed_metrics']==2*measured['frames_per_trace']
            for name in ('parse','fact_restore','index','matching','investigation'):
                assert phase['stages'][name]['elapsed_seconds'] is None
                assert phase['stages'][name]['status']=='not_recorded'
            for call in phase['call_records']:
                if 'result_path' in call:assert module()._sha(call['result_path'])==call['result_sha256']
    saved=json.loads((root/'benchmark.json').read_text(encoding='utf-8'))
    assert saved['status']=='passed' and saved['checks']['inputs_unchanged']


def test_actual_worker_uss_and_distributions_are_observations(actual_benchmark):
    _,result=actual_benchmark
    for measured in result['measurements']:
        summary=measured['worker_subtree_uss']
        assert summary['sample_count']>0
        assert summary['sampled_peak_uss_bytes'] is not None and summary['sampled_peak_uss_bytes']>0
        samples=json.loads(Path(measured['sample_path']).read_text(encoding='utf-8'))
        assert summary==module().summarize_uss(samples)
        for phase in measured['trial']['phases']:
            assert phase['uss_observation']==module().summarize_uss([row for row in samples if row['phase']==phase['phase']])
    for row in result['distributions']:
        observed=row['elapsed_seconds']
        assert observed['count']==2 and len(observed['samples'])==2
        assert observed['minimum']<=observed['median']<=observed['maximum']


def test_real_owned_worker_timeout_keeps_failure_and_samples(tmp_path):
    candidate=os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    assert candidate,'explicit candidate required'
    result=module().run_native_benchmark(tmp_path/'timed',tmp_path/'timeout.json',native_library=candidate,
        sizes=(1,),trace_files=1,repeats=2,timeout_seconds=.001,source=True)
    assert result['status']=='failed' and result['checks']['all_trials'] is False
    assert all(row['timed_out'] and row['child_exit_code']!=0 for row in result['measurements'])
    assert all(row['trial']['error_type']=='TimeoutError' for row in result['measurements'])
    assert all(Path(row['sample_path']).is_file() for row in result['measurements'])


@pytest.fixture
def actual_relocation_pair(tmp_path_factory,actual_benchmark):
    """Copy exact real C++ outcomes; no invented findings or re-solved facts."""
    import copy
    _,benchmark=actual_benchmark
    trial=benchmark['measurements'][0]['trial']
    results=[]
    for phase in ('cold_parse','fact_restore'):
        measured=next(row for row in trial['phases'] if row['phase']==phase)
        call=next(row for row in measured['call_records'] if row['stage']=='global_reduce')
        results.append(json.loads(Path(call['result_path']).read_text(encoding='utf-8')))
    records=copy.deepcopy([trial['registered_references']['cold_parse'],trial['registered_references']['fact_restore']])
    root=tmp_path_factory.mktemp('ap')
    for phase,result,references in zip(('cold_parse','fact_restore'),results,records):
        suffix=('workspace/native-baseline/native-unit-checkpoints' if phase=='cold_parse' else 'fact_restore/checkpoints')
        directory=root/suffix;directory.mkdir(parents=True)
        rows=result['comparison_contract']['frame_matching']['matching_audit']['unit_refs']
        for row,reference in zip(rows,references):
            original=Path(reference['path'])
            path=directory/original.name
            path.write_bytes(original.read_bytes())
            reference['path']=str(path)
            path.with_suffix('.reference.json').write_text(json.dumps(reference),encoding='utf-8')
            row['asset_ref']['path']=str(path)
    # Both locator prefixes move together. The only allowed budget DELTA is
    # unchanged; this fixture does not emulate C++ allocation/node accounting.
    context=dict(owned_root=root,registered_references=records,
                 implementation=benchmark['measurements'][0]['trial']['implementation'])
    assert module()._classify_native_result_pair('fact_restore',*results,**context)['business_equal']
    return root,results,context


def _rewrite_unit(pair,modify):
    _,results,context=pair
    reference=context['registered_references'][1][0]
    path=Path(reference['path'])
    value=json.loads(path.read_text(encoding='utf-8'))
    modify(value)
    raw=json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')
    path.write_bytes(raw)
    reference.update(sha256=module()._sha(path),bytes=len(raw))
    path.with_suffix('.reference.json').write_text(json.dumps(reference),encoding='utf-8')
    results[1]['comparison_contract']['frame_matching']['matching_audit']['unit_refs'][0]['asset_ref']['sha256']=reference['sha256']


def test_two_real_unit_assets_relocate_only_after_full_saved_content_verification(actual_relocation_pair):
    _,results,context=actual_relocation_pair
    checked=module()._classify_native_result_pair('fact_restore',*results,**context)
    assert checked['business_equal']
    proof=checked['asset_validation']
    assert proof['status']=='verified' and len(proof['units'])==2
    assert proof['derived_reservation_delta']==8*proof['string_reservation_delta']
    assert proof['string_reservation_delta']==4*proof['path_utf8_delta']
    assert {row['classification'] for row in checked['classified']}=={'cache_metadata_change','asset_relocation_metadata'}


@pytest.mark.parametrize('change,reason',[
    ('outside_path','asset_not_in_saved_reference_registry'),
    ('unregistered_inside_path','asset_not_in_saved_reference_registry'),
    ('wrong_sha','asset_not_in_saved_reference_registry'),
    ('unknown_schema','asset_reference_schema_unknown'),
    ('unknown_revision','global_audit_not_unit_references'),
    ('unknown_section','asset_section_or_unit_binding_invalid'),
    ('reference_status','asset_section_or_unit_binding_invalid'),
    ('ref_count','global_audit_reference_population_incomplete'),
    ('ref_order','saved_reference_order_or_unit_changed'),
    ('request_identity','saved_reference_frozen_identity_changed'),
    ('implementation','asset_frozen_identity_invalid'),
    ('reference_body','saved_reference_changed'),
    ('raw_bytes','native checkpoint integrity check failed'),
    ('raw_utf8','native checkpoint contains invalid UTF-8/JSON'),
    ('raw_schema','native checkpoint differs from its frozen reference'),
    ('reference_source','native checkpoint differs from its frozen reference'),
    ('derived_cap','matching_audit_reservation_outside_cap'),
    ('derived_boolean','matching_audit_reservation_outside_cap'),
    ('strings_cap','matching_audit_reservation_outside_cap'),
    ('shared_total','shared_budget_binding_invalid'),
    ('shared_cap','shared_budget_binding_invalid'),
    ('own_cost','work_own_cost_or_coverage_changed'),
    ('prepaid_relation','shared_budget_binding_invalid'),
    ('fabricated_correlated_cost','reservation_delta_not_bound_to_verified_path_bytes'),
    ('global_coverage','global_audit_reference_population_incomplete'),
])
def test_asset_or_budget_faults_cannot_be_classified_as_relocation(actual_relocation_pair,change,reason):
    root,results,context=actual_relocation_pair
    after=results[1]
    audit=after['comparison_contract']['frame_matching']['matching_audit']
    asset=audit['unit_refs'][0]['asset_ref']
    work=after['work_evidence_summary']
    reference=context['registered_references'][1][0]
    if change=='outside_path':asset['path']=str(root.parent/'private.json')
    elif change=='unregistered_inside_path':asset['path']=str(root/'unregistered.json')
    elif change=='wrong_sha':asset['sha256']='0'*64
    elif change=='unknown_schema':asset['schema']='unknown/1'
    elif change=='unknown_revision':audit['revision']='frame-matching-audit/99'
    elif change=='unknown_section':audit['unit_refs'][0]['section']='/analysis/unapproved'
    elif change=='reference_status':audit['unit_refs'][0]['status']='unknown'
    elif change=='ref_count':audit['unit_refs'].pop()
    elif change=='ref_order':audit['unit_refs'].reverse()
    elif change=='request_identity':
        reference['request_identity']='1'*64
        Path(reference['path']).with_suffix('.reference.json').write_text(json.dumps(reference),encoding='utf-8')
    elif change=='implementation':reference['implementation']={'abi':1,'artifact_sha256':'0'*64}
    elif change=='reference_body':Path(reference['path']).with_suffix('.reference.json').write_text('{}',encoding='utf-8')
    elif change=='raw_bytes':
        path=Path(reference['path']);path.write_bytes(path.read_bytes()+b' ')
    elif change in ('raw_utf8','raw_schema'):
        path=Path(reference['path'])
        if change=='raw_utf8':raw=b'\xffnot-utf8'
        else:
            value=json.loads(path.read_text(encoding='utf-8'));value['schema']='unknown/1'
            raw=json.dumps(value,ensure_ascii=False).encode('utf-8')
        path.write_bytes(raw);reference.update(sha256=module()._sha(path),bytes=len(raw))
        path.with_suffix('.reference.json').write_text(json.dumps(reference),encoding='utf-8')
        asset['sha256']=reference['sha256']
    elif change=='reference_source':
        reference['source_identities'][0]['source_id']='other-source'
        Path(reference['path']).with_suffix('.reference.json').write_text(json.dumps(reference),encoding='utf-8')
    elif change=='derived_cap':audit['reserved_derived_bytes']=512*1024+1
    elif change=='derived_boolean':audit['reserved_derived_bytes']=True
    elif change=='strings_cap':audit['reserved_string_bytes']=64*1024+1
    elif change=='shared_total':work['shared_total_reserved_bytes']+=1
    elif change=='shared_cap':
        work['own_projection_reserved_bytes']=work['projection_reserved_bytes']=8*1024*1024
        work['shared_total_reserved_bytes']=work['shared_prepaid_derived_bytes']+work['own_projection_reserved_bytes']
    elif change=='own_cost':
        work['own_projection_reserved_bytes']+=1;work['projection_reserved_bytes']+=1;work['shared_total_reserved_bytes']+=1
    elif change=='prepaid_relation':work['shared_prepaid_derived_bytes']+=1
    elif change=='fabricated_correlated_cost':
        audit['reserved_string_bytes']+=4;audit['reserved_derived_bytes']+=32
        work['shared_prepaid_string_bytes']+=4;work['shared_total_string_reserved_bytes']+=4
        work['shared_prepaid_derived_bytes']+=32;work['shared_total_reserved_bytes']+=32
    elif change=='global_coverage':audit['truncated']=True
    checked=module()._classify_native_result_pair('fact_restore',*results,**context)
    assert checked['business_equal'] is False
    assert checked['asset_validation']['status']=='not_established'
    assert reason in checked['asset_validation']['reason']
    assert all(row['classification']!='asset_relocation_metadata' for row in checked['classified'])


@pytest.mark.parametrize('change',('root','scope','endpoint','source','audit_section','continuation'))
def test_same_unit_changed_payload_or_scope_remains_business_difference(actual_relocation_pair,change):
    def modify(value):
        finding=value['analysis']['findings'][0]
        if change=='root':finding['primary_conclusion']['root_cause_id']='a different original root'
        elif change=='scope':finding['scope']['application']='different application'
        elif change=='endpoint':finding['end_ns']+=1
        elif change=='source':value['analysis']['sources'][0]['source_id']='another-source'
        elif change=='audit_section':del value['analysis']['comparison_contract']['frame_matching']
        elif change=='continuation':value['continuation']['unexpected_identity']='changed'
    _rewrite_unit(actual_relocation_pair,modify)
    _,results,context=actual_relocation_pair
    checked=module()._classify_native_result_pair('fact_restore',*results,**context)
    assert checked['business_equal'] is False
    assert checked['asset_validation']['status']=='not_established'
    assert checked['asset_validation']['reason'] in ('unit_analysis_changed_beyond_cache_provenance',
        'asset_section_not_recorded','unit_outcome_receipt_or_continuation_changed')


def test_symlink_and_escape_paths_never_authorize_asset_read(actual_relocation_pair,monkeypatch):
    root,results,context=actual_relocation_pair
    asset=results[1]['comparison_contract']['frame_matching']['matching_audit']['unit_refs'][0]['asset_ref']
    escaped=str(root/'..'/'outside.json')
    asset['path']=escaped
    context['registered_references'][1][0]['path']=escaped
    import perfsage.vnext.native_checkpoints as checkpoints
    original=checkpoints._load_outcome
    loads=[]
    def observed(reference):
        loads.append(reference['path']);return original(reference)
    monkeypatch.setattr(checkpoints,'_load_outcome',observed)
    checked=module()._classify_native_result_pair('fact_restore',*results,**context)
    assert not checked['business_equal'] and escaped not in loads
    link_path=Path(escaped)
    assert not link_path.exists()
    # Portable Windows/Linux symlink rejection without requiring OS link-create
    # privileges: only path metadata is simulated; the loader remains real.
    actual=Path(context['registered_references'][0][0]['path'])
    original_link=Path.is_symlink
    monkeypatch.setattr(Path,'is_symlink',lambda path:True if path==actual else original_link(path))
    loads.clear()
    checked=module()._classify_native_result_pair('fact_restore',*results,**context)
    assert not checked['business_equal'] and not loads


def test_global_first_root_or_unknown_cost_leaf_is_never_dropped(actual_relocation_pair):
    import copy
    _,results,context=actual_relocation_pair
    for mutate in (lambda value:value['findings'][0]['primary_conclusion'].update(root_cause_id='different'),
                   lambda value:value['work_evidence_summary'].update(unknown_shared_field=0)):
        after=copy.deepcopy(results[1]);mutate(after)
        checked=module()._classify_native_result_pair('fact_restore',results[0],after,**context)
        assert not checked['business_equal']
        assert any(row['classification']=='business_or_unclassified_change' for row in checked['classified'])


def _make_m03_io_pair(tmp_path,count=2,unrelated_bytes=0):
    """Real bounded checkpoint IO with synthetic contract bodies; no DLL call.

    Native semantics and cost bases are NOT certified by this fixture. It
    exercises the published fixed metadata delta only; the fresh candidate's
    unedited outputs must still be independently checked after integration.
    """
    import copy
    b=module();implementation={'abi':1,'artifact_sha256':'a'*64}
    totals={'eligible_frames':1,'observed_frames':1,'partial_frames':0,'unmeasured_frames':0,
        'normal_frames':1,'anomaly_frames':0,'detection_unknown_frames':0,
        'available_sources':1,'unavailable_sources':0,'coverage_status':'observed'}
    results=[];registered=[]
    for phase in ('cold','restored-location'):
        directory=tmp_path/phase;directory.mkdir()
        audit_rows=[];measurement_rows=[];records=[];global_pairs=[]
        for index in range(count):
            unit='io-unit-'+str(index);fp='f'*64
            pair=dict(schema='work-measurement-comparison/1',status='observed',comparison_ref='cmp:'+unit,
                measurement_refs={'target':'t:'+unit,'baseline':'b:'+unit},
                observation_refs={'target':'ot:'+unit,'baseline':'ob:'+unit},
                source_refs={'target':'st:'+unit,'baseline':'sb:'+unit},
                state_delta_ns={'running':7},work_differences=[],causal_claim=False)
            measurement=dict(schema='comparison-measurements/1',status='observed',
                binding=dict(unit_identity=unit,analysis_fingerprint=fp,configuration_ref='c'*64,
                    implementation_revision=implementation['artifact_sha256'],measurement_revision='comparison-measurements/1'),
                population=dict(target=copy.deepcopy(totals),baseline=copy.deepcopy(totals),unavailable_sources=0),
                measurements=[],pair_comparisons=[pair],causal_claim=False,
                reservation=dict(derived_bytes=100000,string_bytes=10000,live_document_copies=4))
            sources=[dict(source_id='source-'+unit,sha256='b'*64,side='target')]
            outcome=dict(schema='native-analysis-unit-result/1',unit_identity=unit,analysis_fingerprint=fp,
                attempt='same-attempt',receipt=dict(schema='native-analysis-unit-receipt/1',unit_identity=unit,
                    analysis_unit_identity=unit,analysis_fingerprint=fp,source_identities=sources,run_id='io-run'),
                continuation={},diagnostics={'elapsed_ms':1 if phase=='cold' else 2},
                analysis=dict(run_id='io-run',analysis_fingerprint=fp,
                    findings=[dict(root_cause='original-root',source_status=dict(diagnostics=dict(recovery_status='saved' if phase=='cold' else 'reused')))],
                    comparison_contract=dict(frame_matching=dict(schema='perfsage-vnext-frame-matching/1',
                        matching_audit=dict(revision='frame-matching-audit/1',unit_ref=unit)),comparison_measurements=measurement)))
            outcome['analysis']['unrelated_large_body']='x'*unrelated_bytes
            path=directory/(unit+'.json');raw=json.dumps(outcome,separators=(',',':')).encode('utf-8');path.write_bytes(raw)
            reference=dict(schema='native-analysis-unit-reference/1',path=str(path),sha256=b._sha(path),bytes=len(raw),
                unit_identity=unit,analysis_unit_identity=unit,analysis_fingerprint=fp,run_id='io-run',
                implementation=implementation,request_identity='d'*64,source_identities=sources,reusable=True)
            path.with_suffix('.reference.json').write_text(json.dumps(reference),encoding='utf-8');records.append(reference)
            asset={key:reference[key] for key in ('schema','path','sha256','unit_identity')}
            audit_rows.append(dict(unit_ref=unit,status='available',section='/analysis/comparison_contract/frame_matching',asset_ref=copy.deepcopy(asset)))
            measurement_rows.append(dict(unit_ref=unit,status='available',section='/analysis/comparison_contract/comparison_measurements',
                asset_ref=copy.deepcopy(asset),unit_summary=dict(status='observed',target=copy.deepcopy(totals),baseline=copy.deepcopy(totals),unavailable_sources=0)))
            global_pairs.append(dict(pair,unit_ref=unit,target_reference_status='unique'))
        lengths=sum(len(row['path'].encode('utf-8')) for row in records)
        # Test-only base values, not a C++ allocation algorithm or budget grant.
        audit=dict(revision='frame-matching-audit/1',scope='unit_asset_references',full_unit_audits_inline=False,
            unit_refs=audit_rows,truncated=False,eligible_units=count,not_recorded_units=0,unavailable_units=0,omitted_units=0,
            reserved_derived_bytes=20000+32*lengths,reserved_string_bytes=1000+4*lengths)
        measured=dict(schema='comparison-measurements/1',scope='unit_asset_references',status='observed',
            population={'target':copy.deepcopy(totals),'baseline':copy.deepcopy(totals)},
            population_aggregation='verified_disjoint_source_inventory',unit_refs=measurement_rows,pair_comparisons=global_pairs,
            eligible_units=count,unavailable_units=0,omitted_units=0,not_recorded_units=0,
            completeness=dict(unit_refs_complete=True,population_complete=True,eligible_pair_comparisons=count,omitted_pair_comparisons=0,pair_reference_ambiguities=0),
            reservation=dict(derived_bytes=120000+32*lengths,string_bytes=10000+8*lengths,live_document_copies=4),causal_claim=False)
        prepaid=audit['reserved_derived_bytes']+measured['reservation']['derived_bytes']
        strings=audit['reserved_string_bytes']+measured['reservation']['string_bytes']
        work=dict(schema='work-evidence-summary/1',storage='immutable_unit_receipts',shared_prepaid_derived_bytes=prepaid,
            shared_prepaid_string_bytes=strings,own_projection_reserved_bytes=10000,projection_reserved_bytes=10000,
            own_string_reserved_bytes=1000,shared_total_reserved_bytes=prepaid+10000,shared_total_string_reserved_bytes=strings+1000)
        results.append(dict(comparison_contract=dict(frame_matching=dict(schema='perfsage-vnext-frame-matching/1',matching_audit=audit),comparison_measurements=measured),
            work_evidence_summary=work,findings=[dict(root_cause='original-global-root')]))
        registered.append(records)
    context=dict(owned_root=tmp_path,registered_references=registered,implementation=implementation)
    return results,context


@pytest.fixture
def m03_io_pair(tmp_path):
    return _make_m03_io_pair(tmp_path)


def test_m03_saved_asset_relocation_uses_both_prepaid_components_and_full_diff(m03_io_pair):
    before_after,context=m03_io_pair;b=module()
    original=b._differences(*before_after)
    checked=b._classify_native_result_pair('fact_restore',*before_after,**context)
    assert checked['business_equal'] and original and checked['differences']==original
    proof=checked['asset_validation'];m03=proof['measurement_validation'];delta=proof['path_utf8_delta']
    assert delta!=0 and m03['status']=='verified'
    assert m03['string_reservation_delta']==8*delta and m03['derived_reservation_delta']==32*delta
    assert proof['string_reservation_delta']==4*delta and proof['derived_reservation_delta']==32*delta
    assert {row['classification'] for row in checked['classified']}=={'asset_relocation_metadata'}
    # Checkpoint reuse may never take this exception.
    assert not b._classify_native_result_pair('checkpoint_restore',*before_after,**context)['business_equal']
    # Original strict diff classification remains unchanged.
    assert all(row['classification']=='business_or_unclassified_change' for row in b.classify_native_differences('fact_restore',original))


@pytest.mark.parametrize('change',[
    'missing_measurement','unknown_schema','unknown_field','unit_count','ref_count','ref_order','ref_status','ref_section',
    'ref_path','ref_sha','summary','population','pair_payload','pair_unit','pair_missing','pair_status','omitted_pairs',
    'reference_coverage','cap','boolean_cost','live_copies','prepaid_sum','measurement_fake_delta','audit_measurement_swap',
    'own_cost','global_root','unknown_budget_field',
])
def test_m03_unknown_changed_or_unproven_metadata_remains_unequal(m03_io_pair,change):
    results,context=m03_io_pair;after=results[1];m=after['comparison_contract']['comparison_measurements']
    w=after['work_evidence_summary'];a=after['comparison_contract']['frame_matching']['matching_audit']
    if change=='missing_measurement':after['comparison_contract'].pop('comparison_measurements')
    elif change=='unknown_schema':m['schema']='comparison-measurements/99'
    elif change=='unknown_field':m['unknown']='same name is not authorization'
    elif change=='unit_count':m['eligible_units']+=1
    elif change=='ref_count':m['unit_refs'].pop()
    elif change=='ref_order':m['unit_refs'].reverse()
    elif change=='ref_status':m['unit_refs'][0]['status']='unavailable'
    elif change=='ref_section':m['unit_refs'][0]['section']='/analysis/unknown'
    elif change=='ref_path':m['unit_refs'][0]['asset_ref']['path']=str(context['owned_root'].parent/'private.json')
    elif change=='ref_sha':m['unit_refs'][0]['asset_ref']['sha256']='0'*64
    elif change=='summary':m['unit_refs'][0]['unit_summary']['target']['observed_frames']+=1
    elif change=='population':m['population']['target']['observed_frames']+=1
    elif change=='pair_payload':m['pair_comparisons'][0]['state_delta_ns']['running']+=1
    elif change=='pair_unit':m['pair_comparisons'][0]['unit_ref']='wrong-unit'
    elif change=='pair_missing':m['pair_comparisons'].pop();m['completeness']['eligible_pair_comparisons']-=1
    elif change=='pair_status':m['pair_comparisons'][0]['target_reference_status']='unknown'
    elif change=='omitted_pairs':m['completeness']['omitted_pair_comparisons']=1
    elif change=='reference_coverage':m['completeness']['unit_refs_complete']=False
    elif change=='cap':m['reservation']['derived_bytes']=512*1024+1
    elif change=='boolean_cost':m['reservation']['string_bytes']=True
    elif change=='live_copies':m['reservation']['live_document_copies']=True
    elif change=='prepaid_sum':w['shared_prepaid_derived_bytes']=a['reserved_derived_bytes']
    elif change=='measurement_fake_delta':
        m['reservation']['derived_bytes']+=32;m['reservation']['string_bytes']+=8
        w['shared_prepaid_derived_bytes']+=32;w['shared_total_reserved_bytes']+=32
        w['shared_prepaid_string_bytes']+=8;w['shared_total_string_reserved_bytes']+=8
    elif change=='audit_measurement_swap':a['reserved_derived_bytes']+=32;m['reservation']['derived_bytes']-=32
    elif change=='own_cost':w['own_projection_reserved_bytes']+=1;w['projection_reserved_bytes']+=1;w['shared_total_reserved_bytes']+=1
    elif change=='global_root':after['findings'][0]['root_cause']='changed-global-root'
    elif change=='unknown_budget_field':w['unknown_new_budget']=1
    checked=module()._classify_native_result_pair('fact_restore',*results,**context)
    assert checked['business_equal'] is False
    assert checked['differences']==module()._differences(*results)


@pytest.mark.parametrize('change',['state_delta','unit_root','source','binding','endpoint','measurement_revision','new_measurement_field'])
def test_m03_same_unit_modified_saved_payload_even_with_fresh_sha_is_not_relocation(m03_io_pair,change):
    results,context=m03_io_pair;reference=context['registered_references'][1][0];path=Path(reference['path'])
    outcome=json.loads(path.read_text(encoding='utf-8'));m=outcome['analysis']['comparison_contract']['comparison_measurements']
    if change=='state_delta':m['pair_comparisons'][0]['state_delta_ns']['running']+=1
    elif change=='unit_root':outcome['analysis']['findings'][0]['root_cause']='changed-unit-root'
    elif change=='source':m['pair_comparisons'][0]['source_refs']['target']='other-source'
    elif change=='binding':m['binding']['configuration_ref']='0'*64
    elif change=='endpoint':m['pair_comparisons'][0]['observation_refs']['target']='other-scope'
    elif change=='measurement_revision':m['binding']['measurement_revision']='comparison-measurements/99'
    else:m['new_semantics']=1
    raw=json.dumps(outcome,separators=(',',':')).encode('utf-8');path.write_bytes(raw)
    reference.update(sha256=module()._sha(path),bytes=len(raw))
    path.with_suffix('.reference.json').write_text(json.dumps(reference),encoding='utf-8')
    for section in ('frame_matching','comparison_measurements'):
        parent=results[1]['comparison_contract'][section]
        if section=='frame_matching':parent=parent['matching_audit']
        parent['unit_refs'][0]['asset_ref']['sha256']=reference['sha256']
    checked=module()._classify_native_result_pair('fact_restore',*results,**context)
    assert not checked['business_equal'] and checked['asset_validation']['status']=='not_established'


def test_m03_validation_releases_each_complete_unit_pair_without_second_io(tmp_path_factory,monkeypatch):
    """Measure validation-only Python allocations; globals predate tracing.

    Real file IO, synthetic 1MiB identical unrelated body per saved outcome.
    This is not USS/native memory, and input-global residency is reported
    separately from the incremental validator's tracemalloc peak.
    """
    import collections
    import gc
    import sys
    import tracemalloc
    import weakref
    from perfsage.vnext import native_checkpoints

    class TrackedOutcome(dict):
        pass

    def resident_size(value,seen=None):
        seen=set() if seen is None else seen
        if id(value) in seen:return 0
        seen.add(id(value));size=sys.getsizeof(value)
        if isinstance(value,dict):size+=sum(resident_size(k,seen)+resident_size(v,seen) for k,v in value.items())
        elif isinstance(value,(list,tuple)):size+=sum(resident_size(v,seen) for v in value)
        return size

    original_loader=native_checkpoints._load_outcome
    measurements=[];padding=1024*1024
    for count in (2,16):
        root=tmp_path_factory.mktemp('lp'+str(count))
        results,context=_make_m03_io_pair(root,count=count,unrelated_bytes=padding)
        input_bytes=resident_size((results,context))
        file_bytes=sum(Path(row['path']).stat().st_size for rows in context['registered_references'] for row in rows)
        references=[];reads=[];entries=[]

        def observed_loader(reference):
            value=TrackedOutcome(original_loader(reference))
            references.append(weakref.ref(value))
            reads.append(dict(path=reference['path'],live_roots=sum(ref() is not None for ref in references)))
            return value

        b=module();original_unit_check=b._validate_measurement_relocation_unit
        def observed_unit_check(*args):
            entries.append(sum(ref() is not None for ref in references))
            return original_unit_check(*args)

        monkeypatch.setattr(native_checkpoints,'_load_outcome',observed_loader)
        monkeypatch.setattr(b,'_validate_measurement_relocation_unit',observed_unit_check)
        gc.collect();tracemalloc.start()
        checked=b._classify_native_result_pair('fact_restore',*results,**context)
        current,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
        assert checked['business_equal'],checked['asset_validation']
        assert len(reads)==2*count and all(v==1 for v in collections.Counter(row['path'] for row in reads).values())
        assert max(row['live_roots'] for row in reads)==2
        assert entries==[2]*count
        assert not any(ref() is not None for ref in references)
        measurements.append(dict(units=count,phases=2,padding_bytes_per_file=padding,
            total_asset_file_bytes=file_bytes,input_resident_estimate_bytes=input_bytes,
            validation_python_traced_peak_bytes=peak,validation_python_traced_current_after_bytes=current,
            loader_calls=len(reads),max_live_complete_outcomes=2,unit_check_entry_live_roots=entries,
            live_roots_after_return=0,each_file_read_once=True))
        monkeypatch.setattr(native_checkpoints,'_load_outcome',original_loader)
    small,large=measurements
    assert large['total_asset_file_bytes']>7*small['total_asset_file_bytes']
    assert large['validation_python_traced_peak_bytes']<=small['validation_python_traced_peak_bytes']+4*padding
    assert large['validation_python_traced_peak_bytes']<12*padding+4*1024*1024
    path=tmp_path_factory.getbasetemp()/'m03-rev2-lifetime.json'
    path.write_text(json.dumps(dict(schema='v01-m03-rev2-lifetime/1',measurements=measurements,
        native_execute_count=0,metric='Python tracemalloc additional validator cost; not USS/native/4000 extrapolation'),indent=2)+'\n',encoding='utf-8')


@pytest.mark.parametrize('oversized',('refs','pairs'))
def test_m03_index_count_rejection_precedes_any_unit_identity_index_access(m03_io_pair,oversized):
    """Local contract guard, no native execution or additional asset read."""
    results,context=m03_io_pair
    accesses=[]
    class GuardedReference(dict):
        def __getitem__(self,key):
            accesses.append(key)
            raise AssertionError('per-unit index accessed before capacity rejection')
    # Input metadata already exists before validation. Repeated row references
    # make an oversized list without manufacturing deep result body copies.
    for document,references in zip((row['comparison_contract']['comparison_measurements'] for row in results),
                                    context['registered_references']):
        if oversized=='refs':
            document['unit_refs']=[document['unit_refs'][0]]*1025
            document['eligible_units']=1025
            references[:]=[GuardedReference()]*1025
        else:
            document['pair_comparisons']=[document['pair_comparisons'][0]]*(512*1024+1)
            document['completeness']['eligible_pair_comparisons']=512*1024+1
            references[:]=[GuardedReference() for _ in references]
    with pytest.raises(ValueError,match='measurement_reference_index_capacity_exceeded'):
        module()._measurement_relocation_context(*results,context['registered_references'],context['implementation'])
    assert accesses==[]
