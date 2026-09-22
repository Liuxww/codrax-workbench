"""Independent scope previews from saved analysis artifacts, not another analyzer."""
from collections import defaultdict
import json
import logging
from pathlib import Path

from .case_batch_report import text, number, table, paired_chart, single_chart, advice_html, evidence_text, render_batch_report
from .report_recovery import atomic_text
from .finding_links import organize_findings, aggregate_scope_findings, finding_eligibility
from .function_change import change_title
from .system_perspectives import compare_system_observations, compare_jank_thread_loads
from .scope_evidence import compact_evidence


TIMELINE_STYLE = """
.timeline-legend{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;margin:8px 0 10px;font-size:12px;color:#475569}
.timeline-legend span{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.timeline-swatch{display:inline-block;width:14px;height:8px;border-radius:3px;background:var(--legend-color)}
.timeline-swatch.event{width:8px;height:8px;border-radius:50%}
.timeline-swatch.window{height:10px;background:#f6c86d;border-left:2px solid #d78b22;opacity:.72}
"""


EVIDENCE_STYLE = """
.manual-review{margin-top:28px;padding-top:20px;border-top:1px solid #dfe5ec}
.manual-review table,.manual-review th,.manual-review td,.manual-review td span{font-size:13px!important;line-height:1.6}
.manual-review th,.manual-review td{padding:10px 12px!important;vertical-align:top}
.review-location+.review-location{margin-top:10px;padding-top:8px;border-top:1px solid #e5e9ef}
.review-location small{display:block;color:#64748b;font-size:12px;line-height:1.5}
.scope-data-group{margin:24px 0 0}
.scope-data-group>h3{margin:0 0 12px}
.scope-data-group>.table-wrap{margin:8px 0 0}
.scope-data-group>svg{display:block;width:100%;max-width:1040px;height:auto;max-height:none;margin:0}
.scope-data-group>.chart{padding-bottom:4px}
.scope-problem-group{margin-top:32px;padding-top:24px;border-top:1px solid #dfe5ec}
.scope-problem-group>h3{margin:0 0 16px}
.scope-problem-group>.scope-issues{margin-top:12px}
.scope-issues>table{table-layout:fixed;min-width:860px}
.scope-issues>table>thead>tr>th{padding:10px 8px;font-size:13px;line-height:1.45}
.scope-issues>table>thead>tr>th:nth-child(1){width:23%}
.scope-issues>table>thead>tr>th:nth-child(2){width:32%}
.scope-issues>table>thead>tr>th:nth-child(3){width:9%;white-space:normal}
.scope-issues>table>thead>tr>th:nth-child(4){width:10%;white-space:normal}
.scope-issues>table>thead>tr>th:nth-child(5){width:26%}
.scope-issues>table>tbody>tr:not(.problem-detail-row)>td{padding:14px 10px 6px;font-size:13px;line-height:1.55}
.scope-issues .problem-title{font-weight:650;color:#1e293b}
.scope-issues .impact-value{font-size:inherit;font-weight:700;color:#b34c3f;font-variant-numeric:tabular-nums}
.scope-issues .unknown-benefit{font-size:12px;color:#94a3b8}
.scope-issues .problem-detail-row>td{padding:0 10px 10px;background:#fff}
.scope-issues .evidence-details{margin:0}
.evidence-compact{font-variant-numeric:tabular-nums}
.evidence-compact .evidence-grid{display:grid;grid-template-columns:1.3fr 1fr 1fr 1fr;gap:5px;align-items:center;margin:5px 0}
.evidence-compact .evidence-grid-head{color:#64748b;font-size:11px;text-align:right;margin:0 0 6px}
.evidence-compact .evidence-grid-head>span:first-child{text-align:left}
.evidence-compact .evidence-value{position:relative;text-align:right;padding:3px 4px;white-space:nowrap;overflow:hidden}
.evidence-value b{position:relative;z-index:1;font-weight:600;color:#334155}
.evidence-compact .evidence-delta{text-align:right;white-space:nowrap;font-weight:700;color:#475569}
.evidence-compact .evidence-increase{color:#b34c3f}
.evidence-compact .evidence-metric{font-size:12px;color:#526176;line-height:1.25}
.evidence-metric em{font-style:normal;color:#94a3b8;font-size:10px;margin-left:3px}
.evidence-note{display:block;color:#718096;font-size:11px;margin-top:7px}
.scope-issues table{font-size:13px}
.scope-issues table :is(th,td,span,b,strong,small,em,summary,div,p,a){font-size:inherit}
.problem-focus .focus-finding{display:grid;grid-template-columns:24px minmax(0,1fr) auto;gap:10px;align-items:start;padding:13px 0;border-bottom:1px solid #e0e8f0}
.problem-focus .focus-finding:last-of-type{border-bottom:0}
.problem-focus .focus-rank{background:#e1ebf8;border-radius:5px;text-align:center;font-size:12px;line-height:24px;color:#335d91}
.problem-focus .focus-title{font-size:15px;line-height:1.5;font-weight:650;text-decoration:none;display:block;color:#244b79}
.problem-focus .focus-title:hover{text-decoration:underline}
.problem-focus .focus-delta{display:block;font-size:12px;color:#64748b;margin-top:5px}
.focus-delta b{color:#b34c3f;font-variant-numeric:tabular-nums}
.problem-focus .focus-impact{text-align:right;white-space:nowrap;font-size:12px;color:#64748b}
.focus-impact b{color:#244b79;font-size:22px;font-weight:750;font-variant-numeric:tabular-nums}
.problem-focus .focus-pending{margin:8px 0 0;font-size:12px;color:#64748b}
"""


def system_tables(observations):
    labels={'supply':('运行供给','running 加权均值'),'running':('主线程负载','每采集帧 running ms'),
            'load':('高负载线程','每采集帧等效大核运行 ms'),'priority':('调度优先级','取值范围，数值越大优先级越高'),
            'io':('IO 文件','每采集帧访问次数'),'caller':('Caller','每采集帧累计 ms')}
    output='<h3>系统指标与资源差异（已采集帧）</h3>'
    for view in compare_system_observations(observations):
        kind=view['kind']; label,unit=labels[kind]
        if kind=='load':
            output+='<h4>高负载线程 · 丢帧窗口对比</h4>'
            entries=compare_jank_thread_loads(observations)
            def difference(value):
                return '<span class="'+('delta-worse' if value is not None and value>0 else '')+'">'+('+' if value is not None and value>0 else '')+number(value)+'</span>'
            output+=table(['进程 / 线程','目标平均负载 ms','基线平均负载 ms','负载差值 ms',
                          '目标出现丢帧数','基线出现丢帧数','帧数差值','记录状态'],[
                [text(e['name']),number(e['target']),number(e['baseline']),difference(e['delta']),
                 number(e['target_frames']),number(e['baseline_frames']),difference(e['frame_delta']),text(e['status'])]
                for e in entries]) if entries else '<p class="muted">暂无丢帧窗口高负载线程数据。</p>'
            continue
        coverage=view['coverage']; total=view['total_frames']
        output+='<h4>'+label+'</h4><p class="muted">'+unit+' · 数据覆盖：目标 '+str(coverage['target'])+'/'+str(total['target'])+' 帧，基线 '+str(coverage['baseline'])+'/'+str(total['baseline'])+' 帧。</p>'
        if not view['entries']:
            output+='<p class="muted">已采集窗口中无记录。</p>' if any(coverage.values()) else '<p class="muted">尚未提供该视角的数据，不按零处理。</p>'
            continue
        rows=[]
        for e in view['entries']:
            if kind=='priority':
                def show(side):
                    values=e['ranges'].get(side)
                    return '—' if values is None else '；'.join(number(p)+'（'+str(n)+'条）' for p,n in e['priority_distributions'][side].items())
                delta='取值范围不同' if all(e['ranges'].values()) and e['ranges']['target']!=e['ranges']['baseline'] else '取值范围相同' if all(e['ranges'].values()) else '缺少可比数据'
                rows.append([text(e['name']),show('target'),show('baseline'),delta])
            else:
                delta=e['delta']
                rows.append([text(e['name']),number(e['target']),number(e['baseline']),('+' if delta is not None and delta>0 else '')+number(delta)])
                if kind in ('running','load','io','caller'):
                    rows[-1]+=[number(e['sample_totals']['target']),number(e['sample_totals']['baseline'])]
        headers=['对象','目标','基线','差异']
        if kind in ('running','load','io','caller'): headers+=['目标采样累计','基线采样累计']
        output+=table(headers,rows)
    return output


def problem_anchor(problem):
    from hashlib import sha256
    value=json.dumps([problem.get('scope'),problem.get('problem_id'),problem.get('title')],sort_keys=True,ensure_ascii=False)
    return 'problem-'+sha256(value.encode('utf-8')).hexdigest()[:16]


def display_problem(problem):
    """Apply current titles to saved artifacts without rerunning the analysis."""
    result=dict(problem)
    cause=problem.get('wait_cause_evidence') or {}
    if cause.get('code')=='cpu_competition' and cause.get('competitors'):
        competitors=cause['competitors']
        names='、'.join(str(item['thread']) for item in competitors[:3])
        more='等' if len(competitors)>3 else ''
        dependency=(cause.get('threads') or ['依赖线程'])[0]
        result['title']=f'{dependency}受{names}{more}高负载线程抢占，等待CPU增加'
    change=problem.get('change_evidence')
    if change:
        signature=next((e.get('signature') for e in problem.get('evidence',[])
                        if e.get('signature') and e['signature'][0]=='call'),None)
        if signature and len(signature)>2:
            pairs=[e['explanation'] for e in problem.get('evidence',[]) if e.get('explanation')]
            samples_only=not pairs
            pairs=pairs or change.get('example_pairs',[])
            result['title']=change_title(signature[2],change.get('kind',problem.get('change_kind','')),pairs)
            if samples_only and pairs and len(pairs)<(problem.get('impact',{}).get('affected_frames') or 0):
                result['title']+='（已核查样本）'
    return result


FILTER_SCRIPT = r"""
<script>
(() => {
  const app = document.getElementById('application-filter');
  const testcase = document.getElementById('case-filter');
  if (!app) return;
  const cards = [...document.querySelectorAll('article[data-app]')];
  const charts = [...document.querySelectorAll('[data-ranking-app]')];
  function refresh() {
    const selectedCase = testcase ? testcase.value : '';
    let visible = 0;
    for (const card of cards) {
      card.hidden = !((!app.value || card.dataset.app === app.value) &&
        (!selectedCase || card.dataset.case === selectedCase));
      if (!card.hidden) visible++;
    }
    for (const chart of charts) chart.hidden =
      chart.dataset.rankingApp !== app.value || chart.dataset.rankingCase !== selectedCase;
    document.getElementById('filter-status').textContent = '当前展示 ' + visible + ' 个分析范围';
  }
  function changeApp() {
    if (!testcase) { refresh(); return; }
    const names = [...new Set(cards.filter(c => !app.value || c.dataset.app === app.value)
      .map(c => c.dataset.case))];
    testcase.replaceChildren(new Option('全部用例', ''));
    for (const name of names) testcase.add(new Option(name, name));
    // Focus on one case initially; an explicit All option remains available.
    testcase.value = app.value && names.length ? names[0] : '';
    refresh();
  }
  app.addEventListener('change', changeApp);
  if (testcase) testcase.addEventListener('change', refresh);
  changeApp();
})();
</script>
"""

TOC_SCRIPT = r"""
<script>
(() => {
  const main = document.querySelector('main');
  const list = document.getElementById('report-directory');
  const sections = [...main.querySelectorAll('article, section.overview')];
  const expanded = new Map();
  sections.forEach((section, i) => {
    section.id = 'card-' + i;
    section.querySelectorAll('h3, [data-problem-title]').forEach((node, j) => {
      if (!node.id) node.id = 'card-' + i + '-item-' + j;
      node.tabIndex = -1;
    });
  });
  function link(label, id, kind) {
    const item = document.createElement('li');
    const a = document.createElement('a');
    a.textContent = label; a.href = '#' + id; a.className = kind;
    a.addEventListener('click', () => {
      list.querySelectorAll('a').forEach(x => x.removeAttribute('aria-current'));
      a.setAttribute('aria-current', 'location');
    });
    item.append(a); return item;
  }
  function branch(label, id, kind, children, defaultOpen) {
    if (!children.children.length) return link(label, id, kind);
    const item = document.createElement('li');
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    details.open = expanded.has(id) ? expanded.get(id) : defaultOpen;
    summary.append(link(label, id, kind).children[0]);
    details.addEventListener('toggle', () => expanded.set(id, details.open));
    details.append(summary, children); item.append(details);
    return item;
  }
  function update() {
    list.replaceChildren();
    for (const section of sections) {
      if (section.hidden) continue;
      const heading = section.querySelector('h2');
      const children = document.createElement('ul');
      let group = null;
      let problems = document.createElement('ul');
      function finishGroup() {
        if (group) children.append(branch(group.textContent, group.id, 'toc-section', problems, false));
      }
      for (const node of section.querySelectorAll('h3, [data-problem-title]')) {
        if (node.hasAttribute('data-problem-title')) {
          (group ? problems : children).append(link(node.dataset.problemTitle || node.textContent, node.id, 'toc-problem'));
        } else {
          finishGroup(); group = node; problems = document.createElement('ul');
        }
      }
      finishGroup();
      let label = heading ? heading.textContent : '数据概览';
      if (section.hasAttribute('data-toc-tail')) {
        const app = document.getElementById('application-filter');
        const testcase = document.getElementById('case-filter');
        label = [app && app.value === section.dataset.app ? '' : section.dataset.app,
          testcase && testcase.value === section.dataset.case ? '' : section.dataset.case,
          section.dataset.tocTail].filter(Boolean).join(' / ');
      }
      list.append(branch(label, section.id, 'toc-card', children, true));
    }
  }
  new MutationObserver(update).observe(main, {subtree:true, attributes:true, attributeFilter:['hidden']});
  update();
})();
</script>
"""

TOC_STYLE = '''
html{scroll-behavior:smooth} [id]{scroll-margin-top:20px}
.report-sidebar{position:fixed;left:16px;top:20px;bottom:20px;width:238px;overflow:auto;
background:white;border:1px solid #dfe5ec;border-radius:10px;padding:16px;box-sizing:border-box}
.report-sidebar nav{display:block;margin:12px 0}.report-sidebar ul{list-style:none;padding:0;margin:0}
.report-sidebar ul ul{padding-left:12px;border-left:1px solid #e2e8f0;margin:4px 0 16px}
.report-sidebar a{display:block;padding:6px 8px;line-height:1.5;text-decoration:none;border-radius:4px}
.report-sidebar summary{cursor:pointer;color:#64748b;line-height:1.5}
.report-sidebar summary a{display:inline;padding:3px 2px;overflow-wrap:anywhere}
.report-sidebar details{margin:8px 0}.report-sidebar summary:focus-visible{outline:2px solid #477ac0}
.problem-detail-row>td:first-child{max-width:none;padding-top:0;background:#fafbfd}
.problem-detail-row table{min-width:620px;font-size:12px}.problem-detail-row th,.problem-detail-row td{padding:8px 12px}
.problem-detail-row h4{margin:12px 0 8px}.delta-worse{color:#b34539;font-weight:600}.delta-better{color:#287564;font-weight:600}
.problem-detail-row .table-wrap{max-height:340px;overflow:auto;border:1px solid #dfe5ec;border-radius:6px}
.problem-detail-row thead th{position:sticky;top:0;z-index:1}
.problem-detail-row tbody tr:nth-child(even){background:#f1f5f9}
.problem-detail-row tbody tr:hover{background:#eaf1fb}
.numeric-table td:not(:first-child),.numeric-table th:not(:first-child){text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.numeric-table td:first-child{font-family:monospace;font-size:12px;min-width:170px}
.problem-focus a{font-weight:600;text-decoration:none}.problem-focus a:hover{text-decoration:underline}
.problem-title{font-weight:600;line-height:1.7}.impact-value{font-size:20px;font-weight:650;color:#2456a6;white-space:nowrap}
.unknown-benefit{font-size:12px;color:#64748b;white-space:nowrap}
.scope-metrics{display:flex;flex-wrap:wrap;gap:12px 28px;margin:12px 0 20px;font-variant-numeric:tabular-nums}
.scope-metrics span{color:#64748b}.scope-metrics strong{font-size:22px;color:#203344;margin-left:8px}
.toc-card{font-weight:700}.toc-section{font-size:13px;color:#526176}.toc-problem{font-size:12px;color:#526176}
.report-sidebar a:hover,.report-sidebar a[aria-current]{background:#eaf1fb;color:#2456a6}
main{margin-left:278px;margin-right:24px;max-width:none}
[data-problem-title]{display:block} [data-problem-title]:target{background:#fff0c2;outline:2px solid #ddb85a}
article:target{border-color:#477ac0} h3:target{background:#eaf1fb}
@media(max-width:900px){.report-sidebar{position:relative;left:auto;top:auto;bottom:auto;width:auto;
margin:16px;max-height:240px}main{margin:0 16px}}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
'''


def scope_filters(ordered, groups, mode, title, *, case_filter=True):
    apps=list(dict.fromkeys(k[0] for k in ordered))
    first=ordered[0][:2] if ordered else ('','')
    if not case_filter: first=(first[0],'')
    controls='<section class="scope-filters"><label>应用 <select id="application-filter"><option value="">全部应用</option>'
    controls+=''.join('<option value="'+text(app)+'"'+(' selected' if app==first[0] else '')+'>'+text(app)+'</option>' for app in apps)
    controls+='</select></label>'
    if case_filter:
        controls+='<label>用例 <select id="case-filter"><option value="">全部用例</option></select></label>'
    controls+='<span id="filter-status" role="status"></span></section>'
    # Pre-render each selection using the same chart routine and shared scale.
    selections=[('','')]+[(app,'') for app in apps]
    if case_filter:
        selections+=list(dict.fromkeys(k[:2] for k in ordered))
        selections+= [('',case) for case in dict.fromkeys(k[1] for k in ordered)]
    for app,case in selections:
        keys=[k for k in ordered if (not app or k[0]==app) and (not case or k[1]==case)]
        items=[(' / '.join(part for part in (
            '' if app else k[0], '' if case else k[1], k[3] if len(k)>3 else '') if part),
            counts(groups[k]['target']),counts(groups[k]['baseline']) if mode=='difference' else None) for k in keys]
        chart=paired_chart(items) if mode=='difference' else single_chart([(k,t) for k,t,b in items])
        controls+='<section class="overview" data-ranking-app="'+text(app)+'" data-ranking-case="'+text(case)+'"'+(' hidden' if (app,case)!=first else '')+'><h2>'+title+' · 丢帧分布</h2>'+chart+'</section>'
    return controls


def identity(row):
    return str(row['trace_id'])+'::'+str(row.get('analysis_frame_id',row['frame_id']))


def scope_key(row, level, operations):
    from .operation_normalization import operation_key
    key=(row['application_name'],)
    if level!='application': key+=(row['test_case_name'],)
    if level=='operation':
        op=operations[operation_key(row)]
        key+=(str(op['operation_index']),op['operation_name'])
    return key


def timeline(sides, event_sides=None, *, baseline_available=None):
    """Pair target/baseline lanes by trial and mark measured difference windows."""
    event_sides=event_sides or {}
    if baseline_available is None:
        baseline_available = 'baseline' in sides
    grouped={side:defaultdict(list) for side in ('target','baseline')}
    grouped_events={side:defaultdict(list) for side in ('target','baseline')}
    for side in grouped:
        for row in sides.get(side,[]): grouped[side][str(row['test_case_execution_id'])].append(row)
        for event in event_sides.get(side,[]):
            grouped_events[side][str(event['test_case_execution_id'])].append(event)
    trials=sorted(set(grouped['target'])|set(grouped['baseline']))
    lanes=[(side,trial,grouped[side].get(trial,[])) for trial in trials
           for side in ('target','baseline') if grouped[side].get(trial)]
    width=820; left=170
    def lane_span(side,trial,rows):
        start=min(r['_operation_start'] for r in rows)
        ends=[r['frame_start_time_us']+r['frame_duration_ms']*1000 for r in rows]
        ends += [e.get('event_end_time_us') or e.get('event_start_time_us') for e in grouped_events[side].get(trial,[])]
        return max(ends)-start
    span=max([lane_span(side,trial,rows) for side,trial,rows in lanes]+[1])
    lane_height=48; trial_gap=42
    trial_order={trial:index for index,trial in enumerate(trials)}
    chart_height=65+len(lanes)*lane_height+len(trials)*trial_gap
    svg=f'<svg role="img" aria-label="同一执行目标与基线对比的帧耗时时间轴" viewBox="0 0 1040 {chart_height}">'
    for i in range(5):
        x=left+width*i/4
        svg+=f'<text x="{x}" y="20" fill="#64748b" font-size="12">{span*i/4/1000:.0f} ms</text>'
    lane_index={(side,trial):index for index,(side,trial,_) in enumerate(lanes)}
    def lane_y(side,trial):
        return 66+lane_index[(side,trial)]*lane_height+trial_order[trial]*trial_gap
    # One rounded block is one trial.  Alternating backgrounds and real gaps
    # prevent a baseline lane from visually attaching to the next trial.
    for trial_index,trial in enumerate(trials):
        ys=[lane_y(side,trial) for side in ('target','baseline') if (side,trial) in lane_index]
        if not ys: continue
        top=min(ys)-33; bottom=max(ys)+34
        fill='#f8fafc' if trial_index%2==0 else '#f1f5f9'
        svg+=f'<rect class="trial-block" x="2" y="{top}" width="1034" height="{bottom-top}" rx="8" fill="{fill}" stroke="#cbd5e1"/>'
        target_rows=grouped['target'].get(trial,[])
        baseline_rows=grouped['baseline'].get(trial,[])
        target_count=sum(r['_jank'] for r in target_rows) if target_rows else None
        baseline_count=sum(r['_jank'] for r in baseline_rows) if baseline_available else None
        delta=target_count-baseline_count if target_count is not None and baseline_count is not None else None
        delta_text=('+' if delta is not None and delta>0 else '')+number(delta)
        delta_style=' fill="#c62828" font-weight="700"' if delta is not None and delta>0 else ''
        svg+=f'<text class="trial-block-label" x="10" y="{min(ys)-13}" fill="#334155" font-size="12">{text(trial)}</text>'
        svg+=f'<text class="trial-jank-summary" x="{left}" y="{min(ys)-13}" fill="#334155" font-size="12">目标 {number(target_count)} 帧｜基线 {number(baseline_count)} 帧｜差值 <tspan{delta_style}>{delta_text} 帧</tspan></text>'
    has_difference=False
    # Difference windows use the same relative-time buckets as the frame marks.
    # A window is highlighted when target has more jank in the bucket, or its
    # P90 frame duration is materially worse (>=2 ms and >=20%).  This is a
    # visual locator, not a root-cause claim.
    def bucketed(rows,count):
        result=defaultdict(list)
        for row in rows:
            offset=max(0,row['frame_start_time_us']-row['_operation_start'])
            result[min(count-1,int(offset*count/span))].append(row)
        return result
    def p90(rows):
        values=sorted(float(r['frame_duration_ms']) for r in rows)
        return values[min(len(values)-1,int((len(values)-1)*.9))] if values else None
    for trial in trials:
        target,baseline=grouped['target'].get(trial,[]),grouped['baseline'].get(trial,[])
        if not target or not baseline: continue
        count=min(120,max(1,len(target),len(baseline)))
        tb,bb=bucketed(target,count),bucketed(baseline,count)
        changed=[]
        for bucket in range(count):
            tr,br=tb.get(bucket,[]),bb.get(bucket,[])
            if not tr or not br: continue
            tj=sum(r['_jank'] for r in tr); bj=sum(r['_jank'] for r in br)
            tp,bp=p90(tr),p90(br)
            if tj>bj or (tp-bp>=max(2.0,bp*.2)):
                changed.append((bucket,tj-bj,tp-bp))
        runs=[]
        for bucket,jank_delta,duration_delta in changed:
            # One quiet visual bucket between two changes is normally the same
            # human-readable episode, not two unrelated incidents.
            if runs and bucket<=runs[-1][-1][0]+2: runs[-1].append((bucket,jank_delta,duration_delta))
            else: runs.append([(bucket,jank_delta,duration_delta)])
        # Keep the timeline readable: mark the three strongest episodes for one
        # execution while retaining every frame in the detail table.
        runs=sorted(runs,key=lambda run:(sum(max(0,v[1]) for v in run),
                    max(v[2] for v in run),len(run)),reverse=True)[:3]
        runs.sort(key=lambda run:run[0][0])
        y=min(lane_y('target',trial),lane_y('baseline',trial))-4
        for run in runs:
            has_difference=True
            first,last=run[0][0],run[-1][0]
            x=left+width*first/count; w=max(2,width*(last-first+1)/count)
            jd=sum(v[1] for v in run); dd=max(v[2] for v in run)
            svg+=f'<rect class="difference-window" x="{x:.2f}" y="{y}" width="{w:.2f}" height="{lane_height*2-8}" rx="4" fill="#f6c86d" opacity=".24"><title>重点差异区间 · 丢帧差值 {jd:+d} · P90耗时最大增加 {dd:.2f} ms</title></rect>'
            svg+=f'<line x1="{x:.2f}" x2="{x:.2f}" y1="{y}" y2="{y+lane_height*2-8}" stroke="#d78b22" stroke-width="2"/>'
    for index,(side,trial,rows) in enumerate(lanes):
        y=lane_y(side,trial)
        svg+=f'<text class="lane-label" data-trial="{text(trial)}" x="105" y="{y+12}" font-size="13">{"目标" if side=="target" else "基线"}</text>'
        svg+=f'<line x1="{left}" x2="990" y1="{y+18}" y2="{y+18}" stroke="#e2e8f0"/>'
        # A real run can contain tens of thousands of frames in one lane.  The
        # chart is evidence, not a DOM dump: calculate with every frame, then
        # aggregate only the visual marks to roughly one mark per screen pixel
        # bucket.  Jank counts and the worst duration remain visible in the
        # tooltip, so aggregation cannot make a problematic bucket look normal.
        # 120 marks per lane is enough to expose clusters and isolated spikes
        # at the report's 820 px drawing width while keeping a multi-application
        # offline report responsive.
        bucket_count=min(120,max(1,len(rows)))
        buckets=bucketed(rows,bucket_count)
        for bucket,items in sorted(buckets.items()):
            start=min(r['frame_start_time_us']-r['_operation_start'] for r in items)
            end=max(r['frame_start_time_us']-r['_operation_start']+r['frame_duration_ms']*1000 for r in items)
            x=left+width*start/span
            w=max(1,width*(end-start)/span)
            jank=sum(1 for r in items if r['_jank'])
            color='#c65d51' if jank else '#477ac0' if side=='target' else '#a4b1c2'
            worst=max(float(r['frame_duration_ms']) for r in items)
            def frame_label(row):
                name=row.get('function_name')
                return str(name) if name is not None and str(name).strip() else '帧 '+str(row['frame_id'])
            names=list(dict.fromkeys(frame_label(r) for r in sorted(items,key=lambda r:-float(r['frame_duration_ms']))))
            hint=(f"包含 {len(items)} 帧｜其中丢帧 {jank} 帧｜最大耗时 {worst:.2f} ms"
                  +' · '+ '、'.join(names[:3])+(' 等' if len(names)>3 else '')
                  if len(items)>1 else
                  f"{frame_label(items[0])} · {worst:.2f} ms · {'丢帧' if jank else '未丢帧'}")
            svg+=f'<rect class="timeline-frame" x="{x:.2f}" y="{y}" width="{w:.2f}" height="16" rx="2" fill="{color}"><title>{text(hint)}</title></rect>'
        operation_start=min(r['_operation_start'] for r in rows)
        colors={'click':'#7c3aed','swipe':'#0f9d8a','start':'#16a34a','resume':'#22c55e',
                'pause':'#f59e0b','stop':'#64748b'}
        for event in grouped_events[side].get(trial,[]):
            kind=str(event.get('event_type') or '').lower()
            color=colors.get(kind,'#334155')
            event_start=max(0,float(event['event_start_time_us'])-operation_start)
            event_end=max(event_start,float(event.get('event_end_time_us') or event['event_start_time_us'])-operation_start)
            x=left+width*event_start/span
            hint=f"{kind} · {event.get('thread_name','')} · {event_start/1000:.2f} ms"
            if event_end>event_start:
                w=max(3,width*(event_end-event_start)/span)
                svg+=f'<rect class="timeline-event" x="{x:.2f}" y="{y+21}" width="{w:.2f}" height="6" rx="3" fill="{color}"><title>{text(hint)} · 持续 {(event_end-event_start)/1000:.2f} ms</title></rect>'
            else:
                svg+=f'<line class="timeline-event" x1="{x:.2f}" x2="{x:.2f}" y1="{y+19}" y2="{y+30}" stroke="{color}" stroke-width="2"><title>{text(hint)}</title></line>'
                svg+=f'<circle class="timeline-event" cx="{x:.2f}" cy="{y+24.5}" r="3.5" fill="{color}"><title>{text(hint)}</title></circle>'
    present_events=[]
    for kind in ('click','swipe','start','resume','pause','stop'):
        if any(str(e.get('event_type') or '').lower()==kind for values in grouped_events.values() for events in values.values() for e in events):
            present_events.append(kind)
    labels={'click':'点击','swipe':'滑动','start':'生命周期 Start','resume':'生命周期 Resume',
            'pause':'生命周期 Pause','stop':'生命周期 Stop'}
    colors={'click':'#7c3aed','swipe':'#0f9d8a','start':'#16a34a','resume':'#22c55e','pause':'#f59e0b','stop':'#64748b'}
    legend='<div class="timeline-legend" role="list" aria-label="时间轴图例">'
    legend+='<span role="listitem"><i class="timeline-swatch" style="--legend-color:#477ac0"></i>目标正常帧</span>'
    legend+='<span role="listitem"><i class="timeline-swatch" style="--legend-color:#a4b1c2"></i>基线正常帧</span>'
    legend+='<span role="listitem"><i class="timeline-swatch" style="--legend-color:#c65d51"></i>丢帧</span>'
    if has_difference:
        legend+='<span role="listitem"><i class="timeline-swatch window"></i>重点差异区间</span>'
    for kind in present_events:
        legend+=f'<span role="listitem"><i class="timeline-swatch event" style="--legend-color:{colors[kind]}"></i>{labels[kind]}</span>'
    return legend+'</div>'+svg+'</svg>'


def counts(rows):
    return len({identity(r) for r in rows if r['_jank']})


def evidence_summary(problem):
    """Short factual reading, with an explicit sample qualifier (not all-frame claims)."""
    waiting=problem.get('wait_change_evidence') or {}
    wait_cause=problem.get('wait_cause_evidence') or {}
    change=problem.get('change_evidence') or {}
    if problem.get('source_locations') and (waiting or change):
        field='wait_change' if waiting else 'explanation'
        # Aggregate from all measured members, never the capped example_pairs.
        pairs=[e[field] for e in problem.get('evidence',[]) if e.get(field)]
        measurements=[]
        for pair in pairs:
            t,b=pair.get('target') or {},pair.get('baseline') or {}
            metric='duration_ms' if waiting else 'total_ms'
            if isinstance(t.get(metric),(int,float)) and isinstance(b.get(metric),(int,float)):
                measurements.append(t[metric]-b[metric])
        if measurements:
            low,high=min(measurements),max(measurements)
            value=number(low) if abs(high-low)<1e-6 else number(low)+'～'+number(high)
            return f"已合并 {len(problem['source_locations'])} 个操作执行问题记录；{len(measurements)} 个已核查帧的{'等待' if waiting else '函数'}耗时差值为 {value} ms（目标－基线）。"
    pairs=waiting.get('example_pairs',[]) or change.get('example_pairs',[])
    pair=next((p for p in pairs if p.get('target') and p.get('baseline')),None)
    if pair:
        t,b=pair['target'],pair['baseline']
        if waiting:
            line=f"已核查样本：等待时长目标 {number(t['duration_ms'])} ms / 基线 {number(b['duration_ms'])} ms。"
            deltas=pair.get('state_delta_ms') or {}
            positives={s:v for s,v in deltas.items() if v>0}
            if positives:
                kind=str(waiting.get('kind') or '')
                expected=kind[:-len('_increase')] if kind.endswith('_increase') else None
                state=expected if expected in positives else max(positives,key=positives.get)
                labels={'running':'线程执行','runnable':'等待 CPU','sleep':'Sleep 等待','d':'D 状态','io':'IO 等待'}
                line+=f"已知状态中增量最大的是{labels[state]}：增加 {number(positives[state])} ms。"
            elif t.get('count',0)>b.get('count',0):
                line+=f"等待次数目标 {number(t['count'])} / 基线 {number(b['count'])}。"
            else:
                line+='等待构成尚不明确。'
            if wait_cause.get('summary'):
                line=text(wait_cause['summary'])+' '+line
            return line
        line=f"已核查样本：函数总耗时目标 {number(t['total_ms'])} ms / 基线 {number(b['total_ms'])} ms。"
        if t['count']!=b['count']:
            line+=f"调用次数目标 {number(t['count'])} / 基线 {number(b['count'])}。"
        else:
            line+=f"调用次数不变，单次耗时目标 {number(t['mean_ms'])} ms / 基线 {number(b['mean_ms'])} ms。"
        return line
    interval=problem.get('interval_evidence')
    single=next((e['profile'] for e in (problem.get('single_dataset_evidence') or {}).get('examples',[]) if e.get('profile')),None)
    if single:
        return f"已核查样本：{'函数总耗时' if 'total_ms' in single else '依赖等待时长'} {number(single.get('total_ms',single.get('duration_ms')))} ms，{number(single.get('count'))} 次。单组数据，不代表相对历史劣化。"
    if interval:
        return f"对应区间丢帧：目标 {number(interval['target_janks'])} 帧 / 基线 {number(interval['baseline_janks'])} 帧。"
    direction=problem.get('direction_evidence') or {}
    measurements=direction.get('measurements',[])
    if measurements:
        m=measurements[0]; unit=direction.get('unit','ms')
        return f"已核查样本：{direction.get('label','指标')}，目标 {number(m.get('target'))} / 基线 {number(m.get('baseline'))} {unit}。"
    verification=problem.get('verification')
    if verification:
        return f"逐帧核查：{len(verification.get('hit_frame_keys',[]))} 帧命中，{len(verification.get('unknown_frame_keys',[]))} 帧待确认。"
    return '已记录该范围的异常现象，具体数据见明细。'


def evidence_tables(problem, mode):
    """Structured comparisons, preserving missing values rather than inventing zero."""
    wait=problem.get('wait_change_evidence')
    change=problem.get('change_evidence')
    field='wait_change' if wait else 'explanation'
    pairs=[dict(e[field],frame_key=e.get('frame_key','—')) for e in problem.get('evidence',[]) if e.get(field)]
    pairs=pairs or (wait or change or {}).get('example_pairs',[])
    rows=[]; children=[]; states=[]
    def frame_cell(value):
        raw=str(value)
        display=raw.partition('::')[2] if '::' in raw else raw
        return '<span title="'+text(raw)+'">'+text(display)+'</span>'
    def add(frame,label,t,b):
        delta=t-b if isinstance(t,(int,float)) and isinstance(b,(int,float)) else None
        color='delta-worse' if delta is not None and delta>0 else 'delta-better' if delta is not None and delta<0 else ''
        value=('+' if delta is not None and delta>0 else '')+number(delta)
        states.append([frame_cell(frame),text(label),number(t),number(b),'<span class="'+color+'">'+value+'</span>'])
    metric='duration_ms' if wait else 'total_ms'
    def delta_key(pair):
        t,b=pair.get('target') or {},pair.get('baseline') or {}
        return t[metric]-b[metric] if isinstance(t.get(metric),(int,float)) and isinstance(b.get(metric),(int,float)) else float('-inf')
    pairs=sorted(pairs,key=delta_key,reverse=True)
    def delta_cell(t,b):
        if not isinstance(t,(int,float)) or not isinstance(b,(int,float)): return '—'
        d=t-b
        return '<span class="'+('delta-worse' if d>0 else 'delta-better' if d<0 else '')+'">'+('+' if d>0 else '')+number(d)+'</span>'
    for pair in pairs:
        t,b=pair.get('target') or {},pair.get('baseline') or {}; frame=pair.get('frame_key','—')
        rows.append([frame_cell(frame),number(t.get(metric)),number(b.get(metric)),delta_cell(t.get(metric),b.get(metric)),
                     number(t.get('count')),number(b.get('count')),delta_cell(t.get('count'),b.get('count'))])
        if not wait:
            rows[-1]+=[number(t.get('mean_ms')),number(b.get('mean_ms'))]
        if wait:
            for key,label in [('running','执行'),('runnable','等待 CPU'),('sleep','Sleep 等待'),('d','D 状态'),('io','IO 等待')]:
                ts,bs=t.get('states_ms') or {},b.get('states_ms') or {}
                if key in ts or key in bs: add(frame,label+'（ms）',ts.get(key),bs.get(key))
        for child in (pair.get('child_breakdown') or {}).get('children',[]):
            ct,cb=child.get('target') or {},child.get('baseline') or {}
            children.append([frame_cell(frame),text(child['name']),number(ct.get('duration_ms')),number(cb.get('duration_ms')),number(child.get('delta_ms')),number(ct.get('count')),number(cb.get('count'))])
    if not rows:
        return '<p>'+text(evidence_text(problem,mode))+'</p>'
    label='等待' if wait else '总'
    count_label='阻塞次数' if wait else '函数调用次数'
    headers=['目标帧',f'目标{label}耗时 ms',f'基线{label}耗时 ms','耗时差值 ms',
             '目标'+count_label,'基线'+count_label,count_label+'差值']
    if not wait: headers+=['目标单次 ms','基线单次 ms']
    out='<h4>逐帧对比</h4><div class="numeric-table">'+table(headers,rows)+'</div>'
    if states:
        out+='<h4>等待期间的调度状态</h4>'+table(['帧','指标','目标','基线','差值'],states)
    if children:
        out+='<h4>子函数对比</h4>'+table(['目标帧','函数','目标耗时 ms','基线耗时 ms','差值 ms','目标函数调用次数','基线函数调用次数'],children)
    return out


def jank_reconciliation(results, sides):
    """Show the count ledger without presenting matched changes as causal proof."""
    keys={side:{identity(r) for r in values} for side,values in sides.items()}
    entries={}
    for result in results:
        for row in (result.get('jank_delta') or {}).get('rows',[]):
            t,b=row.get('target_frame_key'),row.get('baseline_frame_key')
            if ((t is None or t in keys.get('target',set())) and
                    (b is None or b in keys.get('baseline',set()))):
                entries[(t,b)]=row
    if not entries: return ''
    categories=[('new','已匹配：基线不丢帧'),('persistent','已匹配：基线也丢帧'),
        ('unmatched_target','未匹配到基线帧')]
    rows=[]
    for kind,label in categories:
        selected=[r for r in entries.values() if r['kind']==kind]
        rows.append([label,number(len(selected))])
    return '<details class="evidence-details"><summary>目标丢帧匹配情况</summary>'+table(['匹配结果','目标丢帧数'],rows)+'</details>'


def issues(problems, mode, limit=None):
    ordered=sorted(problems,key=lambda p:-(p.get('impact',{}).get('affected_frames') or 0))
    by_id={p.get('problem_id'):p for p in problems}
    if not ordered: return '<p class="muted">当前范围未发现明确异常。</p>'
    rows=[]
    for p in ordered[:limit]:
        impact=p.get('impact',{})
        scope=p.get('scope',{})
        location=' · '.join(str(scope[k]) for k in ('test_scene_name','test_scene_trial_id','operation_ordinal') if scope.get(k) is not None)
        evidence=compact_evidence(p)
        # Structured measurements are the report evidence; keep analytical
        # narration in the saved result, not repeated above the same tables.
        details=evidence_tables(p,mode)
        if p.get('source_locations'):
            places=[]
            for source in p['source_locations']:
                s=source['scope']
                places.append([text(s.get('test_scene_name','—')),text(s.get('test_scene_trial_id','—')),text(s.get('operation_ordinal','—')),number(len(source['frame_keys']))])
            details='<h4>涉及范围</h4>'+table(['用例','执行ID','操作步骤','影响帧数'],places)+details
        signature=next((e.get('signature') for e in p.get('evidence',[]) if e.get('signature') and e['signature'][0]=='call'),None)
        if signature and len(signature)>2:
            details='<small>调用路径：'+text(' → '.join(signature[2]))+'</small>'+details
        for clue in p.get('location_clues',[]):
            details+='<small>定位线索：'+text(clue['title'])+'（同帧关联 '+number(len(clue['frame_keys']))+' 帧）</small>'
        related=p.get('related_changes')
        if related:
            details+='<small>相关变化 '+number(len(related['covered_frame_keys']))+' 帧 · 原因未明 '+number(len(related['remaining_frame_keys']))+' 帧（同帧关联，非因果确认）</small>'
            for link in related['links']:
                detail=by_id.get(link['problem_id'])
                if detail:
                    details+='<small>'+text(detail['title'])+'（覆盖本现象 '+number(len(link['frame_keys']))+' 帧）</small>'
        detail_row='<tr class="problem-detail-row"><td colspan="5"><details class="evidence-details"><summary>查看明细</summary><div>'+details+'</div></details></td></tr>'
        label='已确认根因' if p.get('result_type')=='root_cause' else '已定位耗时变化' if p.get('change_evidence') or p.get('wait_change_evidence') else '已定位高开销' if p.get('single_dataset_evidence') else '异常现象'
        cells=['<span class="problem-title" id="'+problem_anchor(p)+'" data-problem-title="'+text(p.get('title','未命名问题'))+'">'+text(p.get('title','未命名问题'))+'</span><small>'+label+' · '+text(location)+'</small>',
                     evidence,'<span class="impact-value">'+number(impact.get('affected_frames'))+'</span>',
                     '<span class="unknown-benefit">暂无法估算</span>' if impact.get('expected_benefit_frames') is None else number(impact['expected_benefit_frames']),advice_html(p)]
        if 'increment_relation' in p:
            relation=p['increment_relation']
            cells[2]+='<small>匹配基线不丢帧 '+number(len(relation['new_frame_keys']))+' 帧</small>'
            if relation['unmatched_frame_keys']:
                cells[2]+='<small>未匹配 '+number(len(relation['unmatched_frame_keys']))+' 帧</small>'
        rows.append('<tr>'+''.join('<td>'+c+'</td>' for c in cells)+'</tr>'+detail_row)
    return table(['问题','关键数据','影响帧数','预期收益（帧）','处理方向'],[]).replace('class="table-wrap"','class="table-wrap scope-issues"',1).replace('<tbody></tbody>','<tbody>'+''.join(rows)+'</tbody>')


def problem_focus(problems):
    """A short, evidence-backed entry point, not another list of all statistics."""
    view=organize_findings(problems)
    if not problems:
        return '<p class="muted">当前范围未发现明确异常。</p>'
    main=_focus_problems(view['problems'])
    output='<div class="problem-focus"><strong>重点发现</strong>'
    if main:
        for index,p in enumerate(main[:3],1):
            output+='<div class="focus-finding"><span class="focus-rank">'+str(index)+'</span><div><a class="focus-title" href="#'+problem_anchor(p)+'">'+text(p.get('title',''))+'</a>'+compact_evidence(p,headline=True)+'</div><span class="focus-impact">影响 <b>'+number(p.get('impact',{}).get('affected_frames'))+'</b> 帧</span></div>'
    else:
        logger=logging.getLogger('perfsage.pipeline')
        logger.warning('stage=focus_selection status=empty problem_count=%d eligible_count=%d reason=%s',
            len(problems),len(view['problems']),
            'NO_ELIGIBLE_FINDING' if not view['problems'] else 'EMPTY_AFTER_FOCUS_PROJECTION')
        for index,p in enumerate(problems):
            checks=finding_eligibility(p)
            reasons=[]
            if not checks['function_change']: reasons.append('缺少或为空：change_evidence')
            if not checks['wait_change']:
                reasons.append('等待证据仍需补充：diagnosis_status=needs_more_evidence'
                    if p.get('wait_change_evidence') else '缺少或为空：wait_change_evidence')
            if not checks['single_dataset_profile']: reasons.append('single_dataset_evidence.examples 无非空 profile')
            if not checks['root_cause']: reasons.append('result_type 不是 root_cause')
            logger.warning('stage=focus_selection status=excluded diagnostic=%s',json.dumps(dict(
                problem_id=p.get('problem_id'),problem_index=index,scope=p.get('scope',{}),
                checks=checks,unmet_conditions=reasons,diagnosis_status=p.get('diagnosis_status'),
                result_type=p.get('result_type'),evidence_count=len(p.get('evidence') or []),
                meaning='展示筛选结果，不等同于取证失败'),ensure_ascii=False))
        output+='<p>存在异常，具体原因未明。</p>'
    pending=view['pending']
    if pending:
        keys={k for item in pending for k in item['frame_keys']}
        output+='<p class="focus-pending">待定位 '+number(len(keys))+' 帧'+(' · 部分范围未计数' if any(not p['has_frame_members'] for p in pending) else '')+'</p>'
    return output+'</div>'


def _focus_problems(problems):
    """Prefer an explained mechanism over the shallower symptom it explains.

    This projection only changes the three-item executive focus.  The complete
    problem table still contains every measured finding.  A deeper finding may
    hide a symptom here only when their scopes are compatible and their measured
    frame members substantially overlap; a convincing title alone is never
    sufficient.
    """
    def members(p):
        return set(p.get('impact',{}).get('affected_frame_keys',[]))
    def compatible(a,b):
        left,right=a.get('scope',{}),b.get('scope',{})
        return not any(left.get(k) is not None and right.get(k) is not None
                       and str(left[k])!=str(right[k]) for k in
                       ('app_name','test_scene_name','test_scene_trial_id','operation_ordinal'))
    def depth(p):
        if p.get('result_type')=='root_cause': return 5
        cause=p.get('wait_cause_evidence') or {}
        if cause.get('causal_claim') is True: return 4
        change=p.get('change_evidence') or {}
        if change:
            paths=[e.get('signature') for e in p.get('evidence',[])]
            path_depth=max([len(sig[2]) for sig in paths
                            if sig and sig[0]=='call' and len(sig)>2]+[0])
            return 2+min(path_depth,9)*.05
        if p.get('wait_change_evidence'): return 1
        return 0
    def explicitly_linked(shallow,deeper):
        if deeper.get('parent_feature_id')==shallow.get('problem_id'): return True
        links=(shallow.get('related_changes') or {}).get('links',[])
        if any(link.get('problem_id')==deeper.get('problem_id') for link in links): return True
        shallow_paths=[e.get('signature') for e in shallow.get('evidence',[])]
        deep_paths=[e.get('signature') for e in deeper.get('evidence',[])]
        return any(a and b and a[0]=='call' and b[0]=='call' and a[1]==b[1]
                   and len(a[2])<len(b[2]) and list(b[2][:len(a[2])])==list(a[2])
                   for a in shallow_paths for b in deep_paths)
    def deeper_explains(shallow,deeper):
        if depth(deeper)<=depth(shallow) or not compatible(shallow,deeper): return False
        shallow_members,deep_members=members(shallow),members(deeper)
        if not shallow_members or not deep_members: return False
        overlap=len(shallow_members & deep_members)/len(shallow_members)
        # Direct task-graph descendants need majority coverage.  Independently
        # found causes use a stricter threshold so correlated facts do not get
        # silently promoted to explanations.
        threshold=.6 if explicitly_linked(shallow,deeper) else .8
        return overlap>=threshold and (explicitly_linked(shallow,deeper) or depth(deeper)>=4)
    visible=[p for p in problems if not any(deeper_explains(p,other) for other in problems if other is not p)]
    # The same mechanism can recur in several executions.  In the executive
    # focus it is one finding with a unioned impact, not repeated prose.  The
    # full table below still preserves each measured occurrence.
    merged={}
    for p in visible:
        scope=p.get('scope',{})
        key=(p.get('title',''),scope.get('app_name'),scope.get('test_scene_name'),scope.get('operation_ordinal'))
        if key not in merged:
            from copy import deepcopy
            merged[key]=deepcopy(p); continue
        current=merged[key]
        keys=members(current)|members(p)
        current.setdefault('impact',{})['affected_frame_keys']=sorted(keys)
        current['impact']['affected_frames']=len(keys) if keys else (
            (current['impact'].get('affected_frames') or 0)+(p.get('impact',{}).get('affected_frames') or 0))
        current['evidence']=current.get('evidence',[])+p.get('evidence',[])
    return sorted(merged.values(),key=lambda p:(-(p.get('impact',{}).get('affected_frames') or 0),-depth(p),p.get('title','')))


def organized_issues(problems,mode,limit=None):
    view=organize_findings(problems)
    output='<h3>具体问题与处理方向</h3>'
    output+=issues(view['problems'],mode,limit) if view['problems'] else '<p class="muted">暂无明确原因及处理建议。</p>'
    return output


def manual_review(problems, target_frames=(), level='operation'):
    view=organize_findings(problems)
    frame_lookup={identity(row):row for row in target_frames}
    output=''
    if view['pending']:
        rows=[]
        for item in view['pending']:
            observations=item['observations']
            scope=item['scope']
            locations=defaultdict(list)
            for key in item['frame_keys']:
                row=frame_lookup.get(key)
                if row is not None:
                    locations[(str(row['test_case_execution_id']),str(row.get('operation_id','')))].append(row)
            location_parts=[]
            for (trial,_),frames_in_scope in locations.items():
                frames_in_scope=sorted(frames_in_scope,key=lambda r:r['frame_start_time_us'])
                first,last=frames_in_scope[0],frames_in_scope[-1]
                if all('_operation_start' in r for r in frames_in_scope):
                    begin=(first['frame_start_time_us']-first['_operation_start'])/1000
                    end=(last['frame_start_time_us']-last['_operation_start'])/1000+last['frame_duration_ms']
                    position=f'操作开始后 {begin:.2f}～{end:.2f} ms'
                else:
                    position='帧 '+str(first['frame_id'])
                labels='、'.join(str(r['frame_id']) for r in frames_in_scope[:3])
                heading=trial
                if level!='operation':
                    heading+=' · '+str(first.get('_operation_name','操作未提供'))
                    if level=='application': heading=str(first.get('test_case_name',''))+' · '+heading
                location_parts.append((heading,position,'代表帧 '+labels))
            if not location_parts:
                location_parts=[(str(scope.get('test_scene_trial_id') or '执行ID未提供'),'帧 '+
                    ('、'.join(k.rsplit('::',1)[-1] for k in item['frame_keys'][:3]) or '未提供'),'')]
            location='；'.join(' · '.join(part for part in parts if part) for parts in location_parts)
            location_html=''.join('<div class="review-location"><strong>'+text(trial)+'</strong><small>'+text(position)+
                '</small>'+('<small>'+text(frames)+'</small>' if frames else '')+'</div>' for trial,position,frames in location_parts)
            # Preserve the original measurements in details, including intervals
            # whose membership was only partly covered by concrete changes.
            detail=''.join('<p>'+text(p.get('title',''))+'：'+text(evidence_summary(p))+'</p>' for p in observations)
            unmatched=all(p.get('observation_kind')=='unmatched_jank' for p in observations)
            baseline_empty=any(p.get('observation_kind')=='baseline_no_frames' for p in observations)
            status='基线无绘帧记录' if baseline_empty else '缺少可比基线帧' if unmatched else '尚未确认原因'
            action='核对基线对应操作是否执行到位，以及帧采集是否完整。' if baseline_empty else '核对同一操作、对应事件后的基线帧；未匹配不代表新增问题。' if unmatched else '复核下列异常区间的代表帧，确认导致差异的具体函数或依赖线程。'
            frames='、'.join(item['frame_keys'][:3])
            detail+='<p>代表帧：'+text(frames or '未提供')+'</p>'
            rows.append(['<div data-problem-title="'+text('复核：'+location)+'">'+location_html+'</div>',number(item['affected_frames']),
                status,text(action)+'<details class="evidence-details"><summary>异常与代表帧</summary><div>'+detail+'</div></details>'])
        output+='<section class="manual-review"><h3>人工复核线索</h3>'
        output+=table(['异常帧分布位置','涉及帧数','未解决事项','复核方向'],rows)+'</section>'
    return output


def generate_scope_previews(scenario_dir, *, raw_tables=None, analysis_results=None):
    root=Path(scenario_dir).resolve()
    if raw_tables is None:
        raw={side:json.loads((root/(side+'_raw_tables.json')).read_text(encoding='utf-8'))
             for side in ('target','baseline') if (root/(side+'_raw_tables.json')).exists()}
    else:
        raw={side:{name:(table.to_dict('records') if hasattr(table,'to_dict') else list(table))
                   for name,table in tables.items()}
             for side,tables in raw_tables.items() if side in ('target','baseline')}
    if 'target' not in raw: raise ValueError('target_raw_tables.json required')
    if analysis_results is None:
        results=[]
        for path in sorted(root.rglob('analysis.json')):
            final=path.with_name('feedback.json')
            results.append(json.loads((final if final.exists() else path).read_text(encoding='utf-8')))
    else:
        results=list(analysis_results)
    # Saved analyses predate the is_jank flag; recover it from raw membership,
    # never from a duration threshold or from an inferred anomaly.
    jank_members={side:{identity(row) for row in tables.get('jank',[])} for side,tables in raw.items()}
    for result in results:
        for obs in result.get('system_observations',[]):
            if obs.get('side') in jank_members:
                obs['is_jank']=obs['frame_key'] in jank_members[obs['side']]
    mode='difference' if 'baseline' in raw else 'optimization'
    from .operation_normalization import operation_key
    operations={s:{operation_key(o):o for o in data['operations']} for s,data in raw.items()}
    for side,data in raw.items():
        jank={identity(r) for r in data['jank']}
        for row in data['frames']:
            row['_jank']=identity(row) in jank
            row['_operation_start']=operations[side][operation_key(row)]['operation_start_time_us']
            row['_operation_name']=operations[side][operation_key(row)]['operation_name']
    styles=render_batch_report({},[]).split('<style>',1)[1].split('</style>',1)[0]+TIMELINE_STYLE+EVIDENCE_STYLE
    names={'application':'应用分析','test-case':'用例分析','operation':'操作分析'}
    paths={}
    fragments={}
    for level,title in names.items():
        groups=defaultdict(lambda:defaultdict(list))
        for side,data in raw.items():
            for row in data['frames']: groups[scope_key(row,level,operations[side])][side].append(row)
        ordered=sorted(groups,key=lambda k:-(counts(groups[k]['target'])-counts(groups[k]['baseline']) if 'baseline' in raw else counts(groups[k]['target'])))
        chart_items=[(' / '.join(k),counts(groups[k]['target']),counts(groups[k]['baseline']) if mode=='difference' else None) for k in ordered]
        ranking=paired_chart(chart_items) if mode=='difference' else single_chart([(k,t) for k,t,b in chart_items])
        filtered=level in ('test-case','operation')
        body=scope_filters(ordered,groups,mode,title,case_filter=level=='operation') if filtered else '<section class="overview"><h2>'+title+' · 丢帧分布</h2>'+ranking+'</section>'
        for key in ordered:
            sides=groups[key]; target=counts(sides['target']); base=counts(sides['baseline']) if mode=='difference' else None
            initially_hidden=(key[:2]!=ordered[0][:2] if level=='operation' else key[0]!=ordered[0][0])
            attrs=(' data-app="'+text(key[0])+'" data-case="'+text(key[1])+'" data-toc-tail="'+text(key[3] if level=='operation' else '')+'"'+(' hidden' if initially_hidden else '')) if filtered else ''
            delta=target-base if base is not None else None
            delta_label='劣化' if delta is not None and delta>0 else '优化' if delta is not None and delta<0 else '差值'
            card_title=key[3] if level=='operation' else key[1] if level=='test-case' else key[0]
            body+='<article'+attrs+'><h2>'+text(card_title)+'</h2><div class="scope-metrics">'+\
                '<span>目标丢帧 <strong>'+number(target)+'</strong> 帧</span><span>基线丢帧 <strong>'+number(base)+'</strong> 帧</span>'+\
                '<span>'+delta_label+' <strong>'+number(abs(delta) if delta is not None else None)+'</strong> 帧</span></div>'
            problems=[]
            for result in results:
                scope=result.get('scope',{})
                if scope.get('app_name')!=key[0] or (level!='application' and scope.get('test_scene_name')!=key[1]): continue
                for p in result.get('problems',[]):
                    if level=='operation' and str(p.get('scope',{}).get('operation_ordinal'))!=key[2]: continue
                    problems.append(p)
            problems=[display_problem(p) for p in aggregate_scope_findings(problems,level)]
            body+=problem_focus(problems)
            if mode=='difference': body+=jank_reconciliation(results,sides)
            child=defaultdict(lambda:defaultdict(list))
            for side,rows in sides.items():
                for row in rows:
                    op=operations[side][operation_key(row)]
                    label=row['test_case_name'] if level=='application' else str(op['operation_index'])+' · '+op['operation_name'] if level=='test-case' else str(row['test_case_execution_id'])
                    child[label][side].append(row)
            items=[(label,counts(v['target']),counts(v['baseline']) if mode=='difference' else None) for label,v in child.items()]
            items.sort(key=lambda x:-(x[1]-x[2] if x[2] is not None else x[1]))
            body+='<div class="scope-data-group"><h3>'+('重点用例与数据对比' if level=='application' else '操作分布与数据对比' if level=='test-case' else '按执行分开的帧耗时时间轴')+'</h3>'
            if level=='operation':
                event_sides={}
                for side,rows in sides.items():
                    operation_ids={operation_key(row) for row in rows}
                    event_sides[side]=[event for event in raw.get(side,{}).get('events',[])
                                       if operation_key(event) in operation_ids]
                body+=timeline(sides,event_sides,baseline_available=mode=='difference')
            else:
                body+=paired_chart(items) if mode=='difference' else single_chart([(l,t) for l,t,b in items])
            if level!='operation':
                body+=table(['用例' if level=='application' else '操作','目标丢帧','基线丢帧','差值'],[
                    [text(label),number(t),number(b),number(t-b) if b is not None else '—'] for label,t,b in items])
            if level=='test-case':
                trials=defaultdict(lambda:defaultdict(list))
                for side,rows in sides.items():
                    for row in rows: trials[str(row['test_case_execution_id'])][side].append(row)
                body+='<h3>各次执行丢帧差值</h3>'+table(['执行ID','目标丢帧','基线丢帧','差值'],[
                    [text(trial),number(counts(v['target'])),number(counts(v['baseline'])) if mode=='difference' else '—',
                     number(counts(v['target'])-counts(v['baseline'])) if mode=='difference' else '—'] for trial,v in sorted(trials.items())])
            observations=[o for r in results for o in r.get('system_observations',[]) if o['app']==key[0]
                          and (level=='application' or o['case']==key[1])
                          and (level!='operation' or str(o['operation'])==key[2])]
            body+='</div><div class="scope-problem-group">'+organized_issues(problems,mode,3 if level=='application' else None)+'</div>'+system_tables(observations)+manual_review(problems,sides['target'],level)+'</article>'
        # Keep the complete view body as a reusable report component. Values
        # have already passed through text()/number(), so no raw input HTML is
        # admitted here. The six-page renderer mounts this inside a Shadow DOM
        # to preserve the mature chart/table layout without leaking CSS or IDs.
        fragments[level]=body
        nav=''.join(f'<a href="{k}.html"'+(' aria-current="page"' if k==level else '')+'>'+v+'</a>' for k,v in names.items())
        page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+title+'</title><style>'+styles+\
            'nav{display:flex;gap:24px;margin:20px 0}nav [aria-current]{font-weight:700;border-bottom:3px solid #477ac0}h3{margin:28px 0 14px}svg{width:100%;max-height:520px}article{padding:28px}.problem-focus{border-left:4px solid #477ac0;padding:14px 20px;background:#f5f8fc;margin:20px 0}.problem-focus p{margin:10px 0}.problem-focus span{color:#526176;font-size:13px}.evidence-details{margin-top:10px}.evidence-details summary{color:#2456a6;cursor:pointer;font-size:12px}.evidence-details div{margin-top:8px;padding:10px;background:#f5f7fa;font-size:12px;line-height:1.8}</style><main><header><h1>'+title+'</h1><nav>'+nav+'</nav><p class="muted">独立预览 · 合成原始数据经真实分析生成。先看重点发现，再看对比证据与处理方向；未定位的异常单独保留。未合并入正式六页报告。</p></header>'+body+'</main></html>'
        if filtered:
            page=page.replace('</style>','[hidden]{display:none!important}.scope-filters{display:flex;align-items:center;gap:20px;flex-wrap:wrap;padding:16px 20px;margin:20px 0;background:#fff;border:1px solid #dfe5ec;border-radius:10px}.scope-filters label{display:flex;align-items:center;gap:10px}.scope-filters select{padding:8px;max-width:100%;border:1px solid #cbd5e1;border-radius:6px;font:inherit}#filter-status{font-size:13px;color:#64748b}</style>')
            page=page.replace('</main>', '</main>'+FILTER_SCRIPT)
        page=page.replace('</style>',TOC_STYLE+'</style>')
        page=page.replace('<main>','<aside class="report-sidebar"><strong>本页目录</strong><nav aria-label="卡片与问题目录"><ul id="report-directory"></ul></nav></aside><main>')
        page=page.replace('</html>',TOC_SCRIPT+'</html>')
        path=root/(level+'.html'); atomic_text(path,page); paths[level]=str(path)
    atomic_text(root/'scope_fragments.json',json.dumps({
        'schema_version':'unified_scope_previews/0.1',
        'styles':styles,
        'pages':fragments,
    },ensure_ascii=False))
    return paths
