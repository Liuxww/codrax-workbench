import json
from threading import Barrier, Event, Thread

from perfsage.case_analysis_batch import CaseAnalysisBatch, CaseJob
from test_active_diagnosis import context


def test_real_cases_overlap_and_failure_isolated(tmp_path):
    barrier = Barrier(2)
    def load():
        barrier.wait(timeout=5)
        return context()
    def broken():
        raise ValueError('missing actual input')
    runner = CaseAnalysisBatch(tmp_path/'s.db',tmp_path/'out','test',workers=2)
    result = runner.run([CaseJob('a',load),CaseJob('b',load),CaseJob('bad',broken)])
    assert result['completed_cases']==2 and result['failed_cases']==1
    for row in result['cases'][:2]:
        assert set(row['stages'])=={'scan','analysis'}
        payload=json.loads(__import__('pathlib').Path(row['stages']['analysis']).read_text(encoding='utf-8'))
        assert payload['frame_plan']
        assert payload['coverage']['total']==len(payload['frame_plan'])
        assert payload['coverage']['counts']['pending']==len(payload['frame_plan'])
    assert result['cases'][2]['stages']=={}


def test_scan_saved_before_analysis_finishes(tmp_path, monkeypatch):
    import perfsage.case_analysis_batch as module
    from pathlib import Path
    waiting, release = Event(), Event()
    class Analyzer:
        def __init__(self, *args, **kwargs): pass
        def run(self, context, checkpoint):
            checkpoint('scan',{'facts':[1]})
            waiting.set()
            assert release.wait(5)
            raise ValueError('late failure')
    monkeypatch.setattr(module,'UnifiedCaseAnalyzer',Analyzer)
    runner=CaseAnalysisBatch(tmp_path/'s.db',tmp_path/'out','test')
    result=[]
    thread=Thread(target=lambda:result.append(runner.run([CaseJob('a',context)])))
    thread.start()
    try:
        assert waiting.wait(5)
        scans=list(runner.output_dir.glob('*/scan.json'))
        assert len(scans)==1 and json.loads(scans[0].read_text())=={'facts':[1]}
    finally:
        release.set()
        thread.join(10)
    assert not thread.is_alive()
    assert result[0]['failed_cases']==1
    assert 'scan' in result[0]['cases'][0]['stages']


def test_duplicate_jobs_rejected_before_load(tmp_path):
    import pytest
    runner=CaseAnalysisBatch(tmp_path/'s.db',tmp_path/'out','test')
    def forbidden(): raise AssertionError('must not load')
    with pytest.raises(ValueError,match='unique'):
        runner.run([CaseJob('a',forbidden),CaseJob('a',forbidden)])


def test_provider_limit_is_shared():
    from perfsage.case_analysis_batch import LimitedProvider
    from concurrent.futures import ThreadPoolExecutor
    from threading import BoundedSemaphore, Lock
    import time
    class Provider:
        def __init__(self): self.active=0; self.peak=0; self.lock=Lock()
        def query_batch(self, queries):
            with self.lock:
                self.active+=1
                self.peak=max(self.peak,self.active)
            try:
                time.sleep(.01)
                return []
            finally:
                with self.lock: self.active-=1
    provider=Provider()
    limited=LimitedProvider(provider,BoundedSemaphore(1))
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _:limited.query_batch([]),range(8)))
    assert provider.peak==1


def test_previous_output_survives_later_loader_failure(tmp_path):
    runner=CaseAnalysisBatch(tmp_path/'s.db',tmp_path/'out','test')
    first=runner.run([CaseJob('a',context)])
    def fail(): raise ValueError('database unavailable')
    second=runner.run([CaseJob('a',fail)])
    assert second['failed_cases']==1 and second['completed_cases']==0
    assert second['cases'][0]['previous_stages']==first['cases'][0]['stages']


def test_frame_stage_saves_and_publishes_real_handler_output(tmp_path):
    from pathlib import Path
    calls=[]
    def handler(plan, row):
        calls.append(plan['frame_key'])
        return dict(status='phenomenon', summary='measured frame', evidence=[{'cost':row['function_cost']}])
    runner=CaseAnalysisBatch(tmp_path/'s.db',tmp_path/'out','staged',
        frame_handlers={'deterministic_check':handler,'trace_facts':handler},frame_workers=2)
    first=runner.run([CaseJob('a',context)])
    frames=json.loads(Path(first['cases'][0]['stages']['frames']).read_text(encoding='utf-8'))
    assert frames['coverage']['counts']['pending']==0
    assert frames['coverage']['counts']['phenomenon']==len(calls)>0
    count=len(calls)
    runner.run([CaseJob('a',context)])
    assert len(calls)==count
    assert 'measured frame' in Path(first['report_path']).read_text(encoding='utf-8')


def test_incomplete_generated_plan_cannot_hide_missing_frames(tmp_path, monkeypatch):
    import perfsage.case_analysis_batch as module
    class Analyzer:
        def __init__(self,*args,**kwargs): pass
        def run(self,context,checkpoint):
            return {'frame_plan':[]}
    monkeypatch.setattr(module,'UnifiedCaseAnalyzer',Analyzer)
    runner=CaseAnalysisBatch(tmp_path/'s.db',tmp_path/'out','missing-plan')
    result=runner.run([CaseJob('a',context)])
    assert result['failed_cases']==1
    assert 'exact source target jank catalog' in result['cases'][0]['message']


def test_unknown_escalation_postvalidation_feedback_and_cached_restart(tmp_path):
    from pathlib import Path
    from perfsage.analysis_state import AnalysisState
    from perfsage.codrax_execution import CodraxFrameHandler
    from perfsage.frame_routing import CodraxEligibilityPolicy
    calls=[]; validations=[]
    def load():
        data=context()
        for row in data['target']['jank_frames']:
            row.update(cause_2='未知原因',cause_3='已有详细参考')
        return data
    def analyze(plan,row):
        calls.append(plan['frame_key'])
        return {'measurement':row['function_cost']}
    def validate(raw,plan,row):
        validations.append(plan['frame_key'])
        # Mock only the external interface; all routing, aggregation and report
        # generation below use production code. This is not a quality benchmark.
        cause=dict(cause='接口回灌测试问题',root_cause_id='test',perfsage_category='phase_high_load',
                   source='codrax_validated',evidence='测试接口测量值',impact_ms=None)
        return dict(frame_key=plan['frame_key'],status='explained',root_causes=[cause],evidence=[raw])
    handler=CodraxFrameHandler(AnalysisState(tmp_path/'raw.db','raw'),analyze,validate)
    runner=CaseAnalysisBatch(tmp_path/'state.db',tmp_path/'out','routing',
        codrax_handler=handler,codrax_policy=CodraxEligibilityPolicy.from_oss_contract())
    result=runner.run([CaseJob('a',load)])
    assert result['failed_cases']==0
    feedback=json.loads(Path(result['cases'][0]['stages']['feedback']).read_text(encoding='utf-8'))
    assert feedback['review']['confirmed_root_cause_frames']==len(calls)>0
    assert all(f['route']=='codrax' for f in feedback['frame_results'])
    assert '测试接口测量值' in Path(result['report_path']).read_text(encoding='utf-8')
    count=len(calls)
    runner.run([CaseJob('a',load)])
    assert len(calls)==len(validations)==count


def test_batch_real_advice_factory_reaches_feedback_and_html(tmp_path):
    from pathlib import Path
    from perfsage.config import Settings
    from perfsage.model import MockModelClient
    from perfsage.solution_mining import SolutionMiningWorkflow
    calls=[]
    def handler(plan,row):
        calls.append(plan['frame_key'])
        return dict(status='explained',evidence=['模拟接口：资源重复读取'],root_causes=[dict(
            root_cause_id='test-io',perfsage_category='io_blocking',cause='RenderThread线程IO阻塞',
            source='rule_confirmed',evidence='资源文件重复读取8次',impact_ms=None,
            context={'io_file':[{'path':'/data/app/demo/base.apk','count':8}]})])
    def factory():
        return SolutionMiningWorkflow(MockModelClient(),Settings(enable_model_refinement=False,
            code_roots=(),solution_cache_path=''))
    runner=CaseAnalysisBatch(tmp_path/'s.db',tmp_path/'out','advice-integration',
        frame_handlers={'deterministic_check':handler,'trace_facts':handler},
        advice_workflow_factory=factory,advice_version='1')
    result=runner.run([CaseJob('a',context)])
    assert result['failed_cases']==0
    feedback=json.loads(Path(result['cases'][0]['stages']['feedback']).read_text(encoding='utf-8'))
    assert feedback['review']['frames_with_actions']==len(calls)>0
    assert '第1步' in Path(result['report_path']).read_text(encoding='utf-8')
    count=len(calls)
    runner.advice_version='2'
    runner.run([CaseJob('a',context)])
    assert len(calls)==count
