"""Private conversation snapshots; no analysis dispatch or executable UI state."""
from .identifiers import JOB_ID
import json
import re
import time
from .contracts import WorkbenchError
from .storage import encode

MAX_CONVERSATIONS=200
MAX_MESSAGES=100
MAX_BYTES=196608


def _identity(identity):
    if not isinstance(identity,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}',identity):raise WorkbenchError('invalid_conversation')


def migrate_snapshot(value):
    """Project retired modes without deleting or rewriting saved transcripts."""
    provider=value.get('provider','task')
    if provider=='librechat':
        return dict(value,provider='langchain')
    if provider=='langchain-task':
        from .chat_input import validate_history
        history=validate_history(value.get('history',[]))
        return dict(value,provider='task',history=[dict(row,content=row['content'][:4096]) for row in history[-6:]])
    return value


def validate_snapshot(value):
    if not isinstance(value,dict) or set(value)-{'title','messages','history','attachments','selected_job_id','draft','provider','inquiry_context','pending_investigation','report_frame','related_frames'}:raise WorkbenchError('invalid_conversation')
    value=migrate_snapshot(value)
    provider=value.get('provider','task')
    if provider not in ('task','langchain'):raise WorkbenchError('invalid_conversation')
    title=value.get('title','新对话')
    if not isinstance(title,str) or not 1<=len(title.strip())<=128:raise WorkbenchError('invalid_conversation')
    messages=value.get('messages',[])
    if not isinstance(messages,list) or len(messages)>MAX_MESSAGES:raise WorkbenchError('invalid_conversation')
    for row in messages:
        if not isinstance(row,dict) or not {'role','content'}<=set(row) or set(row)-{'role','content','statistics','report_job_id','sources','tool_calls','frame_replay'} or row['role'] not in ('user','assistant') or not isinstance(row['content'],str) or len(row['content'])>32768:raise WorkbenchError('invalid_conversation')
        if 'frame_replay' in row:
            ref=row['frame_replay']
            if (row['role']!='assistant' or not isinstance(ref,dict) or set(ref)!={'job_id','id'}
                    or not isinstance(ref['job_id'],str) or not re.fullmatch(JOB_ID,ref['job_id'])
                    or not isinstance(ref['id'],str) or not re.fullmatch(r'replay-[a-f0-9]{32}',ref['id'])):
                raise WorkbenchError('invalid_conversation')
        if 'tool_calls' in row:
            from .agent_tool_calls import validate_tool_calls
            if row['role'] != 'assistant':raise WorkbenchError('invalid_conversation')
            validate_tool_calls(row['tool_calls'])
        if 'sources' in row:
            from .report_references import validate_sources
            if row['role']!='assistant':raise WorkbenchError('invalid_conversation')
            validate_sources(row['sources'])
        if 'report_job_id' in row and (row['role']!='assistant' or not isinstance(row['report_job_id'],str) or not re.fullmatch(JOB_ID,row['report_job_id'])):raise WorkbenchError('invalid_conversation')
        if 'statistics' in row:
            ref=row['statistics']
            if row['role']!='assistant' or not isinstance(ref,dict) or set(ref)!={'job_id','group','metric','side','chart'} or not isinstance(ref['job_id'],str) or not re.fullmatch(JOB_ID,ref['job_id']):raise WorkbenchError('invalid_conversation')
            from .statistics import validate_query
            validate_query(**{key:ref[key] for key in ('group','metric','side','chart')})
    if provider=='langchain':
        from .chat_input import validate_history
    else:
        from .assistant import validate_history
    history=validate_history(value.get('history',[]))
    # A credential entered accidentally must not be persisted as a conversation.
    if any(re.search(r'(?:密码|api_key|token|密钥)\s*[:：=]\s*\S+',row['content'],re.I) for row in messages if row['role']=='user'):raise WorkbenchError('assistant_sensitive_input')
    attachments=value.get('attachments',[])
    if not isinstance(attachments,list) or len(attachments)>10:raise WorkbenchError('invalid_conversation')
    for row in attachments:
        if not isinstance(row,dict) or set(row)!={'dataset_id','name','side','kind'} or not isinstance(row['dataset_id'],str) or not isinstance(row['name'],str) or len(row['name'])>256 or row['side'] not in ('target','baseline') or row['kind'] not in ('trace','windows'):raise WorkbenchError('invalid_conversation')
    selected=value.get('selected_job_id')
    if selected is not None and (not isinstance(selected,str) or not re.fullmatch(JOB_ID,selected)):raise WorkbenchError('invalid_conversation')
    draft=value.get('draft','')
    if not isinstance(draft,str) or len(draft)>4096:raise WorkbenchError('invalid_conversation')
    if re.search(r'(?:密码|api_key|token|密钥)\s*[:：=]\s*\S+',draft,re.I):raise WorkbenchError('assistant_sensitive_input')
    snapshot=dict(title=title.strip(),messages=messages,history=history,attachments=attachments,selected_job_id=selected,draft=draft)
    if 'report_frame' in value:
        from .report_frame_table import validate_card
        if not selected:raise WorkbenchError('invalid_conversation')
        validate_card(value['report_frame'])
        snapshot['report_frame']=value['report_frame']
    if 'related_frames' in value:
        from .report_frame_table import validate_related
        validate_related(value['related_frames'])
        snapshot['related_frames']=value['related_frames']
    if 'pending_investigation' in value:
        pending=value['pending_investigation']
        if not isinstance(pending,dict) or set(pending)!={'job_id','question'} or not isinstance(pending['job_id'],str) or not re.fullmatch(JOB_ID,pending['job_id']):
            raise WorkbenchError('invalid_conversation')
        from .chat_input import validate_message
        question,_=validate_message(dict(message=pending['question']))
        snapshot['pending_investigation']=dict(job_id=pending['job_id'],question=question)
    if 'provider' in value:snapshot['provider']=provider
    if 'inquiry_context' in value:
        from .report_references import validate_context
        snapshot['inquiry_context']=validate_context(value['inquiry_context'])
    from .dialogue_disclosure import public_snapshot
    snapshot=public_snapshot(snapshot)
    encoded=encode(snapshot)
    if len(encoded.encode('utf-8'))>MAX_BYTES:raise WorkbenchError('conversation_too_large',413)
    return snapshot,encoded


class Conversations:
    def __init__(self,store):self.store=store

    def list(self,owner,query='',archived=False):
        if not isinstance(query,str) or len(query)>128:raise WorkbenchError('invalid_conversation')
        query=query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        with self.store.db() as db:
            rows=db.execute("SELECT id,title,revision,pinned,archived,updated FROM assistant_conversations WHERE owner=? AND archived=? AND (title LIKE ? ESCAPE '\\' OR snapshot LIKE ? ESCAPE '\\') ORDER BY pinned DESC,updated DESC,id LIMIT 200",(owner,int(archived),'%'+query+'%','%'+query+'%')).fetchall()
        return [dict(row) for row in rows]

    def get(self,owner,identity):
        _identity(identity)
        with self.store.db() as db:row=db.execute('SELECT * FROM assistant_conversations WHERE id=? AND owner=?',(identity,owner)).fetchone()
        if not row:raise WorkbenchError('not_found',404)
        from .dialogue_disclosure import public_snapshot
        return dict(id=row['id'],revision=row['revision'],pinned=bool(row['pinned']),archived=bool(row['archived']),updated=row['updated'],snapshot=public_snapshot(migrate_snapshot(json.loads(row['snapshot']))))

    def save(self,owner,identity,revision,value):
        _identity(identity)
        if isinstance(revision,bool) or not isinstance(revision,int) or revision<0:raise WorkbenchError('invalid_conversation')
        snapshot,encoded=validate_snapshot(value) # Encoding outside writer transaction.
        with self.store.db(write=True) as db:
            current=db.execute('SELECT owner,revision FROM assistant_conversations WHERE id=?',(identity,)).fetchone()
            if current and current['owner']!=owner:raise WorkbenchError('not_found',404)
            if current and current['revision']!=revision:raise WorkbenchError('conversation_changed',409,message='会话已在其他页面更新，请重新打开后继续。')
            if not current and revision:raise WorkbenchError('not_found',404)
            if snapshot['selected_job_id'] and not db.execute('SELECT 1 FROM jobs WHERE id=?',(snapshot['selected_job_id'],)).fetchone():raise WorkbenchError('not_found',404)
            for message in snapshot['messages']:
                if message.get('statistics') and not db.execute('SELECT 1 FROM jobs WHERE id=?',(message['statistics']['job_id'],)).fetchone():raise WorkbenchError('not_found',404)
            for attachment in snapshot['attachments']:
                if not db.execute('SELECT 1 FROM datasets WHERE id=?',(attachment['dataset_id'],)).fetchone():raise WorkbenchError('not_found',404)
            if current:
                db.execute('UPDATE assistant_conversations SET title=?,snapshot=?,revision=revision+1,updated=? WHERE id=? AND owner=? AND revision=?',(snapshot['title'],encoded,time.time(),identity,owner,revision))
            else:
                if db.execute('SELECT COUNT(*) FROM assistant_conversations WHERE owner=?',(owner,)).fetchone()[0]>=MAX_CONVERSATIONS:raise WorkbenchError('conversation_limit',409,message='会话数量已达到200，请删除不再需要的会话。')
                db.execute('INSERT INTO assistant_conversations(id,owner,title,snapshot,updated) VALUES(?,?,?,?,?)',(identity,owner,snapshot['title'],encoded,time.time()))
        return dict(id=identity,revision=revision+1)

    def update(self,owner,identity,revision,changes):
        _identity(identity)
        if isinstance(revision,bool) or not isinstance(revision,int) or revision<1 or not changes or set(changes)-{'pinned','archived'} or any(not isinstance(value,bool) for value in changes.values()):raise WorkbenchError('invalid_conversation')
        with self.store.db(write=True) as db:
            row=db.execute('SELECT revision FROM assistant_conversations WHERE id=? AND owner=?',(identity,owner)).fetchone()
            if not row:raise WorkbenchError('not_found',404)
            if row['revision']!=revision:raise WorkbenchError('conversation_changed',409)
            sets=','.join(key+'=?' for key in changes)
            db.execute('UPDATE assistant_conversations SET '+sets+',revision=revision+1,updated=? WHERE id=? AND owner=?',[int(value) for value in changes.values()]+[time.time(),identity,owner])
        return dict(id=identity,revision=revision+1)

    def delete(self,owner,identity,revision):
        _identity(identity)
        if isinstance(revision,bool) or not isinstance(revision,int):raise WorkbenchError('invalid_conversation')
        with self.store.db(write=True) as db:
            row=db.execute('SELECT revision FROM assistant_conversations WHERE id=? AND owner=?',(identity,owner)).fetchone()
            if not row:raise WorkbenchError('not_found',404)
            if row['revision']!=revision:raise WorkbenchError('conversation_changed',409)
            db.execute('DELETE FROM assistant_conversations WHERE id=? AND owner=?',(identity,owner))
