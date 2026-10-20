"""Bounded native JSON encoding with the existing canonical byte contract."""
import json


def fragments(value):
    encoder=json.JSONEncoder(ensure_ascii=False,sort_keys=True,allow_nan=False)
    active=set()
    def bounded(item):
        # Limit probing and native encoding to a small object population.
        # A large individual scalar is unavoidable and remains unchanged.
        pending=[item];remaining=512;characters=256*1024
        while pending:
            current=pending.pop();remaining-=1
            if remaining<0:return False
            if isinstance(current,str):characters-=6*len(current)+2
            elif isinstance(current,int):characters-=current.bit_length()//3+4
            elif isinstance(current,float):characters-=32
            if isinstance(current,dict):
                if len(current)>remaining:return False
                characters-=sum(6*len(key)+2 for key in current if isinstance(key,str))
                pending.extend(current.values())
            elif isinstance(current,(list,tuple)):
                if len(current)>remaining:return False
                pending.extend(current)
            if characters<0:return False
        return True
    def visit(item):
        if bounded(item):
            # _one_shot selects CPython's C encoder; no Python token loop.
            yield from encoder.iterencode(item,_one_shot=True)
            return
        if not isinstance(item,(dict,list,tuple)):
            yield from encoder.iterencode(item)
            return
        identity=id(item)
        if identity in active:raise ValueError('Circular reference detected')
        active.add(identity)
        try:
            if isinstance(item,dict):
                # Non-string keys keep the standard encoder's validation and
                # coercion semantics, including mixed-key sorting failures.
                if any(not isinstance(key,str) for key in item):
                    yield from encoder.iterencode(item)
                    return
                yield '{'
                for position,key in enumerate(sorted(item)):
                    if position:yield ', '
                    yield encoder.encode(key)
                    yield ': '
                    yield from visit(item[key])
                yield '}'
            else:
                yield '['
                for position,child in enumerate(item):
                    if position:yield ', '
                    yield from visit(child)
                yield ']'
        finally:active.remove(identity)
    return visit(value)
