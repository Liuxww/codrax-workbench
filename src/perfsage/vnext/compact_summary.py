"""Conclusion-first presentation using the report's existing visual style."""
from jinja2 import Template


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
h3{font-size:15px;margin:16px 0 8px;color:#285f8c}
.boundary{font-size:12px;color:#65758a}.patterns td:first-child{min-width:110px;font-weight:600}.patterns td{font-size:13px}
.evidence{font-size:12px;color:#697b90;overflow-wrap:anywhere}strong{color:#253f5e}
.totals{margin-bottom:10px}.total{display:inline;margin-right:24px}.total label{display:inline;margin-right:8px;color:#52647b}.total b{font-variant-numeric:tabular-nums}.increase{color:#ab381d}
@media(max-width:600px){body{margin:10px}.intro,.issue{padding:12px}.metric{font-size:18px}}
</style>
{% if answer.totals is defined and answer.totals.target_frames is not none %}<div class="totals"><div class="total"><label>{{ '目标丢帧' if answer.has_baseline else '当前丢帧' }}</label><b>{{ answer.totals.target_frames }}</b> 帧</div>
{% if answer.has_baseline %}<div class="total"><label>基线丢帧</label><b>{{ answer.totals.baseline_frames if answer.totals.baseline_frames is not none else '未提供' }}</b> 帧</div><div class="total"><label>丢帧差值</label><b class="{{ 'increase' if answer.totals.frame_delta is not none and answer.totals.frame_delta>0 else '' }}">{{ '%+d'|format(answer.totals.frame_delta) if answer.totals.frame_delta is not none else '未提供' }}</b> 帧</div>{% endif %}</div>{% endif %}
<div class="intro"><p class="lead">{{ answer.summary }}</p></div>
{% if answer.startup_state_comparison is defined %}<p class="boundary"><strong>{{ answer.startup_state_comparison.text }}</strong></p>{% endif %}
{% for issue in answer.issues %}<section class="issue">
<div class="heading"><span class="priority {{ issue.priority }}">{{ issue.priority }}</span><h2 title="{{ issue.title }}">{{ issue.title }}</h2></div>
<p class="conclusion">{{ issue.detail }}</p>
{% set rows = issue.root_statistics if issue.root_statistics is defined else ([{'title':issue.title,'statistics':issue.statistics}] if issue.statistics is defined else []) %}
{% if rows %}<div class="table-wrap"><table><thead><tr><th>问题</th><th>影响帧数</th><th>影响时长</th>{% if answer.has_baseline|default(true) %}<th>基线影响</th><th>问题帧数差</th>{% endif %}</tr></thead><tbody>
{% for row in rows %}{% set stats=row.statistics %}<tr><td class="root">{{ row.title }}</td>
<td class="metric">{{ (stats.target_frames|string)+' 帧' if stats.target_frames is not none else '未量化' }}</td>
<td class="metric">{% if stats.unquantified_roots|default(0) and stats.target_ns is not none %}已知 {% endif %}{{ ms(stats.target_ns) }}{% if stats.unquantified_roots|default(0) and stats.target_ns is not none %}<div class="boundary">部分时长未量化</div>{% endif %}</td>
{% if answer.has_baseline|default(true) %}<td>{{ baseline_impact_label(stats) }}</td><td>{{ frame_delta_label(stats) }}</td>{% endif %}</tr>{% endfor %}
</tbody></table></div>{% endif %}
<p><strong>建议：</strong>{{ issue.recommendation }}</p>
<div class="investigation"><h3>分析详情</h3>
{% if issue.patterns %}<div class="table-wrap"><table class="patterns"><thead><tr><th>场景</th><th>分析详情</th><th>待确认</th></tr></thead><tbody>
{% for pattern in issue.patterns %}<tr><td>{{ pattern.name }}</td><td>{{ pattern.finding }}</td><td>{{ pattern.uncertainty }}</td></tr>{% endfor %}
</tbody></table></div>{% endif %}
{% if issue.root_names %}<p>原始根因：{{ issue.root_names|join('；') }}</p>{% endif %}
{% for pattern in issue.patterns|default([]) %}<p class="evidence"><strong>{{ pattern.name }}</strong> · 问题证据：{{ pattern.evidence_labels|join('；') }}{% if pattern.context_evidence_labels %}；旁证（不计影响）：{{ pattern.context_evidence_labels|join('；') }}{% endif %}{% if pattern.counterevidence_labels %}；对照/反例：{{ pattern.counterevidence_labels|join('；') }}{% endif %}</p>{% endfor %}
<p class="evidence">{{ (issue.evidence_labels if issue.evidence_labels is defined else issue.evidence_refs)|join('；') }}</p>
{% if issue.statistics is defined %}{% for root in issue.statistics.roots %}<p class="boundary">{{ root.name }}{% if root.function %} · {{ root.function }}{% endif %}：{{ impact_label(root) }}</p>{% endfor %}{% endif %}
</div></section>{% endfor %}
<p class="boundary">各行按原始根因统计、帧数去重；影响时长可重叠，不能相加为墙钟或收益。未观测到交互不等于无操作。</p>
{% if answer.other_issues %}<p>{{ answer.other_issues }}</p>{% endif %}{% if answer.limitations %}<p class="boundary">{{ answer.limitations }}</p>{% endif %}
<section><h3>证据来源与时间窗</h3>{% for ref,scope in evidence.items() %}<p class="evidence">{{ evidence_label(scope) }} · {{ scope.get('start_ns','未提供') }}—{{ scope.get('end_ns','未提供') }} ns</p>{% endfor %}</section>
</html>''', autoescape=True)
