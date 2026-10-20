"""Admission/generation contracts only; mocks do not certify native results."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT=Path(__file__).resolve().parents[1]


def module(path=None):
    path=path or ROOT/'scripts/workbench_benchmark.py'
    spec=importlib.util.spec_from_file_location('paired_input_staged',path)
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value


def generated(b,workspace,monkeypatch,baseline_count):
    """Observe exact worker specs; no process, native call or simulated findings."""
    specs=[]
    def candidate(_):return dict(library='explicit-not-loaded.dll',artifact_sha256='a'*64)
    class Child:
        returncode=0
        def __init__(self,argv,**options):
            spec=json.loads(Path(argv[-1]).read_text(encoding='utf-8'));specs.append(spec)
            (Path(spec['root'])/'trial.json').write_text(json.dumps(dict(status='passed',phases=[])),encoding='utf-8')
        def poll(self):return 0
        def wait(self):return 0
    monkeypatch.setattr(b,'__file__',str(ROOT/'scripts/workbench_benchmark.py'))
    monkeypatch.setattr(b,'_candidate_binding',candidate)
    monkeypatch.setattr(b,'_environment',lambda:{})
    monkeypatch.setattr(b,'subprocess',SimpleNamespace(Popen=Child))
    options={} if baseline_count is None else dict(baseline_trace_files=baseline_count)
    report=b.run_native_benchmark(workspace,workspace.parent/(workspace.name+'.json'),native_library='not-loaded',
        sizes=(1,),trace_files=2,repeats=2,**options)
    assert report['status']=='passed'  # fake process transport only, not analysis.
    return specs,report


def test_default_worker_specs_keep_original_fields_files_and_no_baseline_kwargs(tmp_path,monkeypatch):
    b=module();specs,report=generated(b,tmp_path/'default',monkeypatch,None)
    assert len(specs)==2 and report['workload']==dict(frame_sizes=[1],trace_files=2,repeats=2)
    for spec in specs:
        assert set(spec)=={'root','inputs','frames','configuration','candidate_sha256'}
        assert 'baseline_inputs' not in spec and 'source_bindings' not in spec
        for variant,path in enumerate(spec['inputs']):
            assert Path(path).parent.name=='inputs-1'
            assert Path(path).name=='capture-%d.ftrace'%variant
            assert Path(path).read_bytes()==b.synthetic_trace(1,variant)
    assert all('baseline_inputs' not in row for row in report['measurements'])


def test_opt_in_spec_registers_four_independent_sources_and_two_legal_bilateral_case_groups(tmp_path,monkeypatch):
    from perfsage.vnext.source_bindings import validate_bindings
    from perfsage.vnext.case_identity import from_trace_path
    from perfsage.vnext.case_batches import source_batches
    b=module();specs,report=generated(b,tmp_path/'paired',monkeypatch,2)
    assert len(specs)==2 and report['workload']['baseline_trace_files']==2
    for spec in specs:
        paths=spec['inputs']+spec['baseline_inputs'];bindings=spec['source_bindings']
        assert len(paths)==4 and len(set(paths))==4
        validate_bindings(bindings,[str(Path(path).resolve()) for path in paths])
        sources=[]
        for side,inputs in (('target',spec['inputs']),('baseline',spec['baseline_inputs'])):
            assert len(inputs)==2
            for path in inputs:
                row=bindings[str(Path(path).resolve())]
                assert row['side']==side and row['sha256']==b._sha(path)
                identity=from_trace_path(path);assert identity['test_case_name']=='benchmark'
                sources.append(dict(row,path=path,format='systrace',status='observed',**identity))
        groups=source_batches(sources,[])
        assert len(groups)==2 and all(len(group['sources'])==2 for group in groups)
        assert all({row['side'] for row in group['sources']}=={'target','baseline'} for group in groups)
    assert all(len(row['baseline_inputs'])==2 for row in report['measurements'])


@pytest.mark.parametrize('optional',({}, {'baseline_inputs':['baseline.ftrace']},
    {'source_bindings':{'test':'opaque passthrough'}},
    {'baseline_inputs':['baseline.ftrace'],'source_bindings':{'test':'opaque passthrough'}}))
def test_worker_passes_only_present_admission_fields_to_existing_engine_interface(tmp_path,monkeypatch,optional):
    from perfsage import native_unit
    from perfsage.vnext import engine
    class StopAfterAdmission(Exception):pass
    calls=[];b=module()
    def create(*args,**kwargs):calls.append((args,kwargs));raise StopAfterAdmission()
    monkeypatch.setattr(native_unit,'implementation_identity',lambda:dict(abi=1,artifact_sha256='a'*64))
    monkeypatch.setattr(engine,'create_run',create)
    spec=dict(root=str(tmp_path),inputs=['target.ftrace'],frames=1,configuration={'opaque':True},candidate_sha256='a'*64,**optional)
    path=tmp_path/'spec.json';path.write_text(json.dumps(spec),encoding='utf-8')
    with pytest.raises(StopAfterAdmission):b._run_native_trial(path)
    args,kwargs=calls[0]
    assert args==(['target.ftrace'],tmp_path/'workspace')
    expected=dict(run_id='native-baseline',analysis_config={'opaque':True})
    if 'baseline_inputs' in optional:expected['baseline']=optional['baseline_inputs']
    if 'source_bindings' in optional:expected['source_bindings']=optional['source_bindings']
    assert kwargs==expected


@pytest.mark.parametrize('value',(-1,True,1.5))
def test_invalid_baseline_count_rejected_before_candidate_load(tmp_path,value):
    with pytest.raises(ValueError,match='baseline_trace_files'):
        module().run_native_benchmark(tmp_path/'empty',tmp_path/'report.json',native_library='never-loaded',
            sizes=(1,),repeats=2,baseline_trace_files=value)


def _actual_paired_metric_observation(b, metrics, tmp_path):
    """Execute the exact worker observation/check AST only, never native analysis."""
    import ast
    import inspect
    worker=ast.parse(inspect.getsource(b._run_native_trial)).body[0]
    branches=[node for node in ast.walk(worker) if isinstance(node,ast.If)
        and ast.unparse(node.test)=="spec.get('baseline_inputs')"]
    observation=next(node for node in branches if "metrics = value.get('metrics')" in ast.unparse(node))
    checks=next(node for node in branches if "result['checks']['metrics']" in ast.unparse(node))
    metric_check=checks.body[0]
    path=tmp_path/'baseline.ftrace';path.write_bytes(b'local metric observation only')
    namespace=dict(spec=dict(inputs=['target.ftrace'],baseline_inputs=[str(path)],frames=1),
        value=dict(metrics=metrics),row={},Path=Path)
    exec(compile(ast.Module(body=observation.body,type_ignores=[]),'actual-worker-paired-observation','exec'),namespace)
    namespace['result']=dict(phases=[namespace['row']]*4,checks={})
    exec(compile(ast.Module(body=[metric_check],type_ignores=[]),'actual-worker-paired-check','exec'),namespace)
    return namespace['row'],namespace['result']['checks']['metrics']


@pytest.mark.parametrize('unknown',({}, {'side':None}, {'side':'invalid'}, {'side':[]}))
def test_missing_null_illegal_side_never_becomes_target(tmp_path,unknown):
    row,passed=_actual_paired_metric_observation(module(),[unknown,{'side':'baseline'}],tmp_path)
    assert row['target_observed_metrics']==0 and row['baseline_observed_metrics']==1
    assert row['unknown_side_metrics']==1 and passed is False


@pytest.mark.parametrize('extra',({}, {'side':None}, {'side':'other'}))
def test_complete_side_counts_plus_extra_unknown_still_fail(tmp_path,extra):
    row,passed=_actual_paired_metric_observation(module(),[{'side':'target'},{'side':'baseline'},extra],tmp_path)
    assert row['target_observed_metrics']==row['baseline_observed_metrics']==1
    assert row['unknown_side_metrics']==1 and passed is False


def test_explicit_sides_pass_without_redefining_target_metric_counts(tmp_path):
    row,passed=_actual_paired_metric_observation(module(),[{'side':'target'},{'side':'baseline'}],tmp_path)
    assert row['target_observed_metrics']==row['baseline_observed_metrics']==1
    assert row['unknown_side_metrics']==0 and passed is True


@pytest.mark.parametrize('metrics',(None,{},'invalid',(),[None],[1]))
def test_invalid_paired_metric_container_or_rows_fail_explicitly(tmp_path,metrics):
    with pytest.raises(ValueError,match='paired benchmark metrics must be an array of objects'):
        _actual_paired_metric_observation(module(),metrics,tmp_path)
