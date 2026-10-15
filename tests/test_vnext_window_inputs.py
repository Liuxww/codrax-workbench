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


def _link_workbook(path, address, mode, column='G', cached='click to download'):
    from xml.etree import ElementTree as ET
    _workbook(path, include_scope=True)
    with ZipFile(path) as archive:
        files={name:archive.read(name) for name in archive.namelist()}
    main=window_inputs._MAIN
    sheet=ET.fromstring(files['xl/worksheets/sheet1.xml'])
    cell=sheet.find('.//'+main+'c[@r="'+column+'2"]')
    cell.clear();cell.set('r',column+'2')
    if mode in ('formula','semicolon','expression'):
        cell.set('t','str')
        formula=(address if mode=='expression' else
                 'HYPERLINK("'+address.replace('"','""')+'"'+(';' if mode=='semicolon' else ',')+'"Download")')
        ET.SubElement(cell,main+'f').text=formula
        if cached is not None:ET.SubElement(cell,main+'v').text=cached
    else:
        cell.set('t','inlineStr')
        ET.SubElement(ET.SubElement(cell,main+'is'),main+'t').text=(cached if mode=='metadata' else address)
    if column=='A':
        for link in list(sheet.find(main+'hyperlinks')):sheet.find(main+'hyperlinks').remove(link)
    if mode=='metadata':
        ET.SubElement(sheet.find(main+'hyperlinks'),main+'hyperlink',
                      {'ref':column+'2',window_inputs._REL+'id':'rIdReport'})
        rel_path='xl/worksheets/_rels/sheet1.xml.rels'
        rels=ET.fromstring(files[rel_path])
        ET.SubElement(rels,'{http://schemas.openxmlformats.org/package/2006/relationships}Relationship',
                      Id='rIdReport',Target=address,TargetMode='External')
        files[rel_path]=ET.tostring(rels)
    files['xl/worksheets/sheet1.xml']=ET.tostring(sheet)
    with ZipFile(path,'w') as archive:
        for name,data in files.items():archive.writestr(name,data)


@pytest.mark.parametrize('mode',['plain','metadata','formula','semicolon'])
@pytest.mark.parametrize('column',['A','G'])
def test_excel_links_become_plain_addresses_without_changing_query(tmp_path,mode,column):
    path=tmp_path/'links.xlsx'
    url='http://example.invalid/capture.sys?token=a%2Fb+z&download=1#section'
    _link_workbook(path,url,mode,column)
    original=path.read_bytes()
    row,=window_inputs.read_windows(path)
    assert row['trace' if column=='A' else 'trace_url']==url
    assert path.read_bytes()==original


def test_hyperlink_formula_without_cached_value_and_escaped_quotes(tmp_path):
    path=tmp_path/'links.xlsx'
    url='http://example.invalid/capture.sys?label="sample"&id=1'
    _link_workbook(path,url,'formula',cached=None)
    row,=window_inputs.read_windows(path)
    assert row['trace_url']==url


@pytest.mark.parametrize('formula',['HYPERLINK(A3,"Download")',
                                  'HYPERLINK("http://example.invalid/"&A3,"Download")'])
def test_dynamic_hyperlink_reports_row_instead_of_using_display_label(tmp_path,formula):
    path=tmp_path/'links.xlsx'
    _link_workbook(path,formula,'expression')
    with pytest.raises(ValueError,match='Excel row 2: url hyperlink requires a literal address'):
        window_inputs.read_windows(path)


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


@pytest.mark.parametrize('same_content',[False,True])
def test_configured_32_downloads_really_overlap_and_duplicate_urls_stay_single(tmp_path,monkeypatch,same_content):
    from threading import Barrier,Lock
    rendezvous=Barrier(32);guard=Lock();calls=[]
    class Response:
        def __init__(self,payload):self.stream=BytesIO(payload);self.headers=Message()
        def __enter__(self):return self
        def __exit__(self,*args):self.stream.close()
        def read(self,size):return self.stream.read(size)
    def download(request,timeout):
        with guard:calls.append(request.full_url)
        # All 32 must enter before any can finish: a hidden 16-worker clamp
        # would fail this test, rather than merely pass an executor argument.
        rendezvous.wait(timeout=15)
        return Response(b'shared trace' if same_content else request.full_url.encode('ascii'))
    monkeypatch.setattr(window_inputs,'urlopen',download)
    rows=[dict(row=i,trace='https://example.invalid/%s.ftrace'%i) for i in range(32)]
    result=window_inputs.acquire_traces(rows+[rows[0]],tmp_path/'cache',workers=32)
    assert len(calls)==len(set(calls))==32
    assert len(result)==33 and result[0]['local_trace']==result[-1]['local_trace']
    assert len({row['local_trace'] for row in result})==(1 if same_content else 32)
    assert not list((tmp_path/'cache').glob('*.part'))


@pytest.mark.parametrize('workers',[0,-1])
def test_download_worker_count_must_remain_positive(tmp_path,workers):
    with pytest.raises(ValueError,match='workers must be positive'):
        window_inputs.acquire_traces([dict(trace='https://example.invalid/trace.sys')],
                                     tmp_path/'cache',workers=workers)
