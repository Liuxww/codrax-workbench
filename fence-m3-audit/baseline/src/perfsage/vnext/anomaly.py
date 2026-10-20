"""Shared input or saved-result helpers; native units own analysis decisions."""

import re

ANOMALY_VERSION='robust-anomaly/3'


_VOLATILE_NUMBER=re.compile(r'(?<![A-Za-z])\d+(?![A-Za-z])|(?<=[_#])\d+')


def normalize_name(value):
    return _VOLATILE_NUMBER.sub('{n}',str(value or '')).strip().lower()
