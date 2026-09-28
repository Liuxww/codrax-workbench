"""Local problem archive and conservative replay of explicit historical predicates.

Identity is content based, never inferred from a case name or wall-clock order.
Only measured call/wait phenomena have executable predicates in this revision.
"""
import json
import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .analysis_state import fingerprint
from .feature_verification import operation_identity
from .problem_impact import estimate_impact

LOGGER = logging.getLogger('perfsage.pipeline')
VERSION = 1


def snapshot_id(snapshot):
    # Ignore table ordering but include every supplied fact. A cache miss is safer
    # than reusing a different dataset with the same app/case/operation labels.
    tables = {}
    for name in ('frames', 'jank_frames', 'operations', 'events'):
        rows = snapshot.get(name, [])
        rows = rows.to_dict('records') if hasattr(rows, 'to_dict') else rows
        tables[name] = sorted(fingerprint(row) for row in rows)
    return fingerprint(['problem_history_source_v1', tables])


class ProblemHistory:
    def __init__(self, path, selected_ids=()):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.selected_ids = list(dict.fromkeys(selected_ids))
        with self._connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS problem_archive '
                       '(archive_id TEXT PRIMARY KEY, source_id TEXT NOT NULL, payload TEXT NOT NULL)')
            db.execute('CREATE INDEX IF NOT EXISTS problem_archive_source ON problem_archive(source_id)')
        # An explicit typo must not silently become "no historical problems".
        for key in self.selected_ids:
            if not self._read('archive_id', key):
                raise ValueError('historical problem archive not found: '+key)

    @contextmanager
    def _connect(self):
        db=sqlite3.connect(str(self.path), timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    def _read(self, column, key):
        with self._connect() as db:
            return [json.loads(row[0]) for row in db.execute(
                'SELECT payload FROM problem_archive WHERE '+column+'=? ORDER BY archive_id', (key,))]

    def prepare(self, context):
        sources = {}
        for key in self.selected_ids:
            for archive in self._read('archive_id', key):
                sources[archive['archive_id']] = dict(archive, selected_by='manual')
        baseline = context.get('baseline', {})
        if baseline.get('frames'):
            for archive in self._read('source_id', snapshot_id(baseline)):
                sources.setdefault(archive['archive_id'], dict(archive, selected_by='baseline_exact_content'))
        return dict(source_id=snapshot_id(context['target']), archives=list(sources.values()))

    def unvisited(self, scopes):
        """Explicitly selected history outside this run must not silently disappear."""
        seen={fingerprint(s) for s in scopes}
        output=[]
        for key in self.selected_ids:
            for archive in self._read('archive_id',key):
                if fingerprint(archive['scope']) not in seen:
                    output.extend(dict(archive_id=key,title=p['title'],status='unknown',
                        reason='本次未成功分析该历史问题所属的应用和用例',scope=archive['scope'])
                        for p in archive['problems'])
        return output

    @staticmethod
    def _values(reader, data, side, key, fact_type):
        fact = reader._query(side, key, fact_type, data)
        if fact.get('status') not in ('available', 'empty'):
            return {}, False
        values = {fingerprint(list(sig)): value for sig, value in reader._features(fact).items()}
        return values, bool(fact.get('complete'))

    def _archive_problem(self, problem, data, reader, mode):
        item = dict(problem_id=problem['problem_id'], title=problem.get('title',''),
                    result_type=problem.get('result_type','phenomenon'), scope=problem.get('scope',{}),
                    historical_affected_frames=problem.get('impact',{}).get('affected_frames'),
                    predicate=None, unavailable_reason='历史结论没有可执行的特征判据')
        evidence = problem.get('evidence', [])
        if problem.get('analysis_deferred'):
            item['unavailable_reason'] = '该分支暂未深入分析，不作为历史问题判据'
            return item
        if not evidence or item['result_type'] != 'phenomenon':
            return item
        signatures = {fingerprint(e.get('signature')) for e in evidence}
        sig = evidence[0].get('signature')
        origin = data['target_by_key'].get(evidence[0].get('frame_key'))
        if len(signatures)!=1 or not origin or not isinstance(sig,(list,tuple)) or not sig or sig[0] not in ('call','wait'):
            return item
        op = operation_identity(origin)
        if not op[3] or any(t in op[3].lower() for t in ('unknown','unmatched','待调整')):
            return item
        kind = 'frame_call_tree' if sig[0]=='call' else 'frame_wakeup_tree'
        if problem.get('evidence_basis')=='target_feature':
            mode='optimization'
        predicate = dict(signature=sig, operation=list(op), fact_type=kind, mode=mode)
        if mode=='difference':
            refs=[]
            for e in evidence:
                match=data['matches'].get(e['frame_key'])
                if not match: return item
                values, complete=self._values(reader,data,'baseline',match['baseline_frame_key'],kind)
                if not complete: return item
                refs.append(values.get(fingerprint(sig),(0,0))[0])
            predicate.update(reference_min_us=min(refs),reference_max_us=max(refs),delta_us=100)
        else:
            predicate.update(min_duration_us=1000 if sig[0]=='call' else 2000,
                             min_count=3 if sig[0]=='call' else 0)
            if problem.get('evidence_basis')=='target_feature' and sig[0]=='call':
                predicate['single_call_min_duration_us']=16667
        item.update(predicate=predicate,unavailable_reason=None)
        return item

    def finish(self, token, context, data, reader, result):
        tracking=[]
        for archive in token['archives']:
            if archive.get('scope') != data['scope']:
                continue
            for old in archive['problems']:
                row=dict(archive_id=archive['archive_id'], selected_by=archive['selected_by'],
                    historical_problem_id=old['problem_id'], title=old['title'],
                    result_type=old['result_type'], historical_affected_frames=old['historical_affected_frames'],
                    status='unknown',reason=old.get('unavailable_reason'),
                    impact=estimate_impact([],[]),hit_frame_keys=[],negative_frame_keys=[],unknown_frame_keys=[])
                predicate=old.get('predicate') if archive.get('version')==VERSION else None
                if predicate:
                    signature=predicate['signature']
                    subject=' → '.join(signature[2]) if signature[0]=='call' else signature[1]+'等待'+signature[2]
                    action=('核查 '+subject+' 在本次命中帧中的调用输入与结果使用位置，再确认能否复用计算结果。'
                            if signature[0]=='call' else
                            '核查 '+subject+' 的具体任务和返回值使用位置，确认帧提交是否必须等待该任务完成。')
                    frames={k:r for k,r in data['target_by_key'].items()
                            if list(operation_identity(r))==predicate['operation']}
                    candidates=sorted(set(frames) & set(data['target_jank_keys']))
                    hits,negative,unknown=[],[],[]
                    measurements=[]
                    for key in candidates:
                        values,complete=self._values(reader,data,'target',key,predicate['fact_type'])
                        value,count=values.get(fingerprint(predicate['signature']),(0,0))
                        if not complete:
                            unknown.append(key); continue
                        if predicate['mode']=='difference':
                            hit=value >= predicate['reference_max_us']+predicate['delta_us']
                            absent=value < predicate['reference_min_us']+predicate['delta_us']
                        else:
                            hit=(value>=predicate['min_duration_us'] and count>=predicate['min_count']) or (
                                'single_call_min_duration_us' in predicate and value>=predicate['single_call_min_duration_us'])
                            absent=not hit
                        (hits if hit else negative if absent else unknown).append(key)
                        measurements.append(dict(frame_key=key,value_us=value,count=count))
                    # Normal frames are intentionally not deep-extracted; no claim
                    # that a feature disappeared everywhere follows from jank-only replay.
                    row.update(status='present' if hits else 'unknown' if unknown or not candidates else 'not_observed',
                        reason=('已命中同一历史特征判据；不等于确认相同根因' if hits else
                                '当前缺少同语义操作或可深查丢帧' if not candidates else
                                '取证不完整或处于历史参照值的不确定区间' if unknown else
                                '对应操作的丢帧均已核查，本次未检出；不代表所有普通帧均无此特征'),
                        hit_frame_keys=hits,negative_frame_keys=negative,unknown_frame_keys=unknown,
                        light_only_frame_count=len(frames)-len(candidates),candidate_frame_count=len(candidates),
                        scope=old['scope'],predicate=predicate,measurements=measurements,
                        impact=estimate_impact(hits,[]),
                        action=action if hits else None)
                else:
                    current=next((p for p in result.get('problems',[])
                                  if p.get('problem_id')==old.get('problem_id')),None)
                    if current is not None:
                        keys=list((current.get('impact') or {}).get('affected_frame_keys') or [])
                        row.update(status='present',reason='本次分析再次生成同一稳定问题标识',
                            hit_frame_keys=keys,scope=current.get('scope',old['scope']),
                            impact=current.get('impact') or estimate_impact(keys,[]))
                tracking.append(row)
                LOGGER.info('stage=history_problem_recheck archive_id=%s problem_id=%s status=%s hits=%d unknown=%d',
                            row['archive_id'],old['problem_id'],row['status'],len(row['hit_frame_keys']),len(row['unknown_frame_keys']))
        payload=dict(version=VERSION,source_id=token['source_id'],scope=data['scope'],
                     problems=[self._archive_problem(p,data,reader,result['mode']) for p in result['problems']])
        key=fingerprint(payload)
        payload['archive_id']=key
        with self._connect() as db:
            db.execute('INSERT OR IGNORE INTO problem_archive VALUES (?,?,?)',
                       (key,token['source_id'],json.dumps(payload,ensure_ascii=False)))
        LOGGER.info('stage=problem_history status=saved archive_id=%s checked_problems=%d',key,len(tracking))
        return dict(archive_id=key,tracking=tracking,
                    selected_archive_ids=[a['archive_id'] for a in token['archives']],
                    boundary='同语义操作的目标丢帧；普通帧仅轻量扫描。收益无可靠关键路径归因时不估算。')
