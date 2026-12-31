"""Resolve saved IO names for report display without changing analysis facts."""
import re

from .io_converter import _inode_key


_RAW_FILE=re.compile(r'dev (\S+) ino (\S+)')
_DISPLAY_IDENTITY=re.compile(r'(?<![\w/])dev ([0-9]+:[0-9]+) ino (0[xX][0-9a-fA-F]+|[0-9]+)(?![\w/])')
_IO_FIELDS=('io_detail','io_objects','other_files','io_files')
_DISPLAY_TEXT=('evidence','evidence_details','evidence_summary','unresolved_details')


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
    source=finding.get('source_id')
    return project_io_display(value,lambda owner,dev,ino:names.get((dev,ino)) if owner==source else None,
                              source_id=source)


def project_io_display(value,resolve,*,source_id=None,deferred=False,collect=False,marks=False):
    """Use the same display traversal to request identities and resolve paths."""
    def name_for(dev,ino,source):
        if dev is None or ino is None or (deferred and str(dev)=='0:0'):return None
        return resolve(source,str(dev),_inode_key(ino))

    def display_text(value,source):
        if isinstance(value,list):
            rows=[display_text(row,source) for row in value]
            return rows if rows!=value else value
        if not isinstance(value,str) or ' ino ' not in value:return value
        return _DISPLAY_IDENTITY.sub(lambda m:name_for(*m.groups(),source) or m[0],value)

    def blocking_chain(rows,source):
        from ..analysis.result_formatting import saved_io_objects
        updated=[];objects=[]
        for row in rows:
            if not isinstance(row,dict):
                updated.append(row);continue
            owner=row.get('source_id') or source
            result=row.get('result')
            root=result.get('primary_conclusion') if isinstance(result,dict) else None
            selected=root if isinstance(root,dict) else row.get('root_cause')
            if not isinstance(selected,dict) or selected.get('status')!='supported':
                updated.append(row);continue
            if isinstance(result,dict):owner=result.get('source_id') or owner
            projected=project(selected,'',owner)
            changes={}
            if projected is not selected:
                if selected is root:changes['result']=dict(result,primary_conclusion=projected)
                if row.get('root_cause')==selected:changes['root_cause']=projected
            updated.append(dict(row,**changes) if changes else row)
            if not collect:
                for obj in saved_io_objects(projected):
                    evidence={k:obj[k] for k in ('file','file_path','path','dev','ino','ino_text','count',
                        'impact_duration_ns','impact_ns','file_identity_kind','thread_id','thread_name') if k in obj}
                    owner_name=row.get('thread_name')
                    # A nested IO detail can belong to a different blocker.
                    if owner_name and not evidence.get('thread_name'):evidence['thread_name']=owner_name
                    if (evidence.get('thread_id') is None and row.get('thread_id') is not None
                            and evidence.get('thread_name')==owner_name):
                        evidence['thread_id']=row['thread_id']
                    if evidence not in objects:objects.append(evidence)
        return (updated if any(a is not b for a,b in zip(rows,updated)) else rows),objects

    def project(item,field,source):
        if isinstance(item,list):
            rows=[project(row,field,source) for row in item]
            return rows if any(a is not b for a,b in zip(rows,item)) else item
        if not isinstance(item,dict):return item
        if deferred or field in ('target_io_objects','baseline_io_objects'):
            source=item.get('source_id') or source
        changes={}
        chain_objects=[]
        # Raw measurements, requests and chart payloads are borrowed unchanged.
        for key,child in item.items():
            if key in ('result','kernel_wait_context','trace_evidence','preview'):continue
            if deferred and key=='blocking_chain':
                if not isinstance(child,list):continue
                updated,chain_objects=blocking_chain(child,source)
            elif deferred and ((isinstance(child,str) and (key in _DISPLAY_TEXT or (marks and key=='label')))
                               or (key=='unresolved_details' and isinstance(child,list))):
                updated=display_text(child,source)
            elif isinstance(child,(dict,list)):
                updated=project(child,key,source)
            else:
                continue
            if updated is not child:changes[key]=updated
        if chain_objects:
            existing=changes.get('io_objects',item.get('io_objects')) or []
            added=[obj for obj in chain_objects if obj not in existing]
            if added:changes['io_objects']=existing+added
        display_key='path' if deferred and field=='io_file' else 'file'
        raw=item.get(display_key)
        match=_RAW_FILE.fullmatch(raw) if isinstance(raw,str) else None
        if match or (field in _IO_FIELDS and not raw):
            # Only candidate IO entries need a recorded-path or inode lookup.
            has_path=any(isinstance(item.get(key),str) and item[key].strip()
                         for key in ('file_path','path') if key!=display_key)
            if not has_path:
                dev=item.get('dev');inode=item.get('ino_text')
                if inode is None or inode=='':inode=item.get('ino')
                if match:dev,inode=match.groups()
                name=name_for(dev,inode,source)
                if name is not None:changes[display_key]=name
        return dict(item,**changes) if changes else item

    return project(value,'',source_id)
