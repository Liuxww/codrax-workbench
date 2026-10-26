"""Prepared CABI assertions. No collection or native execution during writing."""
from contextlib import nullcontext
from pathlib import Path
import hashlib,importlib.util,json,os
import pytest
from perfsage import native_unit
from perfsage.vnext.native_execution import _reduce
from perfsage.vnext.native_checkpoints import _save_outcome

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('r13_sealed_author',HERE/'test_r13_startup_evidence.py')
author=importlib.util.module_from_spec(spec)
spec.loader.exec_module(author)

@pytest.fixture(autouse=True)
def exact_new_candidate():
    path=Path(os.environ['PERFSAGE_NATIVE_LIBRARY']).resolve()
    binding=json.loads(path.with_suffix(path.suffix+'.build.json').read_text('utf8'))
    assert hashlib.sha256(path.read_bytes()).hexdigest()==binding['artifact_sha256']
    sources={Path(p).name:(Path(p),digest) for p,digest in binding['sources'].items()}
    for name in ('unit_startup_observations.cpp','unit_startup_observations.h'):
        assert name in sources
        assert hashlib.sha256(sources[name][0].read_bytes()).hexdigest()==sources[name][1]
        # Source binding changes for the additive Harmony process merge budget;
        # the original R13 behavioral expectations and frozen outputs stay fixed.
        expected_sources={'unit_startup_observations.cpp':'476276e440b6a136dd86c7349f05d2f0998a6be307c266a73537a8e31afef233',
                         'unit_startup_observations.h':'faa6ce0bbe3b0c864459bc5007d73a3a6fe8b4e28fb5dcde4e971d84607a6ed3'}
        # Git may check this source out as CRLF on Windows. The build receipt
        # above binds the exact bytes; the pinned source binds LF-normalized text.
        normalized=sources[name][0].read_bytes().replace(b'\r\n',b'\n')
        assert hashlib.sha256(normalized).hexdigest()==expected_sources[name]
    population=sources['unit_population.cpp'][0].read_text('utf8')
    assert 'StartupEvidenceUnitCollector startup_evidence_units' in population
    assert 'auto startup_units=startup_evidence_units.view()' in population
    assert 'merge_startup_observations(startup_units,' in population

def rewrite(path,transform):
    lines=path.read_text('utf8').splitlines();lines=transform(lines)
    lines.sort(key=lambda line:float(line.split(' .... ',1)[1].split(':',1)[0]))
    path.write_text('\n'.join(lines)+'\n',encoding='utf8');return path

def row(outcome):return author.row_of(outcome)

@pytest.mark.parametrize('case',['wrong-async-pid','activation-at-end','outcome-at-exit'])
def test_ams_pid_and_instant_right_boundary(tmp_path,case):
    path=author.raw(tmp_path/'control.ftrace')
    control=native_unit.execute(author.request(tmp_path/'control',path))
    original=row(control)
    assert original['startup_evidence']['launch_measurement']['status']=='observed'
    activation=original['observation']['activation_ns']
    def changes(lines):
        if case=='wrong-async-pid':
            return [line.replace('S|1|launchingActivity','S|999|launchingActivity').replace('F|1|launchingActivity','F|999|launchingActivity') for line in lines]
        if case=='activation-at-end':
            stamp=f'{activation//1_000_000_000}.{activation%1_000_000_000:09d}'
            return [f'system_server-1 (1) [000] .... {stamp}: print: F|1|launchingActivity#7|0' if 'F|1|launchingActivity#7' in line else line for line in lines]
        return lines+['system_server-1 (1) [000] .... 2.110000000: sched_process_exit: comm=system_server pid=1 prio=120']
    # Keep the trace's display identity equal while changing only the evidence.
    modified=tmp_path/'negative'/'control.ftrace';modified.parent.mkdir()
    modified.write_bytes(path.read_bytes());rewrite(modified,changes)
    checked=row(native_unit.execute(author.request(tmp_path/'negative',modified)))
    assert checked['startup_evidence']['launch_measurement']['status']=='unknown'
    def behavior(value):
        # Moving the async end in chronological input necessarily shifts later
        # physical lines. Preserve all semantic fields, identities and times.
        if isinstance(value,dict):return {k:behavior(v) for k,v in value.items() if k not in ('source_line','end_line')}
        if isinstance(value,list):return [behavior(v) for v in value]
        return value
    for key in ('observation','first_frame_endpoint','start_ns','end_ns'):
        assert behavior(checked[key])==behavior(original[key]) if case=='activation-at-end' else checked[key]==original[key]

def test_premain_clipping_reaches_unit_and_global_without_rewriting_legacy(tmp_path):
    path=author.raw(tmp_path/'stages.ftrace')
    extra=[]
    for i in range(4):
        extra += [f'com.example.app-100 (100) [000] .... 1.{920000000+i*2000000:09d}: print: B|100|ActivityThreadMain',
                  f'com.example.app-100 (100) [000] .... 1.{921000000+i*2000000:09d}: print: E']
    rewrite(path,lambda lines:lines+extra)
    request=author.request(tmp_path,path);outcome=native_unit.execute(request);local=row(outcome)
    evidence=local['startup_evidence']
    assert len(evidence['pre_main']['entries'])==4
    assert evidence['pre_main']['complete'] is False and evidence['complete'] is False
    assert outcome['analysis']['startup_calculations']['startup_evidence_summary']['complete'] is False
    reference=_save_outcome(tmp_path/'checkpoints',request,outcome,nullcontext,lambda:False)
    reduced=_reduce(request['manifest'],[reference],request['analysis_fingerprint'],request['implementation'],kind='startup',cancelled=lambda:False)
    assert reduced['startup_evidence_summary']['complete'] is False
    assert reduced['startups'][0]['startup_evidence']==evidence
    assert reduced['startups'][0]['observation']==local['observation']
    assert reduced['startups'][0]['first_frame_endpoint']==local['first_frame_endpoint']

def test_8193_identical_receipts_do_not_consume_unique_population_limit(tmp_path):
    request=author.request(tmp_path,author.raw(tmp_path/'duplicate.ftrace'))
    outcome=native_unit.execute(request)
    reference=_save_outcome(tmp_path/'checkpoints',request,outcome,nullcontext,lambda:False)
    def reduce(refs):
        return _reduce(request['manifest'],refs,request['analysis_fingerprint'],request['implementation'],kind='startup',cancelled=lambda:False)
    single=reduce([reference]);replayed=reduce([reference]*8193)
    assert single['startup_evidence_summary']==replayed['startup_evidence_summary']
    assert single['startups']==replayed['startups']
    assert len(replayed['startups'])==1
    assert replayed['startup_evidence_summary']['retained']==1
