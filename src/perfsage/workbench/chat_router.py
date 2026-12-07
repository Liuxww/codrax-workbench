"""Choose existing dialogue handlers; routing never executes a console action."""
from .identifiers import JOB_ID
import re


def route(message,history,selected_job_id,attachment_ids,context,*,inquiry_available):
    from .agent_chat import needs_investigation
    from .assistant import is_source_operation,common_plan
    from .assistant_intents import command_plan,explicit_request,without_filenames,new_analysis_requested
    from .report_answers import is_report_question
    from .statistics import statistics_intent
    from .dialogue_disclosure import public_answer
    if public_answer(message,history) is not None:return 'platform'
    from .performance_inquiry import requested as performance_requested
    if performance_requested(message):return 'inquiry'
    description=without_filenames(without_filenames(message),context)
    task_description=re.sub(r'(?:不要|不用|无需|不需要|不|别)(?:再)?(?:新建|创建|提交|发起)(?:新的?)?(?:后台)?(?:分析)?任务','',description)
    new_task=new_analysis_requested(description)
    if (not new_task and not explicit_request(message)
            and re.search(r'(?:只|仅)(?:根据|依据|看|读).{0,8}报告',message)):
        return 'inquiry' if inquiry_available else 'platform'
    from .codrax_inquiry import requested as codrax_inquiry_requested, stop_requested
    if stop_requested(message):return 'inquiry'
    from .agent_frame_scope import requested_vsync
    scoped=selected_job_id and (requested_vsync(message) is not None or re.search(r'这一帧|Trace|时间窗|线程',message,re.I))
    explicit_task=re.search(r'新建|创建|提交|发起|(?:重跑|重新分析).{0,8}任务',task_description)
    if scoped and not explicit_task and codrax_inquiry_requested(message,history):return 'inquiry'
    # A request to investigate with MCP cannot fall through to task submission,
    # including when the optional investigation runtime is unavailable.
    if needs_investigation(message,(),selected_job_id) and not new_task:return 'inquiry'
    if new_task:return 'platform'
    if codrax_inquiry_requested(message,history) and (selected_job_id or re.search(rf'{JOB_ID}|codrax\s+agent',message,re.I)):
        return 'inquiry'
    if is_source_operation(message,context) or statistics_intent(message):return 'platform'
    report=is_report_question(message,history,selected_job_id)
    report=report or bool(re.search(r'报告',message) and not re.search(r'打开|查看报告|下载|导出|加载结果|归档|删除|取消|停止|恢复|提交|新建',message))
    if report:return 'inquiry' if inquiry_available else 'platform'
    if command_plan(message,context):return 'platform'
    if common_plan(message,context).get('action') not in ('help','chat'):return 'platform'
    if selected_job_id or re.fullmatch(r'(?:请|帮我)?(?:进一步|继续)(?:分析|调查|取证)[。！!?？\s]*',message):
        return 'inquiry' if inquiry_available else 'platform'
    return 'platform'
