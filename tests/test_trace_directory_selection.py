"""Generated Codrax reports must not contaminate directory Trace inputs."""
from perfsage.vnext.importer import scan
from perfsage.vnext.entry_support import preflight
from perfsage.vnext.cli import build_parser


def test_scan_and_preflight_exclude_codrax_output(tmp_path):
    trace=tmp_path/'real.ftrace'
    trace.write_text('main-1 (1) [000] .... 1.000000: sched_switch: prev_pid=1 next_pid=2\n')
    generated=tmp_path/'.codrax'/'output'
    generated.mkdir(parents=True)
    (generated/'report.html').write_text('<!doctype html><title>Analysis</title>')
    (generated/'copied.ftrace').write_text(trace.read_text())
    rows=scan([tmp_path])
    assert [row.path for row in rows]==[str(trace.resolve())]
    args=build_parser().parse_args(['run',str(tmp_path)])
    assert preflight(args,config={})['trace_files']==1
    # An explicit file is still inspected, rather than silently disappearing.
    assert scan([generated/'report.html'])[0].status=='unsupported'
