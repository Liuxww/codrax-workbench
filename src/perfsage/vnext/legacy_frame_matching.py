"""Schema adapter from vNext observations to the frame-level matcher.

This module deliberately contains no scoring or alignment policy.  Candidate
sequences are passed to :class:`InteractionFrameMatcher`, which remains the
single implementation of frame similarity and monotone alignment.
"""
from collections import Counter, defaultdict
from bisect import bisect_left, insort
from pathlib import Path
import re

from perfsage.analysis_intervals import locate_frames
from perfsage.diagnosis_orchestrator import _frame_key
from perfsage.interaction_alignment import InteractionFrameMatcher
from perfsage.progressive_facts import canonicalize_dynamic_name
from perfsage.trace_events import extract as extract_trace_events
from perfsage.vnext.contracts import stable_id
from perfsage.aosp_frame_identity import DO_FRAME


FTRACE_LINE_TIME = re.compile(rb"\s(\d+\.\d{3,9}):\s+[^\s:]+:")
EVENT_KINDS = frozenset(("click", "swipe", "gesture", "bind", "start", "resume", "pause", "stop", "navigation", "window_focus"))
LIFECYCLE_KINDS = frozenset(("bind", "start", "resume", "pause", "stop"))


def _reference_scope(target, baseline):
    """Keep business scope, but take frame identity only from the reference."""
    scope = dict(target.get('scope') or {})
    for key in ('do_frame_vsync_id', 'vsync_id', 'frame_vsync_id', 'frame_ids'):
        scope.pop(key, None)
    platform = baseline['_frame_platform']
    scope['platform'] = platform
    scope['do_frame_vsync_id' if platform == 'aosp' else 'vsync_id'] = baseline['_vnext_vsync_id']
    return scope


def _contract_pairs(contract):
    if not contract:
        return []
    if contract.get("method") == "multiple_metric_kinds":
        return [pair for child in contract.get("by_metric_kind", {}).values()
                for pair in _contract_pairs(child)]
    return list(contract.get("matched_pairs") or [])


def _scope_value(scope, names):
    for name in names:
        value = scope.get(name)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def _shared_scope(target, baseline, pair_key):
    """Return an adapter-only matching scope, already isolated to one pair.

    Missing business dimensions do not cause cross-execution matching: the
    trusted metric/source pair identity is used as an internal isolation key.
    These placeholders never enter the report.
    """
    target_scope = target.get("scope") or {}
    baseline_scope = baseline.get("scope") or {}
    aliases = {
        "app_name": ("application", "application_name", "app_name"),
        "test_scene_name": ("test_case", "test_case_name", "test_scene_name"),
        "test_scene_trial_id": ("test_case_execution_id", "execution", "execution_id", "test_case_id",
                                "test_scene_trial_id", "trial_id"),
        "operation_ordinal": ("operation_index", "operation_ordinal", "operation_id", "operation",
                              "operation_name"),
    }
    result = {}
    for field, names in aliases.items():
        left = _scope_value(target_scope, names)
        right = _scope_value(baseline_scope, names)
        result[field] = left if left and (not right or left == right) else right if right and not left else pair_key
    return result


def _semantic_scope_key(target, baseline):
    left = target.get("scope") or {}
    right = baseline.get("scope") or {}
    dimensions = (("application", "application_name", "app_name"),
                  ("test_case", "test_case_name", "test_scene_name"),
                  ("test_case_execution_id", "execution", "execution_id", "test_case_id", "test_scene_trial_id", "trial_id"),
                  ("operation_index", "operation_ordinal", "operation_id", "operation", "operation_name"))
    return tuple((_scope_value(left, names) or _scope_value(right, names) or "")
                 for names in dimensions)


def _frame_rows(raw, source, thread_ids, matching_scope, *, function_index=None):
    if function_index is None:
        from perfsage.frame_function_index import FrameFunctionIndex
        function_index=FrameFunctionIndex(raw.get('functions') or {})
    from perfsage.startup_identity import is_container_infrastructure
    from perfsage.aosp_frame_identity import application_frame_thread
    names=raw.get('thread_names') or {}
    pids=raw.get('thread_process_ids') or {}
    def excluded(tid):
        pid=pids.get(str(tid),pids.get(int(tid)))
        return any(is_container_infrastructure(name) for name in (
            names.get(str(tid),names.get(int(tid),'')),
            names.get(str(pid),names.get(pid,''))))
    candidates = []
    for tid, rows in (raw.get("functions") or {}).items():
        if thread_ids and int(tid) not in thread_ids:
            continue
        if excluded(tid):continue
        application_thread=application_frame_thread(raw,tid)
        for row in rows:
            match = DO_FRAME.match(str(row.get("name") or ""))
            if match and application_thread:
                candidates.append((int(tid), row, int(match.group(1))))
    # ReceiveVsync is the application frame entry. OnVsyncEvent is only a
    # fallback on threads without that entry, not another nested frame.
    from perfsage.trace_markers import is_non_stack_marker
    receive=re.compile(r'^\s*(?:H:)?ReceiveVsync\s+name:WM_.*?\bvsyncId:\s*(\d+)',re.I)
    callback=re.compile(r'^\s*(?:H:)?OnVsyncEvent\b',re.I)
    harmony_rows=[]
    for tid, spans in (raw.get('functions') or {}).items():
        if (thread_ids and int(tid) not in thread_ids) or excluded(tid):continue
        receivers=[(row,receive.search(str(row.get('name') or ''))) for row in spans]
        receivers=[(row,m) for row,m in receivers if m and not is_non_stack_marker(row)]
        if receivers:
            harmony_rows.extend((int(tid),row,int(m.group(1))) for row,m in receivers)
        else:
            harmony_rows.extend((int(tid),row,None) for row in spans
                if callback.match(str(row.get('name') or '')) and not is_non_stack_marker(row))
    candidates.extend(harmony_rows)
    # The frame matcher can also align non-AOSP frame markers. Restrict this
    # fallback to top-level frame-like spans so nested Measure/Draw stages do
    # not become independent frames.
    if not candidates:
        from perfsage.trace_pipeline_vnext import is_frame_like_span
        for tid, rows in (raw.get("functions") or {}).items():
            if thread_ids and int(tid) not in thread_ids:
                continue
            if excluded(tid):continue
            for row in rows:
                if row.get("parent_id") is None and is_frame_like_span(row.get("name")):
                    candidates.append((int(tid), row, None))
    trace_id = str(source.get("source_id") or Path(source.get("path", "trace")).stem)
    process = str(matching_scope["app_name"])
    duplicates = Counter((tid, str(row.get("name") or "")) for tid, row, _ in candidates)
    output = []
    frame_entry_templates=tuple(sorted({canonicalize_dynamic_name(row.get('name'))['template'] for _,row,_ in candidates}))
    def stack_profile(tid,root):
        children=function_index.thread(tid)[4]
        stack=list(children.get(root.get("id"),[]));leaves=[]
        while stack:
            item=stack.pop();nested=children.get(item.get("id"),[])
            if nested:stack.extend(nested)
            else:
                template=canonicalize_dynamic_name(item.get("name"))["template"]
                if template:leaves.append(template)
        counts=Counter(leaves)
        return tuple(sorted(counts.items(),key=lambda item:(-item[1],item[0]))[:32])
    for tid, row, vsync in candidates:
        if row.get('end_ns',0)<=row.get('start_ns',0):continue
        name = str(row.get("name") or "frame")
        # _frame_key historically uses trace_path_id + function_name.  Add a
        # locator only for genuinely duplicated marker names; dynamic-number
        # canonicalisation in the scorer keeps their templates equal.
        if duplicates[(tid, name)] > 1:
            name = "%s @%s:%s" % (name, tid, int(row.get("start_ns") or 0))
        output.append(dict(matching_scope, trace_path_id=trace_id,
            function_name=name, process_name=process, thread_id=tid,
            kernel_time=int(row.get("start_ns") or 0) / 1000.0,
            function_cost=max(0, int(row.get("end_ns") or 0) - int(row.get("start_ns") or 0)) / 1_000_000.0,
            _vnext_row_id=row.get("id"), _vnext_start_ns=int(row.get("start_ns") or 0),
            _vnext_end_ns=int(row.get("end_ns") or 0), _vnext_vsync_id=vsync,
            _vnext_source_id=source.get("source_id"),
            _frame_entry_templates=frame_entry_templates,
            _frame_platform='harmony' if receive.search(str(row.get('name') or '')) or callback.match(str(row.get('name') or '')) else 'aosp',
            _alignment_stack_profile=stack_profile(tid,row)))
    from perfsage.frame_behavior_context import enrich_frames
    enrich_frames(output, raw.get('functions') or {},function_index=function_index)
    from perfsage.frame_render_context import attach_render_context
    attach_render_context(output,raw,function_index=function_index)
    from perfsage.frame_animation_context import attach_animation_context
    attach_animation_context(output,raw)
    return sorted(output, key=lambda row:(row["kernel_time"], row["thread_id"], row["function_name"]))


def _provider_events(rows, matching_scope):
    """Normalize observed interaction and lifecycle anchors for the matcher."""
    from perfsage.startup_identity import is_container_infrastructure
    output = []
    for index, source in enumerate(rows or ()):
        row = dict(source)
        raw_kind = row.get("event_type", row.get("type", row.get("status")))
        if str(raw_kind or "").strip().lower() in ("lifecycle", "interaction", "input"):
            raw_kind = row.get("status", row.get("type", raw_kind))
        kind = str(raw_kind or "").strip().lower()
        if kind not in EVENT_KINDS:
            continue
        value = row.get("event_start_time_us", row.get("timestamp"))
        try:
            timestamp = float(value)
        except (TypeError, ValueError):
            continue
        thread_name = str(row.get("thread_name") or "").strip()
        if not thread_name:
            continue
        if is_container_infrastructure(thread_name):continue
        output.append(dict(matching_scope, timestamp=timestamp,
            end_timestamp=row.get("event_end_time_us", row.get("end_timestamp")),
            thread_name=thread_name,
            thread_id=row.get("thread_id"),
            status="input" if kind in ("click", "swipe", "gesture") else kind,
            type=kind, semantic_identity=row.get('semantic_identity') or row.get('activity_name') or row.get('component_name'), _provider_event_index=index))
    return sorted(output, key=lambda row:(row["timestamp"], row["status"],
                                          row["_provider_event_index"]))


def _trace_event_rows(raw, frame_thread_ids, matching_scope):
    """Look on located frame threads and an explicitly named app main thread."""
    tids=set(frame_thread_ids)
    app_name=str(matching_scope.get('app_name') or '')
    if app_name:
        tids.update(int(tid) for tid,name in (raw.get('thread_names') or {}).items()
                    if str(tid).isdigit() and (str(name)==app_name or
                    (len(str(name))>=8 and app_name.endswith(str(name)))))
    from perfsage.startup_identity import is_container_infrastructure
    names=raw.get('thread_names') or {}
    tids={tid for tid in tids if not is_container_infrastructure(names.get(str(tid),names.get(tid,'')))}
    events=extract_trace_events(raw,tids,app_name=app_name or None)
    for row in events:
        # The matcher keys frames by app identity, not the kernel comm label.
        # This re-labels only events already proven to belong to a selected
        # application thread, never arbitrary InputDispatcher events.
        row['thread_name']=app_name or row['thread_name']
    return events


def _merge_event_rows(primary, extracted):
    """Keep caller-provided labels while filling missing Trace event families."""
    merged=[dict(row) for row in (primary or ())]
    times=defaultdict(list)
    def family(row):
        value=str(row.get('event_type') or row.get('type') or row.get('status') or '').lower()
        if value in {'lifecycle','interaction','input'}:
            value=str(row.get('status') or row.get('type') or value).lower()
        return 'interaction' if value in {'click','swipe','gesture'} else value
    for row in merged:
        stamp=row.get('event_start_time_us',row.get('timestamp'))
        try:insort(times[family(row)],float(stamp))
        except (TypeError,ValueError):pass
    for row in extracted:
        stamp=float(row['event_start_time_us'])
        group=times[family(row)]
        index=bisect_left(group,stamp-1000)
        if index<len(group) and group[index]<=stamp+1000:
            continue
        merged.append(row)
        insort(group,stamp)
    return merged


def _capture_end_ns(raw, source):
    """Read the actual last trace timestamp, not a compact function index bound.

    The compact index's ``last_ns`` only covers selected function markers, so
    it can end well before the capture. A bounded tail read avoids reparsing a
    large Trace and leaves binary/unknown formats unclassified.
    """
    explicit=raw.get('capture_end_ns')
    if explicit is not None:
        return int(explicit)
    path=Path(source.get('path') or '')
    if path.suffix.lower() not in {'.ftrace','.systrace','.trace'} or not path.is_file():
        return None
    try:
        with path.open('rb') as stream:
            stream.seek(0,2)
            stream.seek(max(0,stream.tell()-262144))
            tail=stream.read()
        times=FTRACE_LINE_TIME.findall(tail)
        return int(float(times[-1])*1_000_000_000) if times else None
    except (OSError,ValueError):
        return None


def _baseline_capture_misses_frame(frame, target_events, baseline_events,
                                   baseline_capture_end_ns):
    """True only when a shared lifecycle anchor proves baseline ended early."""
    if baseline_capture_end_ns is None:
        return False
    target_us=frame['kernel_time']
    for kind in ('resume','start','bind'):
        target_anchors=[row['timestamp'] for row in target_events
                        if row['status']==kind and row['timestamp']<=target_us]
        baseline_anchors=[row['timestamp'] for row in baseline_events
                          if row['status']==kind and row['timestamp']*1000<=baseline_capture_end_ns]
        if target_anchors and baseline_anchors:
            # A 100 ms tolerance covers marker and capture-bound rounding.
            return (target_us-max(target_anchors) >
                    baseline_capture_end_ns/1000-max(baseline_anchors)+100_000)
    return False


def _annotate_provider_lifecycle(frames, events):
    lifecycle = [row for row in events if row.get("status") in LIFECYCLE_KINDS]
    if not lifecycle:
        return frames
    locations, _ = locate_frames(frames, lifecycle)
    for row in frames:
        anchor = locations.get(_frame_key(row), {}).get("lifecycle")
        if anchor:
            row["_lifecycle_anchor"] = (anchor["kind"], anchor["ordinal"])
            row["_lifecycle_offset_us"] = row['kernel_time']-anchor['start_time_us']
            identities={str(e['semantic_identity']) for e in lifecycle if e.get('semantic_identity') and e['timestamp']==anchor['start_time_us'] and e['status']==anchor['kind']}
            if len(identities)==1:row['_lifecycle_semantic_identity']=next(iter(identities))
    return frames


def _locate_observation(observation, frames):
    frames=[row for row in frames if row.get('_vnext_source_id')==observation.get('source_id')
            and (observation.get('thread_id') is None or int(row['thread_id'])==int(observation['thread_id']))]
    scope = observation.get("scope") or {}
    requested = scope.get("do_frame_vsync_id")
    if requested is not None:
        exact = [row for row in frames if row.get("_vnext_vsync_id") == int(requested)]
        if exact:
            return min(exact, key=lambda row:abs(row["_vnext_start_ns"] - observation["start_ns"]))
    left, right = int(observation.get("start_ns") or 0), int(observation.get("end_ns") or 0)
    thread = observation.get("thread_id")
    ranked = []
    for row in frames:
        if thread is not None and int(row["thread_id"]) != int(thread):
            continue
        overlap = max(0, min(right, row["_vnext_end_ns"]) - max(left, row["_vnext_start_ns"]))
        distance = abs(row["_vnext_start_ns"] - left)
        ranked.append((overlap, -distance, row))
    if not ranked:
        return None
    ranked.sort(key=lambda item:(-item[0], -item[1], item[2]["function_name"]))
    return ranked[0][2] if ranked[0][0] > 0 else None


def _events_for_scope(provider_events, source_id, observation):
    """Select provider metadata for one immutable vNext comparison scope."""
    if not provider_events:
        return []
    if isinstance(provider_events, dict):
        return list(provider_events.get(source_id) or ())
    scope = observation.get("scope") or {}
    aliases = {
        "test_case_name": ("test_case", "test_case_name", "test_scene_name"),
        "test_case_execution_id": ("test_case_execution_id", "execution", "execution_id", "test_case_id",
                                   "test_scene_trial_id", "trial_id"),
        "operation_ordinal": ("operation_ordinal", "operation_index"),
        "operation_name": ("operation", "operation_name"),
    }
    provider_aliases={"test_case_name":("test_case_name",),
        "test_case_execution_id":("test_case_execution_id",),
        "operation_ordinal":("operation_ordinal","operation_index"),
        "operation_name":("operation_name",)}
    expected = {field:_scope_value(scope,names) for field,names in aliases.items()}
    output=[]
    for row in provider_events:
        if row.get('_unresolved_source'):
            continue
        if row.get('source_id') is not None and row['source_id'] != source_id:
            continue
        if row.get("side") != observation.get("side"):
            continue
        # Only dimensions present on both sides constrain selection. A missing
        # metric scope is not permission to discard otherwise valid events.
        if any(expected[field] is not None and
               _scope_value(row,provider_aliases[field]) is not None and
               _scope_value(row,provider_aliases[field]) != expected[field]
               for field in aliases):
            continue
        output.append(row)
    return output


def _merge_source_events(events):
    """Repeated catalog events across fragments are one observed operation event.

    Keep multiplicity within a source, and keep conflicting coincident events.
    """
    counts=Counter();seen=set();result=[]
    for event in events:
        key=tuple(event.get(field) for field in ('timestamp','status','type','thread_name','semantic_identity'))
        source_key=(event.get('_source_id'),key)
        counts[source_key]+=1
        identity=(key,counts[source_key])
        if identity not in seen:
            seen.add(identity);result.append(event)
    return sorted(result,key=lambda event:event['timestamp'])


def plan(observations, raw_by_source, source_by_id, contract, events_by_source=None,
         provider_events=None):
    """Plan target-jank matches using only the established matcher.

    Returns lightweight baseline reference requests.  The caller materialises
    facts for those windows and then lets normal vNext comparison code run.
    """
    by_metric = defaultdict(list)
    for row in observations:
        if row.get("metric_id"):
            by_metric[(row.get("side"), row["metric_id"])].append(row)
    from .frame_comparison_scope import operation_members
    groups = operation_members(observations,(contract or {}).get('frame_source_pairs',[]),raw_by_source,
                               (contract or {}).get('frame_operation_populations',[]))
    paired_target_ids = {row['observation_id'] for members in groups.values() for row in members['targets'] if row['metric_kind']=='jank'}
    for pair in _contract_pairs(contract):
        targets = [row for row in by_metric.get(("target", pair.get("target_metric_id")), [])
                   if row.get("metric_kind") == "jank"]
        baselines = [row for row in by_metric.get(("baseline", pair.get("baseline_metric_id")), [])
                     if row.get("metric_kind") == "jank"]
        for target in targets:
            if target['observation_id'] in paired_target_ids:continue
            paired_target_ids.add(target["observation_id"])
            for baseline in baselines:
                # One alignment per paired execution/operation, never once per
                # jank metric. This preserves one algorithm while making
                # a many-jank operation O(frames * band), not O(janks * frames * band).
                key = (target.get("source_id"), baseline.get("source_id"),
                       _semantic_scope_key(target, baseline))
                groups.setdefault(key, dict(targets=[], baselines=[]))
                groups[key]["targets"].append(target)
                groups[key]["baselines"].append(baseline)

    # A user-selected two-Trace comparison does not require business metadata.
    # Keep this identity separate from statistical execution pairing.
    from .frame_comparison_scope import application_frame_threads
    from .target_admission import operation_key
    for pair in (contract or {}).get('frame_source_pairs', []):
        target_id=pair['target_source_id'];baseline_id=pair['baseline_source_id']
        baseline_raw=raw_by_source.get(baseline_id) or {}
        for target in observations:
            if (target.get('source_id')!=target_id or target.get('side')!='target'
                    or target.get('metric_kind')!='jank' or target['observation_id'] in paired_target_ids):
                continue
            scope=target.get('scope') or {}
            operation=pair.get('operation_identity')
            if operation is not None and operation_key(scope)!=tuple(operation):continue
            app=_scope_value(scope,('application','application_name','app_name'))
            if not app:continue
            threads=application_frame_threads(baseline_raw,app)
            if not threads:continue
            tid=threads[0]
            baselines=[row for row in observations if row.get('source_id')==baseline_id
                       and row.get('side')=='baseline' and row.get('metric_kind')=='jank'
                       and row.get('thread_id')==tid and
                       (operation is None or operation_key(row.get('scope') or {})==tuple(operation))]
            if not baselines:
                baselines=[dict(observation_id=stable_id('frame-population',[baseline_id,tid]),
                    source_id=baseline_id,thread_id=tid,metric_kind='frame_population',
                    scope=dict(pair.get('baseline_scope') or {},application=app))]
            key=(target_id,baseline_id,('frame_only',app,tuple(operation or ())))
            group=groups.setdefault(key,dict(targets=[],baselines=[]))
            group['targets'].append(target);group['baselines'].extend(baselines)
            paired_target_ids.add(target['observation_id'])

    matcher = InteractionFrameMatcher()
    rows = []
    references = []
    scored_groups = 0
    observed_event_anchors = 0
    # Cache only scope-independent preparation within this immutable batch.
    # Lifecycle annotation and matcher inputs remain owned by each group.
    frame_populations = {}
    function_indexes = {}
    trace_events = {}
    capture_ends = {}

    def frames_for(raw, source, threads, matching_scope):
        key = (source['source_id'], tuple(sorted(threads)))
        if key not in frame_populations:
            from perfsage.frame_function_index import FrameFunctionIndex
            if source['source_id'] not in function_indexes:
                function_indexes[source['source_id']]=FrameFunctionIndex(raw.get('functions') or {})
            frame_populations[key] = _frame_rows(raw, source, threads, matching_scope,
                function_index=function_indexes[source['source_id']])
        return [dict(row, **matching_scope, process_name=str(matching_scope['app_name']))
                for row in frame_populations[key]]

    def events_for(raw, source, threads, matching_scope):
        key = (source['source_id'], tuple(sorted(threads)), matching_scope['app_name'])
        if key not in trace_events:
            trace_events[key] = _trace_event_rows(raw, threads, matching_scope)
        return trace_events[key]

    def population(members,matching_scope,operation):
        from .frame_comparison_scope import operation_origins
        frames=[];events=[]
        origins=operation_origins(members,source_by_id) if operation else {}
        by_source=defaultdict(list)
        for member in members:by_source[member['source_id']].append(member)
        for sid,records in by_source.items():
            raw=raw_by_source.get(sid);source=source_by_id.get(sid)
            if not raw or not source:continue
            threads={int(row['thread_id']) for row in records if row.get('thread_id') is not None}
            candidates=frames_for(raw,source,threads,matching_scope)
            scope=records[0].get('scope') or {}
            left=scope.get('operation_start_us');right=scope.get('operation_end_us')
            if left is not None and right is not None:
                candidates=[f for f in candidates if float(left)*1000<=f['_vnext_start_ns'] and f['_vnext_end_ns']<=float(right)*1000]
            supplied=((events_by_source or {}).get(sid) if events_by_source
                      else _events_for_scope(provider_events,sid,records[0]))
            source_events=_provider_events(_merge_event_rows(supplied,events_for(raw,source,threads,matching_scope)),matching_scope)
            if operation:
                origin=origins[sid]
                for frame in candidates:
                    frame['kernel_time']-=origin
                    frame['_operation_offset_us']=frame['kernel_time']
                    frame['_exact_operation_population']=True
                source_events=[dict(event,timestamp=event['timestamp']-origin) for event in source_events
                               if (left is None or event['timestamp']>=float(left)) and
                                  (right is None or event['timestamp']<float(right))]
            frames.extend(candidates);events.extend(dict(event,_source_id=sid) for event in source_events)
        # Physical source coordinates remain in _vnext_* for evidence queries.
        frames.sort(key=lambda f:(f['kernel_time'],f['_vnext_source_id'],f['thread_id']))
        events=_merge_source_events(events)
        _annotate_provider_lifecycle(frames,events)
        for record in members:
            if record.get('metric_kind')=='jank':
                frame=_locate_observation(record,frames)
                if frame is not None:frame['_observed_jank']=True
        return frames,events

    for group_key, members in groups.items():
        operation=group_key[0]=='operation'
        members['targets']=list({r['observation_id']:r for r in members['targets']}.values())
        members['baselines']=list({r['observation_id']:r for r in members['baselines']}.values())
        pair_key=stable_id('frame-matching-scope',list(group_key))
        matching_scope=_shared_scope(members['targets'][0],members['baselines'][0],pair_key)
        target_frames,target_events=population(members['targets'],matching_scope,operation)
        baseline_frames,baseline_events=population(members['baselines'],matching_scope,operation)
        if not target_frames or not baseline_frames:continue
        baseline_source_id=members['baselines'][0]['source_id']
        baseline_capture_end_ns=None
        if not operation:
            if baseline_source_id not in capture_ends:
                capture_ends[baseline_source_id]=_capture_end_ns(raw_by_source[baseline_source_id],source_by_id[baseline_source_id])
            baseline_capture_end_ns=capture_ends[baseline_source_id]
        observed_event_anchors+=len(target_events)+len(baseline_events)
        selected_keys = {"%s::%s" % (f['trace_path_id'],f['function_name'])
                         for observation in members['targets']
                         if observation.get('metric_kind')=='jank'
                         for f in [_locate_observation(observation,target_frames)] if f is not None}
        bundles = matcher.match_target_frames(target_frames, baseline_frames, selected_keys,
                                              target_events, baseline_events)
        scored_groups += 1
        matches = {item["target_frame_key"]: item
                   for bundle in bundles for item in bundle["alignment"].get("matches", [])}
        unmatched_evidence={item['target_frame_key']:item for bundle in bundles
                            for item in bundle['alignment'].get('unmatched_evidence',[])}
        baseline_by_key = {"%s::%s" % (row["trace_path_id"], row["function_name"]): row
                           for row in baseline_frames}
        baseline_jank_frames = set()
        for row in members["baselines"]:
            if row.get('metric_kind')!='jank':continue
            located_baseline = _locate_observation(row, baseline_frames)
            if located_baseline is not None:
                baseline_jank_frames.add(_frame_key(located_baseline))
        for target in members["targets"]:
            if target.get('metric_kind')!='jank':continue
            located = _locate_observation(target, target_frames)
            if located is None:
                rows.append(dict(target_observation_id=target["observation_id"], status="unmatched",
                                 reason="target_frame_not_located"))
                continue
            if _baseline_capture_misses_frame(located,target_events,baseline_events,
                                              baseline_capture_end_ns):
                rows.append(dict(target_observation_id=target['observation_id'],
                                 status='unmatched',reason='baseline_capture_not_covered'))
                continue
            target_key = "%s::%s" % (located["trace_path_id"], located["function_name"])
            match = matches.get(target_key)
            baseline = baseline_by_key.get(match.get("baseline_frame_key")) if match else None
            if baseline is None:
                rows.append(dict(target_observation_id=target["observation_id"], status="unmatched",
                                 reason="frame_matcher_no_reliable_pair",matching_evidence=unmatched_evidence.get(target_key)))
                continue
            baseline_source_id=baseline["_vnext_source_id"]
            baseline_source=source_by_id[baseline_source_id]
            reference_id = stable_id("baseline-frame-reference", [baseline_source_id,
                baseline["thread_id"], baseline["_vnext_row_id"], baseline["_vnext_start_ns"], baseline["_vnext_end_ns"]])
            status = "baseline_jank" if _frame_key(baseline) in baseline_jank_frames else "baseline_normal"
            rows.append(dict(target_observation_id=target["observation_id"],
                baseline_observation_id=reference_id, status=status, score=match.get("score"),
                quality=match.get("quality"), reasons=list(match.get("reasons") or []),
                reason_summary=match.get('reason_summary'),
                pair_difference=match.get('pair_difference'),match_basis=match.get('match_basis'),
                equivalent_baseline_frame_keys=list(match.get('equivalent_baseline_frame_keys') or [])))
            references.append(dict(observation_id=reference_id, source_id=baseline_source_id,
                trace_id=Path(baseline_source.get("path", "trace")).stem, side="baseline",
                thread_id=baseline["thread_id"], metric_id=stable_id("frame-reference-metric", reference_id),
                metric_kind="jank_reference", count=(1 if status == "baseline_jank" else 0),
                is_anomalous=(status == "baseline_jank"),
                scope=_reference_scope(target, baseline), top_function=baseline['function_name'],
                sample_id=target.get("sample_id"),
                metric_definition_id=target.get("metric_definition_id"),
                start_ns=baseline["_vnext_start_ns"], end_ns=baseline["_vnext_end_ns"],
                evidence_refs=[baseline_source.get("path"), baseline.get("_vnext_row_id")],
                analysis_depth="shallow", match_status=status))

    completed = {row["target_observation_id"] for row in rows}
    for observation in observations:
        if observation.get("side") != "target" or observation.get("metric_kind") != "jank":
            continue
        if observation["observation_id"] in completed:
            continue
        rows.append(dict(target_observation_id=observation["observation_id"], status="unmatched",
                         reason=("trusted_execution_pair_unavailable" if observation["observation_id"] not in paired_target_ids
                                 else "baseline_frame_population_unavailable")))
    counts = Counter(row["status"] for row in rows)
    return dict(schema="perfsage-vnext-frame-matching/1",
        algorithm="exact_operation_frame_correspondence/3" if any(key[0]=='operation' for key in groups) else "dual_route_frame_correspondence/1",
        rows=rows, baseline_references=list({row["observation_id"]: row for row in references}.values()),
        counts={name: counts[name] for name in ("baseline_jank", "baseline_normal", "unmatched")},
        target_jank_frames=len(rows), all_target_janks_attempted=True, aligned_groups=scored_groups,
        limitations=(["trace_interaction_lifecycle_anchors_unavailable"] if not observed_event_anchors else []) + [
                     "candidate_population_is_exact_operation_or_explicit_source_pair"])
