"""Shared directory intake is narrow; all data here is synthetic."""
from pathlib import Path
import json
from types import SimpleNamespace
import threading

import pytest

from test_workbench_inputs import environment,admit,TRACE
from perfsage.workbench import input_scan,inputs
from perfsage.workbench.contracts import LIMITS,WorkbenchError
from perfsage.workbench.input_inventory import shared_directory_kind,input_kind,auxiliary_directory


@pytest.mark.parametrize('path,kind',[
    ('a/hitrace/one.sys','trace'),('prefix/HiTrace/one.SYS','trace'),
    ('hitrace/nested/one.sys',None),('foo_hitrace/one.sys',None),
    ('hitrace/one.ftrace','trace'),('hitrace/one.TXT.FTRACE',None),
    ('hitrace/one.sys.gz',None),('one.sys',None),
    ('case/casesteptime/raw_stepinfo.txt','operations'),('case/CaseStepTime/case_stepinfo.TXT','operations'),
    ('case/casesteptime/nested/x_stepinfo.txt','operations'),('case/foo_casesteptime/x_stepinfo.txt','operations'),
    ('central/anywhere/music_stepinfo.txt','operations'),('_stepinfo.txt',None),
    ('case/casesteptime/a.json',None),('case/casesteptime/notes.txt',None),
    ('case/casesteptime/stepinfo.txt',None),('case/casesteptime/x_stepinfo.txt.gz',None),('case/stepinfo/raw.data',None),
    ('case/stepinfo_extra.json',None),('case/inode/nested/raw.data','io_map'),('case/inode-map.csv','io_map'),
    ('case/operations.xlsx',None),('case/notes.json',None)])
def test_shared_names(path,kind):
    assert shared_directory_kind(path)==kind


def discover(store,sources,events=None,**kwargs):
    return inputs._discover(store,dict(project_id='project',id='test'),dict(sources=sources),
        lambda:False,dict(LIMITS),progress=(lambda stage,**kw:events.append(kw)) if events is not None else None,
        workers=2,**kwargs)


def test_shared_filters_before_leaf_stat_and_keeps_directory_auxiliaries(environment,monkeypatch):
    store,root=environment
    accepted=['a/hitrace/one.sys','b/HiTrace/two.SYS','a/hitrace/one.ftrace','a/casesteptime/raw_stepinfo.TXT','a/inode/nested/map.bin',
              'a/foo_casesteptime/raw_stepinfo.txt','a/casesteptime/nested/x_stepinfo.txt']
    rejected=['one.sys','foo_hitrace/one.sys','hitrace/nested/one.sys','a/hitrace/one.txt.ftrace',
              'a/report.html','a/note.json','a/operations.xlsx','outputs/hitrace/hidden.sys',
              'a/stepinfo/derived.txt','a/casesteptime/not.json',
              'a/casesteptime/notes.txt','a/casesteptime/stepinfo.txt','a/casesteptime/x_stepinfo.txt.gz']
    for name in accepted+rejected:
        path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'synthetic')
    original=input_scan.os.stat;rejected_paths={str(root/name) for name in rejected}
    def guarded(path,*args,**kwargs):
        if str(path) in rejected_paths:raise AssertionError('irrelevant leaf stat: '+str(path))
        return original(path,*args,**kwargs)
    monkeypatch.setattr(input_scan.os,'stat',guarded)
    events=[];manifest=discover(store,[dict(root_id='root',relative_path='.')],events)
    assert {str(Path(row['path']).relative_to(root)).replace('\\','/') for row in manifest['candidates']}==set(accepted)
    progress=events[-1]['execution_progress']
    assert (progress['found_operations'],progress['found_inode'],progress['found_sys'])==(3,1,2)
    assert not {'scanned_files','scanned_directories'}.intersection(progress)


def test_counts_grow_within_a_large_directory_without_statting_irrelevant_files(tmp_path,monkeypatch):
    folder=tmp_path/'hitrace';folder.mkdir()
    for index in range(260):(folder/('%03d.sys'%index)).write_bytes(b'x')
    found=[];events=[];reported=threading.Event()
    original=input_scan.os.scandir
    class PausedDirectory:
        def __enter__(self):self.entries=original(folder);return self
        def __exit__(self,*args):self.entries.close()
        def __iter__(self):
            for index,entry in enumerate(self.entries):
                if index==129:assert reported.wait(5),'coordinator did not report partial discovery'
                yield entry
    monkeypatch.setattr(input_scan.os,'scandir',lambda _:PausedDirectory())
    def observed(rows):found.extend(path for path,_ in rows)
    def progress(*_):
        events.append(len(found))
        if found:reported.set()
    rows=input_scan.scan_input(folder,1,lambda:False,progress,filter_trace_entries=True,
        shared_trace_directory=True,on_files=observed)
    assert len(rows)==len(found)==260
    assert all(a<=b for a,b in zip(events,events[1:]))
    # The callback is drained on the coordinator, including completed batches.
    assert events[-1]==260
    assert any(0<count<260 for count in events)


def test_repeated_selection_counts_unique_files_per_side_without_losing_context(environment):
    store,root=environment;path=root/'hitrace'/'one.sys';path.parent.mkdir();path.write_bytes(b'x')
    sources=[dict(root_id='root',relative_path='.',context_key='one'),
             dict(root_id='root',relative_path='hitrace',context_key='two'),
             dict(root_id='root',relative_path='.',side='baseline')]
    events=[];manifest=discover(store,sources,events)
    assert len(manifest['candidates'])==3
    assert [row.get('context_key') for row in manifest['candidates']]==['one','two',None]
    assert [row['side'] for row in manifest['candidates']]==['target','target','baseline']
    assert events[-1]['execution_progress']['found_sys']==2
    assert all(event['execution_progress']['found_sys']<=2 for event in events)


def test_explicit_shared_file_and_local_directory_keep_original_supported_extensions(environment):
    store,root=environment;path=root/'one.ftrace';path.write_bytes(TRACE)
    assert discover(store,[dict(root_id='root',relative_path='one.ftrace')])['candidates'][0]['path']==str(path)
    assert input_scan.scan_input(root,1,lambda:False,lambda *args:None,filter_trace_entries=True)[0][0]==path


def test_shared_filter_never_descends_into_reparse_directory(tmp_path,monkeypatch):
    alias=tmp_path/'alias';alias.mkdir();(alias/'hitrace').mkdir();(alias/'hitrace'/'hidden.sys').write_bytes(b'x')
    original=Path.lstat
    def reparse(path,*args,**kwargs):
        info=original(path,*args,**kwargs)
        if path==alias:return SimpleNamespace(st_mode=info.st_mode,st_file_attributes=0x400)
        return info
    monkeypatch.setattr(Path,'lstat',reparse)
    rows=input_scan.scan_input(tmp_path,2,lambda:False,lambda *args:None,shared_trace_directory=True)
    assert [path for path,_ in rows]==[alias]


def test_shared_selection_retains_cancellation_and_quota_guards(environment):
    store,root=environment;folder=root/'hitrace';folder.mkdir()
    for index in range(3):(folder/('%d.sys'%index)).write_bytes(b'x')
    dataset=admit(store,[dict(root_id='root',relative_path='.')],dict(max_files=2))
    with pytest.raises(WorkbenchError,match='file_limit_exceeded'):inputs.prepare_dataset(store,dataset)
    with pytest.raises(WorkbenchError,match='cancelled'):inputs.prepare_dataset(store,dataset,lambda:True)


def test_shared_scan_rejects_directory_becoming_a_reparse_point(tmp_path,monkeypatch):
    original=Path.lstat
    visited=False
    def changed(path):
        nonlocal visited
        info=original(path)
        if path==tmp_path:
            if visited:
                return SimpleNamespace(st_dev=info.st_dev,st_ino=info.st_ino,
                                       st_mode=info.st_mode,st_file_attributes=0x400)
            visited=True
        return info
    monkeypatch.setattr(Path,'lstat',changed)
    with pytest.raises(WorkbenchError,match='input_changed'):
        input_scan.scan_input(tmp_path,1,lambda:False,lambda *args:None,shared_trace_directory=True)


def test_real_preparation_counts_and_scoped_inventory_survive_frozen_retry(environment,monkeypatch,caplog):
    from test_prepared_metadata import install_tools
    store,root=environment;tools=install_tools(store,root.parent/'tools')
    script=tools/'scope_catalog.py'
    script.write_text(script.read_text().replace('rows=[]',
        "with Path(__file__).with_suffix('.requests.jsonl').open('a') as handle:handle.write(json.dumps(r)+'\\n')\nrows=[]"))
    expected=[]
    for side in ('target','baseline'):
        case=root/side/'music_1'
        operation=case/'casesteptime/case_stepinfo.TXT';expected.append(str(operation))
        raw=json.dumps([dict(test_case_name='music',execution_id='1',operation_name='scroll',
                            start_us=1000000,end_us=1020000)]).encode()
        for name,data in [('hitrace/one.sys',TRACE),('casesteptime/case_stepinfo.TXT',raw),('inode/map.data',b'{}'),
                          ('stepinfo/derived.txt',b'not an original operation list')]:
            path=case/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
    dataset=admit(store,[dict(root_id='root',relative_path=side,side=side) for side in ('target','baseline')])
    events=[];manifest=inputs.prepare_dataset(store,dataset,workers=2,progress=lambda stage,**kw:events.append(kw))
    assert len(manifest['entries'])==6
    discovery=[row['execution_progress'] for row in events if row.get('execution_progress',{}).get('stage')=='input_discovery']
    assert tuple(discovery[-1][key] for key in ('found_operations','found_inode','found_sys'))==(2,2,2)
    requests=[json.loads(line) for line in (tools/'scope_catalog.requests.jsonl').read_text().splitlines()]
    assert sorted(path for row in requests for path in row['operation_files'])==sorted(expected)
    scopes=manifest['prepared_metadata']['scopes']
    assert len(scopes)==2 and {row['side'] for row in scopes}=={'target','baseline'}
    assert {row['operation_name'] for row in scopes}=={'scroll'}
    for entry in manifest['entries']:
        if entry['kind']!='trace':continue
        context=entry['prepared_context']
        assert Path(context['data_directory'])==Path(entry['path']).parent.parent
        assert context['operation_files']==[str(Path(context['data_directory'])/'casesteptime/case_stepinfo.TXT')]
        assert all('/'+entry['side']+'/' in path.replace('\\','/') for path in context['operation_files']+context['io_map_files'])
    monkeypatch.setattr(input_scan.os,'scandir',lambda *args:pytest.fail('frozen retry must not rescan'))
    retry=[];assert inputs.prepare_dataset(store,dataset,progress=lambda stage,**kw:retry.append(kw))==manifest
    assert not any(row.get('execution_progress',{}).get('stage')=='input_discovery' for row in retry)
    assert any('stage=auxiliary_preparation' in record.message and 'cache=hit' in record.message for record in caplog.records)


@pytest.mark.parametrize('name',['stepinfo/actions.json','StepInfo.data','STEPINFO_extra.txt'])
def test_legacy_stepinfo_classification_remains_explicit_local_compatible(name):
    assert input_kind(name)=='operations'
    assert shared_directory_kind(name) is None


def test_raw_inventory_attaches_to_case_parent_without_crossing_case_or_side(tmp_path):
    from perfsage.workbench.input_inventory import attach_inventory
    entries=[]
    for side,case in [('target','music_1'),('target','music_2'),('baseline','music_1')]:
        root=tmp_path/side/case
        operation=root/'CaseStepTime'/'case_stepinfo.TXT'
        assert auxiliary_directory(operation)==root
        entries.extend([dict(path=str(operation),side=side,kind='operations'),
                        dict(path=str(root/'hitrace/one.sys'),side=side,kind='trace',selection_root=str(tmp_path))])
    attach_inventory(entries)
    for entry in entries:
        if entry['kind']=='trace':
            case=Path(entry['path']).parent.parent
            assert entry['prepared_context']['data_directory']==str(case)
            assert entry['prepared_context']['operation_files']==[str(case/'CaseStepTime/case_stepinfo.TXT')]
