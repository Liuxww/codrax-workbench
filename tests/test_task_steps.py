"""Task step projection: one ordered list per family, monotonic across routes."""
import pytest

from perfsage.workbench.task_steps import PLANS,plan_key,step_projection


def position(stage,job_kind='analysis',analysis_kind='trace',**execution):
    return step_projection(job_kind,analysis_kind,dict(stage=stage,**execution))


def test_trace_run_walks_one_ordered_list():
    expected=[('scope_catalog',1,'获取用例和操作'),('import',2,'接入数据'),
              ('parse',3,'逐用例/逐帧分析'),('target_admission',3,'逐用例/逐帧分析'),
              ('deep_representatives',3,'逐用例/逐帧分析'),
              ('deep_population_validation_round_2',3,'逐用例/逐帧分析'),
              ('io_conversion',3,'逐用例/逐帧分析'),('investigate',3,'逐用例/逐帧分析'),
              ('cross_frame_discovery',3,'逐用例/逐帧分析'),
              ('codrax_single_frame',3,'逐用例/逐帧分析'),
              ('analyze',4,'汇总分析'),('reconcile',4,'汇总分析'),
              ('render',5,'生成报告'),('publication',6,'校验并发布报告')]
    observed=[]
    for stage,index,label in expected:
        steps=position(stage,finished=1,total=2)
        assert steps==dict(step_index=index,step_total=len(PLANS['trace']),step_label=label),(stage,steps)
        observed.append(steps['step_index'])
    assert observed==sorted(observed),'the trace list must never step backwards'


def test_case_batch_route_repeats_one_block_without_going_backwards():
    # Both trace routes share the list: the batch block owns the same step as
    # the stages repeated inside every batch, so a new batch cannot rewind.
    seen=[]
    for batch in range(1,4):
        seen.append(position('case_batch',finished=batch-1,total=3)['step_index'])
        for stage in ('parse','target_admission','investigate','cross_frame_discovery'):
            seen.append(position(stage,finished=batch,total=3)['step_index'])
        seen.append(position('case_release',finished=batch,total=3)['step_index'])
    for stage in ('analyze','render','publication'):
        seen.append(position(stage,finished=1,total=1)['step_index'])
    assert seen==sorted(seen)
    assert set(seen[:-3])=={3}


def test_startup_and_window_families_have_their_own_lists():
    assert position('startup_discovery',analysis_kind='startup',finished=2,total=5)==dict(
        step_index=2,step_total=4,step_label='识别启动窗口')
    assert position('startup',analysis_kind='startup',finished=3)==dict(
        step_index=3,step_total=4,step_label='启动逐次分析')
    assert position('parse',analysis_kind='startup',finished=1,total=4)==dict(
        step_index=1,step_total=4,step_label='解析 Trace')
    assert position('windows',analysis_kind='fence-gap',finished=1,total=2)==dict(
        step_index=1,step_total=2,step_label='区间分析')


def test_prepare_jobs_project_their_own_acquisition_steps():
    assert position('download',job_kind='prepare',finished=1,total=4)['step_label']=='下载输入'
    assert position('input_discovery',job_kind='prepare',finished=3)['step_label']=='扫描输入'
    assert position('input_hash',job_kind='prepare',finished=0,total=2)['step_index']==3


def test_planned_sources_use_the_trace_list_whatever_was_submitted():
    # submit_source_plan freezes the engine request with kind='trace', so a
    # version/planned run reports trace stages even for a startup submission.
    assert plan_key('analysis','startup','target_admission')=='trace'
    assert position('target_admission',analysis_kind='startup',finished=1,total=1)['step_label']=='逐用例/逐帧分析'


def test_start_markers_are_skipped_but_count_less_stages_keep_their_step():
    # The pre-parse startup event announces its phase with finished=0 and no
    # total; the trace entry stages only omit counts and must still be located.
    assert position('startup',analysis_kind='startup',finished=0,unit='startups')=={}
    assert position('scope_catalog')==dict(step_index=1,step_total=6,step_label='获取用例和操作')
    assert position('import')['step_index']==2
    assert position('case_batch')['step_index']==3
    assert position('cancel',finished=1,total=1)=={}
    assert position('future_internal_stage',finished=1,total=1)=={}
    assert step_projection('analysis','trace',{})=={}
    assert step_projection('analysis','trace',None)=={}


@pytest.mark.parametrize('job_kind,analysis_kind,stage',[
    ('analysis','trace','publication'),('analysis','startup','startup'),
    ('analysis','fence-gap','windows'),('prepare',None,'input_discovery')])
def test_projection_returns_only_the_step_fields(job_kind,analysis_kind,stage):
    steps=step_projection(job_kind,analysis_kind,dict(stage=stage,finished=1,total=2))
    assert set(steps)=={'step_index','step_total','step_label'}
    assert 1<=steps['step_index']<=steps['step_total']
