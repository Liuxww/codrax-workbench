"""Lossless on-disk aliases for repeated unit business fields, never rules."""
import copy
import json

from perfsage import native_unit
from perfsage.json_stream import utf8_chunks
from .execution_control import check_cancelled

SCHEMA='native-checkpoint-shared-fields/1'
BUDGET_SCHEMA='native-checkpoint-shared-fields/2'
SUBTREE_SCHEMA='native-checkpoint-shared-fields/3'
_ENCODER=json.JSONEncoder(ensure_ascii=False,allow_nan=False,separators=(',',':'))


def _same(left,right,cancelled):
    pending=[iter(((left,right),))];visited=0
    while pending:
        try:a,b=next(pending[-1])
        except StopIteration:
            pending.pop();continue
        visited+=1
        if visited%1024==0:check_cancelled(cancelled)
        if a is b:continue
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
    continuation=outcome.get('continuation')
    budget=receipt.get('budget_receipt')
    budget_shared=(isinstance(continuation,dict) and 'budget_receipt' in continuation and
                   isinstance(budget,(dict,list)) and bool(budget) and
                   _same(budget,continuation['budget_receipt'],cancelled))
    if budget_shared:
        size=0
        for chunk in utf8_chunks(budget,_ENCODER):
            check_cancelled(cancelled)
            size+=len(chunk)
            if size>=512:break
        budget_shared=size>=512
    if not shared and not budget_shared:return outcome
    compact=dict(outcome,receipt=dict(receipt,payload={key:value for key,value in payload.items() if key not in shared}))
    compact['checkpoint_codec']=dict(schema=SCHEMA,receipt_payload_from_analysis=shared)
    if budget_shared:
        compact['continuation']={key:value for key,value in continuation.items() if key!='budget_receipt'}
        compact['checkpoint_codec'].update(schema=BUDGET_SCHEMA,continuation_budget_from_receipt=True)
    return compact


def decode(outcome,*,resume_only=False,cancelled=lambda:False):
    """Resume consumes analysis/continuation and discards the receipt payload.

    Validate every alias in either mode. Only the full outcome reader needs
    independently mutable copies of payload and budget fields on both sides.
    """
    if not isinstance(outcome,dict) or 'checkpoint_codec' not in outcome:return outcome
    codec=outcome['checkpoint_codec']
    analysis=outcome.get('analysis');receipt=outcome.get('receipt')
    payload=receipt.get('payload') if isinstance(receipt,dict) else None
    nested=isinstance(codec,dict) and codec.get('schema')==SUBTREE_SCHEMA
    budget_shared=isinstance(codec,dict) and (codec.get('schema')==BUDGET_SCHEMA or
        nested and 'continuation_budget_from_receipt' in codec)
    expected={'schema','receipt_payload_from_analysis'}
    if budget_shared:expected.add('continuation_budget_from_receipt')
    if nested:expected.add('nested_fields')
    if (not isinstance(codec,dict) or set(codec)!=expected or
            codec.get('schema') not in (SCHEMA,BUDGET_SCHEMA,SUBTREE_SCHEMA) or outcome.get('schema')!='native-analysis-unit-result/1' or
            not isinstance(analysis,dict) or not isinstance(payload,dict)):
        raise native_unit.NativeUnitRejected('native checkpoint shared-field codec is invalid')
    keys=codec['receipt_payload_from_analysis']
    if (not isinstance(keys,list) or (not keys and not budget_shared and not nested) or any(not isinstance(key,str) or not key for key in keys) or
            len(set(keys))!=len(keys) or any(key in payload or key not in analysis or
                not isinstance(analysis[key],(list,dict)) for key in keys)):
        raise native_unit.NativeUnitRejected('native checkpoint shared-field reference is invalid')
    if budget_shared:
        continuation=outcome.get('continuation')
        if (codec['continuation_budget_from_receipt'] is not True or not isinstance(continuation,dict) or
                'budget_receipt' in continuation or not isinstance(receipt.get('budget_receipt'),(dict,list))):
            raise native_unit.NativeUnitRejected('native checkpoint shared-field budget reference is invalid')
    restored=(_restore_subtrees(outcome,codec.get('nested_fields'),cancelled) if nested else dict(outcome))
    analysis=restored['analysis'];receipt=restored['receipt'];payload=receipt['payload']
    if budget_shared:continuation=restored['continuation']
    restored=dict(restored,receipt=dict(receipt,payload=dict(payload)))
    if not resume_only:
        for key in keys:restored['receipt']['payload'][key]=copy.deepcopy(analysis[key])
    if budget_shared:
        budget=receipt['budget_receipt'] if resume_only else copy.deepcopy(receipt['budget_receipt'])
        restored['continuation']=dict(continuation,budget_receipt=budget)
    del restored['checkpoint_codec']
    return restored


def _restore_subtrees(outcome,aliases,cancelled,*,read_only=False):
    """Only the private frame projection borrows mirrors. Checkpoints own their copies."""
    if not isinstance(aliases,list) or not aliases:
        raise native_unit.NativeUnitRejected('native checkpoint shared-field subtree table is invalid')
    restored=dict(outcome);owned={id(restored)};seen=set()
    def reject():raise native_unit.NativeUnitRejected('native checkpoint shared-field subtree reference is invalid')
    def valid(path):
        return isinstance(path,list) and path and all(type(step) is str or type(step) is int and step>=0 for step in path)
    def resolve(path,mutable=False):
        node=restored
        for step in path:
            if not (isinstance(node,dict) and type(step) is str and step in node or
                    isinstance(node,list) and type(step) is int and 0<=step<len(node)):reject()
            child=node[step]
            if mutable and isinstance(child,(dict,list)) and id(child) not in owned:
                child=dict(child) if isinstance(child,dict) else list(child);node[step]=child;owned.add(id(child))
            node=child
        return node
    for pair in reversed(aliases):
        check_cancelled(cancelled)
        if not isinstance(pair,list) or len(pair)!=2 or not all(valid(path) for path in pair):reject()
        target,source=pair
        local=(len(source)>=4 and (len(target)==len(source) and target[:-1]==source[:-1] and
            target[-1]=='wait_chain' and source[-1]=='sleep_investigation' or
            len(target)==len(source)+1 and target[:-2]==source[:-1] and
            target[-2]=='result' and source[-1]!='result' and target[-1]==source[-1]))
        if not local or tuple(target) in seen:reject()
        seen.add(tuple(target));parent=resolve(target[:-1],True);value=resolve(source)
        if not isinstance(parent,dict) or type(target[-1]) is not str or target[-1] in parent or not isinstance(value,(dict,list)):reject()
        parent[target[-1]]=value if read_only else copy.deepcopy(value)
        # Native objects use ordered string maps; retain that order on restoration.
        ordered=sorted(parent.items());parent.clear();parent.update(ordered)
    return restored
