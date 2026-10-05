import json
from pathlib import Path
import runpy

from perfsage.vnext.cli import main


def test_window_cli_includes_unresolved_intervals_and_branch_reasons(tmp_path, monkeypatch, capsys):
    windows=[]
    for number, reason in enumerate(('buffer_submitted_fence_cause_unlinked',
                                    'frame_cause_not_supported','supported_cause'), 2):
        windows.append(dict(window=dict(row=number,start_ms=10,end_ms=40),
            conclusion='原因未明确',diagnostic_reason=reason,
            diagnostic_detail='具体未成立原因',frame_decision=dict(kind='long_frame'),
            unresolved_diagnostics=[dict(thread_id=123,reason='缺少调度事实')]))
    (tmp_path/'result.json').write_text(json.dumps(dict(windows=windows)),encoding='utf-8')
    monkeypatch.setattr('perfsage.vnext.window_analysis.run_window_workbook',
                        lambda *args, **kwargs: tmp_path/'report.html')
    workbook=tmp_path/'input.xlsx'
    runpy.run_path(str(Path(__file__).with_name('test_vnext_window_inputs.py')))['_workbook'](workbook)
    assert main(['run-windows',str(workbook),'--kind','fence-gap'])==0
    output=json.loads(capsys.readouterr().out)
    assert output['diagnostic_reasons']['frame_cause_not_supported']==1
    unresolved=output['unresolved_windows']
    assert [item['row'] for item in unresolved]==[2,3]
    assert unresolved[1]['diagnostic_detail']=='具体未成立原因'
    assert unresolved[1]['unresolved_diagnostics'][0]['reason']=='缺少调度事实'
    assert (unresolved[1]['start_ms'],unresolved[1]['end_ms'])==(10,40)
