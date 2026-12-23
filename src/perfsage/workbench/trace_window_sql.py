"""Read-only SQLite projections of one native thread/window receipt."""
import sqlite3
import time
from contextlib import closing

from .codrax_inquiry import _public_trace_answer
from .frame_lock_answer import _milliseconds


def select_rows(data, sql, cancelled):
    # No attached files, extension loading, PRAGMAs, writes or recursive queries.
    functions = {'abs','avg','coalesce','count','ifnull','instr','lag','lead','length','like',
                 'glob','lower','max','min','nullif','rank','dense_rank','round','row_number',
                 'substr','sum','total','upper','first_value','last_value'}
    read_table = False
    def allow(op, table, column, database, trigger):
        nonlocal read_table
        if op == sqlite3.SQLITE_READ and table in ('threads','states','slices','calls','spans','wakes'):
            read_table = True
            return sqlite3.SQLITE_OK
        if op == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if op == sqlite3.SQLITE_FUNCTION and column in functions:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('PRAGMA temp_store=MEMORY')
        db.executescript("""
            CREATE TABLE threads(tid,pid,name);
            CREATE TABLE states(start_ns,end_ns,state,cpu);
            CREATE TABLE slices(name,start_ns,end_ns,clipped);
            CREATE TABLE calls(name,running_ns,runnable_ns,sleep_ns,blocked_ns);
            CREATE TABLE spans(name,state,start_ns,end_ns);
            CREATE TABLE wakes(start_ns,end_ns,waker_tid,waker_name,state);
        """)
        db.executemany('INSERT INTO threads VALUES(?,?,?)',data['query_threads'])
        kinds = {1:'running',2:'runnable',3:'sleep',4:'blocked'}
        db.executemany('INSERT INTO states VALUES(?,?,?,?)',
                       ((a,b,kinds.get(k,'unknown'),cpu) for a,b,k,cpu in data['query_states']))
        db.executemany('INSERT INTO slices VALUES(?,?,?,?)',data['query_slices'])
        calls = data['operation_state_slices']
        db.executemany('INSERT INTO calls VALUES(:name,:running_ns,:runnable_ns,:sleep_ns,:blocked_ns)',calls)
        db.executemany('INSERT INTO spans VALUES(?,?,?,?)',
                       ((r['name'],k[:-3],a,b) for r in calls for k,spans in r['intervals'].items() for a,b in spans))
        db.executemany('INSERT INTO wakes VALUES(?,?,?,?,?)',
                       ((max(data['start_ns'],r['start_ns']),r['end_ns'],r['waker_tid'],r['waker_name'],
                         kinds.get(r['state'],'unknown')) for r in data['wakeup_observations']
                        if r['end_ns']>data['start_ns']))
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
        return columns,rows


def project_query(data, window, source, sql, cancelled):
    tid,a,b = (window[k] for k in ('thread_id','start_ns','end_ns'))
    states = data['operation_scheduler']
    note = '（仅据可见记录）' if data.get('source_read_status')=='partial' or not data['complete'] else ''
    whole = (a,b)==(window['frame_start_ns'],window['frame_end_ns'])
    scope = '整帧' if whole else '自选区间'
    header = f"VSync {window['vsync_id']} · TID {tid} · {scope} [{a}, {b}) ns"
    if states['covered_ns']<b-a:
        note += f"（调度覆盖 {_milliseconds(states['covered_ns'])} / {_milliseconds(b-a)}，缺口未知）"
    labels = dict(running_ns='运行',runnable_ns='等 CPU',sleep_ns='睡眠',blocked_ns='阻塞')
    result = dict(source='Trace 自选窗口',window=window,coverage_ns=states['covered_ns'])
    if states['covered_ns'] and not sql:
        result['scheduler'] = header+note+'\n'+'，'.join(
            label+' '+_milliseconds(states[key]) for key,label in labels.items())
    elif not states['covered_ns']:
        result['message']='此线程在该窗口没有可见调度，不能按零计算。可查 threads 核实 TID。'
    if not sql:
        return result
    try:
        columns,rows = select_rows(data,sql,cancelled)
    except (sqlite3.Error, sqlite3.Warning) as error:
        # Python 3.10 raises Warning for a multi-statement execute().
        return dict(result,status='invalid_query',message=str(error))
    def display(key, value):
        if isinstance(value,str) and len(value)>84:
            return value[:48]+'…'+value[-32:]
        if key.endswith('_ns') and key not in ('start_ns','end_ns') and isinstance(value,(int,float)):
            return _milliseconds(value)
        return str(value)
    labels.update(start_ns='开始(ns)',end_ns='结束(ns)',wait_ns='等待',duration_ns='时长',
                  waker_tid='唤醒者 TID',waker_name='唤醒线程',name='名称')
    lines = [header+note, ' | '.join(labels.get(k,k.removesuffix('_ns')) for k in columns)]
    for row in rows[:30]:
        lines.append(' | '.join(display(k,v) for k,v in zip(columns,row)))
    if len(rows)>30:
        lines.append('仅展示前 30 行。')
    if not rows:
        lines.append('可见记录中没有命中。')
    result['selection'] = _public_trace_answer('\n'.join(lines),source)
    return result
