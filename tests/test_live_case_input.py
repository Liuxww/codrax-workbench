from copy import deepcopy
import pytest
from perfsage.live_case_input import load_live_case
from perfsage.live_case_input import discover_live_cases


class Provider:
    def __init__(self):
        self.row={'app_name':'app','test_scene_name':'case','test_scene_trial_id':'trial'}
        self.catalog={s:[dict(self.row)] for s in ('target','baseline')}
        self.payload={s:{'frames':[dict(self.row)],'jank_frames':[], 'events':[], 'trace_metadata':[]}
                      for s in ('target','baseline')}
        self.calls=[]
    def load_operation_catalog(self): return deepcopy(self.catalog)
    def load_test_case_batch(self,**kwargs): self.calls.append(kwargs); return deepcopy(self.payload)


def test_loads_only_explicit_case_and_trial_ids():
    provider=Provider()
    provider.catalog['target'].append(dict(provider.row,test_scene_name='other',test_scene_trial_id='other'))
    output=load_live_case(provider,'app','case')
    assert len(output['target']['operations'])==1
    assert provider.calls==[dict(app_name='app',test_scene_name='case',target_trial_ids=['trial'],baseline_trial_ids=['trial'])]


@pytest.mark.parametrize('field,value',[('app_name','other'),('test_scene_name','other'),('test_scene_trial_id','other')])
def test_wrong_scope_cannot_supply_requested_frames(field,value):
    provider=Provider();provider.payload['target']['frames'][0][field]=value
    with pytest.raises(ValueError,match='target.frames is empty'):load_live_case(provider,'app','case')


def test_redundant_rows_and_mixed_events_are_filtered_by_perfsage():
    provider=Provider()
    events=[dict(provider.row,status=status,type=kind,timestamp=i) for i,(status,kind) in enumerate([
        ('input','click'),('resume',None),('input','swipe'),('pause',None)])]
    provider.payload['target']['events']=events+[dict(provider.row,test_scene_trial_id='other',status='stop')]
    provider.payload['target']['frames'].append(dict(provider.row,app_name='other'))
    output=load_live_case(provider,'app','case')
    assert output['target']['events']==events
    assert len(output['target']['frames'])==1
    assert 'type' not in provider.calls[0]


def test_missing_owner_is_not_silently_discarded():
    provider=Provider();provider.payload['target']['events']=[{'status':'resume'}]
    with pytest.raises(ValueError,match='events.*app_name missing'):load_live_case(provider,'app','case')


def test_missing_table_not_replaced_with_empty():
    provider=Provider();del provider.payload['target']['events']
    with pytest.raises(ValueError,match='target.events missing'):load_live_case(provider,'app','case')


def test_single_dataset_does_not_require_baseline():
    provider=Provider();del provider.catalog['baseline'];del provider.payload['baseline']
    assert load_live_case(provider,'app','case','optimization')['baseline']=={}
    assert provider.calls[0]['baseline_trial_ids']==[]


def test_missing_selected_case_fails_before_batch_query():
    provider=Provider()
    with pytest.raises(ValueError,match='no operations'):load_live_case(provider,'app','missing')
    assert provider.calls==[]


def test_discovery_all_apps_cases_without_loading_frames():
    provider=Provider()
    provider.catalog['target'] += [dict(provider.row,app_name='second'),dict(provider.row,test_scene_name='other')]
    found=discover_live_cases(provider)
    assert len(found)==3 and provider.calls==[]
    assert len(discover_live_cases(provider,app_name='app'))==2
    assert len(discover_live_cases(provider,test_scene_name='case'))==2
    app,case,catalog=found[0]
    def forbidden(): raise AssertionError('must reuse catalog')
    provider.load_operation_catalog=forbidden
    load_live_case(provider,app,case,catalog=catalog)
