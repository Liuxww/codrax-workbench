from html.parser import HTMLParser
import json

from perfsage.scoped_preview import organized_issues, compact_table, problem_focus, manual_review, generate_scope_previews, system_tables, resource_order, resource_table


class ProblemVisibility(HTMLParser):
    def __init__(self):
        super().__init__()
        self.details=[]
        self.visible=[]
        self.folded=[]
        self.visible_text=[]
        self.folded_text=[]

    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='details': self.details.append('open' in attrs)
        if 'data-problem-title' in attrs:
            bucket=self.folded if False in self.details else self.visible
            bucket.append(attrs['data-problem-title'])

    def handle_endtag(self,tag):
        if tag=='details': self.details.pop()

    def handle_data(self,data):
        bucket=self.folded_text if False in self.details else self.visible_text
        bucket.append(data)


def findings():
    return [dict(problem_id='issue-'+str(n),title='Work-'+str(n),result_type='root_cause',
                 scope={'app_name':'app','test_scene_name':'case','operation_ordinal':1},
                 impact={'affected_frames':n,'affected_frame_keys':['f'+str(n)]}) for n in range(1,9)]


def test_display_top_five_keeps_all_other_findings_reachable():
    html=organized_issues(findings(),'difference')
    parsed=ProblemVisibility()
    parsed.feed(html)
    assert parsed.visible==['Work-'+str(n) for n in range(8,3,-1)]
    assert parsed.folded==['Work-3','Work-2','Work-1']
    assert '其他发现（3）' in html
    assert len(set(parsed.visible+parsed.folded))==8


def test_resource_rows_and_deferred_are_compact_not_missing_or_unknown(caplog):
    html=compact_table(['resource'],[[str(n)] for n in range(8)])
    assert html.index('<td>4</td>') < html.index('<details') < html.index('<td>5</td>')
    assert '其他数据（3）' in html
    deferred=dict(findings()[0],analysis_deferred=True,stop_reason='minor_tail_branch',evidence=[])
    focus=problem_focus([deferred])
    assert '暂未深入' in focus and '未发现明确异常' not in focus and '具体原因未明' not in focus
    assert 'focus_selection' not in caplog.text
    review=manual_review([deferred])
    assert '暂缓深入' in review and '人工复核线索' not in review
    assert 'Work-1' not in organized_issues([deferred],'difference')


def test_application_case_operation_share_compact_layout(tmp_path):
    operation=dict(test_case_name='case',test_case_execution_id='1',operation_id='op',
                   operation_index=1,operation_name='open',operation_start_time_us=0,operation_duration_s=1)
    frame=dict(operation,application_name='app',trace_id='t',frame_id='1',function_name='doFrame',
               frame_start_time_us=100,frame_duration_ms=120)
    raw={'target':{'operations':[operation],'frames':[frame],'jank':[dict(frame)],'events':[]}}
    observation=dict(side='target',app='app',case='case',operation='1',frame_key='t::1',
                     available=['running'],values=[dict(kind='running',name='resource-'+str(n),value=n,weight=1) for n in range(8)])
    generate_scope_previews(tmp_path,raw_tables=raw,analysis_results=[dict(scope={'app_name':'app','test_scene_name':'case'},
        problems=findings(),system_observations=[observation])])
    pages=json.loads((tmp_path/'scope_fragments.json').read_text(encoding='utf-8'))['pages']
    for page in pages.values():
        parsed=ProblemVisibility()
        parsed.feed(page)
        assert len(parsed.visible)==5 and len(parsed.folded)==3
        assert '<section class="scope-resource-group">' in page
        assert '系统指标与资源差异' in parsed.visible_text
        assert '运行供给' in parsed.visible_text
        assert 'data-page-size="5"' in page
        tables=TablePages(); tables.feed(page)
        resources=next(rows for rows in tables.tables if rows and rows[0]['text'][0].startswith('resource-'))
        assert [r['text'][0] for r in resources]==['resource-'+str(n) for n in range(7,-1,-1)]
        assert sum(not r['hidden'] for r in resources)==5
    for name in pages:
        standalone=(tmp_path/(name+'.html')).read_text(encoding='utf-8')
        assert 'globalThis.PerfSageResourceTables =' in standalone
        assert 'PerfSageResourceTables.mount(document);' in standalone


class TablePages(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables=[]
        self.in_body=False
        self.row=None

    def handle_starttag(self,tag,attrs):
        if tag=='table': self.tables.append([])
        if tag=='tbody': self.in_body=True
        if tag=='tr' and self.in_body:
            self.row={'hidden':'hidden' in dict(attrs),'text':[]}

    def handle_data(self,data):
        if self.row is not None: self.row['text'].append(data)

    def handle_endtag(self,tag):
        if tag=='tr' and self.row is not None:
            self.tables[-1].append(self.row)
            self.row=None
        if tag=='tbody': self.in_body=False


def test_system_resources_visible_with_five_row_pages():
    observations=[]
    for side,value in [('target',12),('baseline',8)]:
        observations.append(dict(side=side,frame_key=side,is_jank=True,
            available=['supply','running','load','priority','io','caller'],values=[
                dict(kind=kind,name=kind+'-'+str(n),value=value/100 if kind=='supply' else value,weight=1)
                for kind in ('supply','running','load','priority','io','caller') for n in range(8)]))
    html=system_tables(observations)
    parsed=ProblemVisibility()
    parsed.feed(html)
    for label in ('系统指标与资源差异','运行供给','主线程负载','高负载线程 · 丢帧窗口对比','调度优先级','IO 文件','Caller'):
        assert label in parsed.visible_text
    pages=TablePages(); pages.feed(html)
    for kind,rows in zip(('supply','running','load','priority','io','caller'),pages.tables):
        assert len(rows)==8
        assert [r['text'][0] for r in rows if not r['hidden']]==[kind+'-'+str(n) for n in range(5)]
        assert [r['text'][0] for r in rows if r['hidden']]==[kind+'-'+str(n) for n in range(5,8)]
    assert '12.00' in parsed.visible_text and '8.00' in parsed.visible_text
    assert html.count('第 1 / 2 页 · 共 8 条')==6
    assert html.count('data-resource-page="previous" disabled')==6
    assert '<details' not in html


def test_resource_sort_signed_delta_then_target_with_missing_last():
    rows=[dict(name='negative',delta=-50,target=1),dict(name='zero',delta=0,target=3),
          dict(name='tie-low',delta=2,target=10),dict(name='tie-high',delta=2,target=20),
          dict(name='largest',delta=9,target=9),dict(name='no-delta-low',delta=None,target=7),
          dict(name='no-delta-high',delta=None,target=99),dict(name='no-target',delta=None,target=None)]
    for kind in ('supply','running','load','io','caller'):
        assert [r['name'] for r in resource_order(rows,kind)]==[
            'largest','tie-high','tie-low','zero','negative','no-delta-high','no-delta-low','no-target']
    # Priority distributions must not be silently averaged to invent a delta.
    priorities=[dict(name='low',ranges={'target':[5,20]}),dict(name='high',ranges={'target':[10,90]}),
                dict(name='missing',ranges={'target':None})]
    assert [r['name'] for r in resource_order(priorities,'priority')]==['high','low','missing']


def test_load_table_orders_by_load_delta_not_frame_count():
    observations=[dict(side=side,frame_key=side,is_jank=True,available=['load'],values=[
        dict(kind='load',name=name,value=value,weight=1) for name,value in values]) for side,values in (
            ('target',[('negative',1),('tie-low',12),('tie-high',20),('target-only',500)]),
            ('baseline',[('negative',30),('tie-low',10),('tie-high',18)]))]
    html=system_tables(observations)
    parsed=TablePages(); parsed.feed(html)
    assert [r['text'][0] for r in parsed.tables[0]]==['tie-high','tie-low','negative','target-only']
    assert '第 1 / 1 页 · 共 4 条' in html
    assert 'data-resource-page="next" disabled' in html
    assert '第 1 / 1 页 · 共 0 条' in resource_table(['对象'],[],'空数据')
