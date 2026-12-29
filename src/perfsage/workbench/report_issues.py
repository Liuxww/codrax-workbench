"""Project issues tied to the published report revision and its original frame list."""
import json
import mmap
import time
from pathlib import PurePath
from urllib.parse import unquote, urlsplit

import ijson

from .artifact_reads import verified_file
from .contracts import WorkbenchError, fields
from .report_document import _blocks
from .report_frame_table import frame_platform_label
from .report_references import CARD_SECTIONS
from .storage import audit, encode, identity

CATEGORIES = ('根因分析', '帧匹配', '操作归属', 'Trace 跳转', '报告展示', '其他')
STATES = ('待处理', '处理中', '已解决', '已关闭')


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS report_issues(
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        artifact_id TEXT NOT NULL, revision TEXT NOT NULL, creator TEXT NOT NULL, created REAL NOT NULL,
        category TEXT NOT NULL, description TEXT NOT NULL, submitter TEXT NOT NULL, frame TEXT, status TEXT NOT NULL,
        resolution TEXT NOT NULL DEFAULT '', handler TEXT, updated REAL NOT NULL)""")
    if not any(row[1]=='submitter' for row in db.execute('PRAGMA table_info(report_issues)')):
        db.execute("ALTER TABLE report_issues ADD COLUMN submitter TEXT NOT NULL DEFAULT ''")
    db.execute('CREATE INDEX IF NOT EXISTS issues_project ON report_issues(project_id,created DESC,id DESC)')


def _frame(path, locator):
    keys = ('section','side','index','key')
    fields(locator, keys, keys)
    section, side, index, key = (locator[k] for k in keys)
    if (section not in CARD_SECTIONS or side not in ('target','baseline')
            or type(index) is not int or index < 0 or not isinstance(key,str) or not key):
        raise WorkbenchError('invalid_frame',message='帧定位信息不完整。')
    # Stream only as far as the requested card. Never trust labels supplied by the iframe.
    prefix = 'frame.baseline_items.item' if side=='baseline' else 'frame.items.item'
    with path.open('rb') as stream, mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ) as data:
        for name,kind,start,end in _blocks(data,lambda:None):
            if name!=section or kind!='json':
                continue
            rows=ijson.sendable_list()
            parser=ijson.items_coro(rows,prefix)
            for pos in range(start,end,65536):
                parser.send(data[pos:min(pos+65536,end)])
                if index<len(rows):
                    card=rows[index]
                    if card.get('frame_key')!=key:
                        break
                    target=card['target']
                    url=target.get('trace_url') or ''
                    trace_name=target.get('trace_name')
                    if not trace_name and url.startswith('file:'):
                        trace_name=PurePath(unquote(urlsplit(url).path)).name
                    return dict(locator,app=card.get('app_name'),case=card.get('test_scene_name'),
                                operation=card.get('atom_scene_operation'),execution=card.get('execution_id'),
                                platform=frame_platform_label(target,section),label=target.get('frame_display_name'),
                                vsync=target.get('vsync_id'),source=target.get('source_id'),trace_name=trace_name,
                                cause=target.get('root_cause'),baseline_vsync=(card.get('baseline') or {}).get('vsync_id'))
                index-=len(rows)
                rows.clear()
            break
    raise WorkbenchError('frame_changed',409,message='无法核对原帧，请刷新报告后重新选择。')


def create(store,actor,artifact,data):
    if artifact['media_type']!='text/html' or artifact['access']=='raw' or artifact['state']!='published':
        raise WorkbenchError('not_found',404)
    description=data['description']
    submitter=data['submitter']
    if not isinstance(submitter,str) or not submitter.strip() or len(submitter)>80:
        raise WorkbenchError('invalid_submitter',message='请填写提交人的姓名或工号，最多 80 个字符。')
    if (data['category'] not in CATEGORIES or not isinstance(description,str)
            or not description.strip() or len(description)>4000):
        raise WorkbenchError('invalid_feedback',message='请选择问题类型并填写 1 至 4000 字的问题描述。')
    if data['revision']!=artifact['sha256']:
        raise WorkbenchError('report_changed',409,message='报告已更新，请刷新后重新选择。')
    path,_=verified_file(store,artifact)
    frame=_frame(path,data['frame']) if data.get('frame') is not None else None
    issue=identity('issue')
    now=time.time()
    with store.db(write=True) as db:
        if not db.execute("SELECT 1 FROM artifacts WHERE id=? AND sha256=? AND state='published'",
                          (artifact['id'],artifact['sha256'])).fetchone():
            raise WorkbenchError('report_changed',409,message='报告已更新，请刷新后重新选择。')
        db.execute("""INSERT INTO report_issues(id,project_id,job_id,artifact_id,revision,creator,created,
                      category,description,submitter,frame,status,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (issue,artifact['project_id'],artifact['job_id'],artifact['id'],artifact['sha256'],
                    actor['id'],now,data['category'],description.strip(),submitter.strip(),
                    encode(frame) if frame else None,STATES[0],now))
        audit(db,actor['id'],'issue.create',issue,artifact['project_id'])
    return dict(id=issue)


def listing(store,project,params,limit,cursor):
    where=['i.project_id=?','(i.created,i.id)<(?,?)']
    args=[project,*cursor]
    for field in ('status','category'):
        if params.get(field):
            where.append('i.'+field+'=?')
            args.append(params[field])
    if query:=params.get('q','').strip():
        where.append("instr(lower(i.job_id||' '||i.submitter||' '||u.username||' '||i.description||' '||coalesce(i.frame,'')),lower(?))>0")
        args.append(query)
    with store.db() as db:
        rows=db.execute("""SELECT i.*,u.username AS author,h.username AS handled_by,
                a.sha256 AS current_revision FROM report_issues i JOIN users u ON u.id=i.creator
                LEFT JOIN users h ON h.id=i.handler LEFT JOIN artifacts a ON a.id=i.artifact_id
                AND a.state='published' WHERE """+' AND '.join(where)+
                ' ORDER BY i.created DESC,i.id DESC LIMIT ?',(*args,limit+1)).fetchall()
    return [dict(row,frame=json.loads(row['frame']) if row['frame'] else None) for row in rows]


def update(store,actor,issue,data):
    text=data['resolution']
    if (data['status'] not in STATES or not isinstance(text,str) or len(text)>4000
            or type(data['updated']) not in (int,float)):
        raise WorkbenchError('invalid_feedback',message='请检查处理状态和处理说明。')
    with store.db(write=True) as db:
        result=db.execute('UPDATE report_issues SET status=?,resolution=?,handler=?,updated=? WHERE id=? AND updated=?',
                          (data['status'],text.strip(),actor['id'],time.time(),issue['id'],data['updated']))
        if not result.rowcount:
            raise WorkbenchError('issue_changed',409,message='问题已被更新，请刷新后查看。')
        audit(db,actor['id'],'issue.update',issue['id'],issue['project_id'])
    return dict(id=issue['id'])
