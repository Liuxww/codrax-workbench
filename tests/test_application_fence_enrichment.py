"""Native Fence association and rejection of retired Python solver ports.

Long/short frame semantics and joint main/renderer facts are exercised through
actual native units in test_native_window_oracle_parity and
 test_native_frame_report_parity; fake Python analyzers are not solver oracles.
"""
import pytest
from perfsage.analysis.fence_chain import resolve,match_application_frames
from perfsage.vnext.window_analysis import _analyze_one_trace
from test_reverse_fence_chain import fixture


def trace_raw():
    raw=fixture()
    for rows in raw['functions'].values():
        for row in rows:
            row['start_ns']*=1_000_000;row['end_ns']*=1_000_000
    return raw



def test_native_match_requires_same_thread_and_exact_selected_frame():
    chains=resolve(trace_raw(),220_000_000,231_000_000,'guest')['chains']
    app=chains[0]['application']
    assert match_application_frames([app],chains)==[(0,0)]
    assert not match_application_frames([dict(app,thread_id=99)],chains)
    assert not match_application_frames([dict(app,start_ns=app['start_ns']+1)],chains)
    assert not match_application_frames([app,app],chains)



@pytest.mark.parametrize('capability',['trace_loader','facts_query','frame_analyzer','chart_projector'])
def test_window_compatibility_rejects_python_solver_capability(tmp_path,capability):
    def forbidden(*args,**kwargs):pytest.fail('retired Python capability executed')
    with pytest.raises(ValueError,match='Python window solver capabilities are retired'):
        _analyze_one_trace(tmp_path/'synthetic.ftrace',[],'fence-gap',
                           {'_workspace':str(tmp_path/'work')},'cpp',
                           **{capability:forbidden})
    assert not (tmp_path/'work').exists()
