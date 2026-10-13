import mmap
import pytest
from perfsage.native_trace import CompactTraceIndex,TraceExtractionError


def test_short_decoded_cache_preserves_bytes_bounds_and_release():
    index=object.__new__(CompactTraceIndex)
    index._map=mmap.mmap(-1,1024);index._stream=None;index.string_offset=0;index.string_size=1024
    index._text_cache={}
    index._map[:5]=b'a\xffbcd'
    expected=b'a\xffbcd'.decode('utf8','replace')
    first=index._string(0,5)
    assert first==expected and index._string(0,5) is first
    assert index._string(5,0)=='' and index._string(5,0)==''
    index._string(100,200)
    assert (100,200) not in index._text_cache
    with pytest.raises(TraceExtractionError,match='out of bounds'):index._string(1000,25)
    index.close()
    assert not index._text_cache and index._map is None


def test_cache_capacity_is_only_storage_not_an_evidence_limit():
    index=object.__new__(CompactTraceIndex)
    index._map=mmap.mmap(-1,1024);index._stream=None;index.string_offset=0;index.string_size=1024
    index._map[:5]=b'hello';index._text_cache={(i,999):'old' for i in range(8192)}
    assert index._string(0,5)=='hello'
    assert len(index._text_cache)==1
    index.close()
