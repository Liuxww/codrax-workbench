"""Runtime admission for independent workbench model APIs, shared by workers."""
import asyncio
from contextlib import contextmanager, nullcontext
import logging
import os
from pathlib import Path
import tempfile
import time

from .codrax_capacity import endpoint_key, endpoint_pool_slot


LOG = logging.getLogger(__name__)


def role_activity(settings, role):
    """Count admitted callbacks only, excluding waits for model capacity."""
    observe = settings.get('_observe_role')
    return observe(role) if observe else nullcontext()


@contextmanager
def reserve(settings, *, blocking=True, exclude_model=None):
    """Use live file locks for load, and last dispatch time to break idle ties."""
    endpoints = settings['endpoints']
    if len(endpoints) == 1:
        LOG.info('stage=model_reserve endpoint=%s model=%s', endpoints[0].get('id'), endpoints[0]['model'])
        yield endpoints[0]
        return
    directory = settings.get('capacity_directory') or os.environ.get('PERFSAGE_CODRAX_CAPACITY_DIR')
    root = Path(directory or tempfile.gettempdir()) / 'assistant-model'
    root.mkdir(parents=True, exist_ok=True)
    candidates = []
    for endpoint in endpoints:
        if endpoint['model'] == exclude_model:
            continue
        # Independent API keys frequently use the same URL and model name.
        entry = dict(id=endpoint['id'], capacity_key='assistant:'+endpoint['id'], endpoint=endpoint)
        marker = root / (endpoint_key(entry)+'.last')
        stamp = marker.stat().st_mtime if marker.exists() else 0
        if stamp <= time.time():
            candidates.append(dict(entry, stamp=stamp, marker=marker))
    if not candidates:
        raise TimeoutError('All assistant model APIs are temporarily cooling down')
    candidates.sort(key=lambda item: item['stamp'])
    with endpoint_pool_slot(candidates, 2, directory=root, blocking=blocking) as selected:
        if selected is None:
            yield None
            return
        marker = selected['marker']
        marker.touch()
        LOG.info('stage=model_reserve endpoint=%s model=%s', selected['id'], selected['endpoint']['model'])
        try:
            yield selected['endpoint']
        except Exception as error:
            response = getattr(error, 'response', None)
            status = _status(error)
            if status in (401, 402, 403, 408, 429, 'connect') or (isinstance(status, int) and 500 <= status < 600):
                delay = 30 if status in (401, 402, 403, 429) else 5
                headers = getattr(response, 'headers', None) or getattr(error, 'headers', None) or {}
                retry = headers.get('retry-after', '')
                if retry.isdecimal():
                    delay = int(retry)
                until = time.time()+delay
                os.utime(marker, (until, until))
                LOG.warning('stage=model_cooldown endpoint=%s status=%s seconds=%d', selected['id'], status, delay)
            raise


def _status(error):
    from urllib.error import HTTPError
    import httpx
    if isinstance(error, httpx.ConnectError) or isinstance(error.__cause__, httpx.ConnectError):
        return 'connect'
    if isinstance(error, HTTPError):
        return error.code
    return getattr(error, 'status_code', None) or getattr(getattr(error, 'response', None), 'status_code', None)


async def dispatch(settings, invoke, check=None, *, failover=False, exclude_model=None):
    """Wait cooperatively. Slot ownership never outlives the model callback."""
    if len(settings['endpoints']) == 1:
        with reserve(settings) as endpoint:
            return await invoke(endpoint)
    started = time.monotonic()
    while True:
        if check:
            check()
        try:
            with reserve(settings, blocking=False, exclude_model=exclude_model) as endpoint:
                if endpoint is not None:
                    LOG.info('stage=model_queue endpoint=%s wait_ms=%d', endpoint['id'],
                             (time.monotonic()-started)*1000)
                    return await invoke(endpoint)
        except Exception as error:
            # Only replay a rejected model request, never an agent/tool run.
            if not failover or _status(error) not in (401, 402, 403, 429, 503, 'connect'):
                raise
            failover = False
            continue
        await asyncio.sleep(.05)
