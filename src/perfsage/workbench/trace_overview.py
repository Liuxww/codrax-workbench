"""Foreground, read-only projection of native evidence for personal Trace attachments."""
import asyncio
import json
import logging
from pathlib import Path
from decimal import Decimal
from contextlib import aclosing
from threading import Event
from time import monotonic

import anyio
from starlette.responses import StreamingResponse

from .. import native_unit
from ..vnext.source_preparation import native_raw_format
from .agent_trace_sources import trace_grants
from .contracts import WorkbenchError
from .frame_lock_answer import _milliseconds
from .inputs import _fingerprint

DETECTOR_LABELS={'frame_duration':'帧长','frame_interval':'帧间隔','jank_event_sync':'雷达',
                 'trace_marker':'Trace 标记','present_fence':'Present Fence'}
STATE_LABELS={'running':'线程执行','runnable':'可运行待调度','waiting':'睡眠或不可中断等待'}
STATE_SLICE_KEYS={'running':('running_ns',),'runnable':('runnable_ns',),'waiting':('sleep_ns','blocked_ns')}
PLATFORM_LABELS={'aosp':'Android 回调域','harmony':'鸿蒙','openharmony':'鸿蒙','guest':'卓易通客体',
                 'display':'显示线程','unknown':'平台未判明'}


def _read(store, authorize, dataset, side, configuration, mode, cancelled, *, anchor=None, inspect_wait=False):
    sources=trace_grants(store,authorize,[dataset['id']],cancelled=cancelled)
    if len(sources)!=1:
        raise WorkbenchError('source_unavailable',409,message='请为每侧选择一份已准备好的独立 Trace。')
    grant=next(iter(sources.values()))
    format=native_raw_format(grant)
    if not format or format=='unverified_trace':
        from ..vnext.importer import detect
        format=detect(grant['path'])
    name=grant['name']
    if format not in ('text_ftrace','openharmony_sys','openharmony_sys_export','trace_streamer_db','perfetto_sqlite_export'):
        return dict(name=name,side=side,unavailable='当前快查读取不了这份 Trace 的格式。')
    source=dict(source_id=grant['asset_id'],side=side,format=format,path=grant['path'])
    try:
        request=dict(schema='native-summary-frame-scan-request/1',source=source,configuration=configuration)
        if anchor:
            if format not in ('text_ftrace','openharmony_sys'):
                return dict(name=name,side=side,unavailable='该 Trace 格式尚不支持调用切片补查。')
            request.update(thread_id=anchor['thread_id'],start_ns=anchor['start_ns'],
                           end_ns=anchor['end_ns'],operation_context_only=True,operation_evidence=True)
            if inspect_wait:
                request['operation_wait_evidence']=True
        else:
            request.update(thread_id=0,start_ns=0,end_ns=2**63-1,workbench_trace_overview=mode)
            if mode=='auto' and configuration.get('jank_detection',{}).get('mode') in DETECTOR_LABELS:
                request['workbench_detector_evidence']=True
        evidence=native_unit.execute(request,cancelled=cancelled)
    except native_unit.NativeUnitUnavailable as error:
        raise WorkbenchError('native_trace_unavailable',503,message='个人 Trace 调查的原生查询组件不可用。') from error
    except native_unit.NativeUnitRejected as error:
        logging.getLogger(__name__).exception('personal_trace_native_query_failed source=%s mode=%s',grant['asset_id'],mode)
        reason=str(error)
        if 'trace byte budget exceeded' in reason:
            detail='文件大小超出本机配置的 Trace 解析预算。'
        elif 'trace event budget exceeded' in reason:
            detail='事件数量超出本机配置的 Trace 解析预算。'
        else:
            detail='原生查询没有读出可用的 Trace 证据。'
        return dict(name=name,side=side,unavailable=detail)
    if _fingerprint(Path(grant['path']).stat())!=grant['fingerprint']:
        raise WorkbenchError('source_changed',409,message='Trace 在调查期间已变化，请重新选择。')
    return dict(name=name,side=side,trace_format=format,**evidence)


def _describe(result, mode):
    name=f"{'基线' if result['side']=='baseline' else '目标'} `{result['name']}`"
    if result.get('unavailable'):return name+' · '+result['unavailable']
    if mode=='radar':
        radar=result.get('radar') or {}
        if not (radar.get('matched_markers',0) or radar.get('harmony_matched_markers',0)):
            return name+' · 当前 Trace 未发现雷达标记，无法判定雷达丢帧数。'
        incomplete=any(radar.get(key,0) for key in ('invalid_fields','incomplete_markers','unassociated_markers',
            'harmony_invalid_fields','harmony_unassociated_markers','harmony_count_missing'))
        scope='已确认' if not incomplete and result.get('scan_complete') and result.get('trace_integrity')!='loss_observed' else '在现有证据内已确认'
        return f"{name} · {scope} {result['radar_frames']} 帧符合雷达口径。"
    if not result['callbacks']:
        return name+' · 当前采集未提供具有完整起止点的应用帧回调。'
    callback=result['callbacks'][0]['callback']
    duration=_milliseconds(callback['end_ns']-callback['start_ns'])
    layer='Android' if callback['layer']=='android' else '鸿蒙'
    return (f"{name} · 找到 {result['callback_count']} 个完整回调。最长为 `{callback['name']}`，"
            f"耗时 {duration}。{layer} 层 TID {callback['thread_id']}，"
            f"Trace 时间 [{callback['start_ns']}, {callback['end_ns']}) ns。")


def _observed_blocked(wait):
    if wait.get('blocked_ns') is not None:return wait['blocked_ns']
    intervals=wait.get('blocked_intervals',[])
    return sum(row['end_ns']-row['start_ns'] for row in intervals) if intervals else None


def _scheduler_parts(row):
    return {'线程执行':row['running_ns'],'可运行待调度':row['runnable_ns'],
            '睡眠或不可中断等待':row['sleep_ns']+row['blocked_ns']}


def _leading_states(parts):
    largest=max(parts.values())
    return '、'.join(name for name,duration in parts.items() if duration==largest)


def _single_evidence(result):
    if not result.get('callbacks'):
        return ''
    if result.get('trace_integrity')=='loss_observed':
        return '采集有丢失，当前无法可靠判断这个回调主要慢在哪里。'
    first=result['callbacks'][0]
    scheduler=first['scheduler']
    if not scheduler['covered_ns']:
        return '没有覆盖这个回调的线程状态，暂时无法区分执行、调度等待和阻塞。'
    parts=_scheduler_parts(scheduler)
    largest=max(parts.values())
    breakdown='，'.join(f'{name} {_milliseconds(duration)}' for name,duration in parts.items())
    text=f'最长回调已测部分中，耗时最多的是{_leading_states(parts)}。{breakdown}。'
    duration=first['callback']['end_ns']-first['callback']['start_ns']
    if scheduler['covered_ns']<duration:
        text+=f"另有 {_milliseconds(duration-scheduler['covered_ns'])} 的线程状态未知。"
    waits=[(_observed_blocked(wait) or 0,wait) for wait in first['waits']]
    if waits:
        blocked,wait=max(waits,key=lambda item:item[0])
        if blocked:
            site=f"，等待位置 `{wait['wait_site']}`" if wait.get('wait_site') else ''
            text+=f'其中一段锁竞争内观测到 {_milliseconds(blocked)} 的阻塞{site}。'
            return text
    if parts['睡眠或不可中断等待']==largest:
        text+='这次快查尚未确定这段等待具体依赖什么。'
    return text


def _compare(target, baseline):
    if any(not row.get('callbacks') for row in (target,baseline)):
        return '至少一侧没有可用回调，以上保留各自取得的证据，暂时无法对照耗时。'
    if any(row.get('callback_count')!=1 or row.get('trace_integrity')=='loss_observed' for row in (target,baseline)):
        left,right=(row['callbacks'][0] for row in (target,baseline))
        summary='以上是两侧各自取得的证据。'
        if all(row.get('trace_integrity')!='loss_observed' for row in (target,baseline)) and all(
                item['scheduler']['covered_ns'] for item in (left,right)):
            a,b=(_leading_states(_scheduler_parts(item['scheduler'])) for item in (left,right))
            summary=(f'两侧各自最长回调的已测区间都以{a}为主。' if a==b else
                     f'各自最长回调的已测区间中，目标侧耗时最多的是{a}，基线侧为{b}。')
        return summary+' 当前还未对齐同一操作或阶段，无法据此判断整体哪份更卡。'
    left,right=(row['callbacks'][0] for row in (target,baseline))
    a,b=left['callback'],right['callback']
    if a['layer']!=b['layer'] or a['name']!=b['name']:
        return '两侧没有唯一同类回调，暂时无法对照回调耗时。'
    diff=(a['end_ns']-a['start_ns'])-(b['end_ns']-b['start_ns'])
    magnitude=_milliseconds(abs(diff))
    text='两侧同名回调耗时相同。' if diff==0 else f"目标侧同名回调{'更慢' if diff>0 else '更快'} {magnitude}。"
    if len(left['waits'])==len(right['waits'])==1:
        x,y=left['waits'][0],right['waits'][0]
        same_sites=(x.get('holder_site'),x.get('wait_site'))
        left_blocked,right_blocked=_observed_blocked(x),_observed_blocked(y)
        if all(same_sites) and same_sites==(y.get('holder_site'),y.get('wait_site')) and None not in (left_blocked,right_blocked):
            text+=(f'相同调用点的锁竞争内，目标 UI 的已观测阻塞为 {_milliseconds(left_blocked)}，'
                   f'基线为 {_milliseconds(right_blocked)}。')
            if left_blocked-right_blocked==diff and diff:
                text+=f'已观测的阻塞差值与回调耗时差一致，均为 {magnitude}。'
    return text+' 这是回调级对照，实际呈现、丢帧数和整段操作差异仍待验证。'


def _detail(result, anchor, state, inspect_wait=False):
    header=(f"`{result['name']}` · TID {anchor['thread_id']}，"
            f"Trace 时间 [{anchor['start_ns']}, {anchor['end_ns']}) ns。")
    if result.get('unavailable'):
        return header+result['unavailable']
    slices=result['operation_state_slices']
    if state=='running':
        metrics=(('实际执行','running_ns'),)
    elif state=='runnable':
        metrics=(('可运行待调度','runnable_ns'),)
    else:
        metrics=(('睡眠','sleep_ns'),('不可中断等待','blocked_ns'))
    details=[]
    for label,key in metrics:
        top=sorted((row for row in slices if row[key]>0),
                   key=lambda row:(-row[key],row['name']))[:3]
        if top:
            text='、'.join(f"`{row['name']}` {_milliseconds(row[key])}" for row in top)
            details.append(f'{label}最集中的已采集调用为 {text}。')
    if not details:
        details.append('本窗口缺少能定位主要耗时的调用切片。')
    if (result.get('trace_integrity') or {}).get('status')=='loss_observed':
        details.append('采集有丢失，以上仅覆盖保留的切片。')
    if inspect_wait:
        wait=result.get('operation_longest_observed_wait')
        if not wait or wait['waker_tid']<=0:
            details.append('原生调度证据未定位到可确认的唤醒线程。')
        else:
            first=max(anchor['start_ns'],wait['start_ns'])
            name=wait.get('waker_name')
            thread=f'`{name}`（TID {wait["waker_tid"]}）' if name else f'TID {wait["waker_tid"]}'
            details.append(f'最长可见等待段 [{first}, {wait["end_ns"]}) ns，'
                           f'在 {wait["end_ns"]} ns 观测到 {thread} 唤醒该线程。')
            scheduler=wait.get('waker_scheduler',{})
            if scheduler.get('covered_ns'):
                detail='，'.join(f'{label} {_milliseconds(ns)}' for label,ns in _scheduler_parts(scheduler).items())
                details.append('仅在上述等待区间内，唤醒线程已测状态为'+detail+'。')
            details.append('该事件确认了直接唤醒关系，等待对象和上游因果仍需额外证据。')
    elif state=='waiting':
        details.append('切片显示等待发生在哪些调用，等待对象和阻塞链还需用唤醒或依赖证据核实。')
    return header+''.join(details)


def _preanalysis(result):
    evidence=result.get('detector_evidence')
    if not evidence:
        return None
    side='基线' if result['side']=='baseline' else '目标'
    mode=evidence['mode']
    title=f"**{side} `{result['name']}` · {DETECTOR_LABELS[mode]}预分析**"
    count=evidence['metric_count']
    if not count:
        return title+'\n\n暂无该口径检出的故障记录。以下可用回调仍可作为独立线索。',False
    total=evidence['window_count']
    headline=f'检出 {count} 条故障记录，定位到 {total} 个去重的线程时间窗。'
    inventory=evidence.get('frame_inventory',{})
    if mode=='frame_duration' and inventory.get('frame_count'):
        headline=f"帧目录覆盖 {inventory['frame_count']} 个回调。"+headline
    if result.get('trace_integrity')=='loss_observed':
        return title+'\n\n'+headline+'采集存在丢失，当前无法可靠归纳这些窗口的耗时分布。',False
    unknown=evidence['unmeasured_window_count']
    if unknown:
        headline+=f'其中 {unknown} 个窗口的调度覆盖不完整。'
    groups=evidence['groups']
    if not groups:
        return title+'\n\n'+headline,False
    grouped='、'.join(f"{PLATFORM_LABELS.get(row['platform'],row['platform'])}以{STATE_LABELS[row['state']]}为主 {row['count']} 个"
                    for row in groups)
    paragraphs=[title,headline+grouped+'。']
    for row in groups:
        if rep:=row.get('representative'):
            bound={key:rep[key] for key in ('thread_id','start_ns','end_ns')}
            label=STATE_LABELS[row['state']]
            duration=_milliseconds(rep['end_ns']-rep['start_ns'])
            paragraphs.append(f'**{label}代表窗 · {duration}**\n\n'+
                              _detail(dict(rep,name=result['name']),bound,row['state'],row['state']=='waiting'))
    return '\n\n'.join(paragraphs),True


def _compare_preanalysis(target, baseline):
    """Compare observed mechanisms, keeping representative and population claims separate."""
    sides=[{(group['platform'],group['state']):group for group in result['detector_evidence']['groups']}
           for result in (target,baseline)]
    keys=sides[0].keys() | sides[1].keys()
    platforms=sorted({platform for platform,_ in keys})
    rows=[]
    differences=[]
    for platform in platforms:
        for state in ('waiting','running','runnable'):
            label=STATE_LABELS[state]
            groups=[side.get((platform,state)) for side in sides]
            if not any(groups):
                continue
            cells=[]
            signatures=[]
            for group in groups:
                if group is None:
                    cells.append('已测窗口中未观察到这一类')
                    signatures.append(None)
                    continue
                slices=group.get('representative',{}).get('operation_state_slices',[])
                measured=[(sum(item.get(key,0) for key in STATE_SLICE_KEYS[state]),item['name'])
                          for item in slices]
                top=sorted((item for item in measured if item[0]>0),key=lambda item:(-item[0],item[1]))[:3]
                signatures.append(top[0][1] if top else None)
                detail='、'.join(f"`{' '.join(name.replace('|','｜').splitlines())}` {_milliseconds(ns)}"
                                for ns,name in top)
                cells.append(f"{group['count']} 个窗口"+(f'。代表窗内 {detail}' if detail else ''))
            domain=PLATFORM_LABELS.get(platform,platform)
            caption=label if len(platforms)==1 else f'{domain} · {label}'
            rows.append('| '+' | '.join([caption,*cells])+' |')
            if platform!='unknown' and state=='waiting' and all(signatures) and signatures[0]!=signatures[1]:
                differences.append(f'{domain}的两侧代表窗都存在长等待，等待集中在不同调用中。')
    coverage=[]
    for result in (target,baseline):
        evidence=result['detector_evidence']
        total=evidence['window_count']
        coverage.append(f"{total-evidence['unmeasured_window_count']}/{total} 个窗口。")
    rows.append('| 调度覆盖完整 | '+' | '.join(coverage)+' |')
    names=[result['name'].replace('|','｜').replace('\n',' ') for result in (target,baseline)]
    table='\n'.join([f"| 对比项 | 目标 `{names[0]}` | 基线 `{names[1]}` |",
                     '| --- | --- | --- |',*rows])
    limit='两份采集尚未对齐同一操作。表中的耗时来自各自的代表窗口，窗口数仅覆盖本次采集。'
    return '\n\n'.join(filter(None,[''.join(differences),table,limit]))


async def investigate(store, dispatcher, check_session, authorize, inputs, configuration, mode, stream, *,
                      question='', codrax_profile=None):
    async def events():
        from .assistant_intents import personal_wait_request
        wait_request=personal_wait_request(question) if mode=='auto' else None
        cancelled=Event()
        yield dict(type='status',phase='locating_data',message='正在核对本轮附件和 Trace 来源…')
        results=[];calls=[]
        for index,(row,side) in enumerate(zip(inputs,('target','baseline')),1):
            label='目标' if side=='target' else '基线'
            if mode=='radar':
                tool='雷达标记核验'
            elif configuration.get('jank_detection',{}).get('mode') in DETECTOR_LABELS:
                tool='故障预分析'
            else:
                tool='原生 Trace 快查'
            call=dict(id=index,kind='builtin',server='',tool=f'{label} · {tool}',status='running',elapsed_seconds=0)
            yield dict(type='tool_call',call=call)
            started=monotonic()
            work=asyncio.create_task(dispatcher.prepare(lambda:_read(store,authorize,row,side,configuration,mode,cancelled.is_set),
                None,check_session,cancelled.is_set))
            try:
                result=await asyncio.shield(work)
            except WorkbenchError:
                yield dict(type='tool_call',call=dict(call,status='failed',elapsed_seconds=min(monotonic()-started,3600)))
                raise
            finally:
                if not work.done():
                    cancelled.set()
                    with anyio.CancelScope(shield=True):await asyncio.gather(work,return_exceptions=True)
            results.append(result)
            status='failed' if result.get('unavailable') else 'succeeded'
            completed=dict(call,status=status,elapsed_seconds=min(monotonic()-started,3600))
            calls.append(completed)
            yield dict(type='tool_call',call=completed)
        lines=[]
        screened=set()
        for row in results:
            if mode=='auto' and (preanalysis:=_preanalysis(row)):
                report,usable=preanalysis
                lines.append(report)
                if usable:
                    screened.add(row['side'])
                    continue
            lines.append(_describe(row,mode))
            if mode=='auto' and (evidence:=_single_evidence(row)):
                lines.append(evidence)
        comparison=''
        side_by_side=False
        if mode=='auto' and len(results)==2:
            if screened=={'target','baseline'}:
                summary=_compare_preanalysis(*results)
                side_by_side=True
            elif screened:
                summary='已有一侧获得故障预分析证据。另一侧的回调可作为补充线索，当前没有两侧同口径的已测故障窗口可用于比较。'
            else:
                summary=_compare(*results)
            comparison=('**性能差异**' if side_by_side else '**两侧总结**')+'\n\n'+summary
        anchors={}
        premeasured={}
        exportable=set()
        wait_anchors=set()
        if mode=='auto':
            for row,result in zip(inputs,results):
                if not wait_request and result['side'] in screened:
                    continue
                if result.get('trace_integrity')=='loss_observed':
                    continue
                first=next(iter(result.get('callbacks',())),None)
                if wait_request and wait_request[1] in (None,result['side']) and result['side'] in screened:
                    candidates=result['detector_evidence']['groups']
                    group=next((item for item in candidates if item['state']=='waiting' and item.get('representative')),None)
                    if group:
                        rep=group['representative']
                        first=dict(callback={key:rep[key] for key in ('thread_id','start_ns','end_ns')},
                                   scheduler=rep['operation_scheduler'],waits=[])
                        first['callback']['name']=DETECTOR_LABELS[result['detector_evidence']['mode']]+'代表窗口'
                        premeasured[result['side']+'-1']=dict(rep,name=result['name'])
                if first is None:
                    continue
                if not first['scheduler']['covered_ns']:
                    continue
                states=dict(zip(('running','runnable','waiting'),_scheduler_parts(first['scheduler']).values()))
                if not wait_request and result['callback_count']==1 and any(
                        (_observed_blocked(wait) or 0) >= states['waiting'] > 0 for wait in first['waits']):
                    continue
                anchor=dict(first['callback'],id=result['side']+'-1',side=result['side'],
                            trace=result['name'],dominant_state=max(states,key=states.get),measured_ns=states)
                anchors[anchor['id']]=(row,anchor)
                if result.get('trace_format') in ('text_ftrace','openharmony_sys'):
                    exportable.add(anchor['id'])
                if wait_request and (wait_request[1] is None or wait_request[1]==anchor['side']) and (
                        wait_request[1] or anchor['dominant_state']=='waiting' or len(inputs)==1):
                    wait_anchors.add(anchor['id'])

        async def native_step(focus, identity):
            row,anchor=anchors[identity]
            inspect_wait=identity in wait_anchors
            async def query():
                label='基线' if anchor['side']=='baseline' else '目标'
                call=dict(id=len(inputs)+(1 if anchor['side']=='target' else 2),kind='builtin',
                          server='',tool=f'{label} · 原生定点补查',status='running',elapsed_seconds=0)
                started=monotonic()
                yield dict(type='tool_call',call=call)
                measured=premeasured.get(identity)
                if measured is None:
                    work=asyncio.create_task(dispatcher.prepare(lambda:_read(store,authorize,row,anchor['side'],
                        configuration,mode,cancelled.is_set,anchor=anchor,inspect_wait=inspect_wait),
                        None,check_session,cancelled.is_set))
                    try:
                        measured=await asyncio.shield(work)
                    finally:
                        if not work.done():
                            cancelled.set()
                            with anyio.CancelScope(shield=True):await asyncio.gather(work,return_exceptions=True)
                completed=dict(call,status='failed' if measured.get('unavailable') else 'succeeded',
                               elapsed_seconds=min(monotonic()-started,3600))
                yield dict(type='tool_call',call=completed)
                wake=measured.get('operation_longest_observed_wait',{})
                verified=(wake.get('waker_tid',0)>0 and
                          (measured.get('trace_integrity') or {}).get('status')!='loss_observed')
                yield dict(type='result',result=dict(reply=_detail(measured,anchor,anchor['dominant_state'],inspect_wait),
                    tool_calls=[completed],deep_needed=inspect_wait and (wait_request[0]=='root' or not verified)))
            return query()

        async def codrax_step(focus, identity):
            from .chat_intent import Decision
            from .codrax_inquiry import response
            row,anchor=anchors[identity]
            start,end=(Decimal(anchor[key])/1_000_000 for key in ('start_ns','end_ns'))
            scope=(f"分析 TID {anchor['thread_id']} 在 Trace 时间轴 {start:f} ms 至 {end:f} ms 的性能问题。")
            value=dict(message=scope,profile_id=codrax_profile,attachment_ids=[row['id']])
            return await response(store,authorize,check_session,value,True,dispatcher,
                                  decision=Decision('performance',scope),events_only=True,
                                  investigation_question=focus,trace_anchor=anchor)

        for identity in anchors:
            yield dict(type='status',phase='investigating',message='正在核对主要耗时所在的调用…')
            deep_needed=False
            source=await native_step('',identity)
            async with aclosing(source):
                async for event in source:
                    if event['type']=='result':
                        deep_needed=event['result']['deep_needed']
                        lines.append(event['result']['reply'])
                        calls.extend(event['result']['tool_calls'])
                    else:
                        yield event
            if codrax_profile and identity in exportable and deep_needed:
                try:
                    source=await codrax_step(question,identity)
                    async with aclosing(source):
                        async for event in source:
                            if event['type']=='result':
                                lines.append(event['result']['reply'])
                                calls.extend(event['result'].get('tool_calls',()))
                            elif event['type']=='error':
                                lines.append(event['message'])
                            else:
                                yield event
                except WorkbenchError as error:
                    lines.append(error.message)
        yield dict(type='result',result=dict(provider='codrax',
                    reply='\n\n'.join(filter(None,[comparison,*lines] if side_by_side else [*lines,comparison])),tool_calls=calls))

    if not stream:
        async with aclosing(events()) as source:
            async for event in source:
                if event['type']=='result':return event['result']
                if event['type']=='error':
                    raise WorkbenchError(event['error_code'],event['status_code'],message=event['message'])

    async def stream_events():
        try:
            async for event in events():yield json.dumps(event,ensure_ascii=False)+'\n'
        except WorkbenchError as error:
            yield json.dumps(dict(type='error',error_code=error.code,message=error.message,status_code=error.status),ensure_ascii=False)+'\n'
    return StreamingResponse(stream_events(),media_type='application/x-ndjson')
