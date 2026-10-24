"""Turn-local report retrieval; SQLite FTS5 ranks existing published text only."""
import re
import sqlite3
import threading

from .agent_queries import MAX_REPORT_BYTES
from .contracts import WorkbenchError
from .report_answers import ReportExcerpts, report_context, report_followup_query


def tokens(text):
    words = re.findall(r'[a-zA-Z0-9_#]+', text.lower())
    for run in re.findall(r'[\u4e00-\u9fff]+', text):
        words.extend(run[i:i+2] for i in range(max(1, len(run)-1)))
    return ' '.join(words)


class ReportQuerySession:
    """One gateway turn owns one bounded index; never shares authorization or raw Trace."""
    MAX_INDEX_BYTES = 4 * 1024 * 1024

    def __init__(self, store, authorize, selected_job_id=None, question=''):
        self.store, self.authorize = store, authorize
        self.selected_job_id, self.question = selected_job_id, question
        self.bytes_read = self.index_bytes = 0
        self.reports = {}
        self.cancelled=threading.Event()
        self.lock = threading.RLock()
        self.db = sqlite3.connect(':memory:', check_same_thread=False)
        try:
            self.db.execute('CREATE VIRTUAL TABLE excerpts USING fts5(job UNINDEXED, ordinal UNINDEXED, text UNINDEXED, anchor UNINDEXED, terms)')
        except sqlite3.OperationalError as error:
            self.db.close()
            raise WorkbenchError('report_index_unavailable', 503, message='报告检索需要 SQLite FTS5，请检查部署 Python 的 SQLite 构建。') from error

    def close(self):
        self.cancelled.set()
        with self.lock:self.db.close()

    def _check(self):
        if self.cancelled.is_set():raise WorkbenchError('cancelled',409)

    def read(self, job_id, question, excerpt_id='', filters=None):
        with self.lock:return self._read(job_id, question, excerpt_id, filters)

    def _read(self, job_id, question, excerpt_id, filters):
        self._check()
        from .report_index import query_published,validate_filters
        validate_filters(filters)
        if not isinstance(job_id,str) or not re.fullmatch(r'job-[a-f0-9]{32}',job_id) or not isinstance(question,str) or not 1<=len(question)<=2048:
            raise WorkbenchError('invalid_agent_query')
        if not isinstance(excerpt_id,str) or excerpt_id and not re.fullmatch(r'[a-f0-9]{64}:-?\d{1,10}',excerpt_id):
            raise WorkbenchError('invalid_agent_query')
        with self.store.db() as db:
            job=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
            artifact=db.execute("SELECT * FROM artifacts WHERE job_id=? AND name='report.html'",(job_id,)).fetchone()
        if not job:raise WorkbenchError('not_found',404)
        self.authorize(job['project_id'],'report.read')
        if not artifact or artifact['state']!='published':
            return dict(status='unavailable',job_id=job_id,excerpts=[])
        if excerpt_id and excerpt_id.split(':')[0]!=artifact['sha256']:
            return dict(status='stale_reference',job_id=job_id,excerpts=[],message='引用对应的报告已变化，请重新查询。')
        from .artifacts import _controlled
        path=_controlled(self.store,job['project_id'],artifact['path'])
        try:stat=path.stat()
        except FileNotFoundError:return dict(status='missing',job_id=job_id,excerpts=[])
        identity=(artifact['id'],artifact['sha256'],str(path),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
        if job_id in self.reports and self.reports[job_id]['identity']!=identity:
            raise WorkbenchError('artifact_changed',409)
        if job_id not in self.reports and len(self.reports)>=2:
            return dict(status='budget_exceeded',job_id=job_id,excerpts=[],message='本轮最多查询两份报告，请分轮查询。')
        query=question
        if job_id==self.selected_job_id and self.question:
            query=report_followup_query(question,[dict(role='user',content=self.question)])
        indexed=query_published(self.store,dict(job),artifact,query,excerpt_id,filters,self.cancelled.is_set)
        if indexed is not None:
            self.reports[job_id]=dict(identity=identity,truncated=indexed.get('truncated',False))
            return indexed
        if filters:
            return dict(status='index_required',job_id=job_id,excerpts=[],message='旧报告尚无结构化查询索引，请离线补建；未扫描或重新分析Trace。')
        if job_id not in self.reports:
            if len(self.reports)>=2 or stat.st_size>MAX_REPORT_BYTES-self.bytes_read:
                return dict(status='budget_exceeded',job_id=job_id,excerpts=[],message='本轮最多两份报告，共用64MiB读取预算；请缩小范围或分轮查询。')
            truncated=False
            def collect(ordinal,text,anchor):
                nonlocal truncated
                terms=tokens(text)
                size=len((text+terms+anchor).encode('utf-8'))
                if self.index_bytes+size>self.MAX_INDEX_BYTES:
                    truncated=True;return
                self.index_bytes+=size
                self.db.execute('INSERT INTO excerpts VALUES(?,?,?,?,?)',(job_id,ordinal,text,anchor,terms))
            # Charge attempted IO, including failures, so retries cannot grow the turn budget.
            self.bytes_read+=stat.st_size
            try:
                result=report_context(self.store,dict(job),question,max_read_bytes=stat.st_size,collector=collect,artifact_row=artifact,check=self._check)
                if result['status']!='ready':return result
                after=path.stat()
                if (after.st_size,after.st_mtime_ns,after.st_ctime_ns)!=(stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns):
                    raise WorkbenchError('artifact_changed',409)
                with self.store.db() as db:
                    current=db.execute("SELECT id,path,sha256,state FROM artifacts WHERE job_id=? AND name='report.html'",(job_id,)).fetchone()
                if not current or tuple(current)!=(artifact['id'],artifact['path'],artifact['sha256'],'published'):
                    raise WorkbenchError('artifact_changed',409)
            except BaseException:
                self.db.execute('DELETE FROM excerpts WHERE job=?',(job_id,))
                raise
            self.reports[job_id]=dict(identity=identity,truncated=truncated)
        query=question
        if job_id==self.selected_job_id and self.question:
            query=report_followup_query(question,[dict(role='user',content=self.question)])
        terms=sorted(ReportExcerpts(query).terms)[:64]
        match=' OR '.join('"'+term.replace('"','""')+'"' for term in terms)
        rows=[]
        if match:
            rows=self.db.execute('SELECT ordinal,text,anchor FROM excerpts WHERE excerpts MATCH ? AND job=? ORDER BY bm25(excerpts),rowid LIMIT 24',(match,job_id)).fetchall()
        overview=self.db.execute('SELECT ordinal,text,anchor FROM excerpts WHERE job=? AND ordinal<0 ORDER BY ordinal DESC LIMIT 12',(job_id,)).fetchall()
        if any(word in query for word in ('核心','主要','总结','概览','总览','性能问题')):rows=overview+rows
        elif not rows:rows=overview
        if excerpt_id:
            rows=self.db.execute('SELECT ordinal,text,anchor FROM excerpts WHERE job=? AND ordinal=?',(job_id,int(excerpt_id.split(':')[1]))).fetchall()
        unique={}
        for ordinal,text,anchor in rows:
            unique.setdefault(ordinal,dict(text=text,anchor=anchor[:256],excerpt_id=artifact['sha256']+':'+str(ordinal)))
        excerpts=[dict(row,reference=i) for i,row in enumerate(list(unique.values())[:24],1)]
        return dict(status='ready',job_id=job_id,sha256=artifact['sha256'],excerpts=excerpts,
                    question=query[-2048:],
                    truncated=self.reports[job_id]['truncated'],
                    scope='Published report text only; bounded text index, not exhaustive. No new Trace analysis.')
