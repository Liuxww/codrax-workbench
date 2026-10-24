"""Execution I/O diagnostics only; slots measure occupancy, never CPU usage."""
from contextlib import contextmanager
import logging
from threading import Lock
from time import perf_counter

LOG=logging.getLogger('perfsage.vnext')


class ExecutionTiming:
    def __init__(self,run_id,workers,*,clock=perf_counter,jobs=(),execution_pass='native_unit'):
        self.run_id=run_id;self.workers=workers;self.clock=clock
        self.started=clock();self.lock=Lock();self.phases={}
        from collections import Counter
        self.jobs={id(job):{row['source_id'] for row in job['request']['manifest']['sources']} for job in jobs}
        self.remaining=Counter(source for sources in self.jobs.values() for source in sources)
        self.total_traces=len(self.remaining);self.completed_traces=0
        self.completed_units=0;self.failed_units=0;self.active=set();self.execution_pass=execution_pass

    def _progress(self,status,phase,unit='none'):
        # Caller holds the existing timing lock. No monitoring thread or state
        # writes: totals describe this execution pass, not estimated job time.
        LOG.warning('stage=analysis_progress status=%s run_id=%s execution_pass=%s '
            'stage_scope=analysis_pipeline stage_index=1 stage_total=3 phase=%s unit=%s completed_units=%d total_units=%d '
            'completed_traces=%d total_traces=%d active_units=%d failed_units=%d elapsed_s=%.3f',
            status,self.run_id,self.execution_pass,phase,unit,self.completed_units,len(self.jobs),
            self.completed_traces,self.total_traces,len(self.active),self.failed_units,self.clock()-self.started)

    def start_unit(self,job):
        with self.lock:
            self.active.add(id(job));self._progress('running','unit_analysis',job['request']['unit_identity'])

    def finish_unit(self,job,*,failed=False):
        with self.lock:
            self.active.discard(id(job))
            if failed:self.failed_units+=1
            else:
                self.completed_units+=1
                for source in self.jobs[id(job)]:
                    self.remaining[source]-=1
                    if not self.remaining[source]:self.completed_traces+=1
            self._progress('unit_failed' if failed else 'unit_completed','unit_analysis',job['request']['unit_identity'])

    def __enter__(self):
        with self.lock:self._progress('started','unit_analysis')
        return self

    def __exit__(self,kind,value,traceback):
        self.finish()
        with self.lock:self._progress('failed' if kind else 'completed','unit_analysis')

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
