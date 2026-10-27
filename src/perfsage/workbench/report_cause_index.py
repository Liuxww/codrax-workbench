"""Offline saved-cause projection and SQLite selection; no Trace or causal inference."""
import json
import math
import re

CAPABILITY='saved-cause-impact/1'
BINDING_CAPABILITY='cause-event-bindings/1'
CAUSE_BASE=2_000_000_000


def initialize(db):
    db.execute('CREATE TABLE causes(frame_ordinal INTEGER,cause_key TEXT,title TEXT,label TEXT,mechanism TEXT,'
               'impact_ns INTEGER,excerpt_ordinal INTEGER,PRIMARY KEY(frame_ordinal,cause_key))')
    db.execute('CREATE INDEX causes_lookup ON causes(cause_key,impact_ns DESC,frame_ordinal)')
    db.execute('CREATE UNIQUE INDEX causes_excerpt ON causes(excerpt_ordinal)')
    db.execute('CREATE TABLE cause_aliases(name TEXT,cause_key TEXT,PRIMARY KEY(name,cause_key))')
    db.execute('CREATE TABLE cause_bindings(frame_ordinal INTEGER,cause_key TEXT,roots TEXT,incomplete INTEGER,PRIMARY KEY(frame_ordinal,cause_key))')


def saved_causes(finding):
    from ..analysis.results import _display_hypothesis,_hypothesis_title
    from ..analysis.mechanisms import mechanism_label
    from ..report_cause_identity import cause_cluster_key
    primary=_display_hypothesis(finding)
    rows=[dict(primary,root_cause=_hypothesis_title(primary))] if primary else []
    rows+=list(finding.get('native_frame_explanations') or [])
    for cause in rows:
        if not isinstance(cause,dict):continue
        title=cause.get('root_cause') or cause.get('cause')
        if not isinstance(title,str) or not title:continue
        mechanism=cause.get('root_cause_id') or cause.get('mechanism') or ''
        label=mechanism_label(mechanism) or title
        key='mechanism:'+mechanism if mechanism_label(mechanism) else 'title:'+cause_cluster_key(title)
        impact=cause.get('impact_duration_ns')
        if not (type(impact) is int and 0<=impact<2**63):
            ms=cause.get('impact_duration_ms')
            impact=round(ms*1e6) if type(ms) in (int,float) and math.isfinite(ms) and 0<=ms<2**63/1e6 else None
        roots=[]
        markers=cause.get('trace_markers') or []
        markers=markers if isinstance(markers,list) else []
        for marker in markers[:32]:
            if not isinstance(marker,dict):continue
            start,end,tid=marker.get('start_ns'),marker.get('end_ns'),marker.get('thread_id')
            if 'source_function_ref' in marker:
                ref=marker['source_function_ref']
                if (not isinstance(ref,dict) or ref.get('schema')!='native-work-function-ref/1'
                        or ref.get('field')!='native_frame_work_facts.functions' or ref.get('source_id')!=finding.get('source_id')
                        or ref.get('thread_id')!=tid or type(ref.get('id')) is not int):continue
                facts=finding.get('native_frame_work_facts') or {}
                functions=facts.get('functions') or [] if isinstance(facts,dict) else []
                saved=[row for row in functions if isinstance(row,dict) and row.get('id')==ref['id'] and row.get('thread_id')==tid]
                if len(saved)!=1 or saved[0].get('start_ns')!=start or saved[0].get('end_ns')!=end:continue
            if (type(start) is int and type(end) is int and 0<=start<end<2**63 and type(tid) is int and tid>0
                    and marker.get('source_id',finding.get('source_id'))==finding.get('source_id')):
                roots.append(dict(start_ns=str(start),end_ns=str(end),thread_id=tid,name=str(marker.get('name',''))[:512]))
        yield dict(cause_key=key,title=title,label=label,mechanism=mechanism,impact_ns=impact,event_roots=roots,roots_incomplete=len(roots)!=len(markers),
                   evidence=cause['evidence'][:800] if isinstance(cause.get('evidence'),str) else None,
                   status=cause.get('status'),impact_admission=cause.get('impact_admission'))


def add(db,frame_ordinal,finding,collect):
    from ..report_cause_identity import cause_cluster_key
    for cause in saved_causes(finding):
        for name in (cause['title'],cause['label'],cause['mechanism']):
            if name:db.execute('INSERT OR IGNORE INTO cause_aliases VALUES(?,?)',(cause_cluster_key(name),cause['cause_key']))
        previous=db.execute('SELECT impact_ns,excerpt_ordinal FROM causes WHERE frame_ordinal=? AND cause_key=?',
                            (frame_ordinal,cause['cause_key'])).fetchone()
        if previous and (cause['impact_ns'] is None or previous[0] is not None and previous[0]>=cause['impact_ns']):continue
        ordinal=previous[1] if previous else db.execute('SELECT coalesce(max(excerpt_ordinal),?-1)+1 FROM causes',(CAUSE_BASE,)).fetchone()[0]
        db.execute('INSERT OR REPLACE INTO cause_bindings VALUES(?,?,?,?)',(frame_ordinal,cause['cause_key'],json.dumps(cause['event_roots']),int(cause['roots_incomplete'])))
        text=json.dumps(dict(observation_id=finding['observation_id'],saved_cause={k:v for k,v in cause.items() if k!='event_roots'}),ensure_ascii=False,separators=(',',':'))
        text=re.sub(r'https?://\S+|[A-Za-z]:[\\/]\S+|(?:/[^\s/]+){2,}','[路径省略]',text)
        # Repeated representations of one mechanism are not summed.
        db.execute('INSERT OR REPLACE INTO causes VALUES(?,?,?,?,?,?,?)',(frame_ordinal,cause['cause_key'],
            cause['title'],cause['label'],cause['mechanism'],cause['impact_ns'],ordinal))
        if previous:
            db.execute('DELETE FROM entries WHERE ordinal=?',(ordinal,))
            # FTS contentless rows need no replacement: ranking is not used to
            # select a cause. Keep the original alias terms for this ordinal.
            db.execute('INSERT INTO entries(ordinal,text,anchor) VALUES(?,?,?)',(ordinal,text[:1600],''))
        else:
            collect(ordinal,text,'')


def select(db,selector,question,clauses,arguments,*,automatic):
    """Match one named cause, then rank its saved frame impacts across the index."""
    def matches(text):
        from ..report_cause_identity import cause_cluster_key
        text=cause_cluster_key(text)
        exact=db.execute('SELECT DISTINCT cause_key FROM cause_aliases WHERE name=? LIMIT 3',(text,)).fetchall()
        if exact:return exact
        contained=db.execute('SELECT DISTINCT cause_key FROM cause_aliases WHERE length(name)>1 AND instr(?,name)>0 LIMIT 3',(text,)).fetchall()
        if contained:return contained
        # A slash-separated saved label names equivalent components. Resolve
        # against existing aliases so historical indexes need no rebuilding.
        keys=set()
        for name,key in db.execute("SELECT name,cause_key FROM cause_aliases WHERE instr(name,'/')>0 OR instr(name,'／')>0"):
            if any(len(part.strip())>1 and part.strip() in text for part in re.split(r'[/／]',name)):
                keys.add(key)
                if len(keys)>=3:break
        return [(key,) for key in sorted(keys)]
    keys=matches(selector)
    referring=bool(re.search(r'(?:这(?:个|条)|该|上述).{0,3}(?:根因|原因)',selector))
    correction=bool(re.search(r'改|换|不是|不对|[“"]',selector))
    if not keys and referring and not correction and question.endswith(selector) and question!=selector:keys=matches(question)
    if len(keys)!=1:
        return dict(status='clarification_required' if keys else 'not_found',excerpts=[],
                    message='请指定一条根因名称或vsync ID；本轮未启动MCP。'),None
    where=' AND '.join([*clauses,'c.cause_key=?'])
    params=[*arguments,keys[0][0]]
    join=' FROM entries e JOIN causes c ON c.frame_ordinal=e.ordinal WHERE '+where
    count,unknown=db.execute('SELECT count(*),sum(c.impact_ns IS NULL)'+join,params).fetchone()
    if not count:return dict(status='not_found',excerpts=[],message='当前范围未记录该根因关联帧；未启动MCP。'),None
    if automatic:
        selected=db.execute('SELECT e.ordinal,c.impact_ns,c.label,c.title,c.excerpt_ordinal'+join+
            ' AND c.impact_ns IS NOT NULL ORDER BY c.impact_ns DESC,e.source_id,e.side,e.start_ns,e.observation_id,e.ordinal LIMIT 1',params).fetchone()
        if selected is None:
            return dict(status='clarification_required',excerpts=[],message='该根因的帧影响时长均未保存，无法选择最大影响帧；请指定vsync ID。'),None
        ties=db.execute('SELECT count(*)'+join+' AND c.impact_ns=?',params+[selected[1]]).fetchone()[0]
        return dict(cause_key=keys[0][0],cause=selected[2],cause_title=selected[3],method='max_saved_cause_impact',candidate_count=count,
                    unknown_impact_count=unknown or 0,impact_ns=selected[1],ties=ties),[selected[0]]
    return dict(cause_key=keys[0][0],cause=db.execute('SELECT label FROM causes WHERE cause_key=? LIMIT 1',keys[0]).fetchone()[0],
                method='explicit_frame',candidate_count=count),None
