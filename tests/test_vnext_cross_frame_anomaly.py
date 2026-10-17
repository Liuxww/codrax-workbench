





def observation(identity,call_delta,running_delta_ns,phase=.25):
    start=100_000_000;duration=100_000_000
    function_start=start+int(duration*phase)
    return {'observation_id':identity,'source_id':'trace-'+identity,'side':'target','metric_kind':'jank',
        'selection':{'selected':True},'scope':{'application':'reader','operation':'scroll'},
        'start_ns':start,'end_ns':start+duration,'result':{'functions':[{
            'id':1,'parent_id':None,'name':'inflateRow','start_ns':function_start,
            'end_ns':function_start+10_000_000,'states_ns':{'running':8_000_000}}]},
        'comparison':{'status':'paired','function_deltas':[{
            'function':'inflateRow','call_delta':call_delta,
            'target_calls':10+call_delta,'baseline_calls':10,
            'exclusive_running_delta_ns':running_delta_ns,
            'target_exclusive_running_ns':20_000_000+running_delta_ns,
            'baseline_exclusive_running_ns':20_000_000}],
            'resource_delta':{}}}


def normal_observation(identity,call_delta=0,running_delta_ns=0,phase=.25):
    row=observation(identity,call_delta,running_delta_ns,phase)
    row['selection']={'selected':False}
    return row


def with_normal_controls(rows,count=8,hit_count=0):
    controls=[]
    for index in range(count):
        hit=index<hit_count
        controls.append(normal_observation('normal-%d' % index,3 if hit else 0,
                                           4_000_000 if hit else 0))
    return rows+controls




















