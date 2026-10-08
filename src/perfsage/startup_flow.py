"""Android startup flow and measured costs from disjoint Trace evidence.

Sources: Android startup documentation and AOSP ActivityThread. Lifecycle
markers locate stages; leaf execution and scheduler overlaps explain costs.
Parallel render costs are retained separately from main-thread contributions.
"""
from collections import defaultdict
import re
from .startup_milestones import response_observed,response_anchor
from .analysis.mechanisms import startup_cost_title as _title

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


def lifecycle_markers(platform='aosp'):
    if platform!='harmony':
        markers=[('bindApplication','Application 初始化'),('installProvider','ContentProvider 初始化'),
                 ('activityStart','Activity 创建与窗口建立'),('activityResume','Activity 恢复'),
                 ('inflate','首页布局加载'),('performTraversals','首页测量布局与绘制'),
                 ('Choreographer#doFrame','首页绘帧')]
        return markers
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
    return markers


def lifecycle_label(name,platform='aosp'):
    """Use observed API/Trace marker names, not invented startup phases."""
    return next((marker for marker,_ in lifecycle_markers(platform) if marker in name),None)


def flow_display_name(name,platform='aosp'):
    """Display older saved labels consistently without changing measured facts."""
    if name in {'启动事务分发','首帧准备','首帧绘制与提交'}:
        return '未识别'
    return next((marker for marker,label in lifecycle_markers(platform) if label==name),name)


def official_flow_stages(parts,platform='aosp'):
    """Group measured work by official startup flows, preserving all cost facts.

    A phase starts at its first observed marker. Later nested callbacks do not
    restart an earlier phase. Gaps within observed phase boundaries stay in that
    elapsed phase; uncovered leading time is not assigned a fictitious phase.
    """
    if platform=='harmony':
        labels=['Application & Ability 初始化','Ability / AbilityStage 生命周期','加载绘制首页']
        phases=[('HandleLaunchApplication','JsAbilityStage::LoadModule','JsUIAbility::Init','JSPandaFileExecutor::ExecuteFromAbcFile'),
                ('JsAbilityStage::OnCreate','JsUIAbility::OnStart','JsUIAbility::OnForeground','JsUIAbility::OnSceneCreated'),
                ('PageRouterManager::','JsiDeclarativeEngine::','FlushLayoutTask','FlushBuild','MarshRSTransactionData')]
    else:
        labels=['Application 初始化','Activity 创建与初始化','UI 初始化与首次绘制']
        phases=[('bindApplication','installProvider'),('activityStart','activityResume'),
                ('inflate','performTraversals','Choreographer#doFrame')]
    result=[];rank=-1
    for index,part in enumerate(parts):
        marker=flow_display_name(part['stage'],platform)
        found=next((i for i,keys in enumerate(phases) if any(k in marker for k in keys)),None)
        if part['group'] in {'响应','完成','首帧后观察'}:
            result.append(dict(part,work_segments=[part]));rank=-1;continue
        if found is not None:rank=max(rank,found)
        later_marker=any(any(k in flow_display_name(p['stage'],platform) for keys in phases for k in keys)
                         for p in parts[index+1:] if p['group']==part['group'])
        if rank<0 or (found is None and not later_marker):
            # Keep measured work available without pretending it is an official phase.
            label='阶段边界未确认'
        else:label=labels[rank]
        if result and result[-1]['stage']==label and result[-1]['group']==part['group'] and result[-1]['end_us']==part['start_us']:
            target=result[-1];target['end_us']=part['end_us']
            target['duration_ms']=(target['end_us']-target['start_us'])/1000
            combined=target['causes']+part['causes']
            target['causes']=list({c.get('cause_id',id(c)):c for c in combined}.values())
            target['render_work']=target['render_work']+part['render_work']
            target['work_segments']=target['work_segments']+[part]
        else:
            result.append(dict(part,stage=label,work_segments=[part]))
    return result


def flow_range_label(part,start_us):
    """Unknown flow extent stays measured and is not an official stage name."""
    if part['stage']=='阶段边界未确认':
        return '%.2fms～%.2fms'%((part['start_us']-start_us)/1000,(part['end_us']-start_us)/1000)
    return part['stage']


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
        label=lifecycle_label(item['name'],platform) if item else '未识别'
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
