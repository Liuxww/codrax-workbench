"""Preparation-time input roles and scoped auxiliary inventories."""
from pathlib import Path, PurePosixPath
import re

from ..vnext.input_formats import TRACE_EXTENSIONS


def _raw_operation_file(path):
    return path.parent.name.lower()=='casesteptime' and operation_case_name(path) is not None


def operation_case_name(path):
    """Only the suffix is case-insensitive; preserve the exact business name."""
    name=PurePosixPath(str(path).replace('\\','/')).name
    suffix='_stepinfo.txt'
    return name[:-len(suffix)] if name.lower().endswith(suffix) and len(name)>len(suffix) else None


def auxiliary_kind(path):
    path=PurePosixPath(str(path).replace('\\','/'))
    if _raw_operation_file(path):
        return 'operations'
    parts=path.parts
    for part in reversed(parts):
        name=part.lower()
        if name=='stepinfo' or name.startswith(('stepinfo.','stepinfo_','stepinfo-')):
            return 'operations'
        if name=='inode' or name.startswith(('inode.','inode_','inode-')):
            return 'io_map'
    return None


def input_kind(path):
    return auxiliary_kind(path) or ('trace' if str(path).lower().endswith(TRACE_EXTENSIONS) else None)


def shared_directory_kind(path):
    """Raw shared inputs and optional phone metadata (never an inode map)."""
    path=PurePosixPath(str(path).replace('\\','/'))
    if path.name.lower()=='phone.info':return 'phone_info'
    if path.name.lower().endswith('.txt.ftrace'):
        return None
    if operation_case_name(path) is not None:
        return 'operations'
    # Other StepInfo-derived formats remain explicit/legacy inputs only.
    if auxiliary_kind(path)=='io_map':return 'io_map'
    return 'trace' if path.parent.name.lower()=='hitrace' and path.suffix.lower() in ('.sys','.ftrace') else None


def phone_versions(path):
    """Only retain SWVersion from the optional device metadata."""
    try:
        with path.open(encoding='utf-8-sig') as lines:
            return {match[1].strip() for line in lines
                    if (match:=re.match(r'\s*SWVersion\s*[:：]\s*(\S.*)',line))}
    except (OSError,UnicodeError):
        return set()


def auxiliary_directory(path):
    path=Path(path)
    if _raw_operation_file(path):
        return path.parent.parent
    for parent in path.parents:
        if auxiliary_kind(parent.name):return parent.parent
    return path.parent


def attach_inventory(entries):
    """Freeze exact auxiliary paths per side and execution; never scan here."""
    from ..vnext.case_identity import from_trace_path
    scopes={};named_operations={}
    def selection(entry):
        return entry['side'],entry.get('root_id'),entry.get('selection_root'),entry.get('context_key')
    for entry in entries:
        if entry['kind'] not in ('operations','io_map'):continue
        name=operation_case_name(entry['path']) if entry['kind']=='operations' else None
        if name and entry.get('selection_root'):
            named_operations.setdefault((selection(entry),name),[]).append(entry['path'])
            # Centralized named files require an exact case match. Retain the
            # historical local casesteptime layout for existing datasets.
            if Path(entry['path']).parent.name.lower()!='casesteptime':continue
        directory=str(auxiliary_directory(entry['path']))
        scopes.setdefault((entry['side'],directory),[]).append(entry)
    for entry in entries:
        if entry['kind']!='trace' or not entry.get('selection_root'):continue
        path=Path(entry['path'])
        capture=next((parent.parent for parent in path.parents if parent.name.lower()=='hitrace'),None)
        directory=capture or next((parent for parent in path.parents
                                  if (entry['side'],str(parent)) in scopes),Path(entry['selection_root']))
        rows=scopes.get((entry['side'],str(directory)),[])
        if not rows:
            rows=next((scopes[(entry['side'],str(parent))] for parent in directory.parents
                       if (entry['side'],str(parent)) in scopes),[])
        identity=from_trace_path(entry['path'])
        named=named_operations.get((selection(entry),identity['test_case_name']),[]) if identity else []
        local_operations=[row['path'] for row in rows if row['kind']=='operations' and
                          (not row.get('selection_root') or
                           (selection(row)==selection(entry) and
                            (not operation_case_name(row['path']) or auxiliary_directory(row['path'])==directory)))]
        entry['prepared_context']=dict(data_directory=str(directory),
            operation_files=list(dict.fromkeys(named or local_operations)),
            io_map_files=[row['path'] for row in rows if row['kind']=='io_map'])
        maps=entry['prepared_context']['io_map_files']
        if len(maps)==1:entry['prepared_context']['io_map_file']=maps[0]
    return entries
