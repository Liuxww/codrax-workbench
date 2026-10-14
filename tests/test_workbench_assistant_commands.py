"""User wording, grounded defaults, ambiguity and execution boundaries."""
from copy import deepcopy
import pytest
from perfsage.workbench.assistant import plan,validate_plan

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
def test_literal_source_is_an_automatic_analysis_request(message,kind):
    result=plan({},message,context=CONTEXT)
    assert result['plan']['action'] in ('import_directory','import_version')
    assert result['plan']['parameters']['analysis_kind']==kind
    assert result['execution']=='auto'


@pytest.mark.parametrize('message,kinds',[
    ('对比 share/target share/base 的启动',['directory','directory']),
    ('对比版本1.2.3 和版本1.2.4的启动',['version','version']),
    ('对比1.2.3 和1.2.4',['version','version']),
    ('比较版本1.2.3 和 share/base',['version','directory']),
])
def test_comparison_prepares_two_grounded_sides(message,kinds):
    result=plan({},message,context=CONTEXT)
    assert result['plan']['action']=='source_comparison' and result['execution']=='auto'
    sources=result['plan']['parameters']['sources']
    assert [row['source_kind'] for row in sources]==kinds
    assert [row['side'] for row in sources]==['target','baseline']


def test_named_data_defaults_and_explicit_roles_are_preserved():
    result=plan({},'快速对比 target.ftrace 和 base.ftrace，只分析用例 launch，基线 base.ftrace',context=CONTEXT)
    params=result['plan']['parameters']
    assert params['dataset_ids']==['dataset-a','dataset-b']
    assert params['analysis_intensity']=='low' and params['test_case_name']=='launch'
    assert params['dataset_roles']=={'dataset-a':'target','dataset-b':'baseline'}
    assert plan({},'分析 target.ftrace 的10到12秒',context=CONTEXT)['plan']['parameters']['time_range']=={'start_ms':10000,'end_ms':12000}


def test_literal_link_can_prepare_and_analyze():
    result=plan({},'下载并分析 https://example.invalid/trace.ftrace',context=CONTEXT)
    assert result['execution']=='auto' and result['plan']['action']=='import_links'
    assert result['plan']['parameters']['urls']==['https://example.invalid/trace.ftrace']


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
    assert result['execution']=='auto' and result['plan']['parameters']['relative_path']=='case'
    assert plan({},'/mnt/share',context=context)['plan']['parameters']['relative_path']=='.'


@pytest.mark.parametrize('message,paths',[
    ('对比 share/one和share/two',['one','two']),
    ('对比 `share/case one` 和 `share/case two`',['case one','case two']),
])
def test_comparison_path_tokenization_preserves_whitespace(message,paths):
    result=plan({},message,context=CONTEXT)
    assert result['execution']=='auto'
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
    assert result['execution']=='auto' and len(result['plan']['parameters']['relative_path'])>256


def test_explicit_baseline_and_two_product_names_override_comparison_defaults():
    result=plan({},'以版本1.2.3为基线，对比版本1.2.4',context=CONTEXT)
    assert [source['side'] for source in result['plan']['parameters']['sources']]==['baseline','target']
    result=plan({},'对比产品 PhoneA 的版本1.2.3 和产品 PhoneB 的版本1.2.4',context=CONTEXT)
    assert [source['product_name'] for source in result['plan']['parameters']['sources']]==['PhoneA','PhoneB']


def test_millisecond_range_uses_trace_axis_without_changing_bounds():
    result=plan({},'分析target.ftrace 的时间窗 1000到1200毫秒',context=CONTEXT)
    assert result['plan']['parameters']['time_range']==dict(start_ms=1000,end_ms=1200)


def test_physical_prefix_and_host_label_do_not_create_two_paths():
    context=dict(roots=[dict(id='root-a',label='1.0.0.1',aliases=[r'\\1.0.0.1\trace'])])
    result=plan({},r'\\1.0.0.1\trace\case',context=context)
    assert result['execution']=='auto' and result['plan']['parameters']['relative_path']=='case'


def test_chinese_account_name_must_be_complete():
    context=dict(accounts=[dict(id='user-a',username='张三')])
    assert plan({},'禁用账号张三',context=context)['execution']=='auto'
    assert plan({},'禁用账号小张三',context=context)['execution']=='review'
    assert plan({},'禁用账号张三丰',context=context)['execution']=='review'
