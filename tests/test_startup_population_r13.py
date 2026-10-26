"""Author-owned raw OH occurrence regressions for OH launch population."""
from pathlib import Path
import hashlib,json,os
import pytest
from perfsage import native_unit
from test_native_parallel_1_sources_scopes import _execute,_source

@pytest.fixture(autouse=True)
def exact_candidate():
    library=Path(os.environ['PERFSAGE_NATIVE_LIBRARY']).resolve()
    build=json.loads(library.with_suffix(library.suffix+'.build.json').read_text('utf8'))
    assert hashlib.sha256(library.read_bytes()).hexdigest()==build['artifact_sha256']
    assert native_unit.implementation_identity()==dict(abi=1,artifact_sha256=build['artifact_sha256'])
    assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==s for p,s in build['sources'].items())

def trace(path,events):
    lines=[]
    for stamp,payload in sorted(events,key=lambda e:e[0]):
        lines.append(f'com.example.r13-200 (200) [000] .... {stamp:.9f}: print: {payload}\n')
    path.write_text(''.join(lines),encoding='utf8')
    return path

def span(start,end,name):return [(start,'B|200|H:'+name),(end,'E')]
def submission(at):return span(at,at+.01,'MarshRSTransactionData cmdCount: 1, transactionFlag:[200,1]')
def start(at):return span(at,at+.01,'JsUIAbility::OnStart')
def foreground(at):return span(at,at+.01,'JsUIAbility::OnForeground')
def owner(at,end,bundle='com.example.r13'):return span(at,end,'HandleLaunchAbility##'+bundle)

CASES=[
    ('distinct-unscoped-cycles',start(3.1)+submission(3.2)+foreground(4.1)+submission(4.2),['JsUIAbility::OnStart','JsUIAbility::OnForeground']),
    ('distinct-call-instances',owner(3.05,3.3)+start(3.1)+submission(3.2)+owner(4.05,4.3)+foreground(4.1)+submission(4.2),['JsUIAbility::OnStart','JsUIAbility::OnForeground']),
    ('different-component-calls',owner(3.05,3.3,'com.example.r13/AbilityA')+start(3.1)+submission(3.2)+owner(4.05,4.3,'com.example.r13/AbilityB')+foreground(4.1)+submission(4.2),['JsUIAbility::OnStart','JsUIAbility::OnForeground']),
    ('unique-same-call',owner(3.05,3.4)+start(3.1)+foreground(3.15)+submission(3.2),['JsUIAbility::OnStart']),
    ('same-typed-lifecycle-transaction',span(3.05,3.4,'UIAbilityThread::HandleAbilityTransaction##com.example.r13.MainAbility')+start(3.1)+foreground(3.15)+submission(3.2),['JsUIAbility::OnStart']),
    ('different-lifecycle-transactions',span(3.05,3.3,'UIAbilityThread::HandleAbilityTransaction##com.example.r13.MainAbility')+start(3.1)+submission(3.2)+span(4.05,4.3,'UIAbilityThread::HandleAbilityTransaction##com.example.r13.MainAbility')+foreground(4.1)+submission(4.2),['JsUIAbility::OnStart','JsUIAbility::OnForeground']),
    ('nested-start-call',span(3.1,3.2,'JsUIAbility::OnStart')+foreground(3.12)+submission(3.3),['JsUIAbility::OnStart']),
    ('foreground-only',foreground(3.1)+submission(3.2),['JsUIAbility::OnForeground']),
    ('same-name-no-call-identity',start(3.1)+foreground(3.12)+submission(3.2),['JsUIAbility::OnStart','JsUIAbility::OnForeground']),
    ('foreground-precedes-start',owner(3.05,3.4)+foreground(3.1)+start(3.15)+submission(3.2),['JsUIAbility::OnForeground','JsUIAbility::OnStart']),
    ('ambiguous-multiple-starts',owner(3.05,3.5)+start(3.1)+start(3.15)+foreground(3.2)+submission(3.3),['JsUIAbility::OnStart','JsUIAbility::OnStart','JsUIAbility::OnForeground']),
]

@pytest.mark.parametrize('name,events,expected',CASES,ids=[c[0] for c in CASES])
def test_lifecycle_occurrence_is_not_thread_identity(tmp_path,name,events,expected):
    path=trace(tmp_path/'r13-occurrences.ftrace',events+span(5.0,5.1,'tail'))
    before=path.read_bytes()
    source=_source('r13-occurrences',path,platform='openharmony',sha256=hashlib.sha256(before).hexdigest())
    result=_execute(tmp_path,[source],kind='startup',startup=dict(synthetic=False,stop_at_first_frame=True))
    rows=sorted(result['analysis']['startup_calculations']['startups'],key=lambda r:r['observation']['lifecycle_seed_ns'])
    assert [r['start_evidence'] for r in rows]==expected
    assert len({r['startup_id'] for r in rows})==len(expected)
    assert all(r['observation'].get('startup_type','unknown')=='unknown' for r in rows)
    assert all(r['first_frame_endpoint']['presentation_claim'] is False for r in rows)
    assert all(r['completion_evidence']=='not_observed' for r in rows)
    assert path.read_bytes()==before
