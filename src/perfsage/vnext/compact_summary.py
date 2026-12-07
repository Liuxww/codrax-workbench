"""Conclusion-first presentation using the report's existing visual style."""
from jinja2 import Template


def generation_state(status, has_answer=False, in_progress=False):
    """Host delivery state only; never rewrite the stored agent answer."""
    active=status in ('pending','queued','running','not_started','summarizing') or (
        in_progress is True and status not in ('succeeded','compared','failed','timed_out','cancelled'))
    if active:
        return dict(label='部分结论已生成，其他结论生成中' if has_answer else '结论生成中',
            detail='下方展示已生成的结论；其余结论生成中。' if has_answer else '结论生成中，原始统计已保留。',
            in_progress=True)
    labels={'succeeded':'分析完成','compared':'对比完成','partial':'分析部分完成',
        'not_investigated':'保留预分析，未派发单帧诊断',
        'failed':'分析失败','timed_out':'分析失败（超时）','cancelled':'分析已取消','inconclusive':'证据不足'}
    return dict(label=labels.get(status,'状态未确认'),in_progress=False,
        detail='下方为已生成的分析结论。' if status in ('succeeded','compared') and has_answer else
            '分析已结束；下方保留已生成的部分结论，未完成部分与失败原因见详情。' if has_answer else
            '本项未交付有效分析结论，已保留统计，具体原因见详情。')


def _agent_generation(answer):
    status=answer.get('agent_status')
    # Operation success can mean a usable partial HTML snapshot, whereas a
    # succeeded frame is terminal. Only the explicit operation marker overrides.
    if answer.get('generation_in_progress') is True and status in ('succeeded','partial'):
        status='partial'
    return generation_state(status,bool(answer.get('agent_answer_html')),
        answer.get('generation_in_progress') is True or answer.get('in_progress') is True)


def root_table_rows(answer):
    """Select initially visible rows without reordering or duplicating roots."""
    rows = [row for issue in answer.get('issues', []) for row in issue.get('root_statistics', [])]
    primary = sorted(range(len(rows)), key=lambda index: (
        rows[index]['statistics'].get('target_frames') or 0,
        rows[index]['statistics'].get('target_ns') or 0), reverse=True)[:3]
    return rows, set(primary)


AGENT_REPORT = Template('''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>丢帧总结</title>
<style>
*{box-sizing:border-box}html{color-scheme:light;scroll-behavior:smooth}body{margin:24px;background:white;color:#243247;font:15px/1.8 system-ui,"Microsoft YaHei",sans-serif}main{max-width:1200px;margin:auto}
h2{font-size:18px;margin:24px 0 8px}p{margin:8px 0}.muted,.boundary-note{font-size:12px;color:#65758a}.eyebrow{display:none}.section{margin-top:18px}.panel{padding:0;border:0;background:transparent}
.metrics{margin-bottom:14px}.metric-card{display:inline-block;margin-right:26px}.metric-card label{margin-right:8px;color:#52647b}.number{font-size:15px;font-weight:700;font-variant-numeric:tabular-nums}.unit{font-size:14px;margin-left:4px}.delta .number{color:#ab381d}
.comparison-summary{background:#f1f5fa;border-radius:8px;padding:14px 18px}.comparison-summary h2{margin:0 0 8px;font-size:17px}.scope-grid{display:block}.scope-card{padding:0;margin:8px 0}.scope-card h3{display:inline;font-size:15px;margin:0 8px 0 0}.scope-card h3 small{font-weight:400}.scope-count{display:inline;font-size:15px}.scope-count b{font-size:15px}.scope-count small{font-size:14px}.scope-card p{display:inline;margin-left:12px}.boundary-note{margin:8px 0}
details>summary{cursor:pointer;font-size:17px;font-weight:600}details>summary .muted{font-weight:400;margin-left:8px}.agent-state{margin:16px 0;font-size:12px;color:#65758a}.badge{font-weight:600;margin-right:8px}.agent-state.failed,.agent-state.partial{color:#9b5d14}
.table-wrap{overflow-x:auto;margin-top:10px}table{border-collapse:collapse;width:100%;font-size:14px}th,td{border:1px solid #ccd6e2;padding:6px 10px;text-align:left;vertical-align:top}th{font-size:13px;background:#f5f8fc;color:#52647b;white-space:nowrap}td.root{width:44%;min-width:180px;overflow-wrap:anywhere}.stat{font-variant-numeric:tabular-nums;white-space:nowrap}.root-name>summary{font-size:14px;font-weight:400;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.root-name[open]>summary{-webkit-line-clamp:unset}.agent-frame{display:block;width:100%;height:720px;border:1px solid #ccd6e2;margin-top:12px;background:white}.run-error{overflow-wrap:anywhere;color:#9b5d14;font-size:12px}.execution{margin:8px 0}.operation-name{font-size:13px;color:#52647b;margin:12px 0 6px}
.root-toggle{margin-top:8px;padding:4px 10px;border:1px solid #ccd6e2;background:white;color:#285f8c;border-radius:4px;cursor:pointer;font:inherit;font-size:13px}.native-root-table tr[hidden]{display:none}
.agent-answer{overflow-wrap:anywhere}.agent-answer h2{font-size:18px}.agent-answer h3{font-size:15px;margin:16px 0 8px}.agent-answer pre{white-space:pre-wrap;overflow-wrap:anywhere}.agent-answer code{font-size:13px}.agent-answer a{color:#285f8c}
@media(max-width:600px){body{margin:12px}.comparison-summary{padding:12px}.metric-card{margin-right:16px}.scope-card p{display:block;margin-left:0}}
</style><main>
<p class="eyebrow">{{ '版本对比 · 丢帧总结' if answer.has_baseline else '当前版本 · 丢帧总结' }}</p>
{% if answer.totals is defined %}<div class="metrics">
<div class="metric-card"><label>{{ '目标丢帧' if answer.has_baseline else '当前丢帧' }}</label><span class="number">{{ answer.totals.target_frames if answer.totals.target_frames is not none else '未提供' }}</span><span class="unit">帧</span></div>
{% if answer.has_baseline %}<div class="metric-card"><label>基线丢帧</label><span class="number">{{ answer.totals.baseline_frames if answer.totals.baseline_frames is not none else '未提供' }}</span><span class="unit">帧</span></div><div class="metric-card delta"><label>整体数量差</label><span class="number">{{ '%+d'|format(answer.totals.frame_delta) if answer.totals.frame_delta is not none else '未提供' }}</span><span class="unit">帧</span></div>{% endif %}</div>{% endif %}
{% if answer.comparison_scope %}<section class="comparison-summary section"><h2>版本差异与对应范围</h2>
{% for p in answer.comparison_scope.partitions %}{% if answer.comparison_scope.partitions|length>1 %}<p class="operation-name">{{ p.app_name }} / {{ p.atom_scene_operation }}</p>{% endif %}
<div class="scope-grid"><div class="scope-card"><h3>有对应 Trace 的部分 <small>· {{ p.matched.operation_executions }} 次操作执行</small></h3><div class="scope-count">目标 <b>{{ p.matched.target_frames }}</b> <small>帧</small> / 基线 <b>{{ p.matched.baseline_frames }}</b> <small>帧</small></div><p>数量差 <strong>{{ '%+d'|format(p.matched.frame_delta) }} 帧</strong></p></div>
<div class="scope-card missing"><h3>无对应 Trace 的部分 <small>· {{ p.unmatched.operation_executions }} 次操作执行</small></h3><div class="scope-count">目标 <b>{{ p.unmatched.target_frames }}</b> <small>帧</small></div><p>{{ p.unmatched.reason if p.unmatched.operation_executions else '未发现无对应 Trace 的目标执行' }}</p></div></div>{% endfor %}
<p class="boundary-note">仅同执行 ID、同操作的对应范围交给 agent。无对应部分不能据此归因为版本劣化；对应部分帧数相等，也不代表耗时与行为相同。</p></section>{% endif %}
<section class="panel section" id="native-statistics"><h2>原生根因及影响统计</h2>
{% if answer.comparison_scope %}<p class="boundary-note">统计范围：整体已保存的根因事实，包含无对应 Trace 的部分。</p>{% endif %}
{% if root_rows %}<div class="table-wrap"><table class="native-root-table" id="native-root-table"><thead><tr><th>原生根因</th><th>目标影响帧数</th><th>目标影响时长</th>{% if answer.has_baseline %}<th>基线影响</th><th>问题帧数差</th>{% endif %}</tr></thead><tbody>{% for row in root_rows %}{% set stats=row.statistics %}<tr{% if loop.index0 not in primary_root_indices %} hidden data-extra-root{% endif %}><td class="root">{% if row.title|length>90 %}<details class="root-name"><summary title="{{ row.title }}">{{ row.title }}</summary></details>{% else %}{{ row.title }}{% endif %}</td><td class="stat">{{ (stats.target_frames|string)+' 帧' if stats.target_frames is not none else '未量化' }}</td><td class="stat">{% if stats.unquantified_roots|default(0) and stats.target_ns is not none %}已知 {% endif %}{{ ms(stats.target_ns) }}{% if stats.unquantified_roots|default(0) and stats.target_ns is not none %}<div class="muted">部分时长未量化</div>{% endif %}</td>{% if answer.has_baseline %}<td>{{ baseline_impact_label(stats) }}</td><td class="stat">{{ frame_delta_label(stats) }}</td>{% endif %}</tr>{% endfor %}</tbody></table></div>
{% if root_rows|length>primary_root_indices|length %}<button class="root-toggle" type="button" data-expand-native data-extra-count="{{ root_rows|length-primary_root_indices|length }}" aria-controls="native-root-table" aria-expanded="false">展开其余 {{ root_rows|length-primary_root_indices|length }} 项</button>{% endif %}
<p class="boundary-note">主要项按目标影响帧数选取，表格保留原有名称和顺序。各行帧数去重；影响时长可重叠，不相加，也不代表已解释的版本差异。</p>{% else %}<p class="muted">当前未保存可展示的原生根因统计。</p>{% endif %}</section>
{% set generation = agent_generation(answer) %}<div class="agent-state {{ answer.agent_status }}"><span class="badge">{{ '未调用 LLM' if answer.deterministic_notice else generation.label }}</span><span>{{ answer.deterministic_notice if answer.deterministic_notice else generation.detail }}</span></div>
{% if agent_answer_body_html %}<section class="agent-answer section"><h2>分析结论</h2>{% if answer.comparison_scope %}<p class="boundary-note">调查范围：仅同执行 ID、同操作中有对应 Trace 的部分，与上方整体统计分开理解。</p>{% endif %}{{ agent_answer_body_html|safe }}</section>{% endif %}
{% if answer.comparison_scope %}<details class="panel section"><summary>无对应 Trace 的执行明细</summary>{% for p in answer.comparison_scope.partitions %}{% for execution in p.unmatched.executions %}<p class="execution"><strong>{{ execution.execution_id or '身份未保存' }}</strong><span class="muted"> · {{ p.atom_scene_operation }} · 操作序号 {{ execution.operation_index or '未保存' }}</span><br>目标 {{ execution.target_frames }} 帧 · {{ execution.reason }}</p>{% endfor %}{% endfor %}</details>{% endif %}
{% if answer.execution_coverage_comparison is defined %}{% set coverage=answer.execution_coverage_comparison %}<details class="panel section"><summary>执行覆盖数量核验</summary><div class="table-wrap"><table><thead><tr><th>执行范围</th><th>执行数</th><th>目标丢帧</th><th>基线丢帧</th><th>数量差</th></tr></thead><tbody>{% for key,label in [('common','两侧共有执行'),('target_only','目标独有执行'),('baseline_only','基线独有执行')] %}{% set row=coverage.summary[key] %}<tr><td>{{ label }}</td><td>{{ row.executions }}</td><td>{{ '无对应执行' if key=='baseline_only' else row.target_frames }}</td><td>{{ '无对应执行' if key=='target_only' else row.baseline_frames }}</td><td>{{ '%+d'|format(row.frame_delta) }}</td></tr>{% endfor %}</tbody></table></div><p class="boundary-note">此表核查执行覆盖；首屏对应范围还要求操作一致。</p></details>{% endif %}
{% if answer.agent_failure %}<details class="panel section"><summary>运行详情与失败原因</summary><p class="run-error">{{ answer.agent_failure }}</p></details>{% endif %}
</main><script>
const rootToggle=document.querySelector('[data-expand-native]');
if(rootToggle)rootToggle.addEventListener('click',()=>{
  const expanded=rootToggle.getAttribute('aria-expanded')==='true';
  document.querySelectorAll('#native-root-table tr[data-extra-root]').forEach(row=>row.hidden=expanded);
  rootToggle.setAttribute('aria-expanded',String(!expanded));
  rootToggle.textContent=(expanded?'展开其余 ':'收起其余 ')+rootToggle.dataset.extraCount+' 项';
});
</script></html>''', autoescape=True)


REPORT = Template('''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>丢帧总结</title>
<style>
*{box-sizing:border-box}body{font:15px/1.8 system-ui,"Microsoft YaHei",sans-serif;color:#243247;margin:24px;background:white}
p{margin:10px 0}h2{font-size:18px;margin:26px 0 8px}.lead{font-size:17px;margin:0}
.intro{background:#f1f5fa;border-radius:8px;padding:18px}.issue{margin-bottom:24px}
.heading{display:flex;gap:8px;align-items:baseline}.priority{color:#ae3c20;white-space:nowrap}
.table-wrap{overflow-x:auto;margin-top:12px}
table{border-collapse:collapse;width:100%}th,td{border-bottom:1px solid #e7edf4;padding:8px 10px;text-align:left;vertical-align:top}
th,td{border:1px solid #ccd6e2;padding:6px 10px}th{font-size:13px;color:#52647b;background:#f5f8fc}.metric{font-weight:600;font-variant-numeric:tabular-nums;white-space:nowrap}
.root{min-width:150px}
{% if answer.agent_answer_html is defined %}
.agent-status{padding:10px 14px;background:#f1f5fa;border-left:4px solid #4b708f;margin:14px 0}.agent-status.failed,.agent-status.partial{background:#fff7eb;border-color:#c58732}
.agent-analysis{margin:16px 0}.saved-statistics{margin:18px 0}.saved-statistics>summary{cursor:pointer;font-size:17px;font-weight:600}.saved-statistics .table-wrap{max-height:520px;overflow:auto}
.saved-statistics th{position:sticky;top:0}.saved-statistics .root{width:45%;max-width:32rem;overflow-wrap:anywhere}
.root-name>summary{cursor:pointer;overflow-wrap:anywhere}.root-name:not([open])>summary{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.run-details{margin:12px 0;overflow-wrap:anywhere}.run-details>summary{cursor:pointer}
{% endif %}
h3{font-size:15px;margin:16px 0 8px;color:#285f8c}
.boundary{font-size:12px;color:#65758a}.patterns td:first-child{min-width:110px;font-weight:600}.patterns td{font-size:13px}
.evidence{font-size:12px;color:#697b90;overflow-wrap:anywhere}strong{color:#253f5e}
.totals{margin-bottom:10px}.total{display:inline;margin-right:24px}.total label{display:inline;margin-right:8px;color:#52647b}.total b{font-variant-numeric:tabular-nums}.increase{color:#ab381d}
@media(max-width:600px){body{margin:10px}.intro,.issue{padding:12px}.metric{font-size:18px}}
</style>
{% if answer.totals is defined and answer.totals.target_frames is not none %}<div class="totals"><div class="total"><label>{{ '目标丢帧' if answer.has_baseline else '当前丢帧' }}</label><b>{{ answer.totals.target_frames }}</b> 帧</div>
{% if answer.has_baseline %}<div class="total"><label>基线丢帧</label><b>{{ answer.totals.baseline_frames if answer.totals.baseline_frames is not none else '未提供' }}</b> 帧</div><div class="total"><label>丢帧差值</label><b class="{{ 'increase' if answer.totals.frame_delta is not none and answer.totals.frame_delta>0 else '' }}">{{ '%+d'|format(answer.totals.frame_delta) if answer.totals.frame_delta is not none else '未提供' }}</b> 帧</div>{% endif %}</div>{% endif %}
{% if answer.comparison_scope %}<section class="comparison-scope"><h2>有对应 Trace 的部分</h2><p class="boundary">仅同执行 ID、同操作的对应范围进入 agent；下方分析原文只解释这一部分。</p><div class="table-wrap"><table><thead><tr><th>应用 / 操作</th><th>对应操作执行数</th><th>目标丢帧</th><th>基线丢帧</th><th>计数差</th></tr></thead><tbody>{% for p in answer.comparison_scope.partitions %}<tr><td>{{ p.app_name }} / {{ p.atom_scene_operation }}</td><td>{{ p.matched.operation_executions }}</td><td>{{ p.matched.target_frames }}</td><td>{{ p.matched.baseline_frames }}</td><td>{{ '%+d'|format(p.matched.frame_delta) }}</td></tr>{% endfor %}</tbody></table></div>
<h2>无对应 Trace 的部分</h2><p class="boundary">这些执行不进入任何 LLM。保留目标数量统计，基线缺失不记作正常或零耗时，不作性能劣化归因。</p>{% for p in answer.comparison_scope.partitions %}{% if p.unmatched.operation_executions %}<p>{{ p.app_name }} / {{ p.atom_scene_operation }}：{{ p.unmatched.operation_executions }} 次操作执行，目标 {{ p.unmatched.target_frames }} 帧；{{ p.unmatched.reason }}。</p><details><summary>查看无对应 Trace 的执行</summary>{% for execution in p.unmatched.executions %}<p class="boundary">执行 {{ execution.execution_id or '身份未保存' }} · 操作序号 {{ execution.operation_index or '未保存' }} · 目标 {{ execution.target_frames }} 帧 · {{ execution.reason }}</p>{% endfor %}</details>{% endif %}{% endfor %}</section>{% endif %}
{% if answer.agent_answer_html is defined %}{% set generation = agent_generation(answer) %}<div class="agent-status {{ answer.agent_status }}"><strong>统计已生成</strong> · {{ '未调用 LLM' if answer.deterministic_notice else generation.label }}</div>
{% if answer.deterministic_notice %}<p class="lead">{{ answer.deterministic_notice }}</p>{% else %}
<p>{{ generation.detail }}</p>{% if answer.agent_answer_html %}<h2>分析结论 · codrax agent 原文</h2><div class="agent-analysis">{{ answer.agent_answer_html|safe }}</div>{% endif %}
{% endif %}
{% else %}<div class="intro"><p class="lead">{{ answer.summary }}</p></div>{% endif %}
{% if answer.execution_coverage_comparison is defined %}{% set coverage=answer.execution_coverage_comparison %}
<h3>执行覆盖与数量核验</h3><div class="table-wrap"><table><thead><tr><th>执行范围</th><th>执行数</th><th>目标丢帧</th><th>基线丢帧</th><th>计数差</th></tr></thead><tbody>
{% for key,label in [('common','两侧共有执行'),('target_only','目标独有执行'),('baseline_only','基线独有执行')] %}{% set row=coverage.summary[key] %}<tr><td>{{ label }}</td><td>{{ row.executions }}</td><td>{{ '无对应执行' if key=='baseline_only' else row.target_frames }}</td><td>{{ '无对应执行' if key=='target_only' else row.baseline_frames }}</td><td>{{ '%+d'|format(row.frame_delta) }}</td></tr>{% endfor %}
</tbody></table></div><p class="boundary">原生整数投影按已保存物理帧去重；执行身份来自已登记元数据。缺少对应执行不等于基线正常，计数相等不证明逐帧成本或代码行为相同。</p>
{% if not coverage.declared_execution_identity_complete %}<p class="boundary">部分执行身份或帧归属未完整登记，分组表仅供核查已识别范围。</p>{% endif %}
{% endif %}
{% if answer.startup_state_comparison is defined %}<p class="boundary"><strong>{{ answer.startup_state_comparison.text }}</strong></p>{% endif %}
{% for issue in answer.issues %}<section class="issue">
{% if answer.agent_answer_html is defined %}<details class="saved-statistics" {% if not answer.agent_answer_html %}open{% endif %}><summary>原始根因统计（整体范围，{{ issue.root_statistics|length }} 项）</summary>{% if answer.comparison_scope %}<p class="boundary">保留全部保存帧的原始统计，不等同于 agent 调查覆盖或已解释的差异数量。</p>{% endif %}{% else %}
<div class="heading">{% if not answer.hide_priorities %}<span class="priority {{ issue.priority }}">{{ issue.priority }}</span>{% endif %}<h2 title="{{ issue.title }}">{{ issue.title }}</h2></div>
<p class="conclusion">{{ issue.detail }}</p>
{% endif %}
{% set rows = issue.root_statistics if issue.root_statistics is defined else ([{'title':issue.title,'statistics':issue.statistics}] if issue.statistics is defined else []) %}
{% if rows and answer.investigation_themes|default(false) %}<p class="boundary">下表为关联原始根因的保存统计，不代表本调查主题的独立覆盖量或已解释的新增丢帧数。</p>{% endif %}
{% if rows %}<div class="table-wrap"><table><thead><tr><th>问题</th><th>影响帧数</th><th>影响时长</th>{% if answer.has_baseline|default(true) %}<th>基线影响</th><th>问题帧数差</th>{% endif %}</tr></thead><tbody>
{% for row in rows %}{% set stats=row.statistics %}<tr><td class="root">{% if answer.agent_answer_html is defined and row.title|length>90 %}<details class="root-name"><summary title="{{ row.title }}">{{ row.title }}</summary></details>{% else %}{{ row.title }}{% endif %}</td>
<td class="metric">{{ (stats.target_frames|string)+' 帧' if stats.target_frames is not none else '未量化' }}</td>
<td class="metric">{% if stats.unquantified_roots|default(0) and stats.target_ns is not none %}已知 {% endif %}{{ ms(stats.target_ns) }}{% if stats.unquantified_roots|default(0) and stats.target_ns is not none %}<div class="boundary">部分时长未量化</div>{% endif %}</td>
{% if answer.has_baseline|default(true) %}<td>{{ baseline_impact_label(stats) }}</td><td>{{ frame_delta_label(stats) }}</td>{% endif %}</tr>{% endfor %}
</tbody></table></div>{% endif %}
{% if answer.agent_answer_html is defined %}</details>{% else %}
{% if issue.recommendation %}<p><strong>建议：</strong>{{ issue.recommendation }}</p>{% endif %}
<div class="investigation"><h3>分析详情</h3>
{% if issue.patterns %}<div class="table-wrap"><table class="patterns"><thead><tr><th>场景</th><th>分析详情</th><th>待确认</th></tr></thead><tbody>
{% for pattern in issue.patterns %}<tr><td>{{ pattern.name }}</td><td>{{ pattern.finding }}</td><td>{{ pattern.uncertainty }}</td></tr>{% endfor %}
</tbody></table></div>{% endif %}
{% if issue.root_names %}<p>原始根因：{{ issue.root_names|join('；') }}</p>{% endif %}
{% for pattern in issue.patterns|default([]) %}<p class="evidence"><strong>{{ pattern.name }}</strong> · 问题证据：{{ pattern.evidence_labels|join('；') }}{% if pattern.context_evidence_labels %}；旁证（不计影响）：{{ pattern.context_evidence_labels|join('；') }}{% endif %}{% if pattern.counterevidence_labels %}；对照/反例：{{ pattern.counterevidence_labels|join('；') }}{% endif %}</p>{% endfor %}
<p class="evidence">{{ (issue.evidence_labels if issue.evidence_labels is defined else issue.evidence_refs)|join('；') }}</p>
{% if issue.statistics is defined %}{% for root in issue.statistics.roots %}<p class="boundary">{{ root.name }}{% if root.function %} · {{ root.function }}{% endif %}：{{ impact_label(root) }}</p>{% endfor %}{% endif %}
</div>{% endif %}</section>{% endfor %}
<p class="boundary">各行按原始根因统计、帧数去重；影响时长可重叠，不能相加为墙钟或收益。未观测到交互不等于无操作。</p>
{% if answer.other_issues %}<p>{{ answer.other_issues }}</p>{% endif %}{% if answer.limitations %}<p class="boundary">{{ answer.limitations }}</p>{% endif %}
{% if answer.agent_failure %}<details class="run-details"><summary>运行详情与失败原因</summary><p class="boundary">{{ answer.agent_failure }}</p></details>{% endif %}
{% if evidence %}<section><h3>证据来源与时间窗</h3>{% for ref,scope in evidence.items() %}<p class="evidence">{{ evidence_label(scope) }} · {{ scope.get('start_ns','未提供') }}—{{ scope.get('end_ns','未提供') }} ns</p>{% endfor %}</section>{% endif %}
</html>''', autoescape=True)

AGENT_REPORT.globals['agent_generation']=_agent_generation
REPORT.globals['agent_generation']=_agent_generation
