"""Review a verified seed against up to two callbacks selected by the published report."""
from pathlib import Path
import json
import re
from decimal import Decimal

from .contracts import WorkbenchError
from ..vnext.frame_issue_receipt import KIND, validate_receipt


def chat_command(message):
    prefix = r'(?:自动)?复[判查]调度等待'
    if not re.match(prefix,message):
        return None
    match = re.fullmatch(prefix+r'(?:\s*([0-9]{1,6}(?:\.[0-9]{1,6})?)\s*(?:ms|毫秒))?'
        r'(?:[，,\s]+vsync\s*(?:ID)?\s*(\d{1,19}))?'
        r'(?:[，,\s]+范围\s*\[\s*(\d{1,19})\s*[,，]\s*(\d{1,19})\s*\)\s*ns)?[。\s]*',message,re.I)
    if not match or Decimal(match[1] or '4')<=0 or match[3] and not 0<=int(match[3])<int(match[4])<2**63:
        raise WorkbenchError('invalid_replay_command',message='输入“复判调度等待”即可按 4 ms 自动选帧，也可指定阈值、vsync ID 或候选时间范围。')
    return dict(threshold_ns=int(Decimal(match[1] or '4')*1_000_000), vsync_id=int(match[2]) if match[2] else None,
                bounds=(int(match[3]),int(match[4])) if match[3] else None)


def seed_request(prepared, threshold_ns):
    frame, source = prepared['frame'], prepared['source']
    callback = frame.get('callback') or {}
    platform = prepared.get('frame_platform') or callback.get('platform')
    if platform in ('auto', None):
        platform = callback.get('platform')
    if not callback or frame.get('vsync_id') is None or not platform:
        raise WorkbenchError('callback_unavailable', 409, message='已有报告缺少真实帧回调边界或平台，当前证据不足。')
    anchor = dict(frame_id=frame['vsync_id'], tid=frame['thread_id'],
                  start_ns=callback['start_ns'], end_ns=callback['end_ns'])
    return dict(schema='workbench-frame/1', investigation_id=frame['observation_id'],
        replay_rule=dict(kind=KIND, threshold_ns=threshold_ns),
        target=dict(source_id=frame['source_id'], source_version=source['source_identity']['key'],
                    platform=platform, frame=anchor))


def read_receipt(path, request):
    try:
        receipt = json.loads(Path(path).read_text('utf-8-sig'))['workbench_frame']['replay']
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise WorkbenchError('replay_receipt_missing',502,message='codrax agent 未返回有效的种子帧复查凭据。') from error
    try:
        return validate_receipt(receipt,request)
    except ValueError as error:
        raise WorkbenchError('replay_receipt_invalid',502,message='codrax agent 的种子身份、证据或阈值与请求不一致。') from error


def report_seed_receipt(prepared, cancelled):
    request = prepared['replay_request']
    target = request['target']
    selection = prepared['replay_selection']
    frame = dict(target['frame'])
    frame['thread_id'] = frame.pop('tid')
    seed = dict(frame,**{key:target[key] for key in ('source_id','source_version','platform')})
    receipt = dict(schema='frame-issue-replay/1',seed=seed,status='insufficient',**request['replay_rule'])
    measured, ref = selection.get('seed_measured_ns'),selection.get('seed_evidence_ref')
    if selection.get('source_integrity_status') not in ('complete','not_reported'):
        receipt['reason'] = '原采集完整性未知或已记录丢失。'
    elif measured is None or not ref:
        receipt['reason'] = '报告缺少完整覆盖种子回调的主线程 Runnable 实测或相应证据引用。'
    else:
        frame['measured_ns'] = measured
        source = dict(source_id=seed['source_id'],side=prepared['frame']['side'],platform=seed['platform'])
        sample = dict(**request['replay_rule'],frames=[frame],evidence_input='saved_callback_measurement',
                      source_integrity_status=selection['source_integrity_status'])
        result = _measure_sample(source,sample,frame['start_ns'],frame['end_ns'],cancelled)
        if result['status']=='insufficient':
            receipt['reason']=result.get('reason','原生核验未取得完整的回调测量。')
        else:
            receipt.update(status=result['status'],measured_ns=result['measured_ns'],
                evidence_ref=f"{seed['source_id']}@{seed['source_version']}#report_sha256={prepared['report']['sha256']},fact={ref}",
                evidence_input=sample['evidence_input'])
    return validate_receipt(receipt,request)


def has_replay_history(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='frame_issue_replays'").fetchone() is not None


def saved_receipt(store, owner, job_id, prepared):
    request = prepared['replay_request']
    target = request['target']
    anchor = target['frame']
    source = prepared['source']
    selection = prepared['replay_selection']
    fallback = (None,None,None)
    with store.db() as db:
        if not has_replay_history(db):
            return fallback
        rows = db.execute("SELECT id,receipt,result "
            "FROM frame_issue_replays WHERE owner=? AND job_id=? AND observation_id=? "
            "AND report_sha256=? AND json_extract(receipt,'$.kind')=? AND json_extract(receipt,'$.threshold_ns')=? "
            "AND json_extract(receipt,'$.seed.source_id')=? AND json_extract(receipt,'$.seed.frame_id')=? "
            "AND json_extract(receipt,'$.seed.thread_id')=? "
            "AND json_extract(receipt,'$.seed.source_version')=? AND json_extract(receipt,'$.seed.platform')=? "
            "AND json_extract(receipt,'$.seed.start_ns')=? AND json_extract(receipt,'$.seed.end_ns')=? ORDER BY rowid DESC",
            (owner,job_id,prepared['frame']['observation_id'],prepared['report']['sha256'],request['replay_rule']['kind'],
             request['replay_rule']['threshold_ns'],target['source_id'],anchor['frame_id'],anchor['tid'],
             target['source_version'],target['platform'],anchor['start_ns'],anchor['end_ns']))
        registered_fingerprint = None
        for row in rows:
            data = json.loads(row['result'] or '{}')
            if data.get('asset_id')!=source['asset_id'] or data.get('source_identity')!=source['source_identity']:
                continue
            fingerprint = data.get('source_fingerprint')
            if 'source_fingerprint' not in data:
                # Early records identify the registered asset but predate per-replay fingerprints.
                if registered_fingerprint is None:
                    entry = db.execute("SELECT json_extract(e.value,'$.fingerprint') FROM datasets d, "
                        "json_each(d.manifest,'$.entries') e WHERE d.id=? AND json_extract(e.value,'$.asset_id')=? "
                        "AND json_extract(e.value,'$.sha256')=?",
                        (source['dataset_id'],source['asset_id'],target['source_version'])).fetchone()
                    registered_fingerprint = json.loads(entry[0]) if entry and entry[0] else []
                fingerprint = registered_fingerprint
            if fingerprint!=source['fingerprint']:
                continue
            receipt = validate_receipt(json.loads(row['receipt']),request)
            batch = data.get('batch')
            if not batch or batch.get('schema')!='workbench-frame-sample/1':
                batch = None
            if fallback[0] is None:
                fallback = (receipt,batch,None)
            if receipt['status']=='confirmed' and batch and _complete_selection(batch,selection):
                return receipt,batch,row['id']
    return fallback


def _complete_selection(batch, selection):
    rows = batch['frames']
    if (batch['selection_reason']!=selection['reason'] or len(rows)!=len(selection['frames'])
            or batch['insufficient'] or batch['confirmed']!=sum(r['status']=='confirmed' for r in rows)
            or batch['excluded']!=len(rows)-batch['confirmed']):
        return False
    for row,frame in zip(rows,selection['frames']):
        if row['status'] not in ('confirmed','excluded'):
            return False
        # A clip fills these two initially empty report fields when the original review succeeds.
        for key,value in frame.items():
            if key in ('measured_ns','evidence_ref') and value is None and row.get('evidence_input')=='exported_clip':
                continue
            if row.get(key)!=value:
                return False
    return True


async def finish_scan(store, check_session, authorize, dispatch, job, prepared, receipt):
    import asyncio
    from threading import Event
    import anyio
    cancelled = Event()
    scan = asyncio.create_task(dispatch.prepare(lambda:scan_and_reply(store, check_session, authorize,
        job, prepared, receipt, cancelled.is_set), None, check_session, cancelled.is_set))
    try:
        details = await asyncio.shield(scan)
        return dict(prepared['reference_result'],provider='codrax',**details)
    finally:
        cancelled.set()
        with anyio.CancelScope(shield=True):
            await asyncio.gather(scan,return_exceptions=True)


def bind_previous(prepared, previous):
    candidates = prepared['replay_selection']['frames']
    for frame in candidates:
        cached = next((row for row in previous if all(row.get(k)==frame.get(k) for k in
            ('observation_id','frame_id','thread_id','start_ns','end_ns','source_id','platform','source_integrity_status'))),None)
        if cached and cached['status'] in ('confirmed','excluded'):
            frame['previous_measurement'] = {key:cached[key] for key in (
                'status','measured_ns','covered_ns','runnable_intervals_ns','callback_clip_lines','callback',
                'clip_start_ns','clip_end_ns','evidence_input','evidence_ref') if key in cached}




def clip_bounds(frame):
    begin,end = max(0,frame['start_ns']-200_000_000),frame['end_ns']+200_000_000
    return (begin,end) if end-begin<=1_000_000_000 else None


def needs_candidate_clip(frame):
    return (not frame.get('previous_measurement') and frame.get('measured_ns') is None
            and frame.get('source_integrity_status') in ('complete','not_reported') and clip_bounds(frame) is not None)


def clip_plan(prepared, directory, include_seed):
    """Plan exports in this request's temporary directory; reuse clips that already enclose a callback."""
    windows = []
    sample_clips = prepared.setdefault('sample_clips',{})
    if include_seed:
        bounds = clip_bounds(prepared['replay_request']['target']['frame'])
        if bounds is None:
            raise WorkbenchError('replay_seed_window_too_large',409,message='种子回调所需裁片超过 1 秒预算。')
        windows.append((directory/'frame-context.ftrace',*bounds))
    for i,frame in enumerate(prepared['replay_selection']['frames']):
        observation = frame['observation_id']
        if observation in sample_clips or not needs_candidate_clip(frame):
            continue
        clip = next((w for w in (*windows,*sample_clips.values())
                     if w[1]<=frame['start_ns'] and frame['end_ns']<w[2]),None)
        if clip is None:
            clip = (directory/f'candidate-{i}.ftrace',*clip_bounds(frame))
            windows.append(clip)
        sample_clips[observation] = clip
    return windows


def _measure_sample(source, sample, begin, end, cancelled):
    from .. import native_unit
    result = native_unit.execute(dict(schema='native-summary-frame-scan-request/1',source=source,
        configuration=dict(frame_platform=source['platform']),start_ns=begin,end_ns=end,thread_id=0,
        frame_issue_sample=sample),cancelled=cancelled)
    if result.get('schema')!='native-frame-issue-sample/1':
        raise WorkbenchError('replay_native_version',503,message='请部署支持按已选帧复查的原生库。')
    measured, = result['frames']
    if any(measured.get(k)!=v for k,v in sample['frames'][0].items() if k!='measured_ns'):
        raise WorkbenchError('replay_frame_mismatch',409,message='原生返回的回调身份与已选帧不一致。')
    return measured


def review_samples(prepared, receipt, cancelled):
    selection = prepared['replay_selection']
    rows = []
    platform = receipt['seed']['platform']
    for frame in selection['frames']:
        cached = frame.get('previous_measurement')
        row = {k:v for k,v in frame.items() if k!='previous_measurement'}
        if cached:
            rows.append(dict(row,**cached,reused=True))
            continue
        anchor = {k:frame[k] for k in ('frame_id','thread_id','start_ns','end_ns')}
        source = dict(source_id=frame['source_id'],side=frame['side'],platform=platform,frame_platform=platform)
        sample = dict(kind=receipt['kind'],threshold_ns=receipt['threshold_ns'],frames=[anchor],
                      source_integrity_status=frame.get('source_integrity_status'))
        begin,end = frame['start_ns'],frame['end_ns']
        clip = prepared.get('sample_clips',{}).get(frame['observation_id'])
        if frame.get('measured_ns') is not None:
            sample['evidence_input'] = 'saved_callback_measurement'
            anchor['measured_ns'] = frame['measured_ns']
        elif clip and clip[0] in prepared.get('complete_clips',()) and sample['source_integrity_status'] in ('complete','not_reported'):
            path,begin,end = clip
            source.update(path=str(path),format='text_ftrace')
            sample['evidence_input'] = 'exported_clip'
            row.update(clip_start_ns=begin,clip_end_ns=end,evidence_ref=(
                f"{frame['source_id']}@{receipt['seed']['source_version']}#frame_id={frame['frame_id']},"
                f"tid={frame['thread_id']},window_ns={frame['start_ns']}-{frame['end_ns']},main.runnable"))
        else:
            reason = ('原采集缺少完整性依据或记录了丢失'
                      if frame.get('source_integrity_status') not in ('complete','not_reported')
                      else '已有报告缺少完整的回调测量，限定窗口内也没有完整裁片')
            rows.append(dict(row,status='insufficient',reason=reason))
            continue
        measured = _measure_sample(source,sample,begin,end,cancelled)
        rows.append(dict(row,**measured,evidence_input=sample['evidence_input']))
    return dict(schema='workbench-frame-sample/1',frames=rows,selection_reason=selection['reason'],
                **{status:sum(r['status']==status for r in rows) for status in ('confirmed','excluded','insufficient')})


def summary(receipt, batch):
    seed = receipt['seed']
    text = (f"种子帧 {seed['frame_id']} · TID {seed['thread_id']} · 回调 [{seed['start_ns']}, {seed['end_ns']}) ns。"
            f"判据为帧线程累计 Runnable 等待 ≥ {receipt['threshold_ns']/1e6:g} ms。")
    if receipt['status']=='insufficient':
        return text+' 种子证据不足（'+receipt.get('reason','未提供原因')+'），无法统计其他帧。'
    text += f" 种子实测 {receipt['measured_ns']/1e6:g} ms。"
    if batch is None:
        return text+' 种子低于阈值，本次没有可推广的阳性发现。'
    total = len(batch['frames'])
    if not total:
        return text+'\n\n'+(batch['selection_reason'] or '同操作的预分析记录缺少合适的复查帧。')
    text += (f"\n\n自动复查了 {total} 个样本（种子另计）。其中确认达到阈值 {batch['confirmed']} 帧，"
             f"低于阈值 {batch['excluded']} 帧，证据不足 {batch['insufficient']} 帧。")
    for frame in batch['frames']:
        role='相似帧' if frame['role']=='similar' else '对照帧'
        if frame['status']=='insufficient':
            reason=frame.get('reason','')
            outcome='证据不足（'+{
                'scheduler_coverage_incomplete':'回调内调度状态未覆盖全窗',
                'closed_anchor_not_found':'裁片中未核实完整回调',
                'trace_capture_integrity_incomplete':'原采集或裁片有丢失记录',
                'source_integrity_unavailable':'原采集完整性未知',
                'ambiguous_closed_anchor':'闭合回调身份有歧义'}.get(reason,reason)+'）'
        else:
            outcome=f"回调内实测 {frame['measured_ns']/1e6:g} ms，"+('达到阈值' if frame['status']=='confirmed' else '低于阈值')
        text+=f"\n- {role} {frame['frame_id']}：{frame['selection_reason']}（报告窗口 Runnable {frame['rank_runnable_ns']/1e6:g} ms）。{outcome}。"
    return text


def check_replay_access(store, authorize, job, source, cancelled):
    from .inputs import _fingerprint
    authorize(job['project_id'],'report.read')
    with store.db() as db:
        asset = db.execute('SELECT project_id FROM assets WHERE id=? AND available=1',(source['asset_id'],)).fetchone()
    if not asset:
        raise WorkbenchError('source_unavailable',409)
    authorize(asset['project_id'],'raw_trace.read')
    if _fingerprint(Path(source['path']).stat())!=source['fingerprint']:
        raise WorkbenchError('source_changed',409)
    if cancelled():
        raise WorkbenchError('cancelled',409)


def replay_reply(receipt,batch,replay_id=None,*,selection_scope=None):
    evidence = dict(receipt={key:receipt[key] for key in ('schema','kind','threshold_ns','seed',
        'status','measured_ns','evidence_ref','evidence_input','reason') if key in receipt},batch=None)
    if batch is not None:
        selected_fields = ('observation_id','frame_id','thread_id','start_ns','end_ns','source_id','side','platform',
            'role','selection_reason','rank_start_ns','rank_end_ns','rank_runnable_ns','source_integrity_status',
            'status','measured_ns','covered_ns','evidence_input','evidence_ref','reason')
        evidence['batch'] = {key:batch[key] for key in ('schema','selection_reason','confirmed','excluded','insufficient')}
        evidence['batch']['frames'] = [{key:frame[key] for key in selected_fields if key in frame} for frame in batch['frames']]
    result = dict(reply=summary(receipt,batch),replay_evidence=evidence)
    if selection_scope:
        evidence['selection_scope'] = selection_scope
        result['reply'] += '\n\n'+selection_scope
    if replay_id:
        result['reply'] += f"\n\n证据记录 {replay_id}。"
        result['replay_id'] = replay_id
    return result


def scan_and_reply(store, check_session, authorize, job, prepared, receipt, cancelled):
    source = prepared['source']
    check_session()
    check_replay_access(store,authorize,job,source,cancelled)
    batch = None
    if receipt['status']=='confirmed':
        batch = review_samples(prepared,receipt,cancelled)
        check_replay_access(store,authorize,job,source,cancelled)
    check_session()
    return replay_reply(receipt,batch,selection_scope=prepared['replay_selection'].get('selection_scope'))
