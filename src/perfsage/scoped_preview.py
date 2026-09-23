"""Independent scope previews from saved analysis artifacts, not another analyzer."""
from collections import defaultdict
import json
import logging
from pathlib import Path

from .case_batch_report import text, number, table, paired_chart, single_chart, advice_html, evidence_text, render_batch_report
from .report_recovery import atomic_text
from .finding_links import organize_findings, aggregate_scope_findings, finding_eligibility, presentation_sort_key
from .function_change import change_title
from .system_perspectives import compare_system_observations, compare_jank_thread_loads, numeric
from .scope_evidence import compact_evidence
from .operation_timeline import STYLE as FRAME_TIMELINE_STYLE
from .operation_normalization import canonical_operation_name, _unresolved_name


TIMELINE_STYLE = """
.timeline-legend{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;margin:8px 0 10px;font-size:12px;color:#475569}
.timeline-legend span{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.timeline-swatch{display:inline-block;width:14px;height:8px;border-radius:3px;background:var(--legend-color)}
.timeline-swatch.event{width:8px;height:8px;border-radius:50%}
.timeline-swatch.window{height:10px;background:#f6c86d;border:0;border-radius:0;opacity:.32}
"""


EVIDENCE_STYLE = """
.problem-focus [hidden]{display:none!important}
.focus-pagination{display:flex;align-items:center;gap:10px;margin-top:12px;font-size:12px}
.focus-pagination button{padding:5px 10px;border:1px solid #cbd5e1;border-radius:4px;background:#fff;color:#2456a6;cursor:pointer}
.focus-pagination button:disabled{opacity:.45;cursor:default}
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
.scope-resource-group{margin-top:32px;padding-top:24px;border-top:1px solid #dfe5ec}
.scope-resource-group>h3{margin:0 0 16px}
.scope-resource-group>h4{margin:20px 0 8px}
.scope-resource-group table,.scope-resource-group th,.scope-resource-group td{font-size:13px;line-height:1.6}
.scope-resource-group th,.scope-resource-group td{padding:10px 12px;vertical-align:top}
.resource-table [hidden]{display:none!important}
.resource-pagination{display:flex;align-items:center;justify-content:flex-end;gap:12px;flex-wrap:wrap;margin:10px 0 0;font-size:13px;color:#64748b}
.resource-pagination button{padding:5px 10px;border:1px solid #cbd5e1;border-radius:5px;background:#fff;color:#334155;font:inherit;cursor:pointer}
.resource-pagination button:disabled{opacity:.4;cursor:default}
.resource-pagination button:focus-visible{outline:2px solid #477ac0;outline-offset:2px}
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


def compact_table(headers, rows, limit=5, label='其他数据'):
    output=table(headers,rows[:limit])
    if len(rows)>limit:
        output+='<details class="evidence-details"><summary>'+text(label)+'（'+str(len(rows)-limit)+'）</summary>'+table(headers,rows[limit:])+'</details>'
    return output


def resource_order(entries, kind):
    """Presentation order only: signed delta, then target; missing deltas last."""
    def key(entry):
        delta=entry.get('delta'); target=entry.get('target')
        if kind=='priority':
            # Priorities are a distribution, not an additive or average metric.
            values=(entry.get('ranges') or {}).get('target') or []
            target=max((v for v in values if numeric(v)),default=None)
        return (not numeric(delta), -delta if numeric(delta) else 0,
                not numeric(target), -target if numeric(target) else 0, str(entry.get('name','')))
    return sorted(entries,key=key)


def resource_table(headers, rows, label):
    """One offline table with independent, five-row pages in both report hosts."""
    size=5; pages=max(1,(len(rows)+size-1)//size)
    output='<div class="resource-table" data-page-size="5" data-page="0">'
    output+='<div class="table-wrap"><table><thead><tr>'+''.join('<th>'+text(h)+'</th>' for h in headers)+'</tr></thead><tbody>'
    output+=''.join('<tr'+(' hidden' if index>=size else '')+'>'+''.join('<td>'+cell+'</td>' for cell in row)+'</tr>' for index,row in enumerate(rows))
    output+='</tbody></table></div><div class="resource-pagination" role="group" aria-label="'+text(label)+'分页">'
    output+='<button type="button" data-resource-page="previous" disabled>上一页</button>'
    output+='<span data-resource-page-status aria-live="polite">第 1 / '+str(pages)+' 页 · 共 '+str(len(rows))+' 条</span>'
    output+='<button type="button" data-resource-page="next"'+(' disabled' if pages==1 else '')+'>下一页</button></div></div>'
    return output


def system_tables(observations):
    labels={'supply':('运行供给','running 加权均值'),'running':('主线程负载','每采集帧 running ms'),
            'load':('高负载线程','每采集帧等效大核运行 ms'),'priority':('调度优先级','取值范围，数值越大优先级越高'),
            'io':('IO 文件','已采集记录的访问总次数'),'caller':('Caller','每采集帧累计 ms')}
    output='<section class="scope-resource-group"><h3>系统指标与资源差异</h3>'
    for view in compare_system_observations(observations):
        kind=view['kind']; label,unit=labels[kind]
        if kind=='load':
            output+='<h4>高负载线程 · 丢帧窗口对比</h4>'
            entries=resource_order(compare_jank_thread_loads(observations),kind)
            def difference(value):
                return '<span class="'+('delta-worse' if value is not None and value>0 else '')+'">'+('+' if value is not None and value>0 else '')+number(value)+'</span>'
            output+=resource_table(['进程 / 线程','目标平均负载 ms','基线平均负载 ms','负载差值 ms',
                          '目标出现丢帧数','基线出现丢帧数','帧数差值','记录状态'],[
                [text(e['name']),number(e['target']),number(e['baseline']),difference(e['delta']),
                 number(e['target_frames']),number(e['baseline_frames']),difference(e['frame_delta']),text(e['status'])]
                for e in entries],label) if entries else '<p class="muted">暂无丢帧窗口高负载线程数据。</p>'
            continue
        coverage=view['coverage']; total=view['total_frames']
        output+='<h4>'+label+'</h4><p class="muted">'+unit+' · 数据覆盖：目标 '+str(coverage['target'])+'/'+str(total['target'])+' 帧，基线 '+str(coverage['baseline'])+'/'+str(total['baseline'])+' 帧。</p>'
        if not view['entries']:
            output+='<p class="muted">已采集窗口中无记录。</p>' if any(coverage.values()) else '<p class="muted">尚未提供该视角的数据，不按零处理。</p>'
            continue
        rows=[]
        for e in resource_order(view['entries'],kind):
            if kind=='priority':
                def show(side):
                    values=e['ranges'].get(side)
                    return '—' if values is None else '；'.join(number(p)+'（'+str(n)+'条）' for p,n in e['priority_distributions'][side].items())
                delta='取值范围不同' if all(e['ranges'].values()) and e['ranges']['target']!=e['ranges']['baseline'] else '取值范围相同' if all(e['ranges'].values()) else '缺少可比数据'
                rows.append([text(e['name']),show('target'),show('baseline'),delta])
            else:
                delta=e['delta']
                rows.append([text(e['name']),number(e['target']),number(e['baseline']),('+' if delta is not None and delta>0 else '')+number(delta)])
                if kind in ('running','load','caller'):
                    rows[-1]+=[number(e['sample_totals']['target']),number(e['sample_totals']['baseline'])]
        headers=['对象','目标','基线','差异']
        if kind=='io': headers=['文件','目标访问次数','基线访问次数','次数差值']
        if kind in ('running','load','caller'): headers+=['目标采样累计','基线采样累计']
        output+=resource_table(headers,rows,label)
    return output+'</section>'


def problem_anchor(problem):
    from hashlib import sha256
    value=json.dumps([problem.get('scope'),problem.get('problem_id'),problem.get('title')],sort_keys=True,ensure_ascii=False)
    return 'problem-'+sha256(value.encode('utf-8')).hexdigest()[:16]


def display_problem(problem):
    """Apply current titles to saved artifacts without rerunning the analysis."""
    result=dict(problem)
    if problem.get('statistics_evidence'):
        from .statistics_first import statistics_title
        result['title']=statistics_title(problem)
    if problem.get('single_dataset_evidence'):
        entries=problem.get('evidence',[])
        signature=entries[0].get('signature') if entries else None
        if signature and signature[0]=='call':
            from .single_dataset_findings import call_title
            result['title']=call_title(signature,[e.get('observed_profile') for e in entries])
    cause=problem.get('wait_cause_evidence') or {}
    if cause.get('code')=='cpu_competition' and cause.get('competitors'):
        competitors=cause['competitors']
        names='、'.join(str(item['thread']) for item in competitors[:3])
        more='等' if len(competitors)>3 else ''
        dependency=(cause.get('threads') or ['依赖线程'])[0]
        state='等待CPU较长' if problem.get('evidence_basis')=='target_feature' else '等待CPU增加'
        result['title']=f'{dependency}{state}，疑似与{names}{more}竞争CPU'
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
    if problem.get('operation_comparison'):
        from .operation_comparison import comparison_title
        title=comparison_title(problem)
        if title:
            result['title']=title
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
  function reveal(hash) {
    if (!hash || hash === '#') return;
    let id;
    try { id = decodeURIComponent(hash.slice(1)); } catch (_) { return; }
    const node = document.getElementById(id);
    if (!node || !main.contains(node)) return;
    for (let parent = node.parentElement; parent; parent = parent.parentElement) {
      if (parent.tagName === 'DETAILS') parent.open = true;
    }
    node.scrollIntoView({block:'start'});
  }
  document.addEventListener('click', event => {
    const anchor = event.target.closest('a[href^="#"]');
    if (anchor) reveal(anchor.getAttribute('href'));
  });
  window.addEventListener('hashchange', () => reveal(window.location.hash));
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
  reveal(window.location.hash);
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
            counts(groups[k]['target']),counts(groups[k]['baseline']) if mode=='difference' else None) for k in keys
            if counts(groups[k]['target']) or counts(groups[k]['baseline'])]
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
        name=canonical_operation_name(op['operation_name'])
        key+=(name,name)
    return key


def timeline(sides, event_sides=None, *, baseline_available=None):
    from .operation_timeline import timeline as render_timeline
    return render_timeline(sides, event_sides, baseline_available=baseline_available)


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
    html=_evidence_tables(problem,mode)
    routes={'cpu_supply':'运行供给','running_functions':'Running函数','thread_priority':'优先级',
            'cpu_scheduling':'CPU调度','io_files':'IO文件','blocking_lock':'阻塞锁','lock_owner':'持有方',
            'recursive_blocking_thread_states':'继续检查上游线程状态'}
    rows=[]
    for member in problem.get('evidence',[]):
        for entry in (member.get('wait_explanation') or {}).get('state_analysis',[]):
            rows.append([text(member.get('frame_key','')),text(' → '.join(entry['path'])),
                text(entry['state']),number(entry.get('duration_ms')),
                text('、'.join(routes.get(r,r) for r in entry['analysis_targets'])),
                text('上游缺失，待补充' if entry['status']=='upstream_missing' else
                     '状态缺失，待补充' if entry['status']=='missing_states' else '依已有状态继续取证，尚非根因确认')])
    return html+('<h4>Sleep阻塞链逐层分析</h4>'+table(['目标帧','阻塞路径','状态','时长 ms','分析方向','证据状态'],rows) if rows else '')


def _evidence_tables(problem, mode):
    """Structured comparisons, preserving missing values rather than inventing zero."""
    behavior=problem.get('drawing_behavior_evidence')
    if behavior:
        return ('<p>整个操作：目标丢帧 %d 次，基线 %d 次，净增 %d 次；其中 %d 次发生在基线无绘帧记录的对应区间。'
                '其余区间净差值为 %+d 次。此结论解释绘制行为与丢帧数量的差异，不代表已确认单帧变慢原因；两侧采集完整性仍需核实。</p>' %
                (behavior['target_janks'],behavior['baseline_janks'],behavior['operation_net_delta'],
                 behavior['interval_jank_delta'],behavior['remaining_net_delta'])+
                table(['目标帧','对齐依据','目标操作内区间 ms','基线操作内区间 ms'],[
                    [text(r['frame_key']),text(r['anchor']),number(r['target_start_ms'])+'～'+number(r['target_end_ms']),
                     number(r['baseline_start_ms'])+'～'+number(r['baseline_end_ms'])] for r in behavior['intervals']]))
    if problem.get('operation_comparison'):
        comparison=problem['operation_comparison']
        labels={'whole_operation':'整个操作','event_interval':'对应事件区间',
                'operation_relative_interval':'操作内相对时间区间','interval_population':'异常区间'}
        rows=[]
        for part in comparison.get('parts',[comparison]):
            for metric in part.get('metrics',[]):
                from .operation_comparison import comparison_metrics
                measured=comparison_metrics({'metrics':[metric]})[0]
                delta=metric.get('delta',measured['delta'])
                diff='<span class="'+('delta-worse' if delta is not None and delta>0 else '')+'">'+('+' if delta is not None and delta>0 else '')+number(delta)+'</span>'
                rows.append([text(part.get('scope',problem.get('scope',{})).get('test_scene_trial_id','—')),
                    text(labels.get(part.get('basis'), '操作对比')),text(metric['label']+('中位数' if metric.get('statistic')=='population_median' else '')),
                    number(metric.get('target',measured['target'])),number(metric.get('baseline',measured['baseline'])),diff,
                    text(metric['unit'])])
        interval=problem.get('interval_trace_evidence')
        location=('<p>执行 '+text(interval['trial'])+' · 操作开始后 '+number(interval['start_ms'])+'～'+number(interval['end_ms'])+' ms</p>') if interval else ''
        return location+table(['执行','对比范围','指标','目标','基线','差值','单位'],rows)
    if problem.get('statistics_evidence'):
        info=problem['statistics_evidence']
        label='IO等待 ms' if info['kind']=='blocker_io' else 'CPU执行 ms'
        return table(['目标帧','对象',label,'统计总耗时 ms','函数调用次数' if info['kind']=='function_running' else '阻塞次数'],[
            [text(str(e['frame_key']).partition('::')[2]),text(e['statistic']['name']),
             number(e['statistic']['value_ms']),number(e['observed_profile'].get('total_ms')),
             number(e['observed_profile'].get('count'))] for e in problem['evidence']])
    if problem.get('evidence_basis')=='target_feature':
        rows=[]
        waiting=bool(problem.get('target_wait_evidence'))
        for entry in problem.get('evidence',[]):
            observed=(entry.get('wait_change') or {}).get('target') if waiting else entry.get('observed_profile')
            if not observed: continue
            rows.append([text(str(entry['frame_key']).partition('::')[2]),
                number(observed.get('duration_ms' if waiting else 'total_ms')),number(observed.get('count'))])
        out=table(['目标帧','等待耗时 ms' if waiting else '函数耗时 ms',
            '阻塞次数' if waiting else '函数调用次数'],rows)
        pairs=(problem.get('reference_comparison') or {}).get('pairs',[])
        if pairs:
            reference={'evidence':[dict(frame_key=p['frame_key'],**{'wait_change' if waiting else 'explanation':p}) for p in pairs],
                'wait_change_evidence' if waiting else 'change_evidence':{'example_pairs':pairs}}
            out+='<h4>基线参照样本</h4>'+evidence_tables(reference,mode).replace('<h4>逐帧对比</h4>','')
        return out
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
        return ''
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
        ('unmatched_target','参照未匹配'),('not_requested','未请求逐帧参照')]
    rows=[]
    for kind,label in categories:
        selected=[r for r in entries.values() if r['kind']==kind]
        rows.append([label,number(len(selected))])
    return '<details class="evidence-details"><summary>目标丢帧匹配情况</summary>'+table(['匹配结果','目标丢帧数'],rows)+'</details>'


def issues(problems, mode, limit=None):
    ordered=sorted(problems,key=presentation_sort_key)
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
            details='<h4>涉及范围</h4>'+table(['用例','执行ID','操作步骤','影响丢帧数'],places)+details
        signature=next((e.get('signature') for e in p.get('evidence',[]) if e.get('signature') and e['signature'][0]=='call'),None)
        if signature and len(signature)>2:
            details='<small>调用路径：'+text(' → '.join(signature[2]))+'</small>'+details
        detail_row=('<tr class="problem-detail-row"><td colspan="4"><details class="evidence-details"><summary>对比数据与位置</summary><div>'+details+'</div></details></td></tr>') if details else ''
        label='已确认根因' if p.get('result_type')=='root_cause' else '已定位耗时变化' if p.get('change_evidence') or p.get('wait_change_evidence') else '已定位高开销' if p.get('single_dataset_evidence') or p.get('target_wait_evidence') else '异常现象'
        cells=['<span class="problem-title" id="'+problem_anchor(p)+'" data-problem-title="'+text(p.get('title','未命名问题'))+'">'+text(p.get('title','未命名问题'))+'</span><small>'+label+' · '+text(location)+'</small>',
                     evidence,impact_label(p),
                     '—' if impact.get('expected_benefit_frames') is None else number(impact['expected_benefit_frames'])]
        if 'increment_relation' in p and p.get('evidence_basis')!='target_feature':
            relation=p['increment_relation']
            cells[2]+='<small>匹配基线不丢帧 '+number(len(relation['new_frame_keys']))+' 帧</small>'
            if relation['unmatched_frame_keys']:
                cells[2]+='<small>未匹配 '+number(len(relation['unmatched_frame_keys']))+' 帧</small>'
        rows.append('<tr>'+''.join('<td>'+c+'</td>' for c in cells)+'</tr>'+detail_row)
    return table(['问题','关键数据','影响丢帧数','预期收益（帧）'],[]).replace('class="table-wrap"','class="table-wrap scope-issues"',1).replace('<tbody></tbody>','<tbody>'+''.join(rows)+'</tbody>')


def impact_label(problem):
    count=problem.get('impact',{}).get('affected_frames') or 0
    if count:
        if problem.get('interval_trace_evidence'):
            return '区间内丢帧 <b>'+number(count)+'</b> 帧'
        return '影响 <b>'+number(count)+'</b> 丢帧'
    normal=problem.get('non_jank_effect') or {}
    return ('不影响丢帧 · 影响帧均耗时 <b>'+number(normal['mean_duration_ms'])+'</b> ms'
            if normal.get('frame_count') and normal.get('mean_duration_ms') is not None else '未确认影响丢帧')


def focus_interval_location(problem):
    interval=problem.get('interval_trace_evidence') or {}
    if interval.get('start_ms') is None or interval.get('end_ms') is None:
        return ''
    scope=problem.get('scope',{})
    parts=[str(scope[k]) for k in ('test_scene_name','atom_scene_operation') if scope.get(k)]
    trial=interval.get('trial',scope.get('test_scene_trial_id'))
    if trial is not None: parts.append('执行 '+str(trial))
    parts.append('目标操作开始后 '+number(interval['start_ms'])+'～'+number(interval['end_ms'])+' ms')
    return '<div class="focus-interval-location">'+text(' · '.join(parts))+'</div>'


def problem_focus(problems):
    """A short, evidence-backed entry point, not another list of all statistics."""
    view=organize_findings(problems)
    if not problems:
        return '<p class="muted">当前范围未发现明确异常。</p>'
    if all(p.get('analysis_deferred') for p in problems):
        return '<div class="problem-focus"><strong>重点发现</strong><p>该范围暂未深入分析。</p></div>'
    main=_focus_problems(view['problems'])
    output='<div class="problem-focus"><strong>重点发现</strong>'
    if main:
        for index,p in enumerate(main,1):
            output+='<div class="focus-finding" data-focus-page="'+str((index-1)//3)+'"'+(' hidden' if index>3 else '')+'><span class="focus-rank">'+str(index)+'</span><div><a class="focus-title" href="#'+problem_anchor(p)+'">'+text(p.get('title',''))+'</a>'+focus_interval_location(p)+compact_evidence(p,headline=True)+'</div><span class="focus-impact">'+impact_label(p)+'</span></div>'
        if len(main)>3:
            output+='<div class="focus-pagination" role="group" aria-label="重点发现分页"><button type="button" data-focus-prev disabled>上一页</button> <span data-focus-status role="status">第 1 / '+str((len(main)+2)//3)+' 页 · 共 '+str(len(main))+' 条</span> <button type="button" data-focus-next>下一页</button></div>'
    else:
        logger=logging.getLogger('perfsage.pipeline')
        logger.warning('stage=focus_selection status=empty problem_count=%d eligible_count=%d reason=%s',
            len(problems),len(view['problems']),
            'NO_ELIGIBLE_FINDING' if not view['problems'] else 'EMPTY_AFTER_FOCUS_PROJECTION')
        for index,p in enumerate(problems):
            if p.get('analysis_deferred'): continue
            checks=finding_eligibility(p)
            reasons=[]
            if not checks['function_change']: reasons.append('缺少或为空：change_evidence')
            if not checks['wait_change']:
                reasons.append('等待证据仍需补充：diagnosis_status=needs_more_evidence'
                    if p.get('wait_change_evidence') or p.get('target_wait_evidence') else '缺少或为空：wait_change_evidence / target_wait_evidence')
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

    This projection only changes the paginated executive focus.  The complete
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
        if change or p.get('single_dataset_evidence'):
            paths=[e.get('signature') for e in p.get('evidence',[])]
            path_depth=max([len(sig[2]) for sig in paths
                            if sig and sig[0]=='call' and len(sig)>2]+[0])
            return 2+min(path_depth,9)*.05
        if p.get('wait_change_evidence') or p.get('target_wait_evidence'): return 1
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
        if shallow.get('drawing_behavior_evidence'): return False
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
        if p.get('drawing_behavior_evidence'):
            key+=(scope.get('test_scene_trial_id'),)
        if p.get('interval_trace_evidence'):
            interval=p['interval_trace_evidence']
            key+=('interval',interval.get('trial',scope.get('test_scene_trial_id')),
                  interval.get('start_ms'),interval.get('end_ms'))
        if key not in merged:
            from copy import deepcopy
            merged[key]=deepcopy(p); continue
        current=merged[key]
        keys=members(current)|members(p)
        current.setdefault('impact',{})['affected_frame_keys']=sorted(keys)
        current['impact']['affected_frames']=len(keys) if keys else (
            (current['impact'].get('affected_frames') or 0)+(p.get('impact',{}).get('affected_frames') or 0))
        current['evidence']=current.get('evidence',[])+p.get('evidence',[])
    return sorted(merged.values(),key=lambda p:(*presentation_sort_key(p),-depth(p),p.get('title','')))


def organized_issues(problems,mode,limit=5):
    view=organize_findings(problems)
    output='<h3>具体问题</h3>'
    core=[p for p in view['problems'] if p.get('impact',{}).get('affected_frames')]
    secondary=[p for p in view['problems'] if not p.get('impact',{}).get('affected_frames')]
    if core:
        limit=5 if limit is None else limit
        output+=issues(core[:limit],mode)
        if len(core)>limit:
            output+='<details class="evidence-details other-findings"><summary>其他丢帧问题（'+str(len(core)-limit)+'）</summary>'+issues(core[limit:],mode)+'</details>'
    else:
        output+='<p class="muted">暂无已定位的丢帧问题。</p>'
    if secondary:
        output+='<details class="evidence-details secondary-findings"><summary>其他耗时与行为异常（'+str(len(secondary))+'）</summary>'+issues(secondary,mode)+'</details>'
    return output


def manual_review(problems, target_frames=(), level='operation'):
    deferred=[p for p in problems if p.get('analysis_deferred')]
    view=organize_findings([p for p in problems if not p.get('analysis_deferred')])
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
        output+=compact_table(['异常帧分布位置','涉及帧数','未解决事项','复核方向'],rows,label='其他复核线索')+'</section>'
    if deferred:
        branches=[p for p in deferred if p.get('stop_reason')=='minor_tail_branch']
        features=[p for p in deferred if p.get('stop_reason')!='minor_tail_branch']
        output+='<details class="evidence-details deferred-findings"><summary>暂缓深入：'+str(len(branches))+' 个范围 · '+str(len(features))+' 个低开销细项</summary>'
        output+=compact_table(['范围 / 细项','涉及帧数','状态'],[
            [text(p.get('title','')),number(p.get('impact',{}).get('affected_frames')),
             '已轻量扫描，暂未深入' if p.get('stop_reason')=='minor_tail_branch' else '已测得小幅变化，暂未下钻'] for p in deferred])+'</details>'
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
    from .problem_impact import restrict_to_target_janks
    for result in results:
        result['problems']=restrict_to_target_janks(result.get('problems',[]),jank_members.get('target',set()),
            {identity(r):r['frame_duration_ms'] for r in raw.get('target',{}).get('frames',[])})
        for obs in result.get('system_observations',[]):
            if obs.get('side') in jank_members:
                obs['is_jank']=obs['frame_key'] in jank_members[obs['side']]
    mode='difference' if 'baseline' in raw else 'optimization'
    from .operation_normalization import operation_key
    operations={s:{operation_key(o):o for o in data['operations']} for s,data in raw.items()}
    names_by_scope=defaultdict(set)
    for side,catalog in operations.items():
        for op in catalog.values():
            case,trial,ordinal=str(op['test_case_name']),str(op['test_case_execution_id']),str(op['operation_index'])
            name=canonical_operation_name(op['operation_name'])
            names_by_scope[(side,case,trial,ordinal)].add(name)
            names_by_scope[(side,case,None,ordinal)].add(name)
    def operation_names(side,case,execution,ordinal):
        return names_by_scope.get((side,str(case),str(execution) if execution is not None else None,str(ordinal)),set())
    target_frame_names={identity(r):canonical_operation_name(operations['target'][operation_key(r)]['operation_name'])
                        for r in raw['target']['frames']}
    for side,data in raw.items():
        jank={identity(r) for r in data['jank']}
        # Older providers attach links only to jank rows. Reuse them within the
        # same side, case, execution and Trace; never guess a URL from an ID.
        def trace_key(row):
            return tuple(str(row.get(k, '')) for k in ('test_case_name','test_case_execution_id','trace_id'))
        trace_urls={}
        for row in data['frames']+data['jank']:
            if isinstance(row.get('trace_url'),str) and row['trace_url'].strip():
                trace_urls.setdefault(trace_key(row),row['trace_url'])
        for row in data['frames']:
            if not row.get('trace_url'):
                row['trace_url']=trace_urls.get(trace_key(row),'')
            row['_jank']=identity(row) in jank
            row['_operation_start']=operations[side][operation_key(row)]['operation_start_time_us']
            row['_operation_end']=operations[side][operation_key(row)].get('operation_end_time_us')
            row['_operation_name']=canonical_operation_name(operations[side][operation_key(row)]['operation_name'])
    styles=render_batch_report({},[]).split('<style>',1)[1].split('</style>',1)[0]+TIMELINE_STYLE+EVIDENCE_STYLE+FRAME_TIMELINE_STYLE
    resource_script=(Path(__file__).resolve().parents[2]/'static'/'resource_tables.js').read_text(encoding='utf-8')
    timeline_script=(Path(__file__).resolve().parents[2]/'static'/'frame_timeline.js').read_text(encoding='utf-8')
    names={'application':'应用分析','test-case':'用例分析','operation':'操作分析'}
    paths={}
    fragments={}
    for level,title in names.items():
        groups=defaultdict(lambda:defaultdict(list))
        for side,data in raw.items():
            for row in data['frames']: groups[scope_key(row,level,operations[side])][side].append(row)
        def scope_order(key):
            target=counts(groups[key]['target'])
            baseline=counts(groups[key]['baseline']) if mode=='difference' else 0
            return (-(target-baseline),-target,baseline)
        ordered=sorted(groups,key=scope_order)
        chart_items=[(' / '.join(k),counts(groups[k]['target']),counts(groups[k]['baseline']) if mode=='difference' else None) for k in ordered if counts(groups[k]['target']) or counts(groups[k]['baseline'])]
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
            # Check the merged catalog name, not the original fragment label.
            # Unresolved operations retain their jank counts at every scope but
            # have no meaningful operation timeline or detail analysis to show.
            if level=='operation' and _unresolved_name(key[2]):
                body+='</article>'
                continue
            problems=[]
            for result in results:
                scope=result.get('scope',{})
                if scope.get('app_name')!=key[0] or (level!='application' and scope.get('test_scene_name')!=key[1]): continue
                for p in result.get('problems',[]):
                    if level=='operation':
                        ps=p.get('scope',{})
                        if ps.get('atom_scene_operation'):
                            labels={canonical_operation_name(ps['atom_scene_operation'])}
                        else:
                            labels={target_frame_names[k] for k in p.get('impact',{}).get('affected_frame_keys',[]) if k in target_frame_names}
                            if not labels:
                                labels=operation_names('target',key[1],ps.get('test_scene_trial_id'),ps.get('operation_ordinal'))
                        if key[2] not in labels: continue
                    problems.append(p)
            problems=[display_problem(p) for p in aggregate_scope_findings(problems,level)]
            body+=problem_focus(problems)
            if mode=='difference': body+=jank_reconciliation(results,sides)
            child=defaultdict(lambda:defaultdict(list))
            for side,rows in sides.items():
                for row in rows:
                    op=operations[side][operation_key(row)]
                    label=row['test_case_name'] if level=='application' else canonical_operation_name(op['operation_name']) if level=='test-case' else str(row['test_case_execution_id'])
                    child[label][side].append(row)
            items=[(label,counts(v['target']),counts(v['baseline']) if mode=='difference' else None) for label,v in child.items() if counts(v['target']) or counts(v['baseline'])]
            items.sort(key=lambda x:(-(x[1]-(x[2] or 0)),-x[1],x[2] or 0))
            body+='<div class="scope-data-group"><h3>'+('重点用例与数据对比' if level=='application' else '操作分布与数据对比' if level=='test-case' else '按执行分开的帧耗时时间轴')+'</h3>'
            if level=='operation':
                event_sides={}
                for side,rows in sides.items():
                    def logical_key(row):
                        op=operations[side].get(operation_key(row))
                        return (str(row['test_case_name']),str(row['test_case_execution_id']),
                                str(op['operation_index'])) if op else None
                    operation_ids={logical_key(row) for row in rows}
                    event_sides[side]=[event for event in raw.get(side,{}).get('events',[])
                                       if logical_key(event) in operation_ids]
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
                          and (level!='operation' or key[2] in operation_names(o['side'],o['case'],o.get('execution'),o['operation']))]
            body+='</div><div class="scope-problem-group">'+organized_issues(problems,mode,5)+'</div>'+system_tables(observations)+manual_review(problems,sides['target'],level)+'</article>'
        # Keep the complete view body as a reusable report component. Values
        # have already passed through text()/number(), so no raw input HTML is
        # admitted here. The six-page renderer mounts this inside a Shadow DOM
        # to preserve the mature chart/table layout without leaking CSS or IDs.
        fragments[level]=body
        nav=''.join(f'<a href="{k}.html"'+(' aria-current="page"' if k==level else '')+'>'+v+'</a>' for k,v in names.items())
        page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+title+'</title><style>'+styles+\
            'nav{display:flex;gap:24px;margin:20px 0}nav [aria-current]{font-weight:700;border-bottom:3px solid #477ac0}h3{margin:28px 0 14px}svg{width:100%;max-height:520px}article{padding:28px}.problem-focus{border-left:4px solid #477ac0;padding:14px 20px;background:#f5f8fc;margin:20px 0}.problem-focus p{margin:10px 0}.problem-focus span{color:#526176;font-size:13px}.evidence-details{margin-top:10px}.evidence-details summary{color:#2456a6;cursor:pointer;font-size:12px}.evidence-details div{margin-top:8px;padding:10px;background:#f5f7fa;font-size:12px;line-height:1.8}</style><main><header><h1>'+title+'</h1><nav>'+nav+'</nav></header>'+body+'</main></html>'
        if filtered:
            page=page.replace('</style>','[hidden]{display:none!important}.scope-filters{display:flex;align-items:center;gap:20px;flex-wrap:wrap;padding:16px 20px;margin:20px 0;background:#fff;border:1px solid #dfe5ec;border-radius:10px}.scope-filters label{display:flex;align-items:center;gap:10px}.scope-filters select{padding:8px;max-width:100%;border:1px solid #cbd5e1;border-radius:6px;font:inherit}#filter-status{font-size:13px;color:#64748b}</style>')
            page=page.replace('</main>', '</main>'+FILTER_SCRIPT)
        page=page.replace('</style>',TOC_STYLE+'</style>')
        page=page.replace('<main>','<aside class="report-sidebar"><strong>本页目录</strong><nav aria-label="卡片与问题目录"><ul id="report-directory"></ul></nav></aside><main>')
        page=page.replace('</html>',TOC_SCRIPT+'<script>'+resource_script+'\n'+timeline_script+'\nPerfSageResourceTables.mount(document);PerfSageFrameTimeline.mount(document);</script></html>')
        path=root/(level+'.html'); atomic_text(path,page); paths[level]=str(path)
    atomic_text(root/'scope_fragments.json',json.dumps({
        'schema_version':'unified_scope_previews/0.1',
        'styles':styles,
        'pages':fragments,
    },ensure_ascii=False))
    return paths
