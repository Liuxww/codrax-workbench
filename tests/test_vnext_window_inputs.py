from email.message import Message
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from perfsage.vnext import window_inputs


def _workbook(path, trace='https://example.invalid/a.sys', start=100, end=200,
              include_application=True, include_scope=False):
    workbook = ('<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="区间" sheetId="1" r:id="rId1"/></sheets></workbook>')
    relationships = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                     '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
    sheet = ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
             'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
             '<sheetData><row r="1">'
             '<c r="A1" t="inlineStr"><is><t>Trace路径</t></is></c>'
             '<c r="B1" t="inlineStr"><is><t>开始时间</t></is></c>'
             '<c r="C1" t="inlineStr"><is><t>结束时间</t></is></c>%s%s</row>'
             '<row r="2"><c r="A2" t="inlineStr"><is><t>下载</t></is></c>'
             '<c r="B2"><v>%s</v></c><c r="C2"><v>%s</v></c>%s%s</row></sheetData>'
             '<hyperlinks><hyperlink ref="A2" r:id="rId2"/></hyperlinks></worksheet>') % (
                 '<c r="D1" t="inlineStr"><is><t>应用名</t></is></c>' if include_application else '',
                 ('<c r="E1" t="inlineStr"><is><t>用例</t></is></c>'
                  '<c r="F1" t="inlineStr"><is><t>操作</t></is></c>'
                  '<c r="G1" t="inlineStr"><is><t>url</t></is></c>') if include_scope else '',
                 start, end,
                 '<c r="D2" t="inlineStr"><is><t>阅读器</t></is></c>' if include_application else '',
                 ('<c r="E2" t="inlineStr"><is><t>播放用例</t></is></c>'
                  '<c r="F2" t="inlineStr"><is><t>点击播放</t></is></c>'
                  '<c r="G2" t="inlineStr"><is><t>https://example.invalid/source.sys</t></is></c>')
                 if include_scope else '')
    link = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId2" Target="%s" TargetMode="External"/></Relationships>' % trace)
    with ZipFile(path, 'w') as archive:
        archive.writestr('xl/workbook.xml', workbook)
        archive.writestr('xl/_rels/workbook.xml.rels', relationships)
        archive.writestr('xl/worksheets/sheet1.xml', sheet)
        archive.writestr('xl/worksheets/_rels/sheet1.xml.rels', link)


def test_xlsx_reads_hyperlink_target_and_trace_local_milliseconds(tmp_path):
    path = tmp_path / 'windows.xlsx'
    _workbook(path)
    rows = window_inputs.read_windows(path)
    assert rows == [dict(row=2, trace='https://example.invalid/a.sys',
                         application_name='阅读器', test_case_name='', operation_name='',
                         trace_url='https://example.invalid/a.sys',start_ms=100, end_ms=200)]


def test_three_column_workbook_uses_command_application_name(tmp_path):
    path = tmp_path / 'windows.xlsx'
    _workbook(path, include_application=False)
    rows = window_inputs.read_windows(path, default_application='浏览器')
    assert rows[0]['application_name'] == '浏览器'


def test_xlsx_reads_case_operation_and_report_url_separately(tmp_path):
    path=tmp_path/'scoped.xlsx'
    _workbook(path,include_scope=True)
    row,=window_inputs.read_windows(path)
    assert (row['test_case_name'],row['operation_name'])==('播放用例','点击播放')
    assert row['trace']=='https://example.invalid/a.sys'
    assert row['trace_url']=='https://example.invalid/source.sys'


def test_excel_millisecond_fraction_is_preserved(tmp_path):
    path = tmp_path / 'windows.xlsx'
    _workbook(path, start=100.125, end=100.875)
    row, = window_inputs.read_windows(path)
    assert (row['start_ms'], row['end_ms']) == (100.125, 100.875)


def test_downloads_one_copy_per_url_and_reuses_cache(tmp_path, monkeypatch):
    payload = b'example binary trace'
    calls = []

    class Response:
        def __init__(self):
            self.stream = BytesIO(payload)
            self.headers = Message()
            self.headers.add_header('Content-Disposition', 'attachment; filename="sample.sys"')

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.stream.close()

        def read(self, size):
            return self.stream.read(size)

    def open_url(request, timeout):
        calls.append(request.full_url)
        return Response()

    monkeypatch.setattr(window_inputs, 'urlopen', open_url)
    rows = [dict(row=index, trace='https://example.invalid/download?token=secret',
                 application_name='阅读器', start_ms=100, end_ms=200)
            for index in (2, 3)]
    first = window_inputs.acquire_traces(rows, tmp_path / 'cache', workers=4)
    second = window_inputs.acquire_traces(rows, tmp_path / 'cache', workers=4)
    assert len(calls) == 1
    assert all(row['local_trace'] == first[0]['local_trace'] for row in first + second)
    assert all(row['download_cache_hit'] for row in second)
    assert Path(first[0]['local_trace']).read_bytes() == payload
    assert 'token=secret' not in (tmp_path / 'cache' / 'download-index.json').read_text()
    assert 'trace' not in first[0]


def test_rejects_nonpositive_interval(tmp_path):
    path = tmp_path / 'windows.xlsx'
    _workbook(path, end=100)
    with pytest.raises(ValueError, match='end_ms'):
        window_inputs.read_windows(path)


def test_local_acquisition_obeys_byte_budget_and_cancellation(tmp_path):
    from concurrent.futures import CancelledError
    trace=tmp_path/'one.ftrace';trace.write_bytes(b'1234')
    rows=[dict(trace=str(trace),row=1)]
    with pytest.raises(ValueError,match='local Trace exceeds'):
        window_inputs.acquire_traces(rows,tmp_path/'cache',max_bytes=3)
    with pytest.raises(ValueError,match='max_total_bytes'):
        window_inputs.acquire_traces(rows,tmp_path/'cache',max_total_bytes=3)
    with pytest.raises(CancelledError):
        window_inputs.acquire_traces(rows,tmp_path/'cache',cancelled=lambda:True)
