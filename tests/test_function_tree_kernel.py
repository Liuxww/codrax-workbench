import random
import pytest


def reference_names(rows,position):
    by_id={r.get('id'):r for r in rows};path=[];seen=set();current=rows[position]
    while current is not None and current.get('id') not in seen:
        seen.add(current.get('id'));path.append(str(current.get('name') or ''))
        current=by_id.get(current.get('parent_id'))
    return list(reversed(path))




