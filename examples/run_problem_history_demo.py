"""Synthetic raw inputs -> real analysis -> historical replay; no injected findings."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
from examples.service_generate_e2e_fixture import build_service_generate_inputs
from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from perfsage.analysis_state import AnalysisState
from perfsage.problem_history import ProblemHistory
from perfsage.unified_case_analysis import UnifiedCaseAnalyzer
from perfsage.trace_context import TraceQueryResult
from perfsage.case_batch_report import render_batch_report
from perfsage.report_recovery import atomic_text


class ChangedProvider(DemoProgressiveTraceProvider):
    def __init__(self, context, variant):
        super().__init__(context)
        self.variant=variant

    def query_batch(self, queries):
        if self.variant=='missing':
            return [TraceQueryResult(q.query_id,'error',error_code='demo_trace_unavailable') for q in queries]
        return super().query_batch(queries)

    def _call_tree(self, query, row):
        tree=super()._call_tree(query,row)
        if self.variant=='changed' and query.side=='target':
            for thread in tree['threads']:
                for root in thread['roots']:
                    for child in root['children']:
                        child['event_name']='DifferentWork::render'
        return tree


def main():
    output=ROOT/'outputs/problem_history_demo'/uuid4().hex
    output.mkdir(parents=True,exist_ok=True)
    full=build_service_generate_inputs(False)['operation_context']
    first=full['target']['frames'][0]
    context={'analysis':full['analysis']}
    for side in ('target','baseline'):
        context[side]={name:[deepcopy(r) for r in rows if r.get('app_name')==first['app_name']
                       and r.get('test_scene_name')==first['test_scene_name']] for name,rows in full[side].items()}
        for row in context[side]['frames']:
            row['running_time']=row['function_cost']*(.7 if side=='target' else .2)
    database=output/'problem_history.sqlite3'
    old=UnifiedCaseAnalyzer(AnalysisState(output/'state.db','history'),DemoProgressiveTraceProvider(context),
                           problem_history=ProblemHistory(database)).run(context)
    cases=[]
    for variant in ('same','changed','missing'):
        result=UnifiedCaseAnalyzer(AnalysisState(output/'state.db',variant),ChangedProvider(context,variant),
            problem_history=ProblemHistory(database,[old['problem_history']['archive_id']])).run(context)
        atomic_text(output/(variant+'.json'),json.dumps(result,ensure_ascii=False,indent=2))
        result['scope']=dict(result['scope'],test_scene_name=result['scope']['test_scene_name']+' · '+variant)
        cases.append((variant,result))
    report=output/'report.html'
    atomic_text(report,render_batch_report({'total_cases':3},cases,introduction=
        '<p>合成数据演示：same 保留历史调用路径；changed 将原始调用树替换为不同路径；missing 模拟取证失败。均通过实际分析器生成，未直接构造结论。</p>'))
    print(report)


if __name__=='__main__': main()
