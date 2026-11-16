"""Publish recoverable summary snapshots through the existing publication fence."""
import logging
import json
from contextlib import nullcontext
from pathlib import Path
from time import time
from threading import RLock

from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from .execution_control import check_cancelled

LOG=logging.getLogger(__name__)
NAME='summary-progress.json'


def _summary_requested(manifest,capture_case_receipt):
    config=manifest.get('config') or {}
    return (not capture_case_receipt and config.get('summary_architecture')=='langchain-framewise-codrax/1'
            and config.get('analysis_intensity')!='low')


def summary_publication_pending(manifest,result,marker,*,capture_case_receipt=False):
    """Whether saved native success still lacks its required summary receipt."""
    if not _summary_requested(manifest,capture_case_receipt):return False
    from .version_summary import _eligible
    if not _eligible(manifest,result):return False
    run_id=manifest.get('run_id') or result.get('run_id')
    return not (run_id and isinstance(marker,dict) and marker.get('run_id')==run_id
                and marker.get('terminal_published') is True)


def summary_run_pending(run,*,capture_case_receipt=False):
    """Read saved metadata only; absent analysis cannot prove resumability."""
    from .run_store import read_json
    from .result_store import ResultReader
    from ijson.common import JSONError
    run=Path(run)
    try:
        manifest=read_json(run/'import.json')
        if (not isinstance(manifest,dict) or not isinstance(manifest.get('config'),dict)
                or not _summary_requested(manifest,capture_case_receipt)):return False
        result=ResultReader(run/'analysis.json').read(('kind','frame_card_schema','overview','run_id'))
        if (not isinstance(result,dict) or not manifest.get('run_id')
                or result.get('run_id')!=manifest['run_id'] or manifest['run_id']!=run.name):return False
        marker=None
        try:
            with (run/NAME).open('rb') as stream:payload=stream.read(16385)
            if len(payload)<=16384:marker=json.loads(payload)
        except (OSError,ValueError,TypeError):pass
        return summary_publication_pending(manifest,result,marker,capture_case_receipt=capture_case_receipt)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,JSONError):return False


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
            from .operation_agent_summary import pending_summary_snapshot
            snapshot=pending_summary_snapshot(result,self.context.manifest.get('config') or {})
            persist_analysis(self.context,ValidatedAnalysis(result=snapshot,groups=[]),finding_reader=lambda:iter(self.rows),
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
