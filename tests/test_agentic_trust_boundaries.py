"""Independent business expectations for D00/D01/D02/D06; no real data."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import pytest
from perfsage.vnext.entry_support import completion_summary
from perfsage.vnext.legacy_report_adapter import adapt
from perfsage.vnext.catalog import Catalog
from perfsage.vnext.decision_investigation import InvestigationTool,investigate
from perfsage.vnext.window_inputs import validate_window_rows


def test_observation_context_is_not_explained_and_candidate_is_not_supported():
    rows=[dict(diagnostic_reason='fence_frame_context_observed'),
          dict(findings=[dict(status='insufficient')]),
          dict(findings=[dict(status='supported',source='llm',mechanism='llm_candidate')]),
          dict(findings=[dict(hypotheses=[dict(status='supported',mechanism='function_load')])])]
    before=deepcopy(rows)
    summary=completion_summary(dict(windows=rows),window=True)
    assert (summary['analyzed'],summary['explained'],summary['unresolved'])==(4,1,3)
    assert rows==before


def test_supported_membership_does_not_imply_repair_benefit():
    fixtures=runpy.run_path(str(Path(__file__).with_name('test_report_adapter_contracts.py')))
    result=fixtures['input_cases']()['formal']
    projected=adapt(result)
    # Find the existing projection without relying on an invented new page.
    impacts=[]
    def visit(value):
        if isinstance(value,dict):
            if 'expected_benefit_frames' in value:impacts.append(value)
            for child in value.values():visit(child)
        elif isinstance(value,list):
            for child in value:visit(child)
    visit(projected)
    assert impacts and all(i['expected_benefit_frames'] is None for i in impacts)
    assert any(i['affected_frames']>0 for i in impacts)


def test_report_business_change_is_limited_to_unknown_predicted_benefit():
    """Replay former benefit semantics in memory; never rewrite the golden."""
    fixtures=runpy.run_path(str(Path(__file__).with_name('test_report_adapter_contracts.py')))
    expected=json.loads(Path(__file__).with_name('fixtures').joinpath(
        'report_adapter_refactor_golden.json').read_text(encoding='utf-8'))
    def former_projection(value):
        if isinstance(value,dict):
            if value.get('exact') is True:
                if 'expected_benefit_frames' in value and 'affected_frames' in value:
                    value['expected_benefit_frames']=value['affected_frames']
                if 'expected_benefit_samples' in value and 'affected_samples' in value:
                    value['expected_benefit_samples']=value['affected_samples']
            for child in value.values():former_projection(child)
        elif isinstance(value,list):
            for child in value:former_projection(child)
    for name,result in fixtures['input_cases']().items():
        projected=adapt(result,frame_projector=fixtures['saved_frame_projector'](name))
        former_projection(projected)
        assert fixtures['digest'](projected)==expected[name],name


def test_new_fact_summary_and_refutation_are_seen_before_next_action(tmp_path):
    catalog=Catalog(tmp_path/'catalog.sqlite');seen=[];calls=[]
    def strategy(ctx):
        seen.append(deepcopy(ctx))
        tool='first' if not ctx.get('evidence_deltas') else 'second'
        return dict(schema_version='investigation-decision/1',context_revision=ctx['context_revision'],
            action='query',tool_id=tool,arguments={'thread_id':10},evidence_refs=['seed'])
    def execute(args):
        calls.append(args)
        return dict(snapshot='new',record={'source':'synthetic'},evidence_refs=['new'],
            evidence=[dict(id='new',text='Complete check refutes lock; sleep dependency remains unknown')])
    tools={name:InvestigationTool(name,name,{},lambda a,c:None,execute) for name in ('first','second')}
    result=investigate('case',catalog,dict(evidence_ids=['seed'],evidence_snapshot='initial'),tools,strategy,
        max_actions=2,max_total_actions=2,evaluate=lambda r:dict(judgment='insufficient',invalidated=['lock'],waiting_reason='replan'))
    assert len(calls)==2 and result['actions_consumed']==2
    assert seen[1]['candidate_assessment']['invalidated']==['lock']
    assert 'sleep dependency' in seen[1]['evidence_deltas'][0]['facts'][0]['text']
    assert seen[1]['remaining_total_actions']==1
    resumed=investigate('case',catalog,dict(evidence_ids=['seed'],evidence_snapshot='initial'),tools,strategy,
        max_actions=2,max_total_actions=2)
    assert len(calls)==2 and resumed['actions_consumed']==2


def test_same_semantic_query_with_new_refs_is_not_executed_twice(tmp_path):
    catalog=Catalog(tmp_path/'catalog.sqlite');calls=[]
    def proposal(ctx):return dict(schema_version='investigation-decision/1',context_revision=ctx['context_revision'],
        action='query',tool_id='query',arguments={},evidence_refs=[ctx['evidence_ids'][-1]])
    tool=InvestigationTool('query','test',{},lambda a,c:None,lambda a:
        calls.append(a) or dict(record={},snapshot='new',evidence_refs=['new']))
    result=investigate('case',catalog,dict(evidence_ids=['seed'],evidence_snapshot='old'),{'query':tool},proposal,max_actions=3,max_total_actions=3)
    assert len(calls)==1 and result['waiting_reason']=='no_new_evidence_or_capability'


@pytest.mark.parametrize('change',[{'start_ms':True},{'end_ms':float('nan')},{'end_ms':1},
                                   {'unit':'us'},{'clock_domain':'wall-clock'}])
def test_structured_windows_validate_units_and_half_open_bounds(change):
    row=dict(trace='sample.ftrace',application_name='app',start_ms=1,end_ms=2);row.update(change)
    with pytest.raises(ValueError):validate_window_rows([row])
