from copy import deepcopy
import hashlib

import pytest

from perfsage.vnext.native_supplementary_projection import append_native_supplementary


def finding():
    return dict(observation_id='frame-1',thread_id=100,start_ns=0,end_ns=100_000_000,
        hypotheses=[dict(mechanism='cpu_supply',status='supported'),
            dict(id='decision-json',mechanism='json_parse',status='supported',supplementary=True,
                 impact_ns=20_000_000,evidence=dict(markers=[dict(name='JSON.parse',thread_id=100,
                    start_ns=10_000_000,end_ns=30_000_000)])),
            dict(id='decision-gc',mechanism='gc_execution',status='supported',supplementary=True,
                 impact_ns=8_000_000,evidence={})])


def primary():
    return dict(root_cause='供给不足',root_cause_id='cpu_supply',rank=1,evidence='原始依据')




@pytest.mark.parametrize('status',['insufficient','not_checked','counterevidence','not_applicable','candidate'])
def test_non_supported_verdict_does_not_become_confirmed(status):
    raw=finding();raw['hypotheses'][1]['status']=status;raw['hypotheses'][2]['status']=status
    first=dict(primary(),root_cause='原因未明确',root_cause_id='unknown')
    assert append_native_supplementary([first],raw)==[first]


def test_public_registry_labels_duplicates_and_llm_candidates():
    raw=finding()
    raw['hypotheses']+=[deepcopy(raw['hypotheses'][1]),
        dict(mechanism='oh_ui_layout_execution',status='supported',supplementary=True,
             impact_ns=5_000_000),
        dict(mechanism='shader_compile',status='supported',source='llm',supplementary=True,
             impact_ns=30_000_000)]
    rows=append_native_supplementary([primary()],raw)
    assert [row['root_cause_id'] for row in rows].count('json_parse')==1
    assert not any(row['root_cause_id']=='shader_compile' for row in rows)
    assert next(row for row in rows if row['root_cause_id']=='oh_ui_layout_execution')['root_cause']!='原因待确认'


