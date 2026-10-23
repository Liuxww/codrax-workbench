"""Bounded UTF-8 transport for the caller's existing JSON encoding contract."""


def bounded_record(value):
    """Probe only a small block before choosing CPython's one-shot encoder."""
    pending=[value];seen=set();nodes=2048;characters=32768
    while pending:
        current=pending.pop();nodes-=1
        if nodes<0:return False
        if isinstance(current,str):characters-=len(current)
        elif isinstance(current,(dict,list,tuple)):
            # Disk-backed list facades must use their iterator, not C list storage.
            if type(current) not in (dict,list,tuple) or len(current)>nodes:return False
            identity=id(current)
            if identity in seen:return False
            seen.add(identity)
            if isinstance(current,dict):
                pending.extend(current.values())
                for key in current:
                    if isinstance(key,str):characters-=len(key)
            else:pending.extend(current)
        elif isinstance(current,int):characters-=max(1,current.bit_length()//3)
        if characters<0:return False
    return True


def _tokens(value,encoder,active):
    if bounded_record(value):
        yield encoder.encode(value)
        return
    # Keep the standard iterator for formatting, non-string keys and custom
    # containers; the hot path consists of plain compact JSON objects/arrays.
    if (encoder.indent is not None or type(value) not in (dict,list,tuple)
            or (isinstance(value,dict) and (encoder.sort_keys or any(not isinstance(key,str) for key in value)))):
        yield from encoder.iterencode(value)
        return
    identity=id(value)
    if identity in active:raise ValueError('Circular reference detected')
    active.add(identity)
    try:
        if isinstance(value,dict):
            yield '{'
            for position,(key,child) in enumerate(value.items()):
                if position:yield encoder.item_separator
                yield encoder.encode(key);yield encoder.key_separator
                yield from _tokens(child,encoder,active)
            yield '}'
        else:
            yield '['
            for position,child in enumerate(value):
                if position:yield encoder.item_separator
                yield from _tokens(child,encoder,active)
            yield ']'
    finally:active.remove(identity)


def utf8_chunks(value, encoder):
    """Preserve encoder bytes/order without assembling a complete container.

    A single escaped JSON string is still produced by JSONEncoder itself;
    transport chunks, including chunks of that string, are at most 64 KiB.
    """
    limit = 16384  # A Unicode code point needs at most four UTF-8 bytes.
    pending = []
    length = 0
    for token in _tokens(value,encoder,set()):
        offset = 0
        while offset < len(token):
            count = min(limit - length, len(token) - offset)
            pending.append(token[offset:offset + count])
            offset += count
            length += count
            if length == limit:
                yield ''.join(pending).encode('utf-8')
                pending.clear()
                length = 0
    if pending:
        yield ''.join(pending).encode('utf-8')
def read_json_chunks(stream,cancelled=lambda:False):
    """Build one JSON object without a whole-file UTF-8/text transport copy."""
    import ijson
    from decimal import Decimal
    from .native_unit import NativeUnitCancelled
    def check():
        if cancelled():raise NativeUnitCancelled('stream decoding cancelled')
    class Reader:
        def read(self,size=-1):
            check();return stream.read(size)
    # Let the parser construct containers directly. Python callbacks for every
    # JSON event were materially slower on complete native result documents.
    missing=object();document=missing
    try:
        for value in ijson.items(Reader(),'',use_float=False,buf_size=65536):
            if document is not missing:raise ValueError('multiple JSON documents')
            document=value
    except ijson.JSONError as exc:raise ValueError('invalid JSON stream') from exc
    if document is missing:raise ValueError('empty JSON document')
    def entries(value):
        return iter(value.items()) if isinstance(value,dict) else iter(enumerate(value))
    stack=[(document,entries(document))] if isinstance(document,(dict,list)) else []
    visits=0
    while stack:
        container,iterator=stack[-1]
        try:key,value=next(iterator)
        except StopIteration:
            stack.pop();continue
        visits+=1
        if visits%1024==0:check()
        if isinstance(value,Decimal):container[key]=float(value)
        elif isinstance(value,(dict,list)):stack.append((value,entries(value)))
    check()
    return float(document) if isinstance(document,Decimal) else document
