"""Resolve a requested VSYNC from saved report identity, before starting MCP."""
from .identifiers import JOB_ID
import json
import re

from .contracts import WorkbenchError

VSYNC_REQUEST=re.compile(r'(?<![A-Za-z0-9_])(?:v(?:sync|ysnc)(?:[\s_-]*id)?|ReceiveVsync|doFrame)[\s:：=#]*(?:(?:是|为)\s*)?(-?[0-9]+)(?![A-Za-z0-9_./\\])',re.I)
POINTED_FRAME_REQUEST=re.compile(r'(?<![A-Za-z0-9_./\\第])([0-9]+)\s*(?:这一|这|该)帧')


def requested_cause(message):
    """A deep request must name/point to a cause; a bare follow-up is not a scope."""
    from .report_answers import report_explanation_requested
    if report_explanation_requested(message):return None
    if not re.search(r'深度分析|深入(?:分析|调查|取证)|深挖|进一步(?:分析|调查|取证)',message):return None
    if re.search(r'根因|原因',message):return message[:2048]
    text=without_vsync_ids(message)
    text=re.sub(rf'{JOB_ID}|(?<![A-Za-z0-9])[a-f0-9]{{8}}(?![A-Za-z0-9])',' ',text)
    text=re.sub(r'(?:perf[\s_-]*)?mcp|深度分析|深入(?:分析|调查|取证)|深挖|进一步(?:分析|调查|取证)|这个|这条|这一|该|一下|帮我|请|帧|报告|问题|的|中|用|对','',text,flags=re.I)
    return message[:2048] if len(re.findall(r'[A-Za-z\u4e00-\u9fff]',text))>=2 else None


def without_vsync_ids(message):
    """Numeric frame identities must not masquerade as eight-digit job suffixes."""
    return POINTED_FRAME_REQUEST.sub(' ',VSYNC_REQUEST.sub(' ',message))


def select_report(identity_message,context):
    """Reuse the established resolver, without a latest-task fallback for bad IDs."""
    from .assistant_actions import resolve_job
    from .assistant_intents import explicit_filenames
    identities=re.findall(rf'(?<![A-Za-z0-9]){JOB_ID}(?![a-f0-9])|(?<![A-Za-z0-9])[a-f0-9]{{8}}(?![A-Za-z0-9])',identity_message)
    jobs=[row for row in context.get('jobs',[]) if row['id'] in identities or row['id'][-8:] in identities]
    job=resolve_job('',identity_message,dict(jobs=jobs)) if identities else resolve_job('',identity_message,context)
    if not identities and not job and not explicit_filenames(identity_message):job=context.get('selected_job_id')
    if job:return dict(status='selected',job_id=job)
    return dict(status='ambiguous' if len(jobs)>1 else 'not_found',
        message='任务尾号不唯一，请提供完整任务ID。' if len(jobs)>1 else '没有找到该任务，请核对任务ID。' if identities else '请指定任务ID或选择报告。')


def frame_filters(message,vsync,report=None):
    """Literal refinements only; SQL applies them across all saved candidates."""
    from .assistant_intents import requested_application,without_filenames
    result=dict(vsync_id=vsync) if vsync is not None else {}
    literal=lambda value:bool(value and re.search(r'(?<![A-Za-z0-9_.-])'+re.escape(value)+r'(?![A-Za-z0-9_.-])',message))
    frames=(report or {}).get('observations',[])
    application=requested_application(message)
    apps={row['application'] for row in frames if literal(row.get('application'))}
    if application or len(apps)==1:result['application']=application or apps.pop()
    sources=set(re.findall(r'(?<![A-Za-z0-9_-])source-[A-Za-z0-9_-]+',message))
    sources.update(row['source_id'] for row in frames if row.get('source_id') and literal(row.get('trace_name')))
    if len(sources)==1:result['source_id']=sources.pop()
    side_message=without_filenames(message)
    sides=[side for side,pattern in (('baseline',r'\bbaseline\b|基线'),('target',r'\btarget\b|目标(?:侧|版本)')) if re.search(pattern,side_message,re.I)]
    if len(sides)==1:result['side']=sides[0]
    windows=re.findall(r'\[\s*([0-9]{1,19})\s*[,，]\s*([0-9]{1,19})\s*\)\s*(?:ns(?![A-Za-z0-9_])|纳秒)',message,re.I)
    if len(windows)==1:result.update(start_ns=int(windows[0][0]),end_ns=int(windows[0][1]))
    return result


def lock_sample_filters(focus,application):
    """Resolve literal filters for a classifier-authorized single lock sample."""
    from .assistant import requested_time_range
    from .assistant_intents import explicit_filenames
    if requested_vsync(focus) is not None or explicit_filenames(focus):
        return None
    filters=frame_filters(focus,None)
    if application:
        filters['application']=application
    tids=set(re.findall(r'(?:TID|线程(?:号|编号|\s*ID))\s*[:：=#]?\s*(\d+)',focus,re.I))
    if (len(tids)>1 or len(set(re.findall(r'(?<![A-Za-z0-9_-])source-[A-Za-z0-9_-]+',focus)))>1
            or ('[' in focus and 'start_ns' not in filters)
            or ('side' not in filters and re.search(r'baseline|基线',focus,re.I))):
        return None
    if tids:
        filters['thread_id']=int(tids.pop())
    try:
        time_range=requested_time_range(focus)
    except ValueError:
        return None
    if time_range:
        if time_range['time_basis']!='trace-local' or 'start_ns' in filters:return None
        filters.update(start_ns=int(time_range['start_ns']),end_ns=int(time_range['end_ns']))
    return filters


async def query_frame(read_report,job,message,vsync):
    filters=frame_filters(message,vsync)
    cause=requested_cause(message)
    if cause is not None:filters['cause']=cause
    report=await read_report(job,message[:2048],filters=filters)
    if isinstance(report,str):report=json.loads(report)
    refined=frame_filters(message,vsync,report)
    if cause is not None:refined['cause']=cause
    if refined!=filters:
        report=await read_report(job,message[:2048],filters=refined)
        if isinstance(report,str):report=json.loads(report)
    return report


def selection_notice(report,resources=None):
    selection=(report or {}).get('frame_selection',{})
    if selection.get('method')!='max_saved_cause_impact' or not report.get('observations'):return ''
    frame=report['observations'][0]
    bound=resolve_frame(report,resources or {}).get('trace_source')
    trace=(bound or {}).get('name') or frame.get('trace_name') or frame.get('source_id') or '来源未知'
    text='可指定vsync ID选择其他帧。本次未指定，默认分析“%s”的最大已量化影响帧：vsync ID %s，Trace %s（%s，%s），影响时长 %.3f ms（关联 %s 帧）。'%(
        selection['cause'],frame.get('vsync_id'),trace,frame.get('source_id'),frame.get('side') or '对比侧未知',selection['impact_ns']/1e6,selection['candidate_count'])
    if selection.get('unknown_impact_count'):text+=' 另有帧未保存影响时长，未据此推断其大小。'
    if selection.get('ties',0)>1:text+=' 多帧影响时长相同，按来源、对比侧、起点和记录ID稳定选取。'
    return text


def scope_error(selection,*,require_trace=False):
    frame=selection['frame']
    if frame.get('vsync_id') is None:return '所选帧未保存vsync ID，无法按帧号明确取证对象；请指定其他帧。'
    if not frame.get('source_identity') and not frame.get('source_sha256'):
        return '已定位该帧，但报告未保存可校验的来源身份，无法确认对应Trace；未启动MCP。'
    if not (type(frame.get('start_ns')) is int and type(frame.get('end_ns')) is int
            and 0<=frame['start_ns']<frame['end_ns']<2**63):
        return '已定位该帧，但保存的时间窗不完整，无法限定MCP取证范围；未启动MCP。'
    if require_trace and not selection.get('trace_source'):
        return '已定位该帧，但无法找到与已保存来源身份匹配的本轮授权Trace；请确认源文件仍可用。未启动MCP。'


def bind_hitrace_query(arguments,selection):
    """Supply the already authorized frame scope, never a model-chosen window."""
    indicator='cold_launch_hitrace_calltree'
    if indicator not in arguments.get('indicators',[]):return arguments
    frame=selection['frame']
    if scope_error(selection) or type(frame.get('thread_id')) is not int or frame['thread_id']<=0:
        raise WorkbenchError('invalid_agent_scope',message='该帧缺少有效线程或时间窗，未启动HiTrace事件树查询。')
    start,end=frame['start_ns']/1e6,frame['end_ns']/1e6
    parameters=dict((arguments.get('indicator_params') or {}).get(indicator) or {})
    parameters.update(thread_id=frame['thread_id'],windows=json.dumps([
        dict(window_id='selected_frame',start_ms=start,end_ms=end)]))
    cause=frame.get('cause_scope')
    if cause:
        parameters['_evidence_scope']=dict(cause_key=cause['cause_key'],event_roots=cause['event_roots'],
            source_id=frame['source_id'],observation_id=frame['observation_id'],thread_id=frame['thread_id'],
            start_ns=str(frame['start_ns']),end_ns=str(frame['end_ns']))
    return dict(arguments,indicators=[indicator],start_ms=start,end_ms=end,
                indicator_params={indicator:parameters})


def requested_vsync(message):
    matches=sorted([*VSYNC_REQUEST.finditer(message),*POINTED_FRAME_REQUEST.finditer(message)],key=lambda m:m.start())
    # A pointed frame can follow a list whose earlier numbers have no suffix.
    if any(re.search(r'[0-9]\s*(?:[,，、/~-]|至|到|和|与|及|and)\s*$',message[:m.start()],re.I) for m in matches):return None
    if any(len(m.group(1))>19 for m in matches):raise WorkbenchError('invalid_agent_query',message='vsync ID超出支持的整数范围。')
    # A list/range is not a request to silently select its first frame.
    if any(re.match(r'\s*(?:[,，、/~-]|至|到|和|与|及|and\b)\s*[0-9]',message[m.end():],re.I) for m in matches):return None
    values={int(m.group(1)) for m in matches}
    if len(values)!=1:return None
    value=values.pop()
    if not 0<=value<2**63:raise WorkbenchError('invalid_agent_query',message='vsync ID超出支持的整数范围。')
    return value


def resolve_frame(report,resources):
    """A single saved observation binds the frame; reuse admission source identity."""
    if not report or report.get('status')!='ready':
        return dict(status='unavailable',message=(report or {}).get('message') or '请指定报告或任务，以定位该vsync ID。')
    frames=report.get('observations',[])
    if not frames:return dict(status='not_found',message='报告未记录该vsync ID的帧信息；不能据此认定Trace中不存在该帧。')
    if len(frames)!=1 or report.get('truncated'):
        return dict(status='ambiguous',candidates=frames,
                    message='该vsync ID匹配到多条已保存帧，请指定来源ID、应用、对比侧或半开时间窗（[起点,终点) ns）。')
    frame=frames[0]
    identity=frame.get('source_identity')
    if not identity and frame.get('source_sha256'):identity=dict(kind='content_sha256',key=frame['source_sha256'])
    matches=[source for source in (resources or {}).get('authorized_trace_sources',[])
             if identity and (source.get('source_identity') or dict(kind='content_sha256',key=source.get('sha256')))==identity]
    # Equivalent validated source references may use different authorized paths.
    matches.sort(key=lambda source:(re.split(r'[/\\]',source.get('path',''))[-1]!=frame.get('trace_name'),source.get('asset_id','')))
    return dict(status='unique',frame=frame,trace_source=matches[0] if matches else None)


def clarification(selection,report):
    text=selection.get('message','')
    excerpts={row['excerpt_id']:row['reference'] for row in (report or {}).get('excerpts',[])}
    for frame in selection.get('candidates',[])[:6]:
        reference=excerpts.get(frame.get('excerpt_id'))
        text+='\n- %s · %s · %s · [%s, %s) ns%s'%(frame.get('application') or '应用未知',
            frame.get('source_id') or '来源未知',frame.get('side') or '对比侧未知',
            frame.get('start_ns'),frame.get('end_ns'),' [%s]'%reference if reference else '')
    if len(selection.get('candidates',[]))>6:text+='\n还有其他候选，请进一步限定范围。'
    return text
