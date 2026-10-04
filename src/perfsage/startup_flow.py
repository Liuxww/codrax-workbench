"""Android startup flow and measured costs from disjoint Trace evidence.

Sources: Android startup documentation and AOSP ActivityThread. Lifecycle
markers locate stages; leaf execution and scheduler overlaps explain costs.
Parallel render costs are retained separately from main-thread contributions.
"""
from collections import defaultdict
import re
from .startup_milestones import response_observed,response_anchor

SOURCES = [
    'https://developer.android.com/topic/performance/issues/launch-time',
    'https://developer.android.com/topic/performance/appstartup/analysis-optimization',
    'https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/core/java/android/app/ActivityThread.java',
]
HARMONY_SOURCES=[
    'https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/performance/improve-application-cold-start-speed.md',
    'https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/dfx/appfreeze-guidelines.md',
    'https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/performance/common-trace-using-instructions.md',
]


def lifecycle_label(name,platform='aosp'):
    if platform!='harmony':
        markers=[('bindApplication','Application 初始化'),('installProvider','ContentProvider 初始化'),
                 ('activityStart','Activity 创建与窗口建立'),('activityResume','Activity 恢复'),
                 ('inflate','首页布局加载'),('performTraversals','首页测量布局与绘制'),
                 ('Choreographer#doFrame','首页绘帧')]
        return next((label for marker,label in markers if marker in name),None)
    markers=[('HandleLaunchApplication','应用运行环境与初始化'),
             ('JsAbilityStage::LoadModule','应用模块加载'),
             ('JsAbilityStage::OnCreate','AbilityStage 初始化'),
             ('JsUIAbility::Init','UIAbility 初始化'),
             ('JsUIAbility::OnStart','UIAbility 创建'),
             ('JsUIAbility::OnSceneCreated','窗口创建'),
             ('JsUIAbility::OnForeground','进入前台'),
             ('PageRouterManager::RunPage','页面路由与加载'),
             ('PageRouterManager::LoadPage','页面加载'),
             ('JsiDeclarativeEngine::LoadPageSource','ABC 字节码加载'),
             ('JsiDeclarativeEngine::LoadJsWithModule','页面代码执行')]
    markers += [('JSPandaFileExecutor::ExecuteFromAbcFile','ABC 文件执行'),
                ('FlushLayoutTask','首页测量布局'),('FlushBuild','首页组件构建'),
                ('MarshRSTransactionData','首页绘制与提交')]
    return next((label for marker,label in markers if marker in name),None)


def _title(name, path, state):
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


def analyze_flow(row):
    """Return sequential stages and bounded, non-overlapping main-thread costs."""
    first=row.get('first_frame_us')
    endpoint=first or row['evidence_end_us']
    stages=[]
    def stage(label,a,b,group='首帧'):
        if b>a:stages.append(dict(stage=label,group=group,start_us=a,end_us=b,
            duration_ms=(b-a)/1000,causes=[],render_work=[]))
    observed=response_observed(row)
    anchor=response_anchor(row)
    stage('输入与启动请求',row['start_us'],anchor,'响应' if observed else '启动过程')
    platform=row.get('platform','aosp')
    lifecycle=[s for s in row['slices'] if s['thread_id']==row['thread_id'] and
               lifecycle_label(s['name'],platform) and
               not s.get('incomplete') and s['start_us']<endpoint and s['end_us']>anchor]
    boundaries=sorted({anchor,endpoint} |
        {max(anchor,min(endpoint,s[k])) for s in lifecycle
         for k in ('start_us','end_us')})
    for a,b in zip(boundaries,boundaries[1:]):
        active=[s for s in lifecycle if s['start_us']<=a and s['end_us']>=b]
        item=min(active,key=lambda s:s['end_us']-s['start_us']) if active else None
        label=(lifecycle_label(item['name'],platform) if item else
               '启动事务分发' if any(s['start_us']>=b for s in lifecycle) else
               '首帧绘制与提交' if first else '首帧准备')
        group='首帧' if observed else '启动过程'
        if stages and stages[-1]['stage']==label and stages[-1]['end_us']==a and stages[-1]['group']==group:
            stages[-1]['end_us']=b;stages[-1]['duration_ms']=(b-stages[-1]['start_us'])/1000
        else:stage(label,a,b,group)
    if first and row['evidence_end_us']>first:
        complete=(row.get('complete_us') is not None and
                  (row.get('milestone_evidence') or {}).get('complete')!='startup_observation_end')
        stage('内容加载' if complete else '首帧后工作',first,row['complete_us'] if complete else row['evidence_end_us'],
              '完成' if complete else '首帧后观察')
    tracks={track['thread_id']:track for track in row['execution_tracks']}
    for part in stages:
        a,b=part['start_us'],part['end_us']
        groups=defaultdict(lambda:dict(duration_ms=0.,intervals_us=[],state='',path=[],
                                       thread_name='',function_name=''))
        covered=0.
        for span in row['time_budget']:
            lo,hi=max(a,span['start_us']),min(b,span['end_us'])
            if hi<=lo:continue
            covered+=(hi-lo)/1000
            name=span['function_name']
            if not name or span['state']=='Unknown':continue
            key=(span['thread_name'],tuple(span['path']),span['state'])
            value=groups[key];value['duration_ms']+=(hi-lo)/1000
            value['intervals_us'].append([lo,hi])
            value.update(state=span['state'],path=span['path'],thread_name=span['thread_name'],
                         function_name=name)
        costs=[]
        for value in groups.values():
            if value['duration_ms']<1:continue
            value['title']=_title(value['function_name'],value['path'],value['state'])
            ids={s['id'] for s in row['slices'] if
                 (s['thread_id']==row['thread_id'] if value['thread_name']=='主线程' else s['thread_name']==value['thread_name']) and
                 s['name']==value['function_name'] and
                 list(s.get('path') or [])==value['path'] and s['start_us']<b and s['end_us']>a}
            value['count']=len(ids)
            costs.append(value)
        part['causes']=sorted(costs,key=lambda c:-c['duration_ms'])[:5]
        part['known_cost_ms']=sum(v['duration_ms'] for v in groups.values())
        # RenderThread runs concurrently. Its leaf costs never add to the
        # disjoint main-thread contribution or imply a serial speedup.
        render=defaultdict(lambda:dict(duration_ms=0.,ids=set()))
        for track in tracks.values():
            if track['thread_role']!='render':continue
            for segment in track['segments']:
                lo,hi=max(a,segment['start_us']),min(b,segment['end_us'])
                if hi<=lo or not segment['observed']:continue
                value=render[(track['thread_name'],segment['name'])]
                value['duration_ms']+=(hi-lo)/1000;value['ids'].update(segment['slice_ids'])
        part['render_work']=[dict(thread_name=tid,function_name=name,
            duration_ms=v['duration_ms'],count=len(v['ids']))
            for (tid,name),v in sorted(render.items(),key=lambda x:-x[1]['duration_ms'])[:3]
            if v['duration_ms']>=1]
    return dict(stages=stages,sources=HARMONY_SOURCES if platform=='harmony' else SOURCES,
                completion_observed=bool(row.get('complete_us') is not None and
                    (row.get('milestone_evidence') or {}).get('complete')!='startup_observation_end'))
