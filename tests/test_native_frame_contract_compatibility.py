"""Mixed native units must use the same top-level correspondence contract."""
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _reduce
from test_native_frame_matching_m02 import run_raw


@pytest.fixture(scope='module', autouse=True)
def current_candidate():
    candidate=Path(os.environ['PERFSAGE_NATIVE_LIBRARY'])
    build=json.loads(candidate.with_suffix(candidate.suffix+'.build.json').read_text('utf8'))
    assert hashlib.sha256(candidate.read_bytes()).hexdigest()==build['artifact_sha256']
    assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in build['sources'].items())


def units(tmp_path, monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'markers.sqlite'))
    populations=[
        [('unpaired-target','target',[(41,1.,.08,('BusinessPaint',))])],
        [('normal-target','target',[(42,1.,.005,('BusinessPaint',))])],
        [('paired-target','target',[(43,1.,.08,('BusinessPaint',))]),
         ('paired-baseline','baseline',[(901,1.,.01,('BusinessPaint',))])],
    ]
    produced=[]
    for index,population in enumerate(populations):
        folder=tmp_path/str(index);folder.mkdir()
        produced.append(run_raw(folder,population,save=True))
    manifest=copy.deepcopy(produced[0][3])
    manifest['sources']=[source for item in produced for source in item[3]['sources']]
    return produced,manifest


@pytest.mark.parametrize('reverse',[False,True])
def test_no_baseline_empty_and_paired_units_reduce_together(tmp_path,monkeypatch,reverse):
    produced,manifest=units(tmp_path,monkeypatch)
    assert {p[2]['algorithm'] for p in produced}=={'exact_operation_frame_correspondence/5-no-gate'}
    assert produced[0][2]['counts']['unmatched']==1
    assert produced[1][2]['target_jank_frames']==0
    references=[p[4] for p in produced]
    if reverse:references.reverse()
    result=_reduce(manifest,references,'m02-fingerprint',native_unit.implementation_identity(),cancelled=lambda:False)
    contract=result['comparison_contract']['frame_matching']
    assert contract['algorithm']=='exact_operation_frame_correspondence/5-no-gate'
    expected={row['target_observation_id']:row for p in produced for row in p[2]['rows']}
    actual={row['target_observation_id']:row for row in contract['rows']}
    assert actual.keys()==expected.keys()
    # Global output deliberately references unit audit assets rather than
    # copying their optional audit fields. Check the correspondence decisions.
    for identity,row in expected.items():
        for field in ('status','reason','baseline_observation_id','quality',
                      'confidence','equivalent_baseline_frame_keys'):
            assert actual[identity].get(field)==row.get(field)
    assert contract['counts']=={key:sum(p[2]['counts'][key] for p in produced)
        for key in contract['counts']}
    assert contract['target_jank_frames']==sum(p[2]['target_jank_frames'] for p in produced)


@pytest.mark.parametrize('algorithm',['dual_route_frame_correspondence/1','incompatible-test/99'])
def test_real_algorithm_mismatch_is_still_rejected(tmp_path,monkeypatch,algorithm):
    produced,manifest=units(tmp_path,monkeypatch)
    outcome=copy.deepcopy(produced[0][0])
    outcome['analysis']['comparison_contract']['frame_matching']['algorithm']=algorithm
    # Create an explicitly synthetic, integrity-valid saved unit. Production
    # assets are never rewritten to bypass algorithm compatibility checks.
    reference=produced[0][4]
    request_path=Path(reference['path'])
    request_path.write_text(json.dumps(outcome,separators=(',',':')),encoding='utf8')
    reference=dict(reference,sha256=hashlib.sha256(request_path.read_bytes()).hexdigest(),bytes=request_path.stat().st_size)
    with pytest.raises(native_unit.NativeUnitRejected,match='incompatible frame correspondence algorithms across units'):
        _reduce(manifest,[reference]+[p[4] for p in produced[1:]],'m02-fingerprint',
            native_unit.implementation_identity(),cancelled=lambda:False)
