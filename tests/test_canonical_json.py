import hashlib
import json
import random
import pytest
from perfsage.canonical_json import fragments
from perfsage.stage_cache_vnext import StageCache


def reference(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False)


def test_native_chunks_preserve_exact_bytes_and_checksum():
    rng=random.Random(41)
    rows=[dict(name='中文\\\n\"'+str(index),time=rng.random(),
               states=[-0.0,None,True,False,index,10**80],
               child={'z':[], 'a':{'x':rng.randrange(-10**15,10**15)}})
          for index in range(2000)]
    value={'functions':rows,'shared':rows[:5],'tuple':(1,2),'empty':{}}
    before=reference(value)
    actual=''.join(fragments(value))
    assert actual==before and reference(value)==before
    assert b''.join(StageCache._canonical_bytes(value))==before.encode('utf8')
    assert StageCache._value_checksum(value)==hashlib.sha256(before.encode('utf8')).hexdigest()


def test_native_encoder_never_receives_large_container(monkeypatch):
    value={'rows':[{'x':index,'y':[index,None]} for index in range(5000)]}
    expected=reference(value)
    original=json.JSONEncoder.iterencode;seen=[]
    def tracked(self,value,_one_shot=False):
        if _one_shot:
            def count(item):
                if isinstance(item,dict):return 1+sum(count(child) for child in item.values())
                if isinstance(item,(tuple,list)):return 1+sum(count(child) for child in item)
                return 1
            seen.append(count(value));assert seen[-1]<=512
        return original(self,value,_one_shot=_one_shot)
    monkeypatch.setattr(json.JSONEncoder,'iterencode',tracked)
    assert ''.join(fragments(value))==expected
    assert seen and len(seen)>1


@pytest.mark.parametrize('value',[{1:'integer',2:'two'}, {None:1}, {True:2},
    {'large':'x'*10000,'nested':[{}]*1000}, ['é',1.2e-30,-0.0], tuple(range(1000))])
def test_standard_key_and_scalar_semantics(value):
    assert ''.join(fragments(value))==reference(value)


@pytest.mark.parametrize('bad',[float('nan'),float('inf'),object(),{1:1,'a':2}])
def test_invalid_values_fail_without_silent_replacement(bad):
    value={'rows':[0]*1000,'invalid':bad}
    with pytest.raises((ValueError,TypeError)):reference(value)
    with pytest.raises((ValueError,TypeError)):''.join(fragments(value))


def test_cycles_rejected_but_shared_noncyclic_container_allowed():
    row=[1,2];value=[row]*1000
    assert ''.join(fragments(value))==reference(value)
    row.append(row)
    with pytest.raises(ValueError,match='Circular reference'):''.join(fragments(value))


def test_large_strings_split_container_without_whole_payload_encoding(monkeypatch):
    value=['x'*20000]*100
    expected=reference(value)
    original=json.JSONEncoder.iterencode;encoded_sizes=[]
    def tracked(self,item,_one_shot=False):
        pieces=original(self,item,_one_shot=_one_shot)
        if _one_shot:
            pieces=list(pieces)
            encoded_sizes.append(sum(len(piece) for piece in pieces))
            assert encoded_sizes[-1]<256*1024
        return pieces
    monkeypatch.setattr(json.JSONEncoder,'iterencode',tracked)
    assert ''.join(fragments(value))==expected
    assert len(encoded_sizes)==100
