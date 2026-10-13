"""Atomic JSON publication without a second full-size serialized allocation."""
import json
import os
from itertools import islice
from pathlib import Path


def write_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    encoder=json.JSONEncoder(ensure_ascii=False,indent=2)
    try:
        with temporary.open('w',encoding='utf-8',buffering=65536) as stream:
            encoded=encoder.iterencode(value)
            while True:
                chunks=tuple(islice(encoded,1024))
                if not chunks:break
                stream.write(''.join(chunks))
        os.replace(str(temporary),str(path))
    finally:
        if temporary.exists():temporary.unlink()


def write_text_chunks(path, factory):
    """Atomic replayable text publication (including non-hardlink storage)."""
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    try:
        with temporary.open('w',encoding='utf-8',buffering=65536) as stream:
            for chunk in factory(): stream.write(chunk)
        os.replace(str(temporary),str(path))
    finally:
        if temporary.exists(): temporary.unlink()
