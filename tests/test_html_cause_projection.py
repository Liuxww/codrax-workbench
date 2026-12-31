"""Export only HTML consumers; retain saved native evidence unchanged."""
from copy import deepcopy
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

from perfsage.reporting import ReportRenderer, _compact_frame_item
from perfsage.report_frame_info import frame_information


def test_saved_io_associations_are_not_republished_as_wait_files():
    old = dict(thread_id=8, waits=2, overlapping_files=['/concurrent'], scope_files=['dev 1 ino 2'])
    obj = dict(file='/wait', count=2, impact_duration_ns=1000000)
    card = dict(frame_information=dict(
        frame_attribution=dict(io_details=[old], wait_rows=dict(sleep=[
            dict(io_details=[old], io_objects=[obj])])),
        frame_attribution_difference=dict(io_changes=[dict(target=old, baseline=old)],
            wait_rows=dict(d=[dict(target_io_details=[old], baseline_io_details=[old],
                                   target_io_objects=[obj])]))))
    before = deepcopy(card)
    result = frame_information(card)
    assert card == before
    assert 'overlapping_files' not in json.dumps(result) and 'scope_files' not in json.dumps(result)
    assert result['frame_attribution']['io_details'] == [dict(thread_id=8, waits=2)]
    assert result['frame_attribution']['wait_rows']['sleep'][0] == dict(io_objects=[obj])
    assert result['frame_attribution_difference']['wait_rows']['d'][0] == dict(target_io_objects=[obj])


def test_matched_frame_preserves_callback_boundary_and_blocker_for_lazy_render():
    cause=dict(root_cause_id='blocker_cpu_higher_capacity_occupied',
               measurement_basis='estimated_migration_saved_running',impact_duration_ns=36,
               investigation_parent=dict(family='wakeup_dependency',worker_tid=9,worker_name='worker',
                                         waiting_thread_id=1,contribution_ns=80,intervals=[{}]))
    frame=dict(vsync_id=42,frame_analysis=dict(start_ns=10,end_ns=100),analysis_results=[cause])
    link=dict(role='main',frame_identity=42,thread_id=1,start_ns=75,end_ns=90)
    item=dict(target=frame,baseline=dict(frame,vsync_id=41),baseline_match=dict(matched=True),
              trace_evidence={side:dict(frame_links=[link]) for side in ('target','baseline')})
    projected=_compact_frame_item(item)
    assert projected['target']['frame_timing']==dict(start_ns=10,end_ns=100,callback_start_ns=75,callback_end_ns=90)
    assert 'frame_timing' not in projected['baseline']
    assert 'frame_analysis' not in projected['target']
    row,=projected['target']['analysis_results']
    assert row['impact_duration_ns']==36 and row['investigation_parent']['worker_name']=='worker'
    assert 'intervals' not in row['investigation_parent']


def test_frame_information_projects_only_nearby_events_and_measured_cpu_ranges():
    scope = dict(start_ns=100, end_ns=200)
    context = dict(events=[
        dict(kind='touch', name='ACTION_DOWN', start_ns=50, end_ns=60),
        dict(kind='touch', name='ACTION_DOWN', start_ns=80, end_ns=90),
        dict(kind='first_draw', name='FIRST_DRAW_FRAME', start_ns=95, end_ns=99),
        dict(kind='frame', name='doFrame 41', start_ns=90, end_ns=99),
        dict(kind='lifecycle', name='ActivityResume', start_ns=104, end_ns=110),
        dict(kind='prediction', name='PredictionError', start_ns=203, end_ns=204),
    ])
    supply = dict(schema='cpu-frequency-supply/1', total_running_ns=20, covered_running_ns=15,
                  intervals=[dict(domain_id=4, frequency=1900000, frequency_cap=2050000),
                             dict(domain_id=4, frequency=1000000, frequency_cap=2050000)],
                  active_limit_intervals=[dict(domain_id=0, frequency_cap=1400000, limit_origin='ipa',
                                               limit_origin_source_line=42),
                                          dict(domain_id=4, frequency_cap=2050000, limit_origin='thermal')],
                  limit_context=dict(temperatures=[dict(name='shell_frame_temp', raw_value=38693,
                                                       timestamp_ns=180, source_line=43)]))
    analysis = dict(scope, participants=[dict(thread_id=10, thread_role='main', frequency_supply=supply)])
    item = dict(target=dict(summary_context=context, frame_analysis=analysis))
    projected = _compact_frame_item(item)['target']
    assert 'summary_context' not in projected and 'frame_analysis' not in projected
    info = projected['frame_information']
    assert info['nearby_events'] == [
        dict(kind='touch', label='ACTION_DOWN', side='before', offset_ns=10),
        dict(kind='prediction', label='PredictionError', side='after', offset_ns=3),
    ]
    frequency, = info['cpu_frequency']
    assert (frequency['running_ns'], frequency['covered_running_ns']) == (20, 15)
    cap_only, observed = frequency['domains']
    assert cap_only == dict(domain=0, caps_khz=[1400000], ipa_caps_khz=[1400000], more_caps=0)
    assert (observed['min_khz'], observed['max_khz'], observed['caps_khz']) == (1000000, 1900000, [2050000])
    assert observed['thermal_caps_khz'] == [2050000]
    assert frequency['limit_context'] == supply['limit_context']
    # Single-thread Harmony findings keep the same native frequency measurement.
    finding = dict(scope, thread_id=10, native_frame_work_facts=dict(resource_context=dict(frequency_supply=supply)))
    assert frame_information(dict(summary_context=context), finding=finding) == info


def test_frame_information_omits_neighboring_callbacks_when_other_points_are_missing():
    frame = dict(vsync_id=42, frame_information=dict(cpu_frequency=[{'thread_id': 10}],
                 nearby_events=[dict(kind='frame', label='Choreographer#doFrame 41', side='before', offset_ns=10)]),
                 summary_context=dict(thread_id=10, events=[
                     dict(kind='frame', name='Choreographer#doFrame 40', start_ns=40, end_ns=50),
                     dict(kind='frame', name='Choreographer#doFrame 41', start_ns=61, end_ns=90),
                     dict(kind='frame', name='Choreographer#doFrame 42', start_ns=100, end_ns=200),
                     dict(kind='first_draw', name='FIRST_DRAW_FRAME', start_ns=201, end_ns=202),
                     dict(kind='frame', name='Choreographer#doFrame 43', start_ns=215, end_ns=230),
                 ]))
    window = dict(frame_links=[dict(thread_id=10, frame_identity=42, start_ns=100, end_ns=200)])
    info = frame_information(frame, window=window)
    assert 'nearby_events' not in info
    assert info['cpu_frequency'] == frame['frame_information']['cpu_frequency']


def io(**extra):
    return dict(file='/data/a',file_path='/data/a',path='/data/a',dev='8:1',
        ino=123,ino_text='123',count=2,impact_duration_ns=2000000,impact_ns=2000000,
        thread_name='worker',file_identity_kind='resolved_path',**extra)


def cause():
    return dict(root_cause='IO阻塞',root_cause_id='io',rank=1,evidence='saved conclusion',
        evidence_details='complete details',blocking_chain=[{'large':'raw graph'}],
        native_investigation_evidence={'events':[1,2]},presentation_refs=[1,2],
        io_detail=dict(io(events=[1,2]),other_files=[io(raw='duplicate'),io(file_identity_kind_extra='raw')]),
        io_objects=[io(raw='duplicate')],io_files=[io(raw='not a UI input')],
        state_hypothesis=dict(evidence={'io_files':[io(events=[3])],'note':'retained'},
            io_detail=io(raw='duplicate')),
        sleep_detail={'root_cause':{'io_objects':[io(raw='duplicate')]}},
        merged_explanations=[dict(root_cause='other source',evidence='merged details',
            root_cause_scope='blocking_dependency',thread_id=2,impact_duration_ms=2,
            io_objects=[io(raw='duplicate')])],
        investigation_detail={'worker_tid':2,'id':'ipc','worker_analysis':[dict(
            states_ns={'running':2000000},running_conclusion={'status':'supported',
                'function':'work','impact_duration_ns':2000000})]},
        code_guidance={'implementation_locations':[{'url':'https://github.com/test/project',
            'path':'src/a.cpp','line':1,'symbol':'work','commit':'abc'}]},
        lock_events=[{'lock_name':'lock','owner_tid':2,'start_ns':0,'end_ns':1}],
        priority_competitors=[{'thread_id':3,'thread_name':'cpu','running_ns':1}])


def card():
    return dict(frame_key='frame',key_evidence=[dict(rank=1,root_cause_id='io',
        io_file=[dict(path='/legacy/file',count=1,impact_duration_ms=2)])],
        target=dict(function_name='doFrame',frame_analysis={'raw':True},
        problem_causes=[dict(label='IO阻塞',key='io',mechanism='io',impact_ns=2000000,
            evidence='raw duplication',spans=[[0,1]])],analysis_results=[cause()]),
        baseline=dict(function_name='baseline',frame_analysis={'raw':True},analysis_results=[cause()]),
        difference_results=[cause()])


def test_exclusive_work_keeps_source_identity_without_exporting_markers():
    marker = dict(name='decode', source_function_ref=dict(source_lines=[81, 95]))
    row = dict(root_cause_id='image_decode', root_cause='图片解码', measurement_basis='exclusive_running',
               trace_markers=[marker, marker, dict(name='decode')])
    original = deepcopy(row)
    projected = _compact_frame_item(dict(target=dict(analysis_results=[row])))
    saved, = projected['target']['analysis_results']
    assert saved['work_source_lines'] == [81]
    assert 'trace_markers' not in saved and row == original


def test_cause_projection_prunes_only_export_and_scopes_io_deduplication():
    source=card();before=deepcopy(source)
    projected=_compact_frame_item(source)
    assert source==before
    assert projected['key_evidence']==before['key_evidence']
    assert projected['target']['problem_causes']==[
        dict(label='IO阻塞',key='io',mechanism='io',impact_ns=2000000)]
    for row in (projected['target']['analysis_results'][0],
                projected['baseline']['analysis_results'][0],projected['difference_results'][0]):
        assert row['root_cause']=='IO阻塞' and row['evidence']=='saved conclusion'
        assert row['evidence_details']=='complete details'
        assert not {'blocking_chain','native_investigation_evidence','presentation_refs'} & row.keys()
        assert 'io_files' not in row['state_hypothesis']['evidence']
        assert row['state_hypothesis']['evidence']['note']=='retained'
        assert row['io_detail']==io()
        assert 'io_objects' not in row and 'io_files' in row
        assert row['io_files']==[io()]
        assert row['merged_explanations'][0]['evidence']=='merged details'
        assert not row['merged_explanations'][0].get('io_objects')
        for key in ('investigation_detail','code_guidance','lock_events','priority_competitors'):
            assert row[key]==before['target']['analysis_results'][0][key]
    assert _compact_frame_item(projected)==projected


def test_dedup_preserves_distinct_counts_impacts_threads_and_conclusion_membership():
    rows=[io(),dict(io(),count=3),dict(io(),impact_duration_ns=3000000),
          dict(io(),thread_name='other worker'),dict(io(),file='/data/b')]
    source={'target':{'analysis_results':[dict(root_cause='a',io_objects=rows+rows),
                                        dict(root_cause='b',io_objects=rows)]}}
    projected=_compact_frame_item(source)
    assert [row['io_objects'] for row in projected['target']['analysis_results']]==[rows,rows]


def test_aliases_inode_text_and_zero_measurements_survive():
    inode=dict(dev='8:1',ino=18446744073709551615,ino_text='18446744073709551615',
        count=0,impact_duration_ns=0,file_identity_kind='dev_ino')
    values=[dict(file='/a',count=0),dict(path='/a',count=0),inode,
            dict(file=' ',path='/a',count=0),dict(file='/a',path='/different',count=0)]
    projected=_compact_frame_item({'target':{'analysis_results':[dict(root_cause='io',io_objects=values)]}})
    assert projected['target']['analysis_results'][0]['io_objects']==[values[0],inode,*values[3:]]


def test_actual_frontend_markup_changes_only_repeated_io_rows():
    node=shutil.which('node')
    if node is None:pytest.skip('Node is required for the shipped frontend behavior check')
    before=card()['target']['analysis_results']
    after=_compact_frame_item({'target':{'analysis_results':before}})['target']['analysis_results']
    script=r'''
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const input=JSON.parse(fs.readFileSync(0,'utf8'));
const source=fs.readFileSync(input.source,'utf8');
const functions=source.slice(source.indexOf('  function runtimeIssue('),source.indexOf('  function loadPointTitle('))+
  source.slice(source.indexOf('  function groupLockEvents('),source.indexOf('  const issueFramesByKey'));
const context={esc:v=>String(v),causeTitle:v=>v,displayNumber:v=>Number(v).toFixed(2)};
vm.createContext(context);
vm.runInContext('const SHOW_FRAME_KEY_EVIDENCE=true;const SHOW_OPTIMIZATION_SOLUTIONS=false;'+functions,context);
const render=rows=>context.analysisResultList(rows,'single frame',[],false);
const before=render(input.before),after=render(input.after);
const dedup=html=>html.replace(/(<div class="root-cause-evidence-title">IO等待文件<\/div>.*?<tbody>)(.*?)(<\/tbody>)/gs,
 (_,start,body,end)=>start+[...new Set(body.match(/<tr>.*?<\/tr>/gs)||[])].join('')+end);
assert.equal(after,dedup(before));
assert(after.length<before.length,'repeated IO rows must actually disappear');
for(const text of ['saved conclusion','complete details','merged details','work','/data/a','lock','cpu'])assert(after.includes(text),text);
'''
    root=Path(__file__).resolve().parents[1]
    process=subprocess.run([node,'-e',script],input=json.dumps(dict(
        source=str(root/'static/report.js'),before=before,after=after),ensure_ascii=False),
        encoding='utf-8',capture_output=True)
    assert process.returncode==0,process.stdout+process.stderr


@pytest.mark.parametrize('lazy',[False,True])
def test_real_renderer_projects_both_versions_and_difference_rows(tmp_path,lazy):
    root=Path(__file__).resolve().parents[1]
    data=json.loads((root/'sample_report_data.json').read_text(encoding='utf-8'))
    data['frame']['items']=[card()]
    data['frame']['baseline_items']=[card()]
    before=deepcopy(data)
    html=''.join(ReportRenderer().chunks(data,lazy_evidence=lazy,scratch_dir=tmp_path))
    payload=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S)[1])
    for field in ('items','baseline_items'):
        item=payload['frame'][field][0]
        assert 'frame_analysis' not in item['target'] and 'frame_analysis' not in item['baseline']
        assert item['target']['analysis_results'][0]['io_detail']==io()
        assert 'blocking_chain' not in item['difference_results'][0]
        assert item['key_evidence']==before['frame'][field][0]['key_evidence']
    assert data==before
