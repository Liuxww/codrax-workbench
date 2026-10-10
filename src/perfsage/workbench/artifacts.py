"""Publish confirmed artifacts and serve a sandboxed report projection."""
import hashlib
import json
import html as escaping
import re
from pathlib import Path
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from .contracts import WorkbenchError
from .storage import identity, encode


def _scopes(value,entry):
    """Extract only saved ranges tied to this registered observation."""
    if isinstance(value,list):
        for item in value:yield from _scopes(item,entry)
    elif isinstance(value,dict):
        refs=value.get('evidence_refs') or []
        matches=entry['path'] in refs or any(value.get(key)==entry['path'] for key in ('local_trace','trace_path'))
        if matches:
            start=value.get('start_ns');end=value.get('end_ns')
            if start is None and 'start_ms' in value and 'end_ms' in value:
                start=round(value['start_ms']*1e6);end=round(value['end_ms']*1e6)
            if isinstance(start,(int,float)) and isinstance(end,(int,float)) and end>start:
                yield dict(start_ns=int(start),end_ns=int(end),thread_id=value.get('thread_id'),source_id=value.get('source_id'),range_status='registered',interval='half_open')
        for item in value.values():
            if isinstance(item,(dict,list)):yield from _scopes(item,entry)


def _controlled(store,project,path):
    from .inputs import resolve_relative
    from .worker import execution_workspace
    for root in (store.project_dir(project),execution_workspace(store,{'project_id':project})):
        try:relative=Path(path).absolute().relative_to(root.absolute())
        except ValueError:continue
        return resolve_relative(root,str(relative))
    raise WorkbenchError('artifact_unavailable',404)


def publish_job(store,job_id,engine_status,*,attempt):
    """Publication is atomic with cancellation/permission revalidation."""
    from .worker import authorized
    if engine_status.get('status') not in ('completed','partial') or engine_status.get('cancel_requested'):return
    with store.db(write=True) as db:
        job=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
        if not job or job['cancel_requested'] or not authorized(db,job):return
        if job['attempt']!=attempt or job['status']!='running':return
        if job['engine_run_id']!=engine_status['run_id']:return
        for name,path in engine_status.get('artifacts',{}).items():
            if name not in ('result.json','analysis.json','report.html'):continue
            candidate=_controlled(store,job['project_id'],path)
            digest=hashlib.sha256(candidate.read_bytes()).hexdigest()
            media='text/html' if name.endswith('.html') else 'application/json'
            db.execute('INSERT OR IGNORE INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
                (identity('art'),job_id,job['project_id'],name,str(candidate),media,'report',digest))
        if not db.execute('SELECT 1 FROM evidence WHERE job_id=?',(job_id,)).fetchone():
            request=json.loads(job['request']);entries=[]
            name='analysis.json' if request.get('kind','trace')=='trace' else 'result.json'
            payload=json.loads(_controlled(store,job['project_id'],engine_status['artifacts'][name]).read_text(encoding='utf-8')) if name in engine_status.get('artifacts',{}) else {}
            for dataset in request.get('dataset_ids',[]):
                row=db.execute('SELECT manifest FROM datasets WHERE id=? AND project_id=?',(dataset,job['project_id'])).fetchone()
                if row and row['manifest']:entries.extend(json.loads(row['manifest']).get('entries',[]))
            for entry in entries:
                if entry.get('kind')!='trace':continue
                scopes=list({encode(scope):scope for scope in _scopes(payload,entry)}.values()) or [dict(range_status='not_registered')]
                for saved in scopes:
                    scope=dict(saved,capture_id=entry['asset_id'],side=entry['side'])
                    db.execute('INSERT INTO evidence VALUES(?,?,?,?,?,?,?)',(identity('ev'),job_id,job['project_id'],entry['asset_id'],saved.get('source_id'),encode(scope),entry['name']))


def _project(value,*,label=False):
    """Remove file navigation structurally; analytical values/order are untouched."""
    if isinstance(value,list):return [_project(item,label=label) for item in value]
    if isinstance(value,dict):
        return {key:([] if key=='evidence_refs' else '' if key in ('local_trace','trace_url','baseline_trace_url','file_url','source_path','trace_path','path','run_dir','workspace') else _project(item,label=key in ('name','title','resolved_title') or key.endswith(('_name','_names'))))
                for key,item in value.items()}
    if not label and isinstance(value,str) and (value.startswith(('file:','/')) or re.match(r'^[A-Za-z]:[\\/]',value)):
        return value.replace('\\','/').rsplit('/',1)[-1]
    return value


def public_artifact(job,row):
    # Internal startup JSON remains available to the shared report renderer.
    return not (json.loads(job['request']).get('kind')=='startup' and row['name'] in ('analysis.json','result.json'))


def artifact_response(store,row,operation,load_id=None):
    if row['state']!='published' or operation not in ('online','download'):raise WorkbenchError('not_found',404)
    with store.db() as db:job=db.execute('SELECT request FROM jobs WHERE id=?',(row['job_id'],)).fetchone()
    if not job or not public_artifact(job,row):raise WorkbenchError('not_found',404)
    path=_controlled(store,row['project_id'],row['path'])
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=row['sha256']:
        raise WorkbenchError('artifact_changed',409)
    if operation=='download':
        if row['media_type']=='application/json':return JSONResponse(_project(json.loads(path.read_text(encoding='utf-8'))),headers={'Content-Disposition':'attachment; filename="'+row['name']+'"'})
        return FileResponse(str(path),media_type=row['media_type'],filename=row['name'],content_disposition_type='attachment')
    if row['media_type']!='text/html':raise WorkbenchError('online_report_required')
    # Shared offline renderer remains the sole report projection. Online mode
    # deliberately removes raw-file links until a registered viewer is available.
    with store.db() as db:
        job=db.execute('SELECT request FROM jobs WHERE id=?',(row['job_id'],)).fetchone()
        candidates=db.execute("SELECT * FROM artifacts WHERE job_id=? AND name IN ('analysis.json','result.json') ORDER BY name",(row['job_id'],)).fetchall()
    if not candidates:raise WorkbenchError('report_projection_unavailable',409)
    source=_controlled(store,row['project_id'],candidates[0]['path'])
    data=_project(json.loads(source.read_text(encoding='utf-8')))
    kind=json.loads(job['request']).get('kind','trace')
    if kind=='trace':
        from ..vnext.report import render
        html=render(data)
    elif kind=='fence-gap':
        from ..vnext.window_report import render_fence_window_report as render
        html=render(data)
    else:
        from ..startup_report import render_startup_report
        html=render_startup_report(data)
    with store.db() as db:references=db.execute('SELECT id,label,scope FROM evidence WHERE job_id=?',(row['job_id'],)).fetchall()
    if references:
        buttons=''.join('<button type="button" data-workbench-evidence="%s">%s · %s</button>'%(escaping.escape(ref['id'],quote=True),escaping.escape(ref['label']),escaping.escape(json.loads(ref['scope']).get('side',''))) for ref in references)
        nonce=load_id if isinstance(load_id,str) and re.fullmatch(r'[A-Za-z0-9-]{1,64}',load_id) else ''
        html+='<aside><h2>本任务 Trace 来源</h2><p>未配置查看器；点击可查看已登记摘要。范围未登记时不提供伪定位。</p>'+buttons+'</aside>'
        if nonce:
            html+='<script>document.querySelectorAll("[data-workbench-evidence]").forEach(b=>b.addEventListener("click",()=>parent.postMessage({type:"perfsage.evidence",load_id:'+json.dumps(nonce)+',evidence_id:b.dataset.workbenchEvidence},"*")));</script>'
    return HTMLResponse(html,headers={'Content-Security-Policy':"sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'",'Cache-Control':'private, no-store'})
