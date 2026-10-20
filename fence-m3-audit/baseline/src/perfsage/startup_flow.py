"""Saved-result labels and presentation only; analysis decisions belong to C++."""

def lifecycle_markers(platform='aosp'):
    if platform!='harmony':
        markers=[('bindApplication','Application 初始化'),('installProvider','ContentProvider 初始化'),
                 ('activityStart','Activity 创建与窗口建立'),('activityResume','Activity 恢复'),
                 ('inflate','首页布局加载'),('performTraversals','首页测量布局与绘制'),
                 ('Choreographer#doFrame','首页绘帧')]
        return markers
    markers=[('HandleLaunchApplication','应用运行环境与初始化'),
             ('JsAbilityStage::LoadModule','应用模块加载'),
             ('JsAbilityStage::OnCreate','AbilityStage 初始化'),
             ('JsUIAbility::Init','UIAbility 初始化'),
             ('JsUIAbility::OnStart','UIAbility 创建'),
             ('JsUIAbility::OnSceneCreated','窗口创建'),
             ('JsUIAbility::OnForeground','进入前台'),
             ('PageRouterManager::RunPage','页面路由与加载'),
             ('PageRouterManager::LoadPage','页面加载'),
             ('JsiDeclarativeEngine::LoadPageSource','ABC 字节码加载'),
             ('JsiDeclarativeEngine::LoadJsWithModule','页面代码执行')]
    markers += [('JSPandaFileExecutor::ExecuteFromAbcFile','ABC 文件执行'),
                ('FlushLayoutTask','首页测量布局'),('FlushBuild','首页组件构建'),
                ('MarshRSTransactionData','首页绘制与提交')]
    return markers



def flow_display_name(name,platform='aosp'):
    """Display older saved labels consistently without changing measured facts."""
    if name in {'启动事务分发','首帧准备','首帧绘制与提交'}:
        return '未识别'
    return next((marker for marker,label in lifecycle_markers(platform) if label==name),name)



def official_flow_stages(parts,platform='aosp'):
    """Group measured work by official startup flows, preserving all cost facts.

    A phase starts at its first observed marker. Later nested callbacks do not
    restart an earlier phase. Gaps within observed phase boundaries stay in that
    elapsed phase; uncovered leading time is not assigned a fictitious phase.
    """
    if platform=='harmony':
        labels=['Application & Ability 初始化','Ability / AbilityStage 生命周期','加载绘制首页']
        phases=[('HandleLaunchApplication','JsAbilityStage::LoadModule','JsUIAbility::Init','JSPandaFileExecutor::ExecuteFromAbcFile'),
                ('JsAbilityStage::OnCreate','JsUIAbility::OnStart','JsUIAbility::OnForeground','JsUIAbility::OnSceneCreated'),
                ('PageRouterManager::','JsiDeclarativeEngine::','FlushLayoutTask','FlushBuild','MarshRSTransactionData')]
    else:
        labels=['Application 初始化','Activity 创建与初始化','UI 初始化与首次绘制']
        phases=[('bindApplication','installProvider'),('activityStart','activityResume'),
                ('inflate','performTraversals','Choreographer#doFrame')]
    result=[];rank=-1
    for index,part in enumerate(parts):
        marker=flow_display_name(part['stage'],platform)
        found=next((i for i,keys in enumerate(phases) if any(k in marker for k in keys)),None)
        if part['group'] in {'响应','完成','首帧后观察'}:
            result.append(dict(part,work_segments=[part]));rank=-1;continue
        if found is not None:rank=max(rank,found)
        later_marker=any(any(k in flow_display_name(p['stage'],platform) for keys in phases for k in keys)
                         for p in parts[index+1:] if p['group']==part['group'])
        if rank<0 or (found is None and not later_marker):
            # Keep measured work available without pretending it is an official phase.
            label='阶段边界未确认'
        else:label=labels[rank]
        if result and result[-1]['stage']==label and result[-1]['group']==part['group'] and result[-1]['end_us']==part['start_us']:
            target=result[-1];target['end_us']=part['end_us']
            target['duration_ms']=(target['end_us']-target['start_us'])/1000
            combined=target['causes']+part['causes']
            target['causes']=list({c.get('cause_id',id(c)):c for c in combined}.values())
            target['render_work']=target['render_work']+part['render_work']
            target['work_segments']=target['work_segments']+[part]
        else:
            result.append(dict(part,stage=label,work_segments=[part]))
    return result



def flow_range_label(part,start_us):
    """Unknown flow extent stays measured and is not an official stage name."""
    if part['stage']=='阶段边界未确认':
        return '%.2fms～%.2fms'%((part['start_us']-start_us)/1000,(part['end_us']-start_us)/1000)
    return part['stage']
