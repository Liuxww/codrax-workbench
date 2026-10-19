"""Saved-result labels and presentation only; analysis decisions belong to C++."""

import re
import math
PERFETTO='https://perfetto.dev/docs/data-sources/cpu-scheduling'

GPU_SOURCE='https://perfetto.dev/docs/data-sources/gpu'

SQLITE='https://www.sqlite.org/lang_transaction.html'

POWER='https://www.kernel.org/doc/html/latest/trace/events-power.html'

ARK='https://github.com/openharmony/arkcompiler_ets_runtime'


FUNCTION_RULES=(

    ('database_query','数据库执行耗时',r'(?:sqlite3_step|SQLiteConnection[.#]execute(?:For\w+)?|RdbStore::(?:Query|ExecuteSql))\b','running',SQLITE),

    ('database_lock','数据库连接或锁等待',r'(?:SQLiteConnectionPool[.#]waitForConnection(?:Locked)?|sqlite3_blocking_step)\b','wait',SQLITE),

    ('storage_sync','文件持久化等待',r'(?:^|[ :.#])(?:fsync|fdatasync|FileChannel[.#]force)\b','wait',SQLITE),

    ('database_commit','数据库事务提交耗时',r'(?:SQLiteSession[.#]endTransaction|sqlite3BtreeCommitPhase(?:One|Two))\b','known',SQLITE),

    ('json_parse','JSON解析耗时',r'(?:JSON[.:#]+(?:parse|Parse)|cJSON_Parse(?:WithOpts)?|nlohmann::.*\bparse)\b','running',ARK),

    ('data_serialize','数据序列化耗时',r'(?:JSON[.:#]+(?:stringify|Stringify)|cJSON_Print(?:Unformatted)?|ObjectOutputStream[.#]writeObject)\b','running',ARK),

    ('compression','数据压缩或解压耗时',r'(?:zlib::(?:inflate|deflate)|Brotli(?:DecoderDecompress|EncoderCompress)|ZSTD_(?:decompress|compress)|LZ4_(?:decompress_safe|compress_default))\b','running',PERFETTO),

    ('crypto','加解密计算耗时',r'(?:EVP_(?:Encrypt|Decrypt)(?:Update|Final_ex)|AES_(?:encrypt|decrypt)|Cipher[.#]doFinal)\b','running',PERFETTO),

    ('data_sort','数据排序耗时',r'(?:std::(?:stable_sort|sort)|Arrays[.#]sort|Collections[.#]sort)\b','running',PERFETTO),

    ('object_allocation','对象分配耗时',r'(?:art::gc::Heap::AllocObject\w*|ObjectFactory::New\w+)\b','running',ARK),

    ('runtime_pause','运行时暂停等待',r'(?:WaitForGcToComplete|WaitForGC|SuspendAll|StopTheWorld|SafepointSynchronize::begin)\b','known',ARK),

    ('memory_page_fault','缺页处理耗时',r'(?:handle_mm_fault|do_swap_page|major_page_fault)\b','known',PERFETTO),

    ('memory_direct_reclaim','直接内存回收耗时',r'(?:try_to_free_pages|do_try_to_free_pages|direct[ _]reclaim)\b','known',PERFETTO),

)


FUNCTION_RULES=tuple((key,title,re.compile(pattern),state,source)

    for key,title,pattern,state,source in FUNCTION_RULES)


def is_unresolved_placeholder(title):
    from perfsage.interval_ops import native_library
    from .decision_kernel import _bound
    import ctypes
    library=native_library()
    if not hasattr(library,'perfsage_conclusion_placeholder'):
        raise RuntimeError('Conclusion placeholder contract missing; rebuild the C++ analysis library')
    status=_bound(library,'perfsage_conclusion_placeholder',(ctypes.c_char_p,))(str(title or '').encode('utf8'))
    if status not in (0,1):raise ValueError('Invalid conclusion label')
    return bool(status)


def append_explanations(existing,causes, *, preserve_primary=True,context=None):
    """Preserve concrete primary causes; omit unknown placeholders when explained."""
    from .lock_owners import classify_java_lock_cause, split_java_lock_cause
    from .impact import prioritize_conclusions
    from .conclusion_merge import merge_conclusions,identify_conclusions
    existing=identify_conclusions(existing,context,normalize=False)
    causes=identify_conclusions(causes,context,normalize=False)
    output=[group for index,item in enumerate(existing)
                     for group in ([classify_java_lock_cause(item)] if preserve_primary and index==0
                                   else split_java_lock_cause(item))]
    for cause in [group for cause in prioritize_conclusions(causes,preserve_primary=False)
                  for group in split_java_lock_cause(cause)]:
        output.append(dict(cause,rank=len(output)+1))
    output=merge_conclusions(output,context)
    output=[classify_java_lock_cause(item) for item in output]
    output=prioritize_conclusions(output, preserve_primary=bool(existing) and preserve_primary)
    concrete=[item for item in output if item.get('root_cause') and
              not is_unresolved_placeholder(item['root_cause']) and
              item.get('status') not in ('insufficient','candidate','unavailable')]
    if concrete and any(is_unresolved_placeholder(item.get('root_cause')) for item in output):
        output=[item for item in output if not is_unresolved_placeholder(item.get('root_cause'))]
        output=[dict(item,rank=index+1) for index,item in enumerate(output)]
    return output


def mark_explanations(chart,start,end,causes):
    """Semantic events belong on independent tracks; only B/E marks touch stacks."""
    from .network import add_network_tracks
    chart=add_network_tracks(chart,start,end,causes)
    if chart is None:return None
    for cause in causes:
        for marker in cause.get('trace_markers') or []:
            a,b=max(start,marker['start_ns']),min(end,marker['end_ns'])
            if b<=a:continue
            tid=str(marker.get('thread_id') or cause.get('thread_id') or '')
            if not tid:continue
            if marker.get('marker_type')=='state':
                # Mark real scheduler blocks, never invent a function slice.
                for track in chart.get('tracks') or []:
                    if track.get('kind')!='state' or str(track.get('thread_key'))!=tid:continue
                    for event in track.get('events') or []:
                        if str(event.get('name') or '').lower()!=marker['name'].lower():continue
                        if min(start+float(event.get('end_ms') or 0)*1e6,b)<=max(start+float(event.get('start_ms') or 0)*1e6,a):continue
                        if not any(mark['id']==event['id'] for mark in chart.get('evidence_events') or []):
                            chart.setdefault('evidence_events',[]).append(dict(id=event['id'],rank=cause.get('rank'),label=cause['root_cause']))
                continue
            track=next((r for r in chart.get('tracks') or [] if r.get('kind')=='slice' and r.get('thread_key')==tid),None)
            if track is None:
                track=dict(thread_key=tid,thread_name=tid,kind='slice',events=[])
                chart.setdefault('tracks',[]).append(track)
            matches=[event for event in track['events'] if str(event.get('name') or '').replace('H:','',1)==marker['name'].replace('H:','',1)
                and min(start+float(event.get('end_ms') or 0)*1e6,b)>max(start+float(event.get('start_ms') or 0)*1e6,a)]
            if not matches:
                event=dict(id='explanation-function:%s:%s:%s:%s'%(tid,marker['name'],a,b),name=marker['name'],
                    start_ms=(a-start)/1e6,end_ms=(b-start)/1e6,depth=0,
                    clipped=a!=marker['start_ns'] or b!=marker['end_ns'])
                track['events'].append(event);matches=[event]
            for event in matches:
                if not any(mark['id']==event['id'] for mark in chart.get('evidence_events') or []):
                    chart.setdefault('evidence_events',[]).append(dict(id=event['id'],rank=cause.get('rank'),label=cause['root_cause']))
        for track in cause.get('semantic_tracks') or []:
            key='explanation:'+track['key']
            target=next((r for r in chart.get('tracks') or [] if r.get('thread_key')==key),None)
            if target is None:
                target=dict(thread_key=key,thread_name=track['name'],kind='slice',events=[])
                chart.setdefault('tracks',[]).append(target)
            for row in track['events']:
                a,b=max(start,row['start_ns']),min(end,row['end_ns'])
                if b<=a:continue
                identity='%s:%s:%s:%s'%(key,row['name'],a,b)
                if any(event['id']==identity for event in target['events']):continue
                target['events'].append(dict(id=identity,name=row['name'],start_ms=(a-start)/1e6,
                    end_ms=(b-start)/1e6,depth=0,clipped=a!=row['start_ns'] or b!=row['end_ns']))
                chart.setdefault('evidence_events',[]).append(dict(id=identity,rank=cause.get('rank'),label=cause['root_cause']))
    return chart


def _timestamp(value):

    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:

        raise ValueError('invalid Trace timestamp')

    return int(value)


def _link_intervals(record,tid):

    """Public identity and timing decoding, without window attribution."""

    relation=record.get('relationship') or {}

    expected={'task':'await_result','ipc':'await_result','lock':'lock_owner_wakeup','presentation':'frame_submission',

        'input':'input_frame','runtime':'gc_pause','resource_limit':'resource_limit'}

    family=record.get('family')

    refs=record.get('evidence_refs')

    if not isinstance(refs,(list,tuple)) or not refs or any(

        isinstance(ref,bool) or not (isinstance(ref,str) and ref.strip() or

        isinstance(ref,int) and ref>0) for ref in refs):

        raise ValueError('explicit event references required')

    if (relation.get('kind')!=expected.get(family) or relation.get('waiting_thread_id')!=tid or

        isinstance(relation.get('waiting_thread_id'),bool) or isinstance(record.get('id'),bool) or

        record.get('id') is None or relation.get('identity')!=record['id'] or

        not record.get('evidence_refs')):

        raise ValueError('explicit identity and critical-path evidence required')

    spans=[]

    if not relation.get('intervals'):raise ValueError('dependency intervals missing')

    for row in relation.get('intervals') or []:

        a,b=_timestamp(row['start_ns']),_timestamp(row['end_ns'])

        if b<=a:raise ValueError('invalid dependency interval')

        spans.append((a,b))

    return spans
