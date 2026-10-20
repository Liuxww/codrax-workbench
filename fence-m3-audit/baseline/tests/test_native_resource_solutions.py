"""Actual ABI resource solutions: native observations + scoped reviewed inputs."""
from copy import deepcopy
import hashlib
import re
from pathlib import Path
import pytest
from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source, STARTUP_TRACE
from test_native_optimization_evidence import findings, proposal

BASE='99b01a65cc4c104933788b3143285ab6bae65827'
SUPPORT='edd8bafb328feda384a1048242a66d77f12b6699'
RECIPES=['rv_incremental','io_access','image_target_size']


def execute(tmp_path,recipe,*,kind='trace',platform='aosp',mutate=None,with_context=True,render=False):
    tmp_path.mkdir(parents=True,exist_ok=True)
    shift=1.02 if kind=='startup' else 0
    events=[]
    def emit(t,body,tid=100):
        name='com.example.app' if tid==100 else 'worker'
        events.append((t+shift,f'{name}-{tid} (100) [000] .... {t+shift:.9f}: {body}\n'))
    def bind(name,a,b):return dict(name=name,start_ns=round((a+shift)*1e9),end_ns=round((b+shift)*1e9))
    emit(.9,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    emit(1,'print: B|100|Choreographer#doFrame 91')
    if recipe=='rv_incremental':
        emit(1.01,'print: B|100|RV FullInvalidate');emit(1.02,'print: B|100|RV onBindViewHolder type=0x1')
        emit(1.15,'print: E');emit(1.17,'print: E')
        items=[dict(id=f'item-{i}',bind_sha256=hashlib.sha256(f'content-{i}'.encode()).hexdigest()) for i in range(8)]
        changed=deepcopy(items);changed[2]['bind_sha256']='b'*64;changed[3]['bind_sha256']='c'*64
        contract=dict(schema='list-update-contract/1',evidence_ref='reviewed-list-inputs',
            full_invalidate=bind('RV FullInvalidate',1.01,1.17),snapshot_semantics='immutable_complete_bind_inputs',
            notification_semantics='same_adapter_notifyDataSetChanged_caused_this_full_invalidate',
            observer_semantics='range_change_equivalent_no_full_refresh_side_effects',publication='same_adapter_main_thread_current_generation',
            adapter_identity='screen-list-42',generation='update-8',old_items=items,new_items=changed,adapter_expression='adapter')
        key='list_update';component='recyclerview';repo='https://android.googlesource.com/platform/frameworks/support';commit=SUPPORT
        code='adapter.notifyDataSetChanged();'
    elif recipe=='image_target_size':
        emit(1.01,'print: B|100|decodeBitmap');emit(1.17,'print: E')
        contract=dict(schema='bitmap-sampling-contract/1',evidence_ref='reviewed-image-inputs',decode=bind('decodeBitmap',1.01,1.17),
            pixel_use='display_only_no_zoom_or_pixel_consumers',decode_options='fresh_unshared_no_inBitmap_no_density_scaling',
            geometry='unrotated_no_crop_full_image_target_pixels',quality='reviewed_subsampling_allowed',content_sha256='a'*64,
            configuration_generation='target-3',source_width=4032,source_height=3024,target_width=500,target_height=300,
            options_expression='options',bitmap_expression='bitmap',path_expression='path')
        key='bitmap_sampling';component='framework';repo='https://android.googlesource.com/platform/frameworks/base';commit=BASE
        code='options.inScaled = false;\noptions.inSampleSize = 1;\nbitmap = BitmapFactory.decodeFile(path, options);'
    else:
        for a,b in [(1.01,1.08),(1.09,1.17)]:
            emit(a,'print: B|100|pread64')
            emit(a+.001,'mm_filemap_add_to_page_cache: dev 123:456 ino 0x123 page=abc pfn=1 ofs=0')
            emit(a+.005,'sched_switch: prev_pid=100 prev_prio=120 prev_state=D ==> next_pid=200 next_prio=120')
            emit(a+.006,'sched_blocked_reason: pid=100 io_wait=1 caller=io_schedule',200)
            emit(b-.005,'sched_wakeup: pid=100 prio=120 success=1 target_cpu=0',200)
            emit(b-.004,'sched_switch: prev_pid=200 prev_prio=120 prev_state=S ==> next_pid=100 next_prio=120',200)
            emit(b,'print: E')
        access=dict(dev='123:456',ino='0x123',file_generation='open-7/content-4',offset=4096,length=512,result=512)
        contract=dict(schema='pread-reuse-contract/1',evidence_ref='reviewed-access-records',
            file_semantics='immutable_regular_file_same_open_description_generation',
            call_mapping='bound_markers_enclose_only_corresponding_pread',
            read_effects='no_per_read_validation_or_observable_side_effects',
            buffer_effects='distinct_valid_nonoverlapping_destinations_first_unmodified',
            failure_semantics='repeat_validation_not_required_fallback_on_short_or_error',
            dev='123:456',ino='0x123',file_generation=access['file_generation'],offset=4096,length=512,first_result=512,second_result=512,
            first_access=deepcopy(access),second_access=deepcopy(access),first_read=bind('pread64',1.01,1.08),second_read=bind('pread64',1.09,1.17),
            fd_expression='fd',first_buffer='bufA',second_buffer='bufB',first_result_expression='nA',second_result_expression='nB')
        key='pread_reuse';component='application';repo='fixture-app';commit='a'*40
        code='nA = pread(fd, bufA, 512, 4096);\nnB = pread(fd, bufB, 512, 4096);'
    emit(1.2,'print: E');emit(1.22,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    if kind=='startup':
        for line in STARTUP_TRACE.read_text(encoding='utf8').splitlines(keepends=True):
            t=float(re.search(r' (\d+\.\d+): ',line)[1])
            if t<2.02:events.append((t,line))
        if not render:
            for t,event in [(2.225,'print: B|100|DrawFrames 91'),(2.24,'print: E')]:
                events.append((t,f'RenderThread-101 (100) [001] .... {t:.9f}: {event}\n'))
        emit(1.215,'print: C|100|QueuedBuffer - com.example.app/surface')
    if render:
        transformed=[]
        for t,line in events:
            if 1.01+shift-1e-8<=t<=1.17+shift+1e-8:
                line=line.replace('com.example.app-100','RenderThread-101').replace('[000]','[001]')
                line=re.sub(r'(?<=pid=)100\b','101',line)
            transformed.append((t,line))
        for t,body in [(1.005,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=101 next_prio=120'),
                       (1.006,'print: B|100|DrawFrames 91'),(1.18,'print: E'),
                       (1.19,'sched_switch: prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')]:
            transformed.append((t+shift,f'RenderThread-101 (100) [001] .... {t+shift:.9f}: {body}\n'))
        events=transformed
    path=tmp_path/'resource.ftrace';path.write_text(''.join(line for _,line in sorted(events)),encoding='utf8')
    source=_source('resource',path,platform=platform,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    snapshot=tmp_path/'business.cpp';snapshot.write_text('// synthetic source mapping, never a real device attestation\n'+code+'\n',encoding='utf8')
    context=dict(schema='optimization-evidence/1',source_id=source['source_id'],trace_sha256=source['sha256'],
        scope=dict(thread_id=101 if render else 100,incarnation=1,start_ns=0,end_ns=5_000_000_000),
        build=dict(schema='codrax-component-build/1',components=[dict(component=component,repository=repo,commit=commit,
            capture=dict(format='atrace',namespace='application'),mapping_evidence='fixture-component-map')]),
        intent=dict(kind='interactive_rendering',required_outputs=['display'],evidence_ref='fixture-task'),
        change_site=dict(repository='fixture-app',commit='a'*40,path='src/business.cpp',line=2,symbol='update',mapping_evidence='fixture-call-map',
            snapshot_path=str(snapshot),sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest()))
    context[key]=contract
    if mutate:mutate(context,path)
    source['sha256']=hashlib.sha256(path.read_bytes()).hexdigest();context['trace_sha256']=source['sha256']
    if with_context:source['optimization_evidence']=context
    config=_config('frame_duration',startup=dict(application='com.example.app',synthetic=False,stop_at_first_frame=True) if kind=='startup' else None)
    config['frame_platform']=platform
    manifest=dict(run_id='resource',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    rows=[dict(row=2,source_id='resource',kind='fence-gap',platform=platform,application_name='com.example.app',start_ns=1_000_000_000,end_ns=1_220_000_000,threshold_ms=33.3)] if kind=='fence-gap' else []
    req=_request(manifest,'resource','resource',native_unit.implementation_identity(),kind=kind,rows=rows)
    req['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    return native_unit.execute(req)['analysis']


@pytest.mark.parametrize('recipe',RECIPES)
@pytest.mark.parametrize('kind',['trace','fence-gap','startup'])
@pytest.mark.parametrize('platform',['aosp','guest'])
def test_shared_actual_abi_produces_bound_code_change(tmp_path,recipe,kind,platform):
    a=execute(tmp_path,recipe,kind=kind,platform=platform);p=proposal(a,recipe)
    assert p['research_level']==2,p
    assert p['source_content_verified'] and not p['device_source_location_verified']
    assert p['code_changes'][0]['before']!=p['code_changes'][0]['after']
    assert not p['code_change_approved'] and p['expected_effect']['estimated_gain_ns'] is None
    assert p['solution_evidence_refs'] and p['unresolved_gaps']==[]
    assert 'snapshot_path' not in repr(p)
    assert all(f['primary_conclusion']==f['hypotheses'][0] for f in findings(a))
    change=p['code_changes'][0]
    if recipe=='rv_incremental':assert change['changed_range']==dict(start=2,count=2,total=8)
    elif recipe=='image_target_size':assert change['sample_size']==8 and change['minimum_decoded_width']>=500
    else:
        assert change['dev']=='123:456' and change['ino']=='0x123'
        assert 'memcpy(bufB, bufA, 512);' in change['after'] and 'else' in change['after']


@pytest.mark.parametrize('recipe',RECIPES)
def test_missing_contract_stays_level_one_and_preserves_all_primary_data(tmp_path,recipe):
    a=execute(tmp_path,recipe);b=execute(tmp_path,recipe,with_context=False)
    assert proposal(b,recipe)['research_level']==1
    for key in ('metrics','groups','formal_groups','ledgers','frame_inventory','impact_attribution','jank_detection'):
        assert a.get(key)==b.get(key),key
    for f,g in zip(findings(a),findings(b)):
        for key in ('primary_conclusion','hypotheses','native_frame_explanations','states_ns','unknown_ns','frame_responsibility','frame_timeline'):
            assert f.get(key)==g.get(key),key


@pytest.mark.parametrize('recipe,key,field,value',[
    ('rv_incremental','list_update','notification_semantics','first_layout'),
    ('rv_incremental','list_update','observer_semantics','unknown'),
    ('rv_incremental','list_update','publication','stale_generation'),
    ('rv_incremental','list_update','old_items',[]),
    ('image_target_size','bitmap_sampling','quality','unknown'),
    ('image_target_size','bitmap_sampling','pixel_use','zoom'),
    ('image_target_size','bitmap_sampling','geometry','rotated'),
    ('image_target_size','bitmap_sampling','decode_options','inBitmap_shared'),
    ('image_target_size','bitmap_sampling','target_width',5000),
    ('image_target_size','bitmap_sampling','source_width',2**63-1),
    ('io_access','pread_reuse','file_semantics','mutable'),
    ('io_access','pread_reuse','read_effects','validation_required'),
    ('io_access','pread_reuse','file_generation','other_generation'),
    ('io_access','pread_reuse','offset',2**63-1),
    ('io_access','pread_reuse','first_result',511),
    ('io_access','pread_reuse','buffer_effects','aliases'),
    ('io_access','pread_reuse','dev','other'),
])
def test_counterexamples_never_promote_or_fail_primary_analysis(tmp_path,recipe,key,field,value):
    p=proposal(execute(tmp_path,recipe,mutate=lambda c,_:c[key].update({field:value})),recipe)
    assert p['research_level']==1 and p['solution_evidence_reason']!='native_branch_and_bound_external_facts_complete'


@pytest.mark.parametrize('mode',['move','duplicate','all_changed','dispersed','same'])
def test_list_computes_identity_and_range_not_boolean_approval(tmp_path,mode):
    def mutate(c,_):
        v=c['list_update'];items=v['new_items']
        if mode=='move':items[0],items[1]=items[1],items[0]
        elif mode=='duplicate':items[1]['id']=items[0]['id']
        elif mode=='all_changed':
            for x in items:x['bind_sha256']='d'*64
        elif mode=='dispersed':items[6]['bind_sha256']='d'*64
        else:v['new_items']=deepcopy(v['old_items'])
    assert proposal(execute(tmp_path,'rv_incremental',mutate=mutate),'rv_incremental')['research_level']==1


@pytest.mark.parametrize('recipe',RECIPES)
@pytest.mark.parametrize('mode',['hash','comment','different_call','thread','async'])
def test_source_content_and_native_call_binding_are_required(tmp_path,recipe,mode):
    def mutate(c,path):
        if mode in ('hash','comment','different_call'):
            s=c['change_site'];p=Path(s['snapshot_path'])
            if mode=='hash':s['sha256']='0'*64
            else:
                data=p.read_text(encoding='utf8')
                data=data.replace('\n','\n// ',1) if mode=='comment' else data.replace('adapter.notifyDataSetChanged','other.notifyDataSetChanged').replace('pread(','pwrite(').replace('BitmapFactory.decodeFile','Other.decodeFile')
                p.write_text(data,encoding='utf8');s['sha256']=hashlib.sha256(p.read_bytes()).hexdigest()
        elif mode=='thread':c['scope']['thread_id']=200
        else:
            text=path.read_text(encoding='utf8')
            for name in ('RV FullInvalidate','decodeBitmap','pread64'):text=text.replace('B|100|'+name,'S|100|'+name+'|7')
            path.write_text(text,encoding='utf8')
    a=execute(tmp_path,recipe,mutate=mutate)
    ps=[p for f in findings(a) for p in f.get('native_optimization_proposals',[]) if p['recipe_id']==recipe]
    assert all(p['research_level']==1 for p in ps)


def test_page_cache_events_alone_never_claim_repeated_pread(tmp_path):
    def mutate(c,_):del c['pread_reuse']['second_access']
    p=proposal(execute(tmp_path,'io_access',mutate=mutate),'io_access')
    assert p['research_level']==1 and p['solution_evidence_reason']=='io_access_records_not_same_resource_and_range'


def test_generated_io_change_preserves_success_short_read_and_error_fallback(tmp_path):
    import os, subprocess
    from perfsage.vnext.build_native import _windows_build_environment
    compiler=Path(__file__).resolve().parents[1]/'.toolchain/LLVM/bin/clang++.exe'
    assert compiler.is_file(),'native acceptance requires the configured compiler'
    change=proposal(execute(tmp_path/'input','io_access'),'io_access')['code_changes'][0]
    code='''#include <cstring>
#include <cstdlib>
#include <cassert>
using std::memcpy;
int calls=0,mode=0;
long long pread(int fd,char* dst,int len,int off) {
    assert(fd==7&&len==512&&off==4096);++calls;
    std::memset(dst,42,len);
    return calls==1&&mode!=0?(mode==1?511:-1):512;
}
int main(int argc,char** argv) {
    mode=argc>1?std::atoi(argv[1]):0;
    int fd=7;char bufA[512]={},bufB[512]={};long long nA=0,nB=0;
'''+change['after']+'''
    assert(nB==512&&calls==(mode==0?1:2));
    assert(std::memcmp(bufA,bufB,512)==0);
}
'''
    path=tmp_path/'change.cpp';path.write_text(code,encoding='utf8');exe=tmp_path/'change.exe'
    env=_windows_build_environment(dict(os.environ));env['PATH']=str(compiler.parent)+os.pathsep+env.get('PATH','')
    result=subprocess.run([str(compiler),'-std=c++17','-O2','-Wall','-Wextra','-Werror',str(path),'-o',str(exe)],capture_output=True,text=True,env=env,timeout=60)
    assert result.returncode==0,result.stdout+result.stderr
    for mode in ['0','1','2']:
        result=subprocess.run([str(exe),mode],capture_output=True,text=True,env=env,timeout=15)
        assert result.returncode==0,result.stdout+result.stderr


def test_small_decode_cannot_borrow_large_decode_diagnosis_for_tier_two(tmp_path):
    def mutate(c,path):
        c['bitmap_sampling']['decode']=dict(name='decodeBitmap',start_ns=1_180_000_000,end_ns=1_181_000_000)
        lines=path.read_text(encoding='utf8').splitlines(keepends=True)
        lines += ['com.example.app-100 (100) [000] .... 1.180000000: print: B|100|decodeBitmap\n',
                  'com.example.app-100 (100) [000] .... 1.181000000: print: E\n']
        lines.sort(key=lambda line:float(re.search(r' (\d+\.\d+): ',line)[1]));path.write_text(''.join(lines),encoding='utf8')
    p=proposal(execute(tmp_path,'image_target_size',mutate=mutate),'image_target_size')
    assert p['research_level']==1 and p['solution_evidence_reason']=='bound_bitmap_decode_not_core_work'


def test_full_invalidation_without_actual_rv_work_cannot_borrow_inflate_diagnosis(tmp_path):
    def mutate(c,path):path.write_text(path.read_text(encoding='utf8').replace('RV onBindViewHolder type=0x1','inflate'),encoding='utf8')
    p=proposal(execute(tmp_path,'rv_incremental',mutate=mutate),'rv_incremental')
    assert p['research_level']==1 and p['solution_evidence_reason']=='list_bind_create_work_not_core_inside_invalidation'


@pytest.mark.parametrize('recipe',RECIPES)
@pytest.mark.parametrize('kind',['trace','fence-gap','startup'])
def test_joint_render_thread_still_requires_admitted_typed_cause(tmp_path,recipe,kind):
    a=execute(tmp_path,recipe,kind=kind,render=True)
    ps=[p for f in findings(a) for p in f.get('native_optimization_proposals',[]) if p['recipe_id']==recipe]
    if recipe=='io_access':
        assert len(ps)==1 and ps[0]['diagnosis_thread_id']==101
        assert ps[0]['research_level']==2,ps[0]['solution_evidence_reason']
    else:
        # The existing joint-render investigation admits generic function_load
        # for these synthetic CPU calls, not a typed list/image mechanism. A
        # valid external contract cannot supply that missing level-1 decision.
        assert not ps
        assert any(c.get('root_cause_id')=='function_load' and c.get('root_cause_thread_id')==101
                   for f in findings(a) for c in f.get('native_frame_explanations',[]))
