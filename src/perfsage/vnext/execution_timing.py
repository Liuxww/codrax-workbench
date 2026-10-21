"""Execution I/O diagnostics only; slots measure occupancy, never CPU usage."""
from contextlib import contextmanager
import logging
from threading import Lock
from time import perf_counter

LOG=logging.getLogger('perfsage.vnext')


class ExecutionTiming:
    def __init__(self,run_id,workers,*,clock=perf_counter):
        self.run_id=run_id;self.workers=workers;self.clock=clock
        self.started=clock();self.lock=Lock();self.phases={}

    def __enter__(self):return self

    def __exit__(self,kind,value,traceback):self.finish()

    @contextmanager
    def phase(self,name,unit,slots,source_count):
        started=self.clock()
        with self.lock:
            row=self.phases.setdefault(name,dict(active_units=0,active_slots=0,peak_units=0,peak_slots=0,
                completed=0,failed=0,elapsed_s=0.,slot_s=0.))
            row['active_units']+=1;row['active_slots']+=slots
            row['peak_units']=max(row['peak_units'],row['active_units'])
            row['peak_slots']=max(row['peak_slots'],row['active_slots'])
            active=row['active_units']
        LOG.warning('stage=unit_phase status=running run_id=%s unit=%s phase=%s workers=%d sources=%d active_units=%d',
            self.run_id,unit,name,slots,source_count,active)
        failed=True
        try:
            yield
            failed=False
        finally:
            elapsed=self.clock()-started
            with self.lock:
                row['active_units']-=1;row['active_slots']-=slots
                row['failed' if failed else 'completed']+=1
                row['elapsed_s']+=elapsed;row['slot_s']+=elapsed*slots
            LOG.warning('stage=unit_phase status=%s run_id=%s unit=%s phase=%s elapsed_s=%.6f workers=%d sources=%d',
                'failed' if failed else 'completed',self.run_id,unit,name,elapsed,slots,source_count)

    def finish(self):
        wall=self.clock()-self.started
        with self.lock:rows={name:dict(row) for name,row in self.phases.items()}
        LOG.warning('stage=execution_window run_id=%s allocated_workers=%d wall_s=%.6f measured_phases=%d',
            self.run_id,self.workers,wall,len(rows))
        for name,row in sorted(rows.items()):
            LOG.warning('stage=execution_occupancy run_id=%s phase=%s allocated_workers=%d wall_s=%.6f '
                'phase_s=%.6f reserved_slot_s=%.6f peak_units=%d peak_reserved_slots=%d completed=%d failed=%d',
                self.run_id,name,self.workers,wall,row['elapsed_s'],row['slot_s'],row['peak_units'],
                row['peak_slots'],row['completed'],row['failed'])
