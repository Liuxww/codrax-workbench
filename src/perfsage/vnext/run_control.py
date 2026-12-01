"""Cooperative run control and admission headroom; no analysis or report decisions."""
from pathlib import Path
from time import time
from .catalog import Catalog
from .run_store import read_json, write_json, append_event
CANCEL_FILE="cancel.request.json"

class AnalysisCancelled(RuntimeError):
    """A durable, user-requested stop that can later be resumed."""

def _cancel_path(run):return Path(run)/CANCEL_FILE

def cancellation_requested(run):return _cancel_path(run).is_file()

def request_cancel(run_dir,reason='user_requested'):
    """Persist a cooperative cancellation request for an active vNext run."""
    run=Path(run_dir).resolve();manifest=read_json(run/'import.json')
    payload=dict(schema='perfsage-vnext-cancel/1',run_id=manifest['run_id'],requested_at=time(),
                 reason=str(reason or 'user_requested'))
    write_json(_cancel_path(run),payload)
    append_event(run,run_id=manifest['run_id'],stage='cancel',status='requested',reason=payload['reason'])
    Catalog(run.parent/'catalog.sqlite').stage(manifest['run_id'],'cancel','requested',str(_cancel_path(run)))
    return payload

def _raise_if_cancelled(run,stage):
    path=_cancel_path(run)
    if not path.is_file():return
    try:request=read_json(path)
    except Exception:request={'reason':'cancel_request_unreadable'}
    raise AnalysisCancelled('%s during %s' % (request.get('reason') or 'user_requested',stage))

def _clear_cancellation(run,run_id):
    path=_cancel_path(run)
    if not path.exists():return False
    path.unlink()
    append_event(run,run_id=run_id,stage='resume',status='cancel_request_cleared')
    return True

def memory_headroom(run, workers):
    return sample_memory_headroom(run,workers)[0]


def sample_memory_headroom(run,workers):
    observed=admission_memory_status(run,workers,only_if_budgeted=True)
    if not observed:return True,observed
    allowed=(observed['memory_sample_complete'] and observed['available_bytes']>0 and
             observed['uss_bytes']<observed['budget_bytes'])
    return allowed,observed


def admission_memory_status(run,workers,*,only_if_budgeted=False):
    """Sample the existing process-tree USS policy for wait diagnostics."""
    from ..parse_admission import settings,memory_observation
    policy=settings(run.parent,workers=workers)
    if only_if_budgeted and policy.get('memory_bytes') is None:return {}
    observed=memory_observation(policy.get('root_pid'))
    return dict(uss_bytes=observed['uss_bytes'],budget_bytes=policy.get('memory_bytes'),
                available_bytes=observed['available_bytes'],root_pid=policy.get('root_pid'),
                memory_sample_complete=observed['memory_sample_complete'],
                unmeasured_processes=observed['unmeasured_processes'])
