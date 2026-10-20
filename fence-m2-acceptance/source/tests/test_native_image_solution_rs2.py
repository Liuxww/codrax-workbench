"""RS2 image: ImageDecoder target size, duplicate decode reuse, frozen /1 path.

The synthetic traces below reuse the reviewed RS1 fixture layout (frame envelope,
scheduler coverage, source/context/admission inputs) and only replace the image
markers with the two ImageDecoder emitters reviewed in
libs/hwui/jni/ImageDecoder.cpp. They are not device measurements.
"""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source, STARTUP_TRACE
from test_native_optimization_evidence import findings
from test_native_resource_solutions import execute as legacy_execute
from test_native_resource_solutions import proposal as legacy_proposal

BASE = '99b01a65cc4c104933788b3143285ab6bae65827'
DECODER = 'ImageDecoder_nDecodeBitmap'
DECODED = 'Decoding {width}x{height} bitmap'
STATEMENT = 'bitmap = ImageDecoder.decodeBitmap(source);'
DUPLICATE_STATEMENT = 'duplicate = ImageDecoder.decodeBitmap(source);'
TARGET_KEY = 'image_decoder_target'
REUSE_KEY = 'image_decoder_reuse'
SCHEMA = 'image-decoder-target-size-contract/1'
REUSE_SCHEMA = 'image-decode-reuse-contract/1'


def target_contract(**overrides):
    """Full reviewed ImageDecoder target-size attestation at the synthetic site."""
    contract = dict(schema=SCHEMA, evidence_ref='reviewed-decoder-inputs',
                    pixel_use='display_only_no_zoom_or_pixel_consumers',
                    geometry='framework_orientation_no_crop_used_pixels',
                    decode_options='default_options_no_override_no_post_process',
                    density='target_pixels_include_density_no_intrinsic_density_consumer',
                    animation='decode_bitmap_single_frame_api',
                    color='no_color_space_or_gainmap_override',
                    allocation='framework_default_allocator_unchanged',
                    quality='reviewed_subsampling_and_linear_scale_allowed',
                    target_width=1008, target_height=756,
                    bitmap_expression='bitmap', source_expression='source')
    contract.update(overrides)
    return contract


def reuse_contract(**overrides):
    """Complete reuse key: resource/content generation, geometry, mode, lifetime."""
    contract = dict(schema=REUSE_SCHEMA, evidence_ref='reviewed-reuse-inputs',
                    content_sha256='a' * 64, resource_generation='asset-open-7/content-4',
                    configuration_generation='config-9',
                    resource_semantics='identical_resource_and_content_generation',
                    geometry_semantics='identical_size_orientation_crop_transform',
                    decode_mode_semantics='identical_default_decode_mode_and_object_reusable',
                    lifetime_semantics='first_result_outlives_second_use',
                    invalidation_semantics='no_invalidation_between_bound_calls',
                    request_generation_semantics='same_target_request_generation',
                    bitmap_expression='bitmap', duplicate_expression='duplicate',
                    source_expression='source')
    contract.update(overrides)
    return contract


def bind(name, start, end, shift=0.0):
    return dict(name=name, start_ns=round((start + shift) * 1e9), end_ns=round((end + shift) * 1e9))


def build(tmp_path, *, kind='trace', platform='aosp', reuse=False, render=False,
          markers='frame', with_context=True, mutate=None, code=None,
          width=4032, height=3024, extra=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    shift = 1.02 if kind == 'startup' else 0.0
    events = []
    def emit(t, body, tid=100):
        name = 'com.example.app' if tid == 100 else 'worker'
        events.append((t + shift, f'{name}-{tid} (100) [000] .... {t + shift:.9f}: {body}\n'))
    emit(.9, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    emit(1, 'print: B|100|Choreographer#doFrame 91')
    if markers == 'frame':
        if reuse:
            for start, inner_start, inner_end, end in ((1.01, 1.02, 1.04, 1.08), (1.09, 1.10, 1.11, 1.17)):
                emit(start, 'print: B|100|' + DECODER)
                emit(inner_start, 'print: B|100|' + DECODED.format(width=width, height=height))
                emit(inner_end, 'print: E')
                emit(end, 'print: E')
        else:
            emit(1.01, 'print: B|100|' + DECODER)
            emit(1.10, 'print: B|100|' + DECODED.format(width=width, height=height))
            emit(1.14, 'print: E')
            emit(1.17, 'print: E')
    elif markers == 'preframe':
        emit(.94, 'print: B|100|' + DECODER)
        emit(.95, 'print: B|100|' + DECODED.format(width=width, height=height))
        emit(.96, 'print: E')
        emit(.97, 'print: E')
    else:  # async endpoints are not complete synchronous calls
        emit(1.01, 'print: S|100|' + DECODER + '|7')
        emit(1.10, 'print: B|100|' + DECODED.format(width=width, height=height))
        emit(1.14, 'print: E')
        emit(1.17, 'print: F|100|' + DECODER + '|7')
    if extra:
        extra(emit)
    emit(1.2, 'print: E')
    emit(1.22, 'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    if kind == 'startup':
        for line in STARTUP_TRACE.read_text(encoding='utf8').splitlines(keepends=True):
            t = float(re.search(r' (\d+\.\d+): ', line)[1])
            if t < 2.02:
                events.append((t, line))
        if not render:
            for t, event in [(2.225, 'print: B|100|DrawFrames 91'), (2.24, 'print: E')]:
                events.append((t, f'RenderThread-101 (100) [001] .... {t:.9f}: {event}\n'))
        emit(1.215, 'print: C|100|QueuedBuffer - com.example.app/surface')
    if render:
        transformed = []
        for t, line in events:
            if 1.005 + shift <= t <= 1.18 + shift:
                line = line.replace('com.example.app-100', 'RenderThread-101').replace('[000]', '[001]')
                line = re.sub(r'(?<=pid=)100\b', '101', line)
            transformed.append((t, line))
        for t, body in [(1.005, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=101 next_prio=120'),
                        (1.006, 'print: B|100|DrawFrames 91'), (1.18, 'print: E'),
                        (1.19, 'sched_switch: prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')]:
            transformed.append((t + shift,
                                f'RenderThread-101 (100) [001] .... {t + shift:.9f}: {body}\n'))
        events = transformed
    path = tmp_path / 'image.ftrace'
    path.write_text(''.join(line for _, line in sorted(events)), encoding='utf8')
    source = _source('image', path, platform=platform, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    snapshot = tmp_path / 'business.java'
    default_code = (STATEMENT + '\n' + DUPLICATE_STATEMENT) if reuse else STATEMENT
    snapshot.write_text('// synthetic reviewed source mapping, not a device attestation\n'
                        + (code or default_code) + '\n', encoding='utf8')
    context = dict(schema='optimization-evidence/1', source_id=source['source_id'],
                   trace_sha256=source['sha256'],
                   scope=dict(thread_id=101 if render else 100, incarnation=1, start_ns=0,
                              end_ns=5_000_000_000),
                   build=dict(schema='codrax-component-build/1', components=[dict(component='framework',
                       repository='https://android.googlesource.com/platform/frameworks/base', commit=BASE,
                       capture=dict(format='atrace', namespace='application'),
                       mapping_evidence='fixture-component-map')]),
                   intent=dict(kind='interactive_rendering', required_outputs=['display'],
                               evidence_ref='fixture-task'),
                   change_site=dict(repository='fixture-app', commit='a' * 40, path='src/business.java', line=2,
                                    symbol='update', mapping_evidence='fixture-call-map',
                                    snapshot_path=str(snapshot),
                                    sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest()))
    if reuse:
        context[REUSE_KEY] = reuse_contract(first_decode=bind(DECODER, 1.01, 1.08, shift),
                                           second_decode=bind(DECODER, 1.09, 1.17, shift))
    else:
        context[TARGET_KEY] = target_contract(decode=bind(DECODER, 1.01, 1.17, shift))
    if mutate:
        mutate(context, path)
    source['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    context['trace_sha256'] = source['sha256']
    if with_context:
        source['optimization_evidence'] = context
    config = _config('frame_duration', startup=dict(application='com.example.app', synthetic=False,
                                                    stop_at_first_frame=True) if kind == 'startup' else None)
    config['frame_platform'] = platform
    manifest = dict(run_id='image', config=config, sources=[source], metrics=[], local_scopes=[],
                    comparison_context={})
    rows = [dict(row=2, source_id='image', kind='fence-gap', platform=platform,
                 application_name='com.example.app', start_ns=1_000_000_000,
                 end_ns=1_220_000_000, threshold_ms=33.3)] if kind == 'fence-gap' else []
    request = _request(manifest, 'image', 'image', native_unit.implementation_identity(), kind=kind, rows=rows)
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    return request


def execute(tmp_path, **kwargs):
    return native_unit.execute(build(tmp_path, **kwargs))['analysis']


def image_proposals(analysis):
    return [p for f in findings(analysis)
            for p in f.get('native_optimization_proposals', []) if p['recipe_id'] == 'image_target_size']


def image_proposal(analysis):
    return next(p for p in image_proposals(analysis) if p['root_cause_id'] == 'image_decode')


def not_promoted(analysis):
    return all(p['research_level'] == 1 for p in image_proposals(analysis))


def reasons(analysis):
    return {p['solution_evidence_reason'] for p in image_proposals(analysis)}


def admitted_image_causes(analysis):
    """Admitted image_decode causes anywhere in a finding's cause lists."""
    causes = []
    for finding in findings(analysis):
        for cause in [finding.get('primary_conclusion')] + list(finding.get('hypotheses', [])) \
                + list(finding.get('native_frame_explanations', [])):
            if not cause or cause.get('root_cause_id') != 'image_decode':
                continue
            if cause.get('status') == 'supported' or cause.get('impact_admission') == 'admitted':
                causes.append(cause)
    return causes


def test_rs1_bitmap_factory_sampling_is_unchanged(tmp_path):
    """The frozen /1 BitmapFactory path keeps its computed sample and block."""
    proposal = legacy_proposal(legacy_execute(tmp_path / 'legacy', 'image_target_size'), 'image_target_size')
    change = proposal['code_changes'][0]
    assert proposal['research_level'] == 2
    assert change['sample_size'] == 8 and change['minimum_decoded_width'] >= 500
    assert change['before'].startswith('options.inScaled = false;')
    assert change['cache_reuse_claim'] is False


@pytest.mark.parametrize('kind', ['trace', 'fence-gap', 'startup'])
@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_image_decoder_target_size_uses_measured_output_pixels(tmp_path, kind, platform):
    analysis = execute(tmp_path, kind=kind, platform=platform)
    proposal = image_proposal(analysis)
    change = proposal['code_changes'][0]
    assert proposal['research_level'] == 2, proposal['solution_evidence_reason']
    assert proposal['source_content_verified'] and not proposal['device_source_location_verified']
    assert proposal['code_change_approved'] is False
    assert proposal['expected_effect']['estimated_gain_ns'] is None
    assert proposal['unresolved_gaps'] == []
    assert change['before'] == STATEMENT
    assert 'decoder.setTargetSize(1008, 756)' in change['after']
    assert change['template'] == 'add_target_size_listener'
    assert (change['measured_output_width'], change['measured_output_height']) == (4032, 3024)
    assert change['measured_pixels'] == 4032 * 3024
    assert change['target_pixels'] == 1008 * 756
    assert change['animation_frames_affected'] is False
    assert change['allocator_changed'] is False and change['cache_reuse_claim'] is False
    assert change['measured_output_source'] == 'bound_decoding_marker_of_same_thread'
    assert any(ref['kind'] == 'native_resource_call_binding' for ref in proposal['solution_evidence_refs'])
    for finding in findings(analysis):
        assert finding['primary_conclusion'] == finding['hypotheses'][0]


def test_existing_literal_target_size_call_is_rewritten_from_measured_pixels(tmp_path):
    statement = ('bitmap = ImageDecoder.decodeBitmap(source, (decoder, info, src) -> '
                 '{ decoder.setTargetSize(4032, 3024); });')
    analysis = execute(tmp_path, code=statement,
                       mutate=lambda context, _: context[TARGET_KEY].update(
                           template='rewrite_literal_target_size'))
    proposal = image_proposal(analysis)
    change = proposal['code_changes'][0]
    assert proposal['research_level'] == 2, proposal['solution_evidence_reason']
    assert change['template'] == 'rewrite_literal_target_size'
    assert change['before'] == statement
    assert 'decoder.setTargetSize(1008, 756)' in change['after']
    assert 'decoder.setTargetSize(4032, 3024)' not in change['after']


def test_literal_rewrite_must_match_the_measured_pixels(tmp_path):
    statement = ('bitmap = ImageDecoder.decodeBitmap(source, (decoder, info, src) -> '
                 '{ decoder.setTargetSize(800, 600); });')
    analysis = execute(tmp_path, code=statement,
                       mutate=lambda context, _: context[TARGET_KEY].update(
                           template='rewrite_literal_target_size'))
    # The reviewed statement no longer matches the observed output size, so the
    # shared source verifier rejects it instead of rewriting unrelated numbers.
    assert not_promoted(analysis)


def test_declaration_prefix_only_covers_real_declarations(tmp_path):
    code = 'Bitmap ' + STATEMENT
    analysis = execute(tmp_path, code=code,
                       mutate=lambda context, _: context[TARGET_KEY].update(declaration_prefix='Bitmap '))
    change = image_proposal(analysis)['code_changes'][0]
    assert change['before'] == code
    assert change['after'].startswith('Bitmap bitmap = ImageDecoder.decodeBitmap(')
    analysis = execute(tmp_path / 'bad', code=code,
                       mutate=lambda context, _: context[TARGET_KEY].update(declaration_prefix='Bitmap'))
    assert not_promoted(analysis)
    assert 'image_decoder_change_expression_unsupported' in reasons(analysis)


@pytest.mark.parametrize('field,value,reason', [
    ('pixel_use', 'zoom_and_original_pixels', 'image_decoder_use_or_geometry_unknown'),
    ('geometry', 'rotated_no_crop_full_image', 'image_decoder_use_or_geometry_unknown'),
    ('geometry', 'cropped_subset_of_scaled_image', 'image_decoder_use_or_geometry_unknown'),
    ('density', 'density_scaling_ignored', 'image_decoder_use_or_geometry_unknown'),
    ('animation', 'animated_drawable_frames', 'image_decoder_frame_color_or_allocation_unknown'),
    ('color', 'extended_color_space_override', 'image_decoder_frame_color_or_allocation_unknown'),
    ('allocation', 'custom_software_allocator', 'image_decoder_frame_color_or_allocation_unknown'),
    ('decode_options', 'bitmap_factory_options', 'image_decoder_options_or_quality_unknown'),
    ('quality', 'unreviewed_subsampling', 'image_decoder_options_or_quality_unknown'),
])
def test_decoder_boundaries_keep_level_one(tmp_path, field, value, reason):
    analysis = execute(tmp_path, mutate=lambda context, _: context[TARGET_KEY].update({field: value}))
    assert not_promoted(analysis)
    assert reason in reasons(analysis)


@pytest.mark.parametrize('width,height,reason', [
    (5000, 3000, 'image_decoder_target_not_a_downscale'),
    (4032, 3024, 'image_decoder_target_not_a_downscale'),
    (1000, 1000, 'image_decoder_target_aspect_changed'),
    (1, 1, 'image_decoder_target_scale_implausible'),
    (0, 300, 'image_decoder_target_dimensions_invalid'),
    (1008, 2 ** 63 - 1, 'image_decoder_target_dimensions_invalid'),
])
def test_invalid_or_upscaling_targets_are_rejected(tmp_path, width, height, reason):
    analysis = execute(tmp_path, mutate=lambda context, _: context[TARGET_KEY].update(
        target_width=width, target_height=height))
    assert not_promoted(analysis)
    assert reason in reasons(analysis)


def test_orientation_is_taken_from_the_measured_output_not_the_encoded_size(tmp_path):
    # A rotated file decodes into swapped output pixels; the measured marker is
    # the only dimension source the transformation trusts.
    analysis = execute(tmp_path, width=3024, height=4032,
                       mutate=lambda context, _: context[TARGET_KEY].update(
                           target_width=1512, target_height=2016))
    change = image_proposal(analysis)['code_changes'][0]
    assert (change['measured_output_width'], change['measured_output_height']) == (3024, 4032)
    assert 'decoder.setTargetSize(1512, 2016)' in change['after']


def test_decoder_binding_requires_the_reviewed_jni_emitter(tmp_path):
    analysis = execute(tmp_path, mutate=lambda context, _: context[TARGET_KEY].update(
        decode=bind('decodeBitmap', 1.10, 1.14, 0.0)))
    assert not_promoted(analysis)
    assert 'image_decoder_decode_binding_missing' in reasons(analysis)


def test_bitmap_factory_call_cannot_answer_for_image_decoder(tmp_path):
    def extra(emit):
        emit(1.02, 'print: B|100|decodeBitmap')
        emit(1.05, 'print: E')
    analysis = execute(tmp_path, extra=extra,
                       mutate=lambda context, _: context[TARGET_KEY].update(
                           decode=bind('decodeBitmap', 1.02, 1.05)))
    assert not_promoted(analysis)
    assert 'image_decoder_wrong_api_binding' in reasons(analysis)


def test_bitmap_factory_options_cannot_answer_for_image_decoder(tmp_path):
    def mutate(context, _):
        context.pop(TARGET_KEY)
        context['bitmap_sampling'] = dict(schema='bitmap-sampling-contract/1',
            evidence_ref='reviewed-image-inputs',
            decode=dict(name=DECODER, start_ns=1_010_000_000, end_ns=1_170_000_000),
            pixel_use='display_only_no_zoom_or_pixel_consumers',
            decode_options='fresh_unshared_no_inBitmap_no_density_scaling',
            geometry='unrotated_no_crop_full_image_target_pixels',
            quality='reviewed_subsampling_allowed', content_sha256='a' * 64,
            configuration_generation='target-3', source_width=4032, source_height=3024,
            target_width=500, target_height=300, options_expression='options',
            bitmap_expression='bitmap', path_expression='path')
    analysis = execute(tmp_path, mutate=mutate, code='options.inSampleSize = 1;')
    assert not_promoted(analysis)
    assert 'bitmap_factory_decode_binding_missing' in reasons(analysis)


def test_missing_measured_output_marker_cannot_supply_dimensions(tmp_path):
    def mutate(context, path):
        text = path.read_text(encoding='utf8')
        text = text.replace('Decoding 4032x3024 bitmap', 'Decode step 4032x3024')
        path.write_text(text, encoding='utf8')
    analysis = execute(tmp_path, mutate=mutate)
    assert not_promoted(analysis)
    assert 'image_decoder_measured_output_size_missing' in reasons(analysis)


def test_async_decoder_endpoint_is_not_a_complete_call(tmp_path):
    analysis = execute(tmp_path, markers='async')
    assert not_promoted(analysis)
    assert 'image_decoder_decode_binding_missing' in reasons(analysis)


def test_small_decoder_call_cannot_borrow_a_large_decode_diagnosis(tmp_path):
    def extra(emit):
        emit(1.185, 'print: B|100|' + DECODER)
        emit(1.188, 'print: B|100|Decoding 64x48 bitmap')
        emit(1.189, 'print: E')
        emit(1.195, 'print: E')
    analysis = execute(tmp_path, extra=extra,
                       mutate=lambda context, _: context[TARGET_KEY].update(
                           decode=bind(DECODER, 1.185, 1.195),
                           target_width=32, target_height=24))
    assert not_promoted(analysis)
    assert 'bound_image_decode_not_core_work' in reasons(analysis)


def test_target_contract_schema_is_never_silently_swapped(tmp_path):
    analysis = execute(tmp_path, mutate=lambda context, _: context[TARGET_KEY].update(
        schema='bitmap-sampling-contract/1'))
    assert not_promoted(analysis)
    assert 'image_decoder_sampling_contract_missing' in reasons(analysis)


def test_absent_image_contract_keeps_the_frozen_reason(tmp_path):
    analysis = execute(tmp_path, mutate=lambda context, _: context.pop(TARGET_KEY))
    assert not_promoted(analysis)
    assert 'bitmap_sampling_contract_missing' in reasons(analysis)


def test_image_contract_cannot_change_primary_conclusion_or_statistics(tmp_path):
    # Evidence references include the source path; compare the same input.
    bound = execute(tmp_path)
    plain = execute(tmp_path, mutate=lambda context, _: context.pop(TARGET_KEY))
    for key in ('metrics', 'groups', 'formal_groups', 'ledgers', 'frame_inventory',
                'impact_attribution', 'jank_detection'):
        assert bound.get(key) == plain.get(key), key
    for left, right in zip(findings(bound), findings(plain)):
        for key in ('primary_conclusion', 'hypotheses', 'native_frame_explanations',
                    'states_ns', 'unknown_ns', 'frame_responsibility', 'frame_timeline'):
            assert left.get(key) == right.get(key), key


def test_duplicate_decode_reuse_requires_the_complete_key(tmp_path):
    analysis = execute(tmp_path, reuse=True)
    proposal = image_proposal(analysis)
    change = proposal['code_changes'][0]
    assert proposal['research_level'] == 2, proposal['solution_evidence_reason']
    assert proposal['unresolved_gaps'] == []
    assert change['before'] == STATEMENT + '\n' + DUPLICATE_STATEMENT
    assert change['after'] == STATEMENT + '\nduplicate = bitmap;'
    assert change['introduced_cache'] is False and change['cache_reuse_claim'] is False
    assert change['reuse_scope'] == 'same_thread_adjacent_calls_only'
    assert change['duplicate_decode_running_ns'] > 0
    assert (change['measured_output_width'], change['measured_output_height']) == (4032, 3024)
    assert any(ref['kind'] == 'native_duplicate_decode_binding'
               for ref in proposal['solution_evidence_refs'])


@pytest.mark.parametrize('field,value,reason', [
    ('resource_semantics', 'different_resource_same_name', 'image_decode_reuse_key_incomplete'),
    ('geometry_semantics', 'different_crop_or_orientation', 'image_decode_reuse_key_incomplete'),
    ('decode_mode_semantics', 'mutable_or_post_processed_result', 'image_decode_reuse_key_incomplete'),
    ('lifetime_semantics', 'first_result_released_before_second_use', 'image_decode_reuse_key_incomplete'),
    ('invalidation_semantics', 'content_invalidated_between_calls', 'image_decode_reuse_key_incomplete'),
    ('request_generation_semantics', 'newer_target_request_wins', 'image_decode_reuse_key_incomplete'),
    ('content_sha256', 'not-a-digest', 'image_decode_reuse_content_generation_unknown'),
    ('resource_generation', '', 'image_decode_reuse_content_generation_unknown'),
    ('configuration_generation', ' ', 'image_decode_reuse_content_generation_unknown'),
])
def test_incomplete_reuse_key_stays_level_one(tmp_path, field, value, reason):
    analysis = execute(tmp_path, reuse=True,
                       mutate=lambda context, _: context[REUSE_KEY].update({field: value}))
    assert not_promoted(analysis)
    assert reason in reasons(analysis)


def test_reuse_requires_sequential_calls_of_one_measured_geometry(tmp_path):
    analysis = execute(tmp_path, reuse=True,
                       mutate=lambda context, _: context[REUSE_KEY].update(
                           first_decode=bind(DECODER, 1.09, 1.17),
                           second_decode=bind(DECODER, 1.01, 1.08)))
    assert not_promoted(analysis)
    assert 'image_decode_reuse_calls_not_sequential' in reasons(analysis)
    def shrink_first_inner(context, path):
        text = path.read_text(encoding='utf8')
        path.write_text(text.replace('Decoding 4032x3024 bitmap', 'Decoding 1024x768 bitmap', 1),
                        encoding='utf8')
    analysis = execute(tmp_path / 'geometry', reuse=True, mutate=shrink_first_inner)
    assert not_promoted(analysis)
    assert 'image_decode_reuse_geometry_differs' in reasons(analysis)


def test_reuse_of_one_call_or_a_small_second_call_is_rejected(tmp_path):
    analysis = execute(tmp_path, reuse=True,
                       mutate=lambda context, _: context[REUSE_KEY].update(
                           second_decode=bind(DECODER, 1.01, 1.08)))
    assert not_promoted(analysis)
    assert 'image_decode_reuse_single_call' in reasons(analysis)
    def extra(emit):
        emit(1.185, 'print: B|100|' + DECODER)
        emit(1.188, 'print: B|100|Decoding 64x48 bitmap')
        emit(1.189, 'print: E')
        emit(1.195, 'print: E')
    analysis = execute(tmp_path / 'small', reuse=True, extra=extra,
                       mutate=lambda context, _: context[REUSE_KEY].update(
                           second_decode=bind(DECODER, 1.185, 1.195)))
    assert not_promoted(analysis)
    assert 'duplicate_image_decode_not_core_work' in reasons(analysis)


def test_reuse_expressions_must_be_distinct_identifiers(tmp_path):
    analysis = execute(tmp_path, reuse=True,
                       mutate=lambda context, _: context[REUSE_KEY].update(
                           duplicate_expression='bitmap'))
    assert not_promoted(analysis)
    assert 'image_decode_reuse_expression_unsupported' in reasons(analysis)


@pytest.mark.parametrize('kind', ['trace', 'fence-gap', 'startup'])
def test_render_thread_image_work_needs_an_admitted_typed_cause(tmp_path, kind):
    """A satisfied contract still cannot create the missing first-level decision."""
    joint = execute(tmp_path / 'render', kind=kind, render=True)
    if admitted_image_causes(joint):
        assert all(p['research_level'] == 2 and p['diagnosis_thread_id'] == 101
                   for p in image_proposals(joint))
    else:
        assert not_promoted(joint)


@pytest.mark.parametrize('kind', ['trace', 'fence-gap', 'startup'])
def test_unrelated_thread_image_work_is_not_a_witness(tmp_path, kind):
    def extra(emit):
        emit(1.03, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=200 next_prio=120', tid=200)
        emit(1.04, 'print: B|100|' + DECODER, tid=200)
        emit(1.05, 'print: B|100|Decoding 4032x3024 bitmap', tid=200)
        emit(1.12, 'print: E', tid=200)
        emit(1.18, 'print: E', tid=200)
        emit(1.19, 'sched_switch: prev_pid=200 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120', tid=200)
    def separate_cpu(_, path):
        lines = path.read_text(encoding='utf8').splitlines(keepends=True)
        path.write_text(''.join(line.replace('[000]', '[001]') if 'worker-200' in line else line
                               for line in lines), encoding='utf8')
    # The main thread has no in-frame decode. A complete, scheduled decode on
    # an unrelated thread cannot create its missing first-level mechanism.
    analysis = execute(tmp_path, kind=kind, markers='preframe', extra=extra, mutate=separate_cpu)
    assert not admitted_image_causes(analysis)
    assert not_promoted(analysis)


def test_preframe_only_image_markers_are_outside_the_frame_scope(tmp_path):
    analysis = execute(tmp_path, markers='preframe')
    assert not admitted_image_causes(analysis)
    assert not_promoted(analysis)


def test_cancellation_is_not_downgraded_to_a_level_one_solution(tmp_path):
    request = build(tmp_path)
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(request, cancelled=lambda: True)
