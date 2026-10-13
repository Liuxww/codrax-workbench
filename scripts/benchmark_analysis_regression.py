"""Real Trace before/after measurement; preserves inputs and reference output."""
import argparse
import ast
import cProfile
import json
from pathlib import Path
import pstats
import sys
import subprocess
from time import perf_counter
from threading import Event,Thread

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from perfsage.vnext import engine


def reference_hotpaths():
    """Use HEAD's hotpaths in this benchmark process only; never edit files."""
    from perfsage import trace_thread_names as names
    from perfsage.vnext import application_scope,trace_display_names,hypothesis_validation,impact_attribution
    def restore(module,path,functions):
        tree=ast.parse(subprocess.check_output(['git','show','HEAD:'+path],cwd=str(ROOT)).decode('utf8'))
        nodes=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in functions]
        if len(nodes)!=len(functions):raise ValueError('reference implementation unavailable')
        exec(compile(ast.Module(body=nodes,type_ignores=[]),'<reference-hotpaths>','exec'),module.__dict__)
    restore(names,'src/perfsage/trace_thread_names.py',{'recover_thread_names'})
    application_scope.recover_thread_names=trace_display_names.recover_thread_names=names.recover_thread_names
    restore(hypothesis_validation,'src/perfsage/vnext/hypothesis_validation.py',{'_supported','_assessment','validate'})
    engine.validate_hypotheses=hypothesis_validation.validate
    restore(impact_attribution,'src/perfsage/vnext/impact_attribution.py',{'build'})
    engine.build_impact_attribution=impact_attribution.build
    restore(engine,'src/perfsage/vnext/engine.py',{'write_json','render_run','_persist_run_analysis'})


def conclusions(result):
    """Compare all selected decisions, pairing and statistical projections."""
    keys=('observation_id','source_id','side','metric_kind','start_ns','end_ns','thread_id',
          'scope','count','analysis_depth','selection','hypotheses','validation_hypotheses',
          'comparison','causal_function','decision_ids')
    return dict(findings=[{key:row[key] for key in keys if key in row} for row in result['findings']],
                metrics=result['metrics'],groups=result['groups'],ledgers=result['ledgers'],
                hypothesis_validation=result.get('hypothesis_validation'),
                cross_frame_patterns=result.get('cross_frame_patterns'),
                impact_attribution=result.get('impact_attribution'))


def reference_evidence_hotpaths():
    """Restore only this iteration's query/reduction/storage implementations."""
    import inspect
    from perfsage import trace_pipeline_vnext as pipeline
    from perfsage.vnext import case_checkpoint,checkpoint_evidence
    source=inspect.getsource(pipeline._measure_competitors)
    source=source.replace('measured = _query_interval_batch(other_operator, deep_windows+runnable_windows, backend)',
        'measured = _query_interval_batch(other_operator, deep_windows, backend)')
    source=source.replace('runnable_values = measured[len(deep_windows):]',
        'runnable_values = _query_interval_batch(other_operator, runnable_windows, backend)')
    exec(compile(source,'<separate-state-batches>','exec'),pipeline.__dict__)
    tree=ast.parse(subprocess.check_output(['git','show',
        'HEAD:src/perfsage/vnext/case_checkpoint.py'],cwd=str(ROOT)).decode('utf8'))
    node=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='combine')
    namespace=dict(case_checkpoint.__dict__)
    exec(compile(ast.Module(body=[node],type_ignores=[]),'<materialized-receipts>','exec'),namespace)
    original=namespace['combine']
    def old_combine(receipts,manifest,excluded,*,finding_projector=None):
        parsed,facts,evidence,investigation=original(list(receipts),manifest,excluded)
        if finding_projector is not None:
            from dataclasses import replace
            rows=[finding_projector(row) for row in investigation.findings]
            facts=replace(facts,observations=rows);investigation=replace(investigation,findings=rows)
        return parsed,facts,evidence,investigation
    case_checkpoint.combine=old_combine
    checkpoint_evidence.encode=lambda checkpoint:checkpoint


def report_projection(run):
    html=(run/'report.html').read_text(encoding='utf8')
    marker='const REPORT_DATA = '
    offset=html.index(marker)+len(marker)
    return json.JSONDecoder().raw_decode(html[offset:])[0]


def equivalent(reference,semantic):
    # Compare the durable JSON contract: runtime tuples serialize as arrays.
    # Do not mistake a tuple/list representation change for an analysis change.
    semantic=json.loads(json.dumps(semantic,ensure_ascii=False))
    equality={key:reference[key]==value for key,value in semantic.items()}
    # New catalogs assign independent persistent problem UUIDs. They are not
    # analytical group IDs or hypothesis IDs, which remain compared exactly.
    def groups(rows):
        return [{key:value for key,value in row.items() if key not in ('problem_id','problem_revision_id')}
                for row in rows]
    equality['groups']=groups(reference['groups'])==groups(semantic['groups'])
    return equality


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target',action='append',required=True)
    parser.add_argument('--baseline',action='append',default=[])
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--workers',type=int,default=2)
    parser.add_argument('--reference',type=Path)
    parser.add_argument('--reference-hotpaths',action='store_true')
    parser.add_argument('--reference-evidence-hotpaths',action='store_true')
    parser.add_argument('--compare-only',action='store_true')
    parser.add_argument('--indexed-results',action='store_true',help='Exercise external result/report even for a small real cohort')
    parser.add_argument('--reference-population',action='store_true',help='Retain full case findings during reduction, for a controlled comparison')
    args=parser.parse_args()
    workspace=args.workspace.resolve()
    if args.compare_only:
        if not args.reference:parser.error('--compare-only requires --reference')
        measurement=engine.read_json(workspace/'measurement.json')
        reference_measurement=engine.read_json(args.reference.parent/'measurement.json')
        equality=equivalent(engine.read_json(args.reference),engine.read_json(workspace/'conclusions.json'))
        old=report_projection(Path(reference_measurement['run']));new=report_projection(Path(measurement['run']))
        report_equality={key:old.get(key)==new.get(key) for key in set(old)|set(new)}
        verified=dict(equal_fields=equality,report_equal_fields=report_equality,
                      excluded_catalog_identifiers=['problem_id','problem_revision_id'])
        engine.write_json(workspace/'verification.json',verified)
        print(json.dumps(verified,ensure_ascii=False))
        if not all(equality.values()) or not all(report_equality.values()):raise SystemExit('analysis output changed')
        return
    if workspace.exists():parser.error('use a new workspace; existing results are preserved')
    if args.reference_hotpaths:reference_hotpaths()
    if args.reference_evidence_hotpaths:reference_evidence_hotpaths()
    if args.reference_population:
        from perfsage.vnext.population_evidence import PopulationEvidence
        def full_add(self,row):self._views.append(row);return row
        PopulationEvidence.add=full_add
        PopulationEvidence.iter_expanded=lambda self:iter(self._views)
    if args.indexed_results:
        original_write=engine.write_json
        def indexed_write(path,value):
            if Path(path).name=='analysis.json':
                from perfsage.vnext.result_store import write_result
                return write_result(path,value)
            return original_write(path,value)
        engine.write_json=indexed_write
    start=perf_counter()
    run=engine.create_run(args.target,workspace,baseline=args.baseline,config_path=args.config,workers=args.workers)
    imported=perf_counter()-start
    import psutil
    stop=Event();peak=[0];root=psutil.Process()
    def sample_memory():
        while not stop.is_set():
            total=0
            for process in [root]+root.children(recursive=True):
                try:total+=process.memory_info().rss
                except (psutil.NoSuchProcess,psutil.AccessDenied):pass
            peak[0]=max(peak[0],total)
            stop.wait(.25)
    monitor=Thread(target=sample_memory,daemon=True);monitor.start()
    profile=cProfile.Profile();started=perf_counter()
    profile.enable()
    try:result=engine.analyze_run(run,workers=args.workers,backend='numpy')
    finally:
        profile.disable();stop.set();monitor.join(2)
    elapsed=perf_counter()-started
    stats=pstats.Stats(profile)
    hotspots=[]
    for (path,line,name), (primitive,calls,self_seconds,total_seconds,_) in sorted(
            stats.stats.items(),key=lambda row:-row[1][3]):
        if 'perfsage' not in path:continue
        hotspots.append(dict(file=path,line=line,function=name,calls=calls,
                             self_seconds=round(self_seconds,4),cumulative_seconds=round(total_seconds,4)))
        if len(hotspots)==25:break
    semantic=conclusions(result)
    engine.write_json(workspace/'conclusions.json',semantic)
    reference=engine.read_json(args.reference) if args.reference else None
    equality=equivalent(reference,semantic) if reference is not None else None
    report_equality=None
    if args.reference:
        reference_measurement=engine.read_json(args.reference.parent/'measurement.json')
        old=report_projection(Path(reference_measurement['run']));new=report_projection(run)
        report_equality={key:old.get(key)==new.get(key) for key in set(old)|set(new)}
    report=dict(run=str(run),reference_hotpaths=args.reference_hotpaths,indexed_results=args.indexed_results,reference_population=args.reference_population,
                import_seconds=round(imported,4),analysis_and_report_seconds=round(elapsed,4),
                status=result['status'],sampled_peak_tree_rss_bytes=peak[0],
                sources=len(result['sources']),findings=len(result['findings']),
                target_jank_findings=sum(row.get('side')=='target' and row.get('metric_kind')=='jank'
                                         for row in result['findings']),
                matched_targets=sum(bool((row.get('comparison') or {}).get('baseline_observation_id'))
                                    for row in result['findings'] if row.get('side')=='target'),
                equal_fields=equality,report_equal_fields=report_equality,hotspots=hotspots,
                excluded_catalog_identifiers=['problem_id','problem_revision_id'],
                caveats=['fresh task caches; OS file cache not cleared',
                         'parent process profiled in both runs; child CPU time not included in hotspots',
                         'elapsed includes parsing, investigation, validation and report publication'])
    engine.write_json(workspace/'measurement.json',report)
    print(json.dumps({key:value for key,value in report.items() if key!='hotspots'},ensure_ascii=False))
    if equality is not None and not all(equality.values()):raise SystemExit('analysis output changed')
    if report_equality is not None and not all(report_equality.values()):raise SystemExit('report projection changed')


if __name__=='__main__':main()
