"""Preparation progress only; no filesystem access or identity decisions."""
import time


class InputProgress:
    def __init__(self,callback):
        self.callback=callback
        self.last=0
        self.stage=None

    def report(self,stage,finished,total=None,current_file=None,*,force=False,scanned_directories=None,scanned_files=None):
        if not self.callback:return
        now=time.monotonic()
        if not force and stage==self.stage and now-self.last<.5:return
        execution=dict(stage=stage,finished=finished,unit='files')
        if total is not None:execution['total']=total
        if scanned_directories is not None:execution['scanned_directories']=scanned_directories
        if scanned_files is not None:execution['scanned_files']=scanned_files
        self.callback('prepare',prepared_files=finished,prepare_total=total,
                      current_file=current_file,execution_progress=execution)
        self.last,self.stage=now,stage
