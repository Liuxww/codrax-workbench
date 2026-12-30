"""Crash-safe cross-process endpoint slots for a workbench service."""
from contextlib import contextmanager
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import tempfile
import time

from .codrax_runtime import ENDPOINT_CONCURRENCY
from .vnext.task_publication import PublicationGate, open_slot


SUMMARY_ENDPOINT_CONCURRENCY=1
_HEALTH_WINDOW_SECONDS=7*24*3600
_HEALTH_SAMPLE_LIMIT=128
_TIMEOUT_COOLDOWN_SECONDS=15*60
LOG=logging.getLogger(__name__)


class CodraxCircuitOpen(RuntimeError):
    """Every available deep executable is in its timeout cooldown."""


def _recent_outcomes(path, now):
    try:
        rows=json.loads(path.read_bytes())
        return [[stamp,outcome,elapsed] for stamp,outcome,elapsed in rows
                if now-_HEALTH_WINDOW_SECONDS <= stamp <= now and outcome in ('succeeded','failed','timeout')
                and type(elapsed) in (int,float) and elapsed>=0 and math.isfinite(elapsed)]
    except FileNotFoundError:
        return []
    except (OSError,ValueError,TypeError,IndexError):
        LOG.warning('stage=codrax_health status=unreadable endpoint=%s',path.stem)
        return []


def _record_outcome(path, outcome, elapsed):
    from .report_recovery import atomic_json
    now=time.time()
    rows=_recent_outcomes(path,now)
    rows.append([now,outcome,elapsed])
    try:
        atomic_json(path,rows[-_HEALTH_SAMPLE_LIMIT:],ensure_ascii=False,allow_nan=False)
    except OSError:
        LOG.warning('stage=codrax_health status=write_failed endpoint=%s',path.stem,exc_info=True)


def _pool_root(directory=None):
    root=directory or os.environ.get('PERFSAGE_CODRAX_CAPACITY_DIR')
    return Path(root) if root else Path(tempfile.gettempdir())/('perfsage-codrax-pool-'+str(getattr(os,'getuid',lambda:0)()))


def record_agent_outcome(endpoint,outcome,elapsed,*,directory=None):
    root=_pool_root(directory)
    key=endpoint_key(endpoint)
    # Both general-purpose slots may complete at once. Serialize only the update.
    try:
        with PublicationGate(root,'history',filename=key+'.lock').hold(timeout_seconds=1):
            _record_outcome(root/(key+'.agent-health.json'),outcome,elapsed)
    except OSError:
        LOG.warning('stage=codrax_health status=lock_failed endpoint=%s',key,exc_info=True)


@contextmanager
def agent_call(endpoint,*,deep_path=None):
    from subprocess import TimeoutExpired
    from .native_unit import NativeUnitCancelled
    from .vnext.agent_report import CodraxExecutionTimeout
    from .vnext.codrax_runner import CodraxCancelled
    started=time.monotonic()
    outcome=None
    try:
        yield
    except (CodraxExecutionTimeout,TimeoutExpired):
        outcome='timeout'
        raise
    except (NativeUnitCancelled,CodraxCancelled,TimeoutError):
        # Local IO and caller deadlines say nothing about the program.
        raise
    except Exception:
        outcome='failed'
        raise
    else:
        outcome='succeeded'
    finally:
        if outcome:
            elapsed=time.monotonic()-started
            if deep_path is not None:_record_outcome(deep_path,outcome,elapsed)
            else:record_agent_outcome(endpoint,outcome,elapsed)


def _deep_cooling(rows, now):
    # Retain the original short circuit window independently of ranking.
    rows=[row for row in rows[-32:] if now-row[0]<=6*3600]
    timeouts=sum(row[1]=='timeout' for row in rows)
    return (timeouts>=3 and timeouts/len(rows)>=.5 and rows[-1][1]=='timeout'
            and now-rows[-1][0]<_TIMEOUT_COOLDOWN_SECONDS)


def _history_rank(rows):
    rows=sorted(rows,key=lambda row:row[0])[-_HEALTH_SAMPLE_LIMIT:]
    durations=sorted(row[2] for row in rows if row[1]=='succeeded')
    if not durations:
        # Untried agents follow proven successes but precede all-failure records.
        return (2 if rows else 1,0,0)
    return (0,-len(durations)/len(rows),durations[math.ceil(.95*len(durations))-1])


def endpoint_pool_capacity(endpoints,capacity=SUMMARY_ENDPOINT_CONCURRENCY):
    """Count configured slots using the same physical identities as admission."""
    if type(capacity) is not int or capacity<1:raise ValueError('Codrax capacity must be a positive integer')
    return len({endpoint_key(endpoint) for endpoint in endpoints})*capacity


@contextmanager
def endpoint_pool_slot(endpoints,capacity=SUMMARY_ENDPOINT_CONCURRENCY,cancel_check=None,*,directory=None,
                       blocking=True,deep=False,idle_only=False):
    """Prefer reliable, fast available agents, breaking ties by live load."""
    endpoints=tuple(endpoints)
    if not endpoints:raise ValueError('Codrax endpoint pool is empty')
    if type(capacity) is not int or capacity<1:raise ValueError('Codrax capacity must be a positive integer')
    if deep and capacity!=SUMMARY_ENDPOINT_CONCURRENCY:
        raise ValueError('Deep Codrax health requires the exclusive investigation slot')
    _check_cancel(cancel_check)
    root=_pool_root(directory)
    root.mkdir(parents=True,exist_ok=True)
    entries=[];seen=set();invalid=None
    for endpoint in endpoints:
        try:key=endpoint_key(endpoint)
        except (OSError,ValueError,AttributeError) as error:
            if invalid is None:invalid=error
            continue
        if key not in seen:entries.append((key,endpoint));seen.add(key)
    if not entries:
        if invalid is not None:raise invalid
        raise ValueError('Codrax endpoint pool has no usable programs')
    held=None;chosen=None
    try:
        while held is None:
            _check_cancel(cancel_check)
            # Only admission probes serialize. Never hold this guard while a
            # program prepares materials or runs. Direct endpoint_slot users
            # remain visible through the same slot files.
            with endpoint_slot(dict(capacity_key='codrax-pool-selection'),1,cancel_check,
                               directory=root/'selection',blocking=blocking) as admitted:
                if not blocking and not admitted:
                    yield None
                    return
                loads=[];failure=invalid;paused=False;open_count=0
                now=time.time()
                for key,endpoint in entries:
                    _check_cancel(cancel_check)
                    try:
                        if endpoint_dispatch_paused(root,key):
                            paused=True
                            continue
                        free=0;occupied=0
                        # A caller with a lower limit still observes shared slots.
                        for index in range(max(capacity,ENDPOINT_CONCURRENCY)):
                            probe=_open_slot(root,key,index)
                            if probe is not None:
                                if index<capacity:free+=1
                                _release_slot(probe)
                            else:occupied+=1
                        # A nonblocking deep handoff needs an idle executable,
                        # including its shared foreground slots.
                        if idle_only and occupied:continue
                        deep_rows=_recent_outcomes(root/(key+'.deep-health.json'),now) if deep or free else []
                        if deep and _deep_cooling(deep_rows,now):
                            open_count+=1
                            continue
                        health=_history_rank(deep_rows+_recent_outcomes(root/(key+'.agent-health.json'),now)) if free else ()
                        loads.append((occupied,free,key,endpoint,health))
                    except (OSError,ValueError,AttributeError) as error:
                        if failure is None:failure=error
                if not loads and open_count:
                    if not blocking:
                        yield None
                        return
                    raise CodraxCircuitOpen('All available Codrax deep investigation endpoints are cooling down after timeouts')
                if not loads and not paused and failure is not None:raise failure
                # Stable ties retain the caller's order; foreground dispatch
                # supplies its existing rotation without overriding load.
                for occupied,free,key,endpoint,health in sorted(loads,key=lambda item:(item[4],item[0])):
                    if not free:continue
                    _check_cancel(cancel_check)
                    for index in range(capacity):
                        held=_open_slot(root,key,index)
                        if held is None:continue
                        if endpoint_dispatch_paused(root,key):
                            _release_slot(held);held=None
                            break
                        if deep:
                            now=time.time()
                            if _deep_cooling(_recent_outcomes(root/(key+'.deep-health.json'),now),now):
                                _release_slot(held);held=None
                                break
                        chosen=endpoint
                        break
                    if held is not None:break
            if held is None:
                if not blocking:
                    yield None
                    return
                time.sleep(.1)
        _check_cancel(cancel_check)
        LOG.info('stage=codrax_pool_admission endpoint=%s observed_occupied=%d capacity=%d health=%s',
                 chosen.get('id') or key[:12],occupied,capacity,health)
        if not deep:
            yield chosen
        else:
            with agent_call(chosen,deep_path=root/(key+'.deep-health.json')):
                yield chosen
    finally:
        if held is not None:_release_slot(held)


def _check_cancel(cancel_check):
    if cancel_check and cancel_check():
        from .vnext.codrax_runner import CodraxCancelled
        raise CodraxCancelled('cancelled while waiting for Codrax capacity')


def endpoint_key(endpoint):
    identity=endpoint.get('capacity_key')
    if identity is None:identity=os.path.normcase(os.path.abspath(endpoint['path']))
    return hashlib.sha256(identity.encode()).hexdigest()


def endpoint_dispatch_paused(directory,key):
    return (Path(directory)/(key+'.paused')).exists()


def set_endpoint_dispatch(directory,key,enabled):
    directory=Path(directory)
    marker=directory/(key+'.paused')
    if enabled:
        marker.unlink(missing_ok=True)
    else:
        directory.mkdir(parents=True,exist_ok=True)
        marker.touch()


def _open_slot(directory,key,index):
    return open_slot(directory/(key+'-'+str(index)+'.lock'))


def _release_slot(stream):
    try:
        if os.name=='nt':
            import msvcrt
            stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
    finally:stream.close()


@contextmanager
def endpoint_slot(endpoint,capacity=2,cancel_check=None,*,directory=None,blocking=True):
    root=directory or os.environ.get('PERFSAGE_CODRAX_CAPACITY_DIR')
    if not root:
        yield None if blocking else True
        return
    directory=Path(root);directory.mkdir(parents=True,exist_ok=True)
    key=endpoint_key(endpoint)
    held=None
    try:
        while held is None:
            _check_cancel(cancel_check)
            if not endpoint_dispatch_paused(directory,key):
                for index in range(capacity):
                    held=_open_slot(directory,key,index)
                    if held is None:continue
                    if endpoint_dispatch_paused(directory,key):
                        _release_slot(held);held=None
                    break
            if held is None:
                if not blocking:
                    yield False
                    return
                time.sleep(.1)
        yield None if blocking else True
    finally:
        if held is not None:_release_slot(held)
