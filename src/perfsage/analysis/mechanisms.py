"""Evidence-gated platform mechanisms supplementary to deterministic frame causes.

The primary scheduler/wakeup cause is never replaced here. A trace phase on
its own is not a cause: each rule needs an explicit work marker, or a trigger
followed by expensive work on the selected frame's critical thread.
"""
import re
from collections import defaultdict

from .rules import normalize_thread_name
from .impact import mechanism_impact_threshold
from ..trace_markers import is_non_stack_marker


ANDROID_GUIDE='https://developer.android.com/topic/performance/measuring-performance'
ANDROID_TRACE='https://source.android.com/docs/core/tests/debug/systrace'
ANDROID_RENDER='https://developer.android.com/topic/performance/vitals/render'
HARMONY_TRACE=('https://github.com/openharmony/docs/blob/master/zh-cn/'
               'application-dev/performance/common-trace-using-instructions.md')
HARMONY_DIRTY=('https://gitee.com/openharmony/arkui_ace_engine/blob/'
               'd894d724f800e970f54073c13b20d0bd299854ee/'
               'frameworks/core/pipeline_ng/pipeline_context.cpp')
HARMONY_HITRACE=('https://github.com/openharmony/docs/blob/master/en/'
                 'application-dev/dfx/hitrace.md')
HARMONY_IPC='https://github.com/openharmony/communication_ipc/blob/master/README.md'
SHADER_GUIDE='https://developer.android.com/games/engines/unity/unity-reduce-memory'

_SHADER=re.compile(r'(?:^|[.#: ])(?:glCompileShader|compileShader|shader_compile|Shader\.CreateGPUProgram|'
                   r'CompileShader|compileProgram|createGraphicsPipeline|vkCreateGraphicsPipelines|'
                   r'compilePipeline)(?:\b|[ (])',re.I)
_GC_WAIT=re.compile(r'(?:WaitForGcToComplete|SuspendAll|GC pause|StopTheWorld|WaitForGC)',re.I)
_JIT=re.compile(r'(?:^|[.#: ])(?:JitCompile|CompileMethod|JIT compilation|JitCompiler)(?:\b|[ (])',re.I)
_IMAGE_DECODE=re.compile(r'(?:BitmapFactory[.#]decode(?:FileDescriptor|File|Resource|Stream|ByteArray)?|'
                         r'ImageDecoder[#.]decode(?:Bitmap|Drawable)|decodeFileDescriptor|decodeBitmap|'
                         r'SkCodec::getPixels|SkAndroidCodec::getAndroidPixels|'
                         r'ImageSource.*Decode|decodeImage)(?:\b|[ (])',re.I)
_IMAGE_ENCODE=re.compile(r'(?:Bitmap[.#]compress|Sk(?:Png|Jpeg|Webp|Avif)Encoder::Encode|'
                         r'encodeBitmap|encodeImage)(?:\b|[ (])',re.I)
_IMAGE_FILE=re.compile(r'(?<![\w])([^\s;={},<>"\']+\.(?:png|jpe?g|webp|gif|bmp|heic|heif|avif))(?![\w])',re.I)
_TEXTURE_UPLOAD=re.compile(r'(?:glTexImage2D|glTexSubImage2D|uploadTexture|UploadBitmap)',re.I)
_RECLAIM=re.compile(r'(?:direct[ _-]?reclaim|try_to_free_pages|do_try_to_free_pages|'
                    r'handle_mm_fault|major_page_fault)(?:\b|[ (])',re.I)
_ANDROID_BINDER=re.compile(r'^(?:BinderProxy[.#]transact|IPCThreadState::transact|'
                           r'binder_transaction)(?:\b|[ (])',re.I)
_ANDROID_COMPOSE=re.compile(r'^(?:Compose[: ]recompose|recompose|Recomposer\.runRecompose)',re.I)
_ANDROID_CLASS_LOAD=re.compile(r'^(?:ClassLinker::FindClass|ClassLoader\.loadClass|'
                              r'dex2oat)(?:\b|[ (])',re.I)
_ANDROID_TRAVERSAL=re.compile(r'^(?:performTraversals|performMeasure|performLayout|'
                              r'ViewRootImpl[.#]performTraversals)(?:\b|[ (])',re.I)
_ANDROID_DIRTY=re.compile(r'^(?:requestLayout|invalidate|scheduleTraversals)(?:\b|[ (])',re.I)
_ANDROID_RV_BIND=re.compile(r'^(?:RV OnBindView|RecyclerView[.#]onBindViewHolder)(?:\b|[ (])',re.I)
_ANDROID_RV_CREATE=re.compile(r'^(?:RV CreateView|RecyclerView[.#]onCreateViewHolder|'
                              r'LayoutInflater[.#]inflate)(?:\b|[ (])',re.I)
_BUFFER=re.compile(r'^(?:dequeueBuffer|queueBuffer|eglSwapBuffers)(?:\b|[ (])',re.I)
_OH_DIRTY_FLUSH=re.compile(r'^FlushDirtyNodeUpdate(?:\b|[ (])',re.I)
_OH_DIRTY_WORK=re.compile(r'^(?:CustomNodeUpdate|AddDirty(?:Layout|Render|Custom|Property)Node)(?:\b|[ (:\[])',re.I)
_OH_LAYOUT=re.compile(r'^FlushLayoutTask(?:\b|[ (])',re.I)
_OH_TEXT=re.compile(r'^TextLayoutAlgorithm::MeasureContent(?:\b|\[)',re.I)
_OH_LAZY=re.compile(r'^(?:Builder:BuildLazyItem|'
                    r'ListLayoutAlgorithm::MeasureListItem)(?:\b|[ (:\[])',re.I)
_OH_CUSTOM_BUILD=re.compile(r'^CustomNode:BuildItem(?:\b|[ (:\[])',re.I)
_OH_PAGE_LOAD=re.compile(r'^(?:PageRouterManager::LoadPage|'
                         r'JsiDeclarativeEngine::LoadPageSource)(?:\b|[ (])',re.I)
_OH_MARSHAL=re.compile(r'^(?:MarshRSTransferData|SendCommands)(?:\b|[ (])',re.I)
_OH_ANIMATE=re.compile(r'^(?:Animate|FlushAnimation)(?:\b|[ (])',re.I)
_OH_RUNNING_ANIMATION=re.compile(r'^RunningCustomAnimation\s+num:\[([1-9]\d*)\]',re.I)
_OH_ACQUIRE=re.compile(r'^(?:AcquireBuffer|WaitFence|WaitForFence)(?:\b|[ (])',re.I)
_OH_FFRT_WAIT=re.compile(r'^(?:ffrt(?:::|_)(?:wait|task_wait)|FFRT[: ](?:Wait|TaskWait))\b',re.I)
_OH_IPC_WAIT=re.compile(r'^(?:IPCObjectProxy::SendRequest|BinderInvoker::SendRequest|'
                        r'DBinderBaseInvoker::SendOrWaitForCompletion)(?:\b|[ (])',re.I)
_OH_PROXY_METHOD=re.compile(r'\b([A-Za-z][A-Za-z0-9_]*Proxy::[A-Za-z][A-Za-z0-9_]*)\b')
_ANDROID_LOCK_WAIT=re.compile(r'^(?:monitor contention|Lock contention|'
                              r'art::Monitor::Enter)(?:\b|[ (])',re.I)
_BLOCKER_LABEL={
    'shader_compile':'Shader 编译', 'gc_pause':'GC 停顿',
    'jit_compile':'JIT 编译', 'image_decode':'图片解码',
    'image_encode':'图片编码',
    'texture_upload':'纹理上传', 'memory_reclaim':'内存回收/缺页',
    'android_repeated_traversal':'重复布局遍历',
    'binder_wait':'同步 Binder 等待', 'compose_recomposition':'Compose 重组',
    'class_loading':'类加载', 'bufferqueue_wait':'BufferQueue 等待',
    'harmony_dirty_layout':'脏节点刷新及布局',
    'harmony_text_measure':'文本测量', 'harmony_lazy_build':'列表项构建/测量',
    'harmony_custom_build':'自定义组件构建',
    'harmony_rs_marshal':'渲染指令打包/发送',
    'harmony_animation':'动画计算', 'harmony_buffer_wait':'Buffer/Fence 等待',
    'harmony_ffrt_wait':'FFRT 任务等待', 'harmony_ipc_wait':'IPC 请求等待',
    'android_monitor_wait':'Java Monitor 锁等待',
    'android_rv_bind':'RecyclerView 列表项绑定',
    'android_rv_create':'视图创建/布局膨胀',
    'harmony_page_load':'页面路由/代码加载',
}


def _platform(finding):
    scope=finding.get('scope') or {}
    value=str(scope.get('platform') or '').lower()
    if value in ('aosp','android'):return 'android'
    if value in ('harmony','openharmony'):return 'openharmony'
    if scope.get('app_vsync_timestamp_ns') is not None:return 'openharmony'
    if scope.get('do_frame_vsync_id') is not None or scope.get('do_frame_start_ns') is not None:
        return 'android'
    if scope.get('frame_number') is not None and scope.get('app_vsync_timestamp_ns') is None:
        return 'android'
    return None


def _slices(finding):
    start=int(finding.get('start_ns') or 0);end=int(finding.get('end_ns') or 0)
    if end<=start:return []
    tid=finding.get('thread_id');rows=[]
    for function in (finding.get('result') or {}).get('functions') or []:
        if is_non_stack_marker(function):continue
        if function.get('complete') is False or function.get('marker_complete') is False:continue
        if (tid is not None and function.get('thread_id') is not None and
                str(tid)!=str(function['thread_id'])):continue
        name=str(function.get('name') or '').strip()
        if name.startswith('H:'):name=name[2:]
        left=max(start,int(function.get('start_ns') or 0))
        right=min(end,int(function.get('end_ns') or 0))
        if name and right>left:
            states=function.get('states_ns') or {}
            rows.append(dict(name=name,start=left,end=right,thread_id=tid,
                waiting_ns=sum(int(states.get(key) or 0) for key in ('sleep','io','d'))))
    return rows


def _associated_render_slices(finding):
    """Only RenderThread work linked by the selected doFrame VSync identity."""
    start=int(finding.get('start_ns') or 0);end=int(finding.get('end_ns') or 0)
    rows=[]
    for function in (finding.get('result') or {}).get('associated_render_functions') or []:
        if is_non_stack_marker(function):continue
        if (function.get('association')!='vsync_linked_render_thread' or
                function.get('complete') is False or function.get('marker_complete') is False):
            continue
        name=str(function.get('name') or '').strip()
        if name.startswith('H:'):name=name[2:]
        left=max(start,int(function.get('start_ns') or 0))
        right=min(end,int(function.get('end_ns') or 0))
        if name and right>left:
            states=function.get('states_ns') or {}
            rows.append(dict(name=name,start=left,end=right,
                thread_id=function.get('thread_id'),
                waiting_ns=sum(int(states.get(key) or 0) for key in ('sleep','io','d'))))
    return rows


def _matches(rows,pattern):return [row for row in rows if pattern.search(row['name'])]


def _image_codec_candidate(rows,pattern,identity,label):
    decodes=_matches(rows,pattern)
    if not decodes:return None
    named=[]
    for decode in decodes:
        for row in rows:
            if row.get('thread_id')!=decode.get('thread_id') or not (
                    row['start']<decode['end'] and row['end']>decode['start']):continue
            match=_IMAGE_FILE.search(row['name'])
            if match:named.append((decode,match.group(1).split('/')[-1].split('\\')[-1]))
    names=list(dict.fromkeys(name for _,name in named))
    title=label
    candidate=_candidate(identity,title,decodes,3_000_000,ANDROID_GUIDE,
                         'resource_codec',details=('已识别图片 %d 个：%s' % (
                             len(names),'、'.join(names[:5])) if names else ''))
    if candidate and named:
        candidate['trace_markers']=[dict(thread_id=row.get('thread_id'),name=row['name'],
            start_ns=row['start'],end_ns=row['end']) for row in decodes[:8]]
    return candidate


def _duration(rows):
    """Union on one thread; overlapping parent/child slices cannot be added."""
    intervals=sorted((row['start'],row['end']) for row in rows)
    if not intervals:return 0
    left,right=intervals[0];total=0
    for a,b in intervals[1:]:
        if a<=right:right=max(right,b)
        else:total+=right-left;left,right=a,b
    return total+right-left


def interval_image_work_hypotheses(finding,policy=None):
    """Recognize explicit codec wall-time across an operation interval."""
    result=finding.get('result') or {}
    functions=[dict(row,complete=True) for row in result.get('functions') or []
               if row.get('marker_complete',True) and not row.get('async_marker')]
    rows=_slices(dict(finding,result=dict(result,functions=functions)))
    output=[]
    for pattern,identity,label in [(_IMAGE_DECODE,'image_decode','图片解码'),
                                   (_IMAGE_ENCODE,'image_encode','图片编码')]:
        candidate=_image_codec_candidate(rows,pattern,identity,label)
        if candidate and candidate['impact_ns']>=mechanism_impact_threshold(finding['start_ns'],finding['end_ns'],policy):
            output.append(dict(root_cause=candidate['title'],
                root_cause_id=identity,source='trace_interval_work',
                evidence='%s：区间内调用耗时 %.2f ms，%d 次；%s' % (
                    candidate['marker'],candidate['measured_ns']/1e6,candidate['calls'],candidate['details']),
                impact_duration_ms=candidate['impact_ns']/1e6,
                start_ns=finding['start_ns'],end_ns=finding['end_ns'],
                thread_id=finding['thread_id'],trace_markers=candidate['trace_markers']))
    return output


def mechanism_label(identity):
    """Stable presentation label for an already identified mechanism."""
    return _BLOCKER_LABEL.get(identity)


def identified_mechanism(identity,function_name=''):
    """Canonicalize existing IDs or an evidenced function, never prose titles."""
    aliases={'shader_compilation':'shader_compile','blocker_shader_compile':'shader_compile'}
    if identity=='function_load' and _SHADER.search(str(function_name or '')):
        return 'shader_compile'
    return aliases.get(identity,identity)


def _candidate(identity,title,rows,minimum_ns,source,family=None,details='',mark_rows=None):
    duration=_duration(rows)
    if duration<minimum_ns:return None
    return dict(id=identity,title=title,family=family or identity,impact_ns=duration,
        measured_ns=duration,calls=len(rows),marker=rows[0]['name'],source_url=source,details=details,
        trace_markers=[dict(thread_id=row.get('thread_id'),name=row['name'],
            start_ns=row['start'],end_ns=row['end']) for row in (mark_rows or rows)[:16]])


def _wait_candidate(identity,title,rows,minimum_ns,source,family):
    """Charge measured scheduler wait, not the enclosing API slice wall time."""
    rows=[row for row in rows if row['waiting_ns']>=minimum_ns]
    if not rows:return None
    item=_candidate(identity,title,rows,minimum_ns,source,family)
    if item:
        item['impact_ns']=min(item['measured_ns'],sum(row['waiting_ns'] for row in rows))
        item['measured_ns']=item['impact_ns']
        item['details']='调用区间内调度等待'
    return item


def _mechanism_candidates(finding, *, include_blocker=True, allow_common=False):
    platform=_platform(finding)
    if not platform and not allow_common:return []
    rows=_slices(finding)
    render_rows=_associated_render_slices(finding)
    if not rows and not render_rows and not include_blocker:return []
    frame_ns=max(1,int(finding.get('end_ns') or 0)-int(finding.get('start_ns') or 0))
    candidates=[]
    def add(item):
        if item:candidates.append(item)

    # Explicit work markers, not a generic Draw/RenderFrame parent slice.
    render_path=rows+render_rows
    add(_candidate('shader_compile','Shader 编译拖长绘帧',_matches(render_path,_SHADER),
        2_000_000,SHADER_GUIDE,'gpu_compile'))
    add(_candidate('gc_pause','GC 停顿阻塞绘帧',_matches(rows,_GC_WAIT),
        2_000_000,ANDROID_GUIDE,'runtime_gc'))
    add(_candidate('jit_compile','JIT 编译占用关键帧',_matches(rows,_JIT),
        3_000_000,ANDROID_GUIDE,'runtime_compile'))
    add(_image_codec_candidate(rows,_IMAGE_DECODE,'image_decode','图片解码'))
    add(_image_codec_candidate(rows,_IMAGE_ENCODE,'image_encode','图片编码'))
    add(_candidate('texture_upload','纹理上传占用关键帧',_matches(render_path,_TEXTURE_UPLOAD),
        3_000_000,ANDROID_TRACE,'gpu_upload'))
    add(_candidate('memory_reclaim','内存回收/缺页阻塞关键帧',_matches(rows,_RECLAIM),
        3_000_000,ANDROID_GUIDE,'memory_pressure'))

    # The trace engine has already intersected each IRQ with CPU residency of
    # this exact thread. Nearby IRQs on other CPUs are never attributed here.
    interrupts=(finding.get('result') or {}).get('resource_context',{}).get('interrupt_intervals') or []
    by_vector=defaultdict(list)
    for event in interrupts:
        overlap=int(event.get('target_running_overlap_ns') or 0)
        left=max(int(finding.get('start_ns') or 0),int(event.get('start_ns') or 0))
        right=min(int(finding.get('end_ns') or 0),int(event.get('end_ns') or 0))
        if overlap>0 and right>left:
            vector=str(event.get('vector') or event.get('family') or 'unknown')
            by_vector[vector].append(dict(name='IRQ %s' % vector,start=left,end=right,
                thread_id=finding.get('thread_id'),waiting_ns=0,overlap_ns=overlap))
    for vector,events in by_vector.items():
        total=sum(event['overlap_ns'] for event in events)
        if total<3_000_000:continue
        candidate=_candidate('kernel_irq_'+vector,'IRQ %s 占用关键线程所在 CPU' % vector,
            events,3_000_000,ANDROID_TRACE,'kernel_irq')
        if candidate:
            candidate['impact_ns']=min(candidate['measured_ns'],total)
            candidate['measured_ns']=candidate['impact_ns']
            add(candidate)

    if platform=='android':
        traversals=_matches(rows,_ANDROID_TRAVERSAL)
        triggers=_matches(rows,_ANDROID_DIRTY)
        if (triggers or len(traversals)>1) and _duration(traversals)>=max(5_000_000,frame_ns//6):
            title=('布局请求触发重复遍历' if len(traversals)>1 else
                   '布局请求引发长时间遍历')
            add(_candidate('android_repeated_traversal',title,traversals,
                5_000_000,ANDROID_GUIDE,'ui_layout',
                '%d 次布局触发打点' % len(triggers),mark_rows=triggers+traversals))
        add(_wait_candidate('binder_wait','同步 Binder 调用阻塞绘帧',
            _matches(rows,_ANDROID_BINDER),2_000_000,ANDROID_GUIDE,'binder_wait'))
        add(_wait_candidate('android_monitor_wait','Java Monitor 锁等待阻塞绘帧',
            _matches(rows,_ANDROID_LOCK_WAIT),2_000_000,ANDROID_GUIDE,'lock_wait'))
        add(_candidate('compose_recomposition','Compose 重组占用关键帧',
            _matches(rows,_ANDROID_COMPOSE),5_000_000,ANDROID_GUIDE,'ui_layout'))
        add(_candidate('class_loading','类加载占用关键帧',
            _matches(rows,_ANDROID_CLASS_LOAD),5_000_000,ANDROID_GUIDE,'class_loading'))
        add(_candidate('android_rv_bind','RecyclerView 列表项绑定占用关键帧',
            _matches(rows,_ANDROID_RV_BIND),5_000_000,ANDROID_RENDER,'list_binding'))
        add(_candidate('android_rv_create','视图创建/布局膨胀占用关键帧',
            _matches(rows,_ANDROID_RV_CREATE),5_000_000,ANDROID_RENDER,'list_creation'))
        add(_wait_candidate('bufferqueue_wait','BufferQueue 等待阻塞提交',
            _matches(render_path,_BUFFER),2_000_000,ANDROID_TRACE,'buffer_wait'))
    elif platform=='openharmony':
        dirty_flush=_matches(rows,_OH_DIRTY_FLUSH)
        dirty_work=_matches(rows,_OH_DIRTY_WORK)
        layouts=_matches(rows,_OH_LAYOUT)
        custom_build=_matches(rows,_OH_CUSTOM_BUILD)
        # ArkUI source calls FlushDirtyNodeUpdate before task flushing. Require
        # this same-frame order as well as substantial layout work.
        ordered=bool(dirty_flush and dirty_work) and any(
            mark['start']<=layout['start'] for mark in dirty_work for layout in layouts)
        if ordered and _duration(layouts)>=max(8_000_000,frame_ns//6):
            detail='%d 次实际组件更新/标脏' % len(dirty_work)
            names=list(dict.fromkeys(match.group(1) for row in dirty_work
                   for match in [re.search(r'\bname:([^,\s\]]+)',row['name'])] if match))
            node=(names[0] if len(names)==1 else
                  '%s 等 %d 个节点' % (names[0],len(names)) if names else None)
            if custom_build:
                detail+='；自定义组件构建 %d 次、%.2f ms（包含于布局）' % (
                    len(custom_build),_duration(custom_build)/1e6)
            add(_candidate('harmony_dirty_layout',
                '%s 脏节点刷新触发长时间布局' % node if node else '脏节点刷新触发长时间布局',layouts,
                8_000_000,HARMONY_DIRTY,'ui_layout',detail,
                mark_rows=dirty_flush+dirty_work+layouts))
        text=_matches(rows,_OH_TEXT)
        if len(text)>=2:
            add(_candidate('harmony_text_measure','文本测量占用布局',text,
                5_000_000,HARMONY_TRACE,'ui_layout'))
        lazy=_matches(rows,_OH_LAZY)
        if len(lazy)>=2:
            add(_candidate('harmony_lazy_build','列表项构建/测量占用绘帧',lazy,
                5_000_000,HARMONY_TRACE,'ui_layout'))
        if len(custom_build)>=2:
            add(_candidate('harmony_custom_build','自定义组件构建占用关键帧',custom_build,
                5_000_000,HARMONY_TRACE,'ui_layout'))
        add(_candidate('harmony_page_load','页面路由/代码加载占用关键帧',
            _matches(rows,_OH_PAGE_LOAD),5_000_000,HARMONY_TRACE,'page_loading'))
        add(_candidate('harmony_rs_marshal','渲染指令打包/发送拖长绘帧',
            _matches(rows,_OH_MARSHAL),5_000_000,HARMONY_TRACE,'rs_marshal'))
        if _matches(rows,_OH_RUNNING_ANIMATION):
            add(_candidate('harmony_animation','动画计算占用关键帧',
                _matches(rows,_OH_ANIMATE),5_000_000,HARMONY_TRACE,'animation'))
        # A broad RS phase is not a root cause. Only a measured fence/buffer
        # wait on the selected RS frame is specific enough to supplement one.
        if any('RSMainThread::' in row['name'] for row in rows):
            add(_wait_candidate('harmony_buffer_wait','Buffer/Fence 等待阻塞合成',
                _matches(rows,_OH_ACQUIRE),2_000_000,HARMONY_TRACE,'buffer_wait'))
        add(_wait_candidate('harmony_ffrt_wait','FFRT 任务等待阻塞关键帧',
            _matches(rows,_OH_FFRT_WAIT),2_000_000,HARMONY_HITRACE,'ffrt_wait'))
        ipc_rows=_matches(rows,_OH_IPC_WAIT)
        # A domain-specific Proxy method is not by itself proof of IPC. Use
        # the typed binder send/receive pair from this exact caller TID and
        # require a scheduler wait inside the enclosing method slice.
        pairs=(finding.get('result') or {}).get('binder_context',{}).get('pairs') or []
        proxy_rows=[row for row in rows if _OH_PROXY_METHOD.search(row['name']) and
            row['waiting_ns']>=2_000_000 and any(
                str(pair.get('sender_tid'))==str(row['thread_id']) and
                row['start']<=int(pair.get('start_ns') or -1)<row['end']
                for pair in pairs)]
        ipc_rows+=proxy_rows
        proxy_name=(_OH_PROXY_METHOD.search(proxy_rows[0]['name']).group(1)
                    if proxy_rows and not _matches(ipc_rows,_OH_IPC_WAIT) else None)
        add(_wait_candidate('harmony_ipc_wait',
            '%s IPC 请求等待阻塞关键帧' % proxy_name if proxy_name else 'IPC 请求等待阻塞关键帧',
            ipc_rows,2_000_000,HARMONY_IPC,'ipc_wait'))
    if include_blocker:
        result=finding.get('result') or {}
        blockers=result.get('causal_dependency_functions')
        if blockers is None:
            top=(result.get('sleep_investigation') or {}).get('top_blocker') or {}
            blockers=[dict(top,functions=(top.get('result') or {}).get('functions') or [])] if top else []
        for blocker in blockers:
            contribution=int(blocker.get('contribution_ns') or 0)
            blocker_functions=blocker.get('functions') or []
            if contribution<2_000_000 or not blocker_functions:continue
            blocker_finding=dict(scope=finding.get('scope') or {},
                thread_id=blocker.get('thread_id'),start_ns=finding.get('start_ns'),
                end_ns=finding.get('end_ns'),result={'functions':blocker_functions})
            name=normalize_thread_name(blocker.get('thread_name')) or '阻塞线程'
            for row in _mechanism_candidates(blocker_finding,include_blocker=False):
                # The blocker functions have already been clipped to their
                # exclusive wakeup-chain responsibility intervals. Never
                # charge a parent thread for a descendant's sleep time.
                item=dict(row)
                item['impact_ns']=min(item['impact_ns'],contribution)
                item['title']='%s 线程的%s延迟主线程唤醒' % (
                    name,_BLOCKER_LABEL.get(row['id'],row['title']))
                item['details']=('%s；唤醒链阻塞贡献 %.2f ms' % (
                    row['details']+'；' if row['details'] else '',contribution/1e6)).lstrip('；')
                item['family']='blocker_'+row['family']
                item['id']='blocker_'+row['id']
                candidates.append(item)
    return candidates


def build_frame_mechanism_context(findings, candidate_cache=None):
    """Count recurrence among analyzed target jank frames, never all frames."""
    from .statistical_projection import count_groups
    def records():
        for finding in findings:
            if finding.get('side')!='target' or finding.get('metric_kind')!='jank':continue
            scope=finding.get('scope') or {}
            key=(_platform(finding),scope.get('application'),scope.get('test_case'))
            yield (0,key)
            candidates=_mechanism_candidates(finding)
            if candidate_cache is not None:
                candidate_cache[finding['observation_id']]=candidates
            for row in candidates:
                if row['id']=='harmony_dirty_layout':yield (1,key,row['title'])
    context={}
    for group,count in count_groups(records()):
        kind,key=group[:2]
        if kind==0:context[key]=dict(total=count,dirty_layout={})
        else:context[key]['dirty_layout'][group[2]]=count
    return context


def frame_mechanism_hypotheses(finding, *, baseline=None, context=None, limit=2,
                               candidate_cache=None,policy=None):
    """Select at most two distinct mechanism causes for the existing frame slots."""
    if limit<=0:return []
    cached=(candidate_cache or {}).get(finding.get('observation_id'))
    candidates=cached if cached is not None else _mechanism_candidates(finding)
    if not candidates:return []
    baseline_by_id={row['id']:row for row in _mechanism_candidates(baseline)} if baseline else {}
    scope=finding.get('scope') or {}
    key=(_platform(finding),scope.get('application'),scope.get('test_case'))
    recurrence=(context or {}).get(key) or {}
    chosen=[];families=set()
    for row in sorted(candidates,key=lambda item:(-item['impact_ns'],item['id'])):
        if row['impact_ns']<mechanism_impact_threshold(finding['start_ns'],finding['end_ns'],policy):continue
        if row['family'] in families:continue
        families.add(row['family'])
        duration_ms=round(row['impact_ns']/1e6,2)
        measured_ms=round(row.get('measured_ns',row['impact_ns'])/1e6,2)
        evidence='%s %s ms，%d 次' % (row['marker'],measured_ms,row['calls'])
        if row['details']:evidence+='；'+row['details']
        if row['id']=='harmony_dirty_layout' and recurrence.get('total',0)>=2:
            evidence+='；已分析丢帧中 %d/%d 帧命中相同机制' % (
                (recurrence.get('dirty_layout') or {}).get(row['title'],0),recurrence['total'])
        base=baseline_by_id.get(row['id'])
        if base:evidence+='；基线 %.2f ms' % (base['impact_ns']/1e6)
        chosen.append(dict(root_cause=row['title'],root_cause_id=row['id'],
            rank=len(chosen)+2,evidence=evidence,source_url=row['source_url'],
            impact_duration_ms=duration_ms,source='trace_mechanism',
            trace_markers=row.get('trace_markers') or []))
        if len(chosen)>=limit:break
    from .lock_owners import classify_java_lock_cause
    return [classify_java_lock_cause(cause) for cause in chosen]


def startup_cost_title(name, path, state):
    context=' '.join(path)
    if re.search(r'monitor contention|lock contention', name, re.I):
        owner=re.search(r'owner (.*?) (?:\(|at )',name,re.I)
        operation=('Dex 加载' if re.search(r'DexFile|ClassLoader|OpenDex',context,re.I)
                   else 'Java ')
        return operation+'锁竞争'+('（'+owner[1].strip()+'）' if owner else '')
    if state=='Runnable':return name+'等待 CPU'
    if state in ('Sleep','Uninterruptible','IO'):
        if re.search(r'transact\[|binder',name,re.I):return name+'同步通信等待'
        if re.search(r'postAndWait|syncAndDrawFrame',name,re.I):return name+'等待渲染线程'
        if state=='IO':return name+'IO 等待'
        return name+'等待'
    mechanisms=[(r'OpenDex|DexFile|ClassLoader|VerifyClass','Dex/类加载'),
                (r'LoadPageSource|LoadAbc|LoadModule','ABC/模块加载'),
                (r'LoadJsWithModule|ExecuteJS','页面代码执行'),
                (r'FlushLayoutTask|LayoutAlgorithm|Measure','布局与测量'),
                (r'ContentProvider|installProvider','ContentProvider 初始化'),
                (r'dlopen|loadLibrary','动态库加载'),
                (r'inflat|\.xml(?:$|\))','布局加载'),
                (r'LoadApkAssets|AssetManager','资源加载'),
                (r'compile.*shader|shader.*compil|initShader','Shader 初始化/编译'),
                (r'doDecode|decodeBitmap|BitmapFactory','图片解码'),
                (r'Texture upload','纹理上传'),
                (r'Concurrent.*GC|garbage collect|SuspendAll','GC/运行时暂停')]
    mechanism=next((label for pattern,label in mechanisms
                    if re.search(pattern,name,re.I)),None)
    return name+(' · '+mechanism if mechanism else '执行')


