"""Source ownership hints for operation reporting, independent of cause attribution."""
import json
import re


# Source entry points are for triage. A framework event does not establish fault.
ANDROID = {
    'recycler': ('应用界面 · AndroidX RecyclerView',
        'platform/frameworks/support/recyclerview/recyclerview/src/main/java/androidx/recyclerview/widget/RecyclerView.java',
        ('RV CreateView','RV OnBindView','RV Scroll')),
    'view': ('Android 界面框架 · 测量与布局',
        'platform/frameworks/base/core/java/android/view/ViewRootImpl.java',('measure','layout','ViewRootImpl')),
    'resources': ('Android 资源管理',
        'platform/frameworks/base/core/java/android/content/res/AssetManager.java',('AssetManager.java','AssetManager.getResourceValue')),
    'shader': ('Android 图形渲染 · HWUI',
        'platform/frameworks/base/libs/hwui/pipeline/skia/ShaderCache.cpp',('initShaderDiskCache','ShaderCache::')),
    'art_gc': ('Android 运行时 · ART 垃圾回收',
        'platform/art/runtime/gc/collector/garbage_collector.h',('GC: Wait For Completion','ProcessMarkStack')),
    'memory': ('Android 内核 · 虚拟内存',
        'kernel/common/mm/mprotect.c',('mprotect','__arm64_sys_mprotec')),
}
HARMONY = {
    'arkui': ('OpenHarmony 界面框架 · ArkUI',
        'arkui_ace_engine/frameworks/core/components_ng/base/frame_node.cpp',('FrameNode::Measure','FrameNode::Layout')),
    'render': ('OpenHarmony 图形渲染 · RenderService',
        'graphic_graphic_2d/rosen/modules/render_service/core/pipeline/main_thread/rs_main_thread.cpp',('RSMainThread::',)),
    'ark_gc': ('OpenHarmony 方舟运行时 · 垃圾回收',
        'arkcompiler_ets_runtime/ecmascript/mem/heap.cpp',('Heap::CollectGarbage','Heap::TriggerConcurrentMarking')),
    'resmgr': ('OpenHarmony 资源管理',
        'global_resource_management/frameworks/resmgr/src/resource_manager_impl.cpp',('ResourceManagerImpl::',)),
}


def source_candidates(platform, facts):
    if platform in ('android','aosp','guest'):
        modules = ANDROID
    elif platform in ('harmony','openharmony','host'):
        modules = HARMONY
    else:
        return {}
    evidence = json.dumps([fact for fact in facts if fact.get('side')!='baseline'
                           and fact.get('platform',platform)==platform],ensure_ascii=False)
    prefix = {'guest':'卓易通客体 · ','host':'卓易通宿主 · '}.get(platform,'')
    result = {}
    for key,(label,path,points) in modules.items():
        matches = [p for p in points if re.search(r'(?<![\w])'+re.escape(p)+r'(?![\w])',evidence,re.ASCII)]
        if matches:
            result[key] = dict(owner_domain=prefix+label,owner_source=path,points=matches)
    return result


def owner_evidence(platform, facts):
    """Bound the agent's choice by the strongest evidence on each target reference."""
    options={}
    for ref,f in facts.items():
        if f.get('side')=='baseline' or f.get('platform',platform)!=platform:
            continue
        wait=f.get('saved_wait') or f.get('saved_sleep_dependency') or {}
        options_for_ref={}
        if f.get('findings'):
            nested=owner_evidence(platform,{n:dict(x,evidence=x.get('saved_observation',''))
                                            for n,x in enumerate(f['findings'])})
            for choices in nested.values():
                for key,level in choices.items():
                    if options_for_ref.get(key)!='明确领域':
                        options_for_ref[key]=level
        load=f.get('exclusive_running_ns',0) or 0
        measured=load>0 or f.get('recorded_impact') or f.get('target_load') or f.get('load')
        for key,module in source_candidates(platform,[f]).items():
            points=module['points']
            blocking=wait.get('blocker_tid') and wait.get('function_ns') and wait.get('function') in points
            direct=load>0 and f.get('function') in points and f.get('thread_id')
            shader=(key=='shader' and f.get('root_cause_id')=='shader_cache_cpu'
                    and f.get('thread_role')=='render' and f.get('scheduler_state')=='running'
                    and '独占 Running' in f.get('evidence','') and measured)
            if key in ('view','recycler','arkui') and measured:
                options_for_ref['app']='候选领域'
                options_for_ref[key]='候选领域'
            elif blocking or direct or shader:
                options_for_ref[key]='明确领域'
            elif measured or wait.get('wait_ns') or f.get('saved_lock_samples'):
                options_for_ref[key]='候选领域'
        if f.get('root_cause_id')=='cpu_supply' and measured:
            options_for_ref['supply']='候选领域'
        if load>0 and f.get('thread_id') and f.get('function') and (
                f.get('function_owner')=='third_party' or
                f.get('app_package') and f['function'].startswith(f['app_package']+'.')
                and not f['app_package'].startswith(('android.','com.android.','com.ohos.'))):
            options_for_ref['app']='明确领域'
        if options_for_ref:
            options[ref]=options_for_ref
    return options


def attribution(label, modules, options):
    """Validate each proposed domain against its own cited execution evidence."""
    result=dict(owner_domain='待确认',owner_level='待确认')
    source=modules.get(label.get('module'))
    if source:
        result.update(source_module=source['owner_domain'],owner_source=source['owner_source'])
    decision=label.get('owner',{})
    reason=decision.get('reason','')
    names={k:v['owner_domain'] for k,v in modules.items()}
    names.update(app='三方应用',supply='系统调度与功耗管理')
    choices=decision.get('domains',[])
    if decision.get('level')=='待确认':
        result['owner_basis']=reason
        return result
    if not choices or not reason or any(
            c.get('key') not in names or c.get('key') not in options.get(c.get('ref'),{}) for c in choices):
        result['owner_basis']='缺少可验证的目标侧耗时归属证据'
        return result
    confirmed=(decision.get('level')=='明确领域' and len(choices)==1 and
               options[choices[0]['ref']][choices[0]['key']]=='明确领域')
    if decision.get('level')=='明确领域' and not confirmed:
        reason='已有量测支持排查该方向，尚不能单独确认耗时归属'
    result.update(owner_level='明确领域' if confirmed else '候选领域',
                  owner_domain=' / '.join(dict.fromkeys(names[c['key']] for c in choices)),
                  owner_refs=list(dict.fromkeys(c['ref'] for c in choices)),owner_basis=reason)
    return result
