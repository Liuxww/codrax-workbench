from pathlib import Path
from concurrent.futures import CancelledError
import pytest
from perfsage.startup_comparison import investigate_startup_pairs
from perfsage.startup_checkpoint import startup_identity
from perfsage.startup_report import _paired_startup_html


def setup(platform='aosp'):
    rows=[];facts={}
    for side,duration in [('target',100000),('baseline',20000)]:
        row=dict(side=side,trace_id=side,startup_id='launch',trace_path=side,
            platform=platform,application_name='com.example.app',thread_id=7,
            start_us=0,response_us=10000,first_frame_us=duration,complete_us=duration,
            milestone_evidence=dict(first_frame='observed',complete='observed'))
        rows.append(row)
        facts[str(Path(side).resolve())]=dict(start_us=0,end_us=duration,slices=[],thread_names={7:'com.example.app'},
            _trace_snapshot=dict(duration=duration),_startup_wait_config=dict(backend='python'))
    return rows,facts


def query(raw,queries,backend):
    duration=raw['duration']*1000
    assert queries[0]['include_trace_window'] is False
    return [dict(states_ns=dict(running=duration),unknown_ns=0,
        functions=[dict(id=1,parent_id=None,name='inflate',start_ns=0,end_ns=duration,
            states_ns=dict(running=duration),complete=True,scheduler_coverage_complete=True)],
        resource_context=dict(target_running_intervals=[dict(start_ns=0,end_ns=duration)]))]


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_raw_startup_comparison_without_case_or_operation(platform):
    rows,facts=setup(platform);identity=startup_identity(rows[0])
    decisions=investigate_startup_pairs(rows,facts,query=query)
    outcome=decisions[identity]
    assert startup_identity(rows[0])==identity
    assert rows[0]['_startup_pair_queries']==rows[1]['_startup_pair_queries']==1
    assert outcome['baseline_trace_id']=='baseline'
    assert outcome['investigation']['status']=='explained'
    assert outcome['causes'][0]['root_cause']=='inflate执行增加'
    assert outcome['causes'][0]['impact_duration_ms']==80
    assert outcome['causes'][0]['stages']==(['startup_work'] if platform=='harmony' else ['response','present'])
    assert len(outcome['causes'])==1  # cross-stage work is not split
    assert 'inflate执行增加' in _paired_startup_html(dict(startup_comparison=outcome))


def test_ambiguous_baselines_do_not_use_function_similarity():
    rows,facts=setup();rows.append(dict(rows[1],startup_id='other'))
    outcomes=investigate_startup_pairs(rows,facts,query=lambda *a:pytest.fail('should not query'))
    assert outcomes[startup_identity(rows[0])]['reason']=='ambiguous_startup_identity'


def test_single_side_skips_comparison_indexing_and_queries(monkeypatch):
    import perfsage.startup_comparison as comparison
    rows,facts=setup()
    monkeypatch.setattr(comparison,'resolve_startup_presentation',lambda *a:pytest.fail('single-side comparison indexing'))
    assert investigate_startup_pairs(rows[:1],facts,query=lambda *a:pytest.fail('single-side query'))=={}


def test_startup_execution_identity_is_not_merged():
    rows,facts=setup()
    rows[0]['test_case_execution_id']='run-1';rows[1]['test_case_execution_id']='run-2'
    assert investigate_startup_pairs(rows,facts,query=lambda *a:pytest.fail('different executions'))=={}


def test_boundary_semantics_and_operation_identity_must_agree():
    rows,facts=setup();rows[1]['milestone_evidence']=dict(first_frame='submission',complete='external_Excel_interval_end')
    outcome=investigate_startup_pairs(rows,facts,query=lambda *a:pytest.fail('should not query'))
    assert outcome[startup_identity(rows[0])]['reason']=='incompatible_startup_boundaries'
    rows[1]['operation_name']='different click'
    assert investigate_startup_pairs(rows,facts,query=query)=={}


def test_budget_and_cancellation_are_honored():
    rows,facts=setup()
    facts[str(Path('target').resolve())]['_startup_wait_config']['startup_analysis']=dict(max_explanation_queries=0)
    outcome=investigate_startup_pairs(rows,facts,query=lambda *a:pytest.fail('should not query'))
    assert outcome[startup_identity(rows[0])]['reason']=='startup_comparison_query_budget'
    with pytest.raises(CancelledError):
        investigate_startup_pairs(rows,facts,cancelled=lambda:True)


def test_missing_milestones_preserve_unpaired_result_without_query():
    rows,facts=setup()
    for row in rows:
        row.update(first_frame_us=None,complete_us=None)
        facts[str(Path(row['trace_path']).resolve())]['slices']=[dict(
            name='bindApplication',thread_id=7,start_us=1,end_us=2)]
    outcome=investigate_startup_pairs(rows,facts,query=lambda *a:pytest.fail('missing boundaries'))
    assert outcome[startup_identity(rows[0])]['reason']=='incompatible_startup_boundaries'


@pytest.mark.parametrize('failure',[IndexError('empty query'),OSError('query unavailable'),RuntimeError('native query failed')])
def test_comparison_query_failure_does_not_abort_target_analysis(failure):
    rows,facts=setup()
    def failed(*args):raise failure
    outcome=investigate_startup_pairs(rows,facts,query=failed)[startup_identity(rows[0])]
    assert outcome['status']=='unpaired' and outcome['reason']=='startup_comparison_query_failed'
    assert outcome['causes']==[]


def test_query_cancellation_is_not_converted_into_unpaired_result():
    rows,facts=setup()
    def cancelled(*args):raise CancelledError('cancel query')
    with pytest.raises(CancelledError):investigate_startup_pairs(rows,facts,query=cancelled)
