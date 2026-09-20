import logging
from perfsage.diagnostics import ConsoleProgressFilter


def record(message, level=logging.INFO):
    return logging.LogRecord('perfsage.pipeline',level,'',0,message,(),None)


def test_console_keeps_abnormal_and_summary_not_normal_details():
    f=ConsoleProgressFilter()
    assert not f.filter(record('stage=provider_call status=completed'))
    assert not f.filter(record('stage=frame_execution frame_key=x status=started'))
    assert f.filter(record('stage=provider_call status=failed field=duration'))
    assert f.filter(record('field invalid',logging.WARNING))
    assert f.filter(record('{"stage":"llm_validation","status":"failed","reason_code":"BAD"}'))
    assert not f.filter(record('{"stage":"test_case_analysis_trace","status":"running"}'))
    assert f.filter(record('stage=frame_execution_progress event=started total=65'))
    assert f.filter(record('stage=frame_execution_progress event=progress processed=1 total=65'))
    assert not f.filter(record('stage=frame_execution_progress event=progress processed=2 total=65'))
    assert f.filter(record('stage=frame_execution_progress event=completed processed=65 total=65'))
