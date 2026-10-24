"""Preserve the operation cause when its diagnostic or cleanup step also fails."""
from contextlib import contextmanager
import logging


def secondary_failure(primary,phase,error,**identity):
    try:reason=str(error)
    except Exception:reason='exception message unavailable'
    detail=dict(phase=phase,error_type=type(error).__name__,reason=reason,**identity)
    try:primary.secondary_failures=tuple(getattr(primary,'secondary_failures',()))+(detail,)
    except Exception:pass
    try:
        logging.getLogger(__name__).error('secondary_failure phase=%s identity=%s primary=%s reason=%s',
            phase,identity,type(primary).__name__,error,exc_info=(type(error),error,error.__traceback__))
    except Exception:pass


@contextmanager
def preserve_failure(primary,phase,**identity):
    try:yield
    except Exception as error:
        if primary is None:raise
        secondary_failure(primary,phase,error,**identity)
