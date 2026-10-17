import json
from pathlib import Path
import pytest

from perfsage.vnext import importer
from perfsage.vnext.engine import analyze_run

TRACE=('main-10 ( 100) [000] .... 1.000000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=10\n'
       'main-10 ( 100) [000] .... 1.000001: tracing_mark_write: B|10|Choreographer#doFrame 100\n'
       'main-10 ( 100) [000] .... 1.120001: tracing_mark_write: E\n')


def setup_inputs(tmp_path):
    roots=[]
    for side in ('target','baseline'):
        root=tmp_path/side;root.mkdir();(root/'same.ftrace').write_text(TRACE)
        (root/'notes.txt').write_text('unrelated')
        roots.append(root)
    config=tmp_path/'settings.json'
    config.write_text(json.dumps(dict(workers=1,backend='python',codrax=dict(enabled=False),
                                     llm=dict(enabled=False),jank_detection=dict(mode='frame_duration'))))
    return roots,config






def test_scandir_prunes_ignored_dirs_and_skips_unrelated_path_checks(tmp_path,monkeypatch):
    root=tmp_path/'traces';nested=root/'case';nested.mkdir(parents=True)
    ignored=root/'outputs';ignored.mkdir();(ignored/'ignored.ftrace').write_text(TRACE)
    (nested/'a.SYSTRACE').write_text(TRACE);(nested/'notes.txt').write_text('notes')
    original=Path.stat
    def checked(path,*args,**kwargs):
        if path.name=='notes.txt':pytest.fail('unrelated Path.stat')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'stat',checked)
    rows=importer.scan([root,root],immutable_local=True)
    assert len(rows)==1 and Path(rows[0].path).name=='a.SYSTRACE'
    assert rows[0].status=='discovered'
