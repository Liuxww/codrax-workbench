import json
import struct

from perfsage.sys_trace import FILE_HEADER, SEGMENT_HEADER, PAGE_HEADER, EVENT_HEADER, PAGE_SIZE
from test_vnext_window_inputs import _workbook


def _line(tid, process, second, tag, marker):
    return ('worker-%d (%d) [000] .... %.6f: tracing_mark_write: %s|%d|%s\n' %
            (tid, process, second, tag, process, marker))




























