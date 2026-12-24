"""Original source locators and viewer links for report publication only."""
import hashlib
from contextlib import nullcontext
import json
from itertools import chain
from pathlib import Path
from urllib.parse import quote, urlsplit

from .contracts import WorkbenchError
from .storage import encode
from .version_path_downloads import path_download_url


def validate_prefix(value):
    if value == '':return value
    try:
        if not isinstance(value,str) or any(c.isspace() or ord(c)<32 for c in value):raise ValueError()
        parsed=urlsplit(value);parsed.port
        if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password:raise ValueError()
    except (TypeError,ValueError):raise WorkbenchError('invalid_trace_open_url_prefix') from None
    return value


def _version_links(frozen,direct):
    versions={};archives=set();originals={}
    for group in frozen.get('version_groups',[]):
        for item in group['items']:
            trace_path=item.get('trace_path')
            file_path=item.get('file_path')
            locator=trace_path or file_path
            if not locator or item['kind']!='trace':continue
            key=encode([group['selection_id'],item['id']])
            archive=(file_path or item.get('name','')).lower().endswith('.zip')
            if archive:
                if not trace_path and not (direct and file_path):continue
                archives.add(key)
            if direct and file_path:
                download=path_download_url(direct,file_path)
                if archive and not trace_path:locator=download
                else:originals[download]=locator
            versions[key]=locator
    return versions,archives,originals


def _shared_locator(entry):
    path=Path(entry['path'])
    selection=entry.get('selection_root')
    selected_path=path.relative_to(Path(selection).parent).as_posix() if selection else path.name
    return dict(root_id=entry['root_id'],selected_path=selected_path)


def save_download_links(store,job,request,entries,planned_sources=None):
    """Save source locators before version residency cleanup releases files."""
    links={entry['path']:_shared_locator(entry)
           for entry in entries if entry.get('kind')=='trace' and entry.get('root_id')}
    with store.db() as db:
        provider=db.execute("SELECT value FROM settings WHERE key='version-provider'").fetchone()
        direct=(json.loads(provider[0]).get('download') or {}) if provider else {}
        for dataset_id in request['dataset_ids']:
            data=db.execute('SELECT request FROM datasets WHERE id=? AND project_id=?',(dataset_id,job['project_id'])).fetchone()
            if not data:continue
            frozen=json.loads(data[0]);assets={};archives={}
            for key,asset in frozen.get('link_completed',{}).items():
                link=frozen['download_links'][int(key)]
                assets[asset]=link['url']
                if (link.get('name') or urlsplit(link['url']).path).lower().endswith('.zip'):
                    archives[asset]=link['url']
            versions,version_archives,_=_version_links(frozen,direct)
            for key,asset in frozen.get('version_completed',{}).items():
                if key in versions:
                    assets[asset]=versions[key]
                    if key in version_archives:archives[asset]=versions[key]
            for receipt in db.execute('SELECT object_key,asset_id FROM version_trace_receipts WHERE dataset_id=?',(dataset_id,)):
                key,asset=receipt
                if key in versions:
                    assets[asset]=versions[key]
                    if key in version_archives:archives[asset]=versions[key]
            for entry in entries:
                asset=entry.get('asset_id')
                if asset in assets:links[entry['path']]=assets[asset]
                else:
                    for parent,url in archives.items():
                        member='asset-'+hashlib.sha256((parent+'\0'+entry.get('name','')).encode()).hexdigest()[:32]
                        if asset==member:
                            links[entry['path']]=url
                            break
            for source in planned_sources or []:
                ref=json.loads(source['acquisition_ref']) if source.get('acquisition_ref') else None
                if ref and ref[0]==dataset_id and ref[1] in versions:links[source['path']]=versions[ref[1]]
    # Rendered frame links use file URIs; saved findings use filesystem paths.
    links.update({Path(path).resolve().as_uri():url for path,url in list(links.items())})
    with store.db(write=True) as db:
        db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',('trace-download-links:'+job['id'],encode(links)))


def _viewer_query_value(prefix):
    # A hash router (including ?mode=1#!/?url=) receives the fragment intact.
    return '#' not in prefix and '=' in urlsplit(prefix).query.rsplit('&',1)[-1]


def needs_obs_query_refresh(cache_inputs):
    """Check legacy downloads against the same saved and recovered locators."""
    if not cache_inputs:return False
    prefix,_,links,originals,_=cache_inputs
    return _viewer_query_value(prefix) and any(
        isinstance(path,str) and not path.isascii() and path.lower().startswith('obs://')
        for path in chain(links.values(),originals.values()))


def report_projection(store,job_id,cache_inputs=None,db=None):
    with nullcontext(db) if db is not None else store.db() as db:
        prefix=db.execute("SELECT value FROM settings WHERE key='trace-open-url-prefix'").fetchone()
        shared=db.execute("SELECT value FROM settings WHERE key='shared-trace-open-url-prefixes'").fetchone()
        prefix=json.loads(prefix[0]) if prefix else ''
        shared_prefixes=json.loads(shared[0]) if shared else {}
        if not (prefix or shared_prefixes):return False,lambda value:value
        job=db.execute('SELECT project_id,request,projection FROM jobs WHERE id=?',(job_id,)).fetchone()
        request=json.loads(job['request']) if job else {}
        source_job_id=job_id
        source_request=request
        reused_request_id=json.loads(job['projection'] or '{}').get('reused_engine_request_id') if job else None
        if reused_request_id:
            source_job=db.execute('SELECT id,request FROM jobs WHERE project_id=? AND engine_request_id=?',
                                  (job['project_id'],reused_request_id)).fetchone()
            if source_job:
                source_job_id=source_job['id']
                source_request=json.loads(source_job['request'])
        saved=db.execute('SELECT value FROM settings WHERE key=?',('trace-download-links:'+source_job_id,)).fetchone()
        links=json.loads(saved[0]) if saved else {}
        # Older receipts stored paths relative to the configured mount, without the selection.
        links={path:locator for path,locator in links.items()
               if not isinstance(locator,dict) or 'selected_path' in locator}
        if job and shared_prefixes and not any(isinstance(locator,dict) for locator in links.values()):
            # The frozen manifest records which directory was selected for each Trace.
            for dataset_id in source_request.get('dataset_ids',[]):
                dataset=db.execute('SELECT manifest FROM datasets WHERE id=? AND project_id=?',
                                   (dataset_id,job['project_id'])).fetchone()
                if not dataset or not dataset['manifest']:continue
                for entry in json.loads(dataset['manifest']).get('entries',[]):
                    if entry['kind']!='trace' or entry.get('root_id') not in shared_prefixes:continue
                    path=entry['path']
                    locator=_shared_locator(entry)
                    links.setdefault(path,locator)
                    links.setdefault(Path(path).as_uri(),locator)
        if not prefix and not any(
            isinstance(locator,dict) and locator['root_id'] in shared_prefixes for locator in links.values()
        ):
            return False,lambda value:value
        # Recover version locators saved by older workers without downloading or rerunning analysis.
        originals={}
        if prefix and job:
            provider=db.execute("SELECT value FROM settings WHERE key='version-provider'").fetchone()
            direct=(json.loads(provider[0]).get('download') or {}) if provider else {}
        else:
            direct={}
        if direct:
            for dataset_id in source_request.get('dataset_ids',[]):
                dataset=db.execute('SELECT request FROM datasets WHERE id=? AND project_id=?',
                                   (dataset_id,job['project_id'])).fetchone()
                if dataset:originals.update(_version_links(json.loads(dataset[0]),direct)[2])
    fence_windows=request.get('kind')=='fence-gap'
    query_value=_viewer_query_value(prefix)
    if cache_inputs is not None:
        cache_inputs.extend((prefix,shared_prefixes,links,originals,fence_windows))
    def project(value):
        if isinstance(value,list):return [project(item) for item in value]
        if not isinstance(value,dict):return value
        result={key:project(item) for key,item in value.items()}
        for key in ('trace_url','baseline_trace_url','base_trace_url'):
            original=value.get(key)
            http=isinstance(original,str) and original.startswith(('http://','https://'))
            # Fence windows already carry the workbook's viewer URL.
            if fence_windows and key=='trace_url' and http:continue
            locator=links.get(original) if isinstance(original,str) else None
            if key=='trace_url' and not original and isinstance(value.get('local_trace'),str):
                # Saved Excel windows have a local input but may omit a viewer URL.
                candidate=links.get(value['local_trace'])
                if isinstance(candidate,dict):locator=candidate
            if isinstance(locator,dict):
                shared_prefix=shared_prefixes.get(locator['root_id'])
                if shared_prefix:
                    result[key]=shared_prefix+quote(locator['selected_path'],safe='/')
            elif prefix and (locator or http):
                locator=originals.get(locator or original,locator or original)
                if locator.lower().startswith('obs://'):
                    # The viewer decodes a query parameter once before opening the OBS URI.
                    escaped=quote(locator,safe=':/%')
                    locator=quote(escaped,safe=':/') if query_value and not locator.isascii() else escaped
                result[key]=prefix+locator
        return result
    return True,project


def save_window_download_links(store,job_id,rows):
    """Excel may supply a separate viewer URL; the download remains trace."""
    additions={}
    for row in rows:
        location=row.get('trace','')
        if location.startswith(('http://','https://')):
            additions[location]=location
            if row.get('trace_url'):additions[row['trace_url']]=location
    if not additions:return
    key='trace-download-links:'+job_id
    with store.db(write=True) as db:
        saved=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
        links=json.loads(saved[0]) if saved else {}
        links.update(additions)
        db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',(key,encode(links)))
