import json
from examples.full_analysis_provider import FullAnalysisProvider
from perfsage.scoped_preview import generate_scope_previews, timeline


def test_empty_focus_logs_exact_unmet_gates_without_evidence_payload(caplog):
    from perfsage.scoped_preview import problem_focus
    p=dict(problem_id='problem-42',scope={'app_name':'A'},result_type='phenomenon',
        diagnosis_status='needs_more_evidence',wait_change_evidence={'private':'DO_NOT_LOG'},
        evidence=[{'payload':'DO_NOT_LOG'}],impact={})
    assert '具体原因未明' in problem_focus([p])
    assert 'NO_ELIGIBLE_FINDING' in caplog.text
    diagnostic=next(json.loads(r.getMessage().split('diagnostic=',1)[1]) for r in caplog.records
                    if 'status=excluded diagnostic=' in r.getMessage())
    assert diagnostic['problem_id']=='problem-42'
    assert not any(diagnostic['checks'].values())
    assert len(diagnostic['unmet_conditions'])==4
    assert diagnostic['evidence_count']==1
    assert 'DO_NOT_LOG' not in caplog.text


def test_concrete_focus_does_not_log_empty_warning(caplog):
    from perfsage.scoped_preview import problem_focus
    problem_focus([dict(problem_id='cause',title='原因',result_type='root_cause',impact={})])
    assert 'status=empty' not in caplog.text


def test_timeline_tooltip_uses_function_name_for_single_and_grouped_frames():
    row=dict(test_case_execution_id='1',frame_id='sequence-123',function_name='doFrame<42>',
             frame_start_time_us=1000,frame_duration_ms=120,_operation_start=0,_jank=True)
    for rows in ([row], [row,dict(row,frame_id='sequence-124')]):
        svg=timeline({'target':rows})
        assert 'doFrame&lt;42&gt;' in svg
        assert 'sequence-123' not in svg


def test_successful_empty_baseline_counts_as_zero_but_absent_baseline_unknown(tmp_path):
    provider=FullAnalysisProvider()
    raw={side:{key:df.to_dict('records') for key,df in tables.items()}
         for side,tables in provider.tables.items()}
    raw['baseline']['frames']=[]
    raw['baseline']['jank']=[]
    generate_scope_previews(tmp_path,raw_tables=raw,analysis_results=[])
    pages=json.loads((tmp_path/'scope_fragments.json').read_text(encoding='utf-8'))['pages']
    for page in pages.values():
        assert '基线丢帧 <strong>0</strong> 帧' in page
        assert '基线丢帧 <strong>—</strong>' not in page
        assert '劣化 <strong>' in page
    generate_scope_previews(tmp_path,raw_tables={'target':raw['target']},analysis_results=[])
    pages=json.loads((tmp_path/'scope_fragments.json').read_text(encoding='utf-8'))['pages']
    for page in pages.values():
        assert '基线丢帧 <strong>—</strong>' in page


def test_function_titles_are_short_without_changing_evidence():
    from perfsage.scoped_preview import display_problem
    from perfsage.function_change import change_title
    assert change_title(['doFrame','measure','measureChild'],'more_calls')=='measureChild 调用次数增加'
    assert change_title(['doFrame','decodeImage'],'slower_calls+more_wait_per_call')=='decodeImage 经过时间增加（执行/等待构成未明确）'
    assert change_title(['f'],'more_calls+slower_calls')=='f 调用次数和单次经过时间增加（执行/等待构成未明确）'
    original=dict(title='复杂旧标题',evidence=[{'signature':['call','main',['doFrame','measure']]}],
                  change_evidence={'kind':'slower_calls'})
    updated=display_problem(original)
    assert updated['title']=='measure 经过时间增加（执行/等待构成未明确）'
    assert updated['evidence']==original['evidence'] and original['title']=='复杂旧标题'
    pairs=[dict(target=dict(count=6,total_ms=84,mean_ms=14),baseline=dict(count=1,total_ms=14,mean_ms=14))]
    assert change_title(['measureChild'],'more_calls',pairs)=='measureChild 调用次数增加 5 次'
    pairs=[dict(target=dict(total_ms=n),baseline=dict(total_ms=9)) for n in (85,90)]
    assert change_title(['decodeImage'],'slower_calls',pairs)=='decodeImage 经过时间增加 76～81 ms（执行/等待构成未明确）'
    competition=dict(title='Worker受高负载线程抢占，等待CPU增加',
        wait_cause_evidence={'code':'cpu_competition','threads':['Worker'],
            'competitors':[{'thread':'system / BusyWorker','cpu_load':24}]})
    assert display_problem(competition)['title']=='Worker等待CPU增加，疑似与system / BusyWorker竞争CPU'


def test_detail_tables_show_target_baseline_delta_without_filling_missing_states():
    from perfsage.scoped_preview import evidence_tables, issues
    p=dict(title='等待增加',impact={},wait_change_evidence={'example_pairs':[
        dict(frame_key='<frame>',target={'duration_ms':90,'count':1,'states_ms':{'runnable':60}},
             baseline={'duration_ms':8,'count':1,'states_ms':{}})]})
    html=evidence_tables(p,'difference')
    assert '<th>目标</th><th>基线</th><th>差值</th>' in html
    assert '+82' in html and '&lt;frame&gt;' in html
    assert '等待 CPU（ms）</td><td>60</td><td>—</td>' in html
    assert '<td colspan="4">' in issues([p],'difference')


def test_horizontal_evidence_and_focus_links_preserve_values():
    from perfsage.scoped_preview import evidence_tables, issues, problem_focus, problem_anchor
    pairs=[dict(frame_key=k,target={'total_ms':v,'count':2,'mean_ms':v/2},
                baseline={'total_ms':10,'count':1,'mean_ms':10}) for k,v in [('small',20),('large',40)]]
    p=dict(problem_id='demo',scope={},title='decode 耗时增加',impact={'affected_frames':2},
           change_evidence={'example_pairs':pairs})
    html=evidence_tables(p,'difference')
    assert html.count('<tbody>')==1 and html.count('<tr>')==3
    assert html.index('large')<html.index('small')
    assert '目标单次 ms' in html and '+30' in html
    assert 'href="#'+problem_anchor(p)+'"' in problem_focus([p])
    assert 'id="'+problem_anchor(p)+'"' in issues([p],'difference')
    assert '<th>预期收益（帧）</th>' in issues([p],'difference')
    assert '处理方向' not in issues([p],'difference')


def test_issues_rank_only_by_affected_frames_before_applying_limit():
    from perfsage.scoped_preview import issues
    small=dict(title='小范围具体变化',impact={'affected_frames':2},change_evidence={'example_pairs':[]})
    large=dict(title='大范围异常',impact={'affected_frames':20})
    medium=dict(title='中范围异常',impact={'affected_frames':7})
    output=issues([small,large,medium],'difference')
    assert output.index('大范围异常') < output.index('中范围异常') < output.index('小范围具体变化')
    limited=issues([small,large,medium],'difference',limit=1)
    assert '大范围异常' in limited and '小范围具体变化' not in limited
    assert '按影响帧数从大到小' not in limited
    assert '不同问题的影响可能重叠' not in output


def test_short_wait_summary_keeps_sample_qualifier_and_full_evidence():
    from perfsage.scoped_preview import evidence_summary, issues
    p=dict(title='等待增长',impact={},wait_change_evidence={'example_pairs':[
        dict(frame_key='secret-frame-id',target=dict(duration_ms=90,count=1,states_ms={'runnable':68.8}),
             baseline=dict(duration_ms=8,count=1,states_ms={'runnable':3.2}),state_delta_ms={'runnable':65.6})]})
    summary=evidence_summary(p)
    assert '已核查样本' in summary and '65.60 ms' in summary
    assert 'secret-frame-id' not in summary
    output=issues([p],'difference')
    assert '<summary>对比数据与位置</summary>' in output
    assert 'secret-frame-id' in output


def test_wait_summary_reports_the_diagnosed_state_not_an_unrelated_larger_delta():
    from perfsage.scoped_preview import evidence_summary
    p=dict(wait_change_evidence={'kind':'runnable_increase','example_pairs':[dict(
        target={'duration_ms':20,'count':1},baseline={'duration_ms':5,'count':1},
        state_delta_ms={'running':12,'runnable':7})]},
        wait_cause_evidence={'summary':'Worker受到CPU竞争影响。'})
    summary=evidence_summary(p)
    assert '等待 CPU：增加 7 ms' in summary
    assert '线程执行：增加 12 ms' not in summary


def test_scope_pages_use_raw_jank_counts_and_separate_layouts(tmp_path):
    provider=FullAnalysisProvider()
    for side,tables in provider.tables.items():
        (tmp_path/(side+'_raw_tables.json')).write_text(json.dumps({k:v.to_dict('records') for k,v in tables.items()},ensure_ascii=False),encoding='utf-8')
    outputs=generate_scope_previews(tmp_path)
    pages={k:__import__('pathlib').Path(v).read_text(encoding='utf-8') for k,v in outputs.items()}
    fragments=json.loads((tmp_path/'scope_fragments.json').read_text(encoding='utf-8'))
    assert set(pages)=={'application','test-case','operation'}
    assert fragments['schema_version']=='unified_scope_previews/0.1'
    assert set(fragments['pages'])=={'application','test-case','operation'}
    assert '重点用例与数据对比' in fragments['pages']['application']
    assert '各次执行丢帧差值' in fragments['pages']['test-case']
    assert '按执行分开的帧耗时时间轴' in fragments['pages']['operation']
    assert '重点用例与数据对比' in pages['application']
    assert '各次执行丢帧差值' in pages['test-case']
    assert '按执行分开的帧耗时时间轴' in pages['operation']
    assert '按执行分开的帧耗时时间轴' not in pages['application']
    assert '目标丢帧 <strong>37</strong> 帧' in pages['application']
    assert '目标丢帧 <strong>23</strong> 帧' in pages['operation']
    assert '当前范围未发现明确异常' in pages['application']
    assert 'id="application-filter"' not in pages['application']
    for level in ('test-case','operation'):
        assert 'id="application-filter"' in pages[level]
    assert 'id="case-filter"' not in pages['test-case']
    assert 'data-ranking-app="阅读器" data-ranking-case=""' in pages['test-case']
    assert 'id="case-filter"' in pages['operation']
    assert 'data-ranking-app="阅读器" data-ranking-case="列表布局重复工作"' in pages['operation']
    assert '<th>执行ID</th>' not in pages['operation']
    assert '目标 13 帧｜基线 3 帧｜差值' in pages['operation']
    for level,page in pages.items():
        if level!='operation':
            assert page.index('<th>目标丢帧</th>') < page.index('<th>基线丢帧</th>')
        assert 'id="report-directory"' in page
        assert 'aria-label="卡片与问题目录"' in page


def test_comparisons_always_show_target_first():
    from perfsage.case_batch_report import paired_chart
    chart=paired_chart([('操作',12,3)])
    assert chart.index('class="target"') < chart.index('class="baseline"')
    assert chart.index('class="bar target"') < chart.index('class="bar baseline"')
    row=dict(test_case_execution_id='1',frame_id='1',frame_start_time_us=1000,
             frame_duration_ms=20,_operation_start=0,_jank=True)
    svg=timeline({'baseline':[row],'target':[row]})
    target='class="lane-label" data-trial="1" x="10" y="60" font-size="13">目标'
    baseline='class="lane-label" data-trial="1" x="10" y="120" font-size="13">基线'
    assert svg.index(target) < svg.index(baseline)


def test_timeline_pairs_same_trial_and_marks_only_measured_difference_windows():
    def row(trial,frame,start,duration,jank):
        return dict(test_case_execution_id=trial,frame_id=frame,frame_start_time_us=start,
                    frame_duration_ms=duration,_operation_start=0,_jank=jank)
    target=[row('trial-1','t1',1000,35,True),row('trial-2','t2',1000,8,False)]
    baseline=[row('trial-1','b1',1000,8,False),row('trial-2','b2',1000,8,False)]
    svg=timeline({'target':target,'baseline':baseline})
    assert (svg.index('data-trial="trial-1"') <
            svg.index('data-trial="trial-1"',svg.index('data-trial="trial-1"')+1) <
            svg.index('data-trial="trial-2"'))
    assert svg.count('class="difference-window"')==2  # separate real positions, one per side
    assert '重点异常区间' in svg


def test_timeline_uses_target_jank_not_small_normal_frame_differences():
    def rows(duration, jank, trial):
        return [dict(test_case_execution_id=trial,frame_id=str(i),frame_start_time_us=i*1000,
                     frame_duration_ms=duration,_operation_start=0,_jank=jank) for i in range(3)]
    svg=timeline({'target':rows(12,False,'normal')+rows(120,True,'jank'),
                  'baseline':rows(8,False,'normal')+rows(120,True,'jank')})
    assert svg.count('class="difference-window"')==2
    assert 'data-kind="target_jank" data-trial="jank"' in svg
    assert '目标丢帧 3 帧' in svg
    assert 'data-kind="strong_non_jank"' not in svg
    # A sustained material change is the exception, not ordinary frame noise.
    strong=timeline({'target':rows(24,False,'normal'),'baseline':rows(8,False,'normal')})
    assert 'data-kind="strong_non_jank"' in strong
    assert '无丢帧但耗时明显增加' in strong


def test_timeline_target_only_highlights_do_not_spill_into_other_executions():
    rows=[dict(test_case_execution_id=trial,frame_id=trial,frame_start_time_us=0,
               frame_duration_ms=120,_operation_start=0,_jank=True) for trial in ('1','2')]
    svg=timeline({'target':rows},baseline_available=False)
    assert svg.count('class="difference-window"')==2
    assert svg.count('height="51" fill="#f6c86d" fill-opacity=".20" stroke="none"')==2  # target-only borderless highlights
    assert 'P90耗时最大增加' not in svg and ' · 基线丢帧' not in svg


def test_focus_prefers_deeper_cause_but_keeps_unexplained_shallow_finding():
    from perfsage.scoped_preview import problem_focus
    common=dict(scope={'app_name':'A'},impact={'affected_frame_keys':['f1','f2'],
                                              'affected_frames':2})
    shallow=dict(common,problem_id='measure',title='measure 耗时增加',
                 change_evidence={'kind':'slower_calls'},evidence=[])
    deeper=dict(common,problem_id='worker',parent_feature_id='measure',
                title='MapDataWorker执行负载增加，延长主线程等待',
                wait_change_evidence={'kind':'running_increase'},
                wait_cause_evidence={'causal_claim':True,'summary':'MapDataWorker同步工作增加'},
                evidence=[])
    html=problem_focus([shallow,deeper])
    assert deeper['title'] in html and shallow['title'] not in html
    standalone=dict(scope={'app_name':'B'},problem_id='layout',title='layout 耗时增加',
                    impact={'affected_frame_keys':['f3'],'affected_frames':1},
                    change_evidence={'kind':'slower_calls'},evidence=[])
    assert standalone['title'] in problem_focus([standalone])
    parent=dict(common,problem_id='parent',title='measure 耗时增加',
                change_evidence={'kind':'slower_calls'},
                evidence=[{'signature':['call','main',['doFrame','measure']]}])
    child=dict(common,problem_id='child',title='measureChild 调用次数增加',
               change_evidence={'kind':'more_calls'},
               evidence=[{'signature':['call','main',['doFrame','measure','measureChild']]}])
    nested=problem_focus([parent,child])
    assert child['title'] in nested and parent['title'] not in nested
    repeated=dict(deeper,problem_id='worker-2',impact={'affected_frame_keys':['f4'],'affected_frames':1})
    combined=problem_focus([deeper,repeated])
    import re
    assert combined.count(deeper['title'])==1 and '影响 3 丢帧' in re.sub('<[^>]+>', '', combined)


def test_timeline_escapes_names_and_preserves_execution_lanes():
    rows=[dict(test_case_execution_id=trial,frame_id='<bad>',frame_start_time_us=start+10000,
               frame_duration_ms=25,_operation_start=start,_jank=True)
          for trial,start in [('<trial1>',1000000),('trial2',9000000)]]
    svg=timeline({'target':rows})
    assert '&lt;trial1&gt;' in svg and '<trial1>' not in svg
    assert '&lt;bad&gt;' in svg
    assert svg.count('class="timeline-overview"')==2
    assert svg.count('class="timeline-optional-detail"')==2
    assert svg.count('class="timeline-trial trial-block"')==2
    assert '35.00 ms' in svg  # relative range, not the gap between executions


def test_timeline_aggregates_visual_marks_without_dropping_full_counts():
    rows=[dict(test_case_execution_id='trial',frame_id=str(i),frame_start_time_us=i*1000,
               frame_duration_ms=30 if i%100==0 else 8,_operation_start=0,_jank=i%100==0)
          for i in range(2000)]
    svg=timeline({'target':rows})
    assert svg.count('class="timeline-density"')<=80
    assert svg.count('class="timeline-frame"')<=3*80*2  # bounded zooms, normal/jank kept separate
    assert '包含 ' in svg and '帧｜其中丢帧 ' in svg
    assert '目标正常帧' in svg and '重点异常区间' in svg
    assert 'class="timeline-density"' not in svg
    assert '<details class="timeline-optional-detail">' in svg


def test_timeline_draws_only_present_event_types_and_exposes_visual_legend():
    row=dict(test_case_execution_id='trial',frame_id='1',frame_start_time_us=1100,
             frame_duration_ms=20,_operation_start=1000,_jank=True)
    events=[dict(test_case_execution_id='trial',event_type='click',event_start_time_us=1000,
                 event_end_time_us=1000,thread_name='main'),
            dict(test_case_execution_id='trial',event_type='resume',event_start_time_us=1050,
                 event_end_time_us=1050,thread_name='main')]
    svg=timeline({'target':[row]},{'target':events})
    assert 'aria-label="时间轴图例"' in svg
    assert '点击' in svg and '生命周期 Resume' in svg
    assert '生命周期 Pause' not in svg and '滑动' not in svg
    assert svg.count('class="timeline-event"')==2


def test_explicit_runtime_tables_override_bounded_audit_samples(tmp_path):
    provider=FullAnalysisProvider()
    for side,tables in provider.tables.items():
        sample={name:table.head(1).to_dict('records') for name,table in tables.items()}
        (tmp_path/(side+'_raw_tables.json')).write_text(
            json.dumps(sample,ensure_ascii=False),encoding='utf-8')
    outputs=generate_scope_previews(tmp_path,raw_tables=provider.tables,analysis_results=[])
    application=__import__('pathlib').Path(outputs['application']).read_text(encoding='utf-8')
    assert '目标丢帧 <strong>37</strong> 帧' in application


def test_interval_clue_is_not_presented_as_actionable_problem():
    from perfsage.scoped_preview import organized_issues, manual_review
    p=dict(problem_id='p',title='第1次resume之后的区间丢帧增加',scope={},
           impact={'affected_frame_keys':['a'],'affected_frames':1},
           interval_evidence={'baseline_janks':0,'target_janks':1})
    assert '人工复核线索' not in organized_issues([p],'difference')
    html=manual_review([p])
    assert '人工复核线索' in html
    assert '需要继续取证' not in html and '不输出通用修改建议' not in html
    assert '暂未形成具体处理建议' not in html
    assert html.index('异常与代表帧') < html.index(p['title'])


def test_manual_review_locates_frames_inside_each_execution():
    from perfsage.scoped_preview import manual_review
    p=dict(problem_id='p',title='异常',scope={'test_scene_name':'不应重复的用例'},
        impact={'affected_frame_keys':['t::1','t::2'],'affected_frames':2})
    rows=[dict(trace_id='t',frame_id=str(i),test_case_execution_id=f'执行{i}',
        operation_id=f'op{i}',frame_start_time_us=1_000_000+i*100_000,
        _operation_start=1_000_000,frame_duration_ms=120) for i in (1,2)]
    html=manual_review([p],rows)
    assert '<strong>执行1</strong><small>操作开始后 100.00～220.00 ms</small><small>代表帧 1</small>' in html
    assert '<strong>执行2</strong><small>操作开始后 200.00～320.00 ms</small><small>代表帧 2</small>' in html
    assert html.count('class="review-location"')==2
    assert '不应重复的用例' not in html


def test_filter_script_links_app_case_cards_and_charts():
    import shutil
    import subprocess
    import pytest
    from perfsage.scoped_preview import FILTER_SCRIPT
    node=shutil.which('node')
    if not node:
        pytest.skip('Node required for offline filter interaction test')
    harness=r'''
const assert = require('assert');
function select(value) { return {value, listeners:{}, options:[],
  add(o){this.options.push(o)}, replaceChildren(...o){this.options=o},
  addEventListener(k,f){this.listeners[k]=f}}; }
global.Option = function(label,value){return {label,value}};
const app=select('A'), testcase=select(''), status={};
const cards=[['A','same'],['A','second'],['B','same']].map(([app,c])=>({dataset:{app,case:c}}));
const charts=[['A','same'],['A','second'],['B','same'],['','']].map(([a,c])=>({dataset:{rankingApp:a,rankingCase:c}}));
global.document={getElementById:id=>({'application-filter':app,'case-filter':testcase,'filter-status':status}[id]),
 querySelectorAll:s=>s.startsWith('article')?cards:charts};
'''
    assertions=r'''
assert.deepStrictEqual(cards.map(c=>c.hidden),[false,true,true]);
assert.strictEqual(charts[0].hidden,false);
testcase.value='second'; testcase.listeners.change();
assert.deepStrictEqual(cards.map(c=>c.hidden),[true,false,true]);
assert.strictEqual(charts[1].hidden,false);
app.value='B'; app.listeners.change();
assert.strictEqual(testcase.value,'same');
assert.deepStrictEqual(cards.map(c=>c.hidden),[true,true,false]);
assert.deepStrictEqual(testcase.options.map(o=>o.value),['','same']);
assert.strictEqual(charts[2].hidden,false);
app.value=''; app.listeners.change();
assert.ok(cards.every(c=>!c.hidden));
assert.strictEqual(charts[3].hidden,false);
'''
    subprocess.run([node,'-e',harness+FILTER_SCRIPT.replace('<script>','').replace('</script>','')+assertions],check=True,capture_output=True,text=True)
    app_only=harness.replace("'case-filter':testcase", "'case-filter':null").replace("[['A','same'],['A','second'],['B','same'],['','']]", "[['A',''],['B',''],['','']]")
    app_assertions=r'''
assert.deepStrictEqual(cards.map(c=>c.hidden),[false,false,true]);
assert.strictEqual(charts[0].hidden,false);
app.value='B'; app.listeners.change();
assert.deepStrictEqual(cards.map(c=>c.hidden),[true,true,false]);
assert.strictEqual(charts[1].hidden,false);
app.value=''; app.listeners.change();
assert.ok(cards.every(c=>!c.hidden));
assert.strictEqual(charts[2].hidden,false);
'''
    subprocess.run([node,'-e',app_only+FILTER_SCRIPT.replace('<script>','').replace('</script>','')+app_assertions],check=True,capture_output=True,text=True)


def test_directory_anchors_and_filter_changes():
    import shutil
    import subprocess
    import pytest
    from perfsage.scoped_preview import TOC_SCRIPT
    node=shutil.which('node')
    if not node:
        pytest.skip('Node required for directory interaction test')
    harness=r'''
const assert=require('assert');
function element(text='',problem=false) { return {textContent:text,children:[],listeners:{},dataset:problem?{problemTitle:text}:{},
 append(...nodes){this.children.push(...nodes)},replaceChildren(){this.children=[]},
 addEventListener(name,fn){this.listeners[name]=fn},hasAttribute(name){return problem && name==='data-problem-title'},
 querySelectorAll(){return []}}; }
const heading=element('处理方向'), problem=element('Worker 等待增加',true);
const first={hidden:false,hasAttribute:()=>false,querySelector:()=>element('用例 A'),querySelectorAll:()=>[heading,problem]};
const second={hidden:true,hasAttribute:()=>false,querySelector:()=>element('用例 B'),querySelectorAll:()=>[]};
const list=element();
const main={querySelectorAll:()=>[first,second]};
let refresh;
global.MutationObserver=class {constructor(fn){refresh=fn} observe(){}};
global.document={querySelector:()=>main,getElementById:()=>list,createElement:()=>element(),
 listeners:{},addEventListener(name,fn){this.listeners[name]=fn}};
global.window={location:{hash:''},listeners:{},addEventListener(name,fn){this.listeners[name]=fn}};
'''
    assertions=r'''
assert.strictEqual(list.children.length,1);
const card=list.children[0].children[0];
assert.strictEqual(card.open,true);
assert.strictEqual(card.children[0].children[0].href,'#'+first.id);
const section=card.children[1].children[0].children[0];
assert.strictEqual(section.open,false);
assert.strictEqual(section.children[0].children[0].href,'#'+heading.id);
const problemLink=section.children[1].children[0].children[0];
assert.strictEqual(problemLink.href,'#'+problem.id);
assert.strictEqual(problemLink.textContent,'Worker 等待增加');
section.open=true; section.listeners.toggle();
card.open=false; card.listeners.toggle();
refresh();
assert.strictEqual(list.children[0].children[0].open,false);
assert.strictEqual(list.children[0].children[0].children[1].children[0].children[0].open,true);
assert.notStrictEqual(heading.id,problem.id);
first.hidden=true; second.hidden=false; refresh();
assert.strictEqual(list.children.length,1);
assert.strictEqual(list.children[0].children[0].textContent,'用例 B');
second.hasAttribute=name=>name==='data-toc-tail';
second.dataset={app:'应用 A',case:'用例 B',tocTail:'2 / 打开详情'};
const app={value:'应用 A'}, testcase={value:'用例 B'};
document.getElementById=id=>id==='application-filter'?app:id==='case-filter'?testcase:list;
refresh();
assert.strictEqual(list.children[0].children[0].textContent,'2 / 打开详情');
testcase.value=''; refresh();
assert.strictEqual(list.children[0].children[0].textContent,'用例 B / 2 / 打开详情');
app.value=''; refresh();
assert.strictEqual(list.children[0].children[0].textContent,'应用 A / 用例 B / 2 / 打开详情');
app.value='应用 A'; second.dataset.tocTail=''; refresh();
assert.strictEqual(list.children[0].children[0].textContent,'用例 B');
const folded={tagName:'DETAILS',open:false,parentElement:null};
const hiddenProblem={parentElement:folded,scrollIntoView(){this.scrolled=true}};
main.contains=node=>node===hiddenProblem;
document.getElementById=id=>id==='hidden-problem'?hiddenProblem:null;
window.location.hash='#hidden-problem';
window.listeners.hashchange();
assert.strictEqual(folded.open,true);
assert.strictEqual(hiddenProblem.scrolled,true);
'''
    subprocess.run([node,'-e',harness+TOC_SCRIPT.replace('<script>','').replace('</script>','')+assertions],check=True,capture_output=True,text=True)
