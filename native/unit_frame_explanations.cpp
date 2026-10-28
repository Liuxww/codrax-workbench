#include "unit_frame_explanations.h"
#include "unit_conclusion_impact.h"
#include "function_load_identity.h"
#include "unit_operations.h"
#include "unit_json.h"
#include "marker_semantics.h"
#include <regex>
#include <set>
#include <numeric>
#include <sstream>
#include <iomanip>
#include <locale>

PERFSAGE_KERNEL int perfsage_exclusive_projection(const std::int64_t*,const std::int64_t*,std::size_t,
    const std::int64_t*,const std::int64_t*,const std::int64_t*,const std::int64_t*,std::size_t,
    const std::int64_t*,std::size_t,std::int64_t*);

namespace perfsage::unit {
namespace {
using namespace operation_analysis;
constexpr I maximum=9007199254740991LL;
const V& field(const V& v,const std::string& name) {const auto* p=get(v,name);static const V missing;return p?*p:missing;}
const A& rows(const V& v) {const auto* p=array(&v);static const A empty;return p?*p:empty;}
I integer_or(const V& v,I fallback=0) {return integer(&v).value_or(fallback);}
bool flag(const V& v,bool fallback=false) {return boolean(&v,fallback);}
std::string fixed(double number,int precision) {std::ostringstream out;out.imbue(std::locale::classic());out<<std::fixed<<std::setprecision(precision)<<number;return out.str();}
bool non_stack(const V& f) {
    return non_stack_marker(str(f,"name"),truthy(get(f,"async_marker"))||truthy(get(f,"is_async")))||
        str(f,"kind")=="counter"||str(f,"kind")=="async"||str(f,"marker_type")=="C"||
        str(f,"marker_type")=="S"||str(f,"marker_type")=="F"||str(f,"ph")=="C"||str(f,"ph")=="S"||str(f,"ph")=="F";
}
bool work(const V& f) {
    return !non_stack(f)&&!binder_transport_wrapper(str(f,"name"))&&!frame_envelope_wrapper(str(f,"name"));
}
bool common_phase(const std::string& name) {
    static const std::regex pattern("^(?:H:)?(?:Choreographer#doFrame|ReceiveVsync|doFrame|inflate|measure|layout|draw|traversal|animation|dispatch|performTraversals|Record View#|ViewRootImpl)",std::regex::icase);
    return std::regex_search(name,pattern);
}
std::string tid_key(const V& row) {return field(row,"thread_id").null()?"":string(get(row,"thread_id"));}
std::string id_key(const V& row,const char* name) {return tid_key(row)+"|"+field(row,name).json();}
std::string call_key(const V& row) {
    if(const auto* id=get(row,"call_identity");id&&!id->null())return id->json();
    if(const auto* id=get(row,"id");id&&!id->null())return id->json();
    return V(A{V("anonymous"),field(row,"name"),field(row,"start_ns"),field(row,"end_ns")}).json();
}
I checked_add(I a,I b) {if(a<0||b<0||a>maximum-b)throw std::invalid_argument("frame work measurement outside exact integer range");return a+b;}
const V& facts(const V& finding) {
    const auto& native=field(finding,"native_frame_work_facts");
    return object(&native)?native:field(finding,"result");
}
bool raw_available(const V& finding) {
    // Saved result.functions is a grouped report projection, not a raw call
    // graph. Never reinterpret it as complete ancestry on resumed runs.
    const auto& bounded=field(finding,"native_frame_work_facts");
    if(!object(&bounded))return false;
    const auto* calls=array(get(bounded,"functions"));
    if(!calls)return false;
    return std::all_of(calls->begin(),calls->end(),[](const V& row){return object(&row)!=nullptr;});
}
const V& functions(const V& finding) {return field(facts(finding),"functions");}
const V& running(const V& finding) {
    const auto& f=facts(finding);const auto& direct=field(f,"target_running_intervals");
    return !direct.null()?direct:field(field(f,"resource_context"),"target_running_intervals");
}
I threshold(const V& finding,const V&) {
    return perfsage::unit::scoped_impact_threshold(finding);
}

V frame_policy(const V& finding,const V& fallback) {
    const auto& supplementary=field(finding,"supplementary_policy");if(truthy(&supplementary))return supplementary;
    const auto& frequency=field(finding,"frequency_policy");return truthy(&frequency)?frequency:fallback;
}
const V* display_hypothesis(const V& finding) {
    std::vector<const V*> hypotheses;for(const auto* key:{"hypotheses","validation_hypotheses"})
        for(const auto& row:rows(field(finding,key)))if(!truthy(get(row,"supplementary"))&&str(row,"source")!="codrax"&&str(row,"source")!="llm")hypotheses.push_back(&row);
    for(const auto* row:hypotheses)if(str(*row,"status")=="supported"&&str(*row,"mechanism")!="unknown")return row;
    for(const auto* primary:hypotheses) {
        const auto& analysis=field(*primary,"state_analysis");std::set<std::string> selected;
        for(const auto* key:{"selected_states","switching_states"})for(const auto& state:rows(field(analysis,key)))selected.insert(string(&state));
        for(const auto& row:rows(field(analysis,"branches"))) {
            if(has(analysis,"selected_states")&&!selected.count(str(row,"state")))continue;
            if(str(row,"status")=="supported"&&str(row,"source")!="codrax"&&str(row,"mechanism")!="unknown")return &row;
        }
    }
    return hypotheses.empty()?nullptr:hypotheses.front();
}
V scope_key(const V& finding) {
    const auto& scope=field(finding,"scope");const auto& result=field(finding,"result");
    auto platform=str(scope,"platform");if(platform=="aosp")platform="android";
    auto app=str(scope,"application");if(app.empty())app=str(result,"process_name");if(app.empty())app=str(finding,"process_name");
    auto role=str(result,"thread_role");if(role.empty())role=str(scope,"thread_role");if(role.empty())role="main";
    return A{platform,app,field(scope,"test_case").null()?V(""):field(scope,"test_case"),
        field(scope,"operation").null()?V(""):field(scope,"operation"),role};
}
struct PhaseLoads {bool available=false,descendants_complete=true;V loads=V::array();A descendants;};
PhaseLoads phase_loads(const V& finding,const std::string& phase,const ControlView& control) {
    PhaseLoads output;const auto& raw=facts(finding);
    if(truthy(get(raw,"functions_truncated"))||truthy(get(raw,"truncated")))return output;
    const auto left=integer(&field(finding,"start_ns")),right=integer(&field(finding,"end_ns"));
    if(!left||!right)return output;
    const auto& calls=rows(functions(finding));std::map<std::string,const V*> indexed;
    for(const auto& row:calls)if(!field(row,"id").null())indexed[id_key(row,"id")]=&row;
    std::map<std::string,const V*> roots;
    for(const auto& entry:indexed) {
        const auto& row=*entry.second;
        if(frame_marker_template(str(row,"name"))==phase&&flag(field(row,"complete"))&&
           flag(field(row,"marker_complete"),true)&&flag(field(row,"scheduler_coverage_complete"),true)&&
           has(field(row,"states_ns"),"running")&&!non_stack(row)&&
           *left<=integer_or(field(row,"start_ns"))&&integer_or(field(row,"start_ns"))<integer_or(field(row,"end_ns"))&&integer_or(field(row,"end_ns"))<=*right)
            roots[entry.first]=&row;
    }
    if(roots.empty())return output;A selected;
    for(const auto& row:calls) {
        const auto identity=id_key(row,"id");if(roots.count(identity)){selected.push_back(row);continue;}
        auto parent=id_key(row,"parent_id");std::set<std::string> visited;
        while(indexed.count(parent)&&visited.insert(parent).second) {
            const auto root=roots.find(parent);
            if(root!=roots.end()) {
                const auto& r=*root->second;
                if(integer_or(field(r,"start_ns"))<=integer_or(field(row,"start_ns"))&&
                   integer_or(field(row,"start_ns"))<integer_or(field(row,"end_ns"))&&
                   integer_or(field(row,"end_ns"))<=integer_or(field(r,"end_ns"))) {
                    selected.push_back(row);output.descendants.push_back(row);
                    if(!flag(field(row,"complete"))||!flag(field(row,"marker_complete"),true)||
                       !flag(field(row,"scheduler_coverage_complete"),true)||!has(field(row,"states_ns"),"running"))
                        output.descendants_complete=false;
                }
                break;
            }
            parent=id_key(*indexed.at(parent),"parent_id");
        }
    }
    std::map<std::string,std::pair<I,I>> grouped;
    const auto measured_work=exclusive_frame_work(selected,running(finding),control);
    for(const auto& load:rows(measured_work)) {
        const auto name=frame_marker_template(str(load,"name"));if(name==phase||common_phase(name))continue;
        auto& value=grouped[name];value.first=checked_add(value.first,integer_or(field(load,"running_ns")));
        value.second=checked_add(value.second,integer_or(field(load,"calls")));
    }
    A loads;for(const auto& entry:grouped)loads.emplace_back(O{{"name",entry.first},{"running_ns",entry.second.first},{"calls",entry.second.second}});
    output.available=true;output.loads=std::move(loads);return output;
}
struct References {I frames=0;std::map<std::string,std::pair<I,I>> functions;};
std::vector<std::vector<std::string>> profile_values(const V& profile) {
    std::map<std::tuple<std::string,I,I>,std::vector<std::string>> unique;
    for(const auto& frame:rows(field(profile,"frames"))) {
        std::set<std::string> names;for(const auto& name:rows(field(frame,"names")))names.insert(string(&name));
        unique[{str(frame,"trace_path_id"),integer_or(field(frame,"thread_id")),
            integer_or(field(frame,"_vnext_start_ns"),integer_or(field(frame,"kernel_time")))}]={names.begin(),names.end()};
    }
    std::vector<std::vector<std::string>> values;for(auto& frame:unique)values.push_back(std::move(frame.second));
    std::sort(values.begin(),values.end());return values;
}
std::string phase_group(const V& finding,const std::string& phase) {return V(A{scope_key(finding),phase}).json();}
V marker(const V& row,const V& finding) {return O{{"thread_id",field(row,"thread_id").null()?field(finding,"thread_id"):field(row,"thread_id")},
    {"name",field(row,"name")},{"start_ns",field(row,"start_ns")},{"end_ns",field(row,"end_ns")}};}
A rare_work(const V& finding,const V& history,const V& policy,const ControlView& control) {
    const auto& result=field(finding,"result");auto app=str(field(finding,"scope"),"application");
    if(app.empty())app=str(result,"process_name");if(app.empty())app=str(finding,"process_name");
    const auto& counts=field(field(history,app),"main");const I total=integer_or(field(counts,""));
    if(total<32)return {};A selected_functions;
    const auto tid=string(get(finding,"thread_id"));
    for(const auto& row:rows(functions(finding)))if(!has(row,"thread_id")||string(get(row,"thread_id"))==tid)selected_functions.push_back(row);
    const auto minimum=threshold(finding,policy);std::vector<std::pair<double,V>> candidates;
    const auto measured_work=exclusive_frame_work(selected_functions,running(finding),control);
    for(const auto& load:rows(measured_work)) {
        const auto name=str(load,"name"),pattern=frame_marker_template(name);
        if(perfsage::frame_envelope_wrapper(name)||!has(counts,pattern))continue;
        const auto seen=integer_or(field(counts,pattern));
        if(seen<0||seen>total)throw std::invalid_argument("invalid frozen marker presence counts");
        const auto prevalence=double(seen)/total;
        const auto amount=integer_or(field(load,"running_ns"));if(prevalence>.5||amount<minimum)continue;
        A markers;for(const auto& row:selected_functions)if(str(row,"name")==name&&flag(field(row,"complete"))&&
            flag(field(row,"marker_complete"),true)&&!non_stack(row)&&markers.size()<16)markers.push_back(marker(row,finding));
        const auto priority=amount*(1+std::log(double(total+1)/double(seen+1)));
        V cause=O{{"root_cause",name+"高负载"},{"root_cause_id","rare_work_"+sha256_bytes(pattern).substr(0,12)},
            {"source","trace_mechanism"},{"scheduler_state","running"},{"supplementary",true},{"impact_duration_ms",double(amount)/1000000.},
            {"evidence",name+"：独占 Running "+fixed(double(amount)/1000000.,2)+" ms，调用 "+std::to_string(integer_or(field(load,"calls")))+" 次；历史 "+std::to_string(total)+" 帧中出现 "+std::to_string(seen)+" 帧（"+fixed(prevalence*100,1)+"%）。低频仅用于优先调查，影响依据为本帧实际 Running。"},
            {"trace_markers",std::move(markers)},{"marker_prevalence",prevalence},{"investigation_priority",priority}};
        candidates.emplace_back(priority,std::move(cause));
    }
    std::stable_sort(candidates.begin(),candidates.end(),[](const auto& a,const auto& b){return a.first>b.first;});
    A result_rows;for(std::size_t i=0;i<std::min<std::size_t>(2,candidates.size());++i)result_rows.push_back(std::move(candidates[i].second));return result_rows;
}
std::string python_tuple(const std::string& a,const std::string& b) {
    const auto quoted=[](const std::string& text){const char quote=text.find(char(39))!=std::string::npos&&text.find(char(34))==std::string::npos?char(34):char(39);std::string out(1,quote);for(const auto c:text){if(c=='\n'){out+="\\n";continue;}if(c=='\r'){out+="\\r";continue;}if(c=='\t'){out+="\\t";continue;}if(static_cast<unsigned char>(c)<32||static_cast<unsigned char>(c)==127){const char* hex="0123456789abcdef";out+="\\x";out+=hex[(static_cast<unsigned char>(c)>>4)&15];out+=hex[static_cast<unsigned char>(c)&15];continue;}if(c==quote||c==char(92))out+=char(92);out+=c;}return out+quote;};
    return "("+quoted(a)+", "+quoted(b)+")";
}
A phase_work(const V& finding,const std::map<std::string,References>& references,const V& policy,const ControlView& control) {
    const auto* primary=display_hypothesis(finding);
    if(!primary||str(*primary,"mechanism")!="function_load"||str(*primary,"status")!="supported")return {};
    const auto& constraints=field(finding,"constraints");
    for(const auto& excluded:rows(field(constraints,"exclude_mechanisms")))if(string(&excluded)=="function_load")return {};
    if(const auto* allowed=array(get(constraints,"allowed_thread_ids"))) {
        bool found=false;const auto tid=integer_or(field(finding,"thread_id"));for(const auto& row:*allowed)if(integer(&row)&&integer_or(row)==tid)found=true;if(!found)return {};
    }
    auto name=str(field(*primary,"function_detail"),"name");if(name.empty())name=str(*primary,"function");
    const auto phase=frame_marker_template(name);if(!common_phase(phase))return {};
    const auto group=references.find(phase_group(finding,phase));if(group==references.end())return {};
    const auto measured=phase_loads(finding,phase,control);if(!measured.available)return {};
    std::vector<I> packed;std::vector<std::string> names;
    for(const auto& row:rows(measured.loads)) {names.push_back(str(row,"name"));const auto found=group->second.functions.find(names.back());const auto reference=found==group->second.functions.end()?std::pair<I,I>{0,0}:found->second;
        packed.insert(packed.end(),{integer_or(field(row,"running_ns")),integer_or(field(row,"calls")),reference.first,reference.second,I(names.size()-1)});
    }
    I selected=-1;if(perfsage_select_phase_work(packed.data(),names.size(),group->second.frames,threshold(finding,policy),&selected))throw std::runtime_error("native phase-work selector rejected measured facts");
    if(selected<0)return {};const auto i=std::size_t(selected);const auto amount=packed[i*5],calls=packed[i*5+1];
    const auto reference_running=double(packed[i*5+2])/group->second.frames,reference_calls=double(packed[i*5+3])/group->second.frames;
    const auto score=double(amount)*(std::max(0.,amount-reference_running)/std::max({double(amount),reference_running,1.})+
        std::max(0.,calls-reference_calls)/std::max({double(calls),reference_calls,1.}))/2.;
    A markers;for(const auto& row:measured.descendants)if(frame_marker_template(str(row,"name"))==names[i]&&
        flag(field(row,"complete"))&&flag(field(row,"marker_complete"),true)&&!non_stack(row)&&markers.size()<16)markers.push_back(marker(row,finding));
    return A{V(O{{"root_cause",phase+"阶段内"+names[i]+"执行占用突出"},{"root_cause_id","phase_work_"+sha256_bytes(python_tuple(phase,names[i])).substr(0,12)},
        {"source","trace_mechanism"},{"scheduler_state","running"},{"supplementary",true},{"explanation_of_primary",phase},{"impact_duration_ms",double(amount)/1000000.},
        {"trace_markers",std::move(markers)},{"evidence","阶段 "+phase+" 内，"+names[i]+" 调用 "+std::to_string(calls)+" 次，独占 Running "+fixed(double(amount)/1000000.,2)+" ms；同范围 "+std::to_string(group->second.frames)+" 个正常参考帧平均调用 "+fixed(reference_calls,2)+" 次、独占 Running "+fixed(reference_running/1000000.,2)+" ms。"},
        {"phase_work_detail",O{{"phase",phase},{"function",names[i]},{"calls",calls},{"running_ns",amount},{"reference_frames",group->second.frames},
            {"reference_mean_calls",reference_calls},{"reference_mean_running_ns",reference_running},{"weighted_score",score},{"duration_difference_weight",.5},{"call_difference_weight",.5}}}})};
}
} // namespace

std::string frame_marker_profile_digest(const Value& profile) {
    A values;for(const auto& names:profile_values(profile)){A row;for(const auto& name:names)row.emplace_back(name);values.emplace_back(std::move(row));}
    const auto compact=V(A{field(profile,"app"),field(profile,"role"),std::move(values)}).json();
    std::string spaced;bool quoted=false,escaped=false;
    for(const auto c:compact){spaced+=c;if(quoted){if(escaped)escaped=false;else if(c=='\\')escaped=true;else if(c=='"')quoted=false;}else if(c=='"')quoted=true;else if(c==',')spaced+=' ';}
    return sha256_bytes(spaced);
}
Value effective_frame_marker_history(Value history,const Value& batches,const Value& profiles) {
    if(!object(&history))history=V::object();std::set<std::string> seen;
    for(const auto& digest:rows(batches))seen.insert(string(&digest));
    for(const auto& profile:rows(profiles)) {
        const auto digest=frame_marker_profile_digest(profile);if(!seen.insert(digest).second)continue;
        const auto app=str(profile,"app"),role=str(profile,"role");const auto values=profile_values(profile);
        if(values.empty())continue;
        if(!has(history,app))history[app]=V::object();auto& application=history[app];
        if(!has(application,role))application[role]=V::object();auto& counts=application[role];
        counts[""]=checked_add(integer_or(field(counts,"")),I(values.size()));
        for(const auto& names:values)for(const auto& name:names)counts[name]=checked_add(integer_or(field(counts,name)),1);
    }
    return history;
}

std::string frame_marker_template(std::string text) {
    static const std::regex protected_numbers("(android\\s*[0-9]+|h26[45]|av1|gles\\s*[0-9]+|vulkan\\s*[0-9]+(?:\\.[0-9]+)*)",std::regex::icase);
    static const std::regex token("token=[^\\s}]+"),thread("(thread[_-])[0-9]+",std::regex::icase),number("[-+]?[0-9]+(?:\\.[0-9]+)?");
    text=std::regex_replace(text,token,"token=<instance>");std::vector<std::string> protected_values;std::string preserved;std::smatch match;auto tail=text;
    while(std::regex_search(tail,match,protected_numbers)){preserved+=match.prefix().str();preserved+=std::string(1,char(1))+char('A'+protected_values.size());protected_values.push_back(match.str());tail=match.suffix().str();}preserved+=tail;preserved=std::regex_replace(preserved,thread,"$1<instance>");std::string result;tail=preserved;
    while(std::regex_search(tail,match,number)) {
        result+=match.prefix().str();const auto previous=result.empty()?'\0':result.back();
        if((previous>='A'&&previous<='Z')||(previous>='a'&&previous<='z')) {
            // Python's negative lookbehind rejects this starting character,
            // not the entire digit run: e.g. api123 -> api1<number>.
            result+=match.str().front();tail=match.str().substr(1)+match.suffix().str();
        } else {result+="<number>";tail=match.suffix().str();}
    }result+=tail;
    for(std::size_t i=0;i<protected_values.size();++i){const auto marker=std::string(1,char(1))+char('A'+i);std::size_t at=0;while((at=result.find(marker,at))!=std::string::npos){result.replace(at,marker.size(),protected_values[i]);at+=protected_values[i].size();}}
    const auto start=result.find_first_not_of(" \r\n\t"),end=result.find_last_not_of(" \r\n\t");return start==std::string::npos?std::string():result.substr(start,end-start+1);
}

Value exclusive_frame_work(const Value& input,const Value& target_running_intervals,const ControlView& control) {
    std::map<std::string,A> threads;for(const auto& row:rows(input)) {
        if(!object(&row))throw std::invalid_argument("native frame work needs raw function objects");
        threads[tid_key(row)].push_back(row);
    }
    std::map<std::string,V> combined;
    for(const auto& thread:threads) {
        const auto& calls=thread.second;std::map<std::string,const V*> markers;
        for(const auto& row:calls)if(!work(row)&&!field(row,"id").null())markers[id_key(row,"id")]=&row;
        std::map<std::string,std::vector<const V*>> children;
        for(const auto& row:calls)if(work(row)) {
            auto parent=id_key(row,"parent_id");std::set<std::string> seen;
            while(markers.count(parent)&&seen.insert(parent).second)parent=id_key(*markers.at(parent),"parent_id");
            children[parent].push_back(&row);
        }
        std::vector<I> bounds,amounts,offsets{0},child_bounds,child_running,scheduler,identities;
        std::map<std::string,I> names,call_ids;std::vector<std::string> ordered_names;std::map<std::string,A> source_ids;
        std::size_t polled=0;
        for(const auto& row:calls) {
            if((polled++&1023u)==0)check_cancelled(control);
            if(!work(row)||!flag(field(row,"complete"))||!flag(field(row,"scheduler_coverage_complete"),flag(field(row,"complete"))))continue;
            const auto left=integer(&field(row,"start_ns")),right=integer(&field(row,"end_ns"));
            if(!left||!right||*left<0||*right<*left||*right>maximum)throw std::invalid_argument("invalid native frame-work function interval");
            bounds.insert(bounds.end(),{*left,*right});amounts.push_back(integer_or(field(field(row,"states_ns"),"running")));
            for(const auto* child:children[id_key(row,"id")]) {child_bounds.insert(child_bounds.end(),{
                integer_or(field(*child,"start_ns"),*left),integer_or(field(*child,"end_ns"),*right)});
                child_running.push_back(integer_or(field(field(*child,"states_ns"),"running")));}
            offsets.push_back(I(child_running.size()));auto name=perfsage::analysis::function_load_key(str(row,"name"));if(name.empty())name="未知叶子函数";
            const auto inserted=names.emplace(name,I(names.size()));if(inserted.second)ordered_names.push_back(name);
            if(!field(row,"id").null())source_ids[name].push_back(field(row,"id"));
            const auto call=call_ids.emplace(call_key(row),I(call_ids.size()));identities.insert(identities.end(),{inserted.first->second,call.first->second});
        }
        for(const auto& interval:rows(target_running_intervals)) {
            if(threads.size()>1&&tid_key(interval)!=thread.first)continue;
            if(const auto* span=array(&interval);span&&span->size()>=2) {scheduler.push_back(integer_or((*span)[0]));scheduler.push_back(integer_or((*span)[1]));}
            else {scheduler.push_back(integer_or(field(interval,"start_ns")));scheduler.push_back(integer_or(field(interval,"end_ns")));}
        }
        std::vector<I> output(names.size()*6);if(perfsage_exclusive_projection(bounds.data(),amounts.data(),amounts.size(),offsets.data(),child_bounds.data(),child_running.data(),
                scheduler.data(),scheduler.size()/2,identities.data(),names.size(),output.data()))
            throw std::runtime_error("native exclusive frame-work accounting rejected measured facts");
        for(std::size_t i=0;i<ordered_names.size();++i) {
            auto& result=combined[ordered_names[i]];if(result.null())result=O{{"name",ordered_names[i]},{"calls",0},{"running_ns",0},{"wall_ns",0},{"inclusive_running_ns",0},{"inclusive_wall_ns",0},{"leaf_calls",0},{"complete",true},{"source_ids",A{}}};
            auto identifiers=rows(field(result,"source_ids"));const auto& added=source_ids[ordered_names[i]];identifiers.insert(identifiers.end(),added.begin(),added.end());result["source_ids"]=std::move(identifiers);
            const std::array<const char*,6> fields{{"calls","running_ns","wall_ns","inclusive_running_ns","inclusive_wall_ns","leaf_calls"}};
            for(std::size_t k=0;k<fields.size();++k)result[fields[k]]=checked_add(integer_or(field(result,fields[k])),output[i*6+k]);
        }
    }
    A out;for(auto& entry:combined)out.push_back(std::move(entry.second));
    std::stable_sort(out.begin(),out.end(),[](const auto& a,const auto& b){return std::make_tuple(-integer_or(field(a,"running_ns")),-integer_or(field(a,"wall_ns")),str(a,"name"))<
        std::make_tuple(-integer_or(field(b,"running_ns")),-integer_or(field(b,"wall_ns")),str(b,"name"));});return out;
}

void frame_work_explanations_to(const Value& findings,const Value& history,const Value& policy,const ControlView& control,
        const FrameExplanationSink& emit,const FrameExplanationSink& audit) {
    frame_work_explanations_to(ArrayFindingReader(findings),history,policy,control,emit,audit);
}
void frame_work_explanations_to(const FindingRowReader& findings,const Value& history,const Value& policy,const ControlView& control,
        const FrameExplanationSink& emit,const FrameExplanationSink& audit) {
    std::map<std::string,References> references;std::set<std::string> seen;
    const FindingFields reference_fields{{"analysis_depth"},{"metric_kind"},{"count"},
        {"source_id"},{"observation_id"},{"thread_id"},{"start_ns"},{"end_ns"},{"scope"},{"process_name"},
        {"result","process_name"},{"result","thread_role"},
        {"native_frame_work_facts","functions"},{"native_frame_work_facts","functions_truncated"},
        {"native_frame_work_facts","truncated"},{"native_frame_work_facts","target_running_intervals"},
        {"native_frame_work_facts","resource_context","target_running_intervals"}};
    const FindingFields reference_headers{{"analysis_depth"},{"metric_kind"},{"count"}};
    for(std::size_t at=0;at<findings.size();++at) {
        check_cancelled(control);
        const auto header=findings.read_fields(at,reference_headers);
        const auto kind=str(*header,"metric_kind");
        if(str(*header,"analysis_depth")=="window"||
            (kind!="jank"&&kind!="jank_reference")||integer_or(field(*header,"count"),-1)!=0)continue;
        const auto selected=findings.read_fields(at,reference_fields);const auto& finding=*selected;
        if(!raw_available(finding))continue;
        const auto& raw=facts(finding);if(truthy(get(raw,"functions_truncated"))||truthy(get(raw,"truncated")))continue;
        const auto source=str(finding,"source_id").empty()?field(finding,"observation_id"):field(finding,"source_id");
        const auto identity=V(A{source,field(finding,"thread_id"),field(finding,"start_ns"),field(finding,"end_ns")}).json();
        if(!seen.insert(identity).second)continue;
        std::set<std::string> phases;for(const auto& row:rows(functions(finding)))if(common_phase(str(row,"name")))phases.insert(frame_marker_template(str(row,"name")));
        for(const auto& phase:phases) {
            const auto measured=phase_loads(finding,phase,control);if(!measured.available||!measured.descendants_complete)continue;
            auto& group=references[phase_group(finding,phase)];group.frames=checked_add(group.frames,1);
            for(const auto& load:rows(measured.loads)) {auto& sums=group.functions[str(load,"name")];sums.first=checked_add(sums.first,integer_or(field(load,"running_ns")));sums.second=checked_add(sums.second,integer_or(field(load,"calls")));}
        }
    }
    for(const auto& finding:findings) {
        check_cancelled(control);
        if(str(finding,"analysis_depth")=="window")continue;
        if(str(finding,"side")!="target"||str(finding,"metric_kind")!="jank")continue;
        const auto observation=str(finding,"observation_id");
        if(!raw_available(finding)) {
            emit(observation,A{});
            if(audit)audit(observation,O{{"status","unchecked"},{"reason","bounded_raw_frame_work_facts_unavailable"}});
            continue;
        }
        if(audit) {
            const auto& calls=rows(functions(finding));
            const bool partial=truthy(get(facts(finding),"functions_truncated"))||truthy(get(facts(finding),"truncated"))||
                std::any_of(calls.begin(),calls.end(),[](const V& row){return work(row)&&
                    (!flag(field(row,"complete"))||!flag(field(row,"marker_complete"),true)||
                     !flag(field(row,"scheduler_coverage_complete"),flag(field(row,"complete")))||!has(field(row,"states_ns"),"running"));});
            audit(observation,O{{"status",partial?"partial":"checked"},
                {"reason",partial?"incomplete_scope_work_coverage":"measured_scope_facts_only"}});
        }
        const auto& hypotheses=rows(field(finding,"hypotheses"));if(!hypotheses.empty()&&str(hypotheses.front(),"mechanism")=="excluded_by_constraint")continue;
        const auto options=frame_policy(finding,policy);A explanations=rare_work(finding,history,options,control);
        auto phase=phase_work(finding,references,options,control);explanations.insert(explanations.end(),std::make_move_iterator(phase.begin()),std::make_move_iterator(phase.end()));
        emit(observation,std::move(explanations));
    }
}
std::map<std::string,Value> frame_work_explanations(const Value& findings,const Value& history,const Value& policy,const ControlView& control,Value* audit) {
    if(audit)*audit=O{};
    std::map<std::string,Value> output;
    frame_work_explanations_to(findings,history,policy,control,
        [&](const std::string& id,Value causes){output[id]=std::move(causes);},
        audit?FrameExplanationSink([&](const std::string& id,Value row){(*audit)[id]=std::move(row);}):FrameExplanationSink{});
    return output;
}
} // namespace perfsage::unit

