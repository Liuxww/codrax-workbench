"""User wording, grounded defaults, ambiguity and execution boundaries."""
from copy import deepcopy
import pytest
from perfsage.workbench.assistant import plan,validate_plan
from test_workbench_scheduler import store

JOB='job-'+'a'*32
CONTEXT=dict(jobs=[dict(id=JOB,status='failed',created=1)],selected_job_id=JOB,
    roots=[dict(id='root-a',label='share')],
    datasets=[dict(id='dataset-a',files=['target.ftrace']),dict(id='dataset-b',files=['base.ftrace'])],
    accounts=[dict(id='user-a',username='tester')])


@pytest.mark.parametrize('message,action',[
    ('停止这个任务','cancel'),('能帮我恢复当前任务吗','resume'),('再跑一次','rerun'),
    ('归档这个任务的结果','archive'),('加载这个任务的结果','load-results'),
    ('下载这个任务的报告','download'),('打开这个报告','reports'),
    ('删除任务 '+JOB,'delete_job'),('取消最近失败的任务','cancel'),
    ('cancel '+JOB,'cancel'),('resume '+JOB,'resume'),
    ('删除数据 dataset-a','delete_dataset'),('释放版本数据 dataset-a','release_version'),
    ('下载 target.ftrace 原始数据','dataset_files'),('禁用账号 tester','disable_account'),
    ('退出登录','logout'),('新建对话','new_conversation'),('归档当前对话','archive_conversation'),
    ('删除当前对话','delete_conversation'),('当前对话改名为启动排查','rename_conversation'),
    ('创建项目性能回归','create_project'),('下载时间窗模板','window_template'),
    ('查看服务状态','resources'),('显示可用分析配置','profiles'),('查看操作记录','audit'),
    ('查看账号管理','accounts'),('查看我的账号','account'),('查看历史分析任务','history'),
])
def test_explicit_commands_use_builtin_routing(message,action):
    result=plan({},message,context=CONTEXT)
    assert result['source']=='builtin' and result['plan']['action']==action
    assert result['execution']=='auto'


@pytest.mark.parametrize('message,kind',[
    ('share/case','trace'),(r'\\share\case','trace'),('1.2.3','trace'),
    ('版本号：1.2.3','trace'),('分析 share/case 启动','startup'),
    ('分析版本1.2.3应用启动','startup'),
    ('20261014001','trace'),('B12345','trace'),('版本号：1234','trace'),('版本调试版','trace'),
])
def test_literal_source_prepares_but_defers_the_analysis_to_the_form(message,kind):
    result=plan({},message,context=CONTEXT)
    assert result['plan']['action'] in ('import_directory','import_version')
    assert result['plan']['parameters']['analysis_kind']==kind
    # The source is grounded; the analysis options are not, so the form opens.
    assert result['execution']=='review'
    stated=plan({},'分析 share/case 的丢帧，安卓，帧耗时，阈值 50ms',context=CONTEXT)
    assert stated['plan']['action']=='import_directory' and stated['execution']=='auto'


@pytest.mark.parametrize('message,kinds',[
    ('对比 share/target share/base 的启动',['directory','directory']),
    ('对比版本1.2.3 和版本1.2.4的启动',['version','version']),
    ('对比1.2.3 和1.2.4',['version','version']),
    ('比较版本1.2.3 和 share/base',['version','directory']),
])
def test_comparison_prepares_two_grounded_sides(message,kinds):
    result=plan({},message,context=CONTEXT)
    assert result['plan']['action']=='source_comparison'
    assert result['execution']=='review'  # Platform and detector are still open.
    sources=result['plan']['parameters']['sources']
    assert [row['source_kind'] for row in sources]==kinds
    assert [row['side'] for row in sources]==['target','baseline']


def test_named_data_defaults_and_explicit_roles_are_preserved():
    result=plan({},'快速对比 target.ftrace 和 base.ftrace，只分析用例 launch，基线 base.ftrace',context=CONTEXT)
    params=result['plan']['parameters']
    assert params['dataset_ids']==['dataset-a','dataset-b']
    assert params['analysis_intensity']=='low' and params['test_case_name']=='launch'
    assert params['dataset_roles']=={'dataset-a':'target','dataset-b':'baseline'}
    assert plan({},'分析 target.ftrace 的10到12秒',context=CONTEXT)['plan']['parameters']['time_range']==dict(start_ms=10000,end_ms=12000,start_ns='10000000000',end_ns='12000000000',time_basis='trace-auto')


def test_multiple_named_cases_are_preserved():
    params=plan({},'分析 target.ftrace，只分析用例 launch、camera',context=CONTEXT)['plan']['parameters']
    assert params['test_case_names']==['camera','launch']
    assert 'test_case_name' not in params


def test_literal_link_can_prepare_and_analyze():
    result=plan({},'下载并分析 https://example.invalid/trace.ftrace',context=CONTEXT)
    assert result['plan']['action']=='import_links'
    assert result['plan']['parameters']['urls']==['https://example.invalid/trace.ftrace']
    # The analysis options are unstated, so the form opens instead of submitting.
    assert result['execution']=='review'


def test_every_analysis_option_must_be_stated_before_automatic_submission():
    full=plan({},'分析 target.ftrace 的丢帧，安卓，帧耗时，阈值 50ms',context=CONTEXT)
    assert full['plan']['action']=='submit_analysis' and full['execution']=='auto'
    assert full['plan']['parameters']['duration_threshold_ms']==50
    # Startup analysis carries neither a detector nor a threshold.
    startup=plan({},'分析 target.ftrace 的启动，安卓',context=CONTEXT)
    assert startup['execution']=='auto' and startup['plan']['parameters']['analysis_kind']=='startup'
    # The radar detector compares against no threshold.
    radar=plan({},'分析 target.ftrace 的丢帧，安卓，雷达',context=CONTEXT)
    assert radar['execution']=='auto' and radar['plan']['parameters']['mode']=='jank_event_sync'
    # Frame-interval and Fence gaps each carry their own threshold.
    interval=plan({},'分析 target.ftrace 的丢帧，安卓，帧间隔，阈值 40ms',context=CONTEXT)
    assert interval['execution']=='auto' and interval['plan']['parameters']['frame_interval_threshold_ms']==40
    for message in (
        '分析 target.ftrace 的丢帧，安卓，帧耗时',      # threshold unstated
        '分析 target.ftrace 的丢帧，帧耗时，阈值 50ms',  # platform unstated
        '分析 target.ftrace，安卓，帧耗时，阈值 50ms',   # kind unstated
        '分析 target.ftrace 的丢帧，安卓，阈值 50ms',    # detector unstated
        '分析 target.ftrace',                            # only the data is stated
    ):
        assert plan({},message,context=CONTEXT)['execution']=='review',message


@pytest.mark.parametrize('message',['不要取消这个任务','为什么这个任务失败','如何分析版本1.2.3','是否删除数据 dataset-a'])
def test_questions_and_negation_do_not_execute(message):
    assert plan({},message,context=CONTEXT)['execution']=='review'


def test_filename_collision_and_unknown_job_do_not_guess():
    context=deepcopy(CONTEXT);context['datasets'].append(dict(id='dataset-c',files=['target.ftrace']))
    result=plan({},'分析 target.ftrace',context=context)
    assert result['plan']['action']=='chat' and result['execution']=='review'
    assert plan({},'停止任务',context=CONTEXT)['execution']=='review'


def test_model_cannot_self_authorize_or_invent_source_parameters():
    with pytest.raises(ValueError):validate_plan(dict(action='cancel',job_id=JOB,execution='auto'),JOB,CONTEXT)
    with pytest.raises(ValueError):validate_plan(dict(action='import_links',parameters=dict(urls=['https://unknown.invalid/a.ftrace'])),'分析附件',CONTEXT)


def test_physical_root_path_only_uses_provided_registered_alias():
    context=deepcopy(CONTEXT);context['roots'][0]['aliases']=['/mnt/share']
    result=plan({},'/mnt/share/case',context=context)
    assert result['plan']['parameters']['relative_path']=='case'
    assert plan({},'/mnt/share',context=context)['plan']['parameters']['relative_path']=='.'


@pytest.mark.parametrize('message,paths',[
    ('对比 share/one和share/two',['one','two']),
    ('对比 `share/case one` 和 `share/case two`',['case one','case two']),
])
def test_comparison_path_tokenization_preserves_whitespace(message,paths):
    result=plan({},message,context=CONTEXT)
    assert [source['relative_path'] for source in result['plan']['parameters']['sources']]==paths


def test_resource_name_prefixes_are_not_mutation_targets():
    assert plan({},'禁用账号 tester2',context=CONTEXT)['execution']=='review'
    assert plan({},'删除数据 dataset-ab',context=CONTEXT)['execution']=='review'
    assert plan({},'取消 '+JOB+'f',context=CONTEXT)['execution']=='review'


def test_prepared_versions_reuse_datasets_instead_of_reserving_new_slots():
    context=deepcopy(CONTEXT)
    context['datasets'][0]['versions']=[dict(product_id='Phone',version_id='1.2.3')]
    assert plan({},'1.2.3',context=context)['plan']['action']=='submit_analysis'
    result=plan({},'对比版本1.2.3 和版本1.2.4',context=context)
    assert result['plan']['parameters']['sources'][0]['source_kind']=='dataset'


def test_browse_is_read_only_and_long_path_messages_are_supported():
    assert plan({},'浏览 share/case 文件夹',context=CONTEXT)['plan']['action']=='browse_directory'
    message='share/'+('long/'*100)+'trace'
    result=plan({},message,context=CONTEXT)
    assert len(result['plan']['parameters']['relative_path'])>256


def test_explicit_baseline_and_two_product_names_override_comparison_defaults():
    result=plan({},'以版本1.2.3为基线，对比版本1.2.4',context=CONTEXT)
    assert [source['side'] for source in result['plan']['parameters']['sources']]==['baseline','target']
    result=plan({},'对比产品 PhoneA 的版本1.2.3 和产品 PhoneB 的版本1.2.4',context=CONTEXT)
    assert [source['product_name'] for source in result['plan']['parameters']['sources']]==['PhoneA','PhoneB']


def test_millisecond_range_uses_trace_axis_without_changing_bounds():
    result=plan({},'分析target.ftrace 的时间窗 1000到1200毫秒',context=CONTEXT)
    assert result['plan']['parameters']['time_range']==dict(start_ms=1000,end_ms=1200,start_ns='1000000000',end_ns='1200000000',time_basis='trace-auto')


def test_physical_prefix_and_host_label_do_not_create_two_paths():
    context=dict(roots=[dict(id='root-a',label='1.0.0.1',aliases=[r'\\1.0.0.1\trace'])])
    result=plan({},r'\\1.0.0.1\trace\case',context=context)
    assert result['plan']['parameters']['relative_path']=='case'


def test_chinese_account_name_must_be_complete():
    context=dict(accounts=[dict(id='user-a',username='张三')])
    assert plan({},'禁用账号张三',context=context)['execution']=='auto'
    assert plan({},'禁用账号小张三',context=context)['execution']=='review'
    assert plan({},'禁用账号张三丰',context=context)['execution']=='review'


HANDLE_CONTEXT=dict(jobs=[
        dict(id='job-'+'a'*31+'1234abcd',status='completed',created=2,trace_names=['target.ftrace']),
        dict(id='job-'+'b'*31+'deadbeef',status='failed',created=1,trace_names=['base.ftrace'])],
    datasets=[dict(id='dataset-'+'0'*24+'1234abcd',files=['target.ftrace']),
              dict(id='dataset-'+'0'*24+'deadbeef',files=['base.ftrace'])],
    roots=[],accounts=[])


def test_console_handle_resolves_for_data_and_for_tasks():
    # The 8-hex handle the console shows must work for a dataset, not only a task.
    result=plan({},'分析 1234abcd',context=HANDLE_CONTEXT)
    assert result['plan']['action']=='submit_analysis'
    assert result['plan']['parameters']['dataset_ids']==['dataset-'+'0'*24+'1234abcd']
    assert result['execution']=='review'  # The analysis options are unstated.
    resume=plan({},'恢复 1234abcd',context=HANDLE_CONTEXT)
    assert resume['plan']['action']=='resume' and resume['plan']['job_id']=='job-'+'a'*31+'1234abcd'


def test_shared_console_handle_is_never_guessed():
    context=deepcopy(HANDLE_CONTEXT)
    context['datasets'].append(dict(id='dataset-'+'1'*24+'1234abcd',files=['other.ftrace']))
    assert plan({},'分析 1234abcd',context=context)['execution']=='review'
    context=deepcopy(HANDLE_CONTEXT)
    context['jobs'].append(dict(id='job-'+'c'*31+'1234abcd',status='completed',created=3,trace_names=['other.ftrace']))
    assert plan({},'恢复 1234abcd',context=context)['execution']=='review'


def test_task_answers_to_the_files_in_its_title():
    result=plan({},'删除 target.ftrace 那个任务',context=HANDLE_CONTEXT)
    assert result['plan']['action']=='delete_job' and result['plan']['job_id']=='job-'+'a'*31+'1234abcd'
    assert plan({},'重跑 base.ftrace 的分析',context=HANDLE_CONTEXT)['plan']['job_id']=='job-'+'b'*31+'deadbeef'


def test_ambiguous_task_file_does_not_select_a_task():
    context=deepcopy(HANDLE_CONTEXT)
    context['jobs'].append(dict(id='job-'+'c'*31+'11112222',status='completed',created=3,trace_names=['target.ftrace']))
    assert plan({},'删除 target.ftrace 那个任务',context=context)['execution']=='review'


def test_resource_context_grounds_handles_in_metadata(store):
    from perfsage.workbench.storage import encode
    from perfsage.workbench.assistant_actions import resource_context
    dataset='dataset-'+'0'*24+'1234abcd';job='job-'+'a'*31+'9876fedc'
    with store.db(write=True) as db:
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                   (dataset,'p1','u1','ready','{}',1.0))
        db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,kind) VALUES(?,?,?,?,?,?,?,?)',
                   ('asset-handle',dataset,'p1','target.ftrace','/tmp/target.ftrace',1,'target','trace'))
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (job,'p1','u1','analysis','key','digest',encode(dict(dataset_ids=[dataset])),'completed',2.0,2.0))
    context=resource_context(store,message='分析 1234abcd')
    assert dataset in [row['id'] for row in context['datasets']]
    row=next(row for row in context['jobs'] if row['id']==job)
    assert row['trace_names']==['target.ftrace']
    assert 'request' not in row and 'dataset_id' not in row
