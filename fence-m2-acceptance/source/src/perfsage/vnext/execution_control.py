"""Native cancellation boundary, without importing the application controller."""
from perfsage import native_unit

def check_cancelled(cancelled):
    if cancelled():raise native_unit.NativeUnitCancelled("native execution cancelled")
