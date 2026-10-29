"""Admit URL selections and materialize them in the existing prepare worker."""
import json
from pathlib import Path
import time
from urllib.parse import urlsplit,unquote

from .contracts import WorkbenchError,fields
from .inputs import UploadSink,prepare_dataset,validate_portal_upload_type,_hash,_fingerprint,_selection
from .storage import encode
from .version_path_downloads import download_url


def validate_links(links,max_files):
    if not isinstance(links,list) or not 1<=len(links)<=max_files:raise WorkbenchError('invalid_sources')
    result=[];seen=set()
    for link in links:
        fields(link,('url','name','side'),('url',))
        url=link['url']
        try:
            if not isinstance(url,str) or not url or len(url)>8192 or any(ord(c)<=32 for c in url):raise ValueError()
            parsed=urlsplit(url);parsed.port
            if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:raise ValueError()
        except (TypeError,ValueError):raise WorkbenchError('invalid_download_url') from None
        name=link.get('name') or unquote(parsed.path.rsplit('/',1)[-1])
        if not isinstance(name,str) or not name or len(name)>255 or any(c in name for c in '/\\:\x00') or name.rstrip(' .')!=name:
            raise WorkbenchError('invalid_upload_name')
        validate_portal_upload_type(name,'trace')
        from ..vnext.importer import TRACE_EXTENSIONS
        if not name.lower().endswith(TRACE_EXTENSIONS):raise WorkbenchError('unsupported_trace_link')
        side=link.get('side','target');_selection(side,'trace')
        if url in seen:raise WorkbenchError('duplicate_download_url')
        seen.add(url);result.append(dict(url=url,name=name,side=side))
    return result


def prepare_link_dataset(store,job,cancelled,progress):
    with store.db(write=True) as db:
        from .dataset_deletion import require_available
        require_available(db,{},job['dataset_id'])
        data=db.execute('SELECT * FROM datasets WHERE id=?',(job['dataset_id'],)).fetchone()
        request=json.loads(data['request'])
        db.execute("UPDATE datasets SET status='preparing',error_code=NULL WHERE id=?",(job['dataset_id'],))
    links=request['download_links'];completed=request.get('link_completed',{})
    total=len(links)
    for index,link in enumerate(links):
        if cancelled():raise WorkbenchError('cancelled',409)
        key=str(index)
        progress('download',downloaded_files=index,total_files=total,current_file=link['name'],downloaded_bytes=0)
        if key in completed:
            with store.db() as db:asset=db.execute('SELECT * FROM assets WHERE id=? AND dataset_id=? AND available=1',(completed[key],job['dataset_id'])).fetchone()
            if not asset:raise WorkbenchError('input_changed',409)
            path=Path(asset['storage_path'])
            if path.stat().st_size!=asset['size'] or _hash(path,_fingerprint(path.stat()),cancelled)!=asset['sha256']:
                raise WorkbenchError('input_changed',409)
            continue
        # Owned, unpublished parts can be reclaimed after a crashed attempt.
        from .version_lifecycle import temporary_prefix
        prefix=temporary_prefix(job['dataset_id'])
        directory=store.project_dir(job['project_id'])/'uploads'
        for part in directory.glob(prefix+'*.part'):
            from .deletion_safety import safe_target
            safe_target(part,store.project_dir(job['project_id'])).unlink(missing_ok=True)
            from .input_capacity import forget_removed
            forget_removed(store,[part])
        sink=UploadSink(store,job['project_id'],data['creator'],link['name'],link['side'],'trace',request['limits'],
                        temporary_prefix=prefix,serialize_stream_writes=False)
        sink.capacity_cancelled=cancelled
        last=[0.0]
        def report(size):
            now=time.monotonic()
            if now-last[0]>=.5:
                last[0]=now;progress('download',downloaded_files=index,total_files=total,current_file=link['name'],downloaded_bytes=size)
        try:
            download_url(link['url'],sink,cancelled,request['limits'].get('task_timeout_seconds') or 3600,progress=report)
            if cancelled():raise WorkbenchError('cancelled',409)
            sink.finish(dataset_context=(job['dataset_id'],job['id'],job['attempt'],key),cancelled=cancelled)
        except BaseException as exc:
            from ..failure_diagnostics import preserve_failure
            with preserve_failure(exc,'link_download_cleanup'):sink.abort()
            raise
    progress('download',downloaded_files=total,total_files=total)
    return prepare_dataset(store,job['dataset_id'],cancelled,progress,workers=json.loads(job['projection'] or '{}').get('allocated_workers'))
