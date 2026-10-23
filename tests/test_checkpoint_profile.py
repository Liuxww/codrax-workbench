"""Offline field accounting is byte accurate and does not decode large values."""
import hashlib
import json

import pytest

from perfsage.vnext.checkpoint_profile import profile_checkpoint


def test_original_utf8_spans_arrays_and_exact_duplicate_candidates(tmp_path):
    evidence=[dict(name='中文\\"\n',value='x'*1000) for _ in range(3)]
    document=dict(analysis=dict(findings=evidence),receipt=dict(payload=evidence),continuation={})
    raw=json.dumps(document,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    path=tmp_path/'unit.json';path.write_bytes(raw)
    result=profile_checkpoint(path,depth=4)
    fields={tuple(row['path']):row for row in result['fields']}
    encoded=json.dumps(evidence,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    assert fields['analysis','findings']['bytes']==len(encoded)
    assert fields['analysis','findings']['items']==3
    assert fields['analysis','findings','[]']['count']==3
    assert fields['analysis','findings','[]','name']['count']==3
    assert result['file_bytes']==len(raw) and not result['path_limit_reached']
    assert result['exact_byte_duplicate_groups']==[dict(bytes=len(encoded),
        sha256=hashlib.sha256(encoded).hexdigest(),paths=[['analysis','findings'],['receipt','payload']])]
    assert path.read_bytes()==raw


def test_large_strings_escaped_at_chunk_boundary_and_path_limit(tmp_path,monkeypatch):
    value='x'*65525+'\\"中文'+'y'*150000
    path=tmp_path/'large.json'
    path.write_text(json.dumps(dict(analysis=dict(value=value,second=value)),ensure_ascii=False),encoding='utf-8')
    original_loads=json.loads
    def bounded_loads(raw,*args,**kwargs):
        assert len(raw)<=4096, 'profiling must not decode complete large values'
        return original_loads(raw,*args,**kwargs)
    monkeypatch.setattr(json,'loads',bounded_loads)
    report=profile_checkpoint(path,max_paths=2)
    assert report['path_limit_reached']
    fields={tuple(row['path']):row for row in report['fields']}
    assert fields['analysis','value']['bytes']==len(json.dumps(value,ensure_ascii=False).encode())
    assert fields['analysis','value']['count']==1


@pytest.mark.parametrize('raw',[b'{"a":[1,2}',b'{"a":"unfinished',b'{}{}'])
def test_truncated_or_invalid_structure_is_rejected(tmp_path,raw):
    path=tmp_path/'bad.json';path.write_bytes(raw)
    with pytest.raises(ValueError):profile_checkpoint(path)
