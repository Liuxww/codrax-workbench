"""Attempt-scoped telemetry; no service database writes on the progress path."""
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
from threading import RLock
import time
from uuid import uuid4

from .storage import encode
from .identifiers import DATED_JOB_ID
from .task_steps import step_projection

TERMINAL={'completed','partial','failed','cancelled'}
FIELDS=frozenset(('phase','checked_at','resources','stage_resources','execution_progress',
    'downloaded_files','total_files','current_file','downloaded_bytes','selection_id',
    'prepared_files','prepare_total','released_case_batches','frozen_entries','input_error_count',
    'input_errors','input_notice','goal_outcome','analysis_error_code','analysis_coverage','resource_limit_kind',
    'memory_budget_bytes','memory_observed_bytes','memory_metric','time_budget_seconds',
    'time_observed_seconds','resource_limit_value','resource_observed_value','application_checks'))


def progress_directory(root,job_id,attempt):
    root=Path(root)/'progress'
    key=hashlib.sha256(encode([job_id,attempt]).encode()).hexdigest()
    legacy=root/key
    if re.fullmatch(DATED_JOB_ID,job_id) and not legacy.is_dir():
        return root/f'{job_id}-{attempt}'
    return legacy


def read_progress(root,job_id,attempt):
    snapshots=[]
    directory=progress_directory(root,job_id,attempt)
    for channel in ('worker','monitor'):
        try:
            path=directory/(channel+'.json')
            value=json.loads(path.read_text(encoding='utf-8'))
            if (value['attempt']==attempt and value['job_id']==job_id and isinstance(value['values'],dict)
                    and isinstance(value['updated'],(int,float)) and math.isfinite(value['updated'])):
                value['channel']=channel
                snapshots.append(value)
        except (OSError,ValueError,KeyError,TypeError):continue
    merged={}
    worker_phase=next((value['values'].get('phase') for value in snapshots if value['channel']=='worker'),None)
    for snapshot in sorted(snapshots,key=lambda value:value['updated']):
        values={key:value for key,value in snapshot['values'].items() if key in FIELDS}
        if snapshot['channel']=='monitor':
            values.pop('phase',None)
            if worker_phase is not None and snapshot['values'].get('_worker_phase')!=worker_phase:
                values.pop('execution_progress',None)
        merged.update(values)
    return merged


def analysis_kind(request):
    """Submitted analysis kind; the engine may widen it for planned sources."""
    try:value=json.loads(request or '{}')
    except (ValueError,TypeError):return None
    kind=value.get('kind') if isinstance(value,dict) else None
    return kind if isinstance(kind,str) and kind else None


def with_progress(root,row):
    result=dict(row)
    if result['status'] not in TERMINAL:
        projection=json.loads(result['projection'] or '{}')
        projection.update(read_progress(root,result['id'],result['attempt']))
        execution=projection.get('execution_progress')
        if isinstance(execution,dict):
            steps=step_projection(result.get('kind'),analysis_kind(result.get('request')),execution)
            if steps:projection['execution_progress']=dict(execution,**steps)
        result['projection']=encode(projection)
    return result


class ProgressWriter:
    """One writer per attempt/channel; threads coalesce latest values in memory."""
    def __init__(self,root,job_id,attempt,channel='worker'):
        if channel not in ('worker','monitor'):raise ValueError('invalid progress channel')
        self.root,self.job_id,self.attempt,self.channel=Path(root),job_id,attempt,channel
        self.pending={};self.lock=RLock();self.last=0;self.phase=None;self.last_warning=0

    def __call__(self,phase,**values):
        with self.lock:
            self.pending.update({key:value for key,value in values.items() if key in FIELDS})
            changed=phase is not None and phase!=self.phase
            if phase is not None:
                self.pending['_worker_phase' if self.channel=='monitor' else 'phase']=phase
                self.phase=phase
            if changed or time.monotonic()-self.last>=1:self.flush()

    def flush(self):
        with self.lock:
            if not self.pending:return
            directory=progress_directory(self.root,self.job_id,self.attempt)
            path=directory/(self.channel+'.json');temporary=directory/(uuid4().hex+'.tmp')
            try:
                directory.mkdir(parents=True,exist_ok=True)
                try:prior=json.loads(path.read_text(encoding='utf-8'))['values']
                except (OSError,ValueError,KeyError,TypeError):prior={}
                if not isinstance(prior,dict):prior={}
                if self.channel=='monitor' and self.pending.get('_worker_phase')!=prior.get('_worker_phase'):
                    prior.pop('execution_progress',None)
                prior.update(self.pending);prior['checked_at']=time.time()
                temporary.write_text(encode(dict(job_id=self.job_id,attempt=self.attempt,
                    updated=time.monotonic(),values=prior)),encoding='utf-8')
                os.replace(temporary,path)
                self.pending.clear();self.last=time.monotonic()
            except (OSError,ValueError,TypeError):
                # Telemetry failure must not turn a successful transfer into failure.
                self.last=time.monotonic()
                if self.last-self.last_warning>=60:
                    logging.getLogger(__name__).warning('stage=job_progress status=deferred channel=%s',self.channel)
                    self.last_warning=self.last
            finally:
                try:temporary.unlink(missing_ok=True)
                except OSError:pass
