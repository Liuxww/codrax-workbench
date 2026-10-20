#include "unit_grouping.h"
#include "unit_fragments.h"
#include "unit_operations.h"
#include "unit_json.h"
#include <regex>
#include <sstream>
#include <iomanip>

namespace perfsage::unit::grouping {
using namespace operation_analysis;
namespace {
const V& field(const V& value,const char* key) {static const V missing;const auto* p=get(value,key);return p?*p:missing;}
const A& rows(const V& value) {static const A empty;const auto* p=array(&value);return p?*p:empty;}
std::string trim(const std::string& value) {const auto a=value.find_first_not_of(" \t\r\n"),b=value.find_last_not_of(" \t\r\n");return a==std::string::npos?std::string():value.substr(a,b-a+1);}
bool model(const V& hypothesis) {return str(hypothesis,"source")=="llm"||str(hypothesis,"mechanism")=="llm_candidate";}
bool missing(const V& value) {return value.null()||(std::holds_alternative<std::string>(value.data)&&value.text().empty())||(array(&value)&&array(&value)->empty());}
double rounded(double value,int digits) {const auto scale=std::pow(10.,digits);return std::nearbyint(value*scale)/scale;}
V count_value(double value) {return std::trunc(value)==value&&value<double((std::numeric_limits<I>::max)())?V(I(value)):V(value);}
A strings(const std::set<std::string>& values) {A output;for(const auto& value:values)output.emplace_back(value);return output;}
std::string python_repr(const V& value) {
    if(value.null())return "None";
    if(const auto* flag=std::get_if<bool>(&value.data))return *flag?"True":"False";
    if(const auto* text=std::get_if<std::string>(&value.data)) {
        const char quote=text->find('\'')!=std::string::npos&&text->find('"')==std::string::npos?'"':'\'';
        std::string output(1,quote);
        for(const auto c:*text) {if(c==quote||c=='\\')output+='\\';
            if(c=='\n')output+="\\n";else if(c=='\r')output+="\\r";else if(c=='\t')output+="\\t";else output+=c;}
        return output+quote;
    }
    if(const auto* values=array(&value)) {std::string output="[";for(std::size_t i=0;i<values->size();++i){if(i)output+=", ";output+=python_repr((*values)[i]);}return output+"]";}
    if(const auto* values=object(&value)) {std::string output="{";bool first=true;for(const auto& row:*values){if(!first)output+=", ";first=false;output+=python_repr(V(row.first))+": "+python_repr(row.second);}return output+"}";}
    return value.json();
}
std::string python_str(const V& value) {return std::holds_alternative<std::string>(value.data)?value.text():python_repr(value);}
std::string label(const V& hypothesis) {
    const auto mechanism=str(hypothesis,"mechanism");
    if(mechanism=="sleep_dependency") {const auto cause=str(field(hypothesis,"sleep_detail"),"cause");return cause.empty()?"原因待确认":cause;}
    static const std::map<std::string,std::string> labels{{"cpu_supply","供给不足"},{"priority_insufficiency","优先级不足"},
        {"priority_inversion","优先级反转"},{"cpu_scheduling_delay","CPU调度延迟"},
        {"network_dns","DNS解析耗时"},{"network_connect","网络连接建立耗时"},{"network_tls","TLS握手耗时"},
        {"network_response_wait","网络响应等待"},{"network_transfer","网络响应接收耗时"},
        {"network_processing","网络响应处理耗时"},{"network_wait","网络等待阻塞关键路径"}};
    if(const auto found=labels.find(mechanism);found!=labels.end())return found->second;
    if(mechanism=="function_load") {auto name=str(hypothesis,"function");if(name.empty())name=str(field(hypothesis,"function_detail"),"name");return (name.empty()?"线程":name)+"高负载";}
    if(mechanism=="lock_contention") {auto caller=str(field(hypothesis,"wait_detail"),"caller");return (caller.empty()?"线程":caller)+"锁竞争";}
    if(mechanism=="io_blocking") {
        const auto& detail=field(hypothesis,"io_detail");auto thread=canonical_thread(str(detail,"thread_name"));
        if(thread.empty())thread=field(detail,"thread_id").null()?"线程":"线程"+python_str(field(detail,"thread_id"));
        if(thread.rfind("线程",0)!=0&&(thread.size()<6||thread.substr(thread.size()-6)!="线程"))thread+="线程";
        return thread+"IO阻塞";
    }
    return "原因待确认";
}
using Features=std::map<std::string,V>;
Features features(const V& finding,const V& hypothesis) {
    const auto& saved=field(finding,"result");const auto& result=object(&saved)?saved:finding;
    const auto& scope=field(finding,"scope");
    const auto function=first_string(finding,{"causal_function","normalized_function","top_function"});
    const auto cause=str(hypothesis,"source")=="codrax"?first_string(hypothesis,{"cause","reason"}):std::string();
    const auto* functions=array(get(finding,"grouping_call_structure"));
    if(!functions)functions=array(get(result,"functions"));
    std::vector<const V*> ordered;
    if(functions)for(const auto& row:*functions)ordered.push_back(&row);
    std::stable_sort(ordered.begin(),ordered.end(),[](const auto* a,const auto* b){return std::make_pair(int_at(*a,"start_ns").value_or(0),int_at(*a,"end_ns").value_or(0))<std::make_pair(int_at(*b,"start_ns").value_or(0),int_at(*b,"end_ns").value_or(0));});
    A structure;for(std::size_t i=0;i<std::min<std::size_t>(4,ordered.size());++i)if(!str(*ordered[i],"name").empty())structure.emplace_back(canonical_name(str(*ordered[i],"name")));
    std::set<std::string> io_keys;
    const auto& io=field(field(result,"kernel_wait_context"),"io_requests");
    for(const auto& row:rows(io))if(!rows(field(row,"io_state_intervals")).empty()) {
        const auto& mapped=field(field(row,"conversion"),"mapped");
        const V* identity=nullptr;for(const auto* name:{"normalized_key","file_identity","path"})if(!missing(field(mapped,name))){identity=&field(mapped,name);break;}
        io_keys.insert(identity?python_str(*identity):str(row,"dev")+":"+str(row,"rwbs"));
    }
    std::string io_pattern;for(const auto& key:io_keys){if(!io_pattern.empty())io_pattern+='|';io_pattern+=key;}
    const auto& states=field(result,"states_ns");std::string dominant=str(hypothesis,"state");
    if(const auto* values=object(&states);values&&!values->empty()) {
        double maximum=-(std::numeric_limits<double>::infinity)();
        std::set<std::string> seen;
        for(const auto* name:{"running","runnable","sleep","d","io","unknown"})if(get(states,name)) {
            const auto amount=num_at(states,name).value_or(0);seen.insert(name);if(amount>maximum){maximum=amount;dominant=name;}}
        for(const auto& [name,value]:*values)if(!seen.count(name)) {const auto amount=number(&value).value_or(0);if(amount>maximum){maximum=amount;dominant=name;}}
    }
    return {{"conclusion",canonical_name(label(hypothesis))},{"specialist_cause",canonical_name(cause)},
        {"normalized_top_function",canonical_name(function)},{"platform",canonical_name(first_string(scope,{"platform"}).empty()?str(finding,"platform"):str(scope,"platform"))},
        {"process_role",canonical_name(first_string(scope,{"process_role","thread_role"}))},
        {"phase",canonical_name(first_string(scope,{"phase","startup_phase"}))},{"call_structure",V(std::move(structure))},
        {"io_pattern",io_pattern},{"dominant_state",dominant}};
}
const std::array<const char*,9> priority{{"conclusion","specialist_cause","normalized_top_function","platform","process_role","phase","call_structure","io_pattern","dominant_state"}};
struct Member {const V* finding;const V* hypothesis;Features values;};
struct Cohort {std::vector<Member> members;std::vector<std::string> selected;A audit;};
struct Bucket {std::string mechanism;V signature,feature_values;std::vector<const Member*> members;};

A fold_groups(const std::vector<const V*>& findings) {
    std::map<std::string,Cohort> cohorts;
    for(const auto* finding:findings)for(const auto& hypothesis:rows(field(*finding,"hypotheses")))if(!model(hypothesis)) {
        const auto mechanism=str(hypothesis,"mechanism");if(mechanism.empty())throw std::invalid_argument("grouping hypothesis is missing mechanism");
        cohorts[mechanism].members.push_back({finding,&hypothesis,features(*finding,hypothesis)});
    }
    std::map<std::string,Bucket> buckets;
    for(auto& [mechanism,cohort]:cohorts) {
        const auto count=double(cohort.members.size());
        for(const auto* name:priority) {
            std::map<std::string,I> frequencies;I present=0;
            for(const auto& member:cohort.members) {const auto& value=member.values.at(name);if(!missing(value)){++present;++frequencies[value.json()];}}
            I repeated=0;for(const auto& row:frequencies)if(row.second>1)repeated+=row.second;
            const auto coverage=present/count,repeat=double(repeated)/count;
            const bool chosen=((std::string(name)=="conclusion"||std::string(name)=="specialist_cause"||std::string(name)=="normalized_top_function")&&present>0)||
                (coverage>=.5&&frequencies.size()>1);
            cohort.audit.emplace_back(O{{"feature",name},{"coverage",rounded(coverage,6)},{"cardinality",I(frequencies.size())},
                {"repeated_coverage",rounded(repeat,6)},{"score",rounded(coverage*(1+(double(frequencies.size())-1)/std::max(1.,count))+.25*repeat,6)},
                {"selected",chosen},{"normalization",std::string(name)=="call_structure"||std::string(name)=="dominant_state"?"exact":"canonical_name"}});
            if(chosen)cohort.selected.emplace_back(name);
        }
        if(cohort.selected.size()>3)cohort.selected.resize(3);
        for(const auto& member:cohort.members) {
            A signature{mechanism};O values;
            for(const auto& name:cohort.selected) {const auto value=missing(member.values.at(name))?V("__missing__"):member.values.at(name);signature.emplace_back(A{name,value});values[name]=value;}
            const V identity(signature);auto& bucket=buckets[identity.json()];bucket.mechanism=mechanism;bucket.signature=identity;bucket.feature_values=V(std::move(values));bucket.members.push_back(&member);
        }
    }
    std::vector<const Bucket*> ordered;for(const auto& row:buckets)ordered.push_back(&row.second);
    std::sort(ordered.begin(),ordered.end(),[](const auto* a,const auto* b){return a->members.size()==b->members.size()?a->signature.json()<b->signature.json():a->members.size()>b->members.size();});
    A output;
    for(const auto* bucket:ordered) {
        const auto& cohort=cohorts.at(bucket->mechanism);std::set<std::string> affected,sources,scopes,statuses,refs;
        std::map<std::string,double> metrics;
        for(const auto* member:bucket->members) {
            const auto& finding=*member->finding;const auto& hypothesis=*member->hypothesis;
            const auto id=str(finding,"observation_id");affected.insert(id);sources.insert(field(finding,"source_id").json());scopes.insert(field(finding,"scope").json());statuses.insert(str(hypothesis,"status"));
            const auto metric=str(finding,"metric_id");if(!metric.empty())metrics[metric]=num_at(finding,"count").value_or(0);
            refs.insert(stable_integer_identity("hypothesis",A{id,field(hypothesis,"mechanism"),field(hypothesis,"cause"),field(hypothesis,"function")}));
        }
        const auto status=statuses.count("supported")?"supported":statuses.count("candidate")?"candidate":"insufficient";
        const auto& first=*bucket->members.front();A selected{"mechanism"},exclusions;
        for(const auto& name:cohort.selected) {selected.emplace_back(name);if(str(bucket->feature_values,name)=="__missing__")exclusions.emplace_back(O{{"reason","missing_selected_feature"},{"feature",name}});}
        const auto& function=field(bucket->feature_values,"normalized_top_function");
        auto cause=label(*first.hypothesis);
        const auto& specialist=field(bucket->feature_values,"specialist_cause");
        if(!specialist.null()&&specialist.text()!="__missing__"&&!str(*first.hypothesis,"cause").empty())cause=str(*first.hypothesis,"cause");
        double total=0;for(const auto& row:metrics)total+=row.second;
        output.emplace_back(O{{"id",stable_integer_identity("group",bucket->signature)},{"mechanism",bucket->mechanism},
            {"function",function.null()||function.text()=="__missing__"?V():function},{"cause",cause},{"status",status},
            {"evidence_statuses",strings(statuses)},{"members",strings(affected)},{"independent_observations",I(affected.size())},
            {"independent_sources",I(sources.size())},{"scope_count",I(scopes.size())},{"affected_metric_count",count_value(total)},
            {"validation_status",sources.size()>=2?"repeated":"single_source"},{"hypothesis_refs",strings(refs)},
            {"selected_features",V(std::move(selected))},{"feature_values",bucket->feature_values},{"feature_selection",V(cohort.audit)},
            {"distance_rule","exact_match_on_selected_features"},{"distance_threshold",0},{"random_seed",V()},
            {"exclusions",V(std::move(exclusions))},{"outlier",bucket->members.size()==1&&cohort.members.size()>1},
            {"revision","adaptive-deterministic-groups/5"}});
    }
    std::stable_sort(output.begin(),output.end(),[](const V& a,const V& b) {
        return std::make_tuple(-num_at(a,"affected_metric_count").value_or(0),-int_at(a,"independent_observations").value_or(0),str(a,"mechanism"),str(a,"function"))<
            std::make_tuple(-num_at(b,"affected_metric_count").value_or(0),-int_at(b,"independent_observations").value_or(0),str(b,"mechanism"),str(b,"function"));
    });return output;
}
void counterexamples(A& groups,const std::vector<const V*>& findings) {
    for(auto& group:groups) {
        std::set<std::string> members,counter;
        for(const auto& member:rows(field(group,"members")))members.insert(string(&member));
        const auto& expected=field(group,"feature_values");const auto function_specific=!field(expected,"normalized_top_function").null()&&str(expected,"normalized_top_function")!="__missing__";
        for(const auto* finding:findings) {
            const auto id=str(*finding,"observation_id");
            if(str(*finding,"side")!="target"||members.count(id)||truthy(get(field(*finding,"selection"),"selected")))continue;
            const auto check=[&](const V& hypothesis) {
                const auto actual=features(*finding,hypothesis);
                if(function_specific)return actual.at("normalized_top_function").json()==field(expected,"normalized_top_function").json();
                if(str(hypothesis,"mechanism")!=str(group,"mechanism"))return false;
                if(const auto* values=object(&expected))for(const auto& [name,value]:*values) {
                    if(name=="conclusion")continue;
                    const auto got=missing(actual.at(name))?V("__missing__"):actual.at(name);
                    if(got.json()!=value.json())return false;
                }
                return true;
            };
            const auto& hypotheses=rows(field(*finding,"hypotheses"));
            if(hypotheses.empty()?check(V::object()):std::any_of(hypotheses.begin(),hypotheses.end(),check))counter.insert(id);
        }
        const auto previous=str(group,"status");if(!counter.empty()&&previous=="supported") {group["pre_validation_status"]=previous;group["status"]="candidate";}
        group["validation"]=O{{"supporting_observations",I(members.size())},{"counterexample_observations",I(counter.size())},
            {"counterexample_ids",strings(counter)},{"conclusion",counter.empty()?field(group,"validation_status"):
                V(previous=="supported"?"downgraded_by_counterexamples":"candidate_with_counterexamples")}};
    }
}
A scope_views(const A& groups,const std::vector<const V*>& findings) {
    struct Scope {std::set<std::string> observations,groups,sources;std::map<std::string,double> metrics;};
    std::map<std::string,const V*> by_id;for(const auto* finding:findings)by_id[str(*finding,"observation_id")]=finding;
    std::map<std::pair<std::string,std::string>,Scope> scopes;
    for(const auto& group:groups)for(const auto& id:rows(field(group,"members"))) {
        const auto found=by_id.find(string(&id));if(found==by_id.end())continue;const auto& finding=*found->second;
        if(const auto* values=object(get(finding,"scope")))for(const auto& [name,value]:*values) {
            if(value.null()||python_str(value).empty())continue;
            auto& scope=scopes[{name,python_str(value)}];scope.observations.insert(string(&id));scope.groups.insert(str(group,"id"));scope.sources.insert(field(finding,"source_id").json());
            const auto metric=str(finding,"metric_id");if(!metric.empty())scope.metrics[metric]=num_at(finding,"count").value_or(0);
        }
    }
    A output;for(const auto& [key,scope]:scopes) {
        double total=0;for(const auto& metric:scope.metrics)total+=metric.second;
        output.emplace_back(O{{"dimension",key.first},{"value",key.second},{"group_ids",strings(scope.groups)},
            {"observation_ids",strings(scope.observations)},{"independent_observations",I(scope.observations.size())},
            {"independent_sources",I(scope.sources.size())},{"affected_metric_count",count_value(total)}});
    }
    std::stable_sort(output.begin(),output.end(),[](const V& a,const V& b){return std::make_tuple(-num_at(a,"affected_metric_count").value_or(0),-int_at(a,"independent_observations").value_or(0),str(a,"dimension"),str(a,"value"))<std::make_tuple(-num_at(b,"affected_metric_count").value_or(0),-int_at(b,"independent_observations").value_or(0),str(b,"dimension"),str(b,"value"));});return output;
}
} // namespace

std::string canonical_name(const std::string& value) {return normalize_anomaly_name(value);}
std::string canonical_caller(const std::string& value) {
    static const std::regex suffix(R"(\+(?:0x)?[0-9a-fA-F]+(?:/(?:0x)?[0-9a-fA-F]+)*$)");
    return std::regex_replace(trim(value),suffix,"");
}
std::string canonical_thread(const std::string& value) {
    const auto name=trim(value);
    static const std::array<std::pair<std::regex,const char*>,11> rules{{
        {std::regex(R"(^binder:[^_:\s]+_[0-9a-f]+$)",std::regex::icase),"binder"},
        {std::regex(R"(^hwbinder:[^_:\s]+_[0-9a-f]+$)",std::regex::icase),"HwBinder"},
        {std::regex(R"(^OS_IPC_\d+_\d+$)",std::regex::icase),"OS_IPC"},
        {std::regex(R"(^OS_FFRT_\d+_\d+$)",std::regex::icase),"OS_FFRT"},
        {std::regex(R"(^(CompThread|PresentFence)_\d+$)"),"$1"},{std::regex(R"(^(DDGRTask)__\d+$)"),"$1"},
        {std::regex(R"(^(dh-irq-bind|udk-irq|tppmgr-idle|keva)-\d+$)"),"$1"},
        {std::regex(R"(^(#tp-(?:default|io|scheduled))-\d+$)"),"$1"},
        {std::regex(R"(^(#pty-(?:wqp|twqp))-\d+-t$)"),"$1"},
        {std::regex(R"(^(ledThreadPool)-\d+$)"),"$1"},{std::regex(R"(^(#pool)-\d+-thread$)"),"$1"}}};
    for(const auto& rule:rules)if(std::regex_match(name,rule.first))return std::regex_replace(name,rule.first,rule.second);
    return name;
}
V concrete_signature(const V& hypothesis) {
    if(model(hypothesis)||str(hypothesis,"status")!="supported")return V();
    const auto mechanism=str(hypothesis,"mechanism");
    if(mechanism=="sleep_dependency") {const auto& detail=field(hypothesis,"sleep_detail");const auto nested=concrete_signature(field(detail,"root_cause"));
        if(nested.null())return V();return A{mechanism,canonical_name(str(detail,"blocked_function")),canonical_thread(str(detail,"blocker_thread_name")),nested};}
    if(mechanism=="function_load") {auto name=str(hypothesis,"function");if(name.empty())name=str(field(hypothesis,"function_detail"),"name");name=canonical_name(name);return name.empty()?V():V(A{mechanism,name});}
    if(mechanism=="lock_contention") {const auto caller=canonical_caller(str(field(hypothesis,"wait_detail"),"caller"));return caller.empty()?V():V(A{mechanism,caller});}
    if(mechanism=="io_blocking") {const auto& detail=field(hypothesis,"io_detail");const auto thread=canonical_thread(str(detail,"thread_name")),file=str(detail,"file");return thread.empty()&&file.empty()?V():V(A{mechanism,thread,file});}
    return mechanism=="cpu_supply"||mechanism=="priority_insufficiency"?V(A{mechanism}):V();
}
void project_business_groups(V& analysis,const V& config) {
    const auto& findings=rows(field(analysis,"findings"));std::vector<const V*> all,selected;
    for(const auto& finding:findings) {all.push_back(&finding);if(str(finding,"side")=="target"&&truthy(get(field(finding,"selection"),"selected")))selected.push_back(&finding);}
    std::stable_sort(selected.begin(),selected.end(),[](const auto* a,const auto* b){return std::make_tuple(-num_at(*a,"count").value_or(0),-std::max<I>(0,int_at(*a,"end_ns").value_or(0)-int_at(*a,"start_ns").value_or(0)),str(*a,"observation_id"))<std::make_tuple(-num_at(*b,"count").value_or(0),-std::max<I>(0,int_at(*b,"end_ns").value_or(0)-int_at(*b,"start_ns").value_or(0)),str(*b,"observation_id"));});
    std::set<std::string> validated;
    for(const auto& hypothesis:rows(field(field(analysis,"hypothesis_validation"),"hypotheses")))if(truthy(get(hypothesis,"validation_complete"))) {
        const auto& signature=field(hypothesis,"signature");if(array(&signature))validated.insert(signature.json());
    }
    A formal_findings;I formal_count=0;
    for(const auto* finding:selected) {
        A hypotheses;
        for(const auto& hypothesis:rows(field(*finding,"hypotheses"))) {const auto signature=concrete_signature(hypothesis);if(!signature.null()&&validated.count(signature.json()))hypotheses.push_back(hypothesis);}
        if(hypotheses.empty())continue;
        auto copy=*finding;copy["hypotheses"]=V(std::move(hypotheses));formal_findings.push_back(std::move(copy));++formal_count;
    }
    std::vector<const V*> formal;for(const auto& finding:formal_findings)formal.push_back(&finding);
    auto groups=fold_groups(selected);auto formal_groups=fold_groups(formal);counterexamples(groups,all);
    std::set<std::string> invalidated;
    for(const auto& group:groups)if(int_at(field(group,"validation"),"counterexample_observations").value_or(0)>0)
        for(const auto& member:rows(field(group,"members")))invalidated.insert(string(&member));
    if(auto* optimizations=get(analysis,"optimizations"))if(auto* values=std::get_if<A>(&optimizations->data))for(auto& candidate:*values)
        if(invalidated.count(str(candidate,"observation_id"))) {
            candidate["recommendation_status"]="evidence_only";candidate["validation_status"]="invalidated_by_counterexample";
            candidate["invalidation_reason"]="同一特征在可比的正常目标样本中也出现，尚不能作为可执行优化结论";
        }
    auto views=scope_views(groups,all);
    // Internal measurement rows remain available to the kernel/reducer. They
    // are a different contract from the legacy business dimension fold.
    if(!get(analysis,"native_scope_measurements"))analysis["native_scope_measurements"]=field(analysis,"scope_views");
    analysis["groups"]=V(std::move(groups));analysis["formal_groups"]=V(std::move(formal_groups));analysis["scope_views"]=V(std::move(views));
    const auto budget=int_at(field(config,"budgets"),"max_group_candidates").value_or(10000);
    if(budget<1)throw std::invalid_argument("max_group_candidates must be positive");
    analysis["grouping_coverage"]=O{{"selected",I(selected.size())},{"grouped",I(selected.size())},{"deferred",0},
        {"formally_validated",formal_count},{"pending_validation",I(selected.size())-formal_count},{"batch_size_hint",budget}};
}
} // namespace perfsage::unit::grouping
