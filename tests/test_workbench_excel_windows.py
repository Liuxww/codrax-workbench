"""Exercise the distributed template and registered-asset Excel path end to end."""
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

import pytest
from fastapi.testclient import TestClient
from perfsage.workbench.app import create_app
from perfsage.workbench.inputs import decode_windows, prepare_dataset
from perfsage.workbench import worker
from perfsage.workbench.contracts import WorkbenchError
from test_workbench_execution import service, create_job, explicit_configuration


TEMPLATE = Path(worker.__file__).parent / 'web' / 'codrax-windows-template.xlsx'
MAIN = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def filled_template(path, rows):
    # Modify a disposable copy's first sheet XML as a user would edit cells.
    # The actual delivered file is the artifact-tool-authored blank template.
    with ZipFile(TEMPLATE) as source, ZipFile(path, 'w') as output:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == 'xl/worksheets/sheet1.xml':
                sheet = ET.fromstring(data)
                body = sheet.find(MAIN + 'sheetData')
                for row in list(body)[1:]:
                    body.remove(row)
                for number, values in enumerate(rows, 2):
                    row = ET.SubElement(body, MAIN + 'row', r=str(number))
                    for column, value in zip('ABCDEFG', values):
                        cell = ET.SubElement(row, MAIN + 'c', r=column + str(number))
                        if isinstance(value, (float, int)):
                            ET.SubElement(cell, MAIN + 'v').text = str(value)
                        else:
                            cell.set('t', 'inlineStr')
                            ET.SubElement(ET.SubElement(cell, MAIN + 'is'), MAIN + 't').text = value
                data = ET.tostring(sheet)
            output.writestr(item, data)


def test_download_template_is_packaged_and_requires_login(tmp_path):
    app = create_app(tmp_path, hosts=('testserver',), origins=('http://testserver',))
    client = TestClient(app)
    url = '/api/workbench/v1/templates/windows.xlsx'
    assert client.get(url).status_code == 401
    actor = app.state.auth.create_user('reader', 'synthetic-password-1234')
    session = client.post('/api/workbench/v1/login', headers={'Origin': 'http://testserver'},
                          json={'username': 'reader', 'password': 'synthetic-password-1234'})
    assert session.status_code == 200
    response = client.get(url)
    assert response.status_code == 200
    assert response.content == TEMPLATE.read_bytes()
    assert 'attachment' in response.headers['content-disposition']
    assert response.headers['content-type'].startswith('application/vnd.openxmlformats')
    assert url in client.get('/').text
    project = app.state.auth.create_project(actor, 'Excel input', actor['id'])
    filled = tmp_path / 'filled.xlsx'
    filled_template(filled, [['one.ftrace', 'demo', 1.25, 20.5, '', 'play']])
    admitted = client.post('/api/workbench/v1/projects/' + project['id'] + '/uploads?name=filled.xlsx&kind=windows',
                           content=filled.read_bytes(), headers={'Origin': 'http://testserver', 'X-CSRF-Token': session.json()['csrf']})
    assert admitted.status_code == 202
    data=client.get('/api/workbench/v1/datasets').json()['items'][0]
    assert data['id']==admitted.json()['id'] and data['name']=='filled.xlsx'
    assert data['sides']==['target'] and data['asset_count']==1
    assert data['has_excel_windows'] is True
    manifest = prepare_dataset(app.state.store, admitted.json()['id'])
    assert manifest['complete'] and not manifest['errors']
    assert manifest['entries'][0]['kind'] == 'windows'
    assert decode_windows(manifest['entries'][0]['path'])[0]['trace'] == 'one.ftrace'


def test_template_examples_are_not_silently_imported():
    with pytest.raises(WorkbenchError) as error:
        decode_windows(TEMPLATE)
    assert error.value.code=='invalid_windows'
    assert 'no analysis intervals' in error.value.message


def test_template_url_column_preserves_source_link(tmp_path):
    from perfsage.vnext.window_inputs import read_windows, _sheet_rows
    with ZipFile(TEMPLATE) as archive:
        _, cells = next(_sheet_rows(archive))
    assert [cell['value'] for cell in cells.values()] == [
        'Trace文件', '应用名', '开始时间(ms)', '结束时间(ms)', '用例名', '操作名', 'url']
    path = tmp_path / 'linked.xlsx'
    filled_template(path, [['one.ftrace', 'demo', 1.25, 20.5, 'case', 'play',
                            'https://example.invalid/view/one']])
    row, = read_windows(path, resolve_relative_paths=False)
    assert row['trace'] == 'one.ftrace'
    assert row['trace_url'] == 'https://example.invalid/view/one'
    assert decode_windows(path)[0]['trace_url'] == row['trace_url']
    assert (row['start_ms'], row['end_ms']) == (1.25, 20.5)


def test_template_cells_have_no_custom_formatting():
    with ZipFile(TEMPLATE) as archive:
        for name in ('xl/worksheets/sheet1.xml','xl/worksheets/sheet2.xml'):
            sheet=ET.fromstring(archive.read(name))
            assert all(cell.get('s') in (None,'0') for cell in sheet.iter(MAIN+'c'))
            assert not sheet.findall(MAIN+'conditionalFormatting')


def test_excel_rejects_non_http_viewer_url(tmp_path):
    path=tmp_path/'unsafe.xlsx'
    filled_template(path,[['one.ftrace','demo',1,20,'','','javascript:alert(1)']])
    with pytest.raises(WorkbenchError,match='时间窗文件格式无效'):
        decode_windows(path)


@pytest.mark.parametrize('kind', ['fence-gap', 'startup'])
def test_excel_rows_bind_selected_traces_and_preserve_windows(tmp_path, monkeypatch, kind):
    from perfsage.workbench import trace_links
    monkeypatch.setattr(trace_links,'save_download_links',lambda *args:None)
    path = tmp_path / 'uploaded.xlsx'
    filled_template(path, [
        ['one.ftrace', 'demo', 1234567.25, 1234667.25, 'music', 'play','https://example.invalid/view/one'],
        ['one.ftrace', 'demo', 1234767, 1234867, 'music', 'pause'],
        ['capture/two.ftrace', 'demo', 2234567, 2234767, '', 'next'],
    ])
    entries = [dict(asset_id='first', name='one.ftrace', path=str(tmp_path/'hash-one.ftrace'), kind='trace', side='target'),
               dict(asset_id='second', name='capture/two.ftrace', path=str(tmp_path/'hash-two.ftrace'), kind='trace', side='target'),
               dict(asset_id='sheet', path=str(path), kind='windows')]
    monkeypatch.setattr(worker, 'execution_workspace', lambda *args: tmp_path)
    monkeypatch.setattr(worker, 'frozen_inputs', lambda *args: entries)
    monkeypatch.setattr('perfsage.workbench.prepared_metadata.for_analysis',lambda *args:None)
    monkeypatch.setattr(worker, 'save_projection', lambda *args, **kwargs: None)
    monkeypatch.setattr(worker, 'cancellation_requested', lambda *args: False)
    calls = []
    monkeypatch.setattr(worker.tasks, 'submit_window_task', lambda *args, **kwargs: calls.append((args, kwargs)))
    request = dict(configuration={}, kind=kind)
    job = dict(id='synthetic', attempt=1, engine_request_id='request', projection='{}')
    worker.submit_analysis(None, job, request)
    args, kwargs = calls[0]
    assert kwargs['kind'] == kind
    assert [row['trace'] for row in args[2]] == [entries[0]['path'], entries[0]['path'], entries[1]['path']]
    assert [row['row'] for row in args[2]] == [2, 3, 4]
    assert args[2][0]['start_ms'] == 1234567.25
    assert args[2][0]['operation_name'] == 'play'
    assert args[2][0]['trace_url'] == 'https://example.invalid/view/one'
    # No matching observation, or multiple same-name observations: never guess.
    entries.pop(1)
    with pytest.raises(ValueError, match='ambiguous_or_unregistered'):
        worker.submit_analysis(None, job, request)
    entries.insert(0, dict(entries[0], asset_id='duplicate', path='other.ftrace'))
    with pytest.raises(ValueError, match='ambiguous_or_unregistered'):
        worker.submit_analysis(None, job, request)
    assert len(calls) == 1


@pytest.mark.parametrize('kind',['fence-gap','startup'])
@pytest.mark.parametrize('platform,expected',[('guest',['music','music_DH']),('harmony',['music'])])
def test_excel_platform_filter_precedes_trace_acquisition(tmp_path,monkeypatch,platform,expected,kind):
    from perfsage.workbench import trace_links
    from perfsage.vnext import window_inputs
    path=tmp_path/'cases.xlsx'
    filled_template(path,[
        ['https://example.invalid/music.ftrace','demo',1,20,'music','play'],
        ['https://example.invalid/music_DH.ftrace','demo',1,20,'music_DH','play']])
    entries=[dict(asset_id='sheet',path=str(path),kind='windows',side='target')]
    monkeypatch.setattr(worker,'execution_workspace',lambda *args:tmp_path)
    monkeypatch.setattr(worker,'frozen_inputs',lambda *args:entries)
    monkeypatch.setattr('perfsage.workbench.prepared_metadata.for_analysis',lambda *args:None)
    monkeypatch.setattr(trace_links,'save_download_links',lambda *args:None)
    monkeypatch.setattr(trace_links,'save_window_download_links',lambda *args:None)
    monkeypatch.setattr(worker,'save_projection',lambda *args,**kwargs:None)
    monkeypatch.setattr(worker,'cancellation_requested',lambda *args:False)
    class Database:
        def __enter__(self):return self
        def __exit__(self,*args):pass
    class Store:
        def db(self):return Database()
    acquired=[];submitted=[]
    def acquire(rows,*args,**kwargs):
        acquired.extend(rows)
        return [dict(row,local_trace=str(tmp_path/'local.ftrace')) for row in rows]
    monkeypatch.setattr(window_inputs,'acquire_traces',acquire)
    monkeypatch.setattr(worker.tasks,'submit_window_task',lambda *args,**kwargs:submitted.extend(args[2]))
    job=dict(id='synthetic',attempt=1,engine_request_id='request',projection='{}')
    request=dict(configuration={},kind=kind,frame_platform=platform,dataset_ids=[])
    # The acquisition path reads limits from datasets; supply one only there.
    class Query:
        def fetchone(self):return ['{}']
    Database.execute=lambda *args:Query()
    request['dataset_ids']=['dataset']
    worker.submit_analysis(Store(),job,request)
    assert [row['test_case_name'] for row in acquired]==expected
    assert [row['test_case_name'] for row in submitted]==expected


@pytest.mark.parametrize('kind', ['fence-gap', 'startup'])
@pytest.mark.parametrize('platform,case', [('harmony', 'music_DH')])
def test_all_excel_windows_filtered_is_failed_with_actionable_error(service, tmp_path, monkeypatch, kind, platform, case):
    from perfsage.workbench.inputs import UploadSink
    from perfsage.vnext import window_inputs
    path = tmp_path / 'excluded.xlsx'
    filled_template(path, [['https://example.invalid/capture.ftrace', 'demo', 1, 20, case, 'play']])
    upload = UploadSink(service, 'p', 'u', 'excluded.xlsx', kind='windows')
    upload.write(path.read_bytes())
    accepted = upload.finish()
    prepare_dataset(service, accepted['id'])
    request = dict(dataset_ids=[accepted['id']], configuration=explicit_configuration(),
                   kind=kind, frame_platform=platform)
    job = create_job(service, 'excluded-windows', request)
    monkeypatch.setattr(window_inputs, 'acquire_traces', lambda *a, **k: pytest.fail('excluded Trace acquired'))
    monkeypatch.setattr(worker.tasks, 'submit_window_task', lambda *a, **k: pytest.fail('empty task submitted'))
    worker.execute_job(service, job['id'], 1)
    with service.db() as db:
        finished = db.execute('SELECT status,error_code,engine_run_id FROM jobs WHERE id=?', (job['id'],)).fetchone()
        artifacts = db.execute('SELECT COUNT(*) FROM artifacts WHERE job_id=?', (job['id'],)).fetchone()[0]
    assert tuple(finished) == ('failed', 'window_selection_empty', None)
    assert artifacts == 0
    assert 'window_selection_empty:' in (Path(worker.__file__).parent / 'web' / 'app.js').read_text(encoding='utf-8')


@pytest.mark.parametrize('values', [
    ['', 'demo', 1, 20, '', ''],
    ['one.ftrace', '', 1, 20, '', ''],
    ['one.ftrace', 'demo', 20, 20, '', ''],
    ['one.ftrace', 'demo', -1, 20, '', ''],
    ['one.ftrace', 'demo', '2026-10-08 09:00:00', 20, '', ''],
])
def test_invalid_excel_window_cannot_become_a_valid_range(tmp_path, values):
    path = tmp_path / 'invalid.xlsx'
    filled_template(path, [values])
    with pytest.raises(WorkbenchError) as error:
        decode_windows(path)
    assert error.value.code=='invalid_windows'
    assert 'Excel row 2:' in error.value.message
