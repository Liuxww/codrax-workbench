"""Read externally identified Trace windows and cache their Trace downloads.

The workbook is an input catalog, not jank evidence: one row can cover part of
one frame or several frames.  URLs are keyed by a digest so signed credentials
never appear in the on-disk download index or ordinary progress messages.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import Request, url2pathname, urlopen
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from ..trace_clock import measurement_ns, microsecond_ns
import hashlib
import json
import logging
import os
import re


_MAIN = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
_REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
_HEADERS = {
    'trace': {'trace路径', 'trace文件', 'trace链接', 'trace地址', 'trace_path', 'trace_url'},
    'url': {'url', 'trace原始链接', '原始trace链接'},
    'start_ms': {'开始时间', '开始时间(ms)', '开始时间(毫秒)', 'start_ms', 'start_time_ms'},
    'end_ms': {'结束时间', '结束时间(ms)', '结束时间(毫秒)', 'end_ms', 'end_time_ms'},
    'application': {'应用名', 'application_name', 'app_name'},
    'test_case': {'用例', '用例名', '测试用例', 'test_case', 'test_case_name'},
    'operation': {'操作', '操作名', 'operation', 'operation_name'},
}
_SUFFIXES = ('.sys', '.ftrace', '.systrace', '.trace', '.htrace',
             '.pftrace', '.perfetto-trace', '.sys.gz', '.sys.zip')
LOG = logging.getLogger('perfsage.vnext.windows')


def _text(cell, shared):
    if cell.get('t') == 'inlineStr':
        return ''.join(node.text or '' for node in cell.iter(_MAIN + 't'))
    value = cell.find(_MAIN + 'v')
    if value is None:
        return ''
    if cell.get('t') == 's':
        return shared[int(value.text)]
    return value.text or ''


def _sheet_rows(archive):
    """Yield first-sheet cells, including real hyperlink targets."""
    workbook = ET.fromstring(archive.read('xl/workbook.xml'))
    first = workbook.find(_MAIN + 'sheets/' + _MAIN + 'sheet')
    if first is None:
        raise ValueError('Excel has no worksheet')
    rel_id = first.get(_REL + 'id')
    relations = ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
    target = next((node.get('Target') for node in relations
                   if node.get('Id') == rel_id), None)
    if not target:
        raise ValueError('Excel first worksheet is missing')
    target = target.lstrip('/')
    sheet_path = (target if target.startswith('xl/') else 'xl/' + target).replace('\\', '/')
    sheet = ET.fromstring(archive.read(sheet_path))
    shared = []
    if 'xl/sharedStrings.xml' in archive.namelist():
        strings = ET.fromstring(archive.read('xl/sharedStrings.xml'))
        shared = [''.join(node.text or '' for node in item.iter(_MAIN + 't'))
                  for item in strings.findall(_MAIN + 'si')]
    sheet_rel_path = str(Path(sheet_path).parent).replace('\\', '/') + '/_rels/' + Path(sheet_path).name + '.rels'
    links = {}
    if sheet_rel_path in archive.namelist():
        rels = ET.fromstring(archive.read(sheet_rel_path))
        by_id = {node.get('Id'): node.get('Target') for node in rels}
        for node in sheet.findall('.//' + _MAIN + 'hyperlink'):
            address = by_id.get(node.get(_REL + 'id')) or node.get('location')
            if address:
                links[node.get('ref')] = address
    for row in sheet.findall('.//' + _MAIN + 'sheetData/' + _MAIN + 'row'):
        cells = {}
        for cell in row.findall(_MAIN + 'c'):
            address = cell.get('r', '')
            column = re.match(r'[A-Z]+', address, flags=re.I)
            if not column:
                continue
            cells[column.group().upper()] = dict(value=_text(cell, shared),
                                                  link=links.get(address),
                                                  formula=cell.findtext(_MAIN + 'f'))
        if cells:
            yield int(row.get('r', '0')), cells


def _number(value, row, name):
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError('Excel row %d: %s must be a Trace-local millisecond number' %
                         (row, name)) from exc
    if not number >= 0 or not number < float('inf'):
        raise ValueError('Excel row %d: %s must be finite and nonnegative' % (row, name))
    return number


def _link_text(cell, row, field):
    """Decode Excel link metadata to an address without executing formulas."""
    if cell.get('link'):
        return str(cell['link']).strip()
    value = str(cell.get('value') or '').strip()
    formula = str(cell.get('formula') or value).strip()
    hyperlink = re.match(r'^=?\s*(?:_xlfn\.)?HYPERLINK\s*\(', formula, re.I)
    if hyperlink:
        literal = re.match(r'\s*"((?:""|[^"])*)"\s*(?:[,;]|\))',
                           formula[hyperlink.end():])
        if literal is None:
            raise ValueError('Excel row %d: %s hyperlink requires a literal address; '
                             'paste the address as plain text' % (row, field))
        return literal.group(1).replace('""', '"').strip()
    return value


def read_window_kind(workbook_path):
    """Read an optional, uniform analysis type without guessing from Trace names."""
    kinds=set()
    with ZipFile(workbook_path) as archive:
        rows=iter(_sheet_rows(archive));_,headers=next(rows,(None,{}))
        if not headers:raise ValueError('Excel has no header row')
        columns=[column for column,cell in headers.items() if str(cell['value']).strip().lower()
                 in ('分析类型','窗口类型','kind','analysis_kind')]
        if len(columns)>1:raise ValueError('Excel has duplicate analysis type columns')
        if not columns:return None
        for number,cells in rows:
            value=str(cells.get(columns[0],{}).get('value') or '').strip().lower()
            if not value:continue
            if value not in ('fence-gap','startup'):raise ValueError('Excel row %d: analysis type must be fence-gap or startup' % number)
            kinds.add(value)
    if len(kinds)>1:raise ValueError('窗口文件包含不同分析类型，请分别运行 fence-gap 和 startup 窗口')
    return next(iter(kinds),None)


def read_windows(workbook_path, default_application=None, trace_root=None,
                 resolve_relative_paths=True):
    """Read an .xlsx catalog; preserve row numbers for actionable failures."""
    workbook_path = Path(workbook_path).resolve()
    if workbook_path.suffix.lower() != '.xlsx':
        raise ValueError('interval input must be an .xlsx workbook')
    with ZipFile(workbook_path) as archive:
        rows = iter(_sheet_rows(archive))
        _, header_cells = next(rows, (None, None))
        if not header_cells:
            raise ValueError('Excel has no header row')
        columns = {}
        for column, cell in header_cells.items():
            name = str(cell['value']).strip().lower().replace(' ', '')
            for field, aliases in _HEADERS.items():
                if name in aliases:
                    if field in columns:
                        raise ValueError('Excel has duplicate %s columns' % field)
                    columns[field] = column
        missing = {'trace', 'start_ms', 'end_ms'} - set(columns)
        if missing:
            raise ValueError('Excel missing columns: ' + ', '.join(sorted(missing)))
        output = []
        for row_number, cells in rows:
            def cell(field):
                return cells.get(columns[field], {'value': '', 'link': None}) if field in columns else {
                    'value': '', 'link': None}
            if all(not str(cell(field)['value']).strip() and not cell(field)['link']
                   and not cell(field).get('formula')
                   for field in columns):
                continue
            trace = _link_text(cell('trace'), row_number, 'trace')
            if not trace:
                raise ValueError('Excel row %d: Trace path is required' % row_number)
            parsed_trace = urlsplit(trace)
            if parsed_trace.scheme == 'file':
                trace = url2pathname(('//' + parsed_trace.netloc if parsed_trace.netloc else '') +
                                     unquote(parsed_trace.path))
            elif resolve_relative_paths and not parsed_trace.scheme and not Path(trace).is_absolute():
                trace = str(((Path(trace_root) if trace_root is not None else workbook_path.parent) / trace).resolve())
            application = str(cell('application')['value'] or default_application or '').strip()
            report_url = _link_text(cell('url'), row_number, 'url')
            if not report_url and urlsplit(trace).scheme in ('http', 'https'):
                report_url = trace
            if not trace or not application:
                raise ValueError('Excel row %d: Trace path and application name are required; '
                                 'use an 应用名 column or --app-name' % row_number)
            start = _number(cell('start_ms')['value'], row_number, 'start_ms')
            end = _number(cell('end_ms')['value'], row_number, 'end_ms')
            start,end=measurement_ns(start)/1e6,measurement_ns(end)/1e6
            if end <= start:
                raise ValueError('Excel row %d: end_ms must exceed start_ms' % row_number)
            output.append(dict(row=row_number, trace=trace, application_name=application,
                               test_case_name=str(cell('test_case')['value'] or '').strip(),
                               operation_name=str(cell('operation')['value'] or '').strip(),
                               trace_url=report_url, start_ms=start, end_ms=end))
    if not output:
        raise ValueError('Excel has no analysis intervals')
    return output


def _extension(name):
    clean = unquote(str(name).split('?', 1)[0]).lower()
    return next((suffix for suffix in sorted(_SUFFIXES, key=len, reverse=True)
                 if clean.endswith(suffix)), '')


def validate_window_rows(rows, *, default_application=None, trace_root=None):
    """Common structured input contract; Excel is only one decoder (time: ms)."""
    from .contracts import finite
    if not isinstance(rows,list) or not rows:raise ValueError('windows: expected nonempty array')
    result=[];identities=set()
    for index,row in enumerate(rows,1):
        if not isinstance(row,dict):raise ValueError('window: expected object')
        identity=row.get('row',index)
        if isinstance(identity,bool) or not isinstance(identity,int) or identity<1 or identity in identities:
            raise ValueError('window row: expected unique positive integer')
        identities.add(identity)
        trace=row.get('trace');application=row.get('application_name') or default_application
        if not isinstance(trace,str) or not trace.strip() or not isinstance(application,str) or not application.strip():
            raise ValueError('window %d: trace and application_name are required'%identity)
        trace=trace.strip();parsed=urlsplit(trace)
        if parsed.scheme=='file':
            trace=url2pathname(('//'+parsed.netloc if parsed.netloc else '')+unquote(parsed.path))
        elif not parsed.scheme and trace_root is not None and not Path(trace).is_absolute():
            trace=str((Path(trace_root)/trace).resolve())
        start=finite(row.get('start_ms'),'start_ms');end=finite(row.get('end_ms'),'end_ms')
        exact_requested='time_basis' in row and row.get('start_ns') is not None and row.get('end_ns') is not None
        if not (0<=start and 0<=end and (exact_requested or start<end)):
            raise ValueError('window %d: require 0 <= start_ms < end_ms'%identity)
        if not exact_requested:
            start,end=measurement_ns(start)/1e6,measurement_ns(end)/1e6
            if start==end:raise ValueError('window %d: empty interval at microsecond precision'%identity)
        if row.get('unit','ms')!='ms':raise ValueError('window unit must be ms')
        if row.get('clock_domain','trace-local')!='trace-local':raise ValueError('window clock_domain must be trace-local')
        if 'time_basis' not in row and any(key in row for key in ('start_ns','end_ns')):
            raise ValueError('window exact nanoseconds require an explicit time_basis')
        if 'time_basis' in row:
            if row['time_basis'] not in ('trace-relative','trace-local','trace-auto'):
                raise ValueError('window time_basis must be trace-relative, trace-local or trace-auto')
            ns=[]
            for key in ('start_ns','end_ns'):
                value=row.get(key)
                if value is None:continue
                if isinstance(value,bool) or not isinstance(value,(str,int)) or not re.fullmatch(r'[0-9]+',str(value)) or len(str(value))>19 or int(value)>9223372036854775807:
                    raise ValueError('window %s must be an exact nonnegative int64 nanosecond coordinate'%key)
                ns.append(microsecond_ns(int(value)))
            if len(ns)==1:raise ValueError('window exact nanoseconds require both bounds')
            if ns and ns[1]<=ns[0]:raise ValueError('window exact nanoseconds must be half-open')
            if ns:
                start,end=ns[0]/1e6,ns[1]/1e6
                row=dict(row,start_ns=str(ns[0]),end_ns=str(ns[1]))
        url=row.get('trace_url') or (trace if urlsplit(trace).scheme in ('http','https') else '')
        if url and (not isinstance(url,str) or urlsplit(url).scheme not in ('http','https')):
            raise ValueError('trace_url must be an http(s) address')
        result.append(dict(row,row=identity,trace=trace,application_name=application.strip(),
            start_ms=start,end_ms=end,trace_url=url,test_case_name=str(row.get('test_case_name') or ''),
            operation_name=str(row.get('operation_name') or '')))
    return result


def acquire_traces(rows, cache_root, *, workers=4, timeout_seconds=120,
                   max_bytes=2 * 1024 * 1024 * 1024,cancelled=lambda:False,max_total_bytes=None,allow_partial=False):
    """Resolve local paths and bounded concurrent downloads, once per URL."""
    cache_root = Path(cache_root).resolve()
    cache_root.mkdir(parents=True, exist_ok=True)
    index_path = cache_root / 'download-index.json'
    index = json.loads(index_path.read_text(encoding='utf-8')) if index_path.is_file() else {}
    unique = list(dict.fromkeys(row['trace'] for row in rows))
    from threading import Lock
    budget_lock=Lock();total_bytes=0
    def account(size):
        nonlocal total_bytes
        with budget_lock:
            total_bytes+=size
            if max_total_bytes is not None and total_bytes>max_total_bytes:
                raise ValueError('Trace inputs exceed max_total_bytes')
    workers=int(workers)
    if workers < 1:
        raise ValueError('download workers must be positive')

    def obtain(location):
        from perfsage.startup_checkpoint import check_cancelled
        check_cancelled(cancelled)
        parsed = urlsplit(location)
        if parsed.scheme not in ('http', 'https'):
            if parsed.scheme and not (len(parsed.scheme) == 1 and location[1:2] == ':'):
                raise ValueError('Trace path must be a local file or http(s) URL')
            path = Path(location).expanduser().resolve()
            if not path.is_file():
                raise FileNotFoundError('Trace path not found: ' + str(path))
            if path.stat().st_size>max_bytes:raise ValueError('local Trace exceeds max_bytes')
            account(path.stat().st_size)
            return dict(path=str(path), downloaded=False, cache_hit=True,
                        size_bytes=path.stat().st_size)
        key = hashlib.sha256(location.encode('utf-8')).hexdigest()
        prior = index.get(key) or {}
        previous_path = cache_root / str(prior.get('filename', ''))
        if prior.get('filename') and previous_path.is_file():
            size=previous_path.stat().st_size
            if size>max_bytes:raise ValueError('cached Trace exceeds max_bytes')
            account(size)
            return dict(path=str(previous_path), downloaded=True, cache_hit=True,
                        size_bytes=size, sha256=prior.get('sha256'), key=key,
                        filename=prior['filename'])
        temporary = cache_root / (key + '.part')
        try:
            request = Request(location, headers={'User-Agent': 'codrax-workbench/interval-trace-fetch'})
            with urlopen(request, timeout=timeout_seconds) as response, temporary.open('wb') as stream:
                length = 0
                digest = hashlib.sha256()
                while True:
                    check_cancelled(cancelled)
                    block = response.read(1024 * 1024)
                    if not block:
                        break
                    length += len(block)
                    if length > max_bytes:
                        raise ValueError('downloaded Trace exceeds max_bytes')
                    account(len(block))
                    stream.write(block)
                    digest.update(block)
                disposition = response.headers.get_filename() or ''
            if not length:
                raise ValueError('downloaded Trace is empty')
            suffix = _extension(disposition) or _extension(parsed.path)
            if not suffix:
                from perfsage.sys_trace import probe, SysTraceError
                try:
                    probe(temporary)
                    suffix = '.sys'
                except (OSError, SysTraceError):
                    raise ValueError('Trace URL has no supported file suffix or recognizable .sys payload')
            filename = digest.hexdigest() + suffix
            destination = cache_root / filename
            # Distinct URLs can publish the same content-addressed file.
            # Only publication is serialized; reads and hashing stay parallel.
            with budget_lock:
                if destination.is_file() and destination.stat().st_size == length:
                    temporary.unlink()
                else:
                    os.replace(str(temporary), str(destination))
            return dict(path=str(destination), downloaded=True, cache_hit=False,
                        size_bytes=length, sha256=digest.hexdigest(), key=key, filename=filename)
        except Exception:
            if temporary.exists():
                temporary.unlink()
            raise

    results = {}
    with ThreadPoolExecutor(max_workers=min(workers, len(unique))) as pool:
        futures = {pool.submit(obtain, trace): trace for trace in unique}
        for completed, future in enumerate(as_completed(futures), 1):
            trace = futures[future]
            from urllib.error import URLError
            from .delivery_control import DeliveryCutoffReached
            try:results[trace] = future.result()
            except (FileNotFoundError,URLError,TimeoutError,DeliveryCutoffReached) as error:
                if not allow_partial:raise
                key=hashlib.sha256(trace.encode('utf-8')).hexdigest()
                results[trace]=dict(path=str(cache_root/('unavailable-'+key+'.ftrace')),
                    downloaded=False,cache_hit=False,size_bytes=0,acquisition_error=str(error),
                    acquisition_error_code=error.reason if isinstance(error,DeliveryCutoffReached) else 'trace_unavailable')
            item = results[trace]
            LOG.warning('stage=trace_acquire progress=%d/%d cache_hit=%s size_bytes=%d',
                        completed, len(unique), item['cache_hit'], item['size_bytes'])
            if item.get('downloaded'):
                index[item['key']] = {field: item[field] for field in ('filename', 'size_bytes', 'sha256')}
                temporary = index_path.with_suffix('.json.tmp')
                temporary.write_text(json.dumps(index, indent=2), encoding='utf-8')
                os.replace(str(temporary), str(index_path))
    return [dict({key: value for key, value in row.items() if key not in ('trace','trace_sha256')},
                 trace_key=hashlib.sha256(row['trace'].encode('utf-8')).hexdigest()[:16],
                 local_trace=results[row['trace']]['path'],
                 **({'trace_sha256':results[row['trace']]['sha256']} if results[row['trace']].get('sha256') else {}),
                 **{key:results[row['trace']][key] for key in ('acquisition_error','acquisition_error_code')
                    if key in results[row['trace']]},
                 download_cache_hit=results[row['trace']]['cache_hit']) for row in rows]
