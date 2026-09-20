from perfsage.system_perspectives import collect_system_observations, compare_system_observations
from perfsage.provider_v2 import ProviderSession
from examples.full_analysis_provider import FullAnalysisProvider


def test_real_provider_conversions_preserve_coverage_and_units():
    provider=FullAnalysisProvider(); session=ProviderSession(provider)
    case=session.load_case(provider.scenarios[0][1],mode='difference')
    observations=collect_system_observations(case,session)
    views={v['kind']:v for v in compare_system_observations(observations)}
    assert views['io']['coverage']=={'target':37,'baseline':8}
    assert views['caller']['entries'][0]['target']>=16  # us -> ms
    assert views['priority']['entries']
    assert 0<views['supply']['entries'][0]['target']<=1
    assert all('raw_value' not in o and 'io_file_data' not in o for o in observations)


def test_supply_weighted_missing_not_zero_and_duplicates_not_added():
    rows=[]
    for side,key,value,weight in [('target','a',.5,10),('target','b',1,30),('baseline','c',1,20)]:
        rows.append(dict(side=side,frame_key=key,available=['supply'],values=[dict(kind='supply',name='main',value=value,weight=weight)]))
    rows[0]['available'].append('io'); rows[0]['values'].append(dict(kind='io',name='db',value=4,weight=1))
    views={v['kind']:v for v in compare_system_observations(rows+[rows[0]])}
    assert views['supply']['entries'][0]['target']==.875
    assert views['io']['entries'][0]['baseline'] is None
    assert views['io']['entries'][0]['delta'] is None
    assert views['io']['coverage']['target']==1


def test_empty_conversion_is_known_empty_not_missing():
    provider=FullAnalysisProvider(); session=ProviderSession(provider)
    case=session.load_case(provider.scenarios[0][1],mode='difference')
    for row in case['baseline']['jank_frames']: row['io_file_data']=[]
    views={v['kind']:v for v in compare_system_observations(collect_system_observations(case,session))}
    assert views['io']['entries'][0]['baseline']==0
    assert views['io']['entries'][0]['delta']>0


def test_single_pass_aggregation_keeps_absent_name_as_zero_when_side_is_covered():
    rows=[
        dict(side='target',frame_key='t',available=['io'],values=[dict(kind='io',name='new.db',value=3,weight=1)]),
        dict(side='baseline',frame_key='b',available=['io'],values=[]),
    ]
    entry={v['kind']:v for v in compare_system_observations(rows)}['io']['entries'][0]
    assert entry['target']==3 and entry['baseline']==0 and entry['delta']==3
