"""Raw dependency trees -> actual comparison -> offline evidence report."""
from pathlib import Path
from types import SimpleNamespace
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from examples.wait_change_fixture import scenarios
from perfsage.progressive_facts import wakeup_tree_features
from perfsage.wait_change import enrich_wait_findings,dependency_profile
from perfsage.case_batch_report import render_batch_report,paired_chart,table,text,number
from perfsage.analysis_state import encode
from perfsage.report_recovery import atomic_text


def main():
    raw=scenarios(); cache={}; matches={}; evidence=[]; detail=[]; bars=[]
    signature=['wait','main','RenderWorker']
    for i,case in enumerate(raw):
        target,baseline='frame-'+str(i),'baseline-'+str(i)
        matches[target]={'baseline_frame_key':baseline}
        for side,key in [('target',target),('baseline',baseline)]:
            cache[(side,key,'frame_wakeup_tree')]=case[side]
        def duration(record):
            return sum(f['dependency_duration_us'] for f in wakeup_tree_features(record['raw_facts'][0])
                       if [f['blocked_thread'],f['dependency_thread']]==signature[1:])
        delta=duration(case['target'])-duration(case['baseline'])
        if delta>0: evidence.append(dict(frame_key=target,signature=signature,value_us=delta))
        t,b=dependency_profile(case['target'],signature),dependency_profile(case['baseline'],signature)
        if t and b: bars.append((case['name'],t['duration_ms'],b['duration_ms']))
        detail.append([text(case['name']),number(b['duration_ms']) if b else '—',number(t['duration_ms']) if t else '—']+
            [number(t['states_ms'][s]) if t and t['states_ms'] is not None else '—' for s in ('running','runnable','sleep','d','io')])
    problems=enrich_wait_findings([dict(problem_id='dependency',scope={'operation_ordinal':1},evidence=evidence)],
        SimpleNamespace(_cache=cache),{'matches':matches},'difference')
    result=dict(mode='difference',scope={'app_name':'等待链质量对照','test_scene_name':'同一依赖线程，不同变化机制'},problems=problems)
    intro='<section class="overview"><h2>相同等待对象，不应输出相同处理方向</h2><p>模拟原始时序经实际分析逻辑生成；未调用模型，未预填分析结论。状态时长是依赖区间内数据，不是预期收益。</p>'+paired_chart(bars,metric='依赖区间累计时长',unit='ms')+table(
        ['输入情景','基线时长 ms','目标时长 ms','目标running ms','目标runnable ms','目标sleep ms','目标D ms','目标IO ms'],detail)+'</section>'
    atomic_text(ROOT/'outputs/wait_change_raw.json',encode(raw))
    atomic_text(ROOT/'outputs/wait_change_quality.json',encode(result))
    output=ROOT/'outputs/wait_change_quality_demo.html'
    atomic_text(output,render_batch_report({'total_cases':1},[('waiting-demo',result)],introduction=intro))
    print(output)


if __name__=='__main__': main()
