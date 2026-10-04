from pathlib import Path
import runpy

from perfsage.sys_trace import PAGE_HEADER,EVENT_HEADER,PAGE_SIZE

helpers=runpy.run_path(str(Path(__file__).resolve().parents[1]/'scripts/build_harmony_startup_comparison.py'))


def page():
    body=b'ABCD'
    payload=EVENT_HEADER.pack(10,len(body))+body+EVENT_HEADER.pack(30,len(body))+body
    result=bytearray(PAGE_SIZE)
    PAGE_HEADER.pack_into(result,0,1_000_000,len(payload),0)
    result[PAGE_HEADER.size:PAGE_HEADER.size+len(payload)]=payload
    return bytes(result)


def test_binary_page_clock_warp_preserves_payload_and_event_identity():
    original=page()
    changed=helpers['mutate_page'](original,1_000_000,1.,[(1_000_010,1_000_030,3.)])
    assert helpers['page_bounds'](original)==(1_000_010,1_000_030)
    assert helpers['page_bounds'](changed)==(1_000_010,1_000_070)
    cursor=PAGE_HEADER.size
    for _ in range(2):
        _,size=EVENT_HEADER.unpack_from(original,cursor)
        begin=cursor+EVENT_HEADER.size
        assert original[begin:begin+size]==changed[begin:begin+size]
        assert EVENT_HEADER.unpack_from(changed,cursor)[1]==size
        cursor=begin+((size+3)&~3)


def test_identity_clock_warp_leaves_binary_page_identical():
    original=page()
    assert helpers['mutate_page'](original,1_000_000,1.,[])==original
