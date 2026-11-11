"""Tier-2 admission uses native witnesses plus scoped, immutable external facts."""
from copy import deepcopy
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_aosp16_native_p1 import trace as drawing_trace
from test_native_buffer_backpressure import trace as buffer_trace
from test_native_parallel_1_sources_scopes import _config, _source, STARTUP_TRACE

COMMIT='99b01a65cc4c104933788b3143285ab6bae65827'


def context(tmp_path,source,recipe='capture_disable'):
    capture=recipe=='capture_disable'
    code=('setprop debug.hwui.capture_skp_enabled true' if capture else
          'Properties::waitForGpuCompletion = true;')
    snapshot=tmp_path/'启用位置.txt'
    snapshot.write_text('// frozen synthetic enablement fixture\n'+code+'\n',encoding='utf8')
    return dict(schema='optimization-evidence/1',source_id=source['source_id'],trace_sha256=source['sha256'],
        scope=dict(thread_id=101,incarnation=1,start_ns=0,end_ns=5_000_000_000),
        build=dict(schema='codrax-component-build/1',components=[dict(component='hwui',
            repository='https://android.googlesource.com/platform/frameworks/base',commit=COMMIT,
            capture=dict(format='atrace',namespace='application'),mapping_evidence='fixture-build-receipt')]),
        intent=dict(kind='interactive_rendering',required_outputs=['display'],evidence_ref='fixture-task-contract'),
        setting=dict(origin='process_snapshot',evidence_ref='fixture-process-snapshot',
            kind='system_property' if capture else 'native_assignment',
            name='debug.hwui.capture_skp_enabled' if capture else 'Properties::waitForGpuCompletion',
            value='true',picture_callback='absent'),
        enablement_site=dict(repository='fixture-performance-harness',commit='a'*40,path='src/enable.sh' if capture else 'src/enable.cpp',
            line=2,symbol='setup_performance_run',mapping_evidence='fixture-enable-site-build-map',
            snapshot_path=str(snapshot),sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest()))


def execute(tmp_path,*,recipe='capture_disable',platform='aosp',kind='trace',mutate=None):
    marker='endCapture' if recipe=='capture_disable' else 'Finishing GPU work'
    if kind=='startup':
        text=STARTUP_TRACE.read_text(encoding='utf8')
        text=text.replace('2.030000000: print: E','2.040000000: print: E')
        text=text.replace('2.035000000: print: C','2.045000000: print: C')
        text=text.replace('RenderThread-101 ( 100) [000] .... 2.040000000:',
                          'RenderThread-101 ( 100) [000] .... 2.050000000:')
        for stamp,body in [(2.024,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=101 next_prio=120'),
                           (2.026,'print: B|100|'+marker),(2.038,'print: E'),
                           (2.055,'sched_switch: prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')]:
            text+=f'RenderThread-101 (100) [001] .... {stamp:.9f}: {body}\n'
        path=tmp_path/'startup.ftrace'
        lines=text.splitlines(keepends=True);lines.sort(key=lambda x:float(re.search(r' (\d+\.\d+): ',x)[1]))
        path.write_text(''.join(lines),encoding='utf8')
    elif kind=='fence-gap':
        path=buffer_trace(tmp_path/'guest.ftrace',platform=platform,render=True,running=True)
        lines=[line for line in path.read_text(encoding='utf8').splitlines(keepends=True)
               if not ('RenderThread-101' in line and ('ProducerSurfaceDelegator::DequeueBuffer' in line or '1.158000000' in line))]
        lines.extend([f'RenderThread-101 (100) [000] .... 1.025000000: print: B|100|{marker}\n',
                      'RenderThread-101 (100) [000] .... 1.130000000: print: E\n'])
        lines.sort(key=lambda x:float(re.search(r' (\d+\.\d+): ',x)[1]));path.write_text(''.join(lines),encoding='utf8')
    else:
        path=drawing_trace(tmp_path,marker,render=True,waiting=recipe=='forced_sync_disable')
        # A first AOSP frame without a counter/callback has no evidence window.
        # Close a real predecessor strictly before the tested doFrame begins.
        lines=path.read_text(encoding='utf8').splitlines(keepends=True)
        lines.extend([
            'com.example.app-100 (100) [000] .... 0.998000000: print: B|100|Choreographer#doFrame 41\n',
            'com.example.app-100 (100) [000] .... 0.999999999: print: E\n',
        ])
        lines.sort(key=lambda line:float(line.split('.... ')[1].split(':')[0]))
        path.write_text(''.join(lines),encoding='utf8')
    source=_source('solution',path,platform=platform,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    source['optimization_evidence']=context(tmp_path,source,recipe)
    if mutate:mutate(source['optimization_evidence'])
    config=_config('frame_duration',startup=dict(application='com.example.app',synthetic=False,stop_at_first_frame=True) if kind=='startup' else None)
    config['frame_platform']=platform
    manifest=dict(run_id='solution',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    rows=[dict(row=2,source_id='solution',kind='fence-gap',platform=platform,application_name='com.example.app',
        start_ns=1_000_000_000,end_ns=1_161_000_000,threshold_ms=33.3)] if kind=='fence-gap' else []
    request=_request(manifest,'solution','solution',native_unit.implementation_identity(),kind=kind,rows=rows)
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    return native_unit.execute(request)['analysis']


def findings(analysis):
    yield from analysis.get('findings',[])
    for w in analysis.get('window_calculations',[]):yield from w.get('details',[])
    yield from analysis.get('startup_calculations',{}).get('findings',[])


def proposal(analysis,recipe):
    return next(p for f in findings(analysis) for p in f.get('native_optimization_proposals',[]) if p['recipe_id']==recipe)


@pytest.mark.parametrize('recipe',['capture_disable','forced_sync_disable'])
@pytest.mark.parametrize('platform',['aosp','guest'])
def test_verified_enablement_produces_implementable_change_without_changing_root(tmp_path,recipe,platform):
    a=execute(tmp_path,recipe=recipe,platform=platform);p=proposal(a,recipe)
    assert p['research_level']==2 and p['readiness']=='ready_for_implementation'
    assert p['status']=='proposed' and p['unresolved_gaps']==[]
    assert p['source_content_verified'] and not p['device_source_location_verified']
    assert p['applicability']=='provided_build_and_run_contract'
    assert p['code_changes'][0]['before'].endswith('true' if recipe=='capture_disable' else 'true;')
    assert 'false' in p['code_changes'][0]['after'] and p['code_changes'][0]['activation']
    assert p['solution_evidence_refs'] and p['solution_evidence_digest']
    assert p['code_change_approved'] is False and p['expected_effect']['estimated_gain_ns'] is None
    assert all(c['status']!='unknown' for c in p['preconditions'])
    assert p['component_locations'][-1]['role']=='verified_enablement_site'
    assert 'snapshot_path' not in repr(p) and 'frozen synthetic enablement fixture' not in repr(p)
    for f in findings(a):assert f['primary_conclusion']==f['hypotheses'][0]


@pytest.mark.parametrize('kind,platform',[('fence-gap','guest'),('startup','aosp')])
def test_fence_and_startup_use_same_evidence_admission(tmp_path,kind,platform):
    p=proposal(execute(tmp_path,kind=kind,platform=platform),'capture_disable')
    assert p['research_level']==2 and p['code_changes'][0]['after'].endswith('false')


@pytest.mark.parametrize('mutate,reason',[
    (lambda c:c.update(trace_sha256='0'*64),'trace_evidence_identity_mismatch'),
    (lambda c:c.update(source_id='another'),'trace_evidence_identity_mismatch'),
    (lambda c:c['scope'].update(thread_id=100),'evidence_scope_or_thread_lifetime_mismatch'),
    (lambda c:c['scope'].update(incarnation=2),'evidence_scope_or_thread_lifetime_mismatch'),
    (lambda c:c['scope'].update(end_ns=1_000_000_000),'evidence_scope_or_thread_lifetime_mismatch'),
    (lambda c:c['build']['components'][0].update(commit='a'*40),'reviewed_component_mapping_missing'),
    (lambda c:c['build']['components'][0].update(mapping_evidence=''),'reviewed_component_mapping_missing'),
    (lambda c:c['build'].update(example_only=True),'component_build_unverified'),
    (lambda c:c['build']['components'][0]['capture'].update(namespace='host'),'reviewed_component_mapping_missing'),
    (lambda c:c['build']['components'].append(deepcopy(c['build']['components'][0])),'component_build_ambiguous'),
    (lambda c:c['intent'].update(required_outputs=['display','skp']),'diagnostic_output_or_completion_contract_unknown'),
    (lambda c:c['intent'].update(required_outputs=[]),'diagnostic_output_or_completion_contract_unknown'),
    (lambda c:c['intent'].update(evidence_ref=''),'diagnostic_output_or_completion_contract_unknown'),
    (lambda c:c['setting'].update(picture_callback='registered'),'actual_enablement_path_unknown'),
    (lambda c:c['setting'].update(value='false'),'actual_enablement_path_unknown'),
    (lambda c:c['enablement_site'].update(path='../enable.sh'),'actual_change_location_missing'),
    (lambda c:c['enablement_site'].update(sha256='0'*64),'code_snapshot_unavailable_changed_or_oversized'),
    (lambda c:c['enablement_site'].update(snapshot_path='missing-code-source.txt'),'code_snapshot_unavailable_changed_or_oversized'),
    (lambda c:c['enablement_site'].update(line=99),'enablement_line_not_found'),
    (lambda c:c['enablement_site'].update(line=1),'enablement_expression_not_reviewed'),
])
def test_missing_conflicting_or_stale_evidence_stays_explanation_without_failing_analysis(tmp_path,mutate,reason):
    p=proposal(execute(tmp_path,mutate=mutate),'capture_disable')
    assert p['research_level']==1 and p['status']=='candidate'
    assert p['solution_evidence_reason']==reason and p['unresolved_gaps']


def test_boolean_claims_cannot_promote_and_hypotheses_remain_equal(tmp_path):
    def mutate(c):
        c.clear();c.update(schema='optimization-evidence/1',approved=True,research_level=2,ready=True)
    a=execute(tmp_path,mutate=mutate);p=proposal(a,'capture_disable')
    assert p['research_level']==1
    assert all(f['primary_conclusion']==f['hypotheses'][0] for f in findings(a))


@pytest.mark.parametrize('mode',['directory','oversized','commented','heredoc'])
def test_unusable_snapshot_is_optional_and_never_executed(tmp_path,mode):
    def mutate(c):
        from pathlib import Path
        site=c['enablement_site'];path=Path(site['snapshot_path'])
        if mode=='directory':site['snapshot_path']=str(tmp_path)
        else:
            data=(b'x'*1048577 if mode=='oversized' else b'// comment\n// setprop debug.hwui.capture_skp_enabled true\n'
                  if mode=='commented' else b'cat <<END\nsetprop debug.hwui.capture_skp_enabled true\nEND\n')
            path.write_bytes(data)
            site['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    p=proposal(execute(tmp_path,mutate=mutate),'capture_disable')
    assert p['research_level']==1 and p['code_change_approved'] is False


def test_native_assignment_inside_block_comment_does_not_become_change_site(tmp_path):
    def mutate(c):
        from pathlib import Path
        path=Path(c['enablement_site']['snapshot_path'])
        path.write_bytes(b'/* inactive example\nProperties::waitForGpuCompletion = true;\n*/\n')
        c['enablement_site']['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    p=proposal(execute(tmp_path,recipe='forced_sync_disable',mutate=mutate),'forced_sync_disable')
    assert p['research_level']==1 and p['solution_evidence_reason']=='enablement_expression_not_reviewed'


def test_explicit_non_example_build_is_allowed(tmp_path):
    p=proposal(execute(tmp_path,mutate=lambda c:c['build'].update(example_only=False)),'capture_disable')
    assert p['research_level']==2


def test_source_snapshot_relocation_keeps_semantic_solution_identity(tmp_path):
    from pathlib import Path
    first=proposal(execute(tmp_path),'capture_disable')
    def mutate(c):
        original=Path(c['enablement_site']['snapshot_path']);copied=tmp_path/'relocated.txt'
        copied.write_bytes(original.read_bytes());c['enablement_site']['snapshot_path']=str(copied)
    second=proposal(execute(tmp_path,mutate=mutate),'capture_disable')
    assert first['proposal_id']==second['proposal_id'] and first['solution_evidence_digest']==second['solution_evidence_digest']


def test_startup_markup_pauses_ready_status_and_activation():
    from perfsage.startup_report import supplementary_evidence
    p=dict(title='方案',presentation=dict(status='可实施方案',note='未执行修改'),
        code_changes=[dict(activation='<script>bad()</script>')])
    before=deepcopy(p)
    assert supplementary_evidence(dict(optimization_proposals=[p]))==''
    assert p==before
