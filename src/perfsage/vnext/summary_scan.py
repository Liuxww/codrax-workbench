"""One bounded native frame query, with turn-local reuse and no result files."""
from threading import Lock
from contextlib import nullcontext
from pathlib import Path

from perfsage import native_unit
from .importer import detect


def scan_operation_clip(clip,source,configuration,cancelled):
    """Read the bounded exported operation into the native frame catalogue only."""
    identity={key:source[key] for key in ('source_id','side','platform','frame_platform','analysis_platform') if key in source}
    identity.update(path=clip['path'],format='text_ftrace')
    request=dict(schema='native-summary-frame-scan-request/1',source=identity,
        configuration=configuration,thread_id=clip['thread_id'],start_ns=clip['start_ns'],end_ns=clip['end_ns'],
        operation_context_only=True)
    if clip.get('timing_segment'):request['timing_segment']=clip['timing_segment']
    return native_unit.execute(request,cancelled=cancelled)


class SummaryFrameScans:
    def __init__(self,sources,configuration):
        self.sources={source['source_id']:source for source in sources}
        self.configuration=configuration
        self.cache={}
        self.lock=Lock()
        self.source_inputs=None

    @staticmethod
    def _verify(source,check):
        check()
        with Path(source['path']).open('rb'):pass

    def scan(self,frame,check,offset_ms=0,duration_ms=0):
        check()
        if any(type(v) is not int or v<0 for v in (offset_ms,duration_ms)) or duration_ms>30000:
            raise ValueError('scan offsets must be nonnegative integer milliseconds; duration <=30000')
        scope=frame.get('scope') or {}
        start,end=scope.get('operation_start_us'),scope.get('operation_end_us')
        if type(start) is not int or type(end) is not int or end<=start:
            return dict(status='unavailable',reason='saved operation time boundaries unavailable')
        source=self.sources.get(frame.get('source_id'))
        if source is None:return dict(status='unavailable',reason='frozen native source unavailable')
        begin=start*1000+offset_ms*1000000
        finish=min(end*1000,begin+duration_ms*1000000) if duration_ms else end*1000
        if begin<start*1000 or finish<=begin or finish-begin>30000000000:
            raise ValueError('select a window inside the saved operation of at most 30000 ms')
        tid=frame.get('thread_id')
        if type(tid) is not int or tid<=0:raise ValueError('saved frame thread identity unavailable')
        key=(source['source_id'],tid,begin,finish)
        with self.lock:cached=self.cache.get(key)
        if cached is not None:return cached
        borrowed=self.source_inputs.borrow([source['source_id']],check) if self.source_inputs is not None else nullcontext(self.sources)
        with borrowed as actual_sources:
            source=dict(actual_sources[source['source_id']]);self._verify(source,check)
            if not source.get('format'):source['format']=detect(source['path'],max_bytes=1024*1024)
            if source['format'] not in ('text_ftrace','openharmony_sys'):
                return dict(status='unavailable',reason='light scan requires native SYS or plain ftrace')
            check()
            result=native_unit.execute(dict(schema='native-summary-frame-scan-request/1',source=source,
                configuration=self.configuration,thread_id=tid,start_ns=begin,end_ns=finish),
                cancelled=lambda:(check() or False))
        check()
        with self.lock:
            if len(self.cache)>=8:self.cache.pop(next(iter(self.cache)))
            self.cache[key]=result
        return result

    def close(self):
        with self.lock:self.cache.clear()
