from copy import deepcopy
from perfsage.frame_advice import FrameAdviceHandler


def inputs():
    cause=dict(root_cause_id='io',perfsage_category='io_blocking',cause='RenderThread线程IO阻塞',
               evidence='重复读取资源文件',impact_ms=30,source='codrax_validated',
               context={'io_file':[{'path':'/data/app/demo/base.apk','count':8}]})
    return {'frame_key':'trace::frame'},dict(trace_path_id='trace',function_name='frame',function_cost=120),dict(
        status='explained',evidence=['measurement'],root_causes=[cause])


def test_real_workflow_generates_referenced_advice_without_model(tmp_path):
    from perfsage.solution_mining import SolutionMiningWorkflow
    from perfsage.model import MockModelClient
    from perfsage.config import Settings
    plan,row,result=inputs()
    workflow=SolutionMiningWorkflow(MockModelClient(),Settings(enable_model_refinement=False,code_roots=(),solution_cache_path=''))
    output=FrameAdviceHandler(lambda *_:deepcopy(result),workflow,version='test')(plan,row)
    assert output['advice_status']=='generated',output.get('advice_error')
    assert output['recommendations'][0]['actions']
    assert output['recommendations'][0]['root_cause_refs']==[{'frame_key':'trace::frame','root_cause_id':'io'}]
    assert 'recommendations' not in result


def test_cross_frame_advice_rejected_without_losing_cause():
    plan,row,result=inputs()
    class Workflow:
        def run(self,*args,**kwargs):
            return {'solutions':[{'root_cause_refs':[{'frame_key':'other','root_cause_id':'io'}]}]}
    output=FrameAdviceHandler(lambda *_:result,Workflow(),version='test')(plan,row)
    assert output['status']=='explained' and output['advice_status']=='failed'
    assert output['recommendations']==[] and output['root_causes']==result['root_causes']


def test_phenomenon_never_triggers_advice():
    class Workflow:
        def run(self,*args,**kwargs): raise AssertionError('not a validated cause')
    output=FrameAdviceHandler(lambda *_:{'status':'phenomenon','evidence':[]},Workflow(),version='test')({'frame_key':'a'}, {})
    assert output=={'status':'phenomenon','evidence':[]}


def test_advice_retry_and_upgrade_do_not_repeat_successful_analysis(tmp_path):
    from perfsage.analysis_state import AnalysisState
    from perfsage.frame_plan_execution import FramePlanExecutor
    plan,row,result=inputs()
    plan['route']='deterministic_check'
    state=AnalysisState(tmp_path/'state.db','dataset')
    state.register_frames([{'frame_key':plan['frame_key'],'scope':{}}])
    analyzed=[]; generated=[]
    def analyze(*_): analyzed.append(1); return result
    class Workflow:
        def run(self,*args,**kwargs):
            generated.append(1)
            if len(generated)==1: raise RuntimeError('temporary advice failure')
            return {'solutions':[{'root_cause_refs':[{'frame_key':plan['frame_key'],'root_cause_id':'io'}],
                                  'actions':['检查实际资源重复读取。']}]}
    def run(version,analysis_version='1'):
        handler=FrameAdviceHandler(analyze,Workflow(),version=version,state=state,analysis_version=analysis_version)
        return FramePlanExecutor(state,{'deterministic_check':handler}).run([plan],{plan['frame_key']:row})
    first=run('1')
    assert first['frames'][0]['status']=='explained'
    assert first['frames'][0]['detail']['advice_status']=='failed'
    assert run('1')['frames'][0]['detail']['advice_status']=='generated'
    run('1')
    run('2')
    assert len(analyzed)==1 and len(generated)==3
    run('2',analysis_version='2')
    assert len(analyzed)==2 and len(generated)==4


def test_feedback_only_counts_advice_members_and_renders_steps():
    from perfsage.frame_feedback import apply_frame_feedback
    from perfsage.case_batch_report import advice_html
    plan,row,result=inputs()
    result['recommendations']=[{'root_cause_refs':[{'frame_key':'trace::frame','root_cause_id':'io'}],
                                'actions':['检查base.apk是否在每帧重复打开。']}]
    frames=[dict(frame_key='trace::frame',status='explained',detail=result),
            dict(frame_key='trace::other',status='explained',detail={k:v for k,v in result.items() if k!='recommendations'})]
    feedback=apply_frame_feedback({'mode':'difference','problems':[]},{'frames':frames,'coverage':{}},
        {'trace::frame':row,'trace::other':dict(row,function_name='other')})
    assert feedback['review']['frames_with_actions']==1
    assert feedback['problems'][0]['impact']['affected_frames']==2
    html=advice_html(feedback['problems'][0])
    assert '1 帧' in html and '第1步' in html and 'base.apk' in html


def test_factory_failure_isolated_from_validated_analysis(tmp_path):
    from perfsage.case_analysis_batch import _SerializedAdvice
    from perfsage.analysis_state import AnalysisState
    plan,row,result=inputs()
    def broken(): raise RuntimeError('configuration unavailable')
    handler=_SerializedAdvice(lambda *_:result,broken,'1',AnalysisState(tmp_path/'s.db','x'),'1')
    output=handler(plan,row)
    assert output['status']=='explained' and output['advice_status']=='failed'
    assert 'configuration unavailable' in output['advice_error']['message']
