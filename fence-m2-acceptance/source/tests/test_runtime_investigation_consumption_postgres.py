from test_runtime_postgres import repository
from test_runtime_investigation_consumption import (
    test_completion_replay_does_not_prepare_or_invoke_twice as replay,
    test_concurrent_consumers_cannot_run_same_reserved_frame as concurrent,
    test_cancel_during_invocation_fences_result as cancelled,
)


def test_consumption_replay_postgres(repository,tmp_path):replay(repository,tmp_path)


def test_consumption_concurrency_postgres(repository,tmp_path):concurrent(repository,tmp_path)


def test_consumption_cancel_postgres(repository,tmp_path):cancelled(repository,tmp_path)
