#include "unit_fragments.h"
#include "unit_operations.h"
#include "unit_json.h"
#include <cctype>
#include <filesystem>
#include <iterator>
#include <regex>

namespace perfsage::unit {
namespace {
using namespace operation_analysis;
struct Fragment {
    std::size_t source=0;
    I index=0,tid=0,duration=0;
    const facts::Function* function=nullptr;
    std::shared_ptr<const facts::Function> retained_function;
    std::string source_id,side,key,name;
    std::shared_ptr<const V> signal;
};
double midpoint(std::vector<double> values) {
    if(values.empty())return 0;
    std::sort(values.begin(),values.end());const auto n=values.size();
    return n%2?values[n/2]:(values[n/2-1]+values[n/2])/2;
}
V numeric(double n) {
    if(std::isfinite(n)&&std::trunc(n)==n&&n<static_cast<double>((std::numeric_limits<I>::max)())&&
       n>=static_cast<double>((std::numeric_limits<I>::min)()))return V(static_cast<I>(n));
    return V(n);
}
std::string lower(std::string value) {
    for(auto& c:value)c=static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return value;
}
std::string normalize(std::string name) {
    // Same two regex alternatives as robust-anomaly/3; underscore/hash permit
    // a numeric suffix even when followed by an alphabetic character.
    std::string value;
    for(std::size_t i=0;i<name.size();) {
        if(!std::isdigit(static_cast<unsigned char>(name[i]))) {value+=name[i++];continue;}
        auto end=i;while(end<name.size()&&std::isdigit(static_cast<unsigned char>(name[end])))++end;
        const bool left=i==0||!std::isalpha(static_cast<unsigned char>(name[i-1]));
        const bool right=end==name.size()||!std::isalpha(static_cast<unsigned char>(name[end]));
        if(left&&(right||end-i>1)) {
            // Python's greedy first alternative can backtrack one digit to
            // satisfy its right lookahead. Preserve this historical identity.
            if(!right)--end;
            value+="{n}";i=end;
        } else if(i>0&&(name[i-1]=='_'||name[i-1]=='#')) {value+="{n}";i=end;}
        else value+=name[i++];
    }
    const auto first=value.find_first_not_of(" \t\r\n"),last=value.find_last_not_of(" \t\r\n");
    return first==std::string::npos?std::string():lower(value.substr(first,last-first+1));
}
bool contains(const std::string& value,std::initializer_list<const char*> tokens) {
    for(const auto* token:tokens)if(value.find(token)!=std::string::npos)return true;
    return false;
}
bool frame_like(const std::string& name) {
    return contains(lower(name),{"frame","timeline","expected","actual","jank","deadline","vsync","choreographer",
        "render","draw","traversal","measure","layout","present","gpu","surface","compose",
        "uitaskscheduler::flushtask","rsmainthread::processcommand","rsmainthread::docomposition","rsmainthread::calcocclusion"});
}
std::pair<std::string,std::string> phase_role(const std::string& name) {
    const auto value=lower(name);
    std::string phase=contains(value,{"vsync","choreographer","doframe"})?"frame_schedule":
        contains(value,{"measure","layout","traversal"})?"ui_traversal":
        contains(value,{"render","draw"})?"render":contains(value,{"present","surface","compose"})?"composition":
        contains(value,{"gpu"})?"gpu":"frame_related";
    const auto first=name.find_first_not_of(" \t\r\n"),last=name.find_last_not_of(" \t\r\n");
    const auto trimmed=first==std::string::npos?std::string():name.substr(first,last-first+1);
    const std::array<std::pair<const char*,const char*>,9> official{{
        {"OnVsyncEvent","frame_schedule"},{"FlushVsync","frame_schedule"},{"UITaskScheduler::FlushTask","ui_traversal"},
        {"FlushLayoutTask","ui_traversal"},{"FlushRenderTask","render"},{"FrameNode::RenderTask","render"},
        {"RSMainThread::ProcessCommand","composition"},{"RSMainThread::DoComposition","composition"},
        {"RSMainThread::CalcOcclusion","composition"}}};
    for(const auto& marker:official) {
        const std::string prefix=marker.first;
        if(trimmed.rfind(prefix,0)==0&&(trimmed.size()==prefix.size()||trimmed[prefix.size()]==' '||trimmed[prefix.size()]=='[')) {phase=marker.second;break;}
    }
    const auto role_value=value+" "+phase;
    const auto role=contains(role_value,{"expected"})?"expected":contains(role_value,{"actual"})?"actual":
        contains(role_value,{"jank","miss","deadline"})?"jank":contains(role_value,{"gpu"})?"gpu":
        contains(role_value,{"render_service","rsuni","rs ","h:render"})?"render_service":
        contains(role_value,{"choreographer","doframe","traversal","measure","layout"})?"ui":
        contains(role_value,{"present","surface","compose"})?"composition":phase;
    return {phase,role};
}
V aggregate_signal(const facts::Store& store,I tid) {
    static const std::array<const char*,4> names{{"running","runnable","sleep","d"}};
    std::array<double,4> times{};I count=0;
    for(const auto& state:store.state_rows(tid)) {
        ++count;if(state.kind>=1&&state.kind<=4)times[std::size_t(state.kind-1)]+=double(std::max<I>(0,state.end-state.start))/1e6;
    }
    if(!count)return V();
    O values;std::size_t dominant=0;for(std::size_t i=0;i<times.size();++i){values[names[i]]=times[i];if(times[i]>times[dominant])dominant=i;}
    return O{{"dominant_state",times[dominant]>0?V(names[dominant]):V()},
        {"state_time_ms",V(std::move(values))},{"pressure_time_ms",times[0]+times[1]+times[3]},
        {"interval_count",count},{"scope","whole_trace_non_causal_hint"}};
}
bool source_has_metric(const SourceEntry& source,const ScopePlan& plan,std::size_t source_index) {
    if(std::any_of(plan.scopes.begin(),plan.scopes.end(),[&](const auto& row){return row.source_index==source_index;}))return true;
    const auto id=str(source.descriptor,"source_id");
    const auto source_path=std::filesystem::u8path(str(source.descriptor,"path"));
    const std::set<std::string> aliases{id,source_path.filename().u8string(),source_path.stem().u8string()};
    for(const auto& metric:plan.metrics.items()) {
        if(str(metric,"side")!=str(source.descriptor,"side"))continue;
        if(str(metric,"source_id")==id)return true;
        if(const auto* locations=array(get(metric,"locations")))for(const auto& location:*locations) {
            if(str(location,"source_id")==id)return true;
            if(aliases.count(str(location,"trace_id")))return true;
            for(const auto* key:{"path","trace_path","original_path"}) {
                const auto path=str(location,key);if(path.empty())continue;
                if(path==str(source.descriptor,"path")||path==str(source.descriptor,"original_path"))return true;
            }
        }
    }
    return false;
}
} // namespace

std::string normalize_anomaly_name(const std::string& value) {return normalize(value);}

namespace {
std::vector<Fragment> collect_rows(const ScopePlan& plan,const SourceSet& sources,const Value& range_input,
        const Value& range_policy,const ControlView& control,bool force_candidates=false,bool details=true) {
    using namespace operation_analysis;
    std::vector<Fragment> fragments;
    const bool allowed=force_candidates||(str(range_input,"kind")=="trace"&&str(range_policy.at("jank_detection"),"mode")=="external"&&
        !(get(range_policy,"inputs")&&get(*get(range_policy,"inputs"),"unlabelled_fallback")&&
          !truthy(get(*get(range_policy,"inputs"),"unlabelled_fallback"))));
    if(allowed)for(std::size_t source_index=0;source_index<sources.entries.size();++source_index) {
        check_cancelled(control);
        if(!force_candidates&&source_has_metric(sources.entries.at(source_index),plan,source_index))continue;
        const auto source=sources.acquire(source_index);
        if(!source.store)continue;
        std::vector<Fragment> candidates,fallback;
        for(const auto& thread:source.store->function_threads()) {
            const auto* thread_name=source.store->thread_name(thread.first);
            if(thread_name&&lower(*thread_name)=="android.anim")continue;
            for(std::size_t index=0;index<thread.second.size();++index) {
                if((index&4095u)==0)check_cancelled(control);
                const auto& function=thread.second[index];
                Fragment row;row.source=source_index;row.index=source.store->metadata.at("source_ref_kind").text()=="sqlite_row_id"?function.line:I(index);
                row.tid=thread.first;row.function=&function;
                row.source_id=str(source.descriptor,"source_id");row.side=str(source.descriptor,"side");
                row.key=std::to_string(row.tid)+":"+std::to_string(row.index);
                row.duration=std::max<I>(0,function.end-function.start);
                if(frame_like(function.name)) {candidates.push_back(std::move(row));fallback.clear();}
                else if(candidates.empty()) {
                    // Only twenty fallback representatives can ever be used.
                    // Never duplicate the complete function population.
                    const auto insertion=std::find_if(fallback.begin(),fallback.end(),[&](const auto& old){return old.duration<row.duration;});
                    if(insertion!=fallback.end()||fallback.size()<20) {
                        fallback.insert(insertion,std::move(row));if(fallback.size()>20)fallback.pop_back();
                    }
                }
            }
        }
        if(candidates.empty()) {
            candidates=std::move(fallback);
        }
        // The global plan already owns population statistics. Formal replay
        // and normal controls need only candidate membership, not another
        // whole-thread state aggregation. Hydrate details only for retained
        // candidates, never for every discarded Trace function.
        if(details) {
            std::map<I,std::shared_ptr<const V>> signals;
            for(auto& row:candidates) {
                check_cancelled(control);row.name=normalize(row.function->name);
                auto found=signals.find(row.tid);
                if(found==signals.end()) {
                    auto value=aggregate_signal(*source.store,row.tid);
                    found=signals.emplace(row.tid,value.null()?std::shared_ptr<const V>{}:
                        std::make_shared<const V>(std::move(value))).first;
                }
                row.signal=found->second;
            }
        }
        // Unit-owned Stores outlive this candidate list. Copy envelopes only
        // for an explicit evicting cache, where the next source can invalidate
        // the borrowed function; ordinary version scans keep the original rows.
        if(sources.residency)for(auto& row:candidates) {
            row.retained_function=std::make_shared<const facts::Function>(*row.function);
            row.function=row.retained_function.get();
        }
        fragments.insert(fragments.end(),std::make_move_iterator(candidates.begin()),std::make_move_iterator(candidates.end()));
    }
    return fragments;
}
void append_fragment(ScopePlan& plan,const SourceSet& sources,const Fragment& row,const V& selection) {
    const auto& function=*row.function;const auto roles=phase_role(function.name);ScopeDescriptor scope;
    scope.ordinal=plan.scopes.size();scope.source_index=row.source;scope.tid=row.tid;
    scope.start_ns=(function.start/1000)*1000;
    const auto end_us=std::max(function.start/1000+1,function.end/1000);
    if(end_us>(std::numeric_limits<I>::max)()/1000)throw std::overflow_error("fragment query endpoint overflow");
    scope.end_ns=end_us*1000;scope.purpose="basic_investigation";
    const auto& descriptor=sources.entries.at(row.source).descriptor;
    const auto path=str(descriptor,"original_path").empty()?str(descriptor,"path"):str(descriptor,"original_path");
    scope.observation=O{{"observation_id",stable_integer_identity("observation",A{row.source_id,row.tid,row.index})},
        {"source_id",row.source_id},{"trace_id",std::filesystem::u8path(str(descriptor,"path")).stem().u8string()},
        {"side",row.side},{"thread_id",row.tid},{"metric_id",V()},{"metric_kind","basic_investigation"},{"count",0},
        {"scope",O{{"frame_phase",roles.first},{"frame_role",roles.second}}},{"start_ns",function.start},{"end_ns",function.end},
        {"evidence_refs",A{path,A{function.line,function.end_line}}},{"analysis_depth","shallow"},
        {"selection_hint",selection},{"selection",selection},
        {"normalized_function",row.name.empty()?normalize(function.name):row.name}};
    plan.scopes.push_back(std::move(scope));
}
} // namespace

Value collect_fragment_candidates(const SourceSet& sources,const Value& range_input,
        const Value& range_policy,const ControlView& control) {
    ScopePlan empty;empty.metrics=range_input.at("metrics").null()?V::array():range_input.at("metrics");
    const auto candidates=collect_rows(empty,sources,range_input,range_policy,control);
    A rows,identities,signals;std::set<std::pair<std::string,I>> seen_signals;
    for(const auto& source:sources.entries) {
        O identity;for(const auto* key:{"source_id","sha256","side","file_identity","plan_identity","test_case_name","test_case_execution_id"})
            if(!source.descriptor.at(key).null())identity[key]=source.descriptor.at(key);
        identities.emplace_back(std::move(identity));
    }
    for(const auto& row:candidates) {
        check_cancelled(control);
        rows.emplace_back(O{{"source_id",row.source_id},{"side",row.side},{"thread_id",row.tid},{"row_id",row.index},
            {"key",row.key},{"name",row.function->name},{"duration_ns",row.duration}});
        if(row.signal&&seen_signals.emplace(row.source_id,row.tid).second)
            signals.emplace_back(O{{"source_id",row.source_id},{"thread_id",row.tid},{"signal",*row.signal}});
    }
    return O{{"schema","native-fragment-candidates/1"},{"source_identities",V(std::move(identities))},
        {"rows",V(std::move(rows))},{"thread_signals",V(std::move(signals))}};
}

Value normal_control_observations(const SourceEntry& source,const Value& metrics,I maximum,const ControlView& control) {
    if(maximum<0)throw std::invalid_argument("max_normal_control_frames_per_source must be nonnegative");
    if(!source.store||str(source.descriptor,"side")!="target"||maximum==0)return V::array();
    const auto id=str(source.descriptor,"source_id");const auto path=std::filesystem::u8path(str(source.descriptor,"path"));
    const std::set<std::string> aliases{id,path.filename().u8string(),path.stem().u8string()};
    std::vector<std::pair<I,I>> windows;std::set<I> threads;std::vector<const V*> relevant;
    const auto time=[](const V& location,const char* name)->std::optional<I> {
        const auto* value=get(location,name);if(!value||!number(value))return {};
        const auto unit=str(location,"unit").empty()?"us":str(location,"unit");
        const I factor=unit=="ns"?1:unit=="us"?1000:unit=="ms"?1000000:0;if(!factor)return {};
        if(const auto integer_value=integer(value)) {
            if(*integer_value>(std::numeric_limits<I>::max)()/factor||*integer_value<(std::numeric_limits<I>::min)()/factor)return {};
            return *integer_value*factor;
        }
        const auto scaled=*number(value)*double(factor);
        if(!std::isfinite(scaled)||scaled>=double((std::numeric_limits<I>::max)())||scaled<double((std::numeric_limits<I>::min)()))return {};
        return I(scaled);
    };
    for(const auto& metric:metrics.items()) {
        if(str(metric,"side")!=str(source.descriptor,"side"))continue;
        bool applies=false;
        if(const auto* locations=array(get(metric,"locations")))for(const auto& location:*locations) {
            if(!aliases.count(str(location,"trace_id")))continue;
            applies=true;
            const auto start=time(location,"start"),end=time(location,"end");
            if(start&&end)windows.emplace_back(*start,*end);
            if(const auto tid=int_at(location,"thread_id"))threads.insert(*tid);
        }
        if(applies)relevant.push_back(&metric);
    }
    if(std::none_of(relevant.begin(),relevant.end(),[](const V* metric){return str(*metric,"metric_kind")=="jank";}))return V::array();
    std::optional<I> threshold;bool threshold_proven=true,found_jank=false;
    for(const auto* metric:relevant)if(str(*metric,"metric_kind")=="jank") {
        const auto value=int_at(*metric,"threshold_ns");
        if(str(*metric,"metric_definition_id")!="frame_duration"||!value||(found_jank&&threshold!=value))threshold_proven=false;
        if(!found_jank)threshold=value;found_jank=true;
    }
    std::sort(windows.begin(),windows.end());std::vector<std::pair<I,I>> merged;
    for(const auto& window:windows) {
        if(merged.empty()||window.first>merged.back().second)merged.push_back(window);else merged.back().second=std::max(merged.back().second,window.second);
    }
    SourceSet one;one.entries.push_back(source);ScopePlan empty;empty.metrics=V::array();
    auto candidates=collect_rows(empty,one,V::object(),V::object(),control,true,false);
    candidates.erase(std::remove_if(candidates.begin(),candidates.end(),[&](const Fragment& row) {
        if(!threads.empty()&&!threads.count(row.tid))return true;
        const auto& function=*row.function;if(function.end<=function.start)return true;
        const auto overlap=std::lower_bound(merged.begin(),merged.end(),function.start,[](const auto& window,I start){return window.second<=start;});
        return overlap!=merged.end()&&overlap->first<function.end;
    }),candidates.end());
    std::sort(candidates.begin(),candidates.end(),[](const Fragment& a,const Fragment& b) {
        return std::tie(a.function->start,a.tid,a.index)<std::tie(b.function->start,b.tid,b.index);
    });
    std::vector<std::size_t> positions;
    if(candidates.size()>std::size_t(maximum)) {
        for(I n=0;n<maximum;++n) {
            const auto position=std::size_t(std::nearbyint(double(n)*double(candidates.size()-1)/double(std::max<I>(1,maximum-1))));
            if(positions.empty()||positions.back()!=position)positions.push_back(position);
        }
    } else for(std::size_t n=0;n<candidates.size();++n)positions.push_back(n);
    A observations;
    for(const auto position:positions) {
        const auto& row=candidates[position];const auto& function=*row.function;const auto roles=phase_role(function.name);
        const V hint=O{{"selected",false},{"kind","normal_frame_control"},{"reason","bounded_same_trace_control; outcome_requires_proof"}};
        const auto original=str(source.descriptor,"original_path");
        observations.emplace_back(O{{"observation_id",stable_integer_identity("normal-frame-control",A{id,row.tid,row.index,function.start,function.end})},
            {"source_id",id},{"trace_id",path.stem().u8string()},{"side","target"},{"thread_id",row.tid},{"metric_id",V()},
            {"metric_kind","jank_control"},{"count",0},{"scope",O{{"frame_phase",roles.first},{"frame_role",roles.second}}},
            {"control_status",threshold_proven&&threshold&&function.closed&&function.end-function.start<=*threshold?"normal_verified":"unlabelled"},
            {"start_ns",function.start},{"end_ns",function.end},{"evidence_refs",A{original.empty()?str(source.descriptor,"path"):original,A{function.line,function.end_line}}},
            {"analysis_depth","shallow"},{"selection_hint",hint},{"selection",hint}});
    }
    return V(std::move(observations));
}

void plan_unlabelled_scopes(ScopePlan& plan,const SourceSet& sources,const Value& range_input,
        const Value& range_policy,const ControlView& control) {
    using namespace operation_analysis;
    const auto* budgets=get(range_policy,"budgets");
    const auto* maximum_value=budgets?get(*budgets,"max_unlabelled_observations"):nullptr;
    if(maximum_value&&!integer(maximum_value))throw std::invalid_argument("max_unlabelled_observations must be a positive integer");
    const auto maximum=integer(maximum_value).value_or(2000);
    if(maximum<1)throw std::invalid_argument("max_unlabelled_observations must be a positive integer");
    const auto* frozen_plan=get(range_input,"fragment_plan");
    auto fragments=collect_rows(plan,sources,range_input,range_policy,control,false,
        !(frozen_plan&&object(frozen_plan)));
    if(const auto* frozen=get(range_input,"fragment_plan");frozen&&object(frozen)) {
        if(str(*frozen,"schema")!="native-fragment-plan/1"||str(*frozen,"plan_identity").empty())
            throw std::invalid_argument("global fragment plan identity is missing");
        std::map<std::string,V> identities;
        if(const auto* rows=array(get(*frozen,"source_identities")))for(const auto& row:*rows) {
            const auto id=str(row,"source_id");if(id.empty()||!identities.emplace(id,row).second)
                throw std::invalid_argument("global fragment source identity is duplicated or missing");
        }
        const auto* by_source=get(*frozen,"by_source");
        if(!by_source||!object(by_source))throw std::invalid_argument("global fragment plan selections are missing");
        std::map<std::string,std::set<std::string>> matched;
        for(const auto& source:sources.entries) {
            const auto id=str(source.descriptor,"source_id");const auto identity=identities.find(id);
            if(identity==identities.end())throw std::invalid_argument("source is outside global fragment plan");
            for(const auto& [key,value]:*object(&identity->second))if(source.descriptor.at(key).json()!=value.json())
                throw std::invalid_argument("source differs from global fragment plan identity: "+key);
        }
        for(const auto& row:fragments)if(const auto* selected=get(*by_source,row.source_id))
            if(const auto* selection=get(*selected,row.key)) {
                if(int_at(*selection,"population_duration_ns")!=row.duration)
                    throw std::invalid_argument("global fragment selection differs from source facts");
                append_fragment(plan,sources,row,*selection);matched[row.source_id].insert(row.key);
            }
        for(const auto& source:sources.entries)if(source.store) {
            const auto id=str(source.descriptor,"source_id");const auto* selections=get(*by_source,id);
            if(selections&&object(selections)&&object(selections)->size()!=matched[id].size())
                throw std::invalid_argument("global fragment selection is not present in source facts");
        }
        auto inventory=frozen->at("inventory");if(!object(&inventory)||int_at(inventory,"budget")!=maximum)
            throw std::invalid_argument("global fragment budget differs from frozen configuration");
        inventory["global_plan_identity"]=frozen->at("plan_identity");
        if(const auto* fact_sources=get(plan.fragment_inventory,"sources")) {
            plan.frame_inventory["source_fact_inventory"]=*fact_sources;inventory["sources"]=*fact_sources;
        }
        plan.fragment_inventory=std::move(inventory);return;
    }
    struct Wanted {std::size_t row=0;int priority=0;std::string reason;V selection;};
    std::map<std::pair<std::string,std::string>,Wanted> wanted;
    std::map<std::string,std::map<std::string,std::vector<std::size_t>>> cohorts;
    std::map<std::string,std::vector<std::size_t>> by_source;
    for(std::size_t i=0;i<fragments.size();++i){cohorts[fragments[i].name][fragments[i].side].push_back(i);by_source[fragments[i].source_id].push_back(i);}
    const auto remember=[&](std::size_t index,int priority,const std::string& reason,V selection) {
        const auto& row=fragments[index];const auto key=std::make_pair(row.source_id,row.key);
        if(row.signal)selection["aggregate_signal"]=*row.signal;
        const auto found=wanted.find(key);
        if(found==wanted.end()||priority<found->second.priority)wanted[key]={index,priority,reason,std::move(selection)};
    };
    const auto durations=[&](const std::vector<std::size_t>& rows) {std::vector<double> values;for(auto index:rows)values.push_back(double(fragments[index].duration));return values;};
    A summaries;std::set<std::pair<std::string,std::string>> anomaly_keys;
    for(auto& cohort_entry:cohorts) {
        const auto& name=cohort_entry.first;auto& sides=cohort_entry.second;
        check_cancelled(control);auto& target=sides["target"];auto& baseline=sides["baseline"];
        for(auto* rows:{&target,&baseline})std::sort(rows->begin(),rows->end(),[&](auto a,auto b) {
            return std::tie(fragments[a].duration,fragments[a].source_id,fragments[a].key)<std::tie(fragments[b].duration,fragments[b].source_id,fragments[b].key);
        });
        const auto& reference=!baseline.empty()?baseline:target;
        const bool sufficient=!baseline.empty()||target.size()>=5;
        const std::string mode=!baseline.empty()?"baseline_robust":sufficient?"single_side_robust":"insufficient_reference";
        const auto reference_count=sufficient?reference.size():0;
        double threshold=0;
        if(sufficient) {const auto values=durations(reference);const auto center=midpoint(values);std::vector<double> deviations;
            for(const auto value:values)deviations.push_back(std::abs(value-center));
            threshold=center+std::max({3*1.4826*midpoint(deviations),std::abs(center)*.10,1000.0});}
        const auto selection=[&](std::size_t index,bool selected,const std::string& reason) {
            return V(O{{"selected",selected},{"kind",mode},{"threshold_ns",sufficient?numeric(threshold):V()},
                {"delta_over_threshold_ns",sufficient?numeric(double(fragments[index].duration)-threshold):V()},
                {"reference_count",I(reference_count)},{"normalized_function",name},{"reason",reason}});
        };
        I anomalies=0;
        for(auto index:target)if(sufficient&&fragments[index].duration>threshold) {
            ++anomalies;anomaly_keys.emplace(fragments[index].source_id,fragments[index].key);
            remember(index,0,"robust_anomaly",selection(index,true,"duration_above_robust_threshold"));
        }
        for(const auto& side:std::array<std::pair<const std::vector<std::size_t>*,const char*>,2>{{{&target,"normal_target_representative"},{&baseline,"baseline_representative"}}}) {
            if(side.first->empty())continue;const auto center=midpoint(durations(*side.first));
            const auto found=std::min_element(side.first->begin(),side.first->end(),[&](auto a,auto b) {
                return std::make_tuple(std::abs(double(fragments[a].duration)-center),fragments[a].source_id,fragments[a].key)<
                    std::make_tuple(std::abs(double(fragments[b].duration)-center),fragments[b].source_id,fragments[b].key);
            });remember(*found,1,side.second,selection(*found,false,side.second));
        }
        summaries.emplace_back(O{{"normalized_function",name},{"target_count",I(target.size())},{"baseline_count",I(baseline.size())},
            {"reference_count",I(reference_count)},{"selection_kind",mode},{"threshold_ns",sufficient?numeric(threshold):V()},
            {"target_anomaly_count",anomalies},{"target_duration_median_ns",target.empty()?V():numeric(midpoint(durations(target)))},
            {"baseline_duration_median_ns",baseline.empty()?V():numeric(midpoint(durations(baseline)))}});
    }
    for(const auto& source_entry:by_source) {
        const auto& source=source_entry.first;const auto& rows=source_entry.second;
        if(std::any_of(wanted.begin(),wanted.end(),[&](const auto& row){return row.first.first==source;}))continue;
        const auto found=std::max_element(rows.begin(),rows.end(),[&](auto a,auto b){return std::tie(fragments[a].duration,fragments[a].key)<std::tie(fragments[b].duration,fragments[b].key);});
        remember(*found,2,"source_representative",O{{"selected",false},{"kind","insufficient_reference"},{"threshold_ns",V()},
            {"delta_over_threshold_ns",V()},{"reference_count",0},{"normalized_function",fragments[*found].name},{"reason","source_representative"}});
    }
    std::vector<Wanted> ranked;for(const auto& row:wanted)ranked.push_back(row.second);
    std::sort(ranked.begin(),ranked.end(),[&](const auto& a,const auto& b) {
        const auto& left=fragments[a.row];const auto& right=fragments[b.row];
        const auto pressure=[](const Fragment& row){return row.signal?num_at(*row.signal,"pressure_time_ms").value_or(0):0;};
        return std::make_tuple(a.priority,-left.duration,-pressure(left),left.source_id,left.key)<
            std::make_tuple(b.priority,-right.duration,-pressure(right),right.source_id,right.key);
    });
    const auto materialized=std::min<std::size_t>(ranked.size(),static_cast<std::size_t>(maximum));
    std::set<std::string> selected_sources;I selected_anomalies=0;
    // Preserve source/candidate order, independently from budget priority.
    std::map<std::pair<std::string,std::string>,Wanted> selected;
    for(std::size_t i=0;i<materialized;++i)selected.emplace(std::make_pair(fragments[ranked[i].row].source_id,fragments[ranked[i].row].key),ranked[i]);
    for(const auto& row:fragments) {
        const auto key=std::make_pair(row.source_id,row.key);const auto found=selected.find(key);if(found==selected.end())continue;
        check_cancelled(control);
        auto selection=found->second.selection;selection["materialization_reason"]=found->second.reason;selection["population_duration_ns"]=row.duration;
        selected_sources.insert(row.source_id);selected_anomalies+=anomaly_keys.count(key)?1:0;
        append_fragment(plan,sources,row,selection);
    }
    auto inventory=V(O{{"status",fragments.empty()?"not_applicable":ranked.size()>materialized?"budget_exhausted":"complete"},
        {"candidate_fragments",I(fragments.size())},{"candidate_sources",I(by_source.size())},{"cohorts",V(std::move(summaries))},
        {"planned_fragments",I(ranked.size())},{"materialized_fragments",I(materialized)},
        {"summarized_only_fragments",I(fragments.size()-materialized)},{"normal_fragments_not_planned",I(fragments.size()-ranked.size())},
        {"omitted_planned_fragments",I(ranked.size()-materialized)},{"selected_anomaly_fragments",I(anomaly_keys.size())},
        {"materialized_anomaly_fragments",selected_anomalies},{"omitted_anomaly_fragments",I(anomaly_keys.size())-selected_anomalies},
        {"materialized_sources",I(selected_sources.size())},{"omitted_sources",I(by_source.size()-selected_sources.size())},{"budget",maximum}});
    if(const auto* fact_sources=get(plan.fragment_inventory,"sources")) {
        plan.frame_inventory["source_fact_inventory"]=*fact_sources;
        inventory["sources"]=*fact_sources; // Existing native fact-receipt compatibility, not candidate counts.
    }
    plan.fragment_inventory=std::move(inventory);
}
} // namespace perfsage::unit
