"""Resolve saved IO names for report display without changing analysis facts."""
import re

from .io_converter import _inode_key


_RAW_FILE=re.compile(r'dev (\S+) ino (\S+)')


def project_io_files(value, finding, *, names=None):
    """Copy only changed display branches, using this source's saved replies."""
    if names is None:
        names={};conflicts=set()
        contexts=[finding.get('kernel_wait_context') or {},
                  (finding.get('result') or {}).get('kernel_wait_context') or {}]
        for context in contexts:
            for row in context.get('io_requests') or []:
                conversion=row.get('conversion') or {}
                if conversion.get('status')!='mapped':continue
                mapped=conversion.get('mapped') or {}
                name=next((mapped[key] for key in ('path','display_name','file_identity','normalized_key')
                           if isinstance(mapped.get(key),str) and mapped[key].strip()),None)
                inode=row.get('ino_text') or row.get('ino')
                if name is None or row.get('dev') is None or inode is None:continue
                key=(str(row['dev']),_inode_key(inode))
                if key in names and names[key]!=name:conflicts.add(key)
                names[key]=name
        for key in conflicts:names.pop(key,None)
    if not names:return value

    def project(item,io_object=False):
        if isinstance(item,list):
            rows=[project(row,io_object) for row in item]
            return rows if any(a is not b for a,b in zip(rows,item)) else item
        if not isinstance(item,dict):return item
        changes={}
        # Raw measurements, requests and chart payloads are borrowed unchanged.
        for key,child in item.items():
            if key in ('result','kernel_wait_context','trace_evidence','preview'):continue
            updated=project(child,key in ('io_detail','io_objects','other_files','io_files'))
            if updated is not child:changes[key]=updated
        raw=item.get('file')
        match=_RAW_FILE.fullmatch(raw) if isinstance(raw,str) else None
        dev=item.get('dev');inode=item.get('ino_text') or item.get('ino')
        if match:dev,inode=match.groups()
        # A recorded path always wins over an auxiliary inode mapping.
        has_path=any(isinstance(item.get(key),str) and item[key].strip()
                     for key in ('file_path','path'))
        if not has_path and (match or (io_object and not raw)) and dev is not None and inode is not None:
            name=names.get((str(dev),_inode_key(inode)))
            if name is not None:changes['file']=name
        return dict(item,**changes) if changes else item

    return project(value)
