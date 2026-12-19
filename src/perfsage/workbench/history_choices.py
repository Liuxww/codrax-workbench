"""Small project-local projections for choosing historical issue reviews."""
import json
from .contracts import WorkbenchError, public_job_status
from .result_archives import summary
from .job_names import display_name


def list_choices(db, project, limit, cursor, query=''):
    if len(query)>128:raise WorkbenchError('invalid_search')
    where="j.project_id=? AND j.kind='analysis' AND j.status IN ('completed','partial') AND (j.created<? OR (j.created=? AND j.id<?))"
    args=[project,cursor[0],cursor[0],cursor[1]]
    if query:
        match='%'+query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
        where+=" AND (j.id LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM assets a WHERE a.project_id=j.project_id AND a.name LIKE ? ESCAPE '\\' AND a.dataset_id IN (SELECT value FROM json_each(j.request,'$.dataset_ids'))) OR json_extract(CASE WHEN json_valid(j.projection) THEN j.projection ELSE '{}' END,'$.display_name') LIKE ? ESCAPE '\\')"
        args.extend([match,match,match])
    rows=db.execute('SELECT j.* FROM jobs j WHERE '+where+' ORDER BY j.created DESC,j.id DESC LIMIT ?',args+[limit+1]).fetchall()
    items=[]
    for row in rows[:limit]:
        request=json.loads(row['request']);datasets=request.get('dataset_ids',[])
        names=[]
        if datasets:
            names=[item['name'] for item in db.execute('SELECT DISTINCT name FROM assets WHERE project_id=? AND dataset_id IN ('+','.join('?' for _ in datasets)+') ORDER BY name LIMIT 3',[project]+datasets)]
        storage=summary(db,row['id'])['state']
        unavailable='请先在任务管理加载已归档结果' if storage!='local' else '历史分析结果不可用' if not row['engine_run_id'] else ''
        items.append(dict(id=row['id'],trace_names=names,display_name=display_name(db,row,names),kind='analysis',analysis_kind=request.get('kind','trace'),
            created=row['created'],status=public_job_status(row['status']),available=not unavailable,unavailable_reason=unavailable))
    return items,rows
