from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from perfsage.analysis_state import AnalysisState


def test_parallel_initialization_and_writes_preserve_all_datasets(tmp_path):
    path = tmp_path / 'state.sqlite3'
    barrier = Barrier(8)
    def work(index):
        barrier.wait(timeout=5)
        state = AnalysisState(path, str(index))
        state.register_frames([dict(frame_key='frame', scope={'app': index})])
        for n in range(20):
            state.put(str(n), {'value': index})
        state.mark_frame('frame', 'phenomenon', 'trace_facts')
        return state
    with ThreadPoolExecutor(max_workers=8) as pool:
        states = list(pool.map(work, range(8)))
    assert len({id(state._db_lock) for state in states}) == 1
    for index, state in enumerate(states):
        assert len(state.get_many(map(str, range(20)))) == 20
        assert state.get('0') == {'value': index}
        assert state.coverage()['counts']['phenomenon'] == 1


def test_same_dataset_concurrent_reservations_respect_limit(tmp_path):
    states = [AnalysisState(tmp_path/'state.sqlite3', 'same') for _ in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda i: states[i].reserve_decision('problem', str(i)), range(8)))
    assert sum(results) == 2
