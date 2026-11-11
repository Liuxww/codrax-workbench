"""Export only HTML consumers; retain saved native evidence unchanged."""
from copy import deepcopy
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

from perfsage.reporting import ReportRenderer, _compact_frame_item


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
const functions=source.slice(source.indexOf('  function groupLockEvents('),source.indexOf('  const issueFramesByKey'));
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
