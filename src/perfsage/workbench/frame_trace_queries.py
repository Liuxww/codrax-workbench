"""Authorized, turn-local queries of published frames and their original Trace windows."""
import asyncio
import logging
import math
import re
import sqlite3
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from threading import Event

import anyio

from .. import native_unit
from ..vnext.source_preparation import native_raw_format

from .codrax_inquiry import _prepare, _export_trace, _frame_measurements, _public_trace_answer, authorize_frame
from .contracts import WorkbenchError
from .frame_issue_replay import check_replay_access


class TraceScope:
    """Turn-local handles for cited pages, reviewed peers and measured series examples."""
    def __init__(self):
        self.pages = {}
        self.capture_labels = {}
        self.anchors = {}
        self.derived = {}
        self.scanned = set()
        self.details = {}
        self.quick_views = {}
        self.thread_view = {}
        self.scan_receipts = {}

    def _save_page(self, ids):
        scope = 'S' + str(len(self.pages)+1)
        self.pages[scope] = list(ids)
        return scope

    def admit(self, report):
        cited = {item['excerpt_id'] for item in report['excerpts']}
        page = {row['observation_id']:int(row['excerpt_id'].split(':')[1])
                for row in report['frame_candidates'] if row['excerpt_id'] in cited}
        if page:
            self.report_sha256 = report['sha256']
            self.capture_labels.update({row['observation_id']:row['capture_label'] for row in report['frame_candidates']
                                        if row['observation_id'] in page and row.get('capture_label')})
            self.anchors.update(page)
            report['scope_id'] = self._save_page(page)

    def select(self, session, job_id, question, observation_ids, scope_ids, include_matched):
        if any(s not in self.pages for s in scope_ids):
            return dict(status='unknown_scope',available=list(self.pages))
        ids = list(dict.fromkeys([*observation_ids, *(i for s in scope_ids for i in self.pages[s])]))
        if not ids or any(i not in self.anchors and i not in self.derived for i in ids):
            return dict(status='not_admitted',message='未打开 Trace。用 read_report 的 filters 传 observation_id 和 after=-1 取得候选，或使用本轮返回的窗口编号。')
        roots = {i:self.derived[i][0] if i in self.derived else i for i in ids}
        saved = session.read(job_id,question,trace_frames={i:self.anchors[i] for i in roots.values()})
        if saved['status']!='ready':
            return saved
        frames = {}
        for i in ids:
            frame = self.derived[i][1] if i in self.derived else saved['frames'][i]
            frames[i] = frame
            if peer := frame.get('peer'):
                key = peer['observation_id']
                self.derived[key] = (i,peer)
                if include_matched:
                    frames[key] = peer
                    roots[key] = i
        return dict(status='ready',frames=frames,roots=roots)

    async def query(self, store, authorize, check_session, dispatch, job, session, question, limit, deadline,
                    action, observation_ids, reason, *, allow_intervals, scope_ids=(), include_matched=False,
                    companion=(), **arguments):
        if not 1<=len(reason.strip())<=512:
            return dict(status='invalid_arguments',message='请提供简短的取证依据。')
        try:
            selection = await asyncio.to_thread(self.select,session,job['id'],question,observation_ids,scope_ids,include_matched)
        except sqlite3.OperationalError as error:
            logging.getLogger(__name__).warning(
                'trace_selection_failed action=%s job=%s sqlite=%s reason=%s',
                action,job['id'],sqlite3.sqlite_version,error,exc_info=True)
            return dict(status='trace_selection_failed',
                        message='核对报告选帧与原始 Trace 来源时数据库查询失败，未打开 Trace。'
                                '请说明该限制，只引用已有证据，不要重复查询。')
        if selection['status']!='ready':
            return selection
        frames = selection['frames']
        public = ('observation_id','side','vsync_id','source_id','thread_id','start_ns','end_ns',
                  'application','test_case','operation','execution','platform','match')
        if action=='read_frame_match':
            matches=[]
            for frame in frames.values():
                item={k:frame[k] for k in public if k in frame}
                item['recorded_functions']=list(dict.fromkeys(m['function'] for m in frame.get('measurements',())
                                                             if m.get('function')))[:16]
                if peer := frame.get('peer'):
                    item['baseline']={k:peer[k] for k in public if k in peer}
                for candidate in frame.get('alternatives',()):
                    key=candidate['observation_id']
                    self.derived[key]=(frame['observation_id'],candidate)
                    item.setdefault('alternatives',[]).append({
                        k:candidate[k] for k in (*public,'reference_only','rank','score') if k in candidate})
                matches.append(item)
            return dict(matches=matches,anchors=selection['roots'])
        cursor={}
        if action in ('scan_frame_states','scan_frame_functions'):
            offset=arguments.pop('offset')
            if not 0<=offset<len(frames):
                return dict(status='invalid_offset',selected=len(frames),
                            message='偏移量超出所选范围。续读请沿用上页 next_page 的完整范围和偏移量。')
            cursor=dict(selected=len(frames),next_offset=offset+12 if offset+12<len(frames) else None)
            if cursor['next_offset'] is not None:
                ids=list(frames)
                scope=next((key for key,page in self.pages.items() if page==ids),None)
                cursor['next_page']=dict(scope_ids=[scope or self._save_page(ids)],
                                         offset=cursor['next_offset'],**arguments)
            frames={i:frames[i] for i in list(frames)[offset:offset+12]}
        if len(self.scanned.union(frames))>limit:
            return dict(status='sample_limit',limit=limit,already_selected=sorted(self.scanned))
        if action=='inspect_frame_window' and len(frames)>12:
            return dict(status='narrow_selection',message='每次最多展开 12 个窗口，可先扫描范围后选择样本。')
        if action in ('compare_frame_series','scan_operation_issues') and not allow_intervals:
            return dict(status='bounded_selection',message='用户限定了帧数，请只比较选中窗口，不展开锚点间的其他帧。')
        self.scanned.update(frames)
        if action=='query_frame_set':
            from .trace_window_sql import select_rows
            skip=arguments['skip_ms']
            if not (0<=skip<=1000):
                return dict(status='invalid_window',message='开头剔除量必须在 0 到 1000 毫秒内。')
            sql=arguments['sql']
            columns=[]
            samples=[]
            for identity,frame in frames.items():
                check_session()
                start=frame['start_ns']+round(skip*1e6)
                end=frame['end_ns']
                item=dict(anchor=selection['roots'][identity],vsync_id=frame['vsync_id'],
                          thread_id=frame['thread_id'],start_ns=start,end_ns=end)
                samples.append(item)
                if start>=end:
                    item.update(gap='无剩余窗口',start_ns=end)
                    continue
                measured=await query_frame(store,authorize,check_session,dispatch,job,
                    dict(observation_id=identity,frame=frame,report_sha256=self.report_sha256),
                    view='peer_rows',cache=self.thread_view,deadline=deadline,sql=sql,
                    window=dict(thread_id=frame['thread_id'],start_ns=start,end_ns=end))
                if isinstance(measured,dict):
                    item['gap']=measured.get('status','unavailable')
                    continue
                try:
                    keys,rows=await asyncio.to_thread(select_rows,measured[0],sql,lambda:time.monotonic()>=deadline)
                except (sqlite3.Error,sqlite3.Warning) as error:
                    return dict(status='invalid_query',message=str(error))
                if (not all(re.fullmatch('[a-zA-Z_][a-zA-Z0-9_]*_(ns|count)',key) and not re.search(r'(^|_)(start|end|ts)_ns$',key) for key in keys)
                        or len(rows)>1 or rows and any(x is not None and not isinstance(x,(float,int)) for x in rows[0])):
                    return dict(status='invalid_query',message='每帧只返回一行数值，不含绝对时钟。时长列用 _ns，次数用 _count，严禁把次数标成时长。')
                columns=keys
                if not rows or None in rows[0]:
                    item['gap']='未命中或缺值'
                else:
                    item['values']=list(rows[0])
            return dict(samples=samples,columns=columns,skip_ms=skip)
        if action=='query_trace':
            identity=observation_ids[0]
            frame=frames[identity]
            tid=arguments['thread_id']
            start,end=arguments['start_ns'],arguments['end_ns']
            peer_rows=None
            peer_tid=arguments.get('peer_thread_id')
            if peer_tid is not None and (include_matched or not arguments['sql'] or not 0<peer_tid<=2147483647):
                return dict(status='invalid_query',message='同窗对端查询需正 OS TID 和 SQL，不能同时选择版本配对。')
            if include_matched:
                peer=frame.get('peer')
                if not peer:
                    return dict(status='not_admitted',message='未确认单帧配对，不能计算版本差值。')
                if not arguments['sql'] or any(arguments.get(k) is not None for k in
                        ('thread_id','start_ns','end_ns','start_ms','end_ms')):
                    return dict(status='invalid_query',message='配对 SQL 自动使用两侧各自帧线程和帧窗，请省略线程和时间参数。')
                peer_rows=await query_frame(store,authorize,check_session,dispatch,job,
                    dict(observation_id=peer['observation_id'],frame=peer,report_sha256=self.report_sha256),
                    view='peer_rows',cache=self.thread_view,deadline=deadline,sql=arguments['sql'],
                    window={k:peer[k] for k in ('thread_id','start_ns','end_ns')})
                if isinstance(peer_rows,dict):
                    return peer_rows
            if tid is None:
                tid=frame['thread_id']
            lo,hi=arguments.get('start_ms'),arguments.get('end_ms')
            startup=arguments.get('startup_timeline',False)
            if startup and (not frame.get('application') or tid!=frame['thread_id'] or include_matched
                            or any(v is not None for v in (lo,hi,start,end))):
                return dict(status='invalid_window',message='启动时间线需已知应用的单帧，省略线程和时间参数。')
            if lo is not None or hi is not None:
                if (start is not None or end is not None or lo is None or hi is None
                        or not math.isfinite(lo*1e6) or not math.isfinite(hi*1e6)):
                    return dict(status='invalid_window',message='请成对提供相对帧起点的 start_ms、end_ms，不能混用原时钟纳秒。')
                start=frame['start_ns']+round(lo*1e6)
                end=frame['start_ns']+round(hi*1e6)
            elif start is None and end is None:
                start,end=frame['start_ns'],frame['end_ns']
            if not (0<tid<=2147483647 and start is not None and end is not None and
                    0<=start<end<2**63-200_000_000 and end-start<=max(1_000_000_000,frame['end_ns']-frame['start_ns'])):
                return dict(status='invalid_window',message='请给出正 OS TID 和原时钟半开纳秒窗，每次至多一秒。省略两端可查整帧。')
            result=await query_frame(store,authorize,check_session,dispatch,job,
                dict(observation_id=identity,frame=frame,report_sha256=self.report_sha256),
                view='rows',cache=self.thread_view,deadline=deadline,
                window=dict(thread_id=tid,start_ns=start,end_ns=end),sql=arguments['sql'],
                **({'peer_tid':peer_tid} if peer_tid is not None else {}),
                **({'startup_context':True} if startup else {}),
                **({'brief':True} if arguments.get('brief') else {}),
                **({'peer':peer_rows} if peer_rows else {}))
            if result.get('brief') is not None:
                result['brief'].update(label=self.capture_labels.get(identity),frame_tid=frame['thread_id'],
                    application=frame['application'],operation=frame['operation'],test_case=frame['test_case'])
            return dict(result,anchor=selection['roots'][identity])
        if action=='query_frame_trace':
            identity=observation_ids[0]
            result=await query_frame(store,authorize,check_session,dispatch,job,
                dict(observation_id=identity,frame=frames[identity],report_sha256=self.report_sha256),
                cache=self.quick_views,deadline=deadline,**arguments)
            return dict(result,anchor=selection['roots'][identity])
        selections=[dict(observation_id=i,frame=f) for i,f in frames.items()]
        result=await query_windows(store,authorize,check_session,dispatch,job,selections,action,arguments,
                                   self.details,deadline,self.derived,self.scan_receipts,companion)
        if action=='verify_trace_sources':
            cohorts={}
            sides={}
            for row in result.get('captures',()):
                row['capture_label']=self.capture_labels.get(row['observation_id'])
                if not row['capture_label']:continue
                for app,peak in row.pop('longest_by_application').items():
                    frame=frames[peak['observation_id']]
                    key=(row['capture_label'],app,frame['platform'],frame['test_case'],frame['operation'])
                    sides.setdefault(key,set()).add(row['side'])
                    cohort=cohorts.setdefault(key,{})
                    cohort.setdefault(row['content_group'],dict(peak,content_group=row['content_group'],
                        jank_count=len(row['jank_by_application'][app])))
            result['by_capture_label']=[dict(capture_label=label,application=app,platform=platform,
                sides=sorted(sides[label,app,platform,case,operation]),
                test_case=case,operation=operation,by_longest_window=sorted(cohort.values(),key=lambda p:p['window_ns']))
                for (label,app,platform,case,operation),cohort in cohorts.items()]
        return dict(result,anchors={i:selection['roots'][i] for i in frames},**cursor)


async def _run_query(dispatch, callback, deadline, check_session, cancelled):
    """Signal cooperative cancellation before waiting for the reader to release its inputs."""
    work = asyncio.create_task(dispatch.prepare(callback, deadline, check_session, cancelled.is_set))
    try:
        return await asyncio.wait_for(asyncio.shield(work), max(0, deadline-time.monotonic()))
    finally:
        if not work.done():
            cancelled.set()
            with anyio.CancelScope(shield=True):
                await asyncio.gather(work, return_exceptions=True)


async def query_windows(store, authorize, check_session, dispatch, job, selections, action, arguments,
                        window_details, deadline, derived=None, scan_receipts=None, companion=()):
    """Resolve report identities on the server and share the operation tools without running a summary."""
    from ..vnext.configuration import load_configuration
    from ..vnext.frame_trace_tools import frame_scan_tools, window_tool
    from ..vnext.importer import detect
    from ..vnext.summary_sources import SummarySourceInputs

    cancelled = Event()

    def check():
        if cancelled.is_set() or time.monotonic() >= deadline:
            raise asyncio.TimeoutError

    def measure():
        groups = {}
        gaps = []
        batch_sources = {}
        combined = action in ('scan_difference_scope','scan_operation_issues','compare_frame_series')
        started = time.monotonic()
        for selection in selections:
            check()
            identity = selection['observation_id']
            prepared = authorize_frame(store, authorize, job, selection['frame'], cancelled.is_set,
                                       batch_sources=batch_sources)
            if 'clarification' in prepared:
                gaps.append(dict(observation_id=identity, reason=prepared['clarification']))
                continue
            frame, source = prepared['frame'], prepared['source']
            platform = prepared.get('frame_platform')
            side = frame['side']
            if not platform or platform in ('all','auto') or side not in ('target', 'baseline'):
                gaps.append(dict(observation_id=identity, reason='缺少平台或版本侧，无法核实来源。'))
                continue
            key = (frame['application'], platform, None if combined else side, frame['test_case'], frame['operation'])
            frames, sources = groups.setdefault(key, ({}, {}))
            frames[identity] = dict(frame, frame_id=frame['vsync_id'], vsync=frame['vsync_id'], platform=platform,
                                    measurements=frame.get('measurements',[]))
            sid = frame['source_id']
            if sid in sources and sources[sid]['side']!=side:
                return dict(status='ambiguous_source',message='两侧来源标识冲突，请分侧核查。')
            sources[sid] = dict(source,side=side)

        def publish(key, fact):
            check()
            return dict(status='available', evidence=fact)

        authorized = time.monotonic()
        if action=='verify_trace_sources':
            # The same capture may have different immutable file keys on two
            # sides. Only compare the bytes of authorized, equal-size candidates.
            from collections import Counter
            from ..vnext.importer import digest
            selected={}
            for frames,sources in groups.values():
                for identity,frame in frames.items():
                    key=frame['side'],frame['source_id']
                    source,receipt=selected.setdefault(key,(sources[key[1]],dict(side=key[0],source_id=key[1],
                        execution=frame.get('execution'),observation_id=identity,jank_by_application={},longest_by_application={})))
                    if frame.get('metric_kind')=='jank':
                        app=frame['application']
                        receipt['jank_by_application'].setdefault(app,[]).append(frame['vsync_id'])
                        # Only published windows in the requested scope, never an operation duration.
                        longest=receipt['longest_by_application']
                        duration=frame['end_ns']-frame['start_ns']
                        if app not in longest or duration>longest[app]['window_ns']:
                            longest[app]=dict(observation_id=identity,vsync_id=frame['vsync_id'],window_ns=duration)
            sizes=Counter(Path(source['path']).stat().st_size for source,_ in selected.values())
            cards=arguments.get('card_contents')
            equal={} if cards is None else cards
            captures=[]
            for source,receipt in selected.values():
                check()
                path=Path(source['path'])
                size=path.stat().st_size
                check_replay_access(store,authorize,job,source,cancelled.is_set)
                # Pinned cards can be in separate reports and are resolved one at a time.
                key=digest(path,check=check) if cards is not None else (
                    size,digest(path,check=check) if sizes[size]>1 else None)
                check_replay_access(store,authorize,job,source,cancelled.is_set)
                captures.append(dict(receipt,content_group=equal.setdefault(key,len(equal)+1)))
            return dict(captures=captures,gaps=gaps,scope=('本轮各卡核验' if cards is not None else '仅本次调用')+
                        '内同组代表同一文件内容。只含已选帧来源，不能证明测试成功或执行总次数。',
                        timing_s=dict(authorize=round(authorized-started,3),query_and_check=round(time.monotonic()-authorized,3)))
        results = []
        root = store.root / 'tmp'
        root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root, prefix='trace-query-') as directory:
            for (application, platform, side, case, operation), (frames, sources) in groups.items():
                check()
                assets = []
                cache = {}
                for sid, source in sources.items():
                    if scan_receipts is not None:
                        identity=(platform,application,source['side'],sid,source['path'],tuple(source['fingerprint']))
                        cache[sid]=scan_receipts.setdefault(identity,{})
                    fmt = source.get('format')
                    if not fmt or fmt == 'unverified_trace':
                        fmt = detect(source['path'])
                    assets.append(dict(source_id=sid, path=source['path'], format=fmt, status='observed',
                                       platform=platform, frame_platform=platform, side=source['side']))
                inputs = SummarySourceInputs(directory, dict(sources=assets,
                    config=dict(load_configuration(), frame_platform=platform)))
                pairs={i:f['paired_target_id'] for i,f in frames.items() if f.get('paired_target_id') in frames}
                if action in ('scan_operation_issues','compare_frame_series') and any(
                        f.get('execution') is None for f in frames.values()):
                    page=dict(status='missing_execution',message='缺少已保存的执行归属，请改用单窗或范围量测。')
                elif action == 'scan_difference_scope':
                    from ..vnext.operation_summary_tools import evidence_tools
                    tools,_ = evidence_tools(dict(app_name=application),None,[],{},check,inputs,
                                             saved_frames=frames,explicit_scope=True,scan_cache=cache or None)
                    scan = next((tool for tool in tools if tool.__name__==action),None)
                    with inputs.cached(reuse_facts=False):
                        page = scan(**arguments) if scan else dict(status='both_sides_required')
                elif action == 'compare_frame_series':
                    from ..vnext.operation_series import series_tool
                    examples={}
                    compare=series_tool(inputs,application,frames,publish,check,windows=examples)
                    page=compare(**arguments)
                    for key,example in examples.items():
                        anchor=next(f for f in frames.values() if f['source_id']==example['source_id']
                                    and f['thread_id']==example['thread_id'] and f['execution']==example['execution'])
                        root=anchor['observation_id']
                        if root in derived:
                            root=derived[root][0]
                        derived[key]=(root,dict(example,observation_id=key,application=application,
                            test_case=case,operation=operation,vsync_id=example['frame_id'],
                            source_identity=anchor['source_identity']))
                elif action == 'scan_operation_issues':
                    from ..vnext.operation_issue_scan import issue_tool
                    page=issue_tool(inputs,application,frames,{},publish,check)(**arguments)
                    if not page.get('results') and 'status' not in page:
                        page['status']='no_verified_contrast'
                elif action == 'inspect_frame_window':
                    inspect = window_tool(inputs, application, frames, publish, check, window_details=window_details,
                                          include_frequency_totals=True)
                    page = [dict(observation_id=identity, **inspect(identity, **arguments)) for identity in frames]
                else:
                    functions, states = frame_scan_tools(inputs, application, frames, publish, check,
                        admitted=lambda frame, name: True, nested_load={},scan_cache=cache or None,companion=companion)
                    # Use the summary pool without promoting a clipped query to a full fact store.
                    with inputs.cached(reuse_facts=False):
                        page = functions(side, **arguments) if action == 'scan_frame_functions' else states(side)
                for source in sources.values():
                    check_replay_access(store, authorize, job, source, cancelled.is_set)
                results.append(dict(application=application,test_case=case,operation=operation,
                                    platform=platform,side=side,confirmed_pairs=pairs,measurements=page))
        return dict(source='Trace 补查', groups=results, gaps=gaps,
                    timing_s=dict(authorize=round(authorized-started,3),query_and_check=round(time.monotonic()-authorized,3)),
                    scope='仅限选中范围。只有明确 paired 的差异可作配对证据。序列和问题扫描均为独立样本。')

    try:
        return await _run_query(dispatch, measure, deadline, check_session, cancelled)
    except (asyncio.TimeoutError, WorkbenchError) as error:
        if isinstance(error, WorkbenchError) and error.code != 'codrax_timeout':
            raise
        return dict(status='timeout', reason='Trace 补查超时，仅依据已取得的证据作答。')


async def query_frame(store, authorize, check_session, dispatch, job, selection, view, cache, deadline, *, call_name='', window=None, sql='',peer=None,
                      startup_context=False,brief=False,peer_tid=None):
    """Only the report-locked turn owns this cache. Never keep the raw clip across calls."""
    identity = selection['observation_id']
    cancelled = Event()
    saved = view == 'diagnosis'
    resources=None
    try:
        system_rows=bool(window and any(name in sql.lower() for name in ('cpu_runs','fences','counters','preemptions')))
        cpu_supply=bool(window and ('cpu_supply' in sql.lower() or 'cpu_model' in sql.lower()))
        wait_causes=bool(window and 'wait_causes' in sql.lower())
        thread_slices=bool(window and 'thread_slices' in sql.lower())
        key = (identity,window['thread_id'],window['start_ns'],window['end_ns'],system_rows,cpu_supply,peer_tid,wait_causes,thread_slices) if window else identity
        if saved or key not in cache or (startup_context and 'query_startup' not in cache[key][2]):
            if window and (selection['frame'].get('source_id') or '').startswith('version-source-'):
                resources=ExitStack()
            def prepare():
                if saved:
                    return _prepare(store,authorize,job,selection['question'],[],None,cancelled.is_set,
                                    selected_frame=selection,diagnosis_only=True)
                return authorize_frame(store,authorize,job,selection['frame'],cancelled.is_set,
                                       query_resources=resources)
            prepared = await _run_query(dispatch,prepare,deadline,check_session,cancelled)
            if 'clarification' in prepared:
                return dict(status=prepared.get('status','insufficient'),reason=prepared['clarification'])
            if saved:
                authorize(job['project_id'],'report.read')
                answer = prepared['published_diagnosis']
                if not answer:
                    return dict(status='unavailable',reason='该帧没有可复用的已发布诊断。')
                return dict(source='已发布单帧诊断',observation_id=identity,answer=_public_trace_answer(answer))
            prepared.update(measure_frame=True,views={})
            source=prepared['source']
            if window:
                cache.clear()
                prepared.update(frame=dict(prepared['frame'],**window),query_rows=True,startup_context=startup_context,
                                system_rows=system_rows,cpu_supply=cpu_supply,peer_tid=peer_tid,
                                wait_causes=wait_causes,thread_slices=thread_slices)
            fmt=native_raw_format(source)
            if window and not fmt:
                from ..vnext.importer import detect
                fmt=await _run_query(dispatch,lambda: detect(source['path']),deadline,check_session,cancelled)
            if window and fmt in ('openharmony_sys','text_ftrace'):
                # Keep SYS timestamps and marker payloads in the original decoder.
                def read_rows():
                    _frame_measurements(prepared,Path(source['path']),True,cancelled.is_set,
                                        views=prepared['views'],source_format=fmt)
                await _run_query(dispatch,read_rows,deadline,check_session,cancelled)
                if source.get('version_source'):
                    from .inputs import _fingerprint
                    if _fingerprint(Path(source['path']).stat())!=source['fingerprint']:
                        raise WorkbenchError('source_changed',409)
            else:
                root = store.root/'tmp'
                root.mkdir(exist_ok=True)
                with tempfile.TemporaryDirectory(dir=root,prefix='frame-query-') as directory:
                    await _export_trace(prepared,Path(directory)/'frame.ftrace',deadline,check_session,cancelled,
                                        prepare=dispatch.prepare)
            cache[key] = selection['report_sha256'],prepared['source'],prepared['views']
        digest,source,views = cache[key]
        if selection['report_sha256']!=digest:
            raise WorkbenchError('artifact_changed',409)
        if source.get('version_source'):
            from .agent_trace_sources import version_frame_input
            await _run_query(dispatch,lambda:version_frame_input(store,authorize,job,selection['frame']),
                             deadline,check_session,cancelled)
        else:
            check_replay_access(store,authorize,job,source,cancelled.is_set)
        if not views:
            return dict(status='native_rejected',reason='原生查询未取得窗口证据。')
        if window:
            from .trace_window_sql import project_query
            if 'query_states' not in views:
                return dict(status='native_unavailable',reason='当前原生库未提供线程窗口明细，请更新原生库。')
            frame=selection['frame']
            scope=dict(window,side=frame['side'],vsync_id=frame['vsync_id'],source_id=frame['source_id'],
                       platform=views['platform'],source_format=views['source_format'],
                       frame_start_ns=frame['start_ns'],frame_end_ns=frame['end_ns'])
            if peer_tid is not None:scope['peer_thread_id']=peer_tid
            if view=='peer_rows':
                return views,scope,source
            result=await _run_query(dispatch,lambda: project_query(views,scope,source,sql,cancelled.is_set,peer,brief=brief),
                                    deadline,check_session,cancelled)
            if startup_context:
                result['startup']=views.get('query_startup') or dict(message='原生库未提供启动点位，请核对部署版本。')
            return result
        result = dict(source='Trace 原生快查',observation_id=identity,scheduler=views['scheduler'])
        if view!='scheduler':
            result['scope']='同名最内层调用的状态累计时间，包含在调度时间内，不能推断单次耗时。'
            if view=='context':
                result.update(window=views['window'],detail={k:views[k] for k in ('running','runnable','waiting')})
                if call_name:
                    key=call_name.casefold()
                    matches=[row for row in views['calls'] if key in row['name'].casefold()]
                    matches.sort(key=lambda row:(row['name'].casefold()!=key,-row['running_ns'],-row['runnable_ns'],row['name']))
                    result.update(matched_names=len(matches),calls=[
                        dict(name=_public_trace_answer(row['name'][:160],source),
                             **{k:row[k] for k in ('running_ns','runnable_ns','sleep_ns','blocked_ns')})
                        for row in matches[:5]])
                    result['scope']+=' 指定名称优先精确命中，最多返回五种调用，未命中只说明可见切片中未找到。'
            else:
                result['detail']=views[view]
        return result
    except sqlite3.OperationalError as error:
        if not window:
            raise
        logging.getLogger(__name__).warning('trace_access_failed job=%s sqlite=%s reason=%s',
                                            job['id'],sqlite3.sqlite_version,error,exc_info=True)
        return dict(status='trace_access_failed',message='工作台数据库无法核验 Trace 访问权限，未返回原始数据。')
    except (native_unit.NativeUnitRejected,native_unit.NativeUnitUnavailable) as error:
        if not window:
            raise
        logging.getLogger(__name__).exception('trace_native_failed job=%s format=%s',job['id'],fmt)
        if isinstance(error,native_unit.NativeUnitUnavailable):
            return dict(status='native_unavailable',message='原生库不可用，请检查工作台与原生库版本。')
        return dict(status='native_rejected',message=f'原生解析器未能读取 {fmt} 的指定窗口，未取得量测。')
    except (asyncio.TimeoutError,WorkbenchError) as error:
        if isinstance(error,WorkbenchError) and error.code!='codrax_timeout':
            if window and error.code in ('source_unavailable','codrax_trace_export_failed','version_content_changed',
                    'object_unavailable','provider_unavailable','snapshot_expired','capacity_exceeded',
                    'authentication_failed','rate_limited','timeout','empty_upload','upload_too_large'):
                from .agent_tool_calls import TRACE_FAILURES
                return dict(status=error.code,message=TRACE_FAILURES[error.code]+'，未取得窗口量测。')
            raise
        return dict(status='timeout',reason='本轮查询超时，仅依据已取得的证据作答。')
    finally:
        if resources is not None:
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(resources.close)
