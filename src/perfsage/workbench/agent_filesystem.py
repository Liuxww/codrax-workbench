"""Application path checks; stdio MCPs use service-account host permissions."""
from pathlib import Path
import logging
import sys

from .contracts import WorkbenchError


def source_roots():
    package=Path(__file__).resolve().parents[1]
    checkout=package.parents[1]
    roots=[checkout if (checkout/'src/perfsage').is_dir() else package]
    roots.extend(parent.parent for parent in checkout.parents if parent.name=='runtime')
    roots.append(Path(sys.prefix)/'share/perfsage')
    roots=[path.resolve() for path in roots if path.exists()]
    return sorted({path for path in roots if not any(path!=other and path.is_relative_to(other) for other in roots)},key=str)



def deny_source_path(value,*,operation='source_access'):
    path=Path(value).resolve()
    if any(path.is_relative_to(root) or root.is_relative_to(path) for root in source_roots()):
        # Trace storage is the only project-owned data path, never source code.
        if any(path.is_relative_to(root/'runtime/data') for root in source_roots()):return
        logging.getLogger(__name__).warning('agent_source_access_denied operation=%s path=%s',operation,path)
        raise WorkbenchError('agent_source_forbidden',403,message='聊天不能访问平台源码或内部文档。')
