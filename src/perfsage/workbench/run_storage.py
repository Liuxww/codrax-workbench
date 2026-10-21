"""Read-only run-directory accounting; never decode Trace or checkpoint bodies."""
import json
import os
from pathlib import Path
import stat


def _link(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,'st_file_attributes',0)&0x400)


def _small_json(root,name):
    path=root/name
    try:
        info=path.lstat()
        if _link(info) or not stat.S_ISREG(info.st_mode) or info.st_size>16*1024*1024:
            return {},'not_read'
        with path.open('rb') as stream:raw=stream.read(16*1024*1024+1)
        if len(raw)>16*1024*1024:return {},'not_read'
        value=json.loads(raw)
        return (value,'read') if isinstance(value,dict) else ({},'invalid')
    except FileNotFoundError:return {},'missing'
    except (OSError,ValueError):return {},'unavailable'


def inspect_run(path):
    root=Path(path).resolve(strict=True)
    if not root.is_dir():raise ValueError('run directory required')
    rows=[];seen=set();total=0;unique=0
    with os.scandir(root) as entries:
        for entry in sorted(entries,key=lambda item:item.name):
            row=dict(name=entry.name,bytes=0,unique_file_bytes=0,files=0,directories=0,
                skipped_links=0,errors=0)
            pending=[Path(entry.path)]
            while pending:
                current=pending.pop()
                try:
                    info=current.lstat()
                    if _link(info):row['skipped_links']+=1;continue
                    if stat.S_ISDIR(info.st_mode):
                        row['directories']+=1
                        with os.scandir(current) as children:pending.extend(Path(child.path) for child in children)
                    elif stat.S_ISREG(info.st_mode):
                        row['files']+=1;row['bytes']+=info.st_size
                        key=(info.st_dev,info.st_ino) if info.st_ino else str(current)
                        if key not in seen:
                            seen.add(key);row['unique_file_bytes']+=info.st_size
                except OSError:row['errors']+=1
            rows.append(row);total+=row['bytes'];unique+=row['unique_file_bytes']
    retention,retention_state=_small_json(root,'result-retention.json')
    order,order_state=_small_json(root,'native-unit-order.json')
    refs=order.get('receipts',[])
    if not isinstance(refs,list):refs=[]
    refs=[ref for ref in refs if isinstance(ref,dict)]
    eligible=[ref for ref in refs if ref.get('continuation_observation_ids')]
    return dict(schema='perfsage-run-storage/1',bytes=total,unique_file_bytes=unique,
        categories=sorted(rows,key=lambda row:(-row['bytes'],row['name'])),
        retention=dict(metadata=retention_state,status=retention.get('status'),
            removed_bytes=retention.get('removed_bytes'),
            errors=len(retention['errors']) if isinstance(retention.get('errors'),list) else None),
        native_units=dict(metadata=order_state,units=len(refs),
            declared_checkpoint_bytes=sum(ref['bytes'] for ref in refs if type(ref.get('bytes')) is int and ref['bytes']>=0),
            continuable_units=len(eligible),
            facts_protected_by_continuation=bool(eligible)))
