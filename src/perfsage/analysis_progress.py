"""Console progress for bounded tasks; ETA is a throughput estimate, not a deadline."""
import logging
import time


class AnalysisProgress:
    def __init__(self, stage, total, *, logger=None):
        self.stage,self.total=stage,total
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
        elapsed=max(0,time.monotonic()-self.started)
        remaining=max(0,self.total-self.processed)
        eta='0.0' if not remaining else 'unknown' if self.processed<3 else '%.1f' % (elapsed/self.processed*remaining)
        self.logger.info('stage=%s event=%s total=%d processed=%d succeeded=%d failed=%d pending=%d remaining=%d progress_pct=%.1f elapsed_s=%.1f eta_estimate_s=%s',
            self.stage,event,self.total,self.processed,self.processed-self.failed-self.pending,
            self.failed,self.pending,remaining,100*self.processed/self.total if self.total else 100,elapsed,eta)
