"""Central operation TXT binding; adapters still own execution identities."""
import json
from pathlib import Path
import pytest

from test_workbench_inputs import environment,admit,TRACE
from test_prepared_metadata import install_tools
from perfsage.workbench import inputs
from perfsage.workbench.input_inventory import attach_inventory,operation_case_name


def test_filename_removes_only_terminal_suffix_and_preserves_case():
    assert operation_case_name('a/b/cold_start_StepInfo.TXT')=='cold_start'
    assert operation_case_name('a/b/Music_stepinfo.txt')=='Music'
    assert operation_case_name('a/b/music_stepinfo.txt.gz') is None
    assert operation_case_name('_stepinfo.txt') is None


def test_filename_binding_is_exact_and_isolated_by_selection_side_and_root(tmp_path):
    entries=[]
    for project,side,root_id in [('p','target','root'),('q','target','root'),
                                 ('p','baseline','root'),('p','target','alias')]:
        root=tmp_path/project
        context=dict(side=side,root_id=root_id,selection_root=str(root))
        entries.append(dict(context,kind='operations',path=str(root/'arbitrary/nested/cold_start_stepinfo.txt')))
        for case in ('cold_start_1','cold_start_2','cold_1','Cold_start_1'):
            entries.append(dict(context,kind='trace',path=str(root/case/'hitrace/one.sys')))
    attach_inventory(entries)
    for row in entries:
        if row['kind']!='trace':continue
        root=Path(row['selection_root']);capture=Path(row['path']).parent.parent
        expected=[str(root/'arbitrary/nested/cold_start_stepinfo.txt')] if capture.name.startswith('cold_start_') else []
        assert row['prepared_context']['operation_files']==expected
        assert row['prepared_context']['data_directory']==str(capture)


def test_central_casesteptime_does_not_supply_other_cases(tmp_path):
    context=dict(side='target',root_id='root',selection_root=str(tmp_path))
    entries=[dict(context,kind='operations',path=str(tmp_path/'casesteptime/music_stepinfo.txt')),
             dict(context,kind='trace',path=str(tmp_path/'other_1/hitrace/one.sys'))]
    attach_inventory(entries)
    assert entries[-1]['prepared_context']['operation_files']==[]


@pytest.mark.parametrize('change',[
    dict(side='baseline'),dict(root_id='other'),dict(selection_root='different'),dict(context_key='other')])
def test_missing_catalog_cannot_borrow_another_selection(tmp_path,change):
    context=dict(side='target',root_id='root',selection_root=str(tmp_path),context_key='one')
    entries=[dict(context,kind='operations',path=str(tmp_path/'casesteptime/music_stepinfo.txt')),
             dict(context,kind='trace',path=str(tmp_path/'music_1/hitrace/one.sys'))]
    entries[-1].update(change)
    attach_inventory(entries)
    assert entries[-1]['prepared_context']['operation_files']==[]


def test_matching_central_file_precedes_legacy_directory_and_keeps_inode(tmp_path):
    context=dict(side='target',root_id='root',selection_root=str(tmp_path))
    capture=tmp_path/'music_1'
    central=str(tmp_path/'central/music_stepinfo.txt')
    inode=str(capture/'inode/map.json')
    entries=[dict(context,kind='operations',path=str(capture/'casesteptime/case_stepinfo.txt')),
             dict(context,kind='operations',path=central),
             dict(context,kind='operations',path=central),
             dict(context,kind='io_map',path=inode),
             dict(context,kind='trace',path=str(capture/'hitrace/one.sys'))]
    attach_inventory(entries)
    prepared=entries[-1]['prepared_context']
    assert prepared['operation_files']==[central]
    assert prepared['io_map_files']==[inode] and prepared['io_map_file']==inode


def test_central_txt_reaches_adapter_and_keeps_exact_execution_scopes(environment,monkeypatch):
    store,root=environment;tools=install_tools(store,root.parent/'tools')
    script=tools/'scope_catalog.py'
    script.write_text(script.read_text().replace('rows=[]',
        "with Path(__file__).with_suffix('.requests.jsonl').open('a') as handle:handle.write(json.dumps(r)+'\\n')\nrows=[]"))
    for side in ('target','baseline'):
        project=root/side
        for case in ('cold_start_1','cold_start_2','other_1'):
            trace=project/case/'hitrace/one.sys';trace.parent.mkdir(parents=True)
            trace.write_bytes(TRACE)
        operations=project/'arbitrary/nested/cold_start_stepinfo.txt'
        operations.parent.mkdir(parents=True)
        operations.write_text(json.dumps([dict(test_case_name='cold_start',execution_id=execution,
            operation_name='scroll',start_us=1000000,end_us=1020000,time_domain='trace')
            for execution in ('1','2','not_selected')]))
    dataset=admit(store,[dict(root_id='root',relative_path=side,side=side) for side in ('target','baseline')])
    manifest=inputs.prepare_dataset(store,dataset,workers=2)
    assert not manifest['errors']
    assert len(manifest['entries'])==8
    requests=[json.loads(line) for line in (tools/'scope_catalog.requests.jsonl').read_text().splitlines()]
    assert len(requests)==4
    for request in requests:
        side=request['side'];directory=Path(request['data_directory'])
        assert directory.name in ('cold_start_1','cold_start_2')
        assert request['operation_files']==[str(root/side/'arbitrary/nested/cold_start_stepinfo.txt')]
    scopes=manifest['prepared_metadata']['scopes']
    assert {(row['side'],row['test_case_name'],row['test_case_execution_id']) for row in scopes}=={
        (side,'cold_start',execution) for side in ('target','baseline') for execution in ('1','2')}
    assert len(scopes)==4
    for row in manifest['entries']:
        if row['kind']=='trace' and Path(row['path']).parent.parent.name=='other_1':
            assert row['prepared_context']['operation_files']==[]
    monkeypatch.setattr('perfsage.workbench.input_scan.os.scandir',lambda *_: (_ for _ in ()).throw(AssertionError('rescan')))
    assert inputs.prepare_dataset(store,dataset)==manifest
