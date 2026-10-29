"""Fixed HTTP transport and persisted catalog selections for internal data tools."""
import base64
import json
import time
from http.client import IncompleteRead
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPRedirectHandler

from .contracts import LIMITS, WorkbenchError, fields
from .storage import encode, identity
from .version_source_contract import (options_request, options_result,
    selected_lookup_request, lookup_result, download_receipt, MAX_CATALOG_ITEMS)


def validate_provider(value, project_root=None):
    if isinstance(value,dict) and value.get('transport')=='local':
        from .version_local_provider import validate_local_provider
        return validate_local_provider(value,project_root)
    fields(value, ('transport','id','revision','metadata_url','download_url','api_key','timeout_seconds','download_seconds','download'),
           ('id','revision','metadata_url','download_url'))
    result = dict(value)
    if 'download' in result:
        from .version_path_downloads import validate_download
        result['download']=validate_download(result['download'])
    if result.get('transport','http')!='http':raise WorkbenchError('invalid_version_provider')
    for key in ('id','revision'):
        if not isinstance(result[key],str) or not result[key].strip() or len(result[key])>256:
            raise WorkbenchError('invalid_version_provider')
    for key in ('metadata_url','download_url'):
        try:
            url=urlsplit(result[key]);port=url.port
            valid=url.scheme in ('http','https') and url.hostname and not url.username and not url.password and not url.fragment
        except (TypeError,ValueError):valid=False
        if not valid or any(c.isspace() for c in result[key]):raise WorkbenchError('invalid_version_provider')
    key=result.get('api_key','')
    if not isinstance(key,str) or '\n' in key or '\r' in key:raise WorkbenchError('invalid_version_provider')
    for name,default,maximum in (('timeout_seconds',30,120),('download_seconds',3600,86400)):
        result.setdefault(name,default)
        if type(result[name]) is not int or not 1<=result[name]<=maximum:raise WorkbenchError('invalid_version_provider')
    return result


def create_provider(settings, workspace):
    if settings.get('transport')=='local':
        from .version_local_provider import LocalVersionProvider
        return LocalVersionProvider(settings,workspace)
    return HttpVersionProvider(settings)


class HttpVersionProvider:
    def __init__(self, settings):self.settings=validate_provider(settings)

    def request(self, message, download=False):
        headers={'Content-Type':'application/json'}
        if self.settings.get('api_key'):headers['Authorization']='Bearer '+self.settings['api_key']
        return Request(self.settings['download_url' if download else 'metadata_url'],
                       data=encode(message).encode('utf-8'),headers=headers,method='POST')

    def open(self,message,download=False,timeout=None):
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self,*args):return None
        return build_opener(NoRedirect()).open(self.request(message,download),timeout=timeout or self.settings['timeout_seconds'])

    def catalog(self, message, timeout=None):
        try:
            with self.open(message,timeout=timeout) as response:
                data=response.read(1024*1024+1)
            if len(data)>1024*1024:raise WorkbenchError('version_metadata_too_large')
            result=json.loads(data)
            if isinstance(result,dict) and 'error_code' in result:
                allowed=('provider_unavailable','authentication_failed','rate_limited','snapshot_expired','object_unavailable','version_content_changed','timeout','cancelled','capacity_exceeded')
                if result['error_code'] not in allowed:raise WorkbenchError('provider_unavailable',503)
                raise WorkbenchError(result['error_code'],503,retryable=result.get('retryable') is True)
            return result
        except WorkbenchError:raise
        except HTTPError as exc:raise self.http_error(exc.code) from None
        except Exception:raise WorkbenchError('provider_unavailable',503,retryable=True) from None

    @staticmethod
    def http_error(status):
        code={401:'authentication_failed',403:'authentication_failed',404:'object_unavailable',
              409:'snapshot_expired',429:'rate_limited',504:'timeout'}.get(status,'provider_unavailable')
        return WorkbenchError(code,503,retryable=code in ('provider_unavailable','rate_limited','timeout'))

    def transfer(self, message, sink, cancelled):
        deadline=time.monotonic()+self.settings['download_seconds']
        try:
            with self.open(message,True,timeout=min(self.settings['timeout_seconds'],self.settings['download_seconds'])) as response:
                receipt=json.loads(base64.b64decode(response.headers['X-Codrax-Receipt'],validate=True))
                download_receipt(receipt,message)
                while True:
                    if cancelled():raise WorkbenchError('cancelled',409)
                    if time.monotonic()>=deadline:raise WorkbenchError('timeout',504,retryable=True)
                    block=response.read(1024*1024)
                    if not block:break
                    if sink.size+len(block)>message['expected_size']:raise WorkbenchError('version_content_changed',409)
                    sink.write(block)
            if sink.size!=message['expected_size']:
                raise WorkbenchError('version_content_changed',409,retryable=sink.size<message['expected_size'])
            if sink.digest.hexdigest()!=message['expected_sha256']:
                raise WorkbenchError('version_content_changed',409)
            return receipt
        except WorkbenchError:raise
        except IncompleteRead:
            raise WorkbenchError('version_content_changed',409,retryable=True) from None
        except HTTPError as exc:raise self.http_error(exc.code) from None
        except Exception:raise WorkbenchError('provider_unavailable',503,retryable=True) from None


class VersionCatalog:
    """Only server-stored queries can authorize file selection."""
    def __init__(self,store,provider):self.store,self.provider=store,provider

    def load(self,query_id,project,action):
        if not isinstance(query_id,str):raise WorkbenchError('invalid_version_query')
        with self.store.db() as db:row=db.execute('SELECT value FROM settings WHERE key=?',('version-query:'+query_id,)).fetchone()
        if not row:raise WorkbenchError('version_query_expired',409)
        record=json.loads(row[0])
        if record['project']!=project or record['action']!=action:raise WorkbenchError('invalid_version_query')
        if time.time()-record['created']>900:raise WorkbenchError('version_query_expired',409)
        settings=self.provider.settings
        if record['provider']!=[settings['id'],settings['revision']]:raise WorkbenchError('snapshot_expired',409)
        return record

    def query(self,project,action,parent_id=None,selected_id=None):
        parent=None
        if action=='products':message=options_request('products')
        elif action=='versions':
            parent=self.load(parent_id,project,'products')
            if selected_id not in {x['id'] for x in parent['result']['items']}:raise WorkbenchError('version_selection_unresolved',409)
            message=options_request('versions',product_id=selected_id)
        elif action=='lookup':
            parent=self.load(parent_id,project,'versions')
            products=self.load(parent['parent_id'],project,'products')
            message=selected_lookup_request(products['result'],parent['request']['product_id'],parent['result'],selected_id)
        else:raise WorkbenchError('invalid_version_query')
        result=None;seen=set();cursors=set();deadline=time.monotonic()+self.provider.settings['timeout_seconds']
        maximum=LIMITS['max_files'] if action=='lookup' else MAX_CATALOG_ITEMS
        while True:
            if time.monotonic()>deadline:raise WorkbenchError('timeout',504)
            raw=self.provider.catalog(message,timeout=max(0.1,deadline-time.monotonic()))
            current=(lookup_result(raw,expected_version_id=selected_id) if action=='lookup' else options_result(raw,message))
            if result is None:result=dict(current,items=[])
            if current.get('snapshot_id')!=result.get('snapshot_id') or current['status']!=result['status']:
                raise WorkbenchError('snapshot_expired',409)
            for item in current['items']:
                if item['id'] in seen:raise WorkbenchError('invalid_version_tool_message')
                seen.add(item['id']);result['items'].append(item)
                if len(result['items'])>maximum:raise WorkbenchError('version_catalog_limit_exceeded',507)
            cursor=current.get('next_cursor')
            if cursor is None:result['next_cursor']=None;break
            if cursor in cursors:raise WorkbenchError('invalid_version_tool_message')
            cursors.add(cursor);message=dict(message,cursor=cursor,snapshot_id=current['snapshot_id'])
        # Full selection catalogs can contain several pages; individual wire pages remain bounded.
        query_id=identity('query')
        record=dict(project=project,action=action,parent_id=parent_id,request=message,result=result,
                    provider=[self.provider.settings['id'],self.provider.settings['revision']],created=time.time())
        with self.store.db(write=True) as db:
            rows=db.execute("SELECT key,value FROM settings WHERE key LIKE 'version-query:%'").fetchall()
            for row in rows:
                if time.time()-json.loads(row['value'])['created']>900:db.execute('DELETE FROM settings WHERE key=?',(row['key'],))
            if db.execute("SELECT COUNT(*) FROM settings WHERE key LIKE 'version-query:%'").fetchone()[0]>=1000:
                raise WorkbenchError('capacity_exceeded',507)
            db.execute('INSERT INTO settings(key,value) VALUES(?,?)',('version-query:'+query_id,encode(record)))
        public=dict(result,query_id=query_id)
        if action=='lookup':public['items']=[{key:value for key,value in item.items() if key not in ('file_path','path_prefix')} for item in result['items']]
        return public
