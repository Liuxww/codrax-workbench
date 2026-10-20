"""Trace marker semantics shared by evidence views and causal analysis."""
import re

_COUNTER_NAME = re.compile(r'^\s*(?:H:\s*)?(?:print\s*:?\s*C\b|C\s*\|)')
_ASYNC_NAME = re.compile(r'^\s*(?:H:\s*)?(?:print\s*:?\s*[SF]\b|[SF]\s*\|)')


def is_counter_event(row):
    return (row.get('kind') == 'counter' or row.get('marker_type') == 'C' or
            row.get('ph') == 'C' or bool(_COUNTER_NAME.match(
                str(row.get('name') or row.get('function_name') or ''))))


def is_non_stack_marker(row):
    """C counters and S/F async lifetimes are not synchronous function work."""
    return (is_counter_event(row) or bool(row.get('async_marker')) or
            row.get('kind') == 'async' or row.get('marker_type') in ('S', 'F') or
            row.get('ph') in ('S', 'F') or bool(_ASYNC_NAME.match(
                str(row.get('name') or row.get('function_name') or ''))))
