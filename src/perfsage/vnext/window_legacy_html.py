"""Legacy saved-window HTML presentation; no Trace queries or decisions."""
from collections import Counter, defaultdict
from html import escape
from ..reporting import ReportRenderer
import json


def _html(result):
    from perfsage.output_branding import watermark_html
    return watermark_html(_html_content(result))

def _html_content(result):
    assets=ReportRenderer().static_dir
    stylesheet = (assets / 'report.css').read_text(encoding='utf-8')
    def h(value):
        return escape(str(value), quote=True)
    def interval_label(window):
        return '%s～%s ms' % (window['start_ms'],window['end_ms'])
    labels={row['window']['row']:interval_label(row['window']) for row in result['windows']}
    cards = []
    chart_payload={}
    for row in result['windows']:
        item = row['window']
        bounds=row.get('trace_bounds_ms')
        bounds_note=('<p class="window-boundary">Trace 范围：%s～%s ms</p>' % tuple(bounds)
                     if row['status']=='outside_trace' and bounds else '')
        details = ''.join('<tr><td>%s</td><td>%s</td><td>%s</td><td>%.2f ms</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
            h(detail['frame']['thread_name'] or detail['frame']['thread_id']),
            h(detail['frame']['name']),
            '前序候选' if detail['frame'].get('relation')=='prior' else '区间内',
            (detail['frame']['end_ns']-detail['frame']['start_ns']) / 1e6,
            h(detail['conclusion']),
            ('%.2f ms' % detail['impact_ms'] if detail['evidence_status'] == 'supported' else '—'),
            h(detail.get('reason') or '—'))
            for detail in row['details'])
        findings = ''.join('<tr><td>%s</td><td>%d 帧</td><td>%.2f ms</td></tr>' % (
            h(finding['conclusion']), finding['affected_frames'], finding['impact_ms'])
            for finding in row['findings'])
        fence_rows = ''.join('<tr><td>%s</td><td>%.2f ms</td><td>%.2f ms</td></tr>' % (
            h(marker['name']), marker['start_ns'] / 1e6, marker['end_ns'] / 1e6)
            for marker in row['fence_markers'])
        observations=''.join('<li><strong>%s</strong> · %s</li>' % (
            h(observation['title']),h(observation['evidence']))
            for observation in row.get('observations',[]))
        observations += ''.join('<li><strong>呈现服务补充证据</strong> · %s：%s；%s</li>' % (
            h(detail['frame'].get('thread_name') or detail['frame']['thread_id']),
            h(detail['conclusion']), h(detail.get('reason') or '应用关联待验证'))
            for detail in row.get('presentation_service_details', []))
        experience=row.get('experience_impact')
        experience_note=('<p class="window-experience"><strong>体验影响：</strong>%s'
                         '<span class="window-boundary"> · %s</span></p>' % (
                             h(experience['conclusion']),h(experience['evidence']))
                         if experience and experience['status']=='likely_low' else '')
        chart_blocks=[]
        for index,detail in enumerate(row['details']):
            if not detail.get('trace_evidence'):continue
            chart_id='window-chart-%d-%d' % (item['row'],index)
            chart_payload[chart_id]=detail['trace_evidence']
            chart_blocks.append('<div class="window-chart" id="%s"></div>' % chart_id)
        scope_text=' · '.join(h(value) for value in
            (item.get('test_case_name'),item.get('operation_name')) if value)
        source_url=item.get('trace_url') or ''
        source_link=('<a href="%s" target="_blank" rel="noopener noreferrer">打开 Trace</a>' %
                     h(source_url) if source_url.startswith(('https://','http://')) else '')
        cards.append('<section class="panel window-panel" id="window-%d"><div class="panel-header"><div>'
                     '<div class="panel-kicker">区间</div><h2>%s · %s</h2><p>%s%s%s</p></div></div>'
                     '<p><strong>%s</strong></p><p>区间内绘帧 %d · 前序候选帧 %d · 送显信号 %d · PresentFence 等待片段 %d。'
                     '应用线程归属：%s%s</p>%s%s%s%s%s%s%s</section>' % (
                         item['row'], h(item['application_name']), h(interval_label(item)),
                         h(Path(item['local_trace']).name),
                         (' · '+scope_text if scope_text else ''),
                         (' · '+source_link if source_link else ''),
                         h(row['conclusion']), row['frame_count'],
                         row.get('preceding_frame_count',0),row.get('present_signal_count',0),
                         len(row['fence_markers']), '未验证',
                         '；部分候选帧未进入分析预算' if row.get('frames_truncated') else '',
                         experience_note,bounds_note,
                         ('<ul class="window-observations">%s</ul>' % observations if observations else ''),
                         ('<div class="table-wrap"><table class="data-table"><thead><tr><th>结论</th>'
                          '<th>候选绘帧</th><th>线程内候选耗时</th></tr></thead><tbody>%s</tbody></table></div>' % findings
                          if findings else ''),
                         ('<details><summary>查看区间证据</summary><div class="table-wrap"><table class="data-table">'
                          '<thead><tr><th>线程</th><th>函数</th><th>位置</th><th>整帧时长</th><th>分析结论</th>'
                          '<th>候选影响时长</th><th>证据说明</th></tr></thead><tbody>%s</tbody></table></div></details>' % details
                          if details else ''),
                         ('<details><summary>查看 PresentFence 片段</summary><div class="table-wrap">'
                          '<table class="data-table"><thead><tr><th>打点</th><th>开始 (ms)</th>'
                          '<th>结束 (ms)</th></tr></thead><tbody>%s</tbody></table></div></details>' % fence_rows
                          if fence_rows else ''),''.join(chart_blocks)))
    analyzed=sum(row['status']=='analyzed' for row in result['windows'])
    identified=sum(bool(row.get('findings')) for row in result['windows'])
    roots=defaultdict(lambda:dict(windows=set(),frames=0,impact_ms=0.0))
    applications=defaultdict(lambda:dict(windows=[],identified=0,frames=0,prior=0,
                                         roots=Counter(),observations=Counter()))
    structural=defaultdict(lambda:dict(windows=set(),evidence=''))
    for row in result['windows']:
        item=row['window'];app=applications[item['application_name']]
        app['windows'].append(item['row']);app['frames']+=row.get('frame_count',0)
        app['prior']+=row.get('preceding_frame_count',0)
        app['identified']+=bool(row.get('findings'))
        for finding in row.get('findings',[]):
            root=roots[finding['conclusion']];root['windows'].add(item['row'])
            root['frames']+=finding['affected_frames'];root['impact_ms']+=finding['impact_ms']
            app['roots'][finding['conclusion']]+=finding['affected_frames']
        for observation in row.get('observations',[]):
            entry=structural[observation['title']]
            entry['windows'].add(item['row']);entry['evidence']=observation['evidence']
            app['observations'][observation['title']]+=1
    ranked_roots=sorted(roots.items(),key=lambda pair:(-len(pair[1]['windows']),
                                                       -pair[1]['frames'],pair[0]))
    root_rows=''.join('<tr><td>%s</td><td>%d</td><td>%d</td><td>%.2f ms</td>'
                      '<td><a href="#window-%d">查看区间</a></td></tr>' % (
                          h(title),len(info['windows']),info['frames'],info['impact_ms'],
                          min(info['windows'])) for title,info in ranked_roots)
    structural_rows=''.join('<tr><td>%s</td><td>%d</td><td>%s</td>'
                            '<td><a href="#window-%d">查看区间</a></td></tr>' % (
                                h(title),len(info['windows']),h(info['evidence']),
                                min(info['windows'])) for title,info in
                            sorted(structural.items(),key=lambda pair:-len(pair[1]['windows'])))
    app_cards=''.join('<section class="panel window-panel"><div class="panel-header"><div>'
                      '<h2>%s</h2><p>%d 个观测区间 · %d 个区间有具体帧内发现 · '
                      '区间内绘帧 %d · 前序候选帧 %d</p></div></div>'
                      '<p>具体帧内发现：%s</p><p>区间现象：%s</p><p>%s</p></section>' % (
                          h(name),len(info['windows']),info['identified'],info['frames'],info['prior'],
                          '、'.join('%s（%d 帧）' % (h(title),count)
                                   for title,count in info['roots'].most_common(5)) or '—',
                          '、'.join('%s（%d 个区间）' % (h(title),count)
                                   for title,count in info['observations'].most_common(5)) or '—',
                          ' '.join('<a href="#window-%d">%s</a>' % (number,h(labels[number]))
                                   for number in info['windows']))
                      for name,info in sorted(applications.items(),key=lambda pair:-len(pair[1]['windows'])))
    overview_rows=''.join('<tr><td>%s</td><td>%d 个区间</td><td>%d 个候选帧</td>'
                          '<td><a href="#root-cause">查看根因</a></td></tr>' % (
                              h(title),len(info['windows']),info['frames'])
                          for title,info in ranked_roots[:8])
    def table(headers,body):
        return ('<div class="table-wrap"><table class="data-table"><thead><tr>%s</tr></thead>'
                '<tbody>%s</tbody></table></div>' % (
                    ''.join('<th>%s</th>' % h(header) for header in headers),body))
    chart_js=(assets / 'frame_trace_evidence.js').read_text(encoding='utf-8')
    chart_json=(json.dumps(chart_payload,ensure_ascii=False)
                .replace('&','\\u0026').replace('<','\\u003c').replace('>','\\u003e'))
    fence_mode=result['kind']=='fence-gap'
    detail_label='帧分析' if fence_mode else '启动区间详情'
    overview_subtitle=('基于外部观测区间追溯前序绘帧与 Trace 证据' if fence_mode else
                       '基于外部启动区间分析 Trace 中的关键线程与耗时来源')
    detail_subtitle=('区间内绘帧及前序候选帧，完整帧范围取证' if fence_mode else
                     '启动区间内的候选绘帧与活跃线程证据')
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"><title>codrax分析报告</title><style>%s'
            '.window-layout{display:grid;grid-template-columns:220px minmax(0,1fr);gap:20px;align-items:start}'
            '.window-index{position:sticky;top:16px;max-height:calc(100vh - 32px);overflow:auto;padding:14px}'
            '.window-index summary{cursor:pointer;font-weight:600;color:var(--text-strong)}'
            '.window-index a{display:block;padding:8px 6px;color:var(--primary);text-decoration:none;'
            'border-radius:6px;font-size:13px}.window-index a:hover{background:var(--primary-soft)}'
            '.window-panel{margin-bottom:20px;scroll-margin-top:20px}.window-panel>p{line-height:1.65}'
            '.window-boundary{color:var(--text-muted);font-size:13px}.window-main{min-width:0}'
            '.window-main .metric-grid{margin-bottom:20px}.data-table{min-width:650px}details{margin-top:14px}'
            '.window-observations{margin:12px 0;padding-left:22px}.window-observations li{margin:5px 0}'
            '@media(max-width:820px){.window-layout{grid-template-columns:1fr}.window-index{position:static;max-height:none}}'
            '</style></head><body><div class="app-shell"><header class="top-nav"><div class="brand">'
            '<span class="brand-mark"></span><div><div class="brand-title">codrax分析报告</div>'
            '<div class="brand-subtitle">%s</div></div></div>'
            '<nav class="tabs" aria-label="报告页面">'
            '<button class="tab active" data-page-target="overview">总览</button>'
            '<button class="tab" data-page-target="root-cause">根因分析</button>'
            '<button class="tab" data-page-target="application">应用分析</button>'
            '<button class="tab" data-page-target="frame">%s</button></nav>'
            '</header><main class="page-container">'
            '<section id="page-overview" class="report-page active"><div class="page-heading">'
            '<h1>总览</h1><p>%s</p></div>'
            '<section class="metric-grid"><article class="metric-card"><div class="metric-label">输入区间</div>'
            '<div class="metric-value">%d</div></article><article class="metric-card">'
            '<div class="metric-label">已分析区间</div><div class="metric-value">%d</div></article>'
            '<article class="metric-card"><div class="metric-label">有具体发现的区间</div>'
            '<div class="metric-value">%d</div></article><article class="metric-card">'
            '<div class="metric-label">Trace 数</div><div class="metric-value">%d</div></article></section>'
            '<section class="panel"><div class="panel-header"><h2>主要帧内发现</h2></div>%s</section>'
            '<section class="panel"><div class="panel-header"><h2>待核实的区间方向</h2></div>%s</section></section>'
            '<section id="page-root-cause" class="report-page"><div class="page-heading">'
            '<h1>根因分析</h1><p>帧内已获得的具体证据；与观测到的送显间隔之间仍需核实关联</p></div>'
            '<section class="panel"><h2>具体帧内发现</h2>%s</section>'
            '<section class="panel"><h2>待核实的区间方向</h2>%s</section></section>'
            '<section id="page-application" class="report-page"><div class="page-heading">'
            '<h1>应用分析</h1></div>%s</section>'
            '<section id="page-frame" class="report-page"><div class="window-layout">'
            '<aside class="panel window-index"><details open><summary>目录</summary>%s</details></aside>'
            '<div class="window-main"><div class="page-heading"><h1>%s</h1>'
            '<p>%s</p></div>%s</div></div></section>'
            '</main></div><script>%s\nconst WINDOW_FRAME_CHARTS=%s;'
            'for(const [id,evidence] of Object.entries(WINDOW_FRAME_CHARTS)){const node='
            'document.getElementById(id);if(node)node.innerHTML='
            'PerfSageFrameTraceEvidence.render({trace_evidence:evidence});}'
            'const tabs=document.querySelectorAll("[data-page-target]");'
            'const pages=document.querySelectorAll(".report-page");'
            'function showPage(name){pages.forEach(p=>p.classList.toggle("active",p.id==="page-"+name));'
            'tabs.forEach(t=>t.classList.toggle("active",t.dataset.pageTarget===name));}'
            'tabs.forEach(t=>t.addEventListener("click",()=>{location.hash=t.dataset.pageTarget;}));'
            'function syncPage(){let hash=location.hash.slice(1);'
            'showPage(hash.startsWith("window-")?"frame":'
            '(hash==="root-cause"||hash==="application"||hash==="frame"?hash:"overview"));'
            'if(hash.startsWith("window-"))document.getElementById(hash)?.scrollIntoView();}'
            'window.addEventListener("hashchange",syncPage);syncPage();</script></body></html>') % (
                stylesheet, 'PresentFence 间隔' if fence_mode else '应用启动',
                h(detail_label),h(overview_subtitle),
                len(result['windows']), analyzed, identified,result['trace_count'],
                table(['发现','覆盖区间','候选帧','详情'],overview_rows) if overview_rows else '<p>当前未获得具体帧内根因。</p>',
                table(['现象','覆盖区间','证据边界','详情'],structural_rows) if structural_rows else '<p>当前无区间级线索。</p>',
                table(['发现','覆盖区间','候选帧','候选影响时长','详情'],root_rows) if root_rows else '<p>当前未获得具体帧内根因。</p>',
                table(['现象','覆盖区间','证据边界','详情'],structural_rows) if structural_rows else '<p>当前无区间级现象。</p>',
                app_cards,
                ''.join('<a href="#window-%d">%s · %s</a>' % (
                    row['window']['row'], h(row['window']['application_name']),
                    h(interval_label(row['window'])))
                    for row in result['windows']),h(detail_label),h(detail_subtitle),
                ''.join(cards),chart_js,chart_json)
