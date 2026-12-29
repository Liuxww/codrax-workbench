"""Owned, read-only JSON rows for bounded presentation and serialization.

This is a presentation list, not a mutable analysis collection. Use Python's
iterencode (not the C one-shot list encoder) to serialize its disk iterator.
The temporary file is private, automatically closed, and never a Trace input.
"""
import json
import tempfile
from threading import Lock


def encode_rows(value,encoder,*,row_transform=None,encoded_rows=None):
    """Use the C encoder inside each bounded disk row, never on its list facade.

    Report mappings can contain disk rows; their ordinary lists contain only
    JSON values. Preserve the encoder's key order, separators and escaping.
    Indented/unsupported mappings retain the standard iterator contract.
    Optional presentation transforms receive the list, index and one disk row.
    """
    if encoder.indent is not None:
        yield from encoder.iterencode(value);return
    if isinstance(value,JsonRows):
        yield '['
        if value is encoded_rows:
            for index,text in enumerate(value.iter_encoded()):
                if index:yield encoder.item_separator
                yield text
        else:
            for index,row in enumerate(value):
                if index:yield encoder.item_separator
                yield encoder.encode(row_transform(value,index,row) if row_transform else row)
        yield ']'
    elif isinstance(value,dict) and all(isinstance(key,str) for key in value):
        yield '{'
        keys=sorted(value) if encoder.sort_keys else value
        for index,key in enumerate(keys):
            if index:yield encoder.item_separator
            yield encoder.encode(key);yield encoder.key_separator
            yield from encode_rows(value[key],encoder,row_transform=row_transform,encoded_rows=encoded_rows)
        yield '}'
    else:
        yield encoder.encode(value)


class JsonRows(list):
    def __init__(self,summary=None,directory=None,*,spool_bytes=0):
        self._spool_limit=spool_bytes
        self._file=(tempfile.SpooledTemporaryFile(max_size=spool_bytes,mode='w+b',buffering=65536,dir=directory)
                    if spool_bytes else tempfile.TemporaryFile(mode='w+b',buffering=65536,dir=directory))
        self._read_lock=Lock()
        self._spans=[]
        self._summary=summary;self._summaries=[]

    def append_row(self,row,*,encoder=None):
        text=encoder.encode(row) if encoder is not None else json.dumps(row,ensure_ascii=False,separators=(',',':'))
        payload=text.encode('utf8')
        start=sum(self._spans[-1]) if self._spans else 0
        # Roll over before a large row can be copied into the memory spool.
        if self._spool_limit and start+len(payload)>self._spool_limit:
            self._file.rollover()
            self._spool_limit=0
        # Sequential ingestion need not seek (and flush) the buffered file for
        # every small row. Reading between appends still restores the end.
        if self._file.tell()!=start:self._file.seek(start)
        self._file.write(payload)
        self._spans.append((start,len(payload)))
        if self._summary is not None:self._summaries.append(self._summary(row))

    def reset_rows(self):
        """Replace owned rows while decoding a later duplicate JSON field."""
        self._file.seek(0);self._file.truncate()
        self._spans.clear();self._summaries.clear()

    def iter_summaries(self):return iter(self._summaries) if self._summary is not None else iter(self)

    def __len__(self):return len(self._spans)

    def _read_bytes(self,start,length):
        # Concurrent summary readers share the same file position after spooling.
        with self._read_lock:
            if self._file.tell()!=start:self._file.seek(start)
            return self._file.read(length)

    def __getitem__(self,index):
        if isinstance(index,slice):return [self[i] for i in range(*index.indices(len(self)))]
        return json.loads(self._read_bytes(*self._spans[index]))

    def __iter__(self):
        for index in range(len(self)):yield self[index]

    def __eq__(self,other):
        if not isinstance(other,list):return NotImplemented
        return len(self)==len(other) and all(left==right for left,right in zip(self,other))

    def __ne__(self,other):
        equal=self.__eq__(other)
        return NotImplemented if equal is NotImplemented else not equal

    def iter_encoded(self):
        """Replay owned compact UTF-8 rows without decoding their JSON objects."""
        for start,length in self._spans:
            yield self._read_bytes(start,length).decode('utf8')

    def close(self):self._file.close()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()

    def _readonly(self,*args,**kwargs):raise TypeError('external presentation rows are read-only')
    append=extend=insert=pop=clear=remove=reverse=sort=__setitem__=__delitem__=__iadd__=__imul__=_readonly
