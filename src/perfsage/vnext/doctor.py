"""Deployment diagnostics for the standalone PerfSage vNext engine."""
from pathlib import Path
import ctypes
import json
from importlib import metadata
import os
import sys
import tempfile
from perfsage.native_library import discover_native_library


REPORT_ASSETS=(
    'templates/report.html',
    'templates/active_diagnosis.html',
    'templates/pages/application.html',
    'templates/pages/frame.html',
    'templates/pages/operation.html',
    'templates/pages/overview.html',
    'templates/pages/root_cause.html',
    'templates/pages/test_case.html',
    'static/frame_timeline.js',
    'static/frame_trace_evidence.js',
    'static/local_trace.js',
    'static/operation_evidence.js',
    'static/report.css',
    'static/report.js',
    'static/resource_tables.js',
)


def _asset_root():
    repository=Path(__file__).resolve().parents[3]
    if all((repository/path).is_file() for path in REPORT_ASSETS):return repository
    return Path(sys.prefix)


def _check_native(path):
    library=ctypes.CDLL(str(path))
    library.perfsage_interval_abi.restype=ctypes.c_int
    library.perfsage_trace_lexer_abi.restype=ctypes.c_int
    interval_abi=int(library.perfsage_interval_abi())
    trace_abi=int(library.perfsage_trace_lexer_abi())
    if interval_abi!=1:raise RuntimeError('unsupported interval ABI: '+str(interval_abi))
    if trace_abi!=3:raise RuntimeError('unsupported trace lexer ABI: '+str(trace_abi))
    kernels={'scheduler_prefix':'perfsage_state_prefix',
             'scheduler_validation':'perfsage_validate_state_rows',
             'span_index':'perfsage_span_index_create',
             'startup_span_index':'perfsage_span_index_create_f64',
             'last_input_point':'perfsage_last_point_create',
             'function_ancestry':'perfsage_function_paths',
             'selected_state':'perfsage_selected_state_totals',
                'cross_thread_state':'perfsage_running_source_query',
             'small_state_batch':'perfsage_small_state_totals',
             'selected_state_columns':'perfsage_selected_state_index',
             'exclusive_function_load':'perfsage_exclusive_load',
             'frequency_supply':'perfsage_running_supply',
             'frequency_summary':'perfsage_frequency_summaries',
             'registered_frequency_timelines':'perfsage_frequency_timeline_create',
             'competitor_supply':'perfsage_competitor_supplies',
             'interval_union':'perfsage_interval_union',
             'scheduler_names':'perfsage_thread_names',
             'byte_line_selection':'perfsage_line_filter_create',
             'literal_replacements':'perfsage_text_replacements_abi',
             'weighted_sequence':'perfsage_weighted_lcs',
             'ordered_matching':'perfsage_ordered_pairs',
             'state_decision':'perfsage_select_states',
             'frame_handoff':'perfsage_frame_handoff',
             'running_decision':'perfsage_running_branch',
             'function_decision':'perfsage_select_function',
             'load_projection':'perfsage_project_loads',
             'sleep_decision':'perfsage_wait_branch',
             'runnable_decision':'perfsage_runnable_branch',
             'impact_decision':'perfsage_prioritize_impacts',
             'coverage_projection':'perfsage_project_counts',
             'io_allocation':'perfsage_allocate_io_ordered',
             'scheduler_projection':'perfsage_scheduler_patterns',
             'integer_ranking':'perfsage_rank_integer_rows',
             'primary_state_decision':'perfsage_choose_state',
             'paired_state_decision':'perfsage_pair_state_plan',
             'paired_witness_decision':'perfsage_pair_witness',
              'fused_load_projection':'perfsage_exclusive_projection',
              'function_scope_core':'perfsage_analyze_function_scope',
              'raw_function_measurement':'perfsage_measure_analysis_scopes',
              'running_scope_core':'perfsage_analyze_running_scope',
              'registered_trace_context':'perfsage_trace_context_abi',
                'multi_thread_function_scope':'perfsage_multithread_function_abi',
                'wait_graph_engine':'perfsage_wait_graph_from_source',
                'shared_state_source':'perfsage_state_source_update',
                'prepared_state_columns':'perfsage_prepare_state_axes',
                'compact_source_metadata':'perfsage_compact_metadata',
                'wake_responsibility':'perfsage_wait_rank',
                'paired_investigation':'perfsage_decide_pairs',
                'paired_admission':'perfsage_plan_pairs',
                'paired_measurement_projection':'perfsage_pair_measurement_deltas',
                'disjoint_fact_aggregation':'perfsage_merge_fact_numbers',
                'analysis_measurement':'perfsage_analysis_measurement_abi',
                'sleep_investigation':'perfsage_sleep_investigation_plan',
                'blocker_priority':'perfsage_blocker_priority',
                'blocked_leaf':'perfsage_blocked_leaves_many',
                'kernel_wait_scope':'perfsage_d_wait_scope',
                'sparse_running_clue':'perfsage_sparse_running_clue',
                'sparse_blocker_work':'perfsage_select_sparse_blocker_work',
                'phase_work_decision':'perfsage_select_phase_work',
                'thread_business_context':'perfsage_thread_business',
                'frame_mechanism_investigation':'perfsage_analyze_frame_mechanisms',
                'sleep_request_controller':'perfsage_sleep_source_plan',
                'sleep_scope_aggregation':'perfsage_sleep_aggregate',
                'whole_frame_computation':'perfsage_analyze_frames',
                'supplementary_work_attribution':'perfsage_analyze_supplementary_work',
                'scenario_lifecycle_investigation':'perfsage_analyze_scenarios',
                'nonrecursive_investigation_tree':'perfsage_analyze_investigations'}
    capabilities={name:hasattr(library,symbol) for name,symbol in kernels.items()}
    frame_abi=None
    counter_abi=None
    if hasattr(library,'perfsage_diagnostic_counters_abi'):
        library.perfsage_diagnostic_counters_abi.restype=ctypes.c_int
        counter_abi=int(library.perfsage_diagnostic_counters_abi())
    capabilities['diagnostic_counter_reduction']=counter_abi==1 and hasattr(library,'perfsage_diagnostic_counters')
    capabilities['derived_inventory_counts']=counter_abi==1 and hasattr(library,'perfsage_counter_positive_difference')
    capabilities['delegation_budget']=hasattr(library,'perfsage_delegation_budget_abi') and library.perfsage_delegation_budget_abi()==1
    capabilities['delegation_order']=hasattr(library,'perfsage_delegation_order_abi') and library.perfsage_delegation_order_abi()==1
    context_abi=None
    if hasattr(library,'perfsage_trace_context_abi'):
        library.perfsage_trace_context_abi.restype=ctypes.c_int
        context_abi=int(library.perfsage_trace_context_abi())
    capabilities['registered_trace_context']=(context_abi==3 and hasattr(library,'perfsage_source_scope_query'))
    session_abi=None
    if hasattr(library,'perfsage_query_session_abi'):
        library.perfsage_query_session_abi.restype=ctypes.c_int
        session_abi=int(library.perfsage_query_session_abi())
    capabilities['source_query_session']=(session_abi==1 and all(hasattr(library,'perfsage_query_session_'+name)
        for name in ('open','execute','free')))
    execution_abi=None
    if hasattr(library,'perfsage_sleep_execution_abi'):
        library.perfsage_sleep_execution_abi.restype=ctypes.c_int
        execution_abi=int(library.perfsage_sleep_execution_abi())
    source_abi=None
    if hasattr(library,'perfsage_investigation_source_abi'):
        library.perfsage_investigation_source_abi.restype=ctypes.c_int
        source_abi=int(library.perfsage_investigation_source_abi())
    capabilities['source_investigation_execution']=(execution_abi==2 and source_abi==1 and all(hasattr(library,name)
        for name in ('perfsage_sleep_source_execute','perfsage_sleep_source_take_fact',
                     'perfsage_investigation_source_open','perfsage_investigation_source_free')))
    if hasattr(library,'perfsage_frame_engine_abi'):
        library.perfsage_frame_engine_abi.restype=ctypes.c_int
        frame_abi=int(library.perfsage_frame_engine_abi())
    capabilities['whole_frame_computation']=capabilities['whole_frame_computation'] and frame_abi==11
    measured_frame_abi=None
    if hasattr(library,'perfsage_measured_frames_abi'):
        library.perfsage_measured_frames_abi.restype=ctypes.c_int
        measured_frame_abi=int(library.perfsage_measured_frames_abi())
    capabilities['measured_frame_computation']=(measured_frame_abi==5 and
        capabilities['whole_frame_computation'] and hasattr(library,'perfsage_analyze_measured_frames'))
    paired_frame_abi=None
    if hasattr(library,'perfsage_paired_frames_abi'):
        library.perfsage_paired_frames_abi.restype=ctypes.c_int
        paired_frame_abi=int(library.perfsage_paired_frames_abi())
    capabilities['paired_frame_computation']=(paired_frame_abi==6 and
        capabilities['measured_frame_computation'] and hasattr(library,'perfsage_analyze_paired_frames'))
    fence_chain_abi=None
    if hasattr(library,'perfsage_fence_chain_abi'):
        library.perfsage_fence_chain_abi.restype=ctypes.c_int
        fence_chain_abi=int(library.perfsage_fence_chain_abi())
    capabilities['reverse_fence_chain']=(fence_chain_abi==6 and
        hasattr(library,'perfsage_reverse_fence_chains') and hasattr(library,'perfsage_rank_fence_impacts') and
        hasattr(library,'perfsage_select_fence_window') and hasattr(library,'perfsage_fence_explanation_coverage') and
        hasattr(library,'perfsage_rank_window_fence_impacts') and hasattr(library,'perfsage_match_application_frames'))
    capabilities['legacy_fence_scope']=hasattr(library,'perfsage_select_legacy_fence')
    capabilities['conclusion_merge']=(hasattr(library,'perfsage_conclusion_merge_abi') and
        int(library.perfsage_conclusion_merge_abi())==3 and all(hasattr(library,name) for name in (
            'perfsage_merge_conclusions','perfsage_conclusion_identity')))
    capabilities['frame_composition_association']=(hasattr(library,'perfsage_frame_composition_abi') and
        int(library.perfsage_frame_composition_abi())==1 and all(hasattr(library,name) for name in (
            'perfsage_frame_composition_create','perfsage_frame_composition_query','perfsage_frame_composition_free')))
    capabilities['fence_application_range']=(fence_chain_abi==6 and
        hasattr(library,'perfsage_fence_application_range_abi') and int(library.perfsage_fence_application_range_abi())==2 and
        all(hasattr(library,name) for name in ('perfsage_fence_application_range','perfsage_busy_frame_scope','perfsage_window_submissions')))
    capabilities['harmony_delivery_cycles']=(hasattr(library,'perfsage_delivery_cycle_abi') and
        int(library.perfsage_delivery_cycle_abi())==1 and hasattr(library,'perfsage_delivery_cycles'))
    capabilities['problem_statistics']=all(hasattr(library,name) for name in ('perfsage_problem_impacts','perfsage_problem_totals'))
    investigation_abi=None
    if hasattr(library,'perfsage_investigation_batch_abi'):
        library.perfsage_investigation_batch_abi.restype=ctypes.c_int
        investigation_abi=int(library.perfsage_investigation_batch_abi())
    capabilities['nonrecursive_investigation_tree']=capabilities['nonrecursive_investigation_tree'] and investigation_abi==1
    supplementary_abi=None
    if hasattr(library,'perfsage_supplementary_work_abi'):
        library.perfsage_supplementary_work_abi.restype=ctypes.c_int
        supplementary_abi=int(library.perfsage_supplementary_work_abi())
    capabilities['supplementary_work_attribution']=capabilities['supplementary_work_attribution'] and supplementary_abi==2
    pair_abi=None
    if hasattr(library,'perfsage_pair_decision_abi'):
        library.perfsage_pair_decision_abi.restype=ctypes.c_int
        pair_abi=int(library.perfsage_pair_decision_abi())
    capabilities['paired_investigation']=capabilities['paired_investigation'] and pair_abi==2
    admission_abi=None
    if hasattr(library,'perfsage_pair_admission_abi'):
        library.perfsage_pair_admission_abi.restype=ctypes.c_int
        admission_abi=int(library.perfsage_pair_admission_abi())
    capabilities['paired_admission']=capabilities['paired_admission'] and admission_abi==2
    function_abi=None;measurement_abi=None
    if hasattr(library,'perfsage_function_scope_abi'):
        library.perfsage_function_scope_abi.restype=ctypes.c_int
        function_abi=int(library.perfsage_function_scope_abi())
    if hasattr(library,'perfsage_function_measurement_abi'):
        library.perfsage_function_measurement_abi.restype=ctypes.c_int
        measurement_abi=int(library.perfsage_function_measurement_abi())
    capabilities['raw_function_measurement']=capabilities['raw_function_measurement'] and measurement_abi==3
    analysis_measurement_abi=None
    if hasattr(library,'perfsage_analysis_measurement_abi'):
        library.perfsage_analysis_measurement_abi.restype=ctypes.c_int
        analysis_measurement_abi=int(library.perfsage_analysis_measurement_abi())
    capabilities['analysis_measurement']=capabilities['analysis_measurement'] and analysis_measurement_abi==2
    capabilities['measured_function_groups']=function_abi==3
    text_abi=None
    if hasattr(library,'perfsage_text_replacements_abi'):
        library.perfsage_text_replacements_abi.restype=ctypes.c_int
        text_abi=int(library.perfsage_text_replacements_abi())
    capabilities['literal_replacements']=text_abi==1
    frequency_abi=None
    if hasattr(library,'perfsage_frequency_summary_abi'):
        library.perfsage_frequency_summary_abi.restype=ctypes.c_int
        frequency_abi=int(library.perfsage_frequency_summary_abi())
    capabilities['frequency_summary']=(capabilities['frequency_summary'] and frequency_abi==1 and
                                       capabilities['raw_function_measurement'])
    timeline_abi=None
    if hasattr(library,'perfsage_frequency_timeline_abi'):
        library.perfsage_frequency_timeline_abi.restype=ctypes.c_int
        timeline_abi=int(library.perfsage_frequency_timeline_abi())
    capabilities['registered_frequency_timelines']=(timeline_abi==1 and all(hasattr(library,
        'perfsage_frequency_timeline_'+name) for name in ('create','query','view','free','result_free')))
    wait_abi=None
    if hasattr(library,'perfsage_wait_graph_source_abi'):
        library.perfsage_wait_graph_source_abi.restype=ctypes.c_int
        wait_abi=int(library.perfsage_wait_graph_source_abi())
    capabilities['wait_graph_engine']=capabilities['wait_graph_engine'] and wait_abi==2
    sleep_abi=None
    if hasattr(library,'perfsage_sleep_source_abi'):
        library.perfsage_sleep_source_abi.restype=ctypes.c_int
        sleep_abi=int(library.perfsage_sleep_source_abi())
    capabilities['sleep_request_controller']=(capabilities['sleep_request_controller'] and sleep_abi==2
        and capabilities['wait_graph_engine'] and all(hasattr(library,'perfsage_sleep_source_'+name)
            for name in ('create','free','view','plan_free')))
    state_source_abi=None
    if hasattr(library,'perfsage_state_source_abi'):
        library.perfsage_state_source_abi.restype=ctypes.c_int
        state_source_abi=int(library.perfsage_state_source_abi())
    capabilities['shared_state_source']=(capabilities['shared_state_source'] and state_source_abi==2
        and hasattr(library,'perfsage_running_source_from_states')
        and hasattr(library,'perfsage_trace_thread_from_source'))
    prepare_state_abi=None
    if hasattr(library,'perfsage_prepare_state_abi'):
        library.perfsage_prepare_state_abi.restype=ctypes.c_int
        prepare_state_abi=int(library.perfsage_prepare_state_abi())
    capabilities['prepared_state_columns']=(capabilities['prepared_state_columns'] and prepare_state_abi==1
        and hasattr(library,'perfsage_prepared_state_free'))
    metadata_abi=None
    if hasattr(library,'perfsage_compact_metadata_abi'):
        library.perfsage_compact_metadata_abi.restype=ctypes.c_int
        metadata_abi=int(library.perfsage_compact_metadata_abi())
    capabilities['compact_source_metadata']=capabilities['compact_source_metadata'] and metadata_abi==1
    competitor_abi=None
    if hasattr(library,'perfsage_competitor_supply_abi'):
        library.perfsage_competitor_supply_abi.restype=ctypes.c_int
        competitor_abi=int(library.perfsage_competitor_supply_abi())
    capabilities['competitor_supply']=capabilities['competitor_supply'] and competitor_abi==1
    running_source_abi=None
    if hasattr(library,'perfsage_running_source_abi'):
        library.perfsage_running_source_abi.restype=ctypes.c_int
        running_source_abi=int(library.perfsage_running_source_abi())
    capabilities['cross_thread_state']=(capabilities['cross_thread_state'] and running_source_abi==1
        and hasattr(library,'perfsage_running_source_packed'))
    unit_abi=None
    if hasattr(library,'perfsage_analysis_unit_abi'):
        library.perfsage_analysis_unit_abi.restype=ctypes.c_int
        unit_abi=int(library.perfsage_analysis_unit_abi())
    capabilities['complete_unit_boundary']=(unit_abi==1 and all(hasattr(library,name) for name in (
        'perfsage_execute_analysis_unit','perfsage_reduce_analysis_units','perfsage_analysis_unit_result_free')))
    return dict(analysis_unit_abi=unit_abi,interval_abi=interval_abi,trace_lexer_abi=trace_abi,whole_frame_abi=frame_abi,measured_frame_abi=measured_frame_abi,paired_frame_abi=paired_frame_abi,trace_context_abi=context_abi,paired_decision_abi=pair_abi,
                function_scope_abi=function_abi,function_measurement_abi=measurement_abi,analysis_measurement_abi=analysis_measurement_abi,
                text_replacements_abi=text_abi,
                frequency_summary_abi=frequency_abi,
                frequency_timeline_abi=timeline_abi,
                wait_graph_source_abi=wait_abi,sleep_source_abi=sleep_abi,query_session_abi=session_abi,
                state_source_abi=state_source_abi,prepare_state_abi=prepare_state_abi,
                compact_metadata_abi=metadata_abi,
                competitor_supply_abi=competitor_abi,
                running_source_abi=running_source_abi,
                investigation_batch_abi=investigation_abi,
                supplementary_work_abi=supplementary_abi,
                numeric_kernels=capabilities)


def diagnose(workspace='outputs/vnext',require_native=False,config_path=None):
    """Return machine-readable readiness checks without changing analysis state."""
    checks=[]
    def add(name,status,detail,**extra):
        checks.append(dict(name=name,status=status,detail=str(detail),**extra))

    version='.'.join(map(str,sys.version_info[:3]))
    add('python','ok' if sys.version_info[:2]>=(3,8) else 'failed',version)
    for module in ('numpy','jinja2','jsonschema'):
        try:
            __import__(module)  # Import still checks runtime/ABI readiness.
            try:package_version=metadata.version(module)
            except metadata.PackageNotFoundError:package_version='installed'
            add(module,'ok',package_version)
        except Exception as exc:add(module,'failed',str(exc),error_type=type(exc).__name__)
    try:
        from perfsage.sys_trace import FILE_HEADER,SEGMENT_HEADER,PAGE_HEADER,EVENT_HEADER
        add('openharmony_sys_reader','ok','direct binary event reader',
            file_header_bytes=FILE_HEADER.size,segment_header_bytes=SEGMENT_HEADER.size,
            page_header_bytes=PAGE_HEADER.size,event_header_bytes=EVENT_HEADER.size,
            intermediate_text=False)
    except Exception as exc:
        add('openharmony_sys_reader','failed',str(exc),error_type=type(exc).__name__)

    config=Path(config_path).resolve() if config_path else Path(__file__).with_name('default_config.json')
    try:
        # Exercise the same merge and contracts as task creation.  Invalid
        # external-tool arguments must fail here, not after a long batch.
        from .configuration import load_configuration
        from .codrax_runner import validate_config as validate_codrax_config
        from .io_converter import validate_config as validate_io_conversion_config
        from .trace_converter import validate_config as validate_trace_conversion_config
        from .contracts import validate_constraints
        from perfsage.native_trace import validate_present_fence_adapter
        value=load_configuration(config_path)
        value['constraints']=validate_constraints(value.get('constraints'))
        value['codrax']=validate_codrax_config(value.get('codrax'))
        value['io_conversion']=validate_io_conversion_config(value.get('io_conversion'))
        value['trace_conversion']=validate_trace_conversion_config(value.get('trace_conversion'))
        from perfsage.trace_streamer import validate_config as validate_streamer_config, executable as streamer_executable
        value['trace_streamer']=validate_streamer_config(value.get('trace_streamer'))
        streamer=streamer_executable(value['trace_streamer'])
        add('sys_parser','ok' if streamer else 'warning',str(streamer) if streamer else 'Official Trace Streamer not installed; legacy SYS reader selected',
            backend='official_trace_streamer' if streamer else 'legacy_sys')
        from .jank_detection import validate_config as validate_jank_detection
        value['jank_detection']=validate_jank_detection(value.get('jank_detection'))
        value.setdefault('present_fence',{})['adapter']=validate_present_fence_adapter(
            value.get('present_fence',{}).get('adapter'))
        workers=value.get('workers',8)
        if isinstance(workers,bool) or not isinstance(workers,int) or workers<1 or workers>64:
            raise ValueError('workers must be between 1 and 64')
        if value.get('backend','numpy') not in ('python','numpy','cpp'):
            raise ValueError('backend must be python, numpy or cpp')
        add('runtime_config','ok',config,schema=value.get('schema'),backend=value.get('backend'),
            codrax_enabled=value['codrax']['enabled'],
            trace_conversion_enabled=value['trace_conversion']['enabled'])
    except Exception as exc:add('runtime_config','failed',str(exc),path=str(config),error_type=type(exc).__name__)

    root=_asset_root();missing=[path for path in REPORT_ASSETS if not (root/path).is_file()]
    add('report_assets','failed' if missing else 'ok',root,missing=missing)

    workspace=Path(workspace).resolve()
    try:
        workspace.mkdir(parents=True,exist_ok=True)
        handle,path=tempfile.mkstemp(prefix='.perfsage-doctor-',dir=str(workspace));os.close(handle)
        Path(path).unlink()
        add('workspace','ok',workspace)
    except Exception as exc:add('workspace','failed',str(exc),path=str(workspace),error_type=type(exc).__name__)

    native_value=discover_native_library()
    if not native_value:
        add('native_acceleration','failed' if require_native else 'optional_missing',
            'native library not found; build with scripts/build_vnext_native.py; production analysis requires the complete native unit ABI')
    else:
        native_path=Path(native_value).resolve()
        try:
            if not native_path.is_file():raise FileNotFoundError(native_path)
            details=_check_native(native_path)
            add('native_acceleration','ok',native_path,**details)
            ready=details['numeric_kernels']['complete_unit_boundary']
            add('native_unit_boundary','ok' if ready else 'failed',
                'complete unit ABI available; behavioral equivalence requires separate validation' if ready else
                'production unit ABI missing or incompatible; rebuild the integrated native library')
        except Exception as exc:
            add('native_acceleration','failed',str(exc),path=str(native_path),error_type=type(exc).__name__)

    failures=[row for row in checks if row['status']=='failed']
    return dict(schema='perfsage-vnext-doctor/1',ok=not failures,workspace=str(workspace),
                asset_root=str(root),checks=checks,failures=len(failures))
