"""Synthetic raw measurements and trees, served through the real public Provider.

No findings, matches, impact estimates or recommendations are supplied here.
"""
from collections import Counter
from copy import deepcopy
import random

import pandas as pd


class FullAnalysisProvider:
    scenarios = (
        ('阅读器', '列表布局重复工作', 'repeated'),
        ('相册', '图片处理单次变重', 'expensive'),
        ('地图', '后台依赖等待', 'blocking'),
        ('商城', '稳定与优化对照', 'control'),
    )
    # Counts describe raw workload episodes, not precomputed report findings.
    # Each pair is (entry, browsing), with reproducible variation between trials.
    workloads = {
        'repeated': ((24, 38), ((8, 13), (6, 10)), ((1, 3), (2, 2))),
        'expensive': ((21, 30), ((3, 7), (2, 5)), ((1, 2), (1, 3))),
        'blocking': ((26, 34), ((5, 2), (3, 1)), ((0, 1), (1, 1))),
        'control': ((22, 32), ((0, 0), (0, 0)), ((0, 6), (0, 4))),
    }

    # Larger, noisier catalogue used by the end-to-end demonstration.  The
    # compact catalogue above remains the small contract fixture for tests.
    realistic_scenarios = (
        ('阅读器', '首页连续滚动', 'repeated'), ('阅读器', '文章打开', 'binder'),
        ('相册', '缩略图浏览', 'expensive'), ('相册', '照片编辑', 'shader'),
        ('地图', '地图拖动', 'blocking'), ('地图', '路线规划', 'priority'),
        ('商城', '商品列表', 'io'), ('商城', '结算流程', 'supply'),
        ('社交', '信息流滑动', 'repeated'), ('社交', '视频播放', 'gc'),
        ('视频', '短视频切换', 'phase'), ('视频', '全屏播放', 'binder'),
        ('音乐', '专辑浏览', 'jit'), ('音乐', '播放控制', 'control'),
        ('邮件', '邮件列表', 'io'), ('邮件', '邮件搜索', 'expensive'),
        ('浏览器', '网页滑动', 'shader'), ('浏览器', '页面返回', 'priority'),
        ('文件管理', '目录浏览', 'io'), ('文件管理', '文件预览', 'blocking'),
        ('设置', '系统设置', 'control'), ('游戏', '大厅滚动', 'phase'),
        ('游戏', '战斗场景', 'supply'),
    )
    realistic_mechanisms = {
        'io': ('SQLiteConnection', 'content.db'),
        'priority': ('BinderPool', 'binder'),
        'supply': ('CPU contention', 'system_server'),
        'binder': ('IPCThreadState', 'binder transaction'),
        'shader': ('ShaderCompiler', 'pipeline cache'),
        'jit': ('JitCompiler', 'dex cache'),
        'gc': ('HeapTaskDaemon', 'dalvik heap'),
        'phase': ('UI_Measure', 'layout tree'),
    }
    # Application-level jank budgets for the realistic demonstration.  They
    # intentionally form a long tail and sum to about one real test batch,
    # rather than incorrectly assigning hundreds of janks to every app.
    realistic_target_janks = {
        '地图': 48, '社交': 34, '相册': 28, '文件管理': 23,
        '浏览器': 19, '游戏': 15, '视频': 12, '阅读器': 10,
        '商城': 6, '邮件': 3, '音乐': 2, '设置': 0,
    }
    realistic_baseline_janks = {
        '地图': 18, '社交': 14, '相册': 12, '文件管理': 10,
        '浏览器': 8, '游戏': 7, '视频': 6, '阅读器': 5,
        '商城': 4, '邮件': 3, '音乐': 2, '设置': 1,
    }

    @staticmethod
    def _spread_count(total, case_index, trial_count=3, operation_count=4):
        """Distribute an application/case budget without producing a grid."""
        result=[[0 for _ in range(operation_count)] for _ in range(trial_count)]
        slots=[(trial,step) for trial in range(trial_count) for step in range(operation_count)]
        slots.sort(key=lambda slot:(slot[0]*5+slot[1]*7+case_index*3)%(trial_count*operation_count))
        for index in range(total):
            trial,step=slots[index%len(slots)]
            result[trial][step]+=1
        return tuple(tuple(row) for row in result)

    def __init__(self, *, baseline=True, missing_trace=False, seed=731, profile='compact'):
        self.baseline, self.missing_trace = baseline, missing_trace
        if profile not in ('compact', 'realistic'):
            raise ValueError('unknown synthetic profile')
        self.profile = profile
        self.scenarios = self.realistic_scenarios if profile == 'realistic' else self.scenarios
        self._kind_by_case = {case: kind for _, case, kind in self.scenarios}
        self.calls = Counter()
        self.trace_opens = Counter()
        self.open_traces = set()
        self.tables, self.raw = {}, {}
        rng = random.Random(seed)
        trial_count = 3 if profile == 'realistic' else 2
        operation_names = ('进入页面', '浏览内容', '进入详情', '返回页面') if profile == 'realistic' else ('进入页面', '浏览内容')
        case_jank_budgets={}
        if profile == 'realistic':
            by_app={}
            for index,(app,_,kind) in enumerate(self.scenarios):
                by_app.setdefault(app,[]).append((index,kind))
            for side,budgets in (('target',self.realistic_target_janks),('baseline',self.realistic_baseline_janks)):
                for app,cases in by_app.items():
                    eligible=[index for index,kind in cases if side=='baseline' or kind!='control']
                    total=budgets[app]
                    if not eligible:
                        if total:
                            raise ValueError(f'no eligible {side} scenario for {app} jank budget')
                        continue
                    share,remainder=divmod(total,len(eligible))
                    for position,index in enumerate(eligible):
                        case_jank_budgets[(side,index)]=share+(position<remainder)
        for side in ('target', 'baseline'):
            operations, frames, jank, events = [], [], [], []
            for case_index, (app, case, kind) in enumerate(self.scenarios):
                for trial in range(trial_count):
                    for step, operation in enumerate(operation_names):
                        owner = dict(test_case_name=case, test_case_execution_id=f'执行{trial+1}',
                                     operation_id=f'{side}-{case_index}-{trial}-{step}')
                        if profile == 'realistic':
                            # Keep operations in a trial sequential; trials are
                            # independent streams and must not be analysed as
                            # one continuous timeline.
                            start = (trial*1800 + step*240 + 1)*1_000_000
                        else:
                            start = (trial*30+step*10+1)*1_000_000
                        if profile == 'realistic':
                            # About 100k frames per side across the catalogue;
                            # the values vary by app, operation and execution.
                            sizes = tuple(520 + ((case_index * 137 + s * 89) % 461)
                                          for s in range(4))
                            target_counts = self._spread_count(
                                case_jank_budgets.get(('target',case_index),0),case_index)
                            baseline_counts = self._spread_count(
                                case_jank_budgets.get(('baseline',case_index),0),case_index+17)
                        else:
                            sizes,target_counts,baseline_counts=self.workloads[kind]
                        frame_count=sizes[step]+trial*(case_index+1)
                        layout_rng=random.Random(seed+case_index*100+trial*10+step)
                        # A burst followed by occasional isolated slow frames.
                        pool=list(range(5,frame_count-2)); layout_rng.shuffle(pool)
                        target_count=target_counts[trial][step]
                        burst=list(range(4,4+max(1,target_count//2))) if target_count else []
                        target_slow=set((burst+[i for i in pool if i not in burst])[:target_count])
                        baseline_slow=set(pool[-baseline_counts[trial][step]:]) if baseline_counts[trial][step] else set()
                        # Independent timing noise, but a coherent event ->
                        # resume -> drawing sequence. Keep workload membership
                        # independent of timing so jitter cannot create causes.
                        timing_rng=random.Random(seed+case_index*1009+trial*101+step*17+
                                                 (50_003 if side=='target' else 90_001))
                        input_offset=timing_rng.randint(25_000,110_000)
                        resume_offset=input_offset+timing_rng.randint(35_000,95_000)
                        if side=='target' and kind!='control':
                            resume_offset+=timing_rng.randint(35_000,160_000)
                        pacing=timing_rng.uniform(.96,1.06)
                        offsets=[]; elapsed=resume_offset+timing_rng.randint(8_000,24_000)
                        for i in range(frame_count):
                            offsets.append(elapsed)
                            elapsed+=int(layout_rng.randint(170_000,235_000)*pacing)+timing_rng.randint(-6000,6000)
                        operation_us=elapsed+timing_rng.randint(150_000,240_000)
                        operations.append(dict(owner, operation_name=operation, operation_index=step,
                            operation_type='click' if step==0 else 'swipe',
                            operation_start_time_us=start, operation_duration_s=operation_us/1_000_000,
                            cur_page='首页' if step==0 else '内容页', next_page='内容页'))
                        input_type = 'click' if step in (0, 2) else 'swipe'
                        for offset, event_type in ((input_offset,input_type),(resume_offset,'resume'),
                                                   (operation_us-timing_rng.randint(25_000,70_000),'pause')):
                            events.append(dict(owner,thread_name=app,thread_id=100+case_index,
                                event_type=event_type,event_start_time_us=start+offset,
                                event_end_time_us=start+offset+(timing_rng.randint(90_000,210_000) if event_type=='swipe' else 0)))
                        for i in range(frame_count):
                            troubled = i in target_slow and side=='target' and kind!='control'
                            base_jank = i in baseline_slow and side=='baseline'
                            duration = rng.uniform(105,155) if troubled else rng.uniform(103,130) if base_jank else rng.uniform(17,31)
                            if kind=='control' and step==0:
                                duration=20+rng.uniform(-1,1)
                            running = duration-4 if kind!='blocking' else 7+rng.uniform(0,1)
                            sleeping = max(0,duration-running-3)
                            trace=f'{side}-trace-{case_index}-{trial}'
                            fid=f'{step}-{i}'
                            row=dict(owner,trace_id=trace,frame_id=fid,application_name=app,
                                process_name=app,thread_id=100+case_index,frame_start_time_us=start+offsets[i],
                                frame_duration_ms=round(duration,3),running_time_ms=round(running,3),
                                runnable_time_ms=2,sleep_time_ms=round(sleeping,3),
                                uninterruptible_sleep_time_ms=1,io_wait_time_ms=0,
                                mean_cpu_supply=(.55 if kind=='supply' and troubled else .72 if troubled else .9),
                                render_running_time_ms=3,render_runnable_time_ms=1,
                                is_display=i%13!=0)
                            frames.append(row)
                            if duration>100:
                                if profile == 'realistic':
                                    resource_name, resource_file = self.realistic_mechanisms.get(kind, ('FrameWorker','content.db'))
                                    io_count = (5 + step*2 + (i % 4)) if troubled else 1 + (i % 2)
                                    caller_us = (12000 + step*3500 + (i % 5)*700) if troubled else 2400 + (i % 3)*200
                                    load = (18 + step*8 + (i % 7)*2) if troubled else 6 + i % 3
                                    io_name = '/data/demo/' + resource_file
                                    caller_name = resource_name + '::execute'
                                    thread_name = resource_name
                                else:
                                    io_count = 7+step*3 if troubled else 2
                                    caller_us = 16000+step*6000 if troubled else 3000
                                    load = 22+step*15 if troubled else 8
                                    io_name, caller_name, thread_name = '/data/demo/content.db', 'filemap_fault', 'ContentWorker'
                                jank.append(dict(row,oss_cause='未知',priority=80 if side=='target' else 85,
                                    io_file_data=[dict(file_name=io_name,access_count=io_count)],
                                    caller_data=[dict(caller_name=caller_name,duration_us=caller_us)],
                                    high_load_thread_data=[dict(process_name='demo.service',process_id=800,thread_name=thread_name,thread_id=801,
                                        cgroup='background',priority=60 if side=='target' else 70,cpu_load=load)]))
                            # The compact fixture keeps every raw row for exhaustive
                            # contract tests.  The realistic profile keeps only
                            # rows likely to be queried as Trace evidence; ordinary
                            # frame facts are recovered from the raw frame table on
                            # demand, avoiding a second in-memory copy of 200k rows.
                            if profile == 'compact' or duration > 100:
                                self.raw[(side,trace,fid)] = (deepcopy(row),kind,troubled)
            self.tables[side] = dict(operations=pd.DataFrame(operations),frames=pd.DataFrame(frames),
                jank=pd.DataFrame(jank,columns=list(frames[0])+['oss_cause','priority','io_file_data','caller_data','high_load_thread_data']),events=pd.DataFrame(events))

    def convert_io_file_data(self, *, raw_value):
        return pd.DataFrame(raw_value,columns=['file_name','access_count'])

    def convert_caller_data(self, *, raw_value):
        return pd.DataFrame(raw_value,columns=['caller_name','duration_us'])

    def convert_high_load_threads(self, *, raw_value):
        return pd.DataFrame(raw_value,columns=['process_name','process_id','thread_name','thread_id','cgroup','priority','cpu_load'])

    def list_applications(self):
        return [dict(application_name=s[0]) for s in self.scenarios]

    def list_operations(self):
        return {s:self.tables[s]['operations'].copy() for s in ('target','baseline') if s=='target' or self.baseline}

    def _load(self,table,side,test_case_name,test_case_execution_ids):
        self.calls['load_'+table]+=1
        df=self.tables[side][table]
        return df[(df.test_case_name==test_case_name)&df.test_case_execution_id.isin(test_case_execution_ids)].copy()

    def load_frames(self,**kwargs): return self._load('frames',**kwargs)
    def load_jank_frames(self,**kwargs): return self._load('jank',**kwargs)
    def load_events(self,**kwargs): return self._load('events',**kwargs)

    def _facts(self,side,trace_id,frame_id):
        raw = self.raw.get((side,trace_id,frame_id))
        if raw is None:
            # Realistic-profile non-jank frames are not retained as duplicated
            # Python dicts.  This fallback is intentionally slow and only used
            # for an explicit evidence request, never for the macro scan.
            table = self.tables[side]['frames']
            selected = table[(table.trace_id == trace_id) & (table.frame_id == frame_id)]
            if selected.empty:
                raise KeyError((side, trace_id, frame_id))
            row = selected.iloc[0].to_dict()
            kind = self._kind_by_case[row['test_case_name']]
            troubled = side == 'target' and kind != 'control' and row['frame_duration_ms'] > 100
        else:
            row,kind,troubled=raw
        if self.missing_trace and kind=='blocking' and side=='target':
            raise OSError('Synthetic unavailable Trace; deliberately not an empty success')
        start=row['frame_start_time_us']; duration=row['frame_duration_ms']*1000
        def node(name,t,cost,children=()):
            return dict(function_name=name,start_time_us=t,duration_us=cost,
                        running_time_ms=cost/1000*(row['running_time_ms']/row['frame_duration_ms']),children=list(children))
        step,index=map(int,frame_id.split('-'))
        trial=int(row['test_case_execution_id'].replace('执行',''))-1
        count=1
        if kind=='repeated':
            # Repeatable heterogeneous work: ordinary frames may also call
            # twice; some slow frames have no repetition regression at all.
            count=1+int(index%3==0)
            if troubled:
                count+=(0,2,5,3,7,9,4)[(index+trial*3+step*2)%7]
        cost=(5200+step*650+(index%5)*220+trial*130) if kind=='repeated' else (
            (55000 if step==0 else 88000)+index%3*2000+trial*3000
            if troubled and kind=='expensive' else 9000)
        if self.profile == 'realistic':
            phase_names = {
                'binder': ('doFrame', 'IPCThreadState', 'binderCall'),
                'shader': ('prepareContent', 'ShaderCompiler', 'compileShader'),
                'jit': ('prepareContent', 'JitCompiler', 'compileMethod'),
                'gc': ('doFrame', 'HeapTaskDaemon', 'GC pause'),
                'phase': ('measure', 'UI_Measure', 'measureChild'),
                'io': ('layout', 'SQLiteConnection', 'query'),
                'priority': ('doFrame', 'BinderPool', 'waitForReply'),
                'supply': ('measure', 'CPU contention', 'measureChild'),
                'blocking': ('doFrame', 'TileWorker', 'waitForTile'),
            }
            root_name, phase_name, leaf_name = phase_names.get(kind, ('doFrame', 'prepareContent', 'prepareScene'))
            if kind in ('shader','jit','gc') and troubled:
                cost = 48000 + (index % 6) * 5500 + trial * 2500
            elif kind in ('io','binder','priority','blocking') and troubled:
                cost = 22000 + (index % 5) * 3500
            elif kind in ('phase','supply') and troubled:
                cost = 18000 + (index % 4) * 2500
            leaves=[node(leaf_name,start+1000+k*cost,cost) for k in range(count)]
            phase=node(phase_name,start+500,count*cost+1000,leaves)
            root=node(root_name,start,duration,[phase])
        else:
            leaves=[node('measureChild' if kind=='repeated' else 'decodeImage' if kind=='expensive' else 'prepareScene',
                         start+1000+k*cost,cost) for k in range(count)]
            phase=node('measure' if kind=='repeated' else 'prepareContent',start+500,count*cost+1000,leaves)
            root=node('doFrame',start,duration,[phase])
        if kind=='repeated' and troubled and count<=2:
            # A slow control for this particular hypothesis: the extra work
            # lives in content binding, not in repeated measure calls.
            remaining=max(0,duration-(count*cost+2500))
            root['children'].append(node('bindContent',start+count*cost+2000,remaining*.8))
        root['running_time_ms']=row['running_time_ms']
        wake=dict(thread_id=row['thread_id'],thread_name=row['process_name'],start_time_us=start,
                  end_time_us=start+duration, running_time_ms=row['running_time_ms'],
                  runnable_time_ms=row['runnable_time_ms'],sleep_time_ms=row['sleep_time_ms'],children=[])
        if kind in ('blocking','binder','priority','io'):
            wait=((90000 if step==0 else 55000)+index%4*1000+trial*2000) if troubled else (8000 if step==0 else 11000)
            owner={'blocking':'MapDataWorker','binder':'BinderService','priority':'BackgroundWorker','io':'StorageWorker'}[kind]
            upstream_ms=max(1.0,(wait/1000-4)*.18)
            upstream=dict(thread_id=902,thread_name=owner,start_time_us=start+3000,
                blocked_duration_us=upstream_ms*1000,running_time_ms=upstream_ms*.75,
                runnable_time_ms=upstream_ms*.15,sleep_time_ms=0,
                io_wait_time_ms=upstream_ms*.1 if kind=='io' else 0,children=[])
            wake['children']=[dict(thread_id=901,thread_name='TileWorker',start_time_us=start+2000,
                blocked_duration_us=wait,running_time_ms=4,runnable_time_ms=(wait/1000-4)*.8,
                sleep_time_ms=(wait/1000-4)*.2,children=[upstream])]
        return dict(trace_id=trace_id,frame_id=frame_id,
            main_thread=dict(thread_id=row['thread_id'],thread_name=row['process_name'],function_trees=[root]),
            render_thread=dict(thread_id=row['thread_id']+1000,thread_name='RenderThread',
                               function_trees=[node('drawFrame',start+duration-3000,3000)]),wakeup_trees=[wake])

    def extract_frame_facts_batch(self,*,side,trace_id,frame_ids):
        self.calls['extract_frame_facts_batch']+=1
        key=(side,trace_id)
        if key not in self.open_traces:
            self.open_traces.add(key); self.trace_opens[str(key)]+=1
        return [self._facts(side,trace_id,fid) for fid in frame_ids]

    def extract_frame_facts(self,*,side,trace_id,frame_id):
        return self.extract_frame_facts_batch(side=side,trace_id=trace_id,frame_ids=[frame_id])[0]

    def extract_thread_interval_facts(self,*,side,trace_id,thread_id,start_time_us,end_time_us):
        """Synthetic raw thread events, not prewritten findings or recommendations."""
        self.calls['extract_thread_interval_facts']+=1
        duration=end_time_us-start_time_us
        names=('prepareMapData','decodeMapTile') if thread_id==902 else ('prepareTile','buildTileIndex')
        roots=[]
        for name,offset,fraction in ((names[0],0,.6),(names[1],.6,.4)):
            roots.append(dict(function_name=name,start_time_us=start_time_us+duration*offset,
                duration_us=duration*fraction,running_time_ms=duration*fraction*.75/1000,
                children=[]))
        return dict(trace_id=trace_id,thread_id=thread_id,start_time_us=start_time_us,
                    end_time_us=end_time_us,function_trees=roots)

    def load_function_statistics(self,*,side,frames):
        self.calls['load_function_statistics']+=1
        rows=[]
        for key in frames:
            tree=self._facts(side,**key)
            totals={}
            def visit(n):
                entry=totals.setdefault(n['function_name'],[0,0,0])
                entry[0]+=1; entry[1]+=n['duration_us']/1000; entry[2]+=n['running_time_ms']
                for child in n['children']: visit(child)
            for thread in ('main_thread','render_thread'):
                for root in tree[thread]['function_trees']: visit(root)
            rows.extend(dict(key,function_name=name,call_count=v[0],total_time_ms=v[1],running_time_ms=v[2]) for name,v in totals.items())
        return pd.DataFrame(rows,columns=['trace_id','frame_id','function_name','call_count','total_time_ms','running_time_ms'])

    def load_blocking_thread_statistics(self,*,side,frames):
        self.calls['load_blocking_thread_statistics']+=1
        rows=[]
        for key in frames:
            for root in self._facts(side,**key)['wakeup_trees']:
                for n in root['children']:
                    rows.append(dict(key,thread_name=n['thread_name'],blocked_time_ms=n['blocked_duration_us']/1000,
                                     running_time_ms=n['running_time_ms'],runnable_time_ms=n['runnable_time_ms']))
        return pd.DataFrame(rows,columns=['trace_id','frame_id','thread_name','blocked_time_ms','running_time_ms','runnable_time_ms'])


def create_provider():
    return FullAnalysisProvider()
