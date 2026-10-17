"""Target-driven pruning must not turn unknown data into healthy evidence."""
import re
import pytest
from perfsage.vnext import engine


def normal(path):
    text=path.read_text(encoding='utf-8')
    text=re.sub(r'1\.(\d{6}):',lambda m:'1.%06d:'%(int(m.group(1))//1000),text)
    path.write_text(text,encoding='utf-8')


def source(identity,side):
    return dict(source_id=identity,side=side,path='/'+side+'/case_1/hitrace/'+identity+'.ftrace',status='observed')


def scope(identity,side,index,start,end):
    return dict(source_id=identity,side=side,test_case_name='case',test_case_execution_id='1',
                operation_index=index,operation_name='scroll',start_us=start,end_us=end,time_domain='trace')




def test_partial_baseline_policy_checkpoint_is_not_reused(monkeypatch):
    from perfsage.vnext import target_admission
    manifest=dict(sources=[],metrics=[])
    current=engine._analysis_fingerprint(manifest,'python')
    monkeypatch.setattr(target_admission,'VERSION','target-demand/1')
    assert engine._analysis_fingerprint(manifest,'python')!=current








def test_normal_baseline_operation_pair_requires_exact_clock_alignment():
    from perfsage.vnext.frame_comparison_scope import operation_source_pairs
    offset=1700000000000000
    scope=dict(source_id='b',side='baseline',test_case_name='case',test_case_execution_id='1',
        operation_index=1,operation_name='open',start_us=offset+10,end_us=offset+20,time_domain='unix')
    target=dict(source_id='t',side='target',metric_kind='jank',scope=scope)
    baseline=source('b','baseline')
    baseline['clock_alignment']=dict(status='aligned',offset_ns=offset*1000,uncertainty_ns=0)
    pairs=operation_source_pairs([baseline],[scope],[target])
    assert len(pairs)==1
    assert pairs[0]['baseline_scope']['operation_start_us']==10
    assert pairs[0]['baseline_scope']['operation_end_us']==20
    baseline['clock_alignment']['uncertainty_ns']=1000
    assert not operation_source_pairs([baseline],[scope],[target])
