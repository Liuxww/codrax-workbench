"""Lossless, checkpoint-local pooling of repeated evidence records.

Public findings and reports stay expanded. Paths explicitly identify encoded
lists, so source data cannot be mistaken for a reference token. Old checkpoints
remain readable; each decoded occurrence owns its own mutable record.
"""
from copy import deepcopy
import hashlib
import json

VERSION='checkpoint-evidence/1'
FIELDS=frozenset(('functions','nodes','edges','states','events','records','slices',
                  'blocker_ranking','segments'))


def _lists(value,path=(),*,pool_ledgers=False):
    if isinstance(value,dict):
        for key,child in value.items():
            if pool_ledgers and key=='frame_attribution' and isinstance(child,dict) and path[:1]==('frame_card',):
                yield path+(key,),[child]
            elif key in FIELDS and isinstance(child,list):yield path+(key,),child
            elif isinstance(child,(dict,list)):
                yield from _lists(child,path+(key,),pool_ledgers=pool_ledgers)
    elif isinstance(value,list):
        for index,child in enumerate(value):
            if isinstance(child,(dict,list)):
                yield from _lists(child,path+(index,),pool_ledgers=pool_ledgers)


def encode(checkpoint):
    """Pool only repeated large dict rows, keeping singleton records inline."""
    receipt=checkpoint['receipt'];counts={};candidates=[]
    for path,rows in _lists(receipt):
        keys=[]
        for row in rows:
            if not isinstance(row,dict):keys.append(None);continue
            blob=json.dumps(row,ensure_ascii=False,separators=(',',':')).encode('utf8')
            key=hashlib.sha256(blob).hexdigest() if len(blob)>=160 else None
            keys.append(key)
            if key is not None:counts[key]=counts.get(key,0)+1
        candidates.append((path,keys))
    repeated={key for key,count in counts.items() if count>1}
    if not repeated:return checkpoint
    # Copy only changed ancestors; retain all unrelated evidence by reference.
    root=dict(receipt);pool=[];positions={};paths=[]
    def replace(path,value):
        original=receipt;target=root
        for key in path[:-1]:
            child=original[key]
            if target[key] is child:target[key]=dict(child) if isinstance(child,dict) else list(child)
            target=target[key];original=child
        target[path[-1]]=value
    for path,keys in candidates:
        if not any(key in repeated for key in keys):continue
        rows=receipt
        for key in path:rows=rows[key]
        encoded=[]
        for row,key in zip(rows,keys):
            if key not in repeated:encoded.append([0,row]);continue
            if key not in positions:positions[key]=len(pool);pool.append(row)
            encoded.append([1,positions[key]])
        replace(path,encoded);paths.append(list(path))
    return dict(checkpoint,receipt=root,receipt_codec=dict(version=VERSION,paths=paths,pool=pool))


def decode(checkpoint):
    codec=checkpoint.get('receipt_codec')
    if codec is None:return checkpoint['receipt']
    if codec.get('version')!=VERSION:raise ValueError('unsupported checkpoint evidence codec')
    if (not isinstance(codec.get('paths'),list) or not isinstance(codec.get('pool'),list)
            or any(not isinstance(row,dict) for row in codec['pool'])):
        raise ValueError('invalid checkpoint evidence table')
    original=checkpoint['receipt'];receipt=dict(original)
    for path in codec['paths']:
        target=receipt;source=original
        for key in path[:-1]:
            child=source[key]
            if target[key] is child:target[key]=dict(child) if isinstance(child,dict) else list(child)
            target=target[key];source=child
        rows=[]
        for tag,value in target[path[-1]]:
            if isinstance(tag,bool) or not isinstance(tag,int):
                raise ValueError('invalid checkpoint evidence reference')
            if tag==0:rows.append(value)
            elif tag==1 and isinstance(value,int) and not isinstance(value,bool) and 0<=value<len(codec['pool']):
                rows.append(deepcopy(codec['pool'][value]))
            else:raise ValueError('invalid checkpoint evidence reference')
        target[path[-1]]=rows
    return receipt
