"""Foreground fairness and shared file-slot ownership, without model doubles."""
import asyncio
from contextlib import ExitStack
from threading import Event
import time

import pytest

from perfsage.codrax_capacity import endpoint_slot
from perfsage.workbench.codrax_dispatch import CodraxDispatch
from perfsage.workbench.contracts import WorkbenchError


def endpoint(tmp_path, name, **values):
    path = tmp_path / name
    path.touch()
    return dict(id=name, path=str(path), **values)


def test_busy_first_endpoint_does_not_hide_free_second(tmp_path):
    a, b = endpoint(tmp_path, 'a'), endpoint(tmp_path, 'b')
    pool = CodraxDispatch(tmp_path / 'slots')
    turn = pool.admit('alice')
    pool.ready(turn, [a, b])
    with ExitStack() as held:
        for _ in range(2):
            held.enter_context(endpoint_slot(a, directory=pool.directory))
        assert pool._poll(turn) == b
        pool.release(turn)
    assert not pool._active and not pool._waiting


def test_same_user_serial_and_other_user_goes_before_second_turn(tmp_path):
    a = endpoint(tmp_path, 'a')
    pool = CodraxDispatch(tmp_path / 'slots')
    first, second, other = pool.admit('alice'), pool.admit('alice'), pool.admit('bob')
    for turn in (first, second, other):
        pool.ready(turn, [a])
    # One slot represents an already-running background analysis.
    with endpoint_slot(a, directory=pool.directory):
        assert pool._poll(first) == a
        assert second.endpoint is None and other.endpoint is None
        pool.release(first)
        assert pool._poll(second) is None
        assert other.endpoint == a
        pool.release(other)
        assert pool._poll(second) == a
        pool.release(second)


def test_distinct_users_can_use_multiple_endpoints_and_aliases_share_quota(tmp_path):
    a = endpoint(tmp_path, 'a', capacity_key='one-account')
    alias = endpoint(tmp_path, 'alias', capacity_key='one-account')
    b = endpoint(tmp_path, 'b')
    pool = CodraxDispatch(tmp_path / 'slots')
    turns = [pool.admit(str(i)) for i in range(3)]
    for turn in turns:
        pool.ready(turn, [a, alias, b])
    pool._poll(turns[0])
    assert all(turn.endpoint is not None for turn in turns)
    assert sum(turn.endpoint['id'] in ('a', 'alias') for turn in turns) <= 2
    for turn in turns:
        pool.release(turn)


def test_blocked_user_does_not_block_other_profiles_and_missing_path_is_skipped(tmp_path):
    a, b = endpoint(tmp_path, 'a'), endpoint(tmp_path, 'b')
    missing = endpoint(tmp_path, 'removed')
    from pathlib import Path
    Path(missing['path']).unlink()
    pool = CodraxDispatch(tmp_path / 'slots')
    first, other = pool.admit('alice'), pool.admit('bob')
    pool.ready(first, [a])
    pool.ready(other, [missing, b])
    with ExitStack() as held:
        for _ in range(2):
            held.enter_context(endpoint_slot(a, directory=pool.directory))
        assert pool._poll(other) == b
        assert first.endpoint is None
        pool.release(first)
        pool.release(other)


def test_waiting_admission_is_bounded_and_idempotent_release_recovers_space(tmp_path):
    pool = CodraxDispatch(tmp_path, max_waiting=2, per_user_waiting=1)
    first = pool.admit('alice')
    with pytest.raises(WorkbenchError) as error:
        pool.admit('alice')
    assert error.value.code == 'agent_busy'
    second = pool.admit('bob')
    with pytest.raises(WorkbenchError) as error:
        pool.admit('charlie')
    assert error.value.code == 'agent_busy'
    pool.release(first)
    pool.release(first)
    third = pool.admit('charlie')
    pool.release(second)
    pool.release(third)
    assert not pool._waiting


def test_bad_resource_does_not_poison_another_users_dispatch(tmp_path):
    a, b = endpoint(tmp_path, 'a', capacity_key=42), endpoint(tmp_path, 'b')
    pool = CodraxDispatch(tmp_path / 'slots')
    bad, good = pool.admit('alice'), pool.admit('bob')
    pool.ready(bad, [a])
    pool.ready(good, [b])
    assert pool._poll(good) == b
    assert bad.error.code == 'codrax_unavailable'
    assert isinstance(bad.error.__cause__, AttributeError)
    pool.release(bad)
    pool.release(good)


@pytest.mark.parametrize('revoked', [False, True])
def test_timeout_and_revocation_release_waiter_without_starting(tmp_path, revoked):
    pool = CodraxDispatch(tmp_path)
    turn = pool.admit('alice')
    def check():
        if revoked:
            raise WorkbenchError('session_revoked', 403)
    async def run():
        try:
            with pytest.raises(WorkbenchError) as error:
                await pool.wait(turn, [], time.monotonic() + .02, check)
            assert error.value.code == ('session_revoked' if revoked else 'codrax_timeout')
        finally:
            pool.release(turn)
    asyncio.run(run())
    assert not pool._active and not pool._waiting


def test_cancel_joins_inflight_probe_before_releasing_acquired_slot(tmp_path, monkeypatch):
    a = endpoint(tmp_path, 'a')
    pool = CodraxDispatch(tmp_path / 'slots')
    turn = pool.admit('alice')
    entered, finish = Event(), Event()
    original = pool._poll
    def slow_probe(turn):
        entered.set()
        assert finish.wait(3)
        return original(turn)
    monkeypatch.setattr(pool, '_poll', slow_probe)
    async def run():
        task = asyncio.create_task(pool.wait(turn, [a], time.monotonic() + 5, lambda: None))
        assert await asyncio.to_thread(entered.wait, 3)
        task.cancel()
        asyncio.get_running_loop().call_later(.02, finish.set)
        try:
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            pool.release(turn)
    asyncio.run(run())
    with endpoint_slot(a, directory=pool.directory), endpoint_slot(a, directory=pool.directory):
        with endpoint_slot(a, directory=pool.directory, blocking=False) as acquired:
            assert acquired is False
    assert not pool._active and not pool._waiting


@pytest.mark.parametrize('no_deadline', [False, True])
def test_slow_preparation_is_bounded_and_waiting_cancel_never_reads(tmp_path, no_deadline):
    pool = CodraxDispatch(tmp_path)
    finish, two_started, cancelled = Event(), Event(), Event()
    from threading import Lock
    lock = Lock()
    active, peak, calls = 0, 0, 0
    def read():
        nonlocal active, peak, calls
        with lock:
            active += 1
            calls += 1
            peak = max(peak, active)
            if active == 2:
                two_started.set()
        try:
            assert finish.wait(3)
            return 'ready'
        finally:
            with lock:
                active -= 1
    async def run():
        deadline = None if no_deadline else time.monotonic() + 5
        tasks = [asyncio.create_task(pool.prepare(read, deadline, lambda: None, lambda: False)) for _ in range(2)]
        assert await asyncio.to_thread(two_started.wait, 3)
        waiting = asyncio.create_task(pool.prepare(read, deadline, lambda: None, cancelled.is_set))
        cancelled.set()
        try:
            with pytest.raises(asyncio.CancelledError):
                await waiting
        finally:
            finish.set()
        assert await asyncio.gather(*tasks) == ['ready', 'ready']
        assert await pool.prepare(lambda: 'reused', deadline, lambda: None, lambda: False) == 'reused'
    asyncio.run(run())
    assert peak == 2 and calls == 2 and active == 0
