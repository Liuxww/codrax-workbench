"""Small, safe display snapshot of task creation choices, never engine config."""
from .case_selection import selected_cases
import json

PLATFORMS={'all':'全部平台（兼容）','aosp':'安卓应用','harmony':'鸿蒙应用','guest':'卓易通应用','auto':'自动识别应用平台'}
MODES={'frame_duration':'帧耗时','present_fence':'Fence','jank_event_sync':'雷达',
       'frame_interval':'帧间隔','trace_marker':'Trace 标记','external':'外部指标'}


def creation_choices(db, request, kind, dataset_id=None, profile_name=None, scheduled_at=None):
    """Read only persisted metadata. No filesystem access or tool/model settings."""
    rows=[]
    def add(label,value):rows.append(dict(label=label,value=str(value)))
    analysis=kind=='analysis'
    add('任务类型',{'analysis':'分析任务','prepare':'数据准备'}.get(kind,'任务'))
    datasets=request.get('dataset_ids',[]) if analysis else [dataset_id]
    roles=request.get('dataset_roles') or {}
    has_windows=False
    for index,identity in enumerate(datasets,1):
        dataset=db.execute('SELECT request FROM datasets WHERE id=?',(identity,)).fetchone()
        source=json.loads(dataset['request']) if dataset else {}
        has_windows=has_windows or any(entry.get('kind')=='windows' for entry in source.get('sources',[]))
        assets=db.execute('SELECT name,kind,side FROM assets WHERE dataset_id=? ORDER BY id LIMIT 6',(identity,)).fetchall()
        has_windows=has_windows or bool(db.execute("SELECT 1 FROM assets WHERE dataset_id=? AND kind='windows' LIMIT 1",(identity,)).fetchone())
        names=[row['name'].replace('\\','/').rsplit('/',1)[-1] for row in assets[:5]]
        suffix=' 等文件' if len(assets)>5 else ''
        role=roles.get(identity)
        if not role:
            sides={row['side'] for row in db.execute('SELECT DISTINCT side FROM assets WHERE dataset_id=?',(identity,))}
            role=next(iter(sides)) if len(sides)==1 else None
        label='数据 %d'%index
        if analysis:label+=' · '+{'target':'目标','baseline':'基线'}.get(role,'用途按数据来源')
        add(label,'、'.join(names)+suffix if names else '版本或目录数据（文件名称未记录）')
        if any(entry.get('root_id') for entry in source.get('sources',[])):
            selection=source.get('trace_selection')
            add(label+' · Trace范围',('Excel筛选：'+selection['source_name']+'；去重后 '+str(len(selection['filenames']))+' 项') if selection else '全量')
        for group in source.get('version_selection',source.get('version_groups',[])):
            add('版本选择','产品：%s；版本：%s；%s'%(group.get('product_id','未记录'),group.get('version_id','未记录'),{'target':'目标','baseline':'基线'}.get(roles.get(identity) or group.get('side'),'用途按数据来源')))
        for entry in source.get('sources',[]):
            if entry.get('relative_path'):
                add('共享目录',entry['relative_path'])
        if not analysis:
            add('接入方式','版本数据' if source.get('version_groups') else '共享目录' if any(entry.get('root_id') for entry in source.get('sources',[])) else '附件上传')
    if not analysis:
        return rows
    add('分析类型',{'trace':'丢帧分析','fence-gap':'时间窗丢帧分析','startup':'应用启动分析'}.get(request.get('kind','trace'),'未记录'))
    if selected_cases(request):add('测试用例',' / '.join(selected_cases(request)))
    sides=request.get('frame_platform_by_side') or {}
    add('分析平台',('目标：'+PLATFORMS.get(sides.get('target'),'未记录')+'；基线：'+PLATFORMS.get(sides.get('baseline'),'未记录'))
        if sides else PLATFORMS.get(request.get('frame_platform','all'),'未记录'))
    windows=request.get('windows') or []
    add('分析范围','指定时间窗 · %d 条'%len(windows) if windows else 'Excel 提供时间窗' if has_windows else '整个 Trace')
    for index,window in enumerate(windows[:20],1):
        clock={'trace-local':'Trace 时间','trace':'Trace 内核时间','unix':'北京时间'}.get(window.get('clock_domain'),'Trace 时间')
        add('时间窗 %d'%index,'%s：%s ～ %s ms · %s'%(clock,window.get('start_ms','未记录'),window.get('end_ms','未记录'),window.get('application_name') or '自动识别应用'))
        if window.get('test_case_name'):add('用例',window['test_case_name'])
        if window.get('operation_name'):add('操作',window['operation_name'])
    if len(windows)>20:add('其余时间窗','另有 %d 条，详见提交的时间窗数据'%(len(windows)-20))
    config=request.get('configuration') or {}
    mode=request.get('mode') or (config.get('jank_detection') or {}).get('mode')
    if request.get('kind')=='startup':add('启动识别方式','时间窗' if windows or has_windows else '雷达')
    else:
        add('故障识别方式',MODES.get(mode,'未记录'))
        jank=config.get('jank_detection') or {}
        if request.get('kind')=='fence-gap':applicable=('Fence 间隔阈值','fence_gap_threshold_ms','fence_gap_ms')
        elif mode=='frame_interval':applicable=('帧间隔阈值','frame_interval_threshold_ms','frame_interval_ms')
        elif mode=='frame_duration':applicable=('丢帧帧耗时阈值','duration_threshold_ms','frame_duration_ms')
        else:applicable=None
        if mode=='jank_event_sync' and request.get('kind','trace')=='trace' and not windows and not has_windows:
            from .contracts import radar_frames_default
            threshold=request.get('radar_frames_gt',radar_frames_default(config))
            add('雷达丢帧阈值',('点位丢帧数严格大于 %s 帧'%threshold if 'radar_frames_gt' in request else '沿用分析配置（帧数阈值 %s 帧）'%threshold) if threshold is not None else '沿用分析配置')
        if applicable:
            label,field,key=applicable
            threshold=request.get(field,jank.get(key))
            add(label,str(threshold)+' ms' if threshold is not None else '未记录')
    add('分析强度',{'low':'低','medium':'中（推荐）','high':'高'}.get(request.get('analysis_intensity'),'未记录'))
    add('分析配置','默认分析' if profile_name=='基础规则（无模型）' else profile_name or '创建时名称未记录')
    history=request.get('history_ids') or []
    add('参考历史分析',('%d 个任务：'%len(history)+'、'.join(identity[-8:] for identity in history[:10])+(' 等' if len(history)>10 else '')) if history else '未选择')
    if request.get('application_name'):add('指定应用',request['application_name'])
    if scheduled_at is not None:
        from datetime import datetime,timezone,timedelta
        add('预约执行',datetime.fromtimestamp(scheduled_at,timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')+'（北京时间）')
    else:add('执行安排','立即排队')
    return rows


def detail_choices(db, job):
    projection=json.loads(job['projection'] or '{}')
    saved=projection.get('creation_choices')
    if isinstance(saved,list):return saved
    # Legacy compatibility uses the frozen request, never today's profile config.
    return creation_choices(db,json.loads(job['request']),job['kind'],job['dataset_id'],
                            scheduled_at=job['scheduled_at'])
