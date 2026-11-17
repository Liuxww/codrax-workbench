"""Missing channels remain unknown and cannot inflate correspondence scores."""
import pytest

from test_native_frame_matching_m02 import (
    actual_m02_candidate, isolated_marker_history, one_pair,
)


@pytest.mark.parametrize('calibrated',[False,True])
def test_saved_score_separates_observed_similarity_and_feature_coverage(tmp_path,calibrated):
    target=[(41,1.,.08,('BusinessPaint',))]
    baseline=[(901,1.,.01,('BusinessPaint',))]
    if calibrated:
        gesture=('ACTION_DOWN','ACTION_MOVE','ACTION_UP')
        target.insert(0,(1,.95,.001,gesture))
        baseline.insert(0,(900,.95,.001,gesture))
    _,_,document=one_pair(tmp_path,operations=True,target=target,baseline=baseline)
    row,=document['rows'];components=row['similarity_components']
    assert row['matching_route']==('strict' if calibrated else 'fallback')
    assert components['observed_similarity']>0
    assert 0<components['feature_coverage']<=1
    assert components['identity_score']==pytest.approx(
        components['observed_similarity']*components['feature_coverage'])
    assert 'render' not in components and 'render_context' not in components
    if not calibrated:
        assert components['feature_coverage']==pytest.approx(1.)
    assert document['counts']['unmatched']==0
