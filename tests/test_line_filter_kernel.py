import io
import random
import pytest
from perfsage import line_filter_kernel


def expected(data,patterns):
    return [line for line in io.BytesIO(data) if any(pattern in line for pattern in patterns)]


def test_byte_sieve_preserves_physical_lines_overlaps_binary_and_empty_patterns():
    rng=random.Random(3005)
    data=b'\r\n'.join(bytes(rng.randrange(256) for _ in range(rng.randrange(120))) for _ in range(250))+b'no newline'
    for patterns in ((b'a',b'ab',b'aba',b'\0'),(),(b'',),(b'\n',),(b'\r\na',)):
        index=line_filter_kernel.build(patterns)
        if index is None:pytest.skip('new line-filter kernel unavailable')
        try:assert list(index.lines(data))==expected(data,patterns)
        finally:index.close()
        for block in (1,17,99,1024):
            assert list(line_filter_kernel.matching_lines(io.BytesIO(data),patterns,block))==expected(data,patterns)


def test_sieve_stream_restores_split_markers_large_lines_and_final_fragment(monkeypatch):
    patterns=(b'resume',b'QueuedBuffer',b'x\0y')
    data=b'ordinary\n'+b'a'*5000+b'resume\n'+b'QueuedBuffer\r\n'+b'x\0y'
    if line_filter_kernel.build(patterns) is None:pytest.skip('new line-filter kernel unavailable')
    assert list(line_filter_kernel.matching_lines(io.BytesIO(data),patterns,7))==expected(data,patterns)
    monkeypatch.setattr(line_filter_kernel,'build',lambda patterns:None)
    assert list(line_filter_kernel.matching_lines(io.BytesIO(data),patterns,7))==expected(data,patterns)


def test_sieve_generator_can_close_before_reading_all_input():
    index=line_filter_kernel.build((b'a',))
    if index is None:pytest.skip('new line-filter kernel unavailable')
    iterator=index.lines(b'a\na\n');assert next(iterator)==b'a\n';iterator.close()
    assert list(index.lines(b'a\n'))==[b'a\n']
    index.close();index.close()


def test_compiled_sieve_is_shared_by_concurrent_readers():
    from concurrent.futures import ThreadPoolExecutor
    patterns=(b'needle',b'other');index=line_filter_kernel.build(patterns)
    if index is None:pytest.skip('new line-filter kernel unavailable')
    blocks=[(b'ordinary\nneedle\r\nother\n'*100)+str(i).encode('ascii') for i in range(64)]
    try:
        with ThreadPoolExecutor(max_workers=8) as workers:
            results=list(workers.map(lambda block:list(index.lines(block)),blocks))
        assert results==[expected(block,patterns) for block in blocks]
    finally:index.close()
