"""Frozen semantic analysis identity; independent of controllers, storage and reports."""
from . import ENGINE_VERSION
from ..trace_versions import TRACE_FACT_VERSION, TRACE_PARSER_VERSION, TRACE_ADAPTER_VERSION
from ..analysis.rules import INVESTIGATION_VERSION
from . import anomaly as anomaly_module
from . import metrics as metrics_module
from . import codrax_runner as codrax_runner_module
from . import llm_runner as llm_runner_module
from .contracts import stable_id
from .jank_detection import JANK_DETECTION_VERSION
from ..trace_clock import CLOCK_ALIGNMENT_VERSION

def _analysis_fingerprint(manifest,backend):
    from ..evolution.runtime import analysis_identity
    from .ledger_overview import VERSION as frame_overview_version
    evolution=analysis_identity()
    from .target_admission import VERSION as target_admission_version
    from ..analysis.public_mechanisms import baseline as public_mechanism_baseline
    from ..analysis.fence_chain import ASSOCIATION_VERSION
    from .optimization_evidence_input import evidence_identities
    evidence=evidence_identities(manifest['sources'])
    return stable_id('analysis-fingerprint',dict(engine=ENGINE_VERSION,backend=backend,
        **({'optimization_evidence':evidence} if evidence else {}),
        sources=[(row.get('source_id'),row.get('sha256'),row.get('side'),row.get('status')) for row in manifest['sources']],
        metrics=manifest.get('metrics',[]),present_fences=manifest.get('present_fences',[]),
        provider_events=manifest.get('provider_events',[]),
        local_scopes=manifest.get('local_scopes',[]),
        comparison_context=manifest.get('comparison_context',{}),config=manifest.get('config',{}),
        implementation=dict(engine=ENGINE_VERSION,
            root_event_marks="native-call-refs-and-saved-supply-bands/4",
            clock_alignment=CLOCK_ALIGNMENT_VERSION,
            frame_comparison_scope='exact-operation-thread-event-routing/49-aligned-normal-reference',
            frame_overview=frame_overview_version,
            frame_difference_admission='matched-or-new-frame/4',
            frame_delta_attribution='frame-delta-attribution/2',
            frame_sleep_attribution='measured-blocker-relation/2',
            frame_supply_attribution='exclusive-supply/4',
            frame_ready_evidence='ready-threads/1',
            scheduler_priority='mixed-guest-host/1',
            frame_work_attribution='unified-specialties-and-waits/32',
            baseline_jank_analysis='shared-single-frame-supplements-and-card/1',
            matched_normal_analysis='shared-single-frame-supplements/1',
            function_load_grouping='ignore-numeric-values/1',
            frame_load_points='exclusive-calls-by-family/2',
            frame_evidence_objects='observed-call-objects/1',
            function_load_measurement='equivalent-exclusive-running/1',
            frame_detail_demand='target-frame-demand/2',
            frame_event_ordinal='paired-callback-300ms-12-frames/1',
            operation_binding='comparison-frame-bindings/6-containing-radar-frame',
            baseline_jank_window='counter-marker-to-same-frame-render-end/3',
            aosp_frame_window='counter-marker-render-end-or-on-vsync-previous-end/3',
            report_consumers='overview-frame-startup/1',
            completed_batch_reports='frame-card-checkpoint/1',
            frame_card_projection='native-final-frame-card/4-reverse-evidence',
            special_frame_tags='frame-mechanisms/4-rs-shader-cache',
            frame_context_tags='application-window-drop-hidumper-activity/6-source-submission-lifecycle',
            root_cause_semantics='reviewed-marker-display-and-exact-stage-merge/1',
            cross_frame_explanations='no-phase-reference-layout-recurrence-or-rare-work/1',
            gc_wait_explanations='observed-wait-exclusive-runtime/2',
            oh_radar_association='recorded-receive-ancestor/2',
            oh_ui_stall='exact-filter-types-0-1024-2048-4096/1',
            oh_radar_window='skipped-time-or-actual-start-to-receive-end/1',
            oh_frame_events='arkui-touch-ability/1',
            frame_population='application-only-no-independent-rs/1',
            frame_investigation='all-detected-jank/1',
            case_execution_pipeline='local-working-set/1',
            operation_startup_states='platform-main-thread-lifecycle/3',
            operation_markers='sh-66666-start-to-start/1',
            operation_frame_profiles='execution-screen/1',
            application_identity='scoped-package/1',
            operation_alignment='shared-drawing-windows/5-occurrence-window-and-comm',
            target_admission=target_admission_version,
            public_mechanisms=public_mechanism_baseline()['version'],
            fence_association=ASSOCIATION_VERSION,
            fence_submission='unlinked-fence-not-presented/1',
            fence_comp_admission='display-period-slowest/1',
            sleep_display='blocker-relation-fallback/1',
            **({'capability_snapshot':evolution} if evolution is not None else {}),
            trace_facts=TRACE_FACT_VERSION,
            **({'fact_window_policy':'event-time-source-resource-state/3'}
               if manifest.get('config',{}).get('frame_fact_window_ms') is not None else {}),
            trace_parser=TRACE_PARSER_VERSION,
            trace_adapters=TRACE_ADAPTER_VERSION,
            investigation=INVESTIGATION_VERSION,
            llm=llm_runner_module.LLM_INTEGRATION_VERSION,
            codrax=codrax_runner_module.CODRAX_INTEGRATION_VERSION,
            anomaly=anomaly_module.ANOMALY_VERSION,metrics=metrics_module.METRICS_VERSION,
            jank_detection=JANK_DETECTION_VERSION,
            **({'operation_display':'all-registered-executions/2'} if manifest.get('local_scopes') else {}))))
