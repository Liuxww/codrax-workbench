"""Lossless on-disk aliases for repeated unit business fields, never rules."""
import copy
import json

from perfsage import native_unit
from perfsage.json_stream import utf8_chunks
from .execution_control import check_cancelled

SCHEMA='native-checkpoint-shared-fields/1'
_ENCODER=json.JSONEncoder(ensure_ascii=False,allow_nan=False,separators=(',',':'))


def _same(left,right,cancelled):
    pending=[iter(((left,right),))];visited=0
    while pending:
        try:a,b=next(pending[-1])
        except StopIteration:
            pending.pop();continue
        visited+=1
        if visited%1024==0:check_cancelled(cancelled)
        if type(a) is not type(b):return False
        if isinstance(a,dict):
            if a.keys()!=b.keys():return False
            pending.append(iter(zip(a.values(),map(b.__getitem__,a))))
        elif isinstance(a,(list,tuple)):
            if len(a)!=len(b):return False
            pending.append(iter(zip(a,b)))
        elif isinstance(a,float):
            if repr(a)!=repr(b):return False
        elif a!=b:return False
    return True


def encode(outcome,cancelled):
    if 'checkpoint_codec' in outcome:
        raise native_unit.NativeUnitRejected('native outcome already contains a checkpoint codec')
    analysis=outcome.get('analysis');receipt=outcome.get('receipt')
    payload=receipt.get('payload') if isinstance(receipt,dict) else None
    if not isinstance(analysis,dict) or not isinstance(payload,dict):return outcome
    shared=[]
    for key,value in payload.items():
        check_cancelled(cancelled)
        if key not in analysis or not isinstance(value,(list,dict)) or not _same(value,analysis[key],cancelled):continue
        # A reference should save bytes even for small/empty business fields.
        size=0
        for chunk in utf8_chunks(value,_ENCODER):
            size+=len(chunk)
            if size>=512:break
        if size>=512:shared.append(key)
    if not shared:return outcome
    compact=dict(outcome,receipt=dict(receipt,payload={key:value for key,value in payload.items() if key not in shared}))
    compact['checkpoint_codec']=dict(schema=SCHEMA,receipt_payload_from_analysis=shared)
    return compact


def decode(outcome):
    if not isinstance(outcome,dict) or 'checkpoint_codec' not in outcome:return outcome
    codec=outcome['checkpoint_codec']
    analysis=outcome.get('analysis');receipt=outcome.get('receipt')
    payload=receipt.get('payload') if isinstance(receipt,dict) else None
    if (not isinstance(codec,dict) or set(codec)!={'schema','receipt_payload_from_analysis'} or
            codec.get('schema')!=SCHEMA or outcome.get('schema')!='native-analysis-unit-result/1' or
            not isinstance(analysis,dict) or not isinstance(payload,dict)):
        raise native_unit.NativeUnitRejected('native checkpoint shared-field codec is invalid')
    keys=codec['receipt_payload_from_analysis']
    if (not isinstance(keys,list) or not keys or any(not isinstance(key,str) or not key for key in keys) or
            len(set(keys))!=len(keys) or any(key in payload or key not in analysis or
                not isinstance(analysis[key],(list,dict)) for key in keys)):
        raise native_unit.NativeUnitRejected('native checkpoint shared-field reference is invalid')
    restored=dict(outcome,receipt=dict(receipt,payload=dict(payload)))
    for key in keys:restored['receipt']['payload'][key]=copy.deepcopy(analysis[key])
    del restored['checkpoint_codec']
    return restored
