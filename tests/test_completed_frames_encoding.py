"""Reuse saved metadata without weakening the independent reference/read path."""
from contextlib import nullcontext,closing
from copy import deepcopy
import sqlite3

import pytest

from perfsage.vnext import completed_frames as frames
from test_completed_frames_concurrency import case


@pytest.mark.parametrize('count',[0,2,501])
def test_save_encodes_header_and_request_identity_once(tmp_path,monkeypatch,count):
    request,outcome=case(0)
    sample=outcome['analysis']['findings'][0]
    outcome['analysis']['findings']=[dict(sample,observation_id='frame-'+str(i)) for i in range(count)]
    outcome['continuation']={'opaque':'汉字🙂'*5000}
    before=deepcopy(outcome);headers=[];identities=[]
    encode=frames._encode;identity=frames._request_identity
    def encoded(value):
        if isinstance(value,dict) and 'frame_order' in value:headers.append(value)
        return encode(value)
    def identified(value):identities.append(value);return identity(value)
    monkeypatch.setattr(frames,'_encode',encoded)
    monkeypatch.setattr(frames,'_request_identity',identified)
    saved=frames.save(tmp_path,request,outcome,nullcontext,lambda:False)
    assert len(headers)==len(identities)==1
    assert outcome==before
    with closing(sqlite3.connect(saved['path'])) as db:
        data,digest=db.execute('SELECT data,digest FROM completed_unit').fetchone()
        assert digest==saved['header_sha256']==frames._digest(data)
        assert db.execute('SELECT COUNT(*) FROM frame_result').fetchone()[0]==count
    assert saved==frames.reference(tmp_path,request,outcome)
    assert frames.load(tmp_path,request)[0]==before


def test_independent_reference_keeps_legacy_database_path(tmp_path):
    request,outcome=case(0)
    saved=frames.save(tmp_path,request,outcome,nullcontext,lambda:False)
    legacy=tmp_path/'completed-frames.sqlite'
    from pathlib import Path
    Path(saved['path']).replace(legacy)
    reference=frames.reference(tmp_path,request,outcome)
    assert reference==dict(saved,path=str(legacy))
    assert frames.load(tmp_path,request)[0]==outcome
