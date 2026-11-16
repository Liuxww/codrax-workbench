"""Ordered task steps for the console: display projection only.

The engine publishes one *stage* at a time, so binding the progress bar to the
current stage's finished/total makes it restart at every stage boundary. These
tables give each analysis family one ordered list of task-level steps, so the
console can show an overall position that only moves forward.

Two facts shape the tables:

* ``submit_source_plan`` freezes the engine request with ``kind='trace'``, so a
  version/planned run always executes the trace pipeline whatever analysis kind
  the console submitted. The family is therefore resolved from the observed
  stage, not from the submitted kind; ``parse`` is emitted by two families and
  falls back to the submitted kind.
* Case-batch runs repeat the same stage names once per batch. Mapping the batch
  block to a single step keeps both trace routes monotonic instead of stepping
  backwards at every new batch.

Nothing here is persisted: the value is derived on read from what the run is
reporting right now.
"""
TRACE_STEPS=(
    ('获取用例和操作',('scope_catalog',)),
    ('接入数据',('import',)),
    ('逐用例/逐帧分析',('case_batch','case_release','parse_admission','parse',
        'target_admission','baseline_admission','deep_representatives','deep_evidence',
        'deep_query','deep_population_validation_round_','io_conversion','investigate',
        'cross_frame_discovery','codrax_single_frame')),
    ('汇总分析',('analyze','reconcile','continue_investigation','version_agent_summary','summarizing','summary_finalization')),
    ('生成报告',('render',)),
    ('校验并发布报告',('publication',)),
)
STARTUP_STEPS=(
    ('解析 Trace',('parse',)),
    ('识别启动窗口',('startup_discovery',)),
    ('启动逐次分析',('startup',)),
    ('校验并发布报告',('publication',)),
)
WINDOW_STEPS=(
    ('区间分析',('windows',)),
    ('校验并发布报告',('publication',)),
)
PREPARE_STEPS=(
    ('下载输入',('download',)),
    ('扫描输入',('input_discovery',)),
    ('校验输入',('input_identity','input_hash')),
)
PLANS={'trace':TRACE_STEPS,'startup':STARTUP_STEPS,'windows':WINDOW_STEPS,'prepare':PREPARE_STEPS}
# 'parse' is deliberately absent from both: the startup and trace pipelines both
# emit it, so it is resolved by the submitted analysis kind instead.
TRACE_STAGES=frozenset(stage for _,stages in TRACE_STEPS for stage in stages
                       if stage not in ('publication','parse'))
STARTUP_STAGES=frozenset(stage for _,stages in STARTUP_STEPS for stage in stages
                         if stage not in ('publication','parse'))
WINDOW_STAGES=frozenset(stage for _,stages in WINDOW_STEPS for stage in stages
                        if stage not in ('publication',))
ROUND_PREFIX='deep_population_validation_round_'


def _positive(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and value>0


def _announces_only(execution):
    """True for a start marker: zero done and no total to count against.

    The pre-parse ``startup`` event reports finished=0 with no total, so it must
    not jump a startup task to its last analysis step. Stages that merely omit
    finished (``scope_catalog``, ``import``) still carry a position.
    """
    finished=execution.get('finished')
    return (isinstance(finished,(int,float)) and not isinstance(finished,bool) and finished==0
            and not _positive(execution.get('total')))


def _matches(stage,stages):
    return any(stage==name or (name==ROUND_PREFIX and stage.startswith(ROUND_PREFIX))
               for name in stages)


def plan_key(job_kind,analysis_kind,stage):
    """Which ordered table explains this stage."""
    if job_kind=='prepare':return 'prepare'
    if _matches(stage,TRACE_STAGES):return 'trace'
    if stage in STARTUP_STAGES:return 'startup'
    if stage in WINDOW_STAGES:return 'windows'
    return 'startup' if analysis_kind=='startup' else 'trace'


def step_projection(job_kind,analysis_kind,execution):
    """Project execution_progress onto {step_index,step_total,step_label}.

    Returns {} when the stage belongs to no table (the console then keeps its
    per-stage display) or when the snapshot only announces a phase.
    """
    if not isinstance(execution,dict):return {}
    stage=execution.get('stage')
    if not isinstance(stage,str) or not stage:return {}
    if _announces_only(execution):return {}
    steps=PLANS[plan_key(job_kind,analysis_kind,stage)]
    for index,(label,stages) in enumerate(steps,1):
        if _matches(stage,stages):
            return dict(step_index=index,step_total=len(steps),step_label=label)
    return {}
