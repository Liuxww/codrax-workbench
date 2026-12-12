"""Bounded foreground admission; OS locks remain the shared capacity authority.

One dispatcher belongs to one HTTP app. No task records, background workers or
replay state are created. All configured executables in a profile must implement
that profile's semantic version and provider policy.
"""
import asyncio
from collections import OrderedDict, deque
from dataclasses import dataclass
from pathlib import Path
from threading import BoundedSemaphore, Lock
import time

import anyio

from ..codrax_capacity import endpoint_pool_slot
from ..codrax_runtime import ENDPOINT_CONCURRENCY
from .contracts import WorkbenchError


@dataclass(eq=False)
class _Turn:
    user: str
    endpoints: tuple = ()
    slot: object = None
    endpoint: object = None
    closed: bool = False
    error: object = None


class CodraxDispatch:
    """User round robin, FIFO within each user; at most one running per user."""

    def __init__(self, directory, *, max_waiting=32, per_user_waiting=2):
        self.directory = Path(directory)
        self.max_waiting = max_waiting
        self.per_user_waiting = per_user_waiting
        self._lock = Lock()
        self._waiting = OrderedDict()
        self._active = {}
        self._cursor = 0
        self._probe = None
        self._readers = BoundedSemaphore(2)

    async def prepare(self, callback, deadline, check_session, cancelled):
        """Keep the previous two-reader bound while waiting turns stay cheap."""
        acquired = False
        try:
            while True:
                check_session()
                if cancelled():
                    raise asyncio.CancelledError
                if deadline is not None and time.monotonic() >= deadline:
                    raise WorkbenchError('codrax_timeout', 504, message='等待已有报告或Trace准备超时；未启动调查。')
                if self._readers.acquire(blocking=False):
                    acquired = True
                    break
                await asyncio.sleep(.1)
            work = asyncio.create_task(asyncio.to_thread(callback))
            try:
                return await asyncio.shield(work)
            finally:
                with anyio.CancelScope(shield=True):
                    await asyncio.gather(work, return_exceptions=True)
        finally:
            if acquired:
                self._readers.release()

    def admit(self, user):
        with self._lock:
            queue = self._waiting.get(user, ())
            if len(queue) >= self.per_user_waiting or sum(map(len, self._waiting.values())) >= self.max_waiting:
                raise WorkbenchError('agent_busy', 429, message='调查等待队列已满，请稍后重试；未启动调查或创建任务。')
            turn = _Turn(user)
            self._waiting.setdefault(user, deque()).append(turn)
            return turn

    def ready(self, turn, endpoints):
        with self._lock:
            turn.endpoints = tuple(endpoints)

    def _dequeue(self, user):
        queue = self._waiting.pop(user)
        queue.popleft()
        if queue:
            self._waiting[user] = queue

    def _poll(self, turn):
        with self._lock:
            if turn.closed:
                return None
            for user in list(self._waiting):
                if user in self._active:
                    continue
                candidate = self._waiting[user][0]
                endpoints = candidate.endpoints
                available, failure = False, None
                eligible = []
                for offset in range(len(endpoints)):
                    index = (self._cursor + offset) % len(endpoints)
                    endpoint = endpoints[index]
                    try:
                        if not Path(endpoint['path']).is_file():
                            continue
                        eligible.append((index,endpoint))
                    except (OSError, ValueError, AttributeError) as error:
                        failure = error
                        continue
                if eligible:
                    try:
                        slot = endpoint_pool_slot([endpoint for _,endpoint in eligible],ENDPOINT_CONCURRENCY,
                                                  directory=self.directory,blocking=False)
                        endpoint = slot.__enter__()
                        available = True
                        if endpoint is None:slot.__exit__(None,None,None)
                        else:
                            candidate.slot, candidate.endpoint = slot, endpoint
                            self._active[user] = candidate
                            self._dequeue(user)
                            self._cursor = next(index for index,value in eligible if value is endpoint) + 1
                    except (OSError,ValueError,AttributeError) as error:
                        failure = error
                if endpoints and not available:
                    candidate.error = WorkbenchError('codrax_unavailable', 503,
                        message='调查执行资源在启动前不可用；未启动调查或重跑原任务。')
                    candidate.error.__cause__ = failure
                    self._dequeue(user)
            return turn.endpoint

    async def wait(self, turn, endpoints, deadline, check_session):
        self.ready(turn, endpoints)
        while True:
            check_session()
            if deadline is not None and time.monotonic() >= deadline:
                raise WorkbenchError('codrax_timeout', 504, message='等待调查执行资源超时；未启动调查或重跑原任务。')
            # One scan fills every ready turn. Each waiter joins the same scan
            # before release, including when its own request is cancelled.
            probe = self._probe
            if probe is None or probe.done() or probe.get_loop() is not asyncio.get_running_loop():
                probe = asyncio.create_task(asyncio.to_thread(self._poll, turn))
                self._probe = probe
            try:
                await asyncio.shield(probe)
            finally:
                with anyio.CancelScope(shield=True):
                    await asyncio.gather(probe, return_exceptions=True)
                if self._probe is probe:
                    self._probe = None
            if turn.error:
                raise turn.error
            endpoint = turn.endpoint
            if endpoint is not None:
                check_session()
                if deadline is not None and time.monotonic() >= deadline:
                    raise WorkbenchError('codrax_timeout', 504, message='等待调查执行资源超时；未启动调查或重跑原任务。')
                return endpoint
            await asyncio.sleep(.1)

    def release(self, turn):
        with self._lock:
            if turn.closed:
                return
            turn.closed = True
            queue = self._waiting.get(turn.user)
            if queue and turn in queue:
                queue.remove(turn)
                if not queue:
                    del self._waiting[turn.user]
            if self._active.get(turn.user) is turn:
                del self._active[turn.user]
            if turn.slot is not None:
                turn.slot.__exit__(None, None, None)
                turn.slot = None
