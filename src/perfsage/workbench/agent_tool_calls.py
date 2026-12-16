"""Bounded display metadata; never persist tool arguments or returned data."""
import math

from .contracts import WorkbenchError
from .agent_limits import WINDOW_TOOL_LIMIT


STATUSES = ('running', 'succeeded', 'failed', 'interrupted')


def validate_tool_calls(value, *, limit=WINDOW_TOOL_LIMIT):
    if not isinstance(value, list) or len(value) > limit:
        raise WorkbenchError('invalid_agent_tool_calls')
    seen = set()
    for row in value:
        if (not isinstance(row, dict) or set(row) != {'id', 'kind', 'server', 'tool', 'status', 'elapsed_seconds'}
                or type(row['id']) is not int or not 1 <= row['id'] <= limit or row['id'] in seen
                or row['kind'] not in ('builtin', 'mcp') or row['status'] not in STATUSES
                or any(not isinstance(row[key], str) or len(row[key]) > limit
                       or any(ord(c) < 32 for c in row[key])
                       for key, limit in (('server', 40), ('tool', 128)))
                or not row['tool'] or (row['kind'] == 'mcp' and not row['server'])
                or type(row['elapsed_seconds']) not in (int, float)
                or not math.isfinite(row['elapsed_seconds']) or not 0 <= row['elapsed_seconds'] <= 3600):
            raise WorkbenchError('invalid_agent_tool_calls')
        seen.add(row['id'])
    return value
