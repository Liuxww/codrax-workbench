"""Throttled operator-facing backup progress; no archive decisions."""
import time


class BackupProgress:
    def __init__(self, *, clock=time.monotonic, emit=None):
        self.clock=clock
        self.emit=emit or (lambda message:print(message,flush=True))
        self.last_time=None
        self.last_phase=None
        self.write_started=None

    def __call__(self,event):
        now=self.clock();phase=event['phase']
        if phase=='write' and self.write_started is None:self.write_started=now
        if self.last_phase==phase and self.last_time is not None and now-self.last_time<1:return
        self.last_phase=phase;self.last_time=now
        if phase=='starting':message='备份：开始，等待工作区锁'
        elif phase=='snapshot':
            message='备份：数据库快照 %s，%s/%s 页' % (event['file'],event['pages'],event['total_pages'])
        elif phase=='scan':message='备份：扫描托管文件，已登记 %s 个文件' % event['files']
        elif phase=='skipped':message='备份：跳过已消失文件 %s' % event['file']
        elif phase=='excluded':message='备份：排除%s %s' % ('原始 Trace' if event.get('reason')=='raw_trace' else '已完成任务的可重建数据',event['file'])
        elif phase=='capacity':message='备份：预计需要 %.2f GiB，可用 %.2f GiB，文件 %s' % (event['bytes']/1024**3,event['free_bytes']/1024**3,event['files'])
        else:
            copied=event['bytes'];total=event['total_bytes']
            elapsed=max(now-(self.write_started if self.write_started is not None else now),0.001)
            message='备份：%s %.1f%%，%.1f/%.1f MiB，文件 %s/%s，%.1f MiB/s' % (
                '完成' if phase=='complete' else '写入',100*copied/max(total,1),
                copied/1048576,total/1048576,event['files'],event['total_files'],copied/1048576/elapsed)
        self.emit(message)
