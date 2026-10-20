"""Display-only units for saved duration text; never changes saved facts."""
from decimal import Decimal
import re

_DURATION = re.compile(r'(?<![\w.])(-?\d+(?:\.\d+)?)\s+(ns|us|µs|μs|ms|s)\b')
_FACTORS = {'ns': Decimal('0.000001'), 'us': Decimal('0.001'),
            'µs': Decimal('0.001'), 'μs': Decimal('0.001'), 'ms': Decimal(1), 's': Decimal(1000)}


def duration_text_ms(text):
    """Convert only explicit, whitespace-delimited duration tokens, not IDs."""
    def replace(match):
        value = format(Decimal(match.group(1)) * _FACTORS[match.group(2)], 'f')
        if '.' in value:
            value = value.rstrip('0').rstrip('.')
        return value + ' ms'
    return _DURATION.sub(replace, text or '')
