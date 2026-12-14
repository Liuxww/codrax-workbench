"""Independent compute, download and input grants on one local event loop."""
import asyncio
from collections import Counter, deque
from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import dataclass
import json
import logging
from select import select
from socket import create_connection
from socket import timeout as SocketTimeout
from sys import exc_info
from threading import Thread
from time import monotonic

from ..failure_diagnostics import preserve_failure

LOG = logging.getLogger(__name__)


@dataclass
class Owner:
    priority: tuple
    input_bytes: int = 0


@dataclass
class Request:
    required: int
    writer: asyncio.StreamWriter
    slots: int = 0
    pending: bool = True


class SlotQueue:
    def __init__(self, capacity):
        self.capacity = capacity
        self.ready = {}
        self.grants = Counter()
        self.unowned = 0

    @property
    def used(self):
        return sum(self.grants.values())

    def dispatch(self, owners):
        free = self.capacity - self.unowned - self.used
        while self.ready and free > 0:
            token = min(self.ready, key=lambda key: owners[key].priority)
            requests = self.ready[token]
            request = requests[0]
            closing = request.writer.is_closing()
            # A native call must get its whole width. Downloads always need one.
            if not closing and free < request.required:
                return
            requests.popleft()
            request.pending = False
            if not requests:
                del self.ready[token]
            if closing:
                continue
            request.slots = request.required
            self.grants[token] += request.slots
            free -= request.slots
            request.writer.write(f'{request.slots}\n'.encode('ascii'))


class ComputePool:
    def __init__(self, capacity, *, input_capacity=0, download_capacity=0):
        self.capacity = capacity
        self.compute = SlotQueue(capacity)
        self.downloads = SlotQueue(download_capacity)
        self.input_capacity = input_capacity
        self.owners = {}
        self.writers = set()
        self.input_used = 0

    def start(self):
        started = Future()
        self.thread = Thread(target=lambda: asyncio.run(self._serve(started)),
                             name='workbench-compute', daemon=True)
        self.thread.start()
        self.address = started.result()

    async def _serve(self, started):
        self.loop = asyncio.get_running_loop()
        self.done = asyncio.Event()
        try:
            server = await asyncio.start_server(self._serve_request, '127.0.0.1', 0, limit=256)
        except OSError as error:
            started.set_exception(error)
            return
        async with server:
            started.set_result(server.sockets[0].getsockname())
            await self.done.wait()
            for writer in self.writers:
                writer.close()

    def _call(self, action, *args):
        async def apply():
            return action(*args)
        return asyncio.run_coroutine_threadsafe(apply(), self.loop).result()

    def close(self):
        self.loop.call_soon_threadsafe(self.done.set)
        self.thread.join()

    def register(self, token, priority):
        self._call(self.owners.__setitem__, token, Owner(priority))

    def update_unowned(self, slots, downloads=0):
        def update():
            self.compute.unowned = slots
            self.downloads.unowned = downloads
            self.compute.dispatch(self.owners)
            self.downloads.dispatch(self.owners)
        self._call(update)

    def retire(self, token):
        def retire_owner():
            owner = self.owners.pop(token)
            self.input_used -= owner.input_bytes
            for queue in (self.compute, self.downloads):
                for request in queue.ready.pop(token, ()):
                    request.writer.close()
                queue.grants.pop(token, None)
                queue.dispatch(self.owners)
        self._call(retire_owner)

    async def _serve_request(self, reader, writer):
        self.writers.add(writer)
        request = None
        input_grant = 0
        token = None
        released = False
        try:
            token, required, *resource = json.loads(await asyncio.wait_for(reader.readline(), 5))
            owner = self.owners.get(token)
            if owner is None or type(required) is not int or required < 1:
                return
            if resource == ['input']:
                if not self.compute.unowned and required <= self.input_capacity - self.input_used:
                    self.input_used += required
                    owner.input_bytes += required
                    input_grant = required
                writer.write(f'{input_grant}\n'.encode('ascii'))
            elif (not resource and required <= self.capacity) or (
                    resource == ['download'] and required == 1 and self.downloads.capacity):
                queue = self.downloads if resource else self.compute
                request = Request(required, writer)
                queue.ready.setdefault(token, deque()).append(request)
                queue.dispatch(self.owners)
            else:
                return
            released = await reader.read(1) == b'\n'
        except (OSError, ValueError, TypeError, asyncio.TimeoutError):
            return
        finally:
            self.writers.remove(writer)
            owner = self.owners.get(token) if request is not None or input_grant else None
            if owner is not None and input_grant and released:
                self.input_used -= input_grant
                owner.input_bytes -= input_grant
            if owner is not None and request is not None:
                if request.slots and released:
                    queue.grants[token] -= request.slots
                elif request.pending and token in queue.ready:
                    queue.ready[token].remove(request)
                    if not queue.ready[token]:
                        del queue.ready[token]
                elif request.slots:
                    LOG.warning('stage=%s_slot status=disconnected slots=%d',
                                'download' if resource else 'compute', request.slots)
                queue.dispatch(self.owners)
            if released:
                writer.write(b'\n')
            writer.close()


class ComputeClient:
    def __init__(self, address, token, capacity):
        self.address = tuple(address)
        self.token = token
        self.capacity = capacity

    def acquire(self, required, check):
        return self._acquire(required, check, [])

    def acquire_download(self, check):
        return self._acquire(1, check, ['download'])

    def reserve_input(self, required, check):
        return self._acquire(required, check, ['input'])

    @contextmanager
    def _acquire(self, required, check, resource):
        stage = 'download_slot' if resource == ['download'] else 'compute_slot'
        check()
        started = monotonic()
        with create_connection(self.address, timeout=5) as connection:
            connection.sendall(json.dumps([self.token, required, *resource]).encode('ascii') + b'\n')
            try:
                while not select([connection], [], [], 1 if resource == ['download'] else .1)[0]:
                    check()
                with connection.makefile('rb') as reply:
                    received = reply.readline()
                check()
                if not received:
                    raise RuntimeError('Workbench compute pool closed the request')
                slots = int(received)
            except BaseException:
                # An intact connection can withdraw even when the grant raced the stop.
                try:
                    connection.sendall(b'\n')
                except OSError:
                    pass
                raise
            waited = monotonic() - started
            if resource != ['input'] and waited >= .1:
                LOG.info('stage=%s status=admitted requested=%d granted=%d wait_s=%.3f',
                         stage, required, slots, waited)
            try:
                yield slots
            finally:
                with preserve_failure(exc_info()[1], stage + '_release'):
                    connection.sendall(b'\n')
                    ack_started = monotonic()
                    reason = None
                    try:
                        ack = connection.recv(1)
                    except (SocketTimeout, ConnectionError) as error:
                        if resource == ['input']:
                            raise
                        reason = type(error).__name__
                    else:
                        if ack == b'' and resource != ['input']:
                            reason = 'eof'
                        elif ack != b'\n':
                            raise RuntimeError('Workbench compute pool did not confirm the release')
                    if reason is not None:
                        LOG.warning('stage=%s status=release_unconfirmed slots=%d ack_wait_s=%.3f reason=%s',
                                    stage, slots, monotonic() - ack_started, reason)
