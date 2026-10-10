"""Console progress for bounded tasks; ETA is a throughput estimate, not a deadline."""
import logging
import time


class AnalysisProgress:
    def __init__(self, stage, total, *, logger=None, on_progress=None):
        self.stage,self.total=stage,total
        self.on_progress=on_progress
        self.logger=logger or logging.getLogger('perfsage.pipeline')
        self.started=time.monotonic()
        self.processed=self.failed=self.pending=0
        self.emit('started')

    def advance(self, *, failed=False, pending=False):
        self.processed+=1
        self.failed+=int(failed)
        self.pending+=int(pending)
        self.emit('completed' if self.processed==self.total else 'progress')

    def emit(self, event='heartbeat'):
        if self.on_progress:
            stage,unit={'startup_trace_progress':('parse','traces'),
                        'startup_discovery_progress':('startup_discovery','windows'),
                        'startup_analysis_progress':('startup','startups')}.get(self.stage,(self.stage,'items'))
            self.on_progress(dict(stage=stage,finished=self.processed,total=self.total,unit=unit))
        elapsed=max(0,time.monotonic()-self.started)
        remaining=max(0,self.total-self.processed)
        eta='0.0' if not remaining else 'unknown' if self.processed<3 else '%.1f' % (elapsed/self.processed*remaining)
        label={'case_analysis_progress':'用例分析','frame_execution_progress':'逐帧分析',
               'llm_batch_progress':'模型分析批次','report_publish_progress':'生成六页报告',
               'startup_trace_progress':'启动Trace解析','startup_discovery_progress':'识别启动窗口',
               'startup_analysis_progress':'启动逐次分析'}.get(self.stage,self.stage)
        percent=100*self.processed/self.total if self.total else 100
        estimate='暂无法估算' if eta=='unknown' else eta+'秒'
        self.logger.info('[%s] 已处理 %d/%d（%.1f%%） | 失败 %d | 待处理 %d | 剩余 %d | 已耗时 %.1f秒 | 预计剩余 %s | stage=%s event=%s total=%d processed=%d succeeded=%d failed=%d pending=%d remaining=%d progress_pct=%.1f elapsed_s=%.1f eta_estimate_s=%s',
            label,self.processed,self.total,percent,self.failed,self.pending,remaining,elapsed,estimate,
            self.stage,event,self.total,self.processed,self.processed-self.failed-self.pending,
            self.failed,self.pending,remaining,percent,elapsed,eta)
