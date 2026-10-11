"""Re-query existing reviewed frame pairs through the production fact facade.

Read-only input indexes and traces. This validates attribution, not pairing
accuracy: the existing QQMusic review supplies the correspondence contract.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from time import perf_counter

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from perfsage.native_trace import CompactTraceIndex
from perfsage.trace_pipeline_vnext import compact_discovery_snapshot,query_snapshot
from perfsage.vnext.engine import _attach_pair_comparison
from perfsage.analysis.pipeline import analyze_observation
from perfsage.analysis.paired import attach_pair_investigations
from perfsage.vnext.investigation import group_findings
from perfsage.reporting import ReportRenderer
from perfsage.vnext.legacy_report_adapter import adapt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--review',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    data=json.loads((args.review/'matching-review.json').read_text(encoding='utf-8'))
    pairs=[m for m in data['matches'] if m.get('baseline')]
    observations={};started=perf_counter()
    for side in ('target','baseline'):
        saved=json.loads((args.review/(side+'-facts.json')).read_text(encoding='utf-8'))
        frames={r['function_name']:r for r in saved['frames']}
        selected=[frames[m[side]['frame']] for m in pairs]
        queries=[dict(thread_id=r['thread_id'],start_time_us=r['_vnext_start_ns']//1000,
            end_time_us=max(r['_vnext_start_ns']//1000+1,r['_vnext_end_ns']//1000),
            analysis_depth='deep',investigation_profile='all',include_frame_trace=True,
            include_scheduler_transitions=True,frame_start_ns=r['_vnext_start_ns'],
            frame_end_ns=r['_vnext_end_ns'],frame_vsync_id=r['_vnext_vsync_id'],
            max_wakeup_nodes=256,max_wakeup_depth=8) for r in selected]
        print('stage=pair_facts side=%s frames=%d'%(side,len(queries)),flush=True)
        with CompactTraceIndex(args.review/(side+'.index'),source_path=data[side]['path']) as index:
            raw=compact_discovery_snapshot(index)
        results=query_snapshot(raw,queries,'numpy')
        rows=[]
        for i,(frame,result) in enumerate(zip(selected,results)):
            identity=side+':'+str(i)
            rows.append(dict(observation_id=identity,metric_id=identity,source_id=side,
                metric_kind='jank' if side=='target' else 'jank_reference',side=side,
                start_ns=frame['_vnext_start_ns'],end_ns=frame['_vnext_end_ns'],
                thread_id=frame['thread_id'],count=1 if side=='target' else 0,
                result=result,selection=dict(selected=side=='target'),
                scope=dict(application='com.tencent.qqmusic',platform='aosp',
                           do_frame_vsync_id=frame['_vnext_vsync_id'])))
        observations[side]=rows
        print('stage=pair_facts side=%s status=completed elapsed_s=%.2f'%(side,perf_counter()-started),flush=True)
    summaries=[]
    for target,baseline in zip(observations['target'],observations['baseline']):
        print('stage=pair_investigation target=%s baseline=%s'%(target['scope']['do_frame_vsync_id'],baseline['scope']['do_frame_vsync_id']),flush=True)
        _attach_pair_comparison(target,baseline)
        attach_pair_investigations([target,baseline])
        target['comparison']['frame_match_status']=('baseline_normal' if baseline['end_ns']-baseline['start_ns'] < 33_300_000 else 'baseline_jank')
        # The pair investigation above runs BEFORE the compatibility primary.
        target['hypotheses']=analyze_observation(target,target)[0]
        baseline['hypotheses']=[]
        investigation=target['comparison']['investigation']
        summaries.append(dict(target=target['scope']['do_frame_vsync_id'],baseline=baseline['scope']['do_frame_vsync_id'],
            target_ms=(target['end_ns']-target['start_ns'])/1e6,
            baseline_ms=(baseline['end_ns']-baseline['start_ns'])/1e6,**investigation))
    findings=observations['target']+observations['baseline']
    result=dict(findings=findings,metrics=[dict(metric_id=t['metric_id'],metric_kind='jank',
        side='target',count=1,scope=t['scope']) for t in observations['target']],
        groups=group_findings(observations['target']),formal_groups=[],
        sources=[dict(source_id=side,path=data[side]['path'],side=side) for side in ('target','baseline')],
        ledgers=dict(overall=dict(target=len(pairs),baseline=0)))
    args.output.mkdir(parents=True,exist_ok=True)
    print('stage=pair_report status=running',flush=True)
    report=adapt(result)
    (args.output/'codrax-report.html').write_text(ReportRenderer().render(report,report_title='codrax双帧差异验证报告'),encoding='utf-8')
    projected=report['frame']['items']
    summary=dict(pairs=len(pairs),states=dict(Counter(r['status'] for r in summaries)),
        report_modes=dict(Counter(r['conclusion_mode'] for r in projected)),
        elapsed_s=round(perf_counter()-started,2),rows=summaries)
    (args.output/'pair-investigation-review.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k!='rows'},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
