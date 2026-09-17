from pathlib import Path
import json
from perfsage.case_batch_report import render_batch_report, publish_batch_report
from perfsage.case_batch_report import paired_chart, change_chart


def result():
    return dict(scope={'app_name':'App','test_scene_name':'case'},macro_scopes=[dict(
        scope={'test_scene_trial_id':'trial-1','operation_ordinal':0},
        target={'frame_count':4,'jank_count':2,'median_interval_ms':16.123456},
        baseline={'frame_count':4,'jank_count':1})],problems=[dict(title='<script>attack</script>',
        scope={},result_type='phenomenon',impact={'affected_frames':2,'expected_benefit_frames':None},
        action='check "work"',verification={'hit_frame_keys':['a','b'],'negative_frame_keys':['c'],
            'unknown_frame_keys':['d'],'trial_ids':['trial-1']})])


def test_report_escaped_and_no_false_benefit_or_banner():
    html=render_batch_report({'total_cases':2},[('case',result())])
    assert '&lt;script&gt;attack&lt;/script&gt;' in html
    assert '<script>attack</script>' not in html
    assert '16.12' in html and '16.123456' not in html
    assert '命中2，未命中1，无法判断1' in html
    assert '已纳入 1 / 2' in html
    assert '报告已保存，部分建议尚未完成' not in html
    assert 'http://' not in html and 'https://' not in html


def test_missing_baseline_not_zero():
    data=result()
    data['macro_scopes'][0]['baseline']={}
    html=render_batch_report({},[('case',data)])
    assert '基线 — 帧' in html


def test_saved_scan_usable_without_final_and_ignores_old_run(tmp_path):
    path=tmp_path/'scan.json'
    path.write_text(json.dumps(result()),encoding='utf-8')
    index={'total_cases':2,'cases':[{'case_id':'a','stages':{'scan':str(path)}},
                                 {'case_id':'old','previous_stages':{'analysis':str(path)}}]}
    output=publish_batch_report(index,tmp_path)
    assert '已纳入 1 / 2' in Path(output).read_text(encoding='utf-8')


def test_stage_file_outside_output_not_read(tmp_path):
    path=tmp_path/'secret.json'
    path.write_text(json.dumps(result()),encoding='utf-8')
    output=publish_batch_report({'cases':[{'case_id':'x','stages':{'scan':str(path)}}]},tmp_path/'out')
    assert 'attack' not in Path(output).read_text(encoding='utf-8')


def test_paired_bars_use_same_zero_based_scale():
    html=paired_chart([('app',20,10),('missing',5,None)])
    assert 'width:85.00%' in html
    assert 'width:42.50%' in html
    assert '基线数据不完整' in html
    assert html.count('class="bar baseline"')==1


def test_change_chart_sign_and_missing_baseline():
    scopes=[]
    for i,(target,base) in enumerate([(5,2),(1,4),(2,2),(4,None)]):
        scopes.append(dict(scope={'operation_ordinal':i,'test_scene_trial_id':'trial-1'},
            target={'frame_count':10,'jank_count':target},
            baseline={'frame_count':10,'jank_count':base} if base is not None else {}))
    html=change_chart(scopes)
    assert '劣化 +3 帧' in html and '优化 3 帧' in html and '无变化' in html
    assert 'left:8.00%;width:42.00%' in html
    assert 'left:50.00%;width:42.00%' in html
    assert '1项缺少完整对比数据' in html


def test_chart_precedes_complete_details():
    html=render_batch_report({'total_cases':1},[('case',result())])
    assert html.index('class="chart"') < html.index('应用对比详情')
    assert html.index('class="change-track"') < html.index('执行与操作详情')
