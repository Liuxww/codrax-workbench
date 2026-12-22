#include "unit_frame_explanations.h"
#include "function_compute.h"
#include "function_load_identity.h"
#include "unit_operations.h"
#include "unit_json.h"
#include "marker_semantics.h"
#include <regex>
#include <set>
#include <numeric>

namespace perfsage::unit {
namespace {
using namespace operation_analysis;
constexpr I maximum=9007199254740991LL;
const V& field(const V& v,const std::string& name) {const auto* p=get(v,name);static const V missing;return p?*p:missing;}
const A& rows(const V& v) {const auto* p=array(&v);static const A empty;return p?*p:empty;}
I integer_or(const V& v,I fallback=0) {return integer(&v).value_or(fallback);}
bool flag(const V& v,bool fallback=false) {return boolean(&v,fallback);}
bool non_stack(const V& f) {
    return non_stack_marker(str(f,"name"),truthy(get(f,"async_marker"))||truthy(get(f,"is_async")))||
        str(f,"kind")=="counter"||str(f,"kind")=="async"||str(f,"marker_type")=="C"||
        str(f,"marker_type")=="S"||str(f,"marker_type")=="F"||str(f,"ph")=="C"||str(f,"ph")=="S"||str(f,"ph")=="F";
}
bool work(const V& f) {
    return !non_stack(f)&&!binder_transport_wrapper(str(f,"name"))&&!frame_envelope_wrapper(str(f,"name"));
}
std::string tid_key(const V& row) {return field(row,"thread_id").null()?"":string(get(row,"thread_id"));}
std::string id_key(const V& row,const char* name) {return tid_key(row)+"|"+field(row,name).json();}
std::string call_key(const V& row) {
    if(const auto* id=get(row,"call_identity");id&&!id->null())return id->json();
    if(const auto* id=get(row,"id");id&&!id->null())return id->json();
    return V(A{V("anonymous"),field(row,"name"),field(row,"start_ns"),field(row,"end_ns")}).json();
}
I checked_add(I a,I b) {if(a<0||b<0||a>maximum-b)throw std::invalid_argument("frame work measurement outside exact integer range");return a+b;}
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

Value exclusive_frame_work(const Value& input,const Value& target_running_intervals,const ControlView& control,bool by_call,FunctionCompute* compute) {
    // The input outlives the calculation, including the by-call identity lookup.
    std::map<std::string,std::vector<const V*>> threads;for(const auto& row:rows(input)) {
        if(!object(&row))throw std::invalid_argument("native frame work needs raw function objects");
        threads[tid_key(row)].push_back(&row);
    }
    std::map<std::string,V> combined;
    std::map<std::string,const V*> originals;
    for(const auto& thread:threads) {
        const auto& calls=thread.second;std::map<std::string,const V*> markers;
        std::vector<const V*> stack_calls;
        stack_calls.reserve(calls.size());
        for(const auto* row:calls) {
            if(work(*row))stack_calls.push_back(row);
            else if(!field(*row,"id").null())markers[id_key(*row,"id")]=row;
        }
        std::map<std::string,std::vector<const V*>> children;
        for(const auto* row:stack_calls) {
            auto parent=id_key(*row,"parent_id");std::set<std::string> seen;
            while(markers.count(parent)&&seen.insert(parent).second)parent=id_key(*markers.at(parent),"parent_id");
            children[parent].push_back(row);
        }
        std::vector<I> bounds,amounts,offsets{0},child_bounds,child_running,scheduler,identities;
        std::map<std::string,I> names,call_ids;std::vector<std::string> ordered_names;std::map<std::string,A> source_ids;
        std::size_t polled=0;
        check_cancelled(control);
        for(const auto* call_row:stack_calls) {
            const auto& row=*call_row;
            if((polled++&1023u)==0)check_cancelled(control);
            if(!flag(field(row,"marker_complete"),true))continue;
            const auto left=integer(&field(row,"start_ns")),right=integer(&field(row,"end_ns"));
            if(!left||!right||*left<0||*right<*left||*right>maximum)throw std::invalid_argument("invalid native frame-work function interval");
            bounds.insert(bounds.end(),{*left,*right});amounts.push_back(integer_or(field(field(row,"states_ns"),"running")));
            for(const auto* child:children[id_key(row,"id")]) {child_bounds.insert(child_bounds.end(),{
                integer_or(field(*child,"start_ns"),*left),integer_or(field(*child,"end_ns"),*right)});
                child_running.push_back(integer_or(field(field(*child,"states_ns"),"running")));}
            offsets.push_back(I(child_running.size()));auto name=perfsage::analysis::function_load_key(str(row,"name"));if(name.empty())name="未知叶子函数";
            if(by_call){name=thread.first+"|"+call_key(row);originals.emplace(name,&row);}
            const auto inserted=names.emplace(name,I(names.size()));if(inserted.second)ordered_names.push_back(name);
            if(!field(row,"id").null())source_ids[name].push_back(field(row,"id"));
            const auto call=call_ids.emplace(call_key(row),I(call_ids.size()));identities.insert(identities.end(),{inserted.first->second,call.first->second});
        }
        for(const auto& interval:rows(target_running_intervals)) {
            if(threads.size()>1&&tid_key(interval)!=thread.first)continue;
            if(const auto* span=array(&interval);span&&span->size()>=2) {scheduler.push_back(integer_or((*span)[0]));scheduler.push_back(integer_or((*span)[1]));}
            else {scheduler.push_back(integer_or(field(interval,"start_ns")));scheduler.push_back(integer_or(field(interval,"end_ns")));}
        }
        if(compute)compute->groups.assign(names.size(),{});
        std::vector<I> output(names.size()*6);if(perfsage::project_exclusive_calls(bounds.data(),amounts.data(),amounts.size(),offsets.data(),child_bounds.data(),child_running.data(),
                scheduler.data(),scheduler.size()/2,identities.data(),names.size(),output.data(),nullptr,compute))
            throw std::runtime_error("native exclusive frame-work accounting rejected measured facts");
        for(std::size_t i=0;i<ordered_names.size();++i) {
            auto& result=combined[ordered_names[i]];if(result.null())result=O{{"name",ordered_names[i]},{"calls",0},{"running_ns",0},{"wall_ns",0},{"inclusive_running_ns",0},{"inclusive_wall_ns",0},{"leaf_calls",0},{"complete",true},{"source_ids",A{}}};
            if(compute) {
                const auto raw=output[i*6+1];
                result["equivalent_exclusive_running_ns"]=compute->groups[i].equivalent(raw);
                result["uncovered_exclusive_running_ns"]=std::max<I>(0,raw-compute->groups[i].covered);
            }
            if(by_call)for(const char* key:{"id","thread_id","start_ns","end_ns","name"})result[key]=field(*originals.at(ordered_names[i]),key);
            auto& identifiers=result["source_ids"].items();const auto& added=source_ids[ordered_names[i]];
            identifiers.insert(identifiers.end(),added.begin(),added.end());
            const std::array<const char*,6> fields{{"calls","running_ns","wall_ns","inclusive_running_ns","inclusive_wall_ns","leaf_calls"}};
            for(std::size_t k=0;k<fields.size();++k)result[fields[k]]=checked_add(integer_or(field(result,fields[k])),output[i*6+k]);
        }
    }
    A out;out.reserve(combined.size());for(auto& entry:combined)out.push_back(std::move(entry.second));
    std::stable_sort(out.begin(),out.end(),[](const auto& a,const auto& b){return std::make_tuple(-integer_or(field(a,"running_ns")),-integer_or(field(a,"wall_ns")),str(a,"name"))<
        std::make_tuple(-integer_or(field(b,"running_ns")),-integer_or(field(b,"wall_ns")),str(b,"name"));});return out;
}

}
