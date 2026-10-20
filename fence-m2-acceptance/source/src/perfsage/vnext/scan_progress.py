"""Thread-safe import progress; content identity and inspection stay in importer."""
from collections import Counter
import json
import sys
from threading import Event, Lock, Thread
from time import monotonic


class ScanProgress:
    def __init__(self, sides, *, stream=None, heartbeat_seconds=10, identity_counts=None, deferred_count=0):
        self.total = Counter(sides)
        self.done = Counter()
        self.failed = Counter()
        self.active = {}
        self.stream = sys.stderr if stream is None else stream
        self.started = monotonic()
        self.last_emit = self.started
        self.lock = Lock()
        self.stop = Event()
        self.heartbeat_seconds = heartbeat_seconds
        self.thread = None
        self.identity_counts=identity_counts
        self.deferred_count=deferred_count

    def __enter__(self):
        with self.lock:self._emit('开始')
        self.thread = Thread(target=self._heartbeat, name='trace-scan-progress', daemon=True)
        self.thread.start()
        return self

    def _heartbeat(self):
        while not self.stop.wait(self.heartbeat_seconds):
            with self.lock:self._emit('扫描中')

    def begin(self, token, path, side):
        with self.lock:
            self.active[token] = (str(path), side)
            if len(self.active) == 1 and not sum(self.done.values()):self._emit('扫描中')

    def finish(self, token, side, failed=False):
        with self.lock:
            self.active.pop(token, None)
            self.done[side] += 1
            self.failed[side] += int(failed)
            if self.done[side] == self.total[side] or monotonic()-self.last_emit >= 2:
                self._emit('扫描中')

    def _emit(self, event):
        self.last_emit = monotonic()
        parts = ['[Trace导入扫描] '+event]
        if self.identity_counts is not None:
            fast,full=self.identity_counts
            if self.deferred_count:
                parts.append('路径登记 %d份（待格式验证） | 属性校验 %d份 | 全量校验 %d份' %
                             (self.deferred_count,fast-self.deferred_count,full))
            else:parts.append('属性校验 %d份 | 全量校验 %d份' % self.identity_counts)
        for side, label in (('target', '目标'), ('baseline', '基线')):
            files = [path for path, role in self.active.values() if role == side]
            current = json.dumps(files[:3], ensure_ascii=False) if files else (
                '已完成' if self.done[side] == self.total[side] else '等待扫描')
            parts.append('%s 已扫描 %d/%d | 失败/不支持 %d | 当前文件 %s%s' %
                (label, self.done[side], self.total[side], self.failed[side], current,
                 '（另有%d个扫描中）' % (len(files)-3) if len(files)>3 else ''))
        parts.append('已耗时 %.1f秒' % (self.last_emit-self.started))
        print(' | '.join(parts), file=self.stream, flush=True)

    def __exit__(self, exc_type, *_):
        self.stop.set()
        if self.thread is not None:self.thread.join()
        with self.lock:self._emit('中断' if exc_type else '完成')
