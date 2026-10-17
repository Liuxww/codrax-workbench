from copy import deepcopy
from pathlib import Path
import pytest

from test_reverse_fence_chain import fixture


def population(platform='guest',short=False):
    raw=fixture(platform)
    # Build this population's own predecessor, omitting the helper's lead-in.
    for tid in ('32','33'):raw['functions'][tid]=[row for row in raw['functions'][tid] if row['end_ns']>5]
    if platform=='guest' and not short:
        # Keep each SF presentation before its own composition, so the next
        # presentation cannot already be consumed by the preceding CompThread.
        raw['functions']['20'][0]['end_ns']=150
        raw['functions']['32'][0]['start_ns']=180
    if short:
        bounds={10:[(10,20),(15,18)],11:[(15,25),(20,25)],20:[(30,35)],
                30:[(40,50),(45,48)],31:[(60,70)],32:[(80,90),(85,86)],33:[(88,100)]}
        for tid,rows in raw['functions'].items():
            for row,(a,b) in zip(rows,bounds[int(tid)]):row.update(start_ns=a,end_ns=b)
    for rows in raw['functions'].values():
        for row in rows:row['start_ns']*=1_000_000;row['end_ns']*=1_000_000
    second=deepcopy(raw['functions'])
    for tid,rows in second.items():
        for row in rows:
            row['id']+=100
            if row.get('parent_id') is not None:row['parent_id']+=100
            row['start_ns']+=100_000_000;row['end_ns']+=100_000_000
            row['name']=row['name'].replace('45','46').replace('99','100').replace('50','51').replace('[10,6]','[10,7]')
        raw['functions'][tid].extend(rows)
    raw['_analysis_platform']=platform
    return raw


@pytest.mark.parametrize('short',[False,True])
def test_actual_window_flow_and_single_report_entry(tmp_path,short):
    from test_native_parallel_1_sources_scopes import _execute
    from test_native_frame_report_parity import joint_trace
    from test_native_window_oracle_parity import _short_submission_trace,_source_for
    from perfsage.vnext.window_report import build_fence_window_payload
    from perfsage.vnext.native_preview_projection import project_previews
    path=(_short_submission_trace(tmp_path/'short.ftrace') if short else joint_trace(tmp_path/'long.ftrace'))
    start,end=(100010,100060) if short else (1000,1100)
    row=dict(row=2,source_id='window-source',start_ms=start,end_ms=end,
             application_name='com.example.app',platform='guest')
    analysis=_execute(tmp_path,[_source_for(path)],kind='fence-gap',rows=[row])['analysis']
    result=project_previews(analysis['window_calculations'][0])
    # The restored application-first pipeline selects one representative long
    # frame, or inventories the two short application frames as a multi-frame
    # observation. Optional composition stages do not add report frames.
    assert result['frame_count']==(2 if short else 1)
    assert result['frame_decision']['kind']==('short_frames' if short else 'long_frame')
    # No presentation anchors are present in these inputs. The original
    # application lookup is a successful finder, not missing evidence.
    assert result['frame_decision']['frame_search_source']=='fixed_lookback'
    assert result['frame_decision']['frame_search_status']=='found'
    assert {frame['thread_id'] for frame in result['frame_decision']['candidate_frames']}=={123 if short else 100}
    threads={item.get('thread_id') for item in analysis['scope_findings']}
    assert not {30,31,32}.intersection(threads)
    if short:
        assert result['renderthread_submission']['attribution']=='same_process'
        assert not result['findings']
    else:
        assert analysis['scope_findings']
        assert any(item.get('render_thread_ids')==[101] for item in analysis['scope_findings'])
    payload=build_fence_window_payload(dict(analysis,windows=[result],trace_count=1))
    assert len(payload['frame']['items'])==1
    chart=payload['frame']['items'][0]['trace_evidence']['target']
    assert '30' not in chart.get('thread_order',[]) and '32' not in chart.get('thread_order',[])
    from perfsage.reporting import ReportRenderer
    assert 'html' in ReportRenderer().render(payload).lower()
