"""Generate the A16/G02 platform-window synthetic corpus.

The corpus is intentionally small and hand-derived.  It never reads a real
Trace, a development fixture or a product result.  Running this module twice
must produce byte-identical files; ``freeze.json`` binds those bytes.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "inputs"

# Trace-local seconds for readability; emitted as 9-decimal ftrace stamps.
def _stamp(seconds):
    return "%.9f" % seconds


def _mark(comm, tid, pid, seconds, payload):
    return "%s-%d (%4d) [000] .... %s: tracing_mark_write: %s\n" % (
        comm, tid, pid, _stamp(seconds), payload)


def _open(comm, tid, pid, seconds, payload):
    return _mark(comm, tid, pid, seconds, "B|%d|%s" % (tid, payload))


def _close(comm, tid, pid, seconds):
    return _mark(comm, tid, pid, seconds, "E")


def _switch(comm, tid, pid, seconds, text):
    return "%s-%d (%4d) [000] .... %s: sched_switch: %s\n" % (
        comm, tid, pid, _stamp(seconds), text)


def _write(name, rows):
    path = INPUTS / name
    path.write_text("".join(rows), encoding="utf-8", newline="\n")
    return path


def platform_mixed():
    """One Trace holding AOSP, guest-in-OH (AOSP app) and OH application frames.

    No scheduler rows are written: a dropped frame must still be counted even
    though no conclusion can be established from this source.
    """
    rows = []
    # AOSP application: one long (50 ms) and one normal frame.
    rows += [_open("com.example.aosp", 100, 100, 1.000, "Choreographer#doFrame 1001"),
             _close("com.example.aosp", 100, 100, 1.050),
             _open("com.example.aosp", 100, 100, 1.100, "Choreographer#doFrame 1002"),
             _close("com.example.aosp", 100, 100, 1.110)]
    # Guest (AOSP behaviour inside the OH host): 40 ms and 10 ms.
    rows += [_open("com.example.guest", 300, 300, 1.200, "Choreographer#doFrame 3001"),
             _close("com.example.guest", 300, 300, 1.240),
             _open("com.example.guest", 300, 300, 1.260, "Choreographer#doFrame 3002"),
             _close("com.example.guest", 300, 300, 1.270)]
    # OH application: two OnVsyncEvent frames (40 ms and 35 ms).
    rows += [_open("com.example.oh", 200, 200, 1.300, "H:OnVsyncEvent now:1300000000"),
             _close("com.example.oh", 200, 200, 1.340),
             _open("com.example.oh", 200, 200, 1.400, "H:OnVsyncEvent now:1400000000"),
             _close("com.example.oh", 200, 200, 1.435)]
    return _write("platform_mixed.ftrace", rows)


def platform_mixed_facts():
    """Direct fact path: a Trace Streamer style SQLite export for the same shape.

    This is *not* a parser test.  It exercises the documented
    ``openharmony_sys_export`` input path and the same application-frame
    platform selection on already-decoded facts.
    """
    path = INPUTS / "platform_mixed_facts.db"
    if path.exists():
        path.unlink()
    db = sqlite3.connect(path)
    try:
        db.executescript("""
            CREATE TABLE thread(itid,tid,name,ipid);
            CREATE TABLE process(ipid,pid,name);
            CREATE TABLE trace_range(start_ts,end_ts);
            CREATE TABLE stat(stat_type,count);
            CREATE TABLE callstack(id,parent_id,name,ts,dur,callid,cookie,cat,argsetid);
            CREATE TABLE thread_state(id,ts,dur,tid,cpu,state,arg_setid);
            CREATE TABLE instant(ts,name,ref,wakeup_from,ref_type);
            INSERT INTO process VALUES(1,100,'com.example.aosp'),(2,200,'com.example.oh');
            INSERT INTO thread VALUES(1,100,'com.example.aosp',1),(2,200,'com.example.oh',2);
            INSERT INTO trace_range VALUES(1000000000,2000000000);
            INSERT INTO stat VALUES('received',4),('data_lost',0);
            INSERT INTO callstack VALUES
                (11,4294967295,'Choreographer#doFrame 5101',1000000000,50000000,1,NULL,NULL,NULL),
                (12,4294967295,'H:OnVsyncEvent now:1200000000',1200000000,40000000,1,NULL,NULL,NULL);
            INSERT INTO thread_state VALUES
                (1,1000000000,50000000,100,'0','Running',NULL),
                (2,1200000000,40000000,200,'0','Running',NULL);
            """)
        db.commit()
    finally:
        db.close()
    return path


def fence_fallback_long():
    rows = [_open("com.example.aosp", 100, 100, 0.020, "Choreographer#doFrame 6001"),
            _close("com.example.aosp", 100, 100, 0.070),
            _open("com.example.aosp", 100, 100, 0.080, "Choreographer#doFrame 6002"),
            _close("com.example.aosp", 100, 100, 0.090)]
    return _write("fence_fallback_long.ftrace", rows)


def fence_fallback_short():
    rows = []
    for index, start in enumerate((0.020, 0.040, 0.060)):
        rows += [_open("com.example.aosp", 100, 100, start,
                       "Choreographer#doFrame %d" % (6101 + index)),
                 _close("com.example.aosp", 100, 100, start + 0.010)]
    return _write("fence_fallback_short.ftrace", rows)


def fence_boundary():
    """Window [10 ms, 110 ms).  The prior frame ends exactly at start; the
    excluded frame starts exactly at end.  Neither may become an in-window
    observation by a half-open interval error.
    """
    rows = [_open("com.example.aosp", 100, 100, 0.000, "Choreographer#doFrame 6201"),
            _close("com.example.aosp", 100, 100, 0.010),
            _open("com.example.aosp", 100, 100, 0.020, "Choreographer#doFrame 6202"),
            _close("com.example.aosp", 100, 100, 0.030),
            _open("com.example.aosp", 100, 100, 0.110, "Choreographer#doFrame 6203"),
            _close("com.example.aosp", 100, 100, 0.120)]
    return _write("fence_boundary.ftrace", rows)


def _present_cycle(rows, seconds, display, serial):
    """One CompThread composition whose fence wait returns after the composition.

    The endpoint is the exact ``Waiting for PresentFence_<display> <serial>``
    return, so the serial is the per-thread presentation generation.
    """
    rows += [_open("CompThread_500", 500, 500, seconds, "H:CommitLayers rate:60"),
             _open("CompThread_500", 500, 500, seconds + 0.005,
                   "H:PresentFence_%d %d" % (display, serial)),
             _close("CompThread_500", 500, 500, seconds + 0.010),
             _close("CompThread_500", 500, 500, seconds + 0.015),
             _open("CompThread_500", 500, 500, seconds + 0.020,
                   "H:Waiting for PresentFence_%d %d" % (display, serial)),
             _close("CompThread_500", 500, 500, seconds + 0.050)]


def fence_thread_generation(serial_step):
    rows = [_open("com.example.aosp", 100, 100, 0.900, "Choreographer#doFrame 6301"),
            _close("com.example.aosp", 100, 100, 0.950),
            _open("com.example.aosp", 100, 100, 1.100, "Choreographer#doFrame 6302"),
            _close("com.example.aosp", 100, 100, 1.140)]
    _present_cycle(rows, 1.000, 1, 20)
    _present_cycle(rows, 1.100, 1, 20 + serial_step)
    name = "fence_thread_generation.ftrace" if serial_step == 1 else "fence_thread_generation_jump.ftrace"
    return _write(name, rows)


def post_and_wait(with_post):
    rows = [
        # Main application frame (50 ms).
        _open("com.example.aosp", 100, 100, 1.000, "Choreographer#doFrame 7001"),
        # Scheduler handoff: main -> render at the exact postAndWait span.
        _close("com.example.aosp", 100, 100, 1.050),
        # RenderThread frame with the same frame identity and process.
        _open("RenderThread", 101, 100, 1.020, "DrawFrame 7001"),
        _close("RenderThread", 101, 100, 1.045),
    ]
    if with_post:
        rows += [_open("com.example.aosp", 100, 100, 1.020, "postAndWait"),
                 _close("com.example.aosp", 100, 100, 1.045)]
    rows += [
        _switch("idle", 0, 0, 1.000,
                "prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120"),
        _switch("com.example.aosp", 100, 100, 1.020,
                "prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=101 next_prio=120"),
        _switch("RenderThread", 101, 100, 1.045,
                "prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=100 next_prio=120"),
        _switch("com.example.aosp", 100, 100, 1.050,
                "prev_pid=100 prev_prio=120 prev_state=X ==> next_pid=0 next_prio=120"),
    ]
    # Stable chronological output order is required by the parser.
    rows.sort(key=lambda line: float(line.split(".... ", 1)[1].split(":", 1)[0]))
    return _write("post_and_wait.ftrace" if with_post else "post_and_wait_missing.ftrace", rows)


def startup_oh_multi():
    rows = []
    for base, suffix in ((1.000, "one"), (5.000, "two")):
        rows += [_open("com.example.oh", 200, 200, base,
                       "H:HandleLaunchAbility##com.example.oh.%s" % suffix),
                 _close("com.example.oh", 200, 200, base + 0.005),
                 _open("com.example.oh", 200, 200, base + 0.010,
                       "H:JsUIAbility::OnStart"),
                 _close("com.example.oh", 200, 200, base + 0.020),
                 _open("com.example.oh", 200, 200, base + 0.030,
                       "H:MarshRSTransactionData cmdCount: 1"),
                 _close("com.example.oh", 200, 200, base + 0.035)]
    return _write("startup_oh_multi.ftrace", rows)


def startup_oh_nested():
    """One OnStart and an OnForeground callback nested inside it.

    The callback is proven to belong to the same launch by synchronous call
    ancestry, so only one launch occurrence exists.  This is not a TID dedupe.
    """
    rows = [_open("com.example.oh", 200, 200, 1.000,
                  "H:HandleLaunchAbility##com.example.oh"),
            _close("com.example.oh", 200, 200, 1.005),
            _open("com.example.oh", 200, 200, 1.010, "H:JsUIAbility::OnStart"),
            _open("com.example.oh", 200, 200, 1.015, "H:JsUIAbility::OnForeground"),
            _close("com.example.oh", 200, 200, 1.020),
            _close("com.example.oh", 200, 200, 1.030),
            _open("com.example.oh", 200, 200, 1.040, "H:MarshRSTransactionData cmdCount: 1"),
            _close("com.example.oh", 200, 200, 1.045)]
    return _write("startup_oh_nested.ftrace", rows)


def startup_guest_no_bridge():
    """Guest lifecycle and a buffer submission but no desktop click bridge."""
    rows = [_open("com.example.guest", 100, 100, 1.000, "activityStart"),
            _close("com.example.guest", 100, 100, 1.005),
            _open("com.example.guest", 100, 100, 1.010, "activityResume"),
            _close("com.example.guest", 100, 100, 1.015),
            _open("com.example.guest", 100, 100, 1.025,
                  "QueuedBuffer - com.example.guest"),
            _close("com.example.guest", 100, 100, 1.030)]
    return _write("startup_guest_no_bridge.ftrace", rows)


def startup_focus_only():
    """Focus-only guest evidence: a launch candidate without a proven origin."""
    rows = [_open("com.example.guest", 100, 100, 1.000,
                  "MSG_WINDOW_FOCUS_CHANGED hasFocus=true"),
            _close("com.example.guest", 100, 100, 1.005),
            _open("com.example.guest", 100, 100, 1.010,
                  "QueuedBuffer - com.example.guest"),
            _close("com.example.guest", 100, 100, 1.015)]
    return _write("startup_focus_only.ftrace", rows)


# --------------------------------------------------------------------------
# Minimal .xlsx writer: the production reader only needs the OOXML parts that
# carry the first sheet, inline strings and the workbook relationship.
# --------------------------------------------------------------------------
_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"""
_ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""
_WORKBOOK = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="窗口" sheetId="1" r:id="rId1"/></sheets></workbook>"""
_WORKBOOK_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>"""


def _column(index):
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _cell(reference, value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return '<c r="%s"><v>%s</v></c>' % (reference, value)
    text = str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return '<c r="%s" t="inlineStr"><is><t>%s</t></is></c>' % (reference, text)


def _sheet(header, rows):
    body = []
    for number, row in enumerate([header] + list(rows), 1):
        cells = "".join(_cell("%s%d" % (_column(index), number), value)
                        for index, value in enumerate(row, 1))
        body.append('<row r="%d">%s</row>' % (number, cells))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData>%s</sheetData></worksheet>' % "".join(body))


def write_xlsx(path, header, rows):
    sheet = _sheet(header, rows)

    def entry(name, payload):
        info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
        info.compress_type = ZIP_DEFLATED
        info.external_attr = 0o600 << 16
        return info, payload.encode("utf-8")

    with ZipFile(path, "w") as archive:
        for name, payload in (
                ("[Content_Types].xml", _CONTENT_TYPES),
                ("_rels/.rels", _ROOT_RELS),
                ("xl/workbook.xml", _WORKBOOK),
                ("xl/_rels/workbook.xml.rels", _WORKBOOK_RELS),
                ("xl/worksheets/sheet1.xml", sheet)):
            info, data = entry(name, payload)
            archive.writestr(info, data)


def excel_workbooks():
    # Relative names keep the workbook byte-identical after a repository move;
    # the production reader resolves them against an explicit trace_root.
    write_xlsx(INPUTS / "fence_windows.xlsx",
               ["分析类型", "Trace路径", "开始时间", "结束时间", "应用名", "用例", "操作"],
               [["fence-gap", "fence_fallback_long.ftrace", 10, 110, "com.example.aosp", "窗口A", "打开"],
                ["fence-gap", "fence_fallback_long.ftrace", 60, 120, "com.example.aosp", "窗口A", "滑动"]])
    write_xlsx(INPUTS / "startup_windows.xlsx",
               ["分析类型", "Trace路径", "开始时间", "结束时间", "应用名"],
               [["startup", "startup_guest_no_bridge.ftrace", 900, 1200, "com.example.guest"]])


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build(target=INPUTS):
    global INPUTS
    original = INPUTS
    INPUTS = Path(target)
    INPUTS.mkdir(parents=True, exist_ok=True)
    try:
        paths = [platform_mixed(), platform_mixed_facts(), fence_fallback_long(),
                 fence_fallback_short(), fence_boundary(), fence_thread_generation(1),
                 fence_thread_generation(2), post_and_wait(True), post_and_wait(False),
                 startup_oh_multi(), startup_oh_nested(), startup_guest_no_bridge(),
                 startup_focus_only()]
        excel_workbooks()
        paths += [INPUTS / "fence_windows.xlsx", INPUTS / "startup_windows.xlsx"]
        return {path.name: digest(path) for path in sorted(paths)}
    finally:
        INPUTS = original


if __name__ == "__main__":
    result = build()
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
