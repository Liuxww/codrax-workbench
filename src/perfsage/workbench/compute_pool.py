"""Workbench compute permits owned by one local event loop."""
import asyncio
from collections import deque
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
    slots: int = 0
    input_bytes: int = 0


@dataclass
class Request:
    required: int
    writer: asyncio.StreamWriter
    slots: int = 0
    pending: bool = True


class ComputePool:
    def __init__(self, capacity, *, input_capacity=0):
        self.capacity = capacity
        self.input_capacity = input_capacity
        self.owners = {}
        self.ready = {}
        self.writers = set()
        self.used = 0
        self.input_used = 0
        self.unowned = 0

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

    def update_unowned(self, slots):
        def update():
            self.unowned = slots
            self._dispatch()
        self._call(update)

    def retire(self, token):
        def retire_owner():
            for request in self.ready.pop(token, ()):
                request.writer.close()
            owner = self.owners.pop(token)
            self.used -= owner.slots
            self.input_used -= owner.input_bytes
            self._dispatch()
        self._call(retire_owner)

    def _dispatch(self):
        while self.ready and (free := self.capacity - self.unowned - self.used) > 0:
            token = min(self.ready, key=lambda key: self.owners[key].priority)
            requests = self.ready[token]
            request = requests[0]
            closing = request.writer.is_closing()
            # A native call keeps its width until it returns. Leave free slots
            # available for the head request until its whole grant can fit.
            if not closing and free < request.required:
                return
            requests.popleft()
            request.pending = False
            if not requests:
                del self.ready[token]
            if closing:
                continue
            request.slots = request.required
            self.owners[token].slots += request.slots
            self.used += request.slots
            request.writer.write(f'{request.slots}\n'.encode('ascii'))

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
                if not self.unowned and required <= self.input_capacity - self.input_used:
                    self.input_used += required
                    owner.input_bytes += required
                    input_grant = required
                writer.write(f'{input_grant}\n'.encode('ascii'))
            elif not resource and required <= self.capacity:
                request = Request(required, writer)
                self.ready.setdefault(token, deque()).append(request)
                self._dispatch()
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
                    self.used -= request.slots
                    owner.slots -= request.slots
                elif request.pending and token in self.ready:
                    self.ready[token].remove(request)
                    if not self.ready[token]:
                        del self.ready[token]
                elif request.slots:
                    LOG.warning('stage=compute_slot status=disconnected slots=%d', request.slots)
                self._dispatch()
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

    def reserve_input(self, required, check):
        return self._acquire(required, check, ['input'])

    @contextmanager
    def _acquire(self, required, check, resource):
        check()
        started = monotonic()
        with create_connection(self.address, timeout=5) as connection:
            connection.sendall(json.dumps([self.token, required, *resource]).encode('ascii') + b'\n')
            try:
                while not select([connection], [], [], .1)[0]:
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
            if not resource and waited >= .1:
                LOG.info('stage=compute_slot status=admitted requested=%d granted=%d wait_s=%.3f',
                         required, slots, waited)
            try:
                yield slots
            finally:
                with preserve_failure(exc_info()[1], 'compute_slot_release'):
                    connection.sendall(b'\n')
                    ack_started = monotonic()
                    reason = None
                    try:
                        ack = connection.recv(1)
                    except (SocketTimeout, ConnectionError) as error:
                        if resource:
                            raise
                        reason = type(error).__name__
                    else:
                        if ack == b'' and not resource:
                            reason = 'eof'
                        elif ack != b'\n':
                            raise RuntimeError('Workbench compute pool did not confirm the release')
                    if reason is not None:
                        LOG.warning('stage=compute_slot status=release_unconfirmed slots=%d ack_wait_s=%.3f reason=%s',
                                    slots, monotonic() - ack_started, reason)
