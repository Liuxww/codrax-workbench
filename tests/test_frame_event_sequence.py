from perfsage.frame_event_sequence import attach_event_sequences, path_consistency
from perfsage.frame_similarity import prepare, similarity


def prepared(name, tokens):
    return dict(frame={'function_name':name},sequence=tokens,
                vectors={'main':{n[1]:1 for n in tokens if n[0]=='main'},'main_context':{},'render':{},'render_context':{}})


def test_actual_sequence_allows_inserted_short_frames_without_ordinal_matching():
    a=[prepared('first',[('main','a')]),prepared('second',[('main','b')]),prepared('end',[])]
    b=[prepared('first',[('main','a')]),prepared('short',[]),prepared('second',[('main','b')]),prepared('shorter',[]),prepared('end',[])]
    attach_event_sequences(a,[1]*len(a));attach_event_sequences(b,[1]*len(b))
    weights={('main','a'):1,('main','b'):1}
    result=similarity(a[-1],b[-1],weights,40000)
    assert result[2]['event_sequence']==1
    assert len(a[-1]['event_sequence_frames'])==2
    assert len(b[-1]['event_sequence_frames'])==4


def test_sequence_resets_at_boundary_and_is_bounded():
    rows=[prepared(str(i),[('main','a')]*4) for i in range(100)]
    attach_event_sequences(rows,[0]*50+[1]*50)
    assert rows[50]['event_sequence']==[]
    assert len(rows[-1]['event_sequence_frames'])==32
    assert len(rows[-1]['event_sequence'])==64
    assert rows[-1]['event_sequence_truncated']


def test_unilateral_gc_is_retained_in_facts_and_identity():
    target=[{'_behavior_profile':{'draw':1,'GC: Wait For Completion Alloc':189260},'function_cost':200}]
    baseline=[{'_behavior_profile':{'draw':1},'function_cost':10}]
    rows,weights=prepare(target+baseline,{})
    assert 'GC: Wait For Completion Alloc' in target[0]['_behavior_profile']
    assert ('main','GC: Wait For Completion Alloc') in weights
    assert 'GC: Wait For Completion Alloc' in rows[0]['vectors']['main']
    assert 'GC: Wait For Completion Alloc' not in rows[1]['vectors']['main']


def test_reordering_behavior_is_not_equivalent_to_inserting_frames():
    a=[prepared('first',[('main','a')]),prepared('second',[('main','b')]),prepared('end',[])]
    b=[prepared('second',[('main','b')]),prepared('first',[('main','a')]),prepared('end',[])]
    attach_event_sequences(a,[1]*3);attach_event_sequences(b,[1]*3)
    assert similarity(a[-1],b[-1],{('main','a'):1,('main','b'):1},40000)[2]['event_sequence']==.5


def test_full_event_path_constrains_local_identity_and_truncation_weakens_it():
    assert path_consistency(.8,.5,1)==(.4,1)
    assert path_consistency(.8,.5,.5)==(.6000000000000001,.5)
    assert path_consistency(.8,None,1)==(.8,0)
    assert path_consistency(.8,1,1)==(.8,1)


def test_preceding_context_is_not_recounted_as_work_inside_event_path():
    a=prepared('first',[('main','old_event'),('main','draw')])
    a['vectors']['main'].pop('old_event')
    rows=[a,prepared('end',[])]
    attach_event_sequences(rows,[1,1],{('main','old_event'):100,('main','draw'):1})
    assert rows[-1]['event_sequence']==[('main','draw')]
