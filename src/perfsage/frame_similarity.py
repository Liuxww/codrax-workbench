"""IDF cosine, weighted sequence distance and order-preserving partial matching."""
from collections import Counter
from math import exp, log, sqrt
from statistics import median

COEFFICIENTS=dict(main=.2,render=.3,main_context=.15,render_context=.1,sequence=.15,event_sequence=.15,position=.2,interaction=.15,lifecycle=.05,time=.1,animation_context=.05)


def prepare(frames, history):
    documents = []
    for f in frames:
        views = {}
        for role, prefix in (('main',''), ('render','_render')):
            field = '_behavior_profile' if not prefix else prefix+'_behavior_profile'
            anchors = f.get(prefix+'_behavior_anchors' if prefix else '_behavior_anchors', ())
            evidence = f.get(prefix+'_behavior_anchor_evidence' if prefix else '_behavior_anchor_evidence', ())
            profile = f.get(field)
            # Keep actual observed order; synthetic adapters may only have offsets.
            ordered = [(e['name'], e['start_ns']) for e in evidence]
            if not ordered:
                ordered = [(n,-offset) for n,offset in anchors]
            views[role] = (set(profile or {}), dict(anchors), ordered, profile is not None)
        documents.append(views)
    weights = {}
    for role in ('main','render'):
        population_size=sum(v[role][3] or bool(v[role][1]) for v in documents)
        counts = Counter(n for v in documents for n in v[role][0] | set(v[role][1]))
        for name,count in counts.items():
            local = log((population_size+1)/(count+1))
            if population_size<8:
                local=max(local,log(2)/sqrt(max(1,population_size)))
            app = str(frames[0].get('app_name') or frames[0].get('process_name') or '') if frames else ''
            old = history.get((app,role),{})
            historical = log((old.get('',0)+1)/(old.get(name,0)+1)) if old.get('',0)>=32 else local
            weights[(role,name)] = max(0,min(local,historical))
        # Identical frame-presence columns are redundant evidence, not extra votes.
        signatures={}
        for index,v in enumerate(documents):
            for name in v[role][0] | set(v[role][1]):
                signatures[name]=signatures.get(name,0) | (1 << index)
        multiplicities=Counter(signatures.values())
        for name,signature in signatures.items():
            weights[(role,name)]/=sqrt(multiplicities[signature])
    if frames and all(frame.get('_exact_operation_population') for frame in frames):
        from .operation_frame_matching import marker_weights
        weights=marker_weights(weights,frames)
    prepared = []
    for f,views in zip(frames,documents):
        vectors = {}
        sequence = []
        for role,(names,anchors,ordered,observed) in views.items():
            vectors[role] = {n:weights[(role,n)] for n in names if weights[(role,n)]>0}
            vectors[role+'_context'] = {n:weights[(role,n)]*exp(-abs(offset)/100000) for n,offset in anchors.items() if weights[(role,n)]>0}
            selected = sorted(ordered,key=lambda e:(-weights.get((role,e[0]),0), e[1]))[:48]
            sequence.extend(((role,n),t) for n,t in selected if weights.get((role,n),0)>0)
        prepared.append(dict(frame=f,vectors=vectors,sequence=[n for n,t in sorted(sequence,key=lambda e:e[1])]))
    return prepared, weights


def cosine(a,b):
    denominator = sqrt(sum(v*v for v in a.values())*sum(v*v for v in b.values()))
    return sum(v*b.get(n,0) for n,v in a.items())/denominator if denominator else None


def sequence_similarity(a,b,weights):
    """Weighted insertion/deletion distance via maximum-weight common subsequence."""
    total = sum(weights[n] for n in a)+sum(weights[n] for n in b)
    if not total: return None
    from .sequence_kernel import weighted_lcs
    measured=weighted_lcs(a,b,weights)
    if measured is not None:return 2*measured/total
    previous = [0.]*(len(b)+1)
    for n in a:
        current = [0.]
        for j,m in enumerate(b):
            current.append(max(previous[j+1],current[-1],previous[j]+weights[n] if n==m else 0))
        previous = current
    return 2*previous[-1]/total


def time_scale(target,baseline,weights):
    def occurrences(rows):
        result = {}
        for r in rows:
            for n,offset in r['frame'].get('_behavior_anchors',()):
                if weights.get(('main',n),0)>0:
                    result.setdefault(n,set()).add(round(r['frame'].get('_operation_offset_us',0)-offset))
        return {n:next(iter(v)) for n,v in result.items() if len(v)==1}
    a,b=occurrences(target),occurrences(baseline)
    differences=[a[n]-b[n] for n in a.keys() & b.keys()]
    if len(differences)<3: return 100000., 'default_100ms'
    center=median(differences)
    return max(16667.,min(150000.,1.4826*median(abs(d-center) for d in differences))), 'anchor_MAD'


def similarity(a,b,weights,sigma):
    af,bf=a['frame'],b['frame']
    for field in ('_lifecycle_anchor',):
        av,bv=af.get(field),bf.get(field)
        if av and bv and av[0]!=bv[0]: return None
    ap,bp=af.get('_behavior_profile') or {},bf.get('_behavior_profile') or {}
    drawing=lambda p:any(n in p for n in ('draw','layout','measure','traversal','RV OnLayout'))
    if drawing(ap) and bp and not drawing(bp): return None
    delta=abs(af.get('_matching_offset_us',af.get('_operation_offset_us',0))-bf.get('_matching_offset_us',bf.get('_operation_offset_us',0)))
    if delta>max(300000,3*sigma) and not af.get('_matching_has_shared_anchors'): return None
    components={}
    from .frame_animation_context import animation_similarity
    animation = animation_similarity(af,bf)
    if animation is not None:
        components['animation_context']=animation
    if af.get('_lifecycle_anchor') and af.get('_lifecycle_anchor')==bf.get('_lifecycle_anchor'):
        components['lifecycle']=1.
    interaction_a,interaction_b=af.get('_interaction_v2'),bf.get('_interaction_v2')
    if interaction_a and interaction_b:
        if interaction_a['anchor']!=interaction_b['anchor']:return None
        gap=interaction_a['offset_us']-interaction_b['offset_us']
        components['interaction']=exp(-gap*gap/(2*sigma*sigma))
    for role in ('main','render'):
        value=cosine(a['vectors'][role],b['vectors'][role])
        if value is not None: components[role]=value
        value=cosine(a['vectors'][role+'_context'],b['vectors'][role+'_context'])
        if value is not None: components[role+'_context']=value
    sequence=sequence_similarity(a['sequence'],b['sequence'],weights)
    if sequence is not None: components['sequence']=sequence
    if a.get('event_sequence') and b.get('event_sequence'):
        components['event_sequence']=sequence_similarity(a['event_sequence'],b['event_sequence'],weights)
    anchor_a=dict(af.get('_behavior_anchors',()));anchor_b=dict(bf.get('_behavior_anchors',()))
    shared_anchors=anchor_a.keys() & anchor_b.keys()
    denominator=sum(weights.get(('main',n),0) for n in shared_anchors)
    if denominator:
        components['position']=sum(weights.get(('main',n),0)*exp(-(anchor_a[n]-anchor_b[n])**2/(2*16667**2)) for n in shared_anchors)/denominator
    if not any(k != 'animation_context' for k in components): return None
    components['time']=exp(-delta*delta/(2*sigma*sigma))
    coefficients=COEFFICIENTS
    score=sum(coefficients[k]*v for k,v in components.items())/sum(coefficients[k] for k in components)
    shared=sorted(((weights[n],n[1]) for n in set(a['sequence']) & set(b['sequence'])),reverse=True)
    reasons=['相似度 %.3f（非准确率）；操作相对时间差 %.2f ms'%(score,delta/1000)]
    if shared: reasons.append('双侧局部共有点位：'+'、'.join(n for _,n in shared[:4]))
    if interaction_a and interaction_b: reasons.append('同类型同序号交互：相对事件时间高斯相似度 %.3f'%components['interaction'])
    if 'lifecycle' in components:reasons.append('生命周期阶段及顺序一致，操作相对时间辅助定位')
    if animation is not None:
        reasons.append('双侧同场景、包、页面及次序的 S/F 动效区间：相位相似度 %.3f，仅辅助，不确认同一业务动效'%animation)
    return score,reasons,components


def ordered_pairs(scores,minimum=.45,secondary=None):
    """Maximum total excess similarity, free gaps, no duplicate/crossing pairs."""
    from .sequence_kernel import ordered_pairs as numeric_pairs
    measured=numeric_pairs(scores,minimum,secondary)
    if measured is not None:return measured
    n=len(scores);m=len(scores[0]) if n else 0
    previous=[(0.,0.)]*(m+1); directions=[]
    for row in scores:
        i=len(directions)
        current=[(0.,0.)];steps=bytearray(m+1)
        for j,value in enumerate(row,1):
            up,left=previous[j],current[-1]
            options=[(left,1),(up,0)]
            if value is not None and value>=minimum:
                gain=(previous[j-1][0]+value-minimum,previous[j-1][1]+(secondary[i][j-1] if secondary else 0))
                options.append((gain,2))
            best,step=max(options,key=lambda item:item[0])
            current.append(best);steps[j]=step
        previous=current;directions.append(steps)
    i,j=n,m;pairs=[]
    while i and j:
        step=directions[i-1][j]
        if step==2: pairs.append((i-1,j-1));i-=1;j-=1
        elif step==1:j-=1
        else:i-=1
    return list(reversed(pairs))
