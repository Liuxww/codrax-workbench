"""The production ABI retains explicit target/control pairing and measured facts."""
import hashlib

def test_production_unit_executes_the_explicit_two_source_comparison(tmp_path):
    """The production gate exercises behavior on ABI 1, not ABI 2 flags."""
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.configuration import load_configuration
    from test_native_unit_sources_production import TRACE
    config=load_configuration();config['jank_detection']['mode']='external'
    for key in ('llm','codrax','trace_streamer','io_conversion'):config[key]['enabled']=False
    sources=[];metrics=[]
    for side,count in (('target',1),('baseline',0)):
        path=tmp_path/(side+'.ftrace');path.write_text(TRACE,encoding='utf8')
        sources.append(dict(source_id=side,path=str(path),format='text_ftrace',sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                            side=side,status='observed'))
        metrics.append(dict(source_id=side,metric_id=side+'-metric',record_id=side+'-metric',
            metric_kind='jank',metric_definition_id='same-definition',definition_revision='1',
            side=side,count=count,scope={},sample_id='paired-sample',locations=[dict(trace_id=path.name,
                thread_id=10,unit='ns',start=1001000000,end=1121000000)]))
    pair=dict(target_metric_id='target-metric',baseline_metric_id='baseline-metric',
              target_sample_id='paired-sample',baseline_sample_id='paired-sample')
    manifest=dict(run_id='production-gate',config=config,sources=sources,metrics=metrics,
                  local_scopes=[],comparison_context=dict(matched_pairs=[pair]))
    request=_request(manifest,'production-unit','frozen',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/source['source_id'])) for source in sources]
    outcome=native_unit.execute(request)
    analysis=outcome['analysis']
    assert len(analysis['sources'])==2
    target=next(row for row in analysis['findings'] if row['side']=='target')
    assert len(target['comparison']['baseline_observation_ids'])==1
    assert target['comparison']['status']=='paired'
    assert target['primary_conclusion']==target['hypotheses'][0]
    assert target['unknown_ns']==0
    assert outcome['receipt']['payload']['candidate_facts']['schema']=='codrax-candidate-facts/1'
