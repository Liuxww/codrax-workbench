"""Workbook-only portal tasks delegate acquisition to the window adapter."""
import functools
import threading
from http.server import HTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
import pytest
from perfsage.workbench import worker
from perfsage.workbench.inputs import UploadSink
from perfsage.vnext import tasks
from test_workbench_execution import service,create_job,explicit_configuration,synthetic_trace
from test_workbench_excel_windows import filled_template


@pytest.mark.parametrize('kind',['fence-gap','startup'])
@pytest.mark.parametrize('source',['local','http'])
def test_workbook_only_runs_original_window_engine(service,tmp_path,kind,source):
    trace=tmp_path/'capture.ftrace';trace.write_bytes(synthetic_trace(kind))
    server=None;thread=None
    try:
        reference=str(trace)
        if source=='http':
            server=HTTPServer(('127.0.0.1',0),functools.partial(SimpleHTTPRequestHandler,directory=str(tmp_path)))
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            reference='http://127.0.0.1:%d/capture.ftrace'%server.server_port
        book=tmp_path/'windows.xlsx';filled_template(book,[[reference,'app',1000,1500,'case','launch']])
        upload=UploadSink(service,'p','u','windows.xlsx',kind='windows');upload.write(book.read_bytes());accepted=upload.finish()
        preparation=create_job(service,'prepare-sheet',{},kind='prepare',dataset=accepted['id'])
        worker.execute_job(service,preparation['id'],1)
        request=dict(dataset_ids=[accepted['id']],configuration=explicit_configuration(),kind=kind,windows=[])
        job=create_job(service,'excel-only',request)
        task=worker.submit_analysis(service,job,request)
        workspace=worker.execution_workspace(service,job)
        assert worker.submit_analysis(service,job,request)['run_id']==task['run_id']
        result=tasks.execute_task(workspace,task['run_id'])
        assert result['status']==('partial' if kind=='startup' else 'completed')
        if kind=='startup':
            import json
            payload=json.loads(Path(result['artifacts']['result.json']).read_text(encoding='utf-8'))
            assert payload['windows'][0]['status']=='matched'
            assert payload['startups'][0]['start_us']==1000000
            assert payload['startups'][0]['complete_us']==1500000
            assert payload['startups'][0]['first_frame_endpoint']['presentation_claim'] is False
        assert Path(result['artifacts']['report.html']).is_file()
    finally:
        if server:server.shutdown();server.server_close();thread.join(timeout=2)
