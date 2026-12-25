"""Read-only SQLite projections of one native thread/window receipt."""
import sqlite3
import time
from contextlib import closing

from .codrax_inquiry import _public_trace_answer
from .frame_lock_answer import _milliseconds


def select_rows(data, sql, cancelled, baseline=None, *, brief=None):
    # No attached files, extension loading, PRAGMAs, writes or recursive queries.
    functions = {'abs','avg','coalesce','count','ifnull','instr','lag','lead','length','like',
                 'glob','lower','max','min','nullif','rank','dense_rank','round','row_number',
                 'substr','sum','total','upper','first_value','last_value'}
    read_table = False
    def allow(op, table, column, database, trigger):
        nonlocal read_table
        if op == sqlite3.SQLITE_READ and table.removeprefix('baseline_') in (
                'threads','states','peer_states','slices','thread_slices','calls','spans','wakes','cpu_runs','fences',
                'counters','preemptions','cpu_supply','cpu_model','wait_causes'):
            read_table = True
            return sqlite3.SQLITE_OK
        if op == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if op == sqlite3.SQLITE_FUNCTION and column in functions:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('PRAGMA temp_store=MEMORY')
        for prefix,facts in (('',data),('baseline_',baseline)):
            if facts is None:
                continue
            db.executescript(f"""
                CREATE TABLE {prefix}threads(tid,pid,name);
                CREATE TABLE {prefix}states(start_ns,end_ns,state,cpu);
                CREATE TABLE {prefix}slices(name,start_ns,end_ns,clipped);
                CREATE TABLE {prefix}calls(name,running_ns,runnable_ns,sleep_ns,blocked_ns);
                CREATE TABLE {prefix}spans(name,state,start_ns,end_ns);
                CREATE TABLE {prefix}wakes(start_ns,end_ns,waker_tid,waker_name,state);
            """)
            db.executemany(f'INSERT INTO {prefix}threads VALUES(?,?,?)',facts['query_threads'])
            if 'query_cpu_runs' in facts:
                db.execute(f'CREATE TABLE {prefix}cpu_runs(tid,cpu,start_ns,end_ns)')
                db.executemany(f'INSERT INTO {prefix}cpu_runs VALUES(?,?,?,?)',facts['query_cpu_runs'])
            if 'query_preemptions' in facts:
                db.execute(f'CREATE TABLE {prefix}preemptions(ts_ns,cpu,prev_tid,next_tid)')
                db.executemany(f'INSERT INTO {prefix}preemptions VALUES(?,?,?,?)',facts['query_preemptions'])
            if 'query_fences' in facts:
                db.execute(f'CREATE TABLE {prefix}fences(ts_ns,tid,cpu,event,driver,context TEXT,seqno TEXT)')
                db.executemany(f'INSERT INTO {prefix}fences VALUES(?,?,?,?,?,?,?)',facts['query_fences'])
            if 'query_counters' in facts:
                db.execute(f'CREATE TABLE {prefix}counters(ts_ns,tid,name,value TEXT)')
                db.executemany(f'INSERT INTO {prefix}counters VALUES(?,?,?,?)',facts['query_counters'])
            if 'query_cpu_supply' in facts:
                db.execute(f'CREATE TABLE {prefix}cpu_supply(start_ns,end_ns,cpu,frequency,cap,reference,basis,compute_scale)')
                db.executemany(f'INSERT INTO {prefix}cpu_supply VALUES(?,?,?,?,?,?,?,?)',facts['query_cpu_supply'])
                db.execute(f'CREATE TABLE {prefix}cpu_model(running_ns,covered_ns,frequency_loss_ns,cluster_loss_ns,combined_loss_ns)')
                db.execute(f'INSERT INTO {prefix}cpu_model VALUES(?,?,?,?,?)',facts['query_cpu_model'])
            if 'query_wait_causes' in facts:
                db.execute(f'CREATE TABLE {prefix}wait_causes(start_ns,end_ns,io_wait,caller)')
                db.executemany(f'INSERT INTO {prefix}wait_causes VALUES(?,?,?,?)',facts['query_wait_causes'])
            kinds = {1:'running',2:'runnable',3:'sleep',4:'blocked',5:'iowait'}
            if 'query_peer_states' in facts:
                db.execute('CREATE TABLE peer_states(start_ns,end_ns,state,cpu)')
                db.executemany('INSERT INTO peer_states VALUES(?,?,?,?)',
                               ((a,b,kinds.get(k,'unknown'),cpu) for a,b,k,cpu in facts['query_peer_states']))
            db.executemany(f'INSERT INTO {prefix}states VALUES(?,?,?,?)',
                           ((a,b,kinds.get(k,'unknown'),cpu) for a,b,k,cpu in facts['query_states']))
            db.executemany(f'INSERT INTO {prefix}slices VALUES(?,?,?,?)',facts['query_slices'])
            if 'query_thread_slices' in facts:
                db.execute(f'CREATE TABLE {prefix}thread_slices(name,start_ns,end_ns,clipped,tid)')
                db.executemany(f'INSERT INTO {prefix}thread_slices VALUES(?,?,?,?,?)',facts['query_thread_slices'])
            calls = facts['operation_state_slices']
            db.executemany(f'INSERT INTO {prefix}calls VALUES(:name,:running_ns,:runnable_ns,:sleep_ns,:blocked_ns)',calls)
            db.executemany(f'INSERT INTO {prefix}spans VALUES(?,?,?,?)',
                           ((r['name'],k[:-3],a,b) for r in calls for k,spans in r['intervals'].items() for a,b in spans))
            db.executemany(f'INSERT INTO {prefix}wakes VALUES(?,?,?,?,?)',
                           ((max(facts['start_ns'],r['start_ns']),r['end_ns'],r['waker_tid'],r['waker_name'],
                             kinds.get(r['state'],'unknown')) for r in facts['wakeup_observations']
                            if r['end_ns']>facts['start_ns']))
        db.execute('PRAGMA query_only=ON')
        # Python 3.10 has the authorizer and progress handler but no setlimit.
        legacy = not hasattr(db,'setlimit')
        if not legacy:
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16384)
            db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 16)
            db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 4096)
            db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 32)
        elif len(sql.encode('utf8'))>4096:
            raise sqlite3.OperationalError('查询超过 4096 字节，请精简 SQL。')
        db.set_authorizer(allow)
        stop = time.monotonic()+1
        db.set_progress_handler(lambda: cancelled() or time.monotonic()>=stop, 1000)
        cur = db.execute(sql)
        if not cur.description or not read_table:
            raise sqlite3.OperationalError('请使用一条查询窗口数据表的 SELECT')
        columns = [c[0] for c in cur.description]
        # SQL aliases don't convert units. Only the renderer converts durations.
        for column in columns:
            key=column.lower().strip()
            if key in ('ms','us','seconds') or key.endswith(('_ms','_us','_seconds','毫秒','微秒')):
                raise sqlite3.OperationalError('时长列请保留纳秒原值和 _ns 后缀，不做换算。'
                                               '直接选择 running_ns，计算差值可写 end_ns-start_ns AS duration_ns。')
        if legacy and len(columns)>16:
            raise sqlite3.OperationalError('查询最多返回 16 列。')
        rows=cur.fetchmany(31)
        if legacy and any(
                sum(len(v.encode('utf8')) if isinstance(v,str) else len(v) for v in row if isinstance(v,(str,bytes)))>16384
                for row in rows):
            raise sqlite3.OperationalError('单行结果超过 16 KiB，请缩小查询范围。')
        if brief is not None:
            # Re-measure from the native rows, never trust durations or aliases in model SQL.
            if 'name' in columns:
                names=[r[columns.index('name')] for r in rows[:30]]
                if names:
                    marks=','.join('?' for _ in names)
                    brief['calls']=dict(db.execute(
                        'SELECT name,max(end_ns-start_ns) FROM slices WHERE clipped=0 AND name IN ('+marks+') GROUP BY name',
                        names))
            # The model may have discovered the waker via trace_wakeup. Bind
            # the worker to this frame even if the SQL only requested calls.
            brief['wake']=db.execute('SELECT end_ns-start_ns,waker_tid FROM wakes ORDER BY end_ns-start_ns DESC,start_ns LIMIT 1').fetchone()
        return columns,rows


def project_query(data, window, source, sql, cancelled, peer=None, *, brief=False):
    tid,a,b = (window[k] for k in ('thread_id','start_ns','end_ns'))
    states = data['operation_scheduler']
    note = '（仅据可见记录）' if data.get('source_read_status')=='partial' or not data['complete'] else ''
    whole = (a,b)==(window['frame_start_ns'],window['frame_end_ns'])
    scope = '整帧' if whole else '自选区间'
    origin = f"VSync {window['vsync_id']}" if window.get('vsync_id') is not None else '启动窗口'
    header = f"{origin} · TID {tid} · {scope} [{a}, {b}) ns"
    if 'peer_thread_id' in window and 'query_peer_states' in data:
        covered=sum(y-x for x,y,kind,_ in data['query_peer_states'] if kind in (1,2,3,4,5))
        header+=f" · 同窗对端 TID {window['peer_thread_id']}（调度覆盖 {_milliseconds(covered)} / {_milliseconds(b-a)}）"
    io=sum(y-x for x,y,kind,_ in data['query_states'] if kind==5)
    if io:
        states=dict(states,iowait_ns=io,covered_ns=states['covered_ns']+io)
    if states['covered_ns']<b-a:
        note += f"（调度覆盖 {_milliseconds(states['covered_ns'])} / {_milliseconds(b-a)}，缺口未知）"
    labels = dict(running_ns='运行',runnable_ns='等 CPU',sleep_ns='睡眠',blocked_ns='阻塞')
    if io:labels['iowait_ns']='I/O 等待'
    result = dict(source='Trace 自选窗口',window=window,coverage_ns=states['covered_ns'])
    if brief and whole and not peer:
        result['brief']={}
    if states['covered_ns'] and not sql:
        result['scheduler'] = header+note+'\n'+'，'.join(
            label+' '+_milliseconds(states[key]) for key,label in labels.items())
        if states['covered_ns']==b-a:
            period=('整帧' if whole else '帧开头' if a==window['frame_start_ns'] else '所选窗口')
            result['running_excerpt']=f"{period} {_milliseconds(b-a)} 内实际运行 {_milliseconds(states['running_ns'])}"
    elif not states['covered_ns']:
        result['message']='此线程在该窗口没有可见调度，不能按零计算。可查 threads 核实 TID。'
    if not sql:
        return result
    try:
        columns,rows = select_rows(data,sql,cancelled,peer[0] if peer else None,brief=result.get('brief'))
    except (sqlite3.Error, sqlite3.Warning) as error:
        # Python 3.10 raises Warning for a multi-statement execute().
        return dict(result,status='invalid_query',message=str(error))
    clocks={key for key in columns if key in ('start_ns','end_ns','ts_ns') or key.endswith(('_start_ns','_end_ns','_ts_ns'))}
    def display(key, value):
        if isinstance(value,str) and len(value)>84:
            return value[:48]+'…'+value[-32:]
        if key.endswith('_ns') and key not in clocks and isinstance(value,(int,float)):
            return _milliseconds(value)
        return str(value)
    labels.update(start_ns='开始(ns)',end_ns='结束(ns)',wait_ns='等待',duration_ns='时长',
                  self_running_ns='自身 CPU',inclusive_running_ns='含下层 CPU',child_count='直接子调用数',
                  wake_count='该线程唤醒次数',total_wakes='总唤醒次数',waker_count='唤醒线程数',
                  call_count='调用次数',call_index='调用序号',children_running_ns='子调用合计 CPU',
                  waker_tid='唤醒者 TID',waker_name='唤醒线程',name='名称')
    lines = [header+note]
    if peer:
        facts,other,_ = peer
        labels.update(target_ns='目标',baseline_ns='基线',delta_ns='差值',t_n='目标次数',b_n='基线次数',
                      t_cut='目标有裁剪',b_cut='基线有裁剪')
        result['baseline_window']=other
        lines[0]='目标 '+lines[0]
        covered=facts['operation_scheduler']['covered_ns']+sum(y-x for x,y,k,_ in facts['query_states'] if k==5)
        total=other['end_ns']-other['start_ns']
        lines.append(f"确认基线 VSync {other['vsync_id']} · TID {other['thread_id']} · 整帧 "
                     f"[{other['start_ns']}, {other['end_ns']}) ns（调度覆盖 {_milliseconds(covered)} / {_milliseconds(total)}，仅据可见记录）")
    def cell(value):
        return value.replace('|',r'\|').replace('\n',' ')
    headers=[labels.get(k,k[:-3]+'(ns)' if k in clocks else k.removesuffix('_ns')) for k in columns]
    lines.append(' | '.join(map(cell,headers)))
    if rows and len(columns)>1:
        lines.append(' | '.join('---' for _ in columns))
    for row in rows[:30]:
        lines.append(' | '.join(cell(display(k,v)) for k,v in zip(columns,row)))
    if len(rows)>30:
        lines.append('仅展示前 30 行。')
    if 'cpu_model' in sql.lower() or 'cpu_supply' in sql.lower():
        lines.append('核簇算力为估算，损失只计频率覆盖的运行片段，不代表实际可节省的帧时长。')
    if not rows:
        lines.append('可见记录中没有命中。')
        result['scope_note']='未命中只说明所选窗口与条件下没有可见记录，不证明线程空闲或正在等某个对象。'
    elif 'clipped' in columns and any(row[columns.index('clipped')] for row in rows[:30]):
        lines.append('clipped=1 仅为窗口内片段。')
        if not whole:
            result['scope_note']='要取完整调用时保留 thread_id，省略时间参数重查整帧，在 SQL 用相交条件筛选。'
    result['selection'] = _public_trace_answer('\n'.join(lines),source)
    # A query can alias any expression. Bind each selectable wake to an
    # actual native event before projecting its duration and thread identity.
    if not peer and not brief and {'start_ns','end_ns','waker_tid'}<=set(columns):
        selected={(r[columns.index('start_ns')],r[columns.index('end_ns')],r[columns.index('waker_tid')])
                  for r in rows[:30]}
        details=[]
        for wake in data['wakeup_observations']:
            lo,hi,worker=max(a,wake['start_ns']),wake['end_ns'],wake['waker_tid']
            if hi<=lo or (lo,hi,worker) not in selected:continue
            state={3:'睡眠',4:'阻塞',5:'I/O 等待'}.get(wake['state'],'等待')
            name=_public_trace_answer(wake['waker_name'] or '',source)
            clipped='（起点已裁剪）' if lo!=wake['start_ns'] else ''
            details.append(f"{origin} · TID {tid} [{lo}, {hi}) ns {state} "
                           f"{_milliseconds(hi-lo)}{clipped}，由 {name}（TID {worker}）唤醒")
        if details:result['wake_details']=details
    if result.get('brief',{}).get('calls'):
        calls=result['brief']['calls']
        result['brief']['calls']={k:v for k,v in calls.items() if len(k)<=84 and _public_trace_answer(k,source)==k}
    if peer:
        result['selection']=_public_trace_answer(result['selection'],peer[2])
    return result
