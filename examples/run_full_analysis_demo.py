"""Run synthetic raw inputs through the production Provider entry; open index.html."""
import html
import argparse
import importlib.util
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
from examples.full_analysis_provider import FullAnalysisProvider
spec=importlib.util.spec_from_file_location('perfsage_demo_live_entry',ROOT/'scripts/run_live_case_analysis.py')
entry=importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)
run=entry.run
from perfsage.diagnostics import configure_debug_logging
from perfsage.report_recovery import atomic_text
from perfsage.scoped_preview import generate_scope_previews
from perfsage.report_service import build_report_data
from perfsage.reporting import ReportRenderer
from perfsage.stage_frame_report import stage_frame_rows


def main(only_difference=False, profile='compact', stage='all', case_workers=1):
    configure_debug_logging()
    output=ROOT/'outputs/full_analysis_demo'/uuid4().hex
    output.mkdir(parents=True)
    results=[]
    scenarios=[('两组对比',True,False),('单组优化检查',False,False),('取证失败边界',True,True)]
    for name,baseline,missing in (scenarios[:1] if only_difference else scenarios):
        provider=FullAnalysisProvider(baseline=baseline,missing_trace=missing,profile=profile)
        folder=output/str(len(results)+1)
        print(f'[{name}] profile={profile} stage=analysis_start', flush=True)
        result=run(provider,folder,stage=stage,workers=2,case_workers=case_workers)
        measured=[]
        analysis_documents=[]
        for path in folder.rglob('analysis.json'):
            final=path.with_name('feedback.json')
            data=json.loads((final if final.exists() else path).read_text(encoding='utf-8'))
            frame_path=path.with_name('frames.json')
            if frame_path.exists():
                frame_data=json.loads(frame_path.read_text(encoding='utf-8'))
                data['frame_results']=frame_data['frames']
                data['coverage']=frame_data['coverage']
            analysis_documents.append(data)
            measured.append(dict(scope=data.get('scope'),problem_count=len(data.get('problems',[])),
                                 planned_frames=len(data.get('frame_plan',[]))))
        counts={s:{t:len(df) for t,df in tables.items()} for s,tables in provider.tables.items() if s=='target' or baseline}
        detail=dict(name=name,source='synthetic raw data',result=result,input_counts=counts,
                    provider_calls=dict(provider.calls),simulated_trace_opens=dict(provider.trace_opens),analyses=measured)
        atomic_text(folder/'demo_audit.json',json.dumps(detail,ensure_ascii=False,indent=2))
        # Export inputs for reproducibility, not as substitutes for production data.
        # Full JSON export of a realistic profile duplicates hundreds of thousands
        # of rows and can take longer than the analysis itself.  Keep compact
        # fixtures reproducible; realistic runs retain counts and a bounded sample.
        for side,tables in provider.tables.items():
            if side=='baseline' and not baseline: continue
            exported={k:(v if profile=='compact' else v.head(20)).to_dict('records') for k,v in tables.items()}
            atomic_text(folder/(side+'_raw_tables.json'),json.dumps(exported,ensure_ascii=False,indent=2))
        generate_scope_previews(folder,raw_tables=provider.tables,analysis_results=analysis_documents)
        scope_previews=json.loads((folder/'scope_fragments.json').read_text(encoding='utf-8'))
        report_data=build_report_data(stage_frame_rows(provider.tables,analysis_documents),portfolio={'status':'READY_FOR_REVIEW','summary':'','solutions':[]},
                                      unified_case_analyses=analysis_documents,
                                      unified_scope_previews=scope_previews)
        atomic_text(folder/'report.html',ReportRenderer().render(
            report_data,report_title='PerfSage 完整分析报告'))
        results.append(detail)
        print(f'[{name}] profile={profile} stage=analysis_complete cases={len(measured)}', flush=True)
    links=[]
    for detail in results:
        scenario=str(len(links)+1)
        cards=(f'<a class="entry primary" href="{scenario}/report.html"><strong>打开六页完整报告</strong>'
               f'<span>总览、根因、应用、用例、操作和帧分析使用同一份分析结果</span></a>')
        links.append(f'<section><h2>{html.escape(detail["name"])}</h2><div class="entries">{cards}</div>'
                     f'<p class="summary">验收状态：{html.escape(detail["result"]["status"])}　'
                     f'内部候选：{sum(a["problem_count"] for a in detail["analyses"])}　'
                     f'目标丢帧计划：{sum(a["planned_frames"] for a in detail["analyses"])}</p></section>')
    page='''<!doctype html><meta charset="utf-8"><title>PerfSage 完整链路演示</title>
<style>body{font:16px sans-serif;max-width:1100px;margin:40px auto;line-height:1.8;color:#203344;background:#f3f5f8}section{background:white;border:1px solid #dfe5ec;border-radius:12px;padding:24px;margin:24px 0}.entries{display:grid;grid-template-columns:1fr;gap:16px}.entry{display:flex;flex-direction:column;gap:8px;padding:20px;border:1px solid #ccd8e6;border-radius:10px;text-decoration:none;color:#2456a6;background:#f8fbff}.entry:hover{border-color:#477ac0;box-shadow:0 4px 14px #2342}.entry strong{font-size:19px}.entry span,.summary{color:#64748b;font-size:14px}</style>
<h1>PerfSage 当前分析能力演示</h1>
<p>固定随机种子的合成原始数据，经正式 Provider 入口运行完整两阶段。未输入匹配结果、问题结论、建议或收益。</p>
<p>阅读器：重复测量；相册：单次图片处理变重；地图：依赖线程等待；商城：稳定操作和优化对照。各两次执行、两个操作，两侧时间可重叠，按执行与操作隔离。</p>
<p>所有层级已经合并进同一份六页报告；独立范围页面仅作为开发调试产物，不再作为用户入口。</p>'''+''.join(links)+'''
<h2>怎么看</h2><p>图用于快速定位重点，表用于查看当前层级详情。统计条目可能重叠，不能相加作为独立问题数。</p>
<h2>真实性与能力边界</h2><p>Trace树为模拟提取结果，不是真实设备Trace；加载计数仅验证模拟会话复用，不是实际解析性能。当前入口不调用LLM或Codrax，不证明自动找到代码缺陷、源码修复点或准确节省耗时。无证据的收益应保留未知。取证失败场景专门观察未知与失败隔离，PASS仅表示契约/覆盖验收，不代表根因正确。</p>
<p>每个场景目录含原始输入表和 demo_audit.json，可核对实际调用与输出。历史回查及旧建议服务有独立演示，不冒充已融合进本页的能力。</p>'''
    atomic_text(output/'index.html',page)
    print(output/'index.html',flush=True)
    return output


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only-difference',action='store_true',help='Run the two-version scenario only, including both analysis stages')
    parser.add_argument('--profile',choices=['compact','realistic'],default='compact',
                        help='compact is a fast contract fixture; realistic expands the raw catalogue and frame volume')
    parser.add_argument('--stage',choices=['first','all'],default='all',
                        help='first skips per-frame review while retaining cross-frame Trace evidence')
    parser.add_argument('--case-workers',type=int,default=1,
                        help='concurrent cases; keep 1 for the CPU-heavy synthetic fixture')
    args=parser.parse_args()
    main(args.only_difference,args.profile,args.stage,args.case_workers)
