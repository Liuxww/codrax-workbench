"""Configured URL/path acquisition; database tools do not download these bytes."""
import time
from urllib.parse import urlsplit,quote,unquote
from urllib.request import Request,build_opener,HTTPRedirectHandler,ProxyHandler
from urllib.error import HTTPError,URLError
from .contracts import WorkbenchError,fields


def logical_path(value):
    if not isinstance(value,str) or not value.strip() or len(value)>4096:
        raise WorkbenchError('invalid_version_path')
    path=value.strip('/')
    if not path or '\\' in path or any(ord(c)<32 for c in path) or '?' in path or '#' in path or ':' in path:
        raise WorkbenchError('invalid_version_path')
    decoded=path
    for _ in range(4):
        next_value=unquote(decoded)
        if next_value==decoded:break
        decoded=next_value
    if '%' in decoded or any(p in ('','.','..') for p in decoded.split('/')) or any(c in decoded for c in '\\:?#'):
        raise WorkbenchError('invalid_version_path')
    return decoded


def validate_download(value):
    fields(value,('base_url','operations_suffix','io_map_suffix','api_key'),('base_url','operations_suffix','io_map_suffix'))
    result=dict(value)
    try:
        url=urlsplit(result['base_url']);url.port
        valid=url.scheme in ('http','https') and url.hostname and not(url.username or url.password or url.query or url.fragment)
    except (TypeError,ValueError):valid=False
    if not valid or any(c.isspace() for c in result['base_url']):raise WorkbenchError('invalid_version_download')
    result['operations_suffix']=logical_path(result['operations_suffix'])
    result['io_map_suffix']=logical_path(result['io_map_suffix'])
    result.setdefault('api_key','')
    if not isinstance(result['api_key'],str) or any(c in result['api_key'] for c in '\r\n'):raise WorkbenchError('invalid_version_download')
    return result


def download_path(settings,path,sink,cancelled,seconds,expected_size=0,expected_sha256=None):
    url=settings['base_url'].rstrip('/')+'/'+quote(unquote(logical_path(path)),safe='/')
    return download_url(url,sink,cancelled,seconds,expected_size,expected_sha256,settings.get('api_key',''))


def download_url(url,sink,cancelled,seconds,expected_size=0,expected_sha256=None,api_key='',progress=None):
    """Stream an admitted HTTP URL to an owned sink without redirects or proxies."""
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args):return None
    headers={}
    if api_key:headers['Authorization']='Bearer '+api_key
    deadline=time.monotonic()+seconds
    if cancelled():raise WorkbenchError('cancelled',409)
    try:
        opener=build_opener(ProxyHandler({}),NoRedirect())
        # urllib applies this to response-header/body waits as well as connect.
        # Auxiliary endpoints can generate their operation/inode data for 30s.
        with opener.open(Request(url,headers=headers),timeout=min(60,seconds)) as response:
            declared=response.headers.get('Content-Length')
            if declared is not None:
                if not declared.isdigit():raise WorkbenchError('version_content_changed',409)
                declared=int(declared)
                if declared>sink.limits['max_upload_bytes']:raise WorkbenchError('upload_too_large',507)
                if expected_size and declared!=expected_size:raise WorkbenchError('version_content_changed',409)
            while True:
                if cancelled():raise WorkbenchError('cancelled',409)
                if time.monotonic()>=deadline:raise WorkbenchError('timeout',504,retryable=True)
                block=response.read1(1024*1024)
                if not block:break
                if expected_size and sink.size+len(block)>expected_size:raise WorkbenchError('version_content_changed',409)
                sink.write(block)
                if progress:progress(sink.size)
        if declared is not None and sink.size!=declared:raise WorkbenchError('version_content_changed',409)
        if expected_size and sink.size!=expected_size:raise WorkbenchError('version_content_changed',409)
        if expected_sha256 and sink.digest.hexdigest()!=expected_sha256:raise WorkbenchError('version_content_changed',409)
    except WorkbenchError:raise
    except HTTPError as exc:
        code={401:'authentication_failed',403:'authentication_failed',404:'object_unavailable'}.get(exc.code,'provider_unavailable')
        raise WorkbenchError(code,503,retryable=exc.code in (429,500,502,503,504)) from None
    except TimeoutError:raise WorkbenchError('timeout',504,retryable=True) from None
    except URLError as exc:
        if isinstance(exc.reason,TimeoutError):raise WorkbenchError('timeout',504,retryable=True) from None
        raise WorkbenchError('provider_unavailable',503,retryable=True) from None
    except OSError:raise WorkbenchError('provider_unavailable',503,retryable=True) from None
