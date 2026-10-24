import json
import pytest

from perfsage.workbench.assistant import plan
from perfsage.workbench.assistant_actions import resource_context
from perfsage.workbench.shared_directories import configure
from perfsage.workbench.storage import Store


def roots(tmp_path,labels):
    store=Store(tmp_path/'workspace').initialize()
    configure(store,[dict(id='root-%02d'%i,label=label,path=str(tmp_path/'mount'/str(i)))
                     for i,label in enumerate(labels)])
    return store


@pytest.mark.parametrize('selector',['1.0.0.2','lab1.0.0.2'])
def test_prefixed_source_label_accepts_literal_ip_without_exposing_mount_path(tmp_path,selector):
    store=roots(tmp_path,['lab1.0.0.2'])
    message='帮我分析'+selector+'服务器的case_001的丢帧问题'
    context=resource_context(store,message=message)
    result=plan({},message,context=context)
    assert result['plan']['action']=='import_directory'
    assert result['plan']['parameters']==dict(root_id='mounted-root-00',relative_path='case_001',
                                             side='target',analysis_kind='trace')
    assert str(tmp_path) not in json.dumps(context)


def test_two_registered_labels_with_same_host_require_full_source_name(tmp_path):
    store=roots(tmp_path,['target1.0.0.2','baseline1.0.0.2'])
    message='分析1.0.0.2服务器的case_001的丢帧问题'
    context=resource_context(store,message=message)
    assert len(context['roots'])==2
    assert plan({},message,context=context)['plan']['action']=='chat'
    message='分析target1.0.0.2服务器的case_001的丢帧问题'
    result=plan({},message,context=resource_context(store,message=message))
    assert result['plan']['parameters']['root_id']=='mounted-root-00'


def test_explicit_source_beyond_recent_context_limit_is_retained(tmp_path):
    store=roots(tmp_path,['lab-%02d'%i for i in range(35)])
    message='帮我分析lab-34服务器的case_001的丢帧问题'
    context=resource_context(store,message=message)
    assert len(context['roots'])==30 and context['limits']['roots']==30
    assert plan({},message,context=context)['plan']['parameters']['root_id']=='mounted-root-34'


@pytest.mark.parametrize('label,message',[
    ('lab服务器','帮我分析lab服务器的case_001的丢帧问题'),
    ('lab服务器','帮我分析lab服务器上的case_001的丢帧问题'),
    ('lab服务器','帮我分析lab服务器中的case_001的丢帧问题'),
])
def test_registered_name_with_server_suffix_needs_no_repeated_word(tmp_path,label,message):
    store=roots(tmp_path,[label])
    result=plan({},message,context=resource_context(store,message=message))
    assert result['plan']['action']=='import_directory'
    assert result['plan']['parameters']['relative_path']=='case_001'


def test_invalid_ip_is_not_an_alias(tmp_path):
    store=roots(tmp_path,['lab999.0.0.2'])
    message='分析999.0.0.2服务器的case_001的丢帧问题'
    context=resource_context(store,message=message)
    assert not context['roots'][0].get('aliases')
    assert plan({},message,context=context)['plan']['action']=='chat'


def test_disabled_registered_root_does_not_supply_a_host_alias(tmp_path):
    store=roots(tmp_path,['lab1.0.0.2'])
    configure(store,[])
    message='分析1.0.0.2服务器的case_001的丢帧问题'
    context=resource_context(store,message=message)
    assert context['roots']==[]
    assert plan({},message,context=context)['plan']['action']=='chat'
