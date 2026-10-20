"""Preparation progress only; no filesystem access or identity decisions."""
import time
import logging
from threading import RLock

LOG=logging.getLogger(__name__)


class PreparationStage:
    """Attempt stderr diagnostics; no separate log file or background ticker."""
    def __init__(self,stage,**fields):
        self.stage,self.fields=stage,fields
        self.started=time.monotonic()
        self.last=self.started
        self.closed=False
        self.lock=RLock()
        self.emit('started')

    def emit(self,status,**values):
        now=time.monotonic()
        details=dict(self.fields,**values)
        LOG.warning('stage=%s status=%s elapsed_s=%.3f %s',self.stage,status,
                    max(0,now-self.started),' '.join('%s=%s'%(key,value) for key,value in details.items()))
        self.last=now

    def update(self,**fields):
        with self.lock:
            if self.closed:return
            self.fields.update(fields)
            if time.monotonic()-self.last>=5:self.emit('running')

    def finish(self,status='completed',**fields):
        with self.lock:
            if not self.closed:
                self.fields.update(fields)
                self.emit(status)
                self.closed=True

    def __enter__(self):return self
    def __exit__(self,kind,error,traceback):
        code=getattr(error,'code',None)
        self.finish('cancelled' if code=='cancelled' else 'failed' if error else 'completed',
                    **dict(error_code=code or type(error).__name__) if error else {})


class InputProgress:
    def __init__(self,callback,*,workers=None,dataset_id=None):
        self.callback=callback
        self.last=0
        self.stage=None
        self.diagnostic=None
        self.fields=dict(workers=max(1,int(workers or 1)),dataset_id=dataset_id)

    def __enter__(self):return self
    def __exit__(self,kind,error,traceback):
        if self.diagnostic:self.diagnostic.__exit__(kind,error,traceback)

    def finish(self):
        if self.diagnostic:self.diagnostic.finish()

    def report(self,stage,finished,total=None,current_file=None,*,force=False,
               scanned_directories=None,scanned_files=None,found_counts=None,diagnostics=None):
        now=time.monotonic()
        fields=dict(self.fields,finished=finished)
        if total is not None:fields['total']=total
        if current_file:
            name=str(current_file).replace('\\','/').rsplit('/',1)[-1].split('?',1)[0].split('#',1)[0]
            fields['current_file']=repr(name)
        if found_counts is not None:fields.update(found_counts)
        if diagnostics is not None:fields.update(diagnostics)
        if scanned_directories is not None:fields['scanned_directories']=scanned_directories
        if scanned_files is not None:fields['scanned_files']=scanned_files
        if not self.diagnostic or self.stage!=stage:
            if self.diagnostic:self.diagnostic.finish()
            self.diagnostic=PreparationStage(stage,**fields)
        else:self.diagnostic.update(**fields)
        if not force and stage==self.stage and now-self.last<.5:return
        execution=dict(stage=stage,finished=finished,unit='files')
        if total is not None:execution['total']=total
        if found_counts is not None:execution.update(found_counts)
        if self.callback:self.callback('prepare',prepared_files=finished,prepare_total=total,
                      current_file=current_file,execution_progress=execution)
        self.last,self.stage=now,stage
