"""Raw call/wakeup trees -> deterministic comparison -> offline quality preview."""
from pathlib import Path
from types import SimpleNamespace
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from examples.function_change_fixture import scenarios,child_scenarios
from perfsage.progressive_facts import call_tree_features
from perfsage.function_change import enrich_function_findings,profile
from perfsage.case_batch_report import render_batch_report,paired_chart,table,text,number
from perfsage.report_recovery import atomic_text
from perfsage.analysis_state import encode


def main():
    raw=scenarios()+child_scenarios()
    cache={}; matches={}; evidence=[]
    sig=['call','main',['doFrame','UI_Measure']]
    for i,s in enumerate(raw):
        key='frame-'+str(i); base='baseline-'+str(i)
        matches[key]={'baseline_frame_key':base}
        for side,k,record,wake in [('target',key,s['target'],s['wake_target']),('baseline',base,s['baseline'],s['wake_baseline'])]:
            cache[(side,k,'frame_call_tree')]=record
            cache[(side,k,'frame_wakeup_tree')]=wake
        def duration(record):
            return next(f['total_duration_us'] for f in call_tree_features(record['raw_facts'][0]) if f['path']==sig[2])
        delta=duration(s['target'])-duration(s['baseline'])
        if delta>0:
            evidence.append(dict(frame_key=key,signature=sig,value_us=delta))
    problems=enrich_function_findings([dict(problem_id='measure',scope={'operation_ordinal':1},evidence=evidence,
        result_type='phenomenon')],SimpleNamespace(_cache=cache),{'matches':matches},'difference')
    result=dict(mode='difference',scope={'app_name':'同函数对照实验','test_scene_name':'相同总耗时变化，不同实际原因'},problems=problems)
    items=[]
    detail=[]
    for s in raw:
        # The unknown case intentionally has no count/mean claim.
        t=profile(s['target'],sig,s['wake_target']); b=profile(s['baseline'],sig,s['wake_baseline'])
        if t and b:
            items.append((s['name'],t['total_ms'],b['total_ms']))
        detail.append([text(s['name']),number(b['count']) if b else '—',number(t['count']) if t else '—',
            number(b['mean_ms']) if b else '—',number(t['mean_ms']) if t else '—',
            number(t['wait_ms']) if t else '—'])
    chart=paired_chart(items,metric='函数总耗时',unit='ms')
    section='<section class="overview"><h2>同样从4ms增至8ms，增长位置和检查对象不同</h2><p>模拟原始树经过实际分析逻辑生成；没有调用LLM，没有预填判断结论。</p>'+chart+table(
        ['输入情景','基线次数','目标次数','基线单次 ms','目标单次 ms','目标等待总计 ms'],detail)+'</section>'
    html=render_batch_report({'total_cases':1},[('quality-demo',result)],introduction=section)
    atomic_text(ROOT/'outputs/function_change_raw.json',encode(raw))
    atomic_text(ROOT/'outputs/function_change_quality.json',encode(result))
    output=ROOT/'outputs/function_change_quality_demo.html'
    atomic_text(output,html)
    print(output)


if __name__=='__main__': main()
