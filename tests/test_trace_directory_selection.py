"""Generated Codrax reports must not contaminate directory Trace inputs."""
from perfsage.vnext.importer import scan




def test_directory_filters_reports_archives_and_cache_but_preserves_auxiliary_files(tmp_path):
    from zipfile import ZipFile
    import gzip
    trace=tmp_path/'real.ftrace'
    trace.write_text('main-1 (1) [000] .... 1.000000: sched_switch: prev_pid=1 next_pid=2\n')
    (tmp_path/'report.html').write_text('<!doctype html><title>Report</title>')
    with ZipFile(tmp_path/'documents.zip','w') as archive:archive.writestr('notes.txt','notes')
    with gzip.open(tmp_path/'logs.gz','wb') as stream:stream.write(b'not a trace')
    for name in ('operations.json','io_map.csv','analysis.sqlite','trace.txt'):
        (tmp_path/name).write_text('auxiliary or unrelated')
    cached=tmp_path/'stage-cache';cached.mkdir();(cached/'copy.ftrace').write_text(trace.read_text())
    assert [row.path for row in scan([tmp_path],immutable_local=True)]==[str(trace.resolve())]
    assert (tmp_path/'operations.json').is_file() and (tmp_path/'io_map.csv').is_file()
