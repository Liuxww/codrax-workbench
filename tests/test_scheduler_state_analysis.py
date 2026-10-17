from copy import deepcopy
import pytest

from perfsage.analysis.rules import analyze_observation as original_analysis

MS=1_000_000




def sample():
    facts=dict(states_ns=dict(running=40*MS,runnable=35*MS,sleep=20*MS,d=5*MS),unknown_ns=0,
        functions=[dict(id=1,parent_id=None,name='draw',start_ns=0,end_ns=100*MS,
                        states_ns=dict(running=40*MS),complete=True,marker_complete=True)])
    observation=dict(observation_id='mixed',thread_id=10,start_ns=0,end_ns=100*MS,result=facts)
    return observation,facts


























