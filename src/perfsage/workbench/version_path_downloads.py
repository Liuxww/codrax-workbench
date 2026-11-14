"""Configured URL/path acquisition; database tools do not download these bytes."""
import time
import socket
from http.client import HTTPConnection,HTTPSConnection,IncompleteRead
from urllib.parse import urlsplit,quote,unquote
from urllib.request import Request,build_opener,HTTPRedirectHandler,ProxyHandler,HTTPHandler,HTTPSHandler
from urllib.error import HTTPError,URLError
from .contracts import WorkbenchError,fields

BODY_IDLE_SECONDS=60
CONNECT_SECONDS=60


def _download_handlers(deadline):
    """Separate socket connection, header generation and body idle budgets."""
    def remaining():
        budget=deadline-time.monotonic()
        if budget<=0:raise WorkbenchError('timeout',504,retryable=True)
        return budget

    class TransferConnection:
        def connect(self):
            super().connect()
            # Generating a large inode map can precede all response headers.
            try:self.sock.settimeout(remaining())
            except BaseException:
                self.close()
                raise

        def getresponse(self):
            connection_socket=self.sock
            response=super().getresponse()
            try:
                # Keep the socket reference: HTTPConnection releases its own
                # reference for Connection: close, while response owns the file.
                connection_socket.settimeout(min(BODY_IDLE_SECONDS,remaining()))
            except BaseException:
                response.close()
                raise
            return response

    class HTTPTransfer(TransferConnection,HTTPConnection):pass
    class HTTPSTransfer(TransferConnection,HTTPSConnection):pass
    class HTTPDownload(HTTPHandler):
        def http_open(self,request):return self.do_open(HTTPTransfer,request)
    class HTTPSDownload(HTTPSHandler):
        def https_open(self,request):
            return self.do_open(HTTPSTransfer,request,context=self._context)
    return HTTPDownload(),HTTPSDownload()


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


def path_download_url(settings,path):
    return settings['base_url'].rstrip('/')+'/'+quote(unquote(logical_path(path)),safe='/')


def download_path(settings,path,sink,cancelled,seconds,expected_size=0,expected_sha256=None):
    url=path_download_url(settings,path)
    return download_url(url,sink,cancelled,seconds,expected_size,expected_sha256,settings.get('api_key',''))


def download_url(url,sink,cancelled,seconds,expected_size=0,expected_sha256=None,api_key='',progress=None):
    """Stream an owned input; expected_sha256 is retained for API compatibility.

    Completion uses byte counts. The observed digest only names the input.
    Body cancellation polls are limited to once per second; start/completion
    and the caller's pre-publication check remain unconditional.
    """
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args):return None
    headers={}
    if api_key:headers['Authorization']='Bearer '+api_key
    deadline=time.monotonic()+seconds
    if cancelled():raise WorkbenchError('cancelled',409)
    next_cancel_check=time.monotonic()+1.0
    def check_cancelled():
        nonlocal next_cancel_check
        if time.monotonic()>=next_cancel_check:
            if cancelled():raise WorkbenchError('cancelled',409)
            next_cancel_check=time.monotonic()+1.0
    try:
        opener=build_opener(ProxyHandler({}),NoRedirect(),*_download_handlers(deadline))
        with opener.open(Request(url,headers=headers),timeout=min(CONNECT_SECONDS,seconds)) as response:
            declared=response.headers.get('Content-Length')
            if declared is not None:
                if not declared.isdigit():raise WorkbenchError('version_content_changed',409)
                declared=int(declared)
                limit=getattr(sink,'max_bytes',sink.limits['max_upload_bytes'])
                if limit is not None and declared>limit:
                    raise WorkbenchError('capacity_exceeded' if hasattr(sink,'max_bytes') else 'upload_too_large',507)
                if expected_size and declared!=expected_size:raise WorkbenchError('version_content_changed',409)
                if declared and hasattr(sink,'reserve'):sink.reserve(declared)
            last_body_progress=time.monotonic()
            def check_body_deadline():
                now=time.monotonic()
                if now>=deadline:raise WorkbenchError('timeout',504,retryable=True)
                if now-last_body_progress>=BODY_IDLE_SECONDS:
                    raise WorkbenchError('timeout',504,message='下载响应体超过空闲时限未收到数据。',retryable=True)
                return now
            while True:
                check_cancelled()
                check_body_deadline()
                try:block=response.read1(1024*1024)
                except (TimeoutError,socket.timeout):
                    check_body_deadline()
                    raise WorkbenchError('timeout',504,message='下载响应体超过空闲时限未收到数据。',retryable=True) from None
                received_at=check_body_deadline()
                check_cancelled()
                if not block:break
                last_body_progress=received_at
                if expected_size and sink.size+len(block)>expected_size:raise WorkbenchError('version_content_changed',409)
                sink.write(block)
                if progress:progress(sink.size)
        # The loop throttles potentially database-backed cancellation checks.
        # Never carry that cached decision across the completion boundary.
        if cancelled():raise WorkbenchError('cancelled',409)
        if declared is not None and sink.size!=declared:
            raise WorkbenchError('version_content_changed',409,retryable=sink.size<declared)
        if expected_size and sink.size!=expected_size:
            raise WorkbenchError('version_content_changed',409,retryable=sink.size<expected_size)
    except WorkbenchError:raise
    except IncompleteRead:
        raise WorkbenchError('version_content_changed',409,retryable=True) from None
    except HTTPError as exc:
        code={401:'authentication_failed',403:'authentication_failed',404:'object_unavailable'}.get(exc.code,'provider_unavailable')
        name=urlsplit(url).path.rsplit('/',1)[-1][:160]
        error=WorkbenchError(code,503,message='版本文件下载失败：%s（HTTP %d）'%(name,exc.code),
                             retryable=exc.code in (429,500,502,503,504))
        error.http_status=exc.code
        raise error from exc
    except (TimeoutError,socket.timeout):raise WorkbenchError('timeout',504,retryable=True) from None
    except URLError as exc:
        if isinstance(exc.reason,(TimeoutError,socket.timeout)):raise WorkbenchError('timeout',504,retryable=True) from None
        raise WorkbenchError('provider_unavailable',503,retryable=True) from None
    except OSError:raise WorkbenchError('provider_unavailable',503,retryable=True) from None
