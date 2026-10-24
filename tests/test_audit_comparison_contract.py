"""An acceptance comparator must detect one-field business mutations."""
from copy import deepcopy
from pathlib import Path
import runpy

import pytest

SCRIPTS=Path(__file__).resolve().parents[1]/'scripts'
installed=runpy.run_path(str(SCRIPTS/'verify_workbench_installed.py'))
native=runpy.run_path(str(SCRIPTS/'verify_native_unit_production.py'))


@pytest.mark.parametrize('before,after',[(False,0),(1,1.0),(-0.0,0.0),
    (2**60,2**60+1),([1,2],[2,1]),({},dict(value=None))])
def test_native_comparator_retains_types_and_order(before,after):
    assert native['difference_summary'](dict(value=before),dict(value=after))['equivalent'] is False


@pytest.mark.parametrize('key,before,after',[
    ('duration_seconds',1,99),('unit_identity','old','new'),
    ('analysis_fingerprint','old','new'),('budget',10,11),
    ('start_ns',1,2),('end_ns',2,3),('denominator',10,11),
    ('unknown_extension',1,2),('value',False,0),('value',1,1.0),('value',-0.0,0.0),
])
def test_installed_comparator_does_not_drop_nested_business_fields(key,before,after):
    left=dict(result={key:before});right=dict(result={key:after})
    assert installed['semantic'](left)!=installed['semantic'](right)


def test_native_telemetry_exception_is_only_at_the_documented_root_path():
    compare=native['difference_summary']
    assert compare(dict(elapsed_ms=1),dict(elapsed_ms=2))['equivalent']
    assert not compare(dict(result=dict(elapsed_ms=1)),dict(result=dict(elapsed_ms=2)))['equivalent']


def test_installed_telemetry_exception_does_not_hide_fields_with_the_same_name():
    semantic=installed['semantic']
    assert semantic(dict(run_id='a',elapsed_ms=1))==semantic(dict(run_id='b',elapsed_ms=2))
    assert semantic(dict(result=dict(elapsed_ms=1)))!=semantic(dict(result=dict(elapsed_ms=2)))


@pytest.mark.parametrize('field',['root_cause','hypotheses','matches','budget_receipt','source_identities'])
def test_business_mutation_is_visible_to_both_comparators(field):
    left=dict(result={field:['original','second']});right=deepcopy(left)
    right['result'][field].reverse()
    assert not native['difference_summary'](left,right)['equivalent']
    assert installed['semantic'](left)!=installed['semantic'](right)


def test_group_identity_aliases_preserve_relationships_and_object_key_order():
    semantic=installed['semantic']
    a=dict(groups=[dict(problem_id='a'),dict(problem_id='b')],formal_groups=[dict(problem_id='b')])
    b=dict(formal_groups=[dict(problem_id='y')],groups=[dict(problem_id='x'),dict(problem_id='y')])
    assert semantic(a)==semantic(b)
    b['formal_groups'][0]['problem_id']='x'
    assert semantic(a)!=semantic(b)
    assert semantic(dict(extension=dict(problem_id='x')))!=semantic(dict(extension=dict(problem_id='y')))


def test_download_projection_retains_keys_http_viewers_and_numeric_types():
    compare=installed['download_business']
    assert compare(dict(path='/local/file',duration_seconds=1))==compare(dict(path='',duration_seconds=1))
    assert compare(dict(path=''))!=compare({})
    for key in ('trace_url','base_trace_url'):
        assert compare({key:'https://example.test/a'})!=compare({key:'https://example.test/b'})
    assert compare(dict(evidence_refs=['https://example.test/a']))!=compare(dict(evidence_refs=[]))
    assert compare(dict(value=1))!=compare(dict(value=True))
    assert compare(dict(value=0.0))!=compare(dict(value=-0.0))


def test_difference_paths_escape_json_pointer_tokens():
    row=native['difference_summary']({'a/b~c':1},{'a/b~c':2})['differences'][0]
    assert row['path']=='/a~1b~0c'


@pytest.mark.parametrize('number',[float('nan'),float('inf'),-float('inf')])
def test_nonfinite_values_cannot_pass_as_equivalent(number):
    assert not native['difference_summary'](dict(value=number),dict(value=number))['equivalent']
    with pytest.raises(ValueError):installed['semantic'](dict(value=number))
