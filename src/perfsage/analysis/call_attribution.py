"""Call wrappers retained as facts but excluded from causal function leaves."""
import re

_BINDER_TRANSACTION=re.compile(r'^\s*(?:H:\s*)?binder[ _]+transaction(?:$|[\s_(])',re.I)


def is_binder_transaction(name):
    return bool(_BINDER_TRANSACTION.match(str(name or '')))


def is_attributable_call(row):
    from ..trace_markers import is_non_stack_marker
    return not is_non_stack_marker(row) and not is_binder_transaction(row.get('name'))
