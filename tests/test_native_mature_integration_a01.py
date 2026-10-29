"""A01 integration-only tests; production execute/save/reduce, no fallback."""
import copy
from contextlib import nullcontext
import pytest
from perfsage import native_unit
from perfsage.vnext.native_checkpoints import _save_outcome
from test_native_operation_detail_demand import scoped_request as request


def reduced(tmp_path, requests):
    references=[]
    for index,value in enumerate(requests):
        outcome=native_unit.execute(value)
        references.append(_save_outcome(tmp_path/('receipt-'+str(index)),value,outcome,nullcontext,lambda:False))
    sources=[source for value in requests for source in value['manifest']['sources']]
    frozen=dict(manifest=dict(requests[0]['manifest'],sources=sources),kind='trace',
        analysis_fingerprint=requests[0]['analysis_fingerprint'],implementation=native_unit.implementation_identity())
    return native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=references,frozen_input=frozen))


def test_global_rejects_same_source_owned_by_different_units(tmp_path):
    first=request(tmp_path)
    second=copy.deepcopy(first);second['unit_identity']='u02-second-unit'
    with pytest.raises(native_unit.NativeUnitRejected,match='source.*unit|unit.*source'):
        reduced(tmp_path,[first,second])


@pytest.mark.parametrize('shape',['empty_array','null','scalar'])
def test_explicit_malformed_comparison_wrapper_is_rejected(tmp_path,shape):
    value=request(tmp_path)
    value['manifest']['manifest']={'empty_array':[],'null':None,'scalar':'invalid'}[shape]
    with pytest.raises(native_unit.NativeUnitRejected,match='comparison manifest must be an object'):
        native_unit.execute(value)


def test_direct_and_wrapped_manifest_preserve_completed_report_cards(tmp_path):
    from perfsage.vnext.frame_card_records import prepare
    value=request(tmp_path)
    value.update(final_frame_results=True,frame_cards_only=True,output_profile='report')
    wrapped=copy.deepcopy(value)
    wrapped['manifest']['manifest']=copy.deepcopy(value['manifest'])
    direct=prepare(native_unit.execute(value),value['manifest'])['analysis']
    nested=prepare(native_unit.execute(wrapped),value['manifest'])['analysis']
    assert direct==nested
