"""Publish recoverable summary snapshots through the existing publication fence."""
import logging
from contextlib import nullcontext
from pathlib import Path
from time import time
from threading import RLock

from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from .execution_control import check_cancelled

LOG=logging.getLogger(__name__)
NAME='summary-progress.json'


class SummaryPublication:
    def __init__(self,context,result,rows,cancelled,*,total=0):
        self.context,self.result,self.rows,self.cancelled=context,result,rows,cancelled
        self.lock=RLock()
        self.state=dict(stage='summarizing',run_id=context.manifest['run_id'],summary_unbounded=True,started_at=time(),finished=0,
            total=total,unit='operations',report_available=False,revision=0)

    def _notify(self):
        path=Path(self.context.run)/NAME
        try:
            # A superseded attempt must not restore its unbounded marker after
            # the new owner has cleared it to resume native computation.
            with getattr(self.context,'publication_guard',nullcontext)():
                check_cancelled(self.cancelled)
                atomic_json(path,self.state,ensure_ascii=False)
        except native_unit.NativeUnitCancelled:raise
        except Exception:
            check_cancelled(self.cancelled);LOG.exception('stage=summary_progress status=deferred')
        observer=getattr(self.context,'summary_observer',None)
        if observer is not None:
            try:observer(dict(self.state))
            except native_unit.NativeUnitCancelled:raise
            except Exception:
                check_cancelled(self.cancelled);LOG.exception('stage=summary_report_registration status=deferred')

    def __enter__(self):
        self._notify()
        return self

    def refresh(self,result,*,finished,total=None):
        # Frame completions can arrive from different operation workers.
        with self.lock:return self._refresh(result,finished=finished,total=total)

    def _refresh(self,result,*,finished,total=None):
        check_cancelled(self.cancelled)
        self.state.update(finished=finished,**({'total':total} if total is not None else {}))
        try:
            from .run_publication import persist_analysis
            from .run_pipeline import ValidatedAnalysis
            persist_analysis(self.context,ValidatedAnalysis(result=result,groups=[]),finding_reader=lambda:iter(self.rows),
                cancelled=self.cancelled,terminal=False)
            self.state.update(report_available=True,revision=self.state['revision']+1)
            self.state.pop('refresh_error',None)
        except native_unit.NativeUnitCancelled:raise
        except Exception as error:
            check_cancelled(self.cancelled)
            self.state['refresh_error']=dict(code='report_refresh_failed',type=type(error).__name__)
            LOG.exception('stage=summary_report_refresh status=deferred; investigation continues')
        self._notify()

    def published(self):
        """Only the outer successful final publication may seal recovery."""
        with self.lock:
            self.state.update(terminal_published=True)
            self._notify()

    def __exit__(self,kind,error,traceback):
        # The outer terminal publication still owns success/failure and the lease.
        with self.lock:
            self.state.update(stage='summary_finalization',summary_complete=kind is None)
            self._notify()
