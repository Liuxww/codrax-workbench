#include "unit_operations_detail.h"
#include "unit_execution_progress.h"
#include "unit_frame_matching.h"

#include <filesystem>
#include <map>
#include <set>

namespace perfsage::unit::operation_analysis {
namespace {
const V* descriptor(const SourceSet& sources,std::size_t index) {
    return index<sources.entries.size()?&sources.entries[index].descriptor:nullptr;
}
std::string source_id(const SourceSet& sources,std::size_t index) {
    const auto* row=descriptor(sources,index);
    return row?first_string(*row,{"source_id","id","trace_id"}):std::string();
}
std::string source_side(const SourceSet& sources,std::size_t index) {
    const auto* row=descriptor(sources,index);
    return row?first_string(*row,{"side","role"}):std::string();
}
std::string directory_key(std::string path) {
    std::replace(path.begin(),path.end(),'\\','/');
    return path.empty()?path:std::filesystem::u8path(path).lexically_normal().generic_u8string();
}
std::optional<std::int64_t> normalized_bound_ns(const V& row,const V* source,
        const char* field) {
    const auto* raw=get(row,field);if(!raw)return std::nullopt;
    const auto* integer=std::get_if<std::int64_t>(&raw->data);
    const auto value=number(raw);if(!value)return std::nullopt;
    std::optional<std::int64_t> whole;
    if(!integer&&std::trunc(*value)==*value&&
       *value<=static_cast<double>((std::numeric_limits<std::int64_t>::max)()/1000)&&
       *value>=static_cast<double>((std::numeric_limits<std::int64_t>::min)()/1000)) {
        whole=static_cast<std::int64_t>(*value);integer=&*whole;
    }
    auto domain=first_string(row,{"time_domain","clock_domain"});
    if(domain.empty())domain=*value>=946684800000000.0?"unix":"trace";
    std::int64_t exact=0;
    if(integer) {
        if(*integer>(std::numeric_limits<std::int64_t>::max)()/1000||
           *integer<(std::numeric_limits<std::int64_t>::min)()/1000)return std::nullopt;
        exact=*integer*1000;
    }
    long double ns=integer?static_cast<long double>(exact):static_cast<long double>(*value)*1000.0L;
    if(domain=="unix") {
        const auto* alignment=source?get(*source,"clock_alignment"):nullptr;
        if(!alignment||str(*alignment,"status")!="aligned")return std::nullopt;
        const auto uncertainty=int_at(*alignment,"uncertainty_ns");
        const auto offset=int_at(*alignment,"offset_ns");
        if(!uncertainty||*uncertainty<0||!offset)return std::nullopt;
        const std::string bound_name(field);
        const bool end_bound=bound_name=="end_us"||bound_name=="end_time_us"||bound_name=="operation_end_us";
        if(integer) {
            if((*offset>0&&exact<(std::numeric_limits<std::int64_t>::min)()+*offset)||
               (*offset<0&&exact>(std::numeric_limits<std::int64_t>::max)()+*offset))return std::nullopt;
            exact-=*offset;
            if(end_bound) {
                if(exact<(std::numeric_limits<std::int64_t>::min)()+*uncertainty)return std::nullopt;
                exact-=*uncertainty;
            }
            return exact;
        }
        ns-=static_cast<long double>(*offset);
        if(end_bound)ns-=static_cast<long double>(*uncertainty);
    } else if(!domain.empty()&&domain!="trace") {
        return std::nullopt;
    }
    if(integer)return exact;
    if(!std::isfinite(ns)||ns<static_cast<long double>(std::numeric_limits<std::int64_t>::min())||
       ns>static_cast<long double>(std::numeric_limits<std::int64_t>::max()))return std::nullopt;
    return static_cast<std::int64_t>(std::llround(ns));
}
std::string scope_value(const V& row,std::initializer_list<const char*> keys) {
    for(const auto* key:keys) {
        const auto value=scalar_key(get(row,key));
        if(!value.empty())return value;
    }
    return {};
}
V operation_scope(const V& row) {
    if(const auto* scope=get(row,"scope");scope&&object(scope))return *scope;
    O result;
    for(const auto* key:{"application","application_name","app_name","test_case",
        "test_case_name","test_scene_name","test_case_execution_id","execution_id",
        "test_scene_trial_id","operation_id","operation_index","operation_ordinal",
        "operation_name","atom_scene_operation","operation_type","operation_start_us","operation_end_us","start_us","end_us",
        "start_time_us","end_time_us","time_domain"})
        if(has(row,key))result[key]=copy(get(row,key));
    return V(std::move(result));
}
V enrich_operation_scope(V scope,const V* record,const V* source) {
    if(!object(&scope))scope=V::object();
    auto fill=[&](const char* key,std::initializer_list<const char*> aliases) {
        if(has(scope,key))return;
        for(const auto* alias:aliases)if(record&&has(*record,alias)) {
            scope[key]=copy(get(*record,alias));return;
        }
        for(const auto* alias:aliases)if(source&&has(*source,alias)) {
            scope[key]=copy(get(*source,alias));return;
        }
    };
    fill("application",{"application","application_name","app_name"});
    fill("test_case_name",{"test_case_name","test_case","test_scene_name"});
    fill("test_case_execution_id",{"test_case_execution_id","execution_id","execution","test_scene_trial_id"});
    fill("operation_id",{"operation_id"});
    fill("operation_index",{"operation_index","operation_ordinal"});
    fill("operation_name",{"operation_name","atom_scene_operation","operation"});
    return scope;
}
}

std::string operation_identity(const V& scope,const std::string& side) {
    O identity;
    (void)side; // Side describes a population; it is not operation identity.
    identity["application"]=scope_value(scope,{"application","application_name","app_name"});
    identity["test_case_name"]=scope_value(scope,{"test_case_name","test_case","test_scene_name"});
    identity["test_case_execution_id"]=scope_value(scope,{"test_case_execution_id","execution_id","execution","test_scene_trial_id"});
    identity["operation_id"]=scope_value(scope,{"operation_id"});
    identity["operation_index"]=scope_value(scope,{"operation_index","operation_ordinal"});
    identity["operation_name"]=scope_value(scope,{"operation_name","atom_scene_operation","operation"});
    const auto case_name=string(&identity["test_case_name"]);
    const auto execution=string(&identity["test_case_execution_id"]);
    const auto name=string(&identity["operation_name"]);
    const auto index=string(&identity["operation_index"]);
    if(case_name.empty()||execution.empty()||(name.empty()&&index.empty()))return {};
    // With complete business coordinates, provider record IDs are provenance,
    // not a new grouping dimension. The Python operation_key oracle and the
    // production contract both match case/execution/index/name across captures.
    // Keep the explicit ID for the pre-existing incomplete-identity route.
    if(!name.empty()&&!index.empty())identity.erase("operation_id");
    return identity_fields(V(std::move(identity))).json();
}

std::string startup_identity(const V& observation) {
    O identity;
    const auto& payload=metric_payload(observation);
    const auto* window=get(observation,"window");
    for(const auto* key:{"application_name","test_case_name","execution_id",
        "case_execution_id","test_case_execution_id","operation_name","operation_ordinal",
        "sample_id","startup_type"}) {
        if(has(payload,key))identity[key]=copy(get(payload,key));
        else if(const auto* scope=get(observation,"scope");scope&&has(*scope,key))
            identity[key]=copy(get(*scope,key));
        else if(window&&has(*window,key))identity[key]=copy(get(*window,key));
    }
    return identity_fields(V(std::move(identity))).json();
}

OperationInventory build_operation_inventory(const SourceSet& sources,const ScopePlan& plan,
        const EvidenceSet& evidence,const V& comparison_input,const ControlView& control,bool bindings_only) {
    check_cancelled(control);
    OperationInventory result;
    const V* manifest=get(comparison_input,"manifest");
    const auto population=first_string(comparison_input,{"operation_frame_population"});
    const auto frozen_population=population.empty()&&manifest?
        first_string(*manifest,{"operation_frame_population"}):population;
    if(!frozen_population.empty()&&frozen_population!="all"&&frozen_population!="jank_only")
        throw std::invalid_argument("invalid operation frame population");
    const bool jank_only=frozen_population=="jank_only"&&str(comparison_input,"kind")=="trace";
    if(jank_only&&std::any_of(sources.entries.begin(),sources.entries.end(),[](const auto& source){
        return first_string(source.descriptor,{"side","role"})=="baseline";}))
        throw std::invalid_argument("jank-only operation population cannot contain baseline sources");
    const V* raw_scopes=get(comparison_input,"local_scopes");
    if(!array(raw_scopes)&&manifest)raw_scopes=get(*manifest,"local_scopes");
    if(!array(raw_scopes))raw_scopes=get(comparison_input,"operations");
    const auto* operations=array(raw_scopes);
    ProgressItems progress(control.execution_progress,"operation_sources","sources",sources.entries.size());
    std::map<std::string,std::size_t> source_index;
    using CaseKey=std::tuple<std::string,std::string,std::string>;
    std::map<CaseKey,std::vector<std::size_t>> by_case;
    std::map<std::pair<std::string,std::string>,std::vector<std::size_t>> by_directory,by_locator;
    for(std::size_t i=0;i<sources.entries.size();++i) {
        ProgressItems::Item completed(progress,i+1);
        const auto id=source_id(sources,i);
        if(!id.empty())source_index.emplace(id,i);
        const auto& desc=sources.entries.at(i).descriptor;
        const auto side=source_side(sources,i);
        const auto name=first_string(desc,{"test_case_name","test_case","test_scene_name"});
        const auto execution=first_string(desc,{"test_case_execution_id","execution_id","execution"});
        if(!name.empty()&&!execution.empty())by_case[{side,name,execution}].push_back(i);
        const auto directory=directory_key(first_string(desc,{"data_directory","case_directory"}));
        if(!directory.empty())by_directory[{side,directory}].push_back(i);
        const auto path=first_string(desc,{"path"});
        for(const auto& locator:std::set<std::string>{id,path,std::filesystem::u8path(path).filename().u8string()})
            if(!locator.empty())by_locator[{side,locator}].push_back(i);
    }
    // Exact duplicates collapse, but conflicting operation types remain
    // separate candidates so equal windows retain the oracle ambiguity.
    // This is catalog-record identity, not cross-version business identity.
    std::set<std::string> seen;
    progress.reset("operation_catalog","operations",operations?operations->size():0);
    if(operations)for(std::size_t i=0;i<operations->size();++i) {
        ProgressItems::Item completed(progress,i+1);
        if((i&255u)==0)check_cancelled(control);
        const auto& raw=(*operations)[i];
        if(!object(&raw))continue;
        const auto raw_scope=operation_scope(raw);
        auto sid=first_string(raw,{"source_id"});
        if(sid.empty())sid=first_string(raw_scope,{"source_id"});
        auto requested_side=first_string(raw,{"side","role"});
        if(requested_side.empty())requested_side=first_string(raw_scope,{"side","role"});
        const auto case_name=scope_value(raw_scope,{"test_case_name","test_case","test_scene_name"});
        const auto execution=scope_value(raw_scope,{"test_case_execution_id","execution_id","execution"});
        const auto directory=directory_key(first_string(raw,{"data_directory"}));
        std::vector<std::size_t> candidates;
        if(!truthy(get(raw,"_unresolved_source"))) {
            if(!sid.empty()) {
                if(const auto found=source_index.find(sid);found!=source_index.end())candidates.push_back(found->second);
            } else {
                if(!case_name.empty()&&!execution.empty()) {
                    const auto found=by_case.find({requested_side,case_name,execution});
                    if(found!=by_case.end())candidates=found->second;
                }
                if(!directory.empty()) {
                    const auto found=by_directory.find({requested_side,directory});
                    if(found!=by_directory.end())candidates.insert(candidates.end(),found->second.begin(),found->second.end());
                } else if(candidates.empty()) {
                    const auto locator=first_string(raw,{"trace_path","trace_id"});
                    const auto found=by_locator.find({requested_side,locator});
                    if(found!=by_locator.end())candidates=found->second;
                }
            }
        }
        candidates.erase(std::remove_if(candidates.begin(),candidates.end(),[&](auto index) {
            const auto& desc=sources.entries.at(index).descriptor;
            if(!requested_side.empty()&&requested_side!=source_side(sources,index))return true;
            const auto source_case=first_string(desc,{"test_case_name","test_case","test_scene_name"});
            const auto source_execution=first_string(desc,{"test_case_execution_id","execution_id","execution"});
            if(truthy(get(desc,"business_identity_required"))&&(source_case.empty()||source_execution.empty()))return true;
            if(!source_case.empty()&&!source_execution.empty()&&
               (case_name!=source_case||execution!=source_execution))return true;
            const auto source_directory=directory_key(first_string(desc,{"data_directory","case_directory"}));
            return !directory.empty()&&!source_directory.empty()&&directory!=source_directory;
        }),candidates.end());
        std::sort(candidates.begin(),candidates.end());
        candidates.erase(std::unique(candidates.begin(),candidates.end()),candidates.end());
        // A directory operation catalog belongs to every qualified Trace in
        // that execution. Normalize its Unix bounds independently per source;
        // multiple captures are not ambiguous alternative source identities.
        if(candidates.empty())candidates.push_back(sources.entries.size());
        for(const auto candidate:candidates) {
        const std::optional<std::size_t> index=candidate<sources.entries.size()?std::optional<std::size_t>(candidate):std::nullopt;
        auto scope=raw_scope;
        auto side=first_string(raw,{"side","role"});
        if(side.empty())side=first_string(scope,{"side","role"});
        if(side.empty()&&index)side=source_side(sources,*index);
        scope=enrich_operation_scope(std::move(scope),&raw,index?descriptor(sources,*index):nullptr);
        const auto source=index?source_id(sources,*index):sid;
        auto identity=operation_identity(scope,side);
        if(identity.empty())identity="unresolved:"+source+":"+std::to_string(i);
        auto start=normalized_bound_ns(raw,index?descriptor(sources,*index):nullptr,"start_us");
        if(!start)start=normalized_bound_ns(scope,index?descriptor(sources,*index):nullptr,"start_us");
        auto end=normalized_bound_ns(raw,index?descriptor(sources,*index):nullptr,"end_us");
        if(!end)end=normalized_bound_ns(scope,index?descriptor(sources,*index):nullptr,"end_us");
        if(!start) {
            auto alt=normalized_bound_ns(raw,index?descriptor(sources,*index):nullptr,"start_time_us");
            if(!alt)alt=normalized_bound_ns(scope,index?descriptor(sources,*index):nullptr,"start_time_us");
            if(alt) {
                // start_time_us/end_time_us are accepted only as an explicit
                // pair from callers that use the startup interval schema.
                auto alt_end=normalized_bound_ns(raw,index?descriptor(sources,*index):nullptr,"end_time_us");
                if(!alt_end)alt_end=normalized_bound_ns(scope,index?descriptor(sources,*index):nullptr,"end_time_us");
                if(alt_end) {const auto key=source+":"+side+":"+identity+":"+std::to_string(*alt)+":"+std::to_string(*alt_end)+":"+scalar_key(get(scope,"operation_type"));
                    if(!seen.insert(key).second)continue;
                    result.operations.push_back(OperationRecord{index.value_or(sources.entries.size()),source,side,identity,scope,*alt,*alt_end,
                        !index?"source_unresolved":valid_range(*alt,*alt_end)?"observed":"invalid_interval"});
                    continue;}
            }
        }
        const auto dedupe=source+":"+side+":"+identity+":"+(start?std::to_string(*start):"?")+":"+(end?std::to_string(*end):"?")+":"+scalar_key(get(scope,"operation_type"));
        if(!seen.insert(dedupe).second)continue;
        auto status="observed";
        if(!index)status="source_unresolved";
        else if(!start||!end)status="clock_or_bounds_unavailable";
        else if(!valid_range(*start,*end))status="invalid_interval";
        result.operations.push_back(OperationRecord{index.value_or(sources.entries.size()),source,side,
            identity,scope,start,end,status});
        }
    }

    // Scope annotations already frozen on selected observations remain usable
    // as operation metadata when the local tool supplied no catalog row.
    progress.reset("operation_scope_annotations","scopes",plan.scopes.size());
    std::size_t annotated=0;
    for(const auto& selected:plan.scopes) {
        ProgressItems::Item completed(progress,++annotated);
        check_cancelled(control);
        const auto& observation=selected.observation;
        const auto* nested=get(observation,"scope");
        if(!nested||!object(nested))continue;
        const auto name=scope_value(*nested,{"operation_name","atom_scene_operation","operation"});
        if(name.empty())continue;
        auto scope=enrich_operation_scope(*nested,&observation,descriptor(sources,selected.source_index));
        const auto sid=observation_source_id(observation);
        auto index=source_index.find(sid);
        if(index==source_index.end())continue;
        const auto selected_side=observation_side(observation).empty()?source_side(sources,index->second):observation_side(observation);
        const auto op_id=operation_identity(scope,selected_side);
        if(op_id.empty())continue;
        const auto start_field=has(scope,"operation_start_us")?"operation_start_us":
            has(scope,"start_us")?"start_us":"start_time_us";
        const auto end_field=has(scope,"operation_end_us")?"operation_end_us":
            has(scope,"end_us")?"end_us":"end_time_us";
        const auto start=normalized_bound_ns(scope,descriptor(sources,index->second),start_field);
        const auto end=normalized_bound_ns(scope,descriptor(sources,index->second),end_field);
        const auto existing_prefix=sid+":"+selected_side+":"+op_id+":";
        const auto existing=seen.lower_bound(existing_prefix);
        if(existing!=seen.end()&&existing->rfind(existing_prefix,0)==0)continue;
        const auto dedupe=existing_prefix+(start?std::to_string(*start):"?")+":"+(end?std::to_string(*end):"?");
        if(seen.insert(dedupe).second)
            result.operations.push_back(OperationRecord{index->second,sid,selected_side,
                op_id,scope,start,end,
                (start&&end&&valid_range(*start,*end))?"observed":start&&end?"invalid_interval":"clock_or_bounds_unavailable"});
    }

    // Report coordinates are on the Trace clock, even when input bounds were
    // Unix microseconds. Keep exact ns in OperationRecord for all computation.
    for(auto& operation:result.operations)if(operation.start_ns&&operation.end_ns) {
        operation.scope["operation_start_us"]=*operation.start_ns/1000;
        operation.scope["operation_end_us"]=*operation.end_ns/1000+(*operation.end_ns%1000!=0);
    }
    progress.reset("operation_sort","operations",result.operations.size());
    std::stable_sort(result.operations.begin(),result.operations.end(),[](const auto& left,const auto& right) {
        const auto left_key=std::make_tuple(left.source_index,
            left.start_ns.value_or((std::numeric_limits<std::int64_t>::max)()),
            left.end_ns.value_or((std::numeric_limits<std::int64_t>::max)()),left.identity);
        const auto right_key=std::make_tuple(right.source_index,
            right.start_ns.value_or((std::numeric_limits<std::int64_t>::max)()),
            right.end_ns.value_or((std::numeric_limits<std::int64_t>::max)()),right.identity);
        return left_key<right_key;
    });

    progress.advance(result.operations.size());
    const auto frame_count=plan.frames?plan.frames->rows.size():0;
    progress.reset("frame_sort","frames",frame_count);
    result.frame_operation_keys.assign(frame_count,{});
    std::vector<std::vector<std::size_t>> members(result.operations.size());
    std::size_t assigned_count=0,normal_count=0,anomaly_count=0,unmeasured_count=0;
    std::vector<std::size_t> frame_order;
    frame_order.reserve(frame_count);
    for(std::size_t i=0;i<frame_count;++i)
        if(!jank_only||plan.frames->rows[i].detection_state>0)frame_order.push_back(i);
    const auto selected_frame_count=frame_order.size();
    std::stable_sort(frame_order.begin(),frame_order.end(),[&](auto left,auto right) {
        const auto& a=plan.frames->rows[left];const auto& b=plan.frames->rows[right];
        return std::tie(a.source_index,a.start_ns,a.end_ns,a.tid,a.frame_identity)<
               std::tie(b.source_index,b.start_ns,b.end_ns,b.tid,b.frame_identity);
    });
    progress.advance(frame_count);
    progress.reset("operation_index","operations",result.operations.size());
    std::vector<std::vector<std::size_t>> operations_by_source(sources.entries.size());
    std::vector<std::map<std::string,I>> operation_statuses(sources.entries.size());
    for(std::size_t op=0;op<result.operations.size();++op)
        if(result.operations[op].source_index<operations_by_source.size()) {
            ++operation_statuses[result.operations[op].source_index][result.operations[op].status];
            if(result.operations[op].status=="observed")operations_by_source[result.operations[op].source_index].push_back(op);
        }
    for(auto& rows:operations_by_source)std::stable_sort(rows.begin(),rows.end(),[&](auto left,auto right) {
        const auto& a=result.operations[left];const auto& b=result.operations[right];
        return std::tie(*a.start_ns,*a.end_ns,a.identity)<std::tie(*b.start_ns,*b.end_ns,b.identity);
    });
    progress.advance(result.operations.size());
    progress.reset("frame_operation_binding","frames",frame_count);
    std::vector<std::size_t> active;
    std::vector<std::string> frame_reasons(frame_count,"no_unique_operation_scope");
    std::size_t current_source=std::numeric_limits<std::size_t>::max(),next_operation=0;
    for(std::size_t order_index=0;order_index<selected_frame_count;++order_index) {
        // Batch scalar updates on this hot loop; no Trace data is copied.
        if((order_index&511u)==0)progress.advance(order_index);
        if((order_index&511u)==0)check_cancelled(control);
        const auto frame_index=frame_order[order_index];
        const auto& frame=plan.frames->rows[frame_index];
        if(frame.detection_state<0)++unmeasured_count;
        else if(frame.detection_state==0)++normal_count;
        else ++anomaly_count;
        if(frame.source_index!=current_source) {
            current_source=frame.source_index;next_operation=0;active.clear();
        }
        if(frame.source_index>=operations_by_source.size())continue;
        const auto& source_operations=operations_by_source[frame.source_index];
        auto& reason=frame_reasons[frame_index];
        reason=source_operations.empty()?operation_statuses[frame.source_index].count("clock_or_bounds_unavailable")?
            "clock_anchor_unavailable":operations&& !operations->empty()?"operation_source_mismatch":"operation_catalog_empty":
            "frame_outside_operation_intervals";
        while(next_operation<source_operations.size()&&
              *result.operations[source_operations[next_operation]].start_ns<=frame.start_ns)
            active.push_back(source_operations[next_operation++]);
        active.erase(std::remove_if(active.begin(),active.end(),[&](auto op) {
            return *result.operations[op].end_ns<=frame.start_ns;
        }),active.end());
        std::size_t best_index=std::numeric_limits<std::size_t>::max();
        std::int64_t best_duration=std::numeric_limits<std::int64_t>::max();
        std::int64_t best_start=std::numeric_limits<std::int64_t>::min();
        bool ambiguous=false;
        for(const auto op:active) {
            const auto& operation=result.operations[op];
            if(frame.end_ns>*operation.end_ns) {reason="frame_crosses_operation_boundary";continue;}
            const auto duration=*operation.end_ns-*operation.start_ns;
            if(duration<best_duration||(duration==best_duration&&*operation.start_ns>best_start)) {
                best_index=op;best_duration=duration;best_start=*operation.start_ns;ambiguous=false;
            } else if(duration==best_duration&&*operation.start_ns==best_start&&
                    best_index!=std::numeric_limits<std::size_t>::max())ambiguous=true;
        }
        if(ambiguous)reason="ambiguous_operation";
        if(best_index==std::numeric_limits<std::size_t>::max()||ambiguous)continue;
        reason="matched";
        const auto& best=result.operations[best_index];
        result.frame_operation_keys[frame_index]=best.identity;
        members[best_index].push_back(frame_index);++assigned_count;
    }

    progress.advance(frame_count);
    if(bindings_only)return result;
    if(jank_only) {
        // Only the comparison planner borrows these compact bindings. They
        // never become an operation-page inventory or a checkpoint product.
        A bindings;
        for(const auto index:frame_order) {
            const auto& frame=plan.frames->rows[index];
            const auto& key=result.frame_operation_keys[index];
            bindings.emplace_back(O{{"source_index",I(frame.source_index)},
                {"thread_id",frame.tid},{"start_ns",frame.start_ns},{"end_ns",frame.end_ns},
                {"operation_alignment",O{
                    {"status",key.empty()?"unmatched":"matched"},{"reason",frame_reasons[index]}}}});
        }
        result.document=O{{"operation_page_enabled",false},
            {"operation_frame_observations",O{{"rows",V(std::move(bindings))}}}};
        return result;
    }
    progress.reset("operation_projection","operations",result.operations.size());
    std::map<std::tuple<std::size_t,I,I>,std::string> frame_names;
    for(std::size_t index=0;index<plan.scopes.size()&&index<evidence.scopes.size();++index) {
        const auto& scope=plan.scopes[index];const auto* measured=evidence.scopes[index].get();
        if(!measured||!measured->source_calls.data||!measured->calls.data||!measured->names.data||
           measured->source_calls.size%2||measured->calls.size%9||
           measured->source_calls.size/2!=measured->calls.size/9)continue;
        for(std::size_t call=0;call<measured->source_calls.size/2;++call) {
            const auto source_call=measured->source_calls.data[call*2+1];
            const auto name_index=measured->calls.data[call*9+6];
            if(source_call<0||name_index<0||static_cast<std::size_t>(name_index)>=measured->names.size)continue;
            frame_names.emplace(std::make_tuple(scope.source_index,scope.tid,source_call),
                measured->names.data[static_cast<std::size_t>(name_index)]);
        }
    }
    // Resolve missing names in the already sorted source order, before the
    // separate assigned/unassigned projections. Keep one lease at a time and
    // retain only names, never event rows or a Store across source groups.
    std::vector<std::optional<std::string>> resolved_names(frame_count);
    {
        std::vector<std::uint8_t> required(frame_count,0);
        for(std::size_t op=0;op<members.size();++op)for(const auto index:members[op])
            required[index]=result.operations[op].side!="baseline"||plan.comparison_detail_required(index);
        for(const auto i:frame_order)if(result.frame_operation_keys[i].empty())
            required[i]=source_side(sources,plan.frames->rows[i].source_index)!="baseline"||plan.comparison_detail_required(i);
        std::optional<SourceLease> lease;
        std::size_t source_index=sources.entries.size();
        for(const auto index:frame_order) {
            check_cancelled(control);
            const auto& frame=plan.frames->rows[index];
            if(source_index!=frame.source_index) {
                lease.reset();source_index=frame.source_index;
            }
            if(!required[index]||frame.source_index>=sources.entries.size()||frame.source_call<0)continue;
            const auto key=std::make_tuple(frame.source_index,frame.tid,frame.source_call);
            if(frame_names.count(key))continue;
            if(!lease)lease.emplace(sources.acquire(frame.source_index));
            if(!lease->store)continue;
            const auto& calls=lease->store->function_rows(frame.tid);
            if(std::size_t(frame.source_call)<calls.size())
                resolved_names[index]=calls[std::size_t(frame.source_call)].name;
        }
    }
    A operation_rows,unassigned_frame_rows,operation_frame_rows,operation_coverage;
    std::map<std::size_t,std::pair<std::int64_t,std::int64_t>> frame_counts_by_source;
    using FrameKey=std::tuple<std::size_t,I,I,I>;
    std::map<FrameKey,std::string> assigned_frame_operations;
    for(std::size_t i=0;i<frame_count;++i)if(!result.frame_operation_keys[i].empty()) {
        const auto& frame=plan.frames->rows[i];
        assigned_frame_operations.emplace(FrameKey{frame.source_index,frame.tid,frame.start_ns,frame.end_ns},
            result.frame_operation_keys[i]);
    }
    std::set<std::string> focus;
    for(const auto& selected:plan.scopes) {
        const auto& observation=selected.observation;
        const auto side=observation_side(observation).empty()?source_side(sources,selected.source_index):observation_side(observation);
        if(side=="target")for(const auto& link:selected.frame_links) {
            const auto found=assigned_frame_operations.find({selected.source_index,link.tid,link.start_ns,link.end_ns});
            if(found!=assigned_frame_operations.end())focus.insert(found->second);
        }
        const auto* scope=observation_scope(observation);if(!scope||!object(scope))continue;
        const auto id=operation_identity(enrich_operation_scope(*scope,&observation,
            descriptor(sources,selected.source_index)),observation_side(observation));
        if(!id.empty()&&side=="target")focus.insert(id);
    }
    for(std::size_t op=0;op<result.operations.size();++op) {
        ProgressItems::Item completed(progress,op+1);
        const auto& operation=result.operations[op];
        A frame_ids;std::int64_t op_normal=0,op_anomaly=0,op_unknown=0;
        for(const auto index:members[op]) {
            const auto& frame=plan.frames->rows[index];
            const auto source=frame.source_index<sources.entries.size()?source_id(sources,frame.source_index):std::string();
            if(frame.detection_state<0)++op_unknown;
            else if(frame.detection_state==0)++op_normal;
            else ++op_anomaly;
            ++frame_counts_by_source[frame.source_index].first;
            ++frame_counts_by_source[frame.source_index].second;
            O item{{"source_index",static_cast<std::int64_t>(frame.source_index)},
                {"thread_id",frame.tid},{"frame_identity",frame.frame_identity},
                {"source_call",frame.source_call},{"start_ns",frame.start_ns},
                {"end_ns",frame.end_ns},{"detection_state",frame.detection_state}};
            O projected{{"source_id",source},{"source_index",static_cast<std::int64_t>(frame.source_index)},
                {"side",operation.side},{"operation_id",operation.identity},{"thread_id",frame.tid},
                {"frame_identity",frame.frame_identity},{"source_call",frame.source_call},
                {"start_ns",frame.start_ns},{"end_ns",frame.end_ns},
                {"duration_ns",std::max<std::int64_t>(0,frame.end_ns-frame.start_ns)},
                {"detection_state",frame.detection_state},
                {"is_jank",frame.detection_state<0?V():V(frame.detection_state>0)},
                {"scope",operation.scope},{"operation_alignment",O{{"status","matched"},{"reason","matched"}}}};
            const auto name=frame_names.find(std::make_tuple(frame.source_index,frame.tid,frame.source_call));
            projected["name"]=name==frame_names.end()?V():V(name->second);
            if(name==frame_names.end()&&resolved_names[index])projected["name"]=std::move(*resolved_names[index]);
            // Timeline samples need only saved frame boundaries and detector
            // state. Count-only baselines must remain visible without asking
            // for function/state evidence or changing detail demand.
            // Target faults in other shards are known only at global reduction.
            operation_frame_rows.emplace_back(std::move(projected));
            frame_ids.emplace_back(std::move(item));

        }
        operation_rows.emplace_back(O{{"operation_id",operation.identity},
            {"source_id",operation.source_id},{"source_index",static_cast<std::int64_t>(operation.source_index)},
            {"side",operation.side},{"scope",operation.scope},{"status",operation.status},
            {"start_ns",operation.start_ns?V(*operation.start_ns):V()},
            {"end_ns",operation.end_ns?V(*operation.end_ns):V()},
            {"selected_as_problem_operation",focus.count(operation.identity)!=0},
            {"frame_count",static_cast<std::int64_t>(members[op].size())},
            {"normal_frames",op_normal},{"anomaly_frames",op_anomaly},{"unmeasured_frames",op_unknown},
            {"frames",V(std::move(frame_ids))}});
        operation_coverage.emplace_back(O{{"operation_id",operation.identity},{"source_id",operation.source_id},
            {"side",operation.side},{"scope",operation.scope},{"matched",static_cast<std::int64_t>(members[op].size())},
            {"omitted",0},{"normal_frames",op_normal},{"anomaly_frames",op_anomaly},
            {"unmeasured_frames",op_unknown},{"status",operation.status}});
    }
    for(const auto index:frame_order)if(result.frame_operation_keys[index].empty()) {
        const auto& frame=plan.frames->rows[index];
        if(source_side(sources,frame.source_index)=="baseline"&&!plan.comparison_detail_required(index)) {
            ++frame_counts_by_source[frame.source_index].first;continue;
        }
        const auto source=frame.source_index<sources.entries.size()?
            source_id(sources,frame.source_index):std::string();
        unassigned_frame_rows.emplace_back(O{{"source_id",source},
            {"source_index",static_cast<std::int64_t>(frame.source_index)},
            {"thread_id",frame.tid},{"frame_identity",frame.frame_identity},
            {"source_call",frame.source_call},{"start_ns",frame.start_ns},
            {"end_ns",frame.end_ns},{"detection_state",frame.detection_state}});
        // An unresolved operation does not invalidate the independently known
        // source case/execution. Retain those coordinates like apply_scopes;
        // never copy an operation label from a candidate or another capture.
        O known_scope;
        const auto source_scope=enrich_operation_scope(V::object(),nullptr,
            descriptor(sources,frame.source_index));
        for(const auto* field:{"application","test_case_name","test_case_execution_id"})
            if(has(source_scope,field))known_scope[field]=copy(get(source_scope,field));
        O projected{{"source_id",source},{"source_index",static_cast<std::int64_t>(frame.source_index)},
            {"side",frame.source_index<sources.entries.size()?V(source_side(sources,frame.source_index)):V()},
            {"thread_id",frame.tid},{"frame_identity",frame.frame_identity},{"source_call",frame.source_call},
            {"start_ns",frame.start_ns},{"end_ns",frame.end_ns},
            {"duration_ns",std::max<std::int64_t>(0,frame.end_ns-frame.start_ns)},
            {"detection_state",frame.detection_state},{"is_jank",frame.detection_state<0?V():V(frame.detection_state>0)},
            {"scope",known_scope.empty()?V():V(std::move(known_scope))},
            {"operation_alignment",O{{"status","unmatched"},{"reason",frame_reasons[index]}}}};
        const auto name=frame_names.find(std::make_tuple(frame.source_index,frame.tid,frame.source_call));
        projected["name"]=name==frame_names.end()?V():V(name->second);
        if(name==frame_names.end()&&resolved_names[index])projected["name"]=std::move(*resolved_names[index]);
        operation_frame_rows.emplace_back(std::move(projected));
        ++frame_counts_by_source[frame.source_index].first;
    }
    std::stable_sort(operation_frame_rows.begin(),operation_frame_rows.end(),[](const V& left,const V& right) {
        const auto left_source=int_at(left,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
        const auto right_source=int_at(right,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
        if(left_source!=right_source)return left_source<right_source;
        const auto left_key=std::make_tuple(int_at(left,"start_ns").value_or(0),
            int_at(left,"end_ns").value_or(0),int_at(left,"thread_id").value_or(0),
            int_at(left,"frame_identity").value_or(0));
        const auto right_key=std::make_tuple(int_at(right,"start_ns").value_or(0),
            int_at(right,"end_ns").value_or(0),int_at(right,"thread_id").value_or(0),
            int_at(right,"frame_identity").value_or(0));
        return left_key<right_key;
    });
    A alignment;
    std::vector<O> reason_counts(sources.entries.size());
    for(const auto i:frame_order)if(plan.frames->rows[i].source_index<reason_counts.size()) {
        auto& count=reason_counts[plan.frames->rows[i].source_index][frame_reasons[i]];
        count=V(count.integer()+1);
    }
    for(std::size_t source_index=0;source_index<sources.entries.size();++source_index) {
        const auto counts=frame_counts_by_source[source_index];
        if(counts.first==0)continue;
        const auto& clock=sources.entries.at(source_index).descriptor.at("clock_alignment");
        I bound_records=0;for(const auto& entry:operation_statuses[source_index])bound_records+=entry.second;
        alignment.emplace_back(O{{"source_id",source_id(sources,source_index)},
            {"side",source_side(sources,source_index)},
            {"observed",counts.first},{"matched",counts.second},
            {"unmatched",counts.first-counts.second},{"raw_available",true},
            {"catalog_records",operations?I(operations->size()):I(0)},{"bound_records",bound_records},
            {"eligible_records",I(operations_by_source[source_index].size())},
            {"clock_status",copy(get(clock,"status"))},{"clock_origin",copy(get(clock,"origin"))},
            {"offset_ns",copy(get(clock,"offset_ns"))},{"uncertainty_ns",copy(get(clock,"uncertainty_ns"))},
            {"reasons",std::move(reason_counts[source_index])}});
    }
    const V* config=manifest?get(*manifest,"config"):nullptr;
    const auto mode=config?first_string(get(*config,"jank_detection")?*get(*config,"jank_detection"):V::object(),{"mode"}):std::string();
    I count_only_baseline=0;
    for(std::size_t i=0;i<frame_count;++i)if(source_side(sources,plan.frames->rows[i].source_index)=="baseline"&&!plan.comparison_detail_required(i))++count_only_baseline;
    V observations=V(O{{"schema","operation-frame-observations/1"},
        {"events",project_operation_timeline_events(sources,plan,result,comparison_input,control)},
        {"rows",V(std::move(operation_frame_rows))},{"coverage",V(std::move(operation_coverage))},
        {"alignment",V(std::move(alignment))},{"behavior_findings",V::array()},
        {"omitted",0},{"unscoped",static_cast<std::int64_t>(selected_frame_count-assigned_count)},
        {"display_sampling",count_only_baseline?"all_assigned_and_detailed_unassigned":"none_all_observations"},
        {"count_only_baseline_frames",count_only_baseline},{"basis","native_frame_directory"},
        {"mode",mode.empty()?V("native"):V(mode)}});
    result.document=V(O{{"schema","operation-frame-inventory/1"},
        {"operation_count",static_cast<std::int64_t>(operation_rows.size())},
        {"operations",V(std::move(operation_rows))},
        {"unassigned_frame_observations",V(std::move(unassigned_frame_rows))},
        {"operation_frame_observations",std::move(observations)},
        {"frame_count",static_cast<std::int64_t>(selected_frame_count)},
        {"assigned_frames",static_cast<std::int64_t>(assigned_count)},
        {"unassigned_frames",static_cast<std::int64_t>(selected_frame_count-assigned_count)},
        {"normal_frames",static_cast<std::int64_t>(normal_count)},
        {"anomaly_frames",static_cast<std::int64_t>(anomaly_count)},
        {"unknown_frames",static_cast<std::int64_t>(unmeasured_count)},
        {"problem_operation_count",static_cast<std::int64_t>(focus.size())},
        {"matching_policy","same_source_half_open_interval/1"}});
    return result;
}

void apply_operation_detail_demand(ScopePlan& plan,const SourceSet& sources,
        const V& input,const ControlView& control) {
    const auto kind=str(input,"kind");
    if((!kind.empty()&&kind!="trace")||!plan.frames)return;
    const EvidenceSet empty;
    const auto bindings=build_operation_inventory(sources,plan,empty,input,control,true);
    ProgressItems progress(control.execution_progress,"operation_demand","frames",plan.frames->rows.size());
    struct Demand {I frames=0;bool uncertain=false,problem=false;};
    std::map<std::string,Demand> demand;
    bool target_seen=false,global_uncertain=false,global_problem=false;
    I target_frames=0;
    std::set<std::tuple<std::size_t,I,I,I>> selected_target_frames,baseline_fault_frames;
    for(const auto& scope:plan.scopes)if(source_side(sources,scope.source_index)=="baseline"&&
            observation_metric_kind(scope.observation,scope.purpose)=="jank") {
        baseline_fault_frames.emplace(scope.source_index,scope.tid,scope.start_ns,scope.end_ns);
        for(const auto& link:scope.frame_links)
            baseline_fault_frames.emplace(scope.source_index,link.tid,link.start_ns,link.end_ns);
    }
    for(const auto& source:sources.entries)if(first_string(source.descriptor,{"side","role"})=="target") {
        target_seen=true;global_uncertain|=!source.store;
    }
    for(const auto& op:bindings.operations)if(op.side=="target") {
        auto& item=demand[op.identity];
        item.uncertain|=op.status!="observed"||op.source_index>=sources.entries.size()||!sources.entries[op.source_index].store;
    }
    for(std::size_t i=0;i<plan.frames->rows.size();++i) {
        if((i&1023u)==0)progress.advance(i);
        if((i&1023u)==0)check_cancelled(control);
        const auto& frame=plan.frames->rows[i];
        if(source_side(sources,frame.source_index)!="target")continue;
        ++target_frames;global_uncertain|=frame.detection_state<0;global_problem|=frame.detection_state>0;
        const auto& key=bindings.frame_operation_keys[i];if(key.empty())continue;
        auto& item=demand[key];++item.frames;item.uncertain|=frame.detection_state<0;item.problem|=frame.detection_state>0;
    }
    progress.advance(plan.frames->rows.size());
    progress.reset("operation_fault_scopes","scopes",plan.scopes.size());
    std::size_t examined=0;
    // External observations can be authoritative even without a located frame.
    for(const auto& scope:plan.scopes) {
        ProgressItems::Item completed(progress,++examined);
        if(source_side(sources,scope.source_index)!="target"||
            observation_metric_kind(scope.observation,scope.purpose)!="jank")continue;
        global_problem=true;
        selected_target_frames.emplace(scope.source_index,scope.tid,scope.start_ns,scope.end_ns);
        for(const auto& link:scope.frame_links)
            selected_target_frames.emplace(scope.source_index,link.tid,link.start_ns,link.end_ns);
        if(const auto* fields=observation_scope(scope.observation)) {
            const auto key=operation_identity(enrich_operation_scope(*fields,&scope.observation,
                descriptor(sources,scope.source_index)),"target");
            if(!key.empty())demand[key].problem=true;
        }
        for(const auto& op:bindings.operations)if(op.side=="target"&&op.source_index==scope.source_index&&
                op.start_ns&&op.end_ns&&scope.start_ns<*op.end_ns&&scope.end_ns>*op.start_ns)
            demand[op.identity].problem=true;
    }
    for(const auto& entry:demand)if(entry.second.frames>0&&!entry.second.uncertain&&!entry.second.problem)
        plan.comparison_count_only_operations.push_back(entry.first);
    const bool whole_normal=bindings.operations.empty()&&target_seen&&target_frames>0&&!global_uncertain&&!global_problem;
    plan.comparison_count_only_frames.assign(plan.frames->rows.size(),0);
    I count_only=0;
    progress.reset("frame_detail_selection","frames",plan.frames->rows.size());
    for(std::size_t i=0;i<plan.frames->rows.size();++i) {
        if((i&1023u)==0)progress.advance(i);
        const auto& frame=plan.frames->rows[i];const auto side=source_side(sources,frame.source_index);
        const auto& key=bindings.frame_operation_keys[i];
        const bool healthy_operation=!key.empty()&&std::binary_search(plan.comparison_count_only_operations.begin(),
            plan.comparison_count_only_operations.end(),key);
        const bool baseline_fault=side=="baseline"&&(frame.detection_state>0||baseline_fault_frames.count(
            {frame.source_index,frame.tid,frame.start_ns,frame.end_ns}));
        const bool light=!baseline_fault&&((side=="target"&&frame.detection_state==0&&!selected_target_frames.count(
            {frame.source_index,frame.tid,frame.start_ns,frame.end_ns}))||
            ((side=="target"||side=="baseline")&&(healthy_operation||whole_normal)));
        if(!light)continue;
        plan.comparison_count_only_frames[i]=1;++count_only;
        plan.comparison_count_only_ranges[{frame.source_index,frame.tid}].push_back({frame.start_ns,frame.end_ns});
    }
    progress.advance(plan.frames->rows.size());
    progress.reset("detail_range_merge","threads",plan.comparison_count_only_ranges.size());
    std::size_t merged=0;
    for(auto& entry:plan.comparison_count_only_ranges) {
        ProgressItems::Item completed(progress,++merged);
        auto& ranges=entry.second;std::sort(ranges.begin(),ranges.end());std::size_t n=0;
        for(const auto& range:ranges) {
            if(n&&range.first<=ranges[n-1].second)ranges[n-1].second=std::max(ranges[n-1].second,range.second);
            else ranges[n++]=range;
        }
        ranges.resize(n);
    }
    progress.reset("detail_scope_selection","scopes",plan.scopes.size());
    std::size_t selected=0;
    std::map<I,I> ordinals;std::vector<ScopeDescriptor> retained;
    for(auto& scope:plan.scopes) {
        ProgressItems::Item completed(progress,++selected);
        const auto metric=observation_metric_kind(scope.observation,scope.purpose);
        const bool skip=source_side(sources,scope.source_index)=="baseline"&&
            (metric=="jank_control"||metric=="frame_population")&&
            plan.comparison_count_only(scope.source_index,scope.tid,scope.start_ns,scope.end_ns);
        if(skip)continue;
        const auto old=scope.ordinal;scope.ordinal=retained.size();ordinals[I(old)]=I(scope.ordinal);
        retained.push_back(std::move(scope));
    }
    const auto removed=plan.scopes.size()-retained.size();plan.scopes=std::move(retained);
    plan.comparison_count_only_sources.assign(sources.entries.size(),0);
    std::vector<std::uint8_t> seen(sources.entries.size(),0),detailed(sources.entries.size(),0);
    for(std::size_t i=0;i<plan.frames->rows.size();++i) {
        const auto source=plan.frames->rows[i].source_index;seen.at(source)=1;
        detailed[source]|=plan.comparison_detail_required(i);
    }
    for(const auto& scope:plan.scopes)detailed.at(scope.source_index)=1;
    for(std::size_t source=0;source<sources.entries.size();++source)
        plan.comparison_count_only_sources[source]=seen[source]&&!detailed[source];
    const auto remap=[&](V& row) {
        const auto index=int_at(row,"scope_ordinal");if(!index)return;
        const I count=std::max<I>(1,int_at(row,"thread_count").value_or(1));I first=-1,kept=0;
        for(I offset=0;offset<count;++offset)if(const auto found=ordinals.find(*index+offset);found!=ordinals.end()) {
            if(first<0)first=found->second;
            ++kept;
        }
        if(first>=0)row["scope_ordinal"]=first;
        else {std::get<O>(row.data).erase("scope_ordinal");row["root_cause_analysis_skipped"]="target_operation_no_jank";}
        if(has(row,"thread_count"))row["thread_count"]=kept;
    };
    for(auto& row:plan.metric_associations.items())remap(row);
    for(auto& row:plan.external_frame_resolution.items())remap(row);
    plan.diagnostics["operation_detail_demand"]=O{{"policy","target-operation-demand/1"},
        {"count_only_frames",count_only},{"baseline_root_scopes_skipped",I(removed)},
        {"deferred_query_sources",I(std::count(plan.comparison_count_only_sources.begin(),plan.comparison_count_only_sources.end(),std::uint8_t(1)))},
        {"count_only_operations",I(plan.comparison_count_only_operations.size())}};
}

} // namespace perfsage::unit::operation_analysis
