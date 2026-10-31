from contextlib import nullcontext
from threading import Barrier,Lock
import copy
import json
import time
import pytest
from perfsage import native_unit
from perfsage.vnext import version_summary
from perfsage.vnext import operation_agent_summary as ops
from perfsage.vnext.operation_count_projection import operation_comparison
from test_version_agent_summary import sample


class Records:
    def __init__(self,deltas):
        self.rows=[]
        for i,delta in enumerate(deltas):
            for side,count in [('target',max(delta,0)+1),('baseline',max(-delta,0)+1)]:
                self.rows.append(dict(observation_id=side+'-'+str(i),source_id='source-'+side,side=side,
                    metric_kind='jank',count=count,start_ns=i*1000,end_ns=i*1000+500,thread_id=1,
                    scope=dict(application='App',test_case_name='Case',operation_name='Op'+str(i)),
                    frame_card=dict(target=dict(analysis_results=[dict(root_cause='原因未明确',status='insufficient',evidence='saved fact')]))))
    def summary_records(self):yield from self.rows


def setup(tmp_path,deltas,executables=3):
    context,result=sample(tmp_path);records=Records(deltas);result['findings']=records
    target=sum(row['count'] for row in records.rows if row['side']=='target')
    baseline=sum(row['count'] for row in records.rows if row['side']=='baseline')
    result['overview']['version_comparison'].update(target_frame_count=target,baseline_frame_count=baseline)
    result['overview']['operation_comparison']=operation_comparison(records.rows,target,baseline)
    entries=[]
    for i in range(executables):
        path=tmp_path/('agent'+str(i));path.write_text('fake configured executable '+str(i))
        entries.append(dict(id='agent'+str(i),path=str(path)))
    context.manifest['config']['codrax']['executables']=entries
    return context,result


def transport(monkeypatch,*,failure=None,barrier=None):
    calls=[];guard=Lock();state=dict(active=0,peak=0)
    def invoke(endpoint,directory,packet,*args,**kwargs):
        kind=packet['analysis_task'];operation=packet.get('operation',{}).get('atom_scene_operation')
        with guard:
            calls.append((kind,operation,endpoint['id']));state['active']+=1;state['peak']=max(state['peak'],state['active'])
        try:
            if barrier:barrier.wait(5)
            time.sleep(.01)
            if failure and operation==failure:raise RuntimeError('/srv/private/failed.log')
            if operation:
                records=[json.loads(line) for line in open(packet['evidence_path'],encoding='utf-8')]
                assert records[0]['operation']['atom_scene_operation']==operation
                assert all(row['operation']==operation for row in records[1:])
                args=kwargs['argument_builder'](endpoint,packet,directory/'report.html',directory/'report.md',directory/'request.json')
                assert args[args.index('--mode')+1]=='code' and '--htrace' not in args
            html=directory/'report.html';markdown=directory/'report.md'
            html.write_text('<h1>回答</h1><p>'+(operation or 'Overall')+' saved-evidence comparison.</p>','utf-8')
            markdown.write_text('Saved evidence comparison.','utf-8')
            from perfsage.vnext.importer import digest
            return dict(html_path=str(html),markdown_path=str(markdown),html_sha256=digest(html),markdown_sha256=digest(markdown))
        finally:
            with guard:state['active']-=1
    monkeypatch.setattr(ops,'invoke_report',invoke);monkeypatch.setattr(version_summary,'invoke_report',invoke)
    return calls,state


@pytest.mark.parametrize('deltas,expected',[
    ([9,8,7,6,5,4,0,-1],5),([3,2,1,0,-1],3),([0,-1],0)])
def test_each_summary_is_an_independent_call_with_replay(tmp_path,monkeypatch,deltas,expected):
    context,result=setup(tmp_path,deltas);original=copy.deepcopy(result['overview'])
    calls,state=transport(monkeypatch)
    output=ops.add_summaries(context,result)
    assert len(calls)==expected+1
    assert len([call for call in calls if call[0]=='version_jank_summary'])==1
    assert len([call for call in calls if call[0]=='operation_degradation_comparison'])==expected
    rows=output['overview']['operation_comparison']['rows']
    assert len([r for r in rows if r.get('agent_analysis',{}).get('status')=='succeeded'])==expected
    assert all('agent_analysis' not in r for r in rows if r['frame_count_delta']<=0)
    assert result['overview']==original
    assert ops.add_summaries(context,output)['overview']==output['overview']
    assert len(calls)==expected+1


def test_multiple_executables_receive_different_calls_concurrently(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[6,5,4,3,2,1],3)
    calls,state=transport(monkeypatch,barrier=Barrier(3))
    ops.add_summaries(context,result)
    assert len(calls)==6 and state['peak']>=3
    assignment={operation:endpoint for kind,operation,endpoint in calls}
    assert assignment[None]=='agent0'
    assert [assignment['Op'+str(i)] for i in range(5)]==['agent1','agent2','agent0','agent1','agent2']


def test_failed_operation_does_not_affect_other_results_or_retry(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[3,2,1])
    calls,_=transport(monkeypatch,failure='Op1')
    output=ops.add_summaries(context,result)
    assert output['overview']['agent_version_summary']['status']=='succeeded'
    analyses=[r['agent_analysis'] for r in output['overview']['operation_comparison']['rows']]
    assert [a['status'] for a in analyses]==['succeeded','failed','succeeded']
    assert analyses[1]==dict(status='failed',rank=2)
    ops.add_summaries(context,output);assert len(calls)==4


def test_cancelled_independent_operation_stops_publication(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[3])
    transport(monkeypatch)
    def cancel(*args,**kwargs):raise native_unit.NativeUnitCancelled('cancelled')
    monkeypatch.setattr(ops,'invoke_report',cancel)
    with pytest.raises(native_unit.NativeUnitCancelled):ops.add_summaries(context,result)


def test_tampered_saved_operation_is_rejected_without_extra_call(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[3]);calls,_=transport(monkeypatch)
    output=ops.add_summaries(context,result)
    marker=next((context.run/'operation-summaries').rglob('completed.json'))
    saved=json.loads(marker.read_text('utf-8'));report=saved['report']
    from pathlib import Path
    Path(report['html_path']).write_text('changed','utf-8')
    replay=ops.add_summaries(context,output)
    assert replay['overview']['operation_comparison']['rows'][0]['agent_analysis']['status']=='failed'
    assert len(calls)==2
