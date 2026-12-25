"""Use the offline frame card's own selection code for saved report summaries."""
import json
from functools import lru_cache


VERSION = "card-ledger-heads/19"


@lru_cache(maxsize=1)
def _projection_source():
    from ..reporting import ReportRenderer
    script = (ReportRenderer().static_dir / 'report.js').read_text('utf8')
    start = script.index('// BEGIN SHARED FRAME PROJECTION')
    end = script.index('// END SHARED FRAME PROJECTION', start)
    return script[start:end]


def load_point_formatter():
    """Format operation evidence with the same point labels as frame cards."""
    import quickjs
    source = _projection_source()
    start = source.index('function causeClusterKey(')
    end = source.index('function frameCostLabels(', start)
    return quickjs.Context().eval(source[start:end] + 'loadPointTitle')


_SELECT_HEADS = """
    (text => {
      const card = JSON.parse(text);
      const head = rows => {
        const row = rows?.[0];
        if (!row) return null;
        if (row.domain === 'frame_local_absolute')
          return {label:row.root_cause, impact_us:null, mechanism:row.root_cause_id, evidence:row.evidence};
        const worker = row.waitDetails?.[0];
        const evidence = worker ? [row.evidence,worker.title,worker.text].filter(Boolean).join('\\n') : row.evidence;
        return {label:row.root_cause, impact_us:row.impact_us,
          mechanism:row.attribution_group, evidence};
      };
      const difference = framePairAttribution(card);
      const qualified = [];
      const single = frameAttributionRows(card.target,false,false,false,qualified);
      const changes = ['measured','new_frame'].includes(difference?.status)
        ? displayedFrameRows(card,false,single) : null;
      // Keys follow operation_behavior_report.issue_operands. Use the displayed
      // rows after thresholding, reconciliation and TOP selection.
      const keys = rows => rows?.flatMap(row => {
        const {fn,lock,worker,part,workerFn,workerRemainder,role}=row.traceBinding||{};
        const group=row.attribution_group;
        if(fn)return [['load',fn.role,fn.name]];
        if(group==='load'&&role&&row.root_cause_id==='unknown_cpu_execution')return [['load',role,'unknown_cpu_execution']];
        if(lock)return [['lock',lock.role,...lock.lock_group]];
        if(worker){
          const identity=worker.single_worker_key??worker.worker_key??worker.thread_name;
          const key=[group,worker.role,worker.process_name??null,identity,worker.part];
          if(workerFn)key.push(workerFn.name);
          else if(workerRemainder)key.push(workerRemainder.root_cause_id||'unassigned');
          return [key];
        }
        if(group==='supply'&&part)return [[group,part]];
        if(group==='io')return [[group]];
        return [];
      });
      return JSON.stringify({
        single:head(single),
        single_keys:keys(single),
        qualified_keys:keys(qualified),
        difference_keys:keys(changes),
        baseline:card.baseline?.frame_information?.frame_attribution?.trace_truncation
          ? head(frameAttributionRows(card.baseline)) : undefined,
        difference:head(changes)
      });
    })
    """


def project_heads(cards):
    """One isolated JS context per batch. Only ledger rows and their evidence cross the boundary."""
    from ..report_html_projection import project_frame_fields
    select = None
    for card in cards:
        if not card or 'ledger_heads' in card:
            continue
        target = card.get('target') or {}
        info = target.get('frame_information') or {}
        ledger = target.get('frame_attribution') or info.get('frame_attribution')
        if not ledger or not ledger.get('totals_us') or not ledger.get('breakdown_us'):
            continue
        if select is None:
            import quickjs
            select = quickjs.Context().eval(_projection_source() + _SELECT_HEADS)
        baseline = card.get('baseline') or {}
        delta = (target.get('frame_attribution_difference') or info.get('frame_attribution_difference')
                 or (card.get('difference_investigation') or {}).get('frame_attribution_difference'))
        baseline_ledger=baseline.get('frame_attribution') or (baseline.get('frame_information') or {}).get('frame_attribution')
        data = dict(target=dict(frame_attribution=ledger, frame_attribution_difference=delta,
                                frame_local_observation=target.get('frame_local_observation'),
                                analysis_results=target.get('analysis_results')),
                    baseline=dict(frame_attribution=baseline_ledger),
                    baseline_match=card.get('baseline_match'), difference_results=card.get('difference_results'))
        if (baseline_ledger or {}).get('trace_truncation'):
            data['baseline'].update(analysis_results=baseline.get('analysis_results'),
                                    frame_local_observation=baseline.get('frame_local_observation'))
        # Include the same worker evidence, sparse work and cause details as the offline card.
        projected = project_frame_fields(data)
        heads = json.loads(select(json.dumps(projected, ensure_ascii=False, separators=(',', ':'))))
        if head := heads.pop('baseline', None):
            baseline['root_cause'] = head['label']
        if ledger.get('trace_truncation') and heads['single']:
            target['root_cause'] = heads['single']['label']
        card['ledger_heads'] = heads
