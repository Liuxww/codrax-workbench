"""Render the recorded full-version memory curve; never rerun analysis."""
import argparse
from collections import defaultdict
import csv
import json
import os
from pathlib import Path
import re
import statistics
import sys


def stage_times(root, events, base_epoch, intervals):
    """Use producer phase clocks; preserve nested/overlapping measurements."""
    custom=[];opened={};marks={};unit_open={};cases=[];native=[];reduction=[];preparation=[]
    for event in events:
        if 'CURVE_EVENT ' not in event['line']:continue
        value=json.loads(event['line'].split('CURVE_EVENT ',1)[1])
        phase,status=value['phase'],value['status']
        seconds=value['epoch']-base_epoch
        marks.setdefault(phase,seconds)
        if status=='started':opened[phase]=seconds
        elif status=='completed' and phase in opened:
            start=opened.pop(phase)
            custom.append(dict(stage=phase,start_seconds=start,end_seconds=seconds,
                               seconds=seconds-start))
    for line in (root/'worker.log').read_text(encoding='utf-8',errors='replace').splitlines():
        fields=dict(re.findall(r'\b(unit|phase|status|stage|elapsed_s|elapsed_ms|phase_elapsed_s)=([^\s]+)',line))
        unit=fields.get('unit','').strip('"')
        stamp=re.match(r'^(\d{10}\.\d+) ',line)
        seconds=float(stamp.group(1))-base_epoch if stamp else None
        if fields.get('stage')=='analysis_progress' and unit not in ('','none'):
            if fields.get('status')=='running':unit_open.setdefault(unit,seconds)
            elif fields.get('status') in ('unit_completed','unit_failed') and unit in unit_open:
                start=unit_open.pop(unit)
                cases.append(dict(unit=unit,start_seconds=start,end_seconds=seconds,seconds=seconds-start,
                                  status=fields['status']))
        if '[native_phase]' in line and fields.get('status')=='completed':
            native.append(dict(unit=unit,stage=fields['phase'],seconds=float(fields['elapsed_ms'])/1000))
        if fields.get('stage')=='native_reduce' and fields.get('status')=='phase_completed':
            reduction.append(dict(stage=fields['phase'],seconds=float(fields['phase_elapsed_s'])))
        if fields.get('stage')=='native_reduce' and fields.get('status')=='completed' and fields.get('phase_elapsed_s'):
            reduction.append(dict(stage=fields['phase'],seconds=float(fields['phase_elapsed_s'])))
        if fields.get('stage') in ('import_prepare','source_validation','native_reduce') and fields.get('status')=='completed':
            preparation.append(dict(stage=fields['stage'],seconds=float(fields['elapsed_s'])))
    aggregated=defaultdict(lambda:dict(seconds=0.,count=0))
    for row in intervals:
        key='unit:'+row['phase'];aggregated[key]['seconds']+=row['end_seconds']-row['start_seconds'];aggregated[key]['count']+=1
    for row in native:
        key='native:'+row['stage'];aggregated[key]['seconds']+=row['seconds'];aggregated[key]['count']+=1
    for row in reduction:
        key='reduce:'+row['stage'];aggregated[key]['seconds']+=row['seconds'];aggregated[key]['count']+=1
    persistence=[]
    reports=[row for row in custom if row['stage']=='report']
    for row in (row for row in custom if row['stage']=='result_save'):
        report_seconds=sum(max(0,min(row['end_seconds'],r['end_seconds'])-max(row['start_seconds'],r['start_seconds'])) for r in reports)
        persistence.append(dict(stage='result_save_excluding_report',seconds=row['seconds']-report_seconds))
    result=dict(task_to_return_seconds=marks.get('task_returned'),
        submission_seconds=marks['execute']-marks['import'],
        startup_seconds=marks['import']-marks['startup'],cases=cases,
        unit_phase_aggregates=dict(aggregated),native_subphases=native,reduction_subphases=reduction,
        engine_phases=preparation,custom_intervals=custom,persistence_excluding_report=persistence,
        note='Producer timestamps and native phase elapsed clocks. Parent/child phases and checkpoint streaming may overlap; do not add all rows.')
    (root/'stage-times.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    with (root/'stage-times.csv').open('w',newline='',encoding='utf-8') as stream:
        writer=csv.DictWriter(stream,fieldnames=['stage','seconds','count'])
        writer.writeheader()
        writer.writerow(dict(stage='task:submission',seconds=result['submission_seconds'],count=1))
        writer.writerows(dict(stage='engine:'+row['stage'],seconds=row['seconds'],count=1) for row in preparation)
        writer.writerows(dict(stage='case:%02d:%s'%(index,row['unit']),seconds=row['seconds'],count=1)
                         for index,row in enumerate(cases,1))
        writer.writerows(dict(stage='publish:'+row['stage'],seconds=row['seconds'],count=1) for row in persistence)
        for phase in ('report','cleanup'):
            selected=[row for row in custom if row['stage']==phase]
            writer.writerow(dict(stage='publish:'+phase,seconds=sum(row['seconds'] for row in selected),count=len(selected)))
        task_result=json.loads((root/'result.json').read_text(encoding='utf-8'))
        writer.writerow(dict(stage='total:task_api',seconds=task_result.get('task_seconds'),count=1))
        writer.writerows(dict(stage=key,**value) for key,value in aggregated.items())
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--packages',type=Path,required=True)
    args=parser.parse_args()
    root=args.directory.resolve()
    sys.path.insert(0,str(args.packages))
    os.environ['MPLCONFIGDIR']=str(root/'plot-cache')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.patches import Patch
    from matplotlib.ticker import MaxNLocator
    font=Path('C:/Windows/Fonts/msyh.ttc')
    if font.is_file():
        font_manager.fontManager.addfont(str(font))
        plt.rcParams['font.family']=font_manager.FontProperties(fname=str(font)).get_name()
    plt.rcParams.update({'axes.unicode_minus':False,'font.size':10,'axes.spines.top':False,
                         'axes.spines.right':False,'savefig.facecolor':'white'})
    rows=[json.loads(line) for line in (root/'samples.jsonl').read_text(encoding='utf-8').splitlines() if line]
    resources=json.loads((root/'resources.json').read_text(encoding='utf-8'))
    identity=json.loads((root/'identity.json').read_text(encoding='utf-8'))
    result=json.loads((root/'result.json').read_text(encoding='utf-8'))
    events=json.loads((root/'events.json').read_text(encoding='utf-8'))
    first=next(event for event in events if 'CURVE_EVENT ' in event['line'])
    base_epoch=json.loads(first['line'].split('CURVE_EVENT ',1)[1])['epoch']-first['elapsed_seconds']
    intervals=[]
    active={}
    for line in (root/'worker.log').read_text(encoding='utf-8',errors='replace').splitlines():
        if 'stage=unit_phase ' not in line:continue
        stamp=re.match(r'^(\d{10}\.\d+) ',line)
        if not stamp:continue
        fields=dict(re.findall(r'\b(unit|phase|status)=([^\s]+)',line))
        key=(fields.get('unit'),fields.get('phase'))
        seconds=float(stamp.group(1))-base_epoch
        if fields.get('status')=='running':active[key]=seconds
        elif fields.get('status') in ('completed','failed') and key in active:
            intervals.append(dict(unit=key[0],phase=key[1],start_seconds=active.pop(key),
                                  end_seconds=seconds,status=fields['status']))
    with (root/'unit-phases.csv').open('w',newline='',encoding='utf-8') as stream:
        writer=csv.DictWriter(stream,fieldnames=['unit','phase','start_seconds','end_seconds','status'])
        writer.writeheader();writer.writerows(intervals)
    timing=stage_times(root,events,base_epoch,intervals)
    gib=1024**3
    time_values=[row['elapsed_seconds']/60 for row in rows]
    def values(field):
        return [row.get(field)/gib if row.get(field) is not None and row['memory_sample_complete'] else float('nan') for row in rows]
    labels={
        'startup':('输入登记','#b8c4d2'),'import':('输入登记','#b8c4d2'),
        'source_validation':('输入登记','#b8c4d2'),'execute':('输入登记','#b8c4d2'),
        'source_prepare':('事实准备','#82b3d7'),'fact_loading':('事实准备','#82b3d7'),
        'case_analysis':('用例分析／检查点','#8fc4a1'),'checkpoint':('用例分析／检查点','#8fc4a1'),
        'case_release':('用例分析／检查点','#8fc4a1'),
        'global_reduce':('全局归并','#efbf73'),'result_save':('结果保存','#d7a0c9'),
        'report':('报告生成','#bbace1'),'cleanup':('清理／完成','#aab4be'),
        'verification':('清理／完成','#aab4be'),'finished':('清理／完成','#aab4be')}
    fig=plt.figure(figsize=(14.4,8.5),layout='constrained')
    grid=fig.add_gridspec(3,1,height_ratios=[4,1.3,.45])
    ax=fig.add_subplot(grid[0])
    host=fig.add_subplot(grid[1],sharex=ax)
    band=fig.add_subplot(grid[2],sharex=ax)
    ax.plot(time_values,values('rss_bytes'),color='#7f8b99',lw=1.4,label='进程树 RSS（含共享／映射页）')
    ax.plot(time_values,values('private_committed_bytes'),color='#d79826',lw=1.6,ls='--',label='进程树私有提交量（非驻留量）')
    ax.plot(time_values,values('uss_bytes'),color='#1467ad',lw=1.8,label='进程树 USS（私有驻留内存）')
    ax.fill_between(time_values,values('uss_bytes'),alpha=.09,color='#1467ad')
    ax.axhline(identity['task_memory_budget_bytes']/gib,color='#bf5252',lw=.9,ls=':',label='本次隔离任务 USS 预算')
    peak=resources['peak']
    peak_x,peak_y=peak['elapsed_seconds']/60,peak['uss_bytes']/gib
    peak_stage=labels.get(peak['stage'],(peak['stage'],''))[0]
    ax.scatter([peak_x],[peak_y],color='#bf3030',s=35,zorder=4)
    ax.annotate('USS 采样峰值 %.2f GiB\n%s · %.2f 分钟'%(peak_y,peak_stage,peak_x),
                xy=(peak_x,peak_y),xytext=(30,35),textcoords='offset points',
                bbox=dict(boxstyle='round,pad=.5',fc='white',ec='#d7dde4'),
                arrowprops=dict(arrowstyle='->',color='#bf3030'))
    ax.set_ylabel('进程树内存 / GiB')
    ax.grid(axis='y',alpha=.2)
    ax.legend(loc='upper left',ncol=2,frameon=False,fontsize=9)
    ax.set_title('codrax 本地版本对比：从任务导入到报告与清理的内存曲线',loc='left',fontsize=15,pad=15)
    ax.text(1,1.02,'%d 输入 / %d 用例 / 2 种真实 Trace 内容 / %d 计算槽位'%(
        identity['cases']*2,identity['cases'],identity['workers']),transform=ax.transAxes,ha='right',color='#536171',fontsize=9)
    for index,case in enumerate(timing['cases'],1):
        x=(case['start_seconds']+case['end_seconds'])/120
        ax.text(x,.80,'用例 %d'%index,transform=ax.get_xaxis_transform(),
                ha='center',color='#536171',fontsize=9)
    host.plot(time_values,[row['host_available_bytes']/gib for row in rows],color='#32815a',lw=1.3,label='本机可用物理内存')
    host.plot(time_values,[row['swap_used_bytes']/gib for row in rows],color='#ad7972',lw=1.1,label='本机已用交换空间')
    host.set_ylabel('整机 / GiB')
    host.grid(axis='y',alpha=.2)
    host.legend(loc='upper right',frameon=False,ncol=2,fontsize=9)
    host.yaxis.set_major_locator(MaxNLocator(4))
    transitions=[]
    previous=None
    for index,row in enumerate(rows):
        value=labels.get(row['stage'],(row['stage'],'#bdc4cc'))
        if value!=previous:
            transitions.append([time_values[index],time_values[-1],*value])
            if len(transitions)>1:transitions[-2][1]=time_values[index]
            previous=value
    seen={}
    for start,end,label,color in transitions:
        band.axvspan(start,end,color=color,alpha=.9)
        seen[label]=color
    band.set_yticks([])
    band.set_xlabel('任务进程启动后的时间 / 分钟')
    band.spines[['left','bottom']].set_visible(False)
    band.legend(handles=[Patch(facecolor=color,label=label) for label,color in seen.items()],
                loc='upper center',bbox_to_anchor=(.5,-.85),ncol=7,frameon=False,fontsize=8)
    ax.tick_params(labelbottom=False)
    host.tick_params(labelbottom=False)
    for event in events:
        if event.get('stage')=='global_reduce' and not any(
            t.get_text()=='归并开始' for t in ax.texts):
            x=event['elapsed_seconds']/60
            ax.axvline(x,color='#d9a249',alpha=.6,lw=1)
            ax.text(x,.03,'归并开始',transform=ax.get_xaxis_transform(),rotation=90,ha='right',va='bottom',color='#8b692d',fontsize=8)
    completed=result.get('success') is True
    subtitle='完整任务成功；副本同内容，不代表独立样本或 32 并发／125 GB 服务器验收。' if completed else '任务未完整成功；停止点后的阶段没有测量，不可补画或外推。'
    fig.suptitle(subtitle,fontsize=10,color='#536171',y=-.005)
    fig.savefig(root/'memory-curve.png',dpi=180,bbox_inches='tight')
    fig.savefig(root/'memory-curve.svg',bbox_inches='tight')
    plt.close(fig)
    details=defaultdict(list)
    for row in rows:details[(row['stage'],row['detail'])].append(row)
    detail_peaks=[dict(stage=stage,detail=detail,peak_uss_bytes=max(r['uss_bytes'] for r in points),
                       first_seconds=points[0]['elapsed_seconds'],last_seconds=points[-1]['elapsed_seconds'])
                  for (stage,detail),points in details.items()]
    detail_peaks.sort(key=lambda r:r['peak_uss_bytes'],reverse=True)
    gaps=[b['elapsed_seconds']-a['elapsed_seconds'] for a,b in zip(rows,rows[1:])]
    summary=dict(success=completed,task_seconds=result.get('task_seconds'),
                 peak_uss_gib=peak_y,peak_stage=peak['stage'],peak_detail=peak['detail'],
                 peak_seconds=peak['elapsed_seconds'],peak_rss_gib=max(r['rss_bytes'] for r in rows)/gib,
                 peak_private_commit_gib=max((r['private_committed_bytes'] or 0) for r in rows)/gib,
                 interval_median_seconds=statistics.median(gaps),interval_max_seconds=max(gaps),
                 peak_nearby_events=[e for e in events if abs(e['elapsed_seconds']-peak['elapsed_seconds'])<5],
                 active_unit_phases_at_peak=[row for row in intervals
                     if row['start_seconds']<=peak['elapsed_seconds']<=row['end_seconds']],
                 top_detail_peaks=detail_peaks[:15],phases=resources['phases'],
                 sample_count=len(rows),samples_complete=resources['samples_complete'],
                 guard=resources['guard'],tree_stopped=resources['tree_stopped'])
    summary['stage_timing']=dict(task_to_return_seconds=timing['task_to_return_seconds'],
                                 submission_seconds=timing['submission_seconds'],
                                 case_seconds=[row['seconds'] for row in timing['cases']],
                                 engine_phases=timing['engine_phases'],
                                 persistence_excluding_report=timing['persistence_excluding_report'])
    (root/'curve-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({key:value for key,value in summary.items() if key not in ('phases','top_detail_peaks','peak_nearby_events')},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
