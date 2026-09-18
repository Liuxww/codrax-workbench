"""Load one explicit case from existing providers; never fall back to demo data."""
import logging
from collections.abc import Mapping

LOGGER=logging.getLogger('perfsage.pipeline')


def _records(value,label):
    if hasattr(value,'columns') and hasattr(value,'to_dict'):
        value=value.astype(object).where(value.notna(),None).to_dict('records')
    if not isinstance(value,list) or any(not isinstance(r,Mapping) for r in value):
        raise ValueError(label+' must be a DataFrame or list of records; do not replace missing data with []')
    return [dict(r) for r in value]


def discover_live_cases(provider, *, app_name=None, test_scene_name=None):
    """Read only the lightweight catalog once, never the full frame tables."""
    catalog=provider.load_operation_catalog()
    grouped={}
    for side in ('target','baseline'):
        for row in _records(catalog.get(side,[]),side+'.operations'):
            app,case=row.get('app_name'),row.get('test_scene_name')
            if not isinstance(app,str) or not app or not isinstance(case,str) or not case:
                raise ValueError(side+'.operations requires app_name and test_scene_name')
            if app_name is not None and app!=app_name: continue
            if test_scene_name is not None and case!=test_scene_name: continue
            grouped.setdefault((app,case),{'target':[],'baseline':[]})[side].append(row)
    selected=[(app,case,rows) for (app,case),rows in sorted(grouped.items()) if rows['target']]
    if not selected: raise ValueError('no target cases in selected catalog scope')
    LOGGER.info('stage=live_case_input discovered_cases=%d',len(selected))
    return selected


def load_live_case(provider,app_name,test_scene_name,mode='difference',*,catalog=None):
    if mode not in ('difference','optimization'): raise ValueError('invalid mode')
    if catalog is None: catalog=provider.load_operation_catalog()
    selected={}
    sides=('target','baseline') if mode=='difference' else ('target',)
    for side in sides:
        selected[side]=[r for r in _records(catalog.get(side),side+'.operations')
                        if r.get('app_name')==app_name and r.get('test_scene_name')==test_scene_name]
        if not selected[side]: raise ValueError(side+' catalog has no operations for requested case')
        if any(r.get('test_scene_trial_id') is None for r in selected[side]):
            raise ValueError(side+'.operations missing test_scene_trial_id')
    trials={side:sorted({r['test_scene_trial_id'] for r in rows},key=str) for side,rows in selected.items()}
    raw=provider.load_test_case_batch(app_name=app_name,test_scene_name=test_scene_name,
        target_trial_ids=trials['target'],baseline_trial_ids=trials.get('baseline',[]))
    context={'schema_version':'operation_context/0.1','analysis':{'pipeline_type':'android_app'},'baseline':{}}
    for side in sides:
        payload=raw.get(side)
        if not isinstance(payload,Mapping): raise ValueError('missing '+side+' batch')
        context[side]={'operations':selected[side]}
        for table in ('frames','jank_frames','events','trace_metadata'):
            if table not in payload: raise ValueError(side+'.'+table+' missing; confirm actual source instead of supplying empty data')
            rows=_records(payload[table],side+'.'+table)
            if table!='trace_metadata':
                received=len(rows)
                retained=[]
                for index,row in enumerate(rows):
                    for field in ('app_name','test_scene_name','test_scene_trial_id'):
                        if row.get(field) is None or str(row[field]).strip()=='':
                            raise ValueError('%s.%s[%d].%s missing; cannot determine ownership' % (side,table,index,field))
                    if row['app_name']==app_name and row['test_scene_name']==test_scene_name and row['test_scene_trial_id'] in trials[side]:
                        retained.append(row)
                rows=retained
                LOGGER.info('stage=live_case_scope side=%s table=%s received=%d retained=%d excluded=%d',
                            side,table,received,len(rows),received-len(rows))
            context[side][table]=rows
            LOGGER.info('stage=live_case_input side=%s table=%s rows=%d',side,table,len(rows))
        if not context[side]['frames']: raise ValueError(side+'.frames is empty; cannot analyze requested case')
    return context
