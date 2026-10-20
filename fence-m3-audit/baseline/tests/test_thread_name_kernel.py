import pytest
from perfsage import thread_name_kernel
from perfsage.trace_thread_names import recover_thread_names


def test_native_scheduler_tokens_match_regex_reference(tmp_path,monkeypatch):
    block=(b'prev_comm=alpha name prev_pid=12 next_comm=beta next_pid=123\n'
           b'prev_comm=wrong prev_pid=120 next_comm=<...> next_pid=12\n'
           b'prev_comm=last\xff name prev_pid=123 next_comm=right next_pid=12\n'
           b'next_pid=12\nnext_comm=not previous line\nprev_comm=<...> prev_pid=123\n')
    path=tmp_path/'sample.ftrace';path.write_bytes(block)
    original=thread_name_kernel.recorded_names
    if original(block,[b'12']) is None:pytest.skip('new native kernel not installed')
    actual=recover_thread_names(path,[12,123,120,999],{})
    monkeypatch.setattr(thread_name_kernel,'recorded_names',lambda *args:None)
    expected=recover_thread_names(path,[12,123,120,999],{})
    assert actual==expected=={12:'right',123:'last\ufffd name',120:'wrong',999:'线程 999'}


def test_native_block_boundaries_match_reference(tmp_path,monkeypatch):
    original=thread_name_kernel.recorded_names
    if original(b'',[]) is None:pytest.skip('new native kernel not installed')
    monkeypatch.setattr('perfsage.trace_thread_names._NAME_SCAN_BYTES',20)
    path=tmp_path/'boundary.ftrace'
    path.write_bytes(b'prev_comm=first name prev_pid=1\n'+b'x'*41+b'\nnext_comm=second next_pid=2\n')
    actual=recover_thread_names(path,[1,2,3],{})
    monkeypatch.setattr(thread_name_kernel,'recorded_names',lambda *args:None)
    assert actual==recover_thread_names(path,[1,2,3],{})
