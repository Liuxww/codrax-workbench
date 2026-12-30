"""Serve an already authorized, projected Trace HTML file.

Keep published bytes immutable. The iframe streams its selected platform.
Large downloads pack each platform separately. Unknown templates pass through.
"""
from base64 import b64encode
from dataclasses import dataclass
import gzip
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import time
import zlib

from fastapi.responses import FileResponse, StreamingResponse

from .contracts import WorkbenchError
from .report_references import CARD_SECTIONS
from .report_snapshots import VIEW_IDLE_SECONDS, VIEW_MARKER, revision_directory


SECTION = b'<template data-platform-report="'
END = b'</template>'
PAYLOAD = b'<script type="application/json" data-platform-payload>'
SINGLE = b'<script>const REPORT_DATA = '
SCRIPT = b'<script>/* Frame-key-bound evidence, not a standalone Trace explorer. */'
LEGACY_READER = b"const REPORT_DATA = JSON.parse(selectedSection.content.querySelector('[data-platform-payload]').textContent);"
PACK_BLOCK = 4 * 1024 * 1024
READER_END = b"selectedSection.content.querySelector('[data-platform-payload]').remove();"
RUN = """<script>
const progress=document.createElement('p');
progress.style.cssText='text-align:center;padding:3em';
progress.textContent='正在载入平台数据…';
document.querySelector('main').before(progress);
Promise.resolve(REPORT_DATA).then(REPORT_DATA=>{
progress.remove();
""".encode()
DONE = """
}, error=>{
  progress.textContent='平台数据加载失败，请重新打开报告。'+error.message;
});
""".encode()
CLOSE = b'</script>'
BLOCK = re.compile(rb'<script type="application/(gzip|json)" id="(codrax-(?:answer|trace-window|frame-evidence|baseline-evidence)-[0-9]+)">')
MISSING = "if(!node)throw new Error('报告证据数据缺失');".encode()
# Keep the saved report in charge of restoring the dialog and its scroll position.
SUMMARY_RETURN = b"""<script>
(() => {
  const button=document.getElementById('frameReturnToOperationSummary');
  const params=new URLSearchParams(location.search);
  const load_id=params.get('load_id');
  if(!button || parent===window || !load_id || !params.has('summary_return'))return;
  button.style.display='none';
  new MutationObserver(()=>{
    parent.postMessage({type:'perfsage.summary-return-visible',load_id,visible:!button.hidden},'*');
  }).observe(button,{attributeFilter:['hidden']});
  window.addEventListener('message',event=>{
    if(event.source===parent && event.data?.type==='perfsage.return-to-summary' &&
       event.data.load_id===load_id && !button.hidden)button.click();
  });
})();
</script>"""
# Reuse the saved reader's decompressor, recursive window resolution and LRU.
# The opaque sandbox cannot fetch. Only its authenticated parent reads parts.
BRIDGE = """
    if(!node){
      const load_id=new URLSearchParams(location.search).get('load_id');
      const token='__TOKEN__';
      // resolveWindows asks for both sides synchronously. Pair those reads
      // before posting, without delaying unrelated frame or answer requests.
      const windowKey=key.startsWith('codrax-trace-window-');
      const pair=windowKey && savedEvidence.pendingWindow;
      const keys=pair?pair.keys:[key];
      if(pair){
        keys.push(key);
        savedEvidence.pendingWindow=null;
      }
      const request=pair?pair.request:new Promise((resolve,reject)=>{
        function finish(){
          clearTimeout(timer);
          window.removeEventListener('message',receive);
        }
        function receive(event){
          const reply=event.data;
          if(event.source!==parent||reply?.type!=='perfsage.report-part-result'||
             reply.load_id!==load_id||reply.key!==keys[0]||reply.token!==token)return;
          finish();
          if(typeof reply.body==='string')resolve(reply);
          else reject(Object.assign(new Error(reply.error||'报告证据加载失败，请刷新页面重试'),{retryable:reply.retryable}));
        }
        const timer=setTimeout(()=>{
          finish();
          reject(Object.assign(new Error('报告证据加载超时，请重试'),{retryable:true}));
        },60000);
        window.addEventListener('message',receive);
        queueMicrotask(()=>{
          if(savedEvidence.pendingWindow?.keys===keys)savedEvidence.pendingWindow=null;
          parent.postMessage({type:'perfsage.report-part',load_id,key,token,
            bundle:key.includes('-evidence-')||keys.length===2,extra:keys[1]},'*');
        });
      }).then(reply=>reply.bundle?JSON.parse(reply.body):{[key]:reply.packed?reply.body:JSON.parse(reply.body)});
      if(windowKey&&!pair)savedEvidence.pendingWindow={keys,request};
      const result=request.then(async blocks=>{
        const value=blocks[key];
        if(typeof value==='string')return decompressEvidence(value);
        for(const side of ['target','baseline']){
          const ref=value[side]?._codrax_lazy_window;
          if(ref && Object.hasOwn(blocks,ref)){
            const block=blocks[ref];
            value[side]=typeof block==='string'?await decompressEvidence(block):block;
          }
        }
        return decode(value);
      });
      lazyEvidence.set(key,result);
      while(lazyEvidence.size>8)lazyEvidence.delete(lazyEvidence.keys().next().value);
      result.catch(()=>{if(lazyEvidence.get(key)===result)lazyEvidence.delete(key);});
      return result;
    }
""".encode()


@dataclass
class View:
    ranges: tuple
    start: int
    end: int
    path: Path
    payload: tuple = ()
    marked_at: float = 0

    @property
    def active_revision(self):
        if time.time() - self.marked_at < VIEW_IDLE_SECONDS:
            return revision_directory(self.path)


def _platform_scripts(html, start, end):
    """Use the bundled reader for both historical and current multi-platform reports."""
    pos = html.find(b'const REPORT_DATA = ', start, end)
    stop = html.find(READER_END, pos, end)
    if pos < 0 or stop < 0 or not html[pos:pos+len(LEGACY_READER)].startswith(
            (LEGACY_READER, b'const REPORT_DATA = (() => {')):
        return ()
    from ..reporting import ReportRenderer
    reader = (ReportRenderer().static_dir / 'platform_payload.js').read_bytes()
    return ((start, pos), reader, (stop, end))


def full_report(path, *, headers=None, filename=None):
    response = FileResponse(path, media_type='text/html', headers=headers, filename=filename)
    if path.stat().st_size < PACK_BLOCK:
        return response
    with path.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as html:
        stamp = _stamp(os.fstat(stream.fileno()))
        first = html.find(SECTION, 0, 2*1024*1024)
        if first < 0:
            return response
        script = html.rfind(SCRIPT)
        tail = html.rfind(END, first, script)
        close = html.find(CLOSE, script)
        if script < 0 or tail < 0 or close < 0 or not (scripts := _platform_scripts(html,tail,script)):
            return response
        pieces = []
        start = 0
        pos = first
        while (pos := html.find(PAYLOAD, pos, tail)) >= 0:
            content = pos + len(PAYLOAD)
            end = html.find(CLOSE, content, tail)
            if end < 0:
                return response
            pieces.extend(((start,pos), b'<template data-platform-payload>', (content,end,True), END))
            start = pos = end + len(CLOSE)
        if not pieces:
            return response
        pieces.extend(((start,tail),*scripts,RUN,(script+len(b'<script>'),close),DONE,(close,len(html))))
    # The saved artifact is immutable. A patched stream cannot serve byte ranges.
    headers = dict(response.headers)
    headers.pop('accept-ranges', None)
    return StreamingResponse(_stream(path, stamp, pieces, False), media_type='text/html', headers=headers)


def _layout(html, platform, path, token=None):
    # Search from both ends so the first view can skip even very large windows.
    script = html.rfind(SCRIPT)
    if script < 0:
        return None
    hook = html.find(MISSING, script)
    if hook < 0 or html.find(b'function savedEvidence(key,decode=value=>value)',script,hook) < 0:
        return None
    first = html.find(SECTION, 0, min(script, 2*1024*1024))
    if first < 0:
        payload = html.find(SINGLE, 0, script)
        if payload < 0:
            return None
        before = ()
        begin = 0
        tail = script
        limit = script
    else:
        last = html.rfind(SECTION, first, script)
        begin = first
        if platform:
            selected = html.find(SECTION + platform.encode() + b'">', first, script)
            if selected >= 0:
                begin = selected
        payload = html.find(PAYLOAD, begin, script)
        limit = html.find(END, payload, script)
        final = html.rfind(END, last, script)
        if payload < 0 or limit <= payload or final < limit:
            return None
        before = ((0,first),)
        tail = final
    close = html.find(CLOSE, payload, limit)
    if close < 0:
        return None
    start = close + len(CLOSE)
    end = start
    if BLOCK.match(html,start,limit):
        end = html.rfind(CLOSE,start,limit) + len(CLOSE)
        if end <= start or limit-end > 128 or html[end:limit].strip():
            return None
    elif limit-start > 128 or html[start:limit].strip():
        return None
    # Older compact reports (including those predating feedback) keep the
    # same page-local visibleFrames and original items in the renderer closure.
    resume = hook+len(MISSING)
    suffix = ((resume,len(html)),)
    card = html.find(b'function frameCard(i,idx,index,side){', resume)
    if card >= 0 and html.find(b'perfsage.frame-chat',card) < 0:
        title = html.find(b'${badge}${priorityBadge}',card)
        listener = b"frlist?.addEventListener('click',async event=>{"
        handler = html.find(listener,card)
        if card < title < handler and html.find(b'visibleFrames.map(',handler) >= 0:
            insert = handler + len(listener)
            suffix = ((resume,title), '<button type="button" class="pager-btn" data-chat-card="${index}">对此帧提问</button>'.encode(),
                      (title,insert), """
    const ask=event.target.closest('[data-chat-card]');
    if(ask){
      const item=visibleFrames[Number(ask.dataset.chatCard)];
      const section=document.querySelector('[data-app-platform][aria-pressed="true"]')?.dataset.appPlatform||'report';
      const side=frSide?.value||'target';
      parent.postMessage({type:'perfsage.frame-chat',load_id:new URLSearchParams(location.search).get('load_id'),
        frame:{section,side,index:items.indexOf(item)},
        label:[side==='baseline'?'基线帧':'目标帧',item.interval_label||frameDisplayName(item),item.app_name,item.test_scene_name,item.atom_scene_operation].filter(Boolean).join(' · ')},'*');
      return;
    }
""".encode(), (insert,len(html)))
    # Preserve the selected template's closing tag and the shared navigation.
    if first >= 0 and token and (scripts := _platform_scripts(html,tail,script)):
        stop = html.find(CLOSE, script)
        placeholder = b'<template data-platform-payload data-view="'+token.encode()+b'"></template>'
        ranges = before+((begin,payload),placeholder,(end,limit),*scripts,SUMMARY_RETURN,
                         RUN,(script+len(b'<script>'),hook),None,*suffix[:-1],
                         (suffix[-1][0],stop),DONE,(stop,len(html)))
        return View(ranges,start,end,path,(payload+len(PAYLOAD),close))
    return View(before+((begin,start),(end,limit),(tail,script),SUMMARY_RETURN,(script,hook),None,*suffix),start,end,path)


def _parts(html, view):
    entries = {}
    pos = view.start
    while pos < view.end:
        block = BLOCK.match(html,pos,view.end)
        if not block:
            raise WorkbenchError('artifact_changed',409)
        stop = html.find(CLOSE,block.end(),view.end)
        if stop < 0:
            raise WorkbenchError('artifact_changed',409)
        entries[block[2].decode()] = (block.end(), stop, block[1]==b'gzip')
        pos = stop + len(CLOSE)
    return entries


def _stamp(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _bundle(html, parts, key, extra):
    """Stream at most one frame and its two windows from this platform."""
    start,end,packed = parts[key]
    keys = [key]
    if key.startswith(('codrax-frame-evidence-', 'codrax-baseline-evidence-')) and not packed:
        evidence = json.loads(html[start:end])
        for side in ('target','baseline'):
            ref = (evidence.get(side) or {}).get('_codrax_lazy_window')
            if ref and ref not in keys:
                keys.append(ref)
    elif key.startswith('codrax-trace-window-') and extra:
        keys.append(extra)
    else:
        raise WorkbenchError('not_found',404)
    pieces = [b'{']
    for i,name in enumerate(keys):
        if i and (not name.startswith('codrax-trace-window-') or name not in parts):
            raise WorkbenchError('not_found',404)
        start,end,packed = parts[name]
        prefix = (b',' if i else b'') + b'"' + name.encode() + b'":'
        if packed:
            pieces.extend((prefix+b'"',(start,end),b'"'))
        else:
            pieces.extend((prefix,(start,end)))
    pieces.append(b'}')
    return pieces


def _stream(path, stamp, pieces, compress):
    encoder = zlib.compressobj(1,wbits=31) if compress else None
    with path.open('rb') as stream:
        if _stamp(os.fstat(stream.fileno())) != stamp:
            raise WorkbenchError('artifact_changed',409)
        for piece in pieces:
            if isinstance(piece, bytes):
                data = encoder.compress(piece) if encoder else piece
                if data:
                    yield data
                continue
            start,end,*pack = piece
            stream.seek(start)
            while start < end:
                chunk = stream.read(min(PACK_BLOCK if pack else 256*1024,end-start))
                if not chunk:
                    raise WorkbenchError('artifact_changed',409)
                start += len(chunk)
                if pack:
                    chunk = b'<script type="application/gzip">'+b64encode(gzip.compress(chunk,compresslevel=1,mtime=0))+CLOSE
                data = encoder.compress(chunk) if encoder else chunk
                if data:
                    yield data
        if encoder:
            yield encoder.flush()


def _accepts_gzip(header):
    for item in header.lower().split(','):
        name, *params = item.strip().split(';')
        if name.strip() == 'gzip':
            return not params or bool(re.fullmatch(r'\s*q\s*=\s*(?:1(?:\.0*)?|0\.\d*[1-9]\d*)\s*',params[0]))
    return False


def online_view(store,path,request,headers,*,scope=None):
    from ..stage_cache_vnext import _native_path
    params = request.query_params
    part = params.get('part')
    streamed = params.get('payload') == 'stream'
    platform = params.get('app_platform','')
    if platform not in CARD_SECTIONS[1:]:
        platform = ''
    native_path=Path(_native_path(path)) if os.name=='nt' and len(str(path))>=260 else path
    with native_path.open('rb') as stream:
        stamp = _stamp(os.fstat(stream.fileno()))
        token = hashlib.sha256(repr((str(path),stamp,platform,streamed)).encode()).hexdigest()
        if part is not None and params.get('view') != token:
            raise WorkbenchError('artifact_changed',409)
        view = None
        if stamp[2]:
            with mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ) as html:
                view = store.online_layouts.get((scope,token),lambda:_layout(html,platform,path,token if streamed else None))
                if part == 'platform-payload':
                    if not view or not view.payload:
                        raise WorkbenchError('not_found',404)
                    pieces = (view.payload,)
                elif part is not None and view:
                    parts = store.online_parts.get(token,lambda:_parts(html,view))
                    entry = parts.get(part)
                    if not entry:
                        raise WorkbenchError('not_found',404)
                    if params.get('bundle') == '1':
                        pieces = _bundle(html,parts,part,params.get('extra'))
    if not view:
        if part is not None:
            raise WorkbenchError('not_found',404)
        return FileResponse(native_path,media_type='text/html',headers=headers)
    # Keep the displayed revision between requests, without writing once per frame.
    now = time.time()
    if (view.payload or view.end > view.start) and now - view.marked_at >= 60 and (revision := revision_directory(path)):
        (revision / VIEW_MARKER).touch()
        view.marked_at = now
    headers = dict(headers, Vary='Accept-Encoding')
    headers['Content-Security-Policy'] += "; frame-ancestors 'self'"
    compress = _accepts_gzip(request.headers.get('accept-encoding',''))
    if part is None:
        pieces = tuple(BRIDGE.replace(b'__TOKEN__',token.encode()) if p is None else p for p in view.ranges)
        media = 'text/html'
    elif part == 'platform-payload':
        media = 'application/json'
        headers['X-Report-Part'] = 'platform'
    elif params.get('bundle') == '1':
        media = 'application/json'
        headers['X-Report-Part'] = 'bundle'
    else:
        start,end,packed = entry
        pieces = ((start,end),)
        media = 'text/plain'
        headers['X-Report-Part'] = 'gzip' if packed else 'json'
        compress = compress and not packed and end-start > 1024
    if compress:
        headers['Content-Encoding'] = 'gzip'
    else:
        headers['Content-Length'] = str(sum(len(p) if isinstance(p,bytes) else p[1]-p[0] for p in pieces))
    return StreamingResponse(_stream(native_path,stamp,pieces,compress),media_type=media,headers=headers)
