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


def _tokens(value,encoder,active,inline,encoded=None):
    if encoded and id(value) in encoded:
        yield encoded[id(value)]
        return
    if value is inline or bounded_record(value):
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
                yield from _tokens(child,encoder,active,inline,encoded)
            yield '}'
        else:
            yield '['
            for position,child in enumerate(value):
                if position:yield encoder.item_separator
                yield from _tokens(child,encoder,active,inline,encoded)
            yield ']'
    finally:active.remove(identity)


def utf8_chunks(value, encoder, *, inline=None,encoded=None):
    """Preserve encoder bytes/order without assembling a complete container.

    An explicitly supplied metadata object is encoded as one token, as is
    a single escaped JSON string. Both use the caller's JSONEncoder;
    transport chunks, including chunks of that string, are at most 64 KiB.
    """
    limit = 16384  # A Unicode code point needs at most four UTF-8 bytes.
    pending = []
    length = 0
    for token in _tokens(value,encoder,set(),inline,encoded):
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
def read_json_chunks(stream,cancelled=lambda:False,*,findings=None):
    """Decode JSON, optionally spilling root findings into caller-owned rows.

    The default path keeps the C parser's direct container construction. The
    population path visits the same stream once and retains at most one row;
    all other fields and the last duplicate-key value keep normal JSON semantics.
    """
    import ijson
    from decimal import Decimal
    from .native_unit import NativeUnitCancelled
    def check():
        if cancelled():raise NativeUnitCancelled('stream decoding cancelled')
    class Reader:
        def read(self,size=-1):
            check();return stream.read(size)
    def entries(value):
        return iter(value.items()) if isinstance(value,dict) else iter(enumerate(value))
    def numbers(document):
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
        return float(document) if isinstance(document,Decimal) else document
    externalized=False
    def external_events():
        nonlocal externalized
        events=ijson.parse(Reader(),use_float=False,buf_size=65536)
        pending=False;depth=0
        for item in events:
            prefix,event,value=item
            if pending:
                pending=False;externalized=event=='start_array'
                if externalized:
                    findings.reset_rows()
                    yield item
                    ending=None
                    def row_events():
                        nonlocal ending
                        row_depth=0
                        for row_event in events:
                            event=row_event[1]
                            if event=='end_array' and row_depth==0:
                                ending=row_event;return
                            if event in ('start_map','start_array'):row_depth+=1
                            elif event in ('end_map','end_array'):row_depth-=1
                            yield row_event
                    for row in ijson.items(row_events(),'findings.item'):
                        check();findings.append_row(numbers(row))
                    if ending is None:raise ValueError('incomplete findings array')
                    # Keep the parser's event tokens for its C object builder.
                    yield ending
                    continue
            # Prefixes alone cannot distinguish a root field from a nested
            # object with an empty key. Ownership follows container depth.
            if depth==1 and prefix=='' and event=='map_key' and value=='findings':pending=True
            if event in ('start_map','start_array'):depth+=1
            elif event in ('end_map','end_array'):depth-=1
            yield item
    missing=object();document=missing
    try:
        values=(ijson.items(Reader(),'',use_float=False,buf_size=65536) if findings is None
                else ijson.items(external_events(),''))
        for value in values:
            if document is not missing:raise ValueError('multiple JSON documents')
            document=value
    except ijson.JSONError as exc:raise ValueError('invalid JSON stream') from exc
    if document is missing:raise ValueError('empty JSON document')
    document=numbers(document)
    if externalized:document['findings']=findings
    check()
    return document
