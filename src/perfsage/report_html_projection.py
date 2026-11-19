"""HTML consumer fields only; saved native cards are never modified here."""
import json

from .analysis.result_formatting import io_object_label
from .report_frame_evidence import compact_dense_marks, compact_dependency_io, merge_component_build
from .report_frame_info import frame_information


IO_FIELDS=frozenset(('file','file_path','path','dev','ino','ino_text','count',
    'impact_duration_ns','impact_ns','thread_id','thread_name','file_identity_kind'))
PROBLEM_FIELDS=frozenset(('label','key','mechanism','impact_ns'))
# report.js: conclusion identity/rank, text/search, lock groups, worker evidence,
# merged-source context, source links, competitors and saved IO traversal.
CAUSE_FIELDS=frozenset(('root_cause','root_cause_id','rank','lock_group',
    'root_cause_thread_id','thread_id','evidence','evidence_details','lock_events',
    'waiting_thread_id','investigation_detail','code_guidance','priority_competitors',
    'root_cause_scope','analysis_context','impact_duration_ms',
    'io_detail','io_objects','io_files','state_hypothesis','sleep_detail','merged_explanations','report_rank'))


def _io_entry(value,seen):
    if not isinstance(value,dict):return value
    result={key:item for key,item in value.items() if key in IO_FIELDS}
    label=(result.get('file') or result.get('file_path') or result.get('path')
           or io_object_label(result))
    if label is None:return result
    # Aliases may describe the same displayed file. Keep the original fields,
    # but compare identity, thread and measurements, never just the file name.
    identity={key:item for key,item in result.items() if key not in ('file','file_path','path')}
    identity['file']=label
    for alias in ('file_path','path'):
        if alias in result and result[alias]!=label:identity[alias]=result[alias]
    key=json.dumps(identity,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    if key in seen:return None
    seen.add(key)
    return result


def _io_list(values,seen):
    if not isinstance(values,list):return values
    result=[]
    for value in values:
        entry=_io_entry(value,seen)
        if entry is not None:result.append(entry)
    return result


def _cause(value,seen=None,*,state=False):
    if not isinstance(value,dict):return value
    if seen is None:seen=set()
    result={key:item for key,item in value.items() if key in CAUSE_FIELDS}
    if state and isinstance(result.get('evidence'),dict):
        result['evidence']={key:item for key,item in result['evidence'].items() if key!='io_files'}
    # Match savedIoObjects traversal: detail, other files, objects, state,
    # sleep root, merged sources. A separate conclusion gets a fresh set.
    detail=value.get('io_detail')
    if isinstance(detail,dict):
        projected=_io_entry(detail,seen) or {}
        others=_io_list(detail.get('other_files') or [],seen)
        if others:projected=dict(projected,other_files=others)
        if projected:result['io_detail']=projected
        else:result.pop('io_detail',None)
    if 'io_objects' in result:
        objects=_io_list(result['io_objects'],seen)
        if objects:result['io_objects']=objects
        else:result.pop('io_objects')
    # io_files is retained as an explicitly requested compact legacy list;
    # it is not one of savedIoObjects' visible sources.
    if 'io_files' in result:result['io_files']=_io_list(result['io_files'],set())
    if isinstance(value.get('state_hypothesis'),dict):
        result['state_hypothesis']=_cause(value['state_hypothesis'],seen,state=True)
    if isinstance(value.get('sleep_detail'),dict):
        sleep=value['sleep_detail']
        result['sleep_detail']=({'root_cause':_cause(sleep['root_cause'],seen)}
                                if 'root_cause' in sleep else {})
    if isinstance(value.get('merged_explanations'),list):
        result['merged_explanations']=[_cause(row,seen) for row in value['merged_explanations']]
    return result


def project_frame_fields(item):
    """Project one card for HTML, after conclusion formatting is complete."""
    if not isinstance(item,dict):return item
    result=dict(item)
    evidence = item.get('trace_evidence') or {}
    windows = evidence
    for side in ('target','baseline'):
        value=item.get(side)
        if not isinstance(value,dict):continue
        projected={key:entry for key,entry in value.items() if key not in ('frame_analysis','summary_context')}
        if isinstance(value.get('problem_causes'),list):
            projected['problem_causes']=[{key:entry for key,entry in row.items() if key in PROBLEM_FIELDS}
                if isinstance(row,dict) else row for row in value['problem_causes']]
        causes = value.get('analysis_results')
        window = evidence.get(side) if isinstance(evidence, dict) else None
        info = frame_information(value, window=window)
        if info:
            projected['frame_information'] = info
        if isinstance(window, dict):
            compact = window
            if isinstance(causes, list) and all(isinstance(row, dict) for row in causes):
                causes, compact = merge_component_build(causes, window, item.get('key_evidence') or ())
            compact = compact_dense_marks(compact)
            if isinstance(causes, list) and all(isinstance(row, dict) for row in causes):
                compact = compact_dependency_io(causes, compact)
            if compact is not window:
                if windows is evidence:
                    windows = dict(evidence)
                windows[side] = compact
        if isinstance(causes, list):
            projected['analysis_results']=[_cause(row) for row in causes]
        result[side]=projected
    if isinstance(item.get('difference_results'),list):
        result['difference_results']=[_cause(row) for row in item['difference_results']]
    if windows is not evidence:
        result['trace_evidence'] = windows
    return result
