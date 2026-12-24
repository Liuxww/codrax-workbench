"""Turn-local report retrieval; SQLite FTS5 ranks existing published text only."""
from .identifiers import JOB_ID
import re
import sqlite3
import threading
from copy import deepcopy

from .agent_queries import MAX_REPORT_BYTES
from .contracts import WorkbenchError
from .report_references import EXCERPT_ID
from .report_answers import ReportExcerpts, is_summary_question, report_context, report_followup_query


def tokens(text):
    words = re.findall(r'[a-zA-Z0-9_#]+', text.lower())
    for run in re.findall(r'[\u4e00-\u9fff]+', text):
        words.extend(run[i:i+2] for i in range(max(1, len(run)-1)))
    return ' '.join(words)


class ReportQuerySession:
    """One gateway turn owns one bounded index; never shares authorization or raw Trace."""
    MAX_INDEX_BYTES = 4 * 1024 * 1024
    # Saved overview ordinals start at -1. Reserve a separate range for the
    # dynamically rendered operation comparison, bound to the same report hash.
    RANKING_BASE = -1_000_000_000
    FINDINGS_BASE = -2_000_000_000

    def __init__(self, store, authorize, selected_job_id=None, question='', *, bind_trace=False):
        self.store, self.authorize = store, authorize
        self.frame_cache = {} if bind_trace else None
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

    def _overview_prefix(self,path):
        """Recover saved location labels from a bounded prefix, not frame graphs."""
        from .report_answers import overview_excerpts
        budget=min(self.MAX_INDEX_BYTES,MAX_REPORT_BYTES-self.bytes_read)
        data=bytearray();threshold=65536
        with path.open('rb') as stream:
            while len(data)<budget:
                self._check()
                chunk=stream.read(min(65536,budget-len(data)))
                self.bytes_read+=len(chunk)
                data.extend(chunk)
                if chunk and len(data)<threshold and len(data)<budget:continue
                text=data.decode('utf-8','replace')
                match=re.search(r'\bconst\s+REPORT_DATA\s*=',text)
                rows=overview_excerpts(text[match.start():],explain_ratios=True) if match else []
                if rows:return [row for row in rows if row.startswith('概览核心问题：')]
                if not chunk:break
                threshold*=2
        return []

    def _check(self):
        if self.cancelled.is_set():raise WorkbenchError('cancelled',409)

    def _charge_result(self,length):
        from ..vnext.result_store import ResultReadBudgetExceeded
        if length>MAX_REPORT_BYTES-self.bytes_read:
            raise ResultReadBudgetExceeded('已达到本轮 64 MiB 的报告读取预算。')
        self.bytes_read+=length

    def read(self, job_id, question, excerpt_id='', filters=None, *, ranking=False, analysis=None, document=None,
             trace_frames=None):
        with self.lock:return self._read(job_id, question, excerpt_id, filters, ranking, analysis, document, trace_frames)

    def _read(self, job_id, question, excerpt_id, filters, ranking, analysis, document, trace_frames):
        self._check()
        from .report_index import query_published,validate_filters
        validate_filters(filters)
        if not isinstance(job_id,str) or not re.fullmatch(JOB_ID,job_id) or not isinstance(question,str) or not 1<=len(question)<=2048:
            raise WorkbenchError('invalid_agent_query')
        reference = EXCERPT_ID.fullmatch(excerpt_id) if isinstance(excerpt_id,str) else None
        if excerpt_id != '' and not reference:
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
        from .artifacts import artifact_path_resolver
        resolve_path=artifact_path_resolver(self.store,job['project_id'])
        path=resolve_path(artifact['path'])
        try:stat=path.stat()
        except FileNotFoundError:return dict(status='missing',job_id=job_id,excerpts=[])
        identity=(artifact['id'],artifact['sha256'],str(path),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
        if job_id in self.reports and self.reports[job_id]['identity']!=identity:
            if self.reports[job_id]['identity'][:3]!=identity[:3]:
                raise WorkbenchError('artifact_changed',409)
            from .artifact_reads import verify_content
            verify_content(self.store,artifact,path,[stat.st_dev,stat.st_ino,*identity[3:]],self.cancelled.is_set)
            self.reports[job_id]['identity']=identity
        if job_id not in self.reports and len(self.reports)>=2:
            return dict(status='budget_exceeded',job_id=job_id,excerpts=[],message='本轮最多查询两份报告，请分轮查询。')
        if trace_frames is not None:
            state=self.reports[job_id]
            return query_published(self.store,dict(job),artifact,question,excerpt_id,None,self.cancelled.is_set,
                self.authorize,resolve_path,self._charge_result,trace_frames=trace_frames,
                frame_cache=state.setdefault('trace_scope',{})) or dict(status='index_required')
        if (document is None and not (filters or excerpt_id or ranking or analysis)
                and question.strip() and not ReportExcerpts(question).terms and not is_summary_question(question)):
            # Literal identifiers such as 1.1.1.1 produce no FTS terms.
            document=dict(search=question.strip())
        if document is not None or reference and (reference['document'] or reference['card']):
            from .artifact_reads import verified_file
            from .report_document import read_document
            self.reports.setdefault(job_id,dict(identity=identity))
            path,stamp=verified_file(self.store,artifact,cancelled=self.cancelled.is_set)
            # Concurrent tool calls can reopen the same pinned card. Reuse only its
            # parsed excerpt after authorization and revision checks, never the grant.
            pinned=reference and reference['card'] and document is None
            if pinned:
                cards=self.reports[job_id].setdefault('cards',{})
                if excerpt_id in cards:
                    return deepcopy(cards[excerpt_id])
            if (document and 'frames' in document) or (reference and reference['card']):
                from .report_frame_table import query_cards
                # Across turns reuse byte locations only. Authorization, revision,
                # evidence reads and their budget remain local to each turn.
                result=query_cards(path,artifact,(document or {}).get('frames',{}),excerpt_id,
                                   self._check,self._charge_result,span_cache=(self.store.artifact_reads,stamp))
            else:
                result=read_document(path,artifact,document or {},excerpt_id,self._check)
            # Legacy full-text hits use the sealed HTML, including copies in operation summaries.
            # Preserve its citation locators and repair only exact, unambiguous worker quotations.
            if any('优先级 0，Runnable' in item['text'] for item in result['excerpts']):
                from ..vnext.result_store import ResultReader,ResultReadBudgetExceeded
                from ..vnext.report_conclusions import PreanalysisDetails
                state=self.reports[job_id]
                if 'priority_scan' not in state:
                    with self.store.db() as db:
                        source=db.execute("SELECT * FROM artifacts WHERE job_id=? AND name='analysis.json' "
                                          "AND state='published'",(job_id,)).fetchone()
                    scan=PreanalysisDetails({})
                    if source:
                        saved,_=verified_file(self.store,source)
                        try:
                            reader=ResultReader(saved,max_indexed_bytes=MAX_REPORT_BYTES,charge_read=self._charge_result)
                            for row in reader.iter_findings(result_fields=(),include_frame_trace=False):
                                self._check()
                                scan.add(row)
                        except ResultReadBudgetExceeded as error:
                            return dict(status='budget_exceeded',job_id=job_id,excerpts=[],message=str(error))
                    state['priority_scan']=scan
                result=state['priority_scan'].restore_priority_labels(result)
            with self.store.db() as db:
                current=db.execute("SELECT id,path,sha256 FROM artifacts WHERE job_id=? AND name='report.html' AND state='published'",(job_id,)).fetchone()
            after=path.stat()
            if not current or tuple(current)!=stamp[:3] or (after.st_size,after.st_mtime_ns,after.st_ctime_ns)!=identity[3:]:
                raise WorkbenchError('artifact_changed',409)
            if pinned and result['status']=='ready':
                cards[excerpt_id]=deepcopy(result)
            return result
        if analysis or (excerpt_id and int(excerpt_id.split(':')[1])<=self.FINDINGS_BASE):
            from .report_findings import published_findings
            self.reports.setdefault(job_id,dict(identity=identity))
            return published_findings(self.store,job_id,artifact,analysis or {},excerpt_id,self.FINDINGS_BASE)
        if ranking or (excerpt_id and int(excerpt_id.split(':')[1])<=self.RANKING_BASE):
            from .report_operation_answers import published_regressed_operations
            text=published_regressed_operations(self.store,dict(job))
            if not text:return dict(status='unavailable',job_id=job_id,excerpts=[])
            self.reports.setdefault(job_id,dict(identity=identity))
            excerpts=[]
            for index,start in enumerate(range(0,len(text),1600)):
                key=f"{artifact['sha256']}:{self.RANKING_BASE-index}"
                if not excerpt_id or key==excerpt_id:
                    excerpts.append(dict(text=text[start:start+1600],excerpt_id=key))
            return dict(status='ready',job_id=job_id,sha256=artifact['sha256'],excerpts=excerpts,question=question)
        query=question
        if job_id==self.selected_job_id and self.question:
            query=report_followup_query(question,[dict(role='user',content=self.question)])
        indexed=query_published(self.store,dict(job),artifact,query,excerpt_id,filters,self.cancelled.is_set,
                                self.authorize,resolve_path,self._charge_result,
                                frame_cache=self.frame_cache if job_id==self.selected_job_id else None)
        if indexed is not None:
            state=self.reports.setdefault(job_id,dict(identity=identity))
            state['truncated']=indexed.get('truncated',False)
            legacy=indexed.pop('overview_index_legacy',False)
            saved_reference=excerpt_id and int(excerpt_id.split(':')[1])<0 and not indexed['excerpts']
            if legacy and not filters and (saved_reference or (
                    not excerpt_id and is_summary_question(query)
                    and not any(row['excerpt_id'].split(':')[1].startswith('-') for row in indexed['excerpts']))):
                if 'legacy_overview' not in state and stat.st_size<=MAX_REPORT_BYTES-self.bytes_read:
                    self._charge_result(stat.st_size)
                    overview=[]
                    def collect(ordinal,text,anchor):
                        if ordinal<0:
                            overview.append(dict(text=text,anchor=anchor,
                                excerpt_id=artifact['sha256']+':'+str(ordinal)))
                    report_context(self.store,dict(job),query,max_read_bytes=stat.st_size,collector=collect,
                                   artifact_row=artifact,check=self._check,resolve_path=resolve_path)
                    after=path.stat()
                    if (after.st_size,after.st_mtime_ns,after.st_ctime_ns)!=(stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns):
                        raise WorkbenchError('artifact_changed',409)
                    state['legacy_overview']=overview
                if 'legacy_overview' in state:
                    overview=state['legacy_overview']
                    rows=([row for row in overview if row['excerpt_id']==excerpt_id] if saved_reference
                          else overview[:12]+indexed['excerpts'])
                    indexed['excerpts']=[dict(row,reference=i) for i,row in enumerate(rows[:24],1)]
                else:
                    indexed['message']='旧报告索引缺少任务总览，报告超过本轮读取预算，无法确认完整总结。'
            cores=[row for row in indexed.get('excerpts',[]) if row['text'].startswith('概览核心问题：')]
            for row in cores:
                row['text']=row['text'].replace('；应用：','；主要应用：',1)
            missing=[row for row in cores if '已保存位置分布' not in row['text'] and '完整应用归属未提供' not in row['text']]
            if missing and not filters and re.search(r'应用|归属|属于|都是|分别|其中',query):
                if 'overview' not in state:
                    state['overview']=self._overview_prefix(path)
                    current=path.stat()
                    if (current.st_size,current.st_mtime_ns,current.st_ctime_ns)!=(stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns):
                        raise WorkbenchError('artifact_changed',409)
                for row in missing:
                    key=row['text'].split('；',1)[0]
                    replacement=next((text for text in state['overview'] if text.split('；',1)[0]==key),None)
                    row['text']=replacement or row['text']+'；完整应用归属尚未取得，不能根据主要应用推断全部归属'
            return indexed
        if filters:
            return dict(status='index_required',job_id=job_id,excerpts=[],message='旧报告缺少结构化查询索引，可按已选帧卡或报告原文回答。未扫描或重新分析 Trace。')
        if 'truncated' not in self.reports.get(job_id,{}):
            if stat.st_size>MAX_REPORT_BYTES-self.bytes_read:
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
                result=report_context(self.store,dict(job),question,max_read_bytes=stat.st_size,collector=collect,
                                      artifact_row=artifact,check=self._check,resolve_path=resolve_path)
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
        if is_summary_question(query):rows=overview+rows
        elif not rows and not excerpt_id and not self.reports[job_id]['truncated']:
            return dict(status='no_match',job_id=job_id,excerpts=[],message='精简索引未命中，可用 read_report 的 search 查报告原文。')
        if excerpt_id:
            rows=self.db.execute('SELECT ordinal,text,anchor FROM excerpts WHERE job=? AND ordinal=?',(job_id,int(excerpt_id.split(':')[1]))).fetchall()
        unique={}
        for ordinal,text,anchor in rows:
            unique.setdefault(ordinal,dict(text=text,anchor=anchor[:256],excerpt_id=artifact['sha256']+':'+str(ordinal)))
        excerpts=[dict(row,reference=i) for i,row in enumerate(list(unique.values())[:24],1)]
        return dict(status='ready',job_id=job_id,sha256=artifact['sha256'],excerpts=excerpts,
                    question=query[-2048:],
                    truncated=self.reports[job_id]['truncated'],
                    scope='精简索引可能不完整，明细可用 read_report 的 search 或 path 查报告原文。未重新分析 Trace。')
