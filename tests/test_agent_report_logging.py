"""Actual child invocation logs identify concurrent report tasks without argv."""
import logging
import re
import sys

import pytest

from perfsage.vnext.agent_report import invoke_report


@pytest.mark.parametrize('outcome',['success','exit_failure','missing_report'])
def test_report_logs_identify_actual_child_and_outcome(tmp_path,caplog,outcome):
    endpoint=dict(id='agent-two',path=sys.executable)
    packet=dict(run_id='run-a',analysis_task='operation_degradation_comparison',
        operation=dict(operation_id='operation-b'),private_request='DO_NOT_LOG_REQUEST')
    def arguments(endpoint,packet,html,md,request):
        code=('from pathlib import Path; '
              'Path(%r).write_text("<p>comparison</p>",encoding="utf-8"); '
              'Path(%r).write_text("comparison",encoding="utf-8")')%(str(html),str(md))
        if outcome=='exit_failure':code='raise SystemExit(7)'
        if outcome=='missing_report':code='pass'
        return ['-c',code,'DO_NOT_LOG_ARGV']
    with caplog.at_level(logging.WARNING,logger='perfsage.vnext.agent_report'):
        if outcome=='success':
            report=invoke_report(endpoint,tmp_path,packet,30,lambda:False,
                argument_builder=arguments,task_name='operation comparison')
            assert report['endpoint_id']=='agent-two'
        else:
            with pytest.raises(RuntimeError if outcome=='exit_failure' else ValueError):
                invoke_report(endpoint,tmp_path,packet,30,lambda:False,
                    argument_builder=arguments,task_name='operation comparison')
    rows=[record.message for record in caplog.records if record.name=='perfsage.vnext.agent_report']
    assert len(rows)==2
    assert "status='started'" in rows[0] and re.search(r'pid=[1-9][0-9]*',rows[0])
    assert all("endpoint='agent-two'" in row and "run_id='run-a'" in row and
        "operation_id='operation-b'" in row and "task='operation_degradation_comparison'" in row and
        'executable='+repr(sys.executable) in row and 'log_path='+repr(str(tmp_path/'agent.log')) in row
        for row in rows)
    assert ('status=\'report_ready\'' if outcome=='success' else 'status=\'failed\'') in rows[1]
    assert 'exit_code=0' in rows[1] if outcome=='success' else 'error_type=' in rows[1]
    assert 'DO_NOT_LOG' not in '\n'.join(rows)
