"""Bounded exception structure for logs, without provider text or credentials."""
import traceback
from pathlib import Path


def exception_summary(error):
    rows=[];seen=set()
    def visit(exc,relation='root',depth=0):
        if depth>6 or id(exc) in seen or len(rows)>=16:return
        seen.add(id(exc))
        rows.append(dict(relation=relation,type=type(exc).__name__,module=type(exc).__module__,
            frames=['%s:%s:%s'%(Path(frame.filename).name,frame.name,frame.lineno)
                    for frame in traceback.extract_tb(exc.__traceback__)[-6:]]))
        for child in getattr(exc,'exceptions',()):visit(child,'group',depth+1)
        if exc.__cause__ is not None:visit(exc.__cause__,'cause',depth+1)
        elif exc.__context__ is not None:visit(exc.__context__,'context',depth+1)
    visit(error)
    return rows
