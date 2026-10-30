"""Strict Excel intake. Nanosecond integers must survive Excel unchanged."""
from pathlib import Path
import re

HEADERS = ('trace_path', 'frame_id', 'start_ns', 'end_ns', 'thread_id')


def integer(value, label):
    if isinstance(value, bool):
        raise ValueError(label + ': expected integer text')
    if isinstance(value, int):
        if abs(value) >= 10**15:
            raise ValueError(label + ': long integer must be an Excel text cell')
        number = value
    elif isinstance(value, str) and re.fullmatch(r'[0-9]+', value.strip()):
        number = int(value.strip())
    else:
        raise ValueError(label + ': expected nonnegative integer text; formulas/decimals are not accepted')
    if not 0 <= number <= 2**63 - 1:
        raise ValueError(label + ': outside int64 range')
    return number


def read_janks(path, target_root=None):
    from openpyxl import load_workbook
    root = Path(target_root).resolve() if target_root is not None else Path(path).resolve().parent
    book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    output = []
    seen = set()
    try:
        if 'target_janks' not in book.sheetnames:
            raise ValueError('Excel requires target_janks sheet')
        rows = book['target_janks'].iter_rows(values_only=True)
        headers = next(rows, ())
        if len(set(headers)) != len(headers) or not set(HEADERS) <= set(headers):
            raise ValueError('target_janks requires unique columns: ' + ', '.join(HEADERS))
        for index, values in enumerate(rows, 2):
            if all(value is None for value in values):
                continue
            row = dict(zip(headers, values))
            locator = row['trace_path']
            if not isinstance(locator, str) or not locator.strip() or locator.startswith('='):
                raise ValueError('row %d: trace_path is required' % index)
            trace = Path(locator)
            absolute = trace.is_absolute()
            trace = (trace if trace.is_absolute() else root / trace).resolve()
            if (target_root is not None or not absolute) and not trace.is_relative_to(root):
                raise ValueError('row %d: Trace escapes target root' % index)
            if not trace.is_file():
                raise FileNotFoundError('row %d: Trace not found: %s' % (index, trace))
            result = dict(trace_path=str(trace), excel_row=index)
            for field in HEADERS[1:]:
                result[field] = integer(row[field], 'row %d %s' % (index, field))
            if result['end_ns'] <= result['start_ns']:
                raise ValueError('row %d: expected start_ns < end_ns' % index)
            key = (str(trace), result['frame_id'])
            if key in seen:
                raise ValueError('row %d: duplicate Trace + frame ID' % index)
            seen.add(key)
            output.append(result)
    finally:
        book.close()
    if not output:
        raise ValueError('target_janks contains no frames')
    return output
