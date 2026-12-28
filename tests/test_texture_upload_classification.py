"""Texture uploads retain CPU Running evidence rather than generic graphics labels."""
import pytest

from perfsage.analysis import running_clues
from test_native_conclusion_orthogonality import _run


UPLOADS = ['glTexImage2D', 'glTexSubImage2D', 'texImage', 'texSubImage',
           'Texture upload(98)', 'textrue upload(1) 64x64', 'texture_upload', 'HardwareBitmapUploader::upload']


def leaf(name, amount=600_000):
    return dict(name=name, running_ns=amount, calls=1, source_ids=[7])


def test_texture_family7_python_projection_is_not_family6():
    clue = running_clues.project(leaf('Texture upload(98)'), 80_000_000,
                                 [7, 600_000, 79_400_000])
    assert clue['family'] == 'texture_upload' and clue['label'] == '纹理上传'
    assert clue['status'] == 'candidate' and clue['causal_claim'] is False
    assert clue['impact_duration_ns'] is None
    assert running_clues.FAMILIES[6] == ('trace_marker', '特殊点位')


@pytest.mark.parametrize('name', UPLOADS)
def test_real_sparse_abi_classifies_texture_upload_without_gpu_claim(name):
    row = leaf(name, 40_000)
    clue = running_clues.observe([row], row, 80_000_000, 40_000, 8_000_000)
    assert clue['family'] == 'texture_upload'
    assert clue['marker_running_ns'] == 40_000
    assert clue['covered_running_ns'] == 40_000
    assert clue['causal_claim'] is False and clue['impact_duration_ns'] is None


@pytest.mark.parametrize('name', ['UnknownApi(texture_upload)',
                                 'UnknownApi[Texture upload(12)]',
                                 'other(texture upload)', 'other(textrue upload)', 'textrue uploadStatistics',
                                 'fake_texture_upload', 'Texture uploadStatistics'])
def test_parameter_or_incidental_upload_name_does_not_become_texture_mechanism(name):
    row = leaf(name, 2_000_000)
    clue = running_clues.observe([row], row, 80_000_000, 2_000_000, 8_000_000)
    assert clue is None or clue['family'] == 'trace_marker'
    assert running_clues.mechanism([row], 80_000_000, 1_000_000) is None


def test_real_aggregate_abi_preserves_graphics_and_never_promotes_generic_family6():
    assert running_clues.mechanism([leaf('inflate', 9_000_000)], 80_000_000, 1_000_000) is None
    uploads = [leaf('Texture upload(1)'), leaf('glTexSubImage2D')]
    mixed = [leaf('inflate', 9_000_000)] + uploads
    cause = running_clues.mechanism(mixed, 80_000_000, 1_000_000)
    assert cause['root_cause_id'] == 'texture_upload'
    assert cause['root_cause'] == '纹理上传耗时'
    assert cause['impact_duration_ms'] == 1.2
    assert cause['impact_kind'] == 'exclusive_running'
    assert cause['investigation_detail']['marker_count'] == 2
    for name in ['glDrawArrays(texture_upload)', 'glDrawElements', 'vkQueueSubmit2']:
        ordinary = running_clues.mechanism([leaf(name, 2_000_000)], 80_000_000, 1_000_000)
        assert ordinary['root_cause_id'] == 'graphics_api_work'
    for row in uploads:
        row['running_delta_ns'] = -1
    assert running_clues.mechanism(uploads, 80_000_000, 1_000_000, paired=True) is None


def test_complete_unit_abi_projects_native_texture_family(tmp_path):
    frame = _run(tmp_path, 'Texture upload(98)')['findings'][0]
    primary = frame['primary_conclusion']
    detail = primary['function_detail']
    assert primary['function'] == detail['name'] == 'Texture upload(<number>)'
    assert detail['grouping'] == 'ignore-numeric-values/1'
    assert detail['raw_function_names'] == ['Texture upload(98)']
    assert detail['representative_raw_name'] == detail['source_call_refs'][0]['name'] == 'Texture upload(98)'
    assert detail['exclusive_running_ns'] == 80_000_000
    upload, = [r for r in frame['frame_attribution']['functions'] if r.get('load_family') == 'texture_upload']
    assert (upload['load_label'], upload['raw_name'], upload['load_us']) == ('纹理上传', 'Texture upload(98)', 80000)
    assert upload['load_members'][0]['call_details'] == [[1010000, 100, 80000, 80000]]
    assert frame['hypotheses'][0] == primary
    mechanism = primary['running_mechanism']
    assert mechanism['root_cause_id'] == 'texture_upload'
    assert mechanism['root_cause'] == '纹理上传耗时'
    assert mechanism['impact_duration_ns'] == 80_000_000
