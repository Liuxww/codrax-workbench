"""Rank saved main-thread measurements. Only a verified callback total can be replayed directly."""
import json
import math

from ..vnext.workbench_frame_handoff import STATES, _anchor
from ..vnext.result_store import ResultReader, ResultReadBudgetExceeded
from .agent_queries import MAX_REPORT_BYTES
from .contracts import WorkbenchError


MAX_SEEDS=16
MAX_OPERATION_ROWS=24


def prepare(db, path, filters, bounds, eligible_sources, first_ordinal, cancelled, charge_read=None, resume_sql=lambda:None):
    """Project a bounded shortlist into connection-local RAM; the published main DB is immutable."""
    db.execute('CREATE TEMP TABLE frame_callbacks(ordinal INTEGER PRIMARY KEY,start_ns INTEGER,end_ns INTEGER,'
               'platform TEXT,operation_start_us INTEGER,operation_end_us INTEGER)')
    db.execute('CREATE TEMP TABLE replay_hints(ordinal INTEGER PRIMARY KEY,operation_key TEXT,runnable_ns INTEGER,'
               'other_ns INTEGER,hint_ref TEXT,measured_ns INTEGER,integrity TEXT)')
    if 'observation_id' not in filters and not eligible_sources:
        return -1,''
    if not path:
        raise ResultReadBudgetExceeded('报告没有可定点读取的已保存分析结果。')
    reader=ResultReader(path,max_indexed_bytes=MAX_REPORT_BYTES,charge_read=charge_read)
    if reader.index_start is None or 'findings' not in reader._record_index():
        raise ResultReadBudgetExceeded('旧分析结果缺少按帧读取的字节位置，本次未逐帧扫描。')
    integrity={}
    for source in reader.iter_source_headers(include_trace_integrity=True):
        key=(source.get('source_id'),source.get('side') or '')
        if integrity.get(key)!='loss_observed' and source.get('trace_integrity_status'):
            integrity[key]=source['trace_integrity_status']
    resume_sql()
    seen=set()
    notes=[]
    def load(records):
        for ordinal,observation,vsync in records:
            if ordinal in seen:continue
            if cancelled():raise WorkbenchError('cancelled',409)
            seen.add(ordinal)
            position=ordinal-first_ordinal
            if not 0<=position<len(reader.frame_reader()._record_index()['findings']):
                raise WorkbenchError('artifact_changed',409)
            try:
                row=reader.finding_at(position,result_fields=('frame_display_states_ns','frame_display_unknown_ns',
                      'trace_integrity'),evidence_paths={('frame_card','target','summary_context','events')})
            except ResultReadBudgetExceeded as error:
                if str(error) not in notes:notes.append(str(error))
                continue
            resume_sql()
            if row.get('observation_id')!=observation:
                raise WorkbenchError('artifact_changed',409)
            card=row.get('frame_card') or {}
            target=card.get('target') or {}
            scope=dict(row.get('scope') or {})
            if target.get('platform'):scope['platform']=target['platform']
            if card.get('atom_scene_operation'):scope['operation_name']=card['atom_scene_operation']
            callback=_anchor(dict(row,scope=scope,vsync_id=vsync))
            if callback is None and scope.get('platform') in ('aosp','android','guest'):
                events=(target.get('summary_context') or {}).get('events') or ()
                windows={(e['start_ns'],e['end_ns']) for e in events if e.get('kind')=='frame'
                    and e.get('thread_id')==row.get('thread_id') and e.get('name')==f'Choreographer#doFrame {vsync}'
                    and type(e.get('start_ns')) is int and type(e.get('end_ns')) is int and 0<=e['start_ns']<e['end_ns']}
                if len(windows)==1:
                    lo,hi=windows.pop()
                    callback=dict(start_ns=lo,end_ns=hi)
            if callback:
                db.execute('INSERT INTO temp.frame_callbacks VALUES(?,?,?,?,?,?)',(ordinal,callback['start_ns'],
                    callback['end_ns'],scope.get('platform'),scope.get('operation_start_us'),scope.get('operation_end_us')))
                source=row.get('source_id')
                add(db,ordinal,row,callback,scope,integrity.get((source,row.get('side')),integrity.get((source,''))))
    base='SELECT e.ordinal,e.observation_id,e.vsync_id FROM entries e WHERE e.vsync_id IS NOT NULL AND e.thread_id>0 '
    if 'observation_id' in filters:
        seeds=db.execute(base+'AND e.observation_id=? LIMIT 2',(filters['observation_id'],)).fetchall()
        if len(seeds)!=1:return -1,''
        load(seeds)
        seed=seeds[0][0]
    else:
        coarse=' AND e.end_ns>? AND e.start_ns<?' if bounds else ''
        seeds=db.execute(base+'AND '+AUTHORIZED_SOURCE+coarse+
            " ORDER BY (e.end_ns-e.start_ns) DESC,(e.side='target') DESC,e.observation_id,e.ordinal LIMIT ?",
            (json.dumps(eligible_sources),*bounds,MAX_SEEDS+1)).fetchall()
        if len(seeds)>MAX_SEEDS:
            notes.append(f'种子候选限于报告窗最长的 {MAX_SEEDS} 条授权预分析记录。')
        load(seeds[:MAX_SEEDS])
        seed=seed_ordinal(db,filters['replay_threshold_ns'],bounds,eligible_sources)
    location=db.execute('SELECT e.source_id,e.side,e.thread_id,e.application,e.start_ns,c.operation_start_us,c.operation_end_us '
        'FROM entries e JOIN temp.frame_callbacks c USING(ordinal) WHERE e.ordinal=?',(seed,)).fetchone()
    if location and all(type(x) is int for x in location[-2:]):
        lo,hi=(x*1000 for x in location[-2:])
        if bounds:lo,hi=max(lo,bounds[0]),min(hi,bounds[1])
        peers=db.execute(base+'AND e.source_id=? AND e.side=? AND e.thread_id=? AND e.application=? '
            'AND e.end_ns>? AND e.start_ns<? ORDER BY abs(e.start_ns-?),e.ordinal LIMIT ?',
            (*location[:4],lo,hi,location[4],MAX_OPERATION_ROWS+1)).fetchall()
        if len(peers)>MAX_OPERATION_ROWS:
            notes.append(f'同操作候选限于时间上最接近种子的 {MAX_OPERATION_ROWS} 条授权预分析记录。')
            allowed=[seed,*(p[0] for p in peers[:MAX_OPERATION_ROWS])]
            db.execute('DELETE FROM temp.replay_hints WHERE ordinal NOT IN (SELECT value FROM json_each(?))',
                       (json.dumps(allowed),))
        load(peers[:MAX_OPERATION_ROWS])
    return seed,''.join(notes)


def add(db, ordinal, row, callback, scope, source_integrity):
    start, end = row.get('start_ns'), row.get('end_ns')
    if type(start) is not int or type(end) is not int or end <= start:
        return
    operation = None
    lo, hi = scope.get('operation_start_us'), scope.get('operation_end_us')
    if type(lo) is int and type(hi) is int and lo*1000<=callback['start_ns']<callback['end_ns']<=hi*1000:
        operation = json.dumps([lo, hi, *(scope.get(k) for k in ('test_case_execution_id','operation_name',
            'operation_index','application_environment','report_platform')), row.get('metric_kind')],ensure_ascii=False)
    raw = row.get('result') or {}
    card = row.get('frame_card') or {}
    tracks = ((card.get('trace_evidence') or {}).get('target') or {}).get('tracks') or ()
    reports = [source_integrity, (raw.get('trace_integrity') or {}).get('status')]
    reports.extend(((t.get('coverage') or {}).get('trace_integrity') or {}).get('status') for t in tracks
                   if t.get('kind')=='state' and t.get('thread_id')==row['thread_id'])
    integrity = 'loss_observed' if 'loss_observed' in reports else next((s for s in reports if s in ('complete','not_reported')),None)
    saved = (row.get('workbench_main_states') or {}).get('target') or {}
    field = 'workbench_main_states/target/main_states_ns'
    if not saved.get('main_states_ns'):
        saved = row.get('frame_metrics') or {}
        field = 'frame_metrics/main_states_ns'
    states = saved.get('main_states_ns')
    unknown = saved.get('main_unknown_ns')
    if not states:
        states = raw.get('frame_display_states_ns') or {}
        unknown = raw.get('frame_display_unknown_ns')
        field = 'result/frame_display_states_ns'
    measured = None
    ref=None
    if type(states.get('runnable')) is int and all(type(v) is int and 0<=v<2**63 for v in states.values()):
        ref=row['observation_id']+'#'+field+'/runnable'
        if (integrity in ('not_reported','complete') and type(unknown) is int and unknown==0 and set(states)==set(STATES)
                and sum(states.values())==end-start and (start,end)==(callback['start_ns'],callback['end_ns'])):
            measured=states['runnable']
    else:
        view = card.get('target') or row.get('frame_metrics') or {}
        states = {}
        for thread_index, thread in enumerate(view.get('scheduler_threads') or ()):
            if (view.get('scheduler_accounting')!='main_thread_time' or thread.get('role')!='main'
                    or thread.get('thread_id')!=row['thread_id'] or thread.get('available') is not True):
                continue
            for metric_index, metric in enumerate(thread.get('metrics') or ()):
                value = metric.get('value')
                if (metric.get('name') in STATES and metric.get('unit','').strip()=='ms'
                        and type(value) in (int,float) and math.isfinite(value) and 0<=value<(2**63-1)/1e6):
                    states[metric['name']] = round(value*1e6)
                    if metric['name']=='runnable':
                        field='frame_card/target' if card.get('target') else 'frame_metrics'
                        ref=f"{row['observation_id']}#{field}/scheduler_threads/{thread_index}/metrics/{metric_index}/value"
            break
    db.execute('INSERT INTO replay_hints VALUES(?,?,?,?,?,?,?)', (ordinal,operation,states.get('runnable'),
        max((states[k] for k in STATES if k!='runnable' and k in states),default=None),ref,measured,integrity))


AUTHORIZED_SOURCE = ("EXISTS (SELECT 1 FROM source_catalog s WHERE s.source_id=e.source_id "
    "AND (s.side=e.side OR (s.side='' AND NOT EXISTS (SELECT 1 FROM source_catalog x WHERE x.source_id=e.source_id AND x.side=e.side))) "
    "AND s.ambiguous=0 AND s.identity_kind IS NOT NULL AND (s.sha256,e.side) IN "
    "(SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]') FROM json_each(?)))")


def seed_ordinal(db, threshold, bounds, eligible_sources):
    if not eligible_sources:
        return -1
    cond = ' AND c.start_ns>=? AND c.end_ns<=?' if bounds else ''
    found = db.execute('SELECT e.ordinal FROM replay_hints h JOIN entries e USING(ordinal) JOIN frame_callbacks c USING(ordinal) '
        "WHERE h.runnable_ns>=? AND h.operation_key IS NOT NULL AND e.application<>'' AND c.platform IS NOT NULL "
        "AND h.integrity IN ('complete','not_reported') AND "+AUTHORIZED_SOURCE+cond+
        " ORDER BY h.runnable_ns DESC,(h.measured_ns IS NOT NULL) DESC,(e.side='target') DESC,e.observation_id,e.ordinal LIMIT 1",
        (threshold,json.dumps(eligible_sources),*bounds)).fetchone()
    return found[0] if found else -1


def select(db, seed_ordinal, threshold, bounds):
    columns = ('observation_id','frame_id','thread_id','start_ns','end_ns','source_id','side','platform','rank_start_ns',
        'rank_end_ns','rank_runnable_ns','measured_ns','rank_evidence_ref','other_ns','application','operation_key',
        'source_integrity_status')
    query = ('SELECT e.observation_id,e.vsync_id,e.thread_id,c.start_ns,c.end_ns,e.source_id,e.side,c.platform,'
        'e.start_ns,e.end_ns,h.runnable_ns,h.measured_ns,h.hint_ref,h.other_ns,e.application,h.operation_key,h.integrity'
        ' FROM entries e JOIN frame_callbacks c USING(ordinal) JOIN replay_hints h USING(ordinal) WHERE ')
    row = db.execute(query+'e.ordinal=?',(seed_ordinal,)).fetchone()
    seed = dict(zip(columns,row)) if row else {}
    selection = dict(status='ready',frames=[],source_integrity_status=seed.get('source_integrity_status'),reason='',
        seed_measured_ns=seed.get('measured_ns'),seed_evidence_ref=seed.get('rank_evidence_ref') if seed.get('measured_ns') is not None else None)
    if not seed.get('operation_key') or not seed.get('application') or not seed.get('platform'):
        selection.update(status='unavailable',reason='种子缺少操作边界、应用或平台身份，无法匹配同操作候选。')
        return selection
    where = ('e.source_id=? AND e.side=? AND e.application=? AND e.thread_id=? AND c.platform=? AND h.operation_key=? '
             'AND (e.vsync_id,c.start_ns,c.end_ns)<>(?,?,?)')
    params = [seed[k] for k in ('source_id','side','application','thread_id','platform','operation_key','frame_id','start_ns','end_ns')]
    if bounds:
        where+=' AND c.start_ns>=? AND c.end_ns<=?'
        params.extend(bounds)
    for role in ('similar','contrast'):
        if role=='similar':
            clause=' AND h.runnable_ns>0 AND (h.measured_ns IS NULL OR h.measured_ns>=?) ORDER BY h.runnable_ns DESC,'
            args=[threshold]
        else:
            clause=(' AND h.runnable_ns<? AND h.other_ns>h.runnable_ns '
                    'ORDER BY abs((e.end_ns-e.start_ns)-?),h.runnable_ns,')
            args=[threshold,seed['rank_end_ns']-seed['rank_start_ns']]
        row=db.execute(query+where+clause+'e.observation_id,e.ordinal LIMIT 1',params+args).fetchone()
        if row is None:
            continue
        frame=dict(zip(columns,row),role=role)
        frame.pop('operation_key')
        frame['evidence_ref']=frame['rank_evidence_ref'] if frame['measured_ns'] is not None else None
        frame['selection_reason']=('同操作候选中预分析主线程 Runnable 时长最高'
            if role=='similar' else '预分析主线程 Runnable 低于阈值、其他状态耗时更长，优先选报告窗时长接近种子的候选')
        selection['frames'].append(frame)
        where+=' AND (e.vsync_id,c.start_ns,c.end_ns)<>(?,?,?)'
        params.extend(frame[k] for k in ('frame_id','start_ns','end_ns'))
    if not selection['frames']:
        selection['reason']='已有预分析未保存符合条件的其他帧及其主线程调度线索。'
    return selection
