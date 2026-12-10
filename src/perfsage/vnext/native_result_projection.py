"""Business envelopes for native conclusions; no Trace queries or analysis.

Native producers own ranges, causes, evidence validation and all statistical
values. This module binds their output to input rows and the existing report
schemas, and projects the Python workflow's audit graph.
"""
from . import ENGINE_VERSION, REPORT_VERSION
from ..native_unit import NativeUnitRejected


def _object(value, label):
    if not isinstance(value, dict):
        raise NativeUnitRejected(label+' must be an object')
    return value


def _required(value, fields, label):
    _object(value, label)
    missing=[key for key in fields if key not in value]
    if missing:
        raise NativeUnitRejected(label+' omitted calculation fields: '+', '.join(missing))


def _array(value, label):
    if not isinstance(value, list):
        raise NativeUnitRejected(label+' must be an array')
    return value


def trace_result(calculation, manifest):
    """Add version labels and an audit graph to complete native calculations."""
    _required(calculation, ('status','sources','metrics','findings','groups','formal_groups',
        'coverage','comparison_contract','ledgers','hypothesis_validation',
        'impact_attribution','grouping_coverage','decisions','optimizations'), 'native Trace result')
    if calculation['status'] not in ('succeeded','partial','failed','cancelled'):
        raise NativeUnitRejected('native Trace result has an invalid execution status')
    for field in ('sources','metrics','findings','groups','formal_groups','decisions','optimizations'):
        _array(calculation[field], 'native '+field)
    for field in ('coverage','comparison_contract','ledgers','hypothesis_validation','impact_attribution','grouping_coverage'):
        _object(calculation[field], 'native '+field)
    for row in calculation['decisions']:
        _required(row, ('id','action','outcome','reason'), 'native decision record')
    from .native_preview_projection import project_previews,PreviewRows
    result=project_previews(calculation)
    result.pop('completed_population_summary',None) # Internal batch counters/model delivery, not report data.
    for field, expected in (('engine',ENGINE_VERSION),('report_contract',REPORT_VERSION)):
        if field in result and result[field]!=expected:
            raise NativeUnitRejected('native result uses another '+field)
        result[field]=expected
    result['schema']='perfsage-vnext-analysis/1'
    result['run_id']=manifest['run_id']
    config=manifest['config']
    from .publication_metadata import source_collection_advice, native_limitations
    workflow_findings=(result['findings'].workflow_rows() if isinstance(result['findings'],PreviewRows)
                       else result['findings'])
    result['sources']=source_collection_advice(result['sources'])
    from .baseline_trace_links import save_source_operations
    save_source_operations(result['sources'],manifest)
    result['limitations']=native_limitations(result,config,findings=workflow_findings)
    # Pure workflow presentation: build consumes already-computed decisions,
    # groups and coverage. It cannot open facts or produce a new root cause.
    from .task_graph import build
    result['task_graph']=build(result['sources'], workflow_findings, result['decisions'],
        result['groups'], result['optimizations'], config.get('constraints'), result.get('codrax'),
        result.get('fragment_inventory'), result.get('io_conversion'),
        patterns=result.get('cross_frame_patterns'), representative_plan=result.get('representative_plan'),
        hypothesis_validation=result['hypothesis_validation'], impact_attribution=result['impact_attribution'],
        population_discovery=result.get('population_discovery'), deep_investigation_plan=result.get('deep_investigation_plan'),
        llm=result.get('llm'))
    return result


def _windows(calculations, input_rows, *, startup=False):
    """Restore the frozen Excel order without dropping failed/unknown rows."""
    inputs={}
    for row in input_rows:
        _required(row, ('row',), 'frozen window row')
        key=row['row']
        if type(key) is not int or key in inputs:
            raise NativeUnitRejected('frozen window row identity is invalid or duplicated')
        inputs[key]=row
    output={}
    for row in _array(calculations, 'native window calculations'):
        _object(row, 'native window calculation')
        supplied=row.get('window')
        key=supplied.get('row') if isinstance(supplied,dict) else row.get('row')
        if type(key) is not int or key not in inputs or key in output:
            raise NativeUnitRejected('native window calculation has another or duplicated row identity')
        if supplied is not None and supplied!=inputs[key]:
            raise NativeUnitRejected('native window calculation changed the frozen input row')
        _required(row, ('status',) if startup else ('status','conclusion'), 'native window calculation')
        statuses=(('matched','application_unresolved','skipped_invalid','failed','cancelled') if startup else
                  ('analyzed','outside_trace','failed','cancelled','invalid_trace','skipped_invalid'))
        if row['status'] not in statuses:
            raise NativeUnitRejected('native window calculation has an invalid status')
        view=dict(row, window=inputs[key])
        view.pop('row',None)
        if 'raw_trace_window' in view:
            raw=view['raw_trace_window']
            _required(raw,('schema','context_kind','start_ns','end_ns','tracks','relations'),
                'native raw Trace window')
            if raw['schema']!='native-frame-preview-facts/1' or raw['context_kind']!='requested_window_raw_facts':
                raise NativeUnitRejected('unsupported native raw Trace window contract')
            _array(raw['tracks'],'native raw Trace tracks')
            _array(raw['relations'],'native raw Trace relations')
        # Unknown/failed inputs must carry their native diagnosis. Defaults are
        # only optional display arrays, never causes, counts or coverage.
        for field in ('findings','details','observations','fence_markers'):
            if field in view:_array(view[field], 'native window '+field)
        output[key]=view
    if set(output)!=set(inputs):
        raise NativeUnitRejected('native window calculations do not cover every frozen input row')
    return [output[row['row']] for row in input_rows]


def mode_result(calculation, manifest, kind):
    """Wrap computed mode data; never choose a frame or aggregate samples."""
    _object(calculation, 'native mode result')
    result=dict(calculation)
    if kind=='fence-gap':
        if 'window_execution_status' in result:result['status']=result['window_execution_status']
        elif 'execution_status' in result:result['status']=result['execution_status']
        _required(result, ('status',), 'native Fence result')
        if result['status'] not in ('succeeded','partial','failed','cancelled','completed'):
            raise NativeUnitRejected('native Fence result has an invalid execution status')
        if 'windows' in result:
            computed=result['windows']
        elif 'window_calculations' in result:
            computed=result.pop('window_calculations')
        else:
            raise NativeUnitRejected('native Fence result omitted window calculations')
        result['windows']=_windows(computed, manifest.get('window_rows') or [])
        result['kind']=kind
    elif kind=='startup':
        computed=result.pop('startup_calculations',None)
        if computed is not None:
            for key,value in _object(computed,'native startup calculations').items():
                if key=='schema':
                    if value!='native-startup-calculations/1':
                        raise NativeUnitRejected('unsupported native startup calculation schema')
                    result['native_startup_schema']=value
                elif key=='status' and result.get('execution_status') is not None:
                    result[key]=value
                elif key in result and result[key]!=value:
                    raise NativeUnitRejected('conflicting native startup calculation field: '+key)
                else:result[key]=value
        _required(result, ('status','startups','applications','findings','errors','execution_summary'), 'native startup result')
        if result['status'] not in ('PASS','PARTIAL','FAIL','CANCELLED'):
            raise NativeUnitRejected('native startup result has an invalid execution status')
        for field in ('startups','applications','findings','errors'):
            _array(result[field], 'native startup '+field)
        summary=_object(result['execution_summary'], 'native startup execution summary')
        _required(summary, ('startup_count','finding_count','cache_hits'), 'native startup execution summary')
        if any(type(summary[key]) is not int or summary[key]<0 for key in ('startup_count','finding_count','cache_hits')):
            raise NativeUnitRejected('native startup execution summary has invalid counts')
        if 'windows' in result:
            result['windows']=_windows(result['windows'],manifest.get('window_rows') or [],startup=True)
        result['schema_version']='startup-preview-1'
        selected=manifest.get('config',{}).get('frame_platform')
        if selected in ('guest','auto'):
            result['selected_startup_platform']=selected
    else:
        raise ValueError('unsupported native result kind: '+kind)
    from .native_preview_projection import project_previews
    return project_previews(result)
