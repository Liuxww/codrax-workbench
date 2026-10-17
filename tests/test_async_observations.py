"""R03 endpoint/DB contracts through the real native source and query path."""
import sqlite3
import pytest
from test_public_lifecycle import raw_source
from test_public_mechanisms import MS
from test_trace_streamer import database
from test_native_trace import line,switch


def endpoint(body='F|10|H:R|17|I02000',stamp=4*MS,tid=10):
    return dict(timestamp_ns=stamp,emitter_tid=tid,body=body,source_line=19)


















