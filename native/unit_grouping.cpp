#include "unit_scope_identity.h"
#include "unit_grouping.h"
#include "unit_fragments.h"
#include "unit_operations.h"
#include "unit_json.h"
#include "unit_cause_identity.h"
#include <regex>
#include <sstream>
#include <iomanip>
#include <string_view>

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
std::string label_at(const V& hypothesis,std::size_t depth,bool display=false) {
    const auto mechanism=str(hypothesis,"mechanism");
    if(depth>8)return "原因待确认";
    if(mechanism=="sleep_dependency"||mechanism=="synchronous_wait") {
        const auto& detail=field(hypothesis,"sleep_detail");auto subject=cause_identity::subject_name(detail);
        const auto blocker=str(detail,"blocker_thread_name");
        if(subject.empty())subject="线程";
        if(!blocker.empty()) {
            const auto& nested=field(detail,"root_cause");
            if(display) {
                const auto relation=subject+"被"+blocker+"阻塞";
                if(mechanism!="sleep_dependency"||str(nested,"status")!="supported")return relation;
                const auto reason=label_at(nested,depth+1,true);
                return reason=="原因待确认"?relation:relation+"，"+reason;
            }
            const auto& observation=field(detail,"blocker_state_observation");
            const auto observed_summary=str(observation,"schema")=="native-blocker-state-observation/1"?str(observation,"summary"):std::string();
            const auto reason=mechanism=="sleep_dependency"&&str(nested,"status")=="supported"?label_at(nested,depth+1):
                observed_summary.empty()?"阻塞线程根因待确认":observed_summary;
            return subject+"被"+blocker+"阻塞，"+reason;
        }
        const auto cause=str(detail,"cause");return cause.empty()?"原因待确认":cause;
    }
    static const std::map<std::string,std::string> labels{{"cpu_supply","供给不足"},{"priority_insufficiency","优先级不足"},
        {"priority_inversion","优先级反转"},{"cpu_scheduling_delay","CPU调度延迟"},
        {"network_dns","DNS解析耗时"},{"network_connect","网络连接建立耗时"},{"network_tls","TLS握手耗时"},
        {"network_response_wait","网络响应等待"},{"network_transfer","网络响应接收耗时"},
        {"network_processing","网络响应处理耗时"},{"network_wait","网络等待阻塞关键路径"}};
    if(const auto found=labels.find(mechanism);found!=labels.end())return found->second;
    if(mechanism=="thread_high_load"&&str(hypothesis,"evidence_kind")=="observed_thread_running_without_work_calls") {
        const auto title=str(hypothesis,"title");return title.empty()?"线程高负载":title;
    }
    if(mechanism=="function_load") {auto name=str(hypothesis,"function");if(name.empty())name=str(field(hypothesis,"function_detail"),"name");name=cause_identity::function_name(name);return (name.empty()?"线程":name)+"高负载";}
    if(mechanism=="lock_contention") {auto caller=str(field(hypothesis,"wait_detail"),"caller");return (caller.empty()?"线程":caller)+"锁竞争";}
    if(mechanism=="io_blocking") {
        const auto& detail=field(hypothesis,"io_detail");auto thread=canonical_thread(str(detail,"thread_name"));
        if(thread.empty())thread=field(detail,"thread_id").null()?"线程":"线程"+python_str(field(detail,"thread_id"));
        if(thread.rfind("线程",0)!=0&&(thread.size()<6||thread.substr(thread.size()-6)!="线程"))thread+="线程";
        return thread+"IO阻塞";
    }
    return "原因待确认";
}
std::string label(const V& hypothesis) {return label_at(hypothesis,0);}


// Display-only, linear balanced-segment scan; raw Trace names stay untouched.
std::string without_numeric_parameters(const std::string& text) {
    static const std::array<std::pair<std::string_view,std::string_view>,5> pairs{{
        {"(",")"},{"[","]"},{"{","}"},{"（","）"},{"【","】"}}};
    std::vector<std::string_view> closing;std::string output;output.reserve(text.size());
    std::size_t start=0;bool numeric=false;
    for(std::size_t i=0;i<text.size();) {
        bool opening=false;
        for(const auto& pair:pairs)if(text.compare(i,pair.first.size(),pair.first)==0) {
            if(closing.empty()){start=i;numeric=false;}
            closing.push_back(pair.second);i+=pair.first.size();opening=true;break;
        }
        if(opening)continue;
        if(!closing.empty()) {
            const auto end=closing.back();
            if(text.compare(i,end.size(),end)==0) {
                i+=end.size();closing.pop_back();
                if(closing.empty()&&!numeric)output.append(text,start,i-start);
                continue;
            }
            if(text[i]>='0'&&text[i]<='9')numeric=true;
        } else output+=text[i];
        ++i;
    }
    if(!closing.empty()&&!numeric)output.append(text,start,text.size()-start);
    return output;
}


bool display_digit(char c) {return c>='0'&&c<='9';}
bool display_word(char c) {return display_digit(c)||(c>='A'&&c<='Z')||(c>='a'&&c<='z')||c=='_';}
bool display_space(char c) {return c==' '||c=='\t'||c=='\r'||c=='\n';}
bool display_prefix(const std::string& text,std::size_t at,std::string_view value) {
    if(value.size()>text.size()-at)return false;
    for(std::size_t n=0;n<value.size();++n) {
        auto a=static_cast<unsigned char>(text[at+n]),b=static_cast<unsigned char>(value[n]);
        if(a>='A'&&a<='Z')a+=32;if(b>='A'&&b<='Z')b+=32;
        if(a!=b)return false;
    }
    return true;
}
struct DisplayNumber {std::size_t end;bool exponent=false;};
DisplayNumber display_number(const std::string& text,std::size_t start) {
    auto i=start;if(i<text.size()&&(text[i]=='+'||text[i]=='-'))++i;
    std::size_t digits=0;
    while(i<text.size()&&display_digit(text[i])){++i;++digits;}
    if(i<text.size()&&text[i]=='.') {
        ++i;while(i<text.size()&&display_digit(text[i])){++i;++digits;}
    }
    if(!digits)return {start,false};
    if(i<text.size()&&(text[i]=='e'||text[i]=='E')) {
        auto end=i+1;if(end<text.size()&&(text[end]=='+'||text[end]=='-'))++end;
        const auto first=end;while(end<text.size()&&display_digit(text[end]))++end;
        if(end>first)return {end,true};
    }
    return {i,false};
}
std::size_t display_unit_end(const std::string& text,std::size_t start) {
    static const std::array<std::string_view,29> units{{"GHz","MHz","kHz","Hz","ms","us","ns","s","%",
        "calls","call","times","time","items","item","frames","frame","毫秒","微秒","纳秒","秒","次","个","项","帧","条","组","samples","sample"}};
    auto i=start;while(i<text.size()&&display_space(text[i]))++i;
    for(const auto unit:units)if(display_prefix(text,i,unit)) {
        const auto end=i+unit.size();if(end==text.size()||!display_word(text[end]))return end;
    }
    return start;
}
std::string without_title_amounts(const std::string& text) {
    static const std::array<std::string_view,8> keys{{"timestamp","vsyncID","instanceID","nodeCount","nodeId","frameNumber","frameId","bufferSequence"}};
    std::string output;output.reserve(text.size());
    for(std::size_t i=0;i<text.size();) {
        bool parameter=false;
        if(i==0||!display_word(text[i-1]))for(const auto key:keys)if(display_prefix(text,i,key)) {
            auto value=i+key.size();while(value<text.size()&&display_space(text[value]))++value;
            if(value==text.size()||(text[value]!=':'&&text[value]!='='))continue;
            ++value;while(value<text.size()&&display_space(text[value]))++value;
            auto number=display_number(text,value);
            // Recorded node/frame IDs can be hexadecimal; only metadata keys
            // authorize consuming the hex suffix, never ordinary API names.
            if(value+2<text.size()&&text[value]=='0'&&(text[value+1]=='x'||text[value+1]=='X')) {
                auto end=value+2;
                while(end<text.size()&&(display_digit(text[end])||
                        (text[end]>='a'&&text[end]<='f')||(text[end]>='A'&&text[end]<='F')))++end;
                if(end>value+2)number={end,false};
            }
            if(number.end==value)continue;
            i=display_unit_end(text,number.end);
            while(!output.empty()&&(display_space(output.back())||output.back()==','||output.back()==';'))output.pop_back();
            auto end=i;while(end<text.size()&&display_space(text[end]))++end;
            if(end<text.size()&&(text[end]==','||text[end]==';'))i=end+1;
            parameter=true;break;
        }
        if(parameter)continue;
        if(text.compare(i,std::string_view("等").size(),"等")==0) {
            auto start=i+std::string_view("等").size();while(start<text.size()&&display_space(text[start]))++start;
            const auto number=display_number(text,start);const auto end=display_unit_end(text,number.end);
            if(number.end>start&&end>number.end){i=end;continue;}
        }
        const auto number=display_number(text,i);
        if(number.end>i) {
            const auto end=display_unit_end(text,number.end);
            if(end>number.end||number.exponent){i=end;continue;}
            output.append(text,i,number.end-i);i=number.end;continue;
        }
        output+=text[i++];
    }
    return output;
}

// Final user-facing titles omit numeric data. Raw names, evidence, signatures,
// counts and durations remain unchanged and available in the details.
std::string conclusion_display_text(const std::string& raw) {
    auto text=without_numeric_parameters(cause_identity::function_name(raw));
    text=without_title_amounts(text);
    const auto numeric_punctuation=[](unsigned char c) {
        return c=='+'||c=='-'||c=='.'||c==':'||c=='/'||c=='_'||c=='#'||
            c=='['||c==']'||c=='('||c==')'||c=='{'||c=='}';
    };
    std::string output;output.reserve(text.size());
    for(std::size_t i=0;i<text.size();) {
        const auto c=static_cast<unsigned char>(text[i]);
        if((c>='0'&&c<='9')||numeric_punctuation(c)) {
            auto end=i;bool number=false;
            while(end<text.size()) {
                const auto next=static_cast<unsigned char>(text[end]);
                if(next>='0'&&next<='9')number=true;
                else if(!numeric_punctuation(next))break;
                ++end;
            }
            if(!number)output.append(text,i,end-i);
            i=end;continue;
        }
        if(c==' '||c=='\t'||c=='\r'||c=='\n') {
            if(!output.empty()&&output.back()!=' ')output+=' ';
        } else output+=text[i];
        ++i;
    }
    const auto title=trim(output);
    return title.empty()&&!raw.empty()?"已记录活动":title;
}

// Freeze the pre-existing adaptive group key while correcting its displayed
// name. The additional cause-category directory owns the new presentation key.
std::string frozen_feature_label(const V& hypothesis) {
    const auto mechanism=str(hypothesis,"mechanism");
    if(mechanism=="sleep_dependency") {const auto value=str(field(hypothesis,"sleep_detail"),"cause");return value.empty()?"原因待确认":value;}
    if(mechanism=="function_load") {auto value=str(hypothesis,"function");if(value.empty())value=str(field(hypothesis,"function_detail"),"name");return (value.empty()?"线程":value)+"高负载";}
    return label(hypothesis);
}
using Features=std::map<std::string,V>;
Features features(const V& finding,const V& hypothesis,bool projected=false) {
    if(projected) {
        const auto& saved=field(hypothesis,"_reduction_features");
        const auto& value=object(&saved)?saved:field(finding,"_reduction_empty_features");
        const auto* fields=object(&value);
        if(!fields)throw std::logic_error("missing projected grouping features");
        return *fields;
    }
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
    return {{"conclusion",canonical_name(frozen_feature_label(hypothesis))},{"specialist_cause",canonical_name(cause)},
        {"normalized_top_function",canonical_name(function)},{"platform",canonical_name(first_string(scope,{"platform"}).empty()?str(finding,"platform"):str(scope,"platform"))},
        {"process_role",canonical_name(first_string(scope,{"process_role","thread_role"}))},
        {"phase",canonical_name(first_string(scope,{"phase","startup_phase"}))},{"call_structure",V(std::move(structure))},
        {"io_pattern",io_pattern},{"dominant_state",dominant}};
}
const std::array<const char*,9> priority{{"conclusion","specialist_cause","normalized_top_function","platform","process_role","phase","call_structure","io_pattern","dominant_state"}};
struct Member {const V* finding;const V* hypothesis;Features values;};
struct Cohort {std::vector<Member> members;std::vector<std::string> selected;A audit;};
struct Bucket {std::string mechanism;V signature,feature_values;std::vector<const Member*> members;};

A fold_groups(const std::vector<const V*>& findings,bool projected=false) {
    std::map<std::string,Cohort> cohorts;
    for(const auto* finding:findings)for(const auto& hypothesis:rows(field(*finding,"hypotheses")))if(!model(hypothesis)) {
        const auto mechanism=str(hypothesis,"mechanism");if(mechanism.empty())throw std::invalid_argument("grouping hypothesis is missing mechanism");
        cohorts[mechanism].members.push_back({finding,&hypothesis,features(*finding,hypothesis,projected)});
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
        auto cause=projected?str(*first.hypothesis,"_reduction_label"):label(*first.hypothesis);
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
void counterexamples(A& groups,const std::vector<const V*>& findings,bool projected=false) {
    for(auto& group:groups) {
        std::set<std::string> members,counter;
        for(const auto& member:rows(field(group,"members")))members.insert(string(&member));
        const auto& expected=field(group,"feature_values");const auto function_specific=!field(expected,"normalized_top_function").null()&&str(expected,"normalized_top_function")!="__missing__";
        for(const auto* finding:findings) {
            const auto id=str(*finding,"observation_id");
            if(str(*finding,"side")!="target"||members.count(id)||truthy(get(field(*finding,"selection"),"selected")))continue;
            const auto check=[&](const V& hypothesis) {
                const auto actual=features(*finding,hypothesis,projected);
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
namespace {
V signature_at(const V& hypothesis,std::size_t depth) {
    if(depth>8)return V();
    if(model(hypothesis)||str(hypothesis,"status")!="supported")return V();
    const auto mechanism=str(hypothesis,"mechanism");
    if(mechanism=="sleep_dependency") {const auto& detail=field(hypothesis,"sleep_detail");const auto nested=signature_at(field(detail,"root_cause"),depth+1);
        if(nested.null())return V();return A{mechanism,cause_identity::function_key(cause_identity::subject_name(detail)),canonical_thread(str(detail,"blocker_thread_name")),nested};}
    if(mechanism=="function_load") {auto name=str(hypothesis,"function");if(name.empty())name=str(field(hypothesis,"function_detail"),"name");name=cause_identity::function_key(name);return name.empty()?V():V(A{mechanism,name});}
    if(mechanism=="lock_contention") {const auto caller=canonical_caller(str(field(hypothesis,"wait_detail"),"caller"));return caller.empty()?V():V(A{mechanism,caller});}
    if(mechanism=="io_blocking") {const auto& detail=field(hypothesis,"io_detail");const auto thread=canonical_thread(str(detail,"thread_name")),file=str(detail,"file");return thread.empty()&&file.empty()?V():V(A{mechanism,thread,file});}
    return mechanism=="cpu_supply"||mechanism=="priority_insufficiency"||
        mechanism=="cpu_scheduling_delay"||mechanism=="priority_inversion"?V(A{mechanism}):V();
}
void display_at(V& cause,std::size_t depth) {
    if(depth>8||!object(&cause))return;
    auto title=label_at(cause,depth,true);const auto mechanism=cause_identity::mechanism(cause);
    if(mechanism=="harmony_dirty_layout")title="脏节点刷新触发长时间布局";
    else if(title=="原因待确认"&&!str(cause,"root_cause").empty())title=str(cause,"root_cause");
    else if(title=="原因待确认"&&(mechanism=="content_submission_observed"||
            str(cause,"source")=="window_observation"||str(cause,"source")=="window_execution")&&
            !str(cause,"summary").empty())title=str(cause,"summary");
    if(title=="原因待确认"&&str(cause,"root_cause").empty())return;
    title=conclusion_display_text(title);
    if(!title.empty())cause["root_cause_display"]=O{{"schema","native-root-cause-display/1"},
        {"title",title},{"mechanism",mechanism},{"raw_function_name_preserved",true}};
    if(auto* detail=get(cause,"sleep_detail"))if(auto* nested=get(*detail,"root_cause"))display_at(*nested,depth+1);
}
}
V concrete_signature(const V& hypothesis) {return signature_at(hypothesis,0);}
std::string display_title(const V& hypothesis) {return conclusion_display_text(label_at(hypothesis,0,true));}
void project_cause_display(V& cause) {display_at(cause,0);}
void project_conclusion_display(V& finding) {
    if(auto* primary=get(finding,"primary_conclusion"))display_at(*primary,0);
    for(const char* family:{"hypotheses","native_frame_explanations","content_submission_summaries"})
        if(auto* values=get(finding,family))if(auto* list=std::get_if<A>(&values->data))for(auto& cause:*list)display_at(cause,0);
    if(auto* local=get(finding,"frame_local_conclusion"))if(auto* cause=get(*local,"conclusion"))display_at(*cause,0);
}
namespace {
// A presentation directory over admitted causes. Diagnostic/validation groups
// and their original accounting are deliberately left intact.
struct CategoryInput {
    const V* finding=nullptr;
    const V* window=nullptr;
    const V* eligibility=nullptr;
    I detail_index=-1;
};
template<class Inputs> V root_categories(const Inputs& selected,const A& original_groups,bool window_domain=false) {
    struct App {std::set<std::string> observations,sources;std::vector<I> samples;};
    struct Category {
        std::string mechanism,title;V signature;A members;
        std::set<std::string> member_keys,observations,sources,groups;
        std::map<std::string,App> apps;
        std::map<std::pair<std::string,I>,std::vector<std::pair<I,I>>> intervals;
        bool exact=true;
    };
    std::map<std::string,std::vector<std::string>> groups_by_hypothesis;
    std::map<std::string,V> saved_group_counts;
    for(const auto& group:original_groups) {
        saved_group_counts.emplace(str(group,"id"),field(group,"affected_metric_count"));
        for(const auto& ref:rows(field(group,"hypothesis_refs")))groups_by_hypothesis[string(&ref)].push_back(str(group,"id"));
    }
    std::vector<Category> categories;std::map<std::string,std::size_t> positions;A unresolved;
    for(const auto& input:selected) {
        const auto* finding=input.finding;
        const auto source=str(*finding,"source_id"),observation=str(*finding,"observation_id");
        const auto window_id=input.window?str(*input.window,"window_id"):std::string();
        const auto counted_observation=window_domain?window_id:observation;
        auto application=str(field(*finding,"scope"),"application");
        if(application.empty())application=str(field(*finding,"scope"),"application_name");
        if(window_domain) {
            const auto target_app=str(field(*input.window,"window"),"application_name");
            if(!target_app.empty())application=target_app;
        }
        const auto add=[&](const V& cause,const char* family,std::size_t index,bool explanation) {
            if(input.eligibility&&str(*input.eligibility,"admission")=="supported_gap_primary") {
                const auto& allowed=field(*input.eligibility,"cause_ref");
                if(std::string(family)!="hypotheses"||int_at(allowed,"index").value_or(-1)!=I(index)||
                    field(allowed,"id").json()!=field(cause,"id").json()||
                    field(allowed,"signature_key").json()!=field(cause,"signature_key").json())return;
            }
            if(model(cause)||str(cause,"source")=="codrax"||str(cause,"source")=="model")return;
            const auto admission=str(cause,"impact_admission");
            if(admission=="below_threshold"||admission=="not_quantified")return;
            const auto outer_mechanism=cause_identity::mechanism(cause);
            auto mechanism=outer_mechanism;const V* root=&cause;std::string cause_path,root_object;
            I root_tid=int_at(cause,"root_cause_thread_id").value_or(int_at(cause,"thread_id").value_or(int_at(*finding,"thread_id").value_or(-1)));
            if(!explanation&&outer_mechanism=="sleep_dependency") {
                const auto path=cause_identity::supported_root(cause);
                if(path.root&&path.size>1) {
                    root=path.root;mechanism=cause_identity::mechanism(*root);
                    for(std::size_t level=0;level+1<path.size;++level) {
                        const auto& detail=field(*path.nodes[level],"sleep_detail");
                        root_tid=int_at(detail,"blocker_thread_id").value_or(-1);
                        root_object=canonical_thread(str(detail,"blocker_thread_name"));
                        cause_path+=(cause_path.empty()?"":"/")+std::string("sleep_detail/root_cause");
                    }
                }
            }
            const bool supported=str(cause,"status")=="supported";
            const bool admitted=explanation&&str(cause,"impact_admission")=="admitted"&&
                !rows(field(field(cause,"investigation_detail"),"intervals")).empty()&&
                str(cause,"source")!="window_observation"&&str(cause,"causal_status")!="not_established";
            V ref=O{{"field",family},{"index",I(index)},{"id",field(cause,"id")},
                {"signature_key",field(cause,"signature_key")},{"mechanism",mechanism},{"path",cause_path},
                {"role",explanation?"independent_native_explanation":
                    !field(cause,"id").null()&&field(cause,"id").json()==field(field(*finding,"primary_conclusion"),"id").json()?"primary_hypothesis":"core_hypothesis"}};
            if(source.empty()||observation.empty()||counted_observation.empty()||root_tid<=0||(!supported&&!admitted)||mechanism.empty()||mechanism=="unknown") {
                unresolved.emplace_back(O{{"source_id",source},{"observation_id",observation},{"cause_ref",std::move(ref)}});return;
            }
            V signature=concrete_signature(*root);
            if(explanation&&admitted) {
                if(mechanism=="harmony_dirty_layout")signature=A{mechanism};
                else {
                    const auto object=cause_identity::function_key(str(cause,"root_cause"));
                    if(object.empty())signature=V();else signature=A{mechanism,object};
                }
            }
            if(signature.null()) {
                unresolved.emplace_back(O{{"source_id",source},{"observation_id",observation},{"cause_ref",std::move(ref)},
                    {"reason","concrete_cause_object_unavailable"}});return;
            }
            // Plain scheduling roots concern the recorded task object; do not
            // merge different known threads merely under a generic label.
            if(!explanation&&mechanism!="function_load"&&mechanism!="sleep_dependency"&&
                    (mechanism=="cpu_supply"||mechanism=="priority_insufficiency"||
                     mechanism=="priority_inversion"||mechanism=="cpu_scheduling_delay")) {
                const auto object=root_object.empty()?canonical_thread(str(*finding,"thread_name")):root_object;
                if(object.empty()||root_tid<=0){unresolved.emplace_back(O{{"source_id",source},{"observation_id",observation},{"cause_ref",std::move(ref)}});return;}
                signature=A{signature,object};root_object=object;
            }
            if(!cause_path.empty()&&(root_tid<=0||root_object.empty())) {
                unresolved.emplace_back(O{{"source_id",source},{"observation_id",observation},{"cause_ref",std::move(ref)},
                    {"reason","supported_root_thread_identity_unavailable"}});return;
            }
            if(mechanism=="lock_contention") {
                const auto& detail=field(*root,"wait_detail");
                for(const char* key:{"lock_id","lock_address","address"})if(!field(detail,key).null()) {
                    signature=A{signature,key,field(detail,key),source};break;
                }
            }
            const auto key=signature.json();auto found=positions.find(key);
            if(found==positions.end()) {
                Category category;category.mechanism=mechanism;category.signature=signature;
                category.title=mechanism=="harmony_dirty_layout"?"脏节点刷新触发长时间布局":
                    explanation?str(cause,"root_cause"):
                    !root_object.empty()&&(mechanism=="cpu_supply"||mechanism=="priority_insufficiency"||mechanism=="priority_inversion"||mechanism=="cpu_scheduling_delay")?root_object+display_title(*root):display_title(*root);
                category.title=conclusion_display_text(category.title);
                found=positions.emplace(key,categories.size()).first;categories.push_back(std::move(category));
            }
            auto& category=categories[found->second];
            const auto member_key=source+'\0'+observation+'\0'+family+'/'+std::to_string(index)+'\0'+window_id;
            if(!category.member_keys.insert(member_key).second)return;
            const I tid=root_tid;
            const auto amount=field(*root,"impact_duration_ns");
            V member=O{{"source_id",source},{"observation_id",observation},{"thread_id",tid},
                {"cause_ref",std::move(ref)},{"impact_duration_ns",amount},{"saved_metric_id",field(*finding,"metric_id")},
                {"saved_metric_count",field(*finding,"count")},{"application",application}};
            if(window_domain) {
                member["window_ref"]=O{{"window_id",window_id},{"source_id",source},
                    {"input_row",field(field(*input.window,"window"),"row")}};
                member["finding_ref"]=O{{"field","details"},{"index",input.detail_index},
                    {"scope_identity_id",field(*input.eligibility,"scope_identity_id")}};
            }
            const I position=I(category.members.size());category.members.push_back(std::move(member));
            category.observations.insert(source+'\0'+counted_observation);category.sources.insert(source);
            const auto app_key=application.empty()?"__unknown_source__/"+source:application;
            auto& app=category.apps[app_key];app.observations.insert(source+'\0'+counted_observation);app.sources.insert(source);
            if(app.samples.size()<3)app.samples.push_back(position);
            if(!explanation) {
                const auto hypothesis_ref=stable_integer_identity("hypothesis",A{observation,field(cause,"mechanism"),field(cause,"cause"),field(cause,"function")});
                const auto linked=groups_by_hypothesis.find(hypothesis_ref);
                if(linked!=groups_by_hypothesis.end())category.groups.insert(linked->second.begin(),linked->second.end());
            }
            const auto& exact=rows(field(field(*root,"investigation_detail"),"intervals"));
            if(exact.empty()||tid<=0)category.exact=false;
            else for(const auto& interval:exact) {
                const I a=int_at(interval,"start_ns").value_or(-1),b=int_at(interval,"end_ns").value_or(-1);
                if(a<0||b<=a){category.exact=false;continue;}
                category.intervals[{source,tid}].emplace_back(a,b);
            }
        };
        const auto& hypotheses=rows(field(*finding,"hypotheses"));
        for(std::size_t index=0;index<hypotheses.size();++index)add(hypotheses[index],"hypotheses",index,false);
        const auto& explanations=rows(field(*finding,"native_frame_explanations"));
        for(std::size_t index=0;index<explanations.size();++index)add(explanations[index],"native_frame_explanations",index,true);
    }
    A output;
    for(auto& category:categories) {
        I union_ns=0;
        const auto add_union=[&](I amount) {
            constexpr I maximum=9007199254740991LL;
            if(amount<0||amount>maximum-union_ns){category.exact=false;return;}
            union_ns+=amount;
        };
        if(category.exact)for(auto& partition:category.intervals) {
            auto& spans=partition.second;std::sort(spans.begin(),spans.end());I first=-1,last=-1;
            for(const auto& span:spans) {
                if(first<0){first=span.first;last=span.second;}
                else if(span.first<=last)last=std::max(last,span.second);
                else{add_union(last-first);first=span.first;last=span.second;}
            }
            if(first>=0)add_union(last-first);
        }
        A apps;
        for(const auto& entry:category.apps) {
            A samples;for(const I value:entry.second.samples)samples.emplace_back(value);
            apps.emplace_back(O{{"application",entry.first.rfind("__unknown_source__/",0)==0?V():V(entry.first)},
                {"observation_count",I(entry.second.observations.size())},{"source_count",I(entry.second.sources.size())},
                {"representative_member_indices",std::move(samples)}});
        }
        A metric_refs;for(const auto& id:category.groups)metric_refs.emplace_back(O{{"group_id",id},{"saved_affected_metric_count",saved_group_counts.at(id)}});
        output.emplace_back(O{{"id",stable_integer_identity("root-category",category.signature)},
            {"mechanism",category.mechanism},{"object_signature",category.signature},{"title",category.title},
            {"members",std::move(category.members)},{"observation_count",I(category.observations.size())},
            {"source_count",I(category.sources.size())},{"application_distribution",std::move(apps)},
            {"original_group_metric_counts",std::move(metric_refs)},
            {"contribution_union_ns",category.exact?V(union_ns):V()},
            {"contribution_union_status",category.exact?"saved_exact_intervals":"exact_cause_intervals_not_recorded"},
            {"count_basis",window_domain?"target_source_window_id_union_not_scope_count":"target_source_observation_id_union_not_function_calls"},
            {"category_kind","shared_mechanism_object_not_shared_code_defect"},{"cross_application_causal_claim",false},
            {"estimated_gain_ns",V()}});
    }
    return O{{"schema","native-root-cause-categories/1"},{"categories",std::move(output)},
        {"unresolved_cause_refs",std::move(unresolved)},{"original_groups_preserved",true},
        {"observation_domain",window_domain?"fence_window":"target_observation"}};
}
V root_categories(const std::vector<const V*>& selected,const A& original_groups) {
    std::vector<CategoryInput> inputs;inputs.reserve(selected.size());
    for(const auto* finding:selected)inputs.push_back({finding,nullptr,nullptr,-1});
    return root_categories(inputs,original_groups);
}
}
std::string window_scope_identity(const V& identity) {
    return stable_identity("scope-identity",A{"fence-window-scope-ref/2",canonical_scope_identity(identity,true)});
}
void project_window_categories(V& analysis) {
    auto* values=get(analysis,"window_calculations");
    auto* windows=values?std::get_if<A>(&values->data):nullptr;
    if(!windows)return;
    std::vector<CategoryInput> inputs;A unavailable;
    for(auto& window:*windows) {
        const auto& frozen=field(window,"window");
        auto source_id=str(field(window,"raw_trace_window"),"source_id");
        std::set<std::string> scope_sources;
        for(const auto& binding:rows(field(window,"category_scope_refs"))) {
            const auto source=str(binding,"source_id");if(!source.empty())scope_sources.insert(source);
        }
        if(source_id.empty()&&scope_sources.size()==1)source_id=*scope_sources.begin();
        window["window_source_id"]=source_id.empty()?V():V(source_id);
        window["window_id"]=stable_identity("fence-window",A{"fence-window-input/1",source_id,frozen});
        const auto& details=rows(field(window,"details"));
        using Located=std::pair<const V*,I>;
        std::map<std::string,std::vector<Located>> located;
        std::map<std::string,std::size_t> observations;
        for(const auto& observation:rows(field(window,"observations"))) {
            if(!object(get(observation,"scope_identity")))continue;
            ++observations[str(observation,"source_id")+'\0'+str(observation,"observation_id")+'\0'+
                window_scope_identity(field(observation,"scope_identity"))];
        }
        for(std::size_t n=0;n<details.size();++n) {
            const auto& finding=details[n];
            if(!object(get(finding,"scope_identity")))continue;
            const auto key=str(finding,"source_id")+'\0'+str(finding,"observation_id")+'\0'+
                window_scope_identity(field(finding,"scope_identity"));
            located[key].push_back({&finding,I(n)});
        }
        std::set<std::string> seen;
        for(const auto& binding:rows(field(window,"category_scope_refs"))) {
            const auto admission=str(binding,"admission"),source=str(binding,"source_id"),
                observation=str(binding,"observation_id"),scope_id=str(binding,"scope_identity_id");
            if(source.empty()||observation.empty()||scope_id.empty()||
                (admission!="selected_long_frame"&&admission!="supported_gap_primary"))continue;
            const auto scope_key=source+'\0'+observation+'\0'+scope_id;
            const auto found=located.find(scope_key);
            if(found==located.end()||found->second.size()!=1||observations[scope_key]!=1)continue;
            const auto& location=found->second.front();const auto& finding=*location.first;
            if(str(finding,"side")!="target"||source_id.empty()||source!=source_id)continue;
            const auto key=source+'\0'+observation+'\0'+std::to_string(location.second)+'\0'+admission;
            if(seen.insert(key).second)inputs.push_back({&finding,&window,&binding,location.second});
        }
    }
    auto directory=root_categories(inputs,rows(field(analysis,"groups")),true);
    std::set<std::string> covered;
    for(const auto& category:rows(field(directory,"categories")))
        for(const auto& member:rows(field(category,"members")))covered.insert(str(field(member,"window_ref"),"window_id"));
    for(const auto& window:*windows)if(!covered.count(str(window,"window_id"))) {
        const auto& conclusion=field(window,"native_window_conclusion");
        unavailable.emplace_back(O{{"window_ref",O{{"window_id",field(window,"window_id")},
            {"source_id",field(window,"window_source_id")},
            {"input_row",field(field(window,"window"),"row")}}},
            {"conclusion_ref",object(&conclusion)?V(O{{"field","native_window_conclusion"}}):V()},
            {"kind","uncategorized_saved_window_result"},{"causal_claim",field(conclusion,"causal_claim")}});
    }
    directory["unclassified_window_refs"]=std::move(unavailable);
    analysis["root_cause_categories"]=std::move(directory);
}
V business_finding_projection(const V& finding) {
    O out;
    for(const auto* name:{"observation_id","source_id","side","metric_kind","metric_id","count",
            "start_ns","end_ns","thread_id","thread_name","scope","selection","platform",
            "analysis_depth"})
        if(const auto* value=get(finding,name))out.emplace(name,*value);
    V projected(std::move(out));
    A hypotheses;
    for(const auto& row:rows(field(finding,"hypotheses"))) {
        O small;for(const auto* name:{"mechanism","status","source","cause","function"})
            if(const auto* value=get(row,name))small.emplace(name,*value);
        small["_reduction_features"]=features(finding,row);
        small["_reduction_label"]=label(row);
        small["_reduction_signature"]=concrete_signature(row);
        hypotheses.emplace_back(std::move(small));
    }
    projected["hypotheses"]=std::move(hypotheses);
    projected["_reduction_empty_features"]=features(finding,V::object());
    return projected;
}
static void project_business_groups_impl(V& analysis,const V& config,const FindingRowReader* source) {
    const bool projected=source!=nullptr;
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
        for(const auto& hypothesis:rows(field(*finding,"hypotheses"))) {const auto signature=projected?field(hypothesis,"_reduction_signature"):concrete_signature(hypothesis);if(!signature.null()&&validated.count(signature.json()))hypotheses.push_back(hypothesis);}
        if(hypotheses.empty())continue;
        auto copy=*finding;copy["hypotheses"]=V(std::move(hypotheses));formal_findings.push_back(std::move(copy));++formal_count;
    }
    std::vector<const V*> formal;for(const auto& finding:formal_findings)formal.push_back(&finding);
    auto groups=fold_groups(selected,projected);auto formal_groups=fold_groups(formal,projected);counterexamples(groups,all,projected);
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
    if(!source)analysis["root_cause_categories"]=root_categories(selected,groups);
    else {
        // Categories consume complete causes one finding at a time, in the
        // exact same sorted selection order as the materialized implementation.
        struct Inputs {
            const FindingRowReader& source;const std::vector<std::size_t>& positions;
            struct Iterator {
                const Inputs* input;std::size_t at;mutable std::shared_ptr<const V> row;
                CategoryInput operator*()const{row=input->source.read(input->positions.at(at));return {row.get(),nullptr,nullptr,-1};}
                Iterator& operator++(){row.reset();++at;return *this;}
                bool operator!=(const Iterator& other)const{return at!=other.at;}
            };
            Iterator begin()const{return {this,0,{}};}
            Iterator end()const{return {this,positions.size(),{}};}
        };
        std::vector<std::size_t> positions;positions.reserve(selected.size());
        for(const auto* row:selected)positions.push_back(std::size_t(row-findings.data()));
        analysis["root_cause_categories"]=root_categories(Inputs{*source,positions},groups);
    }
    analysis["groups"]=V(std::move(groups));analysis["formal_groups"]=V(std::move(formal_groups));analysis["scope_views"]=V(std::move(views));
    const auto budget=int_at(field(config,"budgets"),"max_group_candidates").value_or(10000);
    if(budget<1)throw std::invalid_argument("max_group_candidates must be positive");
    analysis["grouping_coverage"]=O{{"selected",I(selected.size())},{"grouped",I(selected.size())},{"deferred",0},
        {"formally_validated",formal_count},{"pending_validation",I(selected.size())-formal_count},{"batch_size_hint",budget}};
}
void project_business_groups(V& analysis,const V& config){project_business_groups_impl(analysis,config,nullptr);}
void project_business_groups_projected(V& analysis,const V& config,const FindingRowReader& source){project_business_groups_impl(analysis,config,&source);}
V project_version_categories(const V& request) {
    struct Counts {std::set<std::string> values[2];};
    struct Row {std::string id,title,mechanism;bool trace_local=false;Counts count;std::map<std::string,Counts> apps;std::map<std::string,std::pair<V,Counts>> operations;};
    std::vector<Row> output;std::map<std::string,std::size_t> positions;
    std::set<std::string> observed[2],explained[2];bool complete[2]={false,false};V target_directory;
    const auto& findings=rows(field(request,"findings"));
    std::map<std::string,const V*> index;
    for(const auto& finding:findings) {
        const auto key=str(finding,"side")+'\0'+str(finding,"source_id")+'\0'+str(finding,"observation_id");
        if(index.count(key))throw std::invalid_argument("duplicate saved comparison finding identity");
        index[key]=&finding;
    }
    for(int side=0;side<2;++side) {
        std::vector<const V*> selected;
        const auto side_name=side==0?"target":"baseline";
        for(const auto& finding:findings) {
            if(str(finding,"side")!=side_name||str(finding,"metric_kind")!="jank"||num_at(finding,"count").value_or(0)<=0)continue;
            if(str(finding,"source_id").empty()||str(finding,"observation_id").empty())throw std::invalid_argument("missing saved comparison finding identity");
            selected.push_back(&finding);observed[side].insert(str(finding,"source_id")+'\0'+str(finding,"observation_id"));
        }
        const auto directory=root_categories(selected,A{});
        if(side==0)target_directory=directory;
        for(const auto& category:rows(field(directory,"categories"))) {
            const auto id=str(category,"id");auto found=positions.find(id);
            if(found==positions.end()) {found=positions.emplace(id,output.size()).first;Row row;row.id=id;row.title=str(category,"title");row.mechanism=str(category,"mechanism");output.push_back(std::move(row));}
            auto& row=output[found->second];
            const auto* signature=array(&field(category,"object_signature"));
            row.trace_local=row.mechanism=="lock_contention"&&signature&&signature->size()==4&&
                ((*signature)[1].text()=="lock_id"||(*signature)[1].text()=="lock_address"||(*signature)[1].text()=="address");
            for(const auto& member:rows(field(category,"members"))) {
                const auto key=str(member,"source_id")+'\0'+str(member,"observation_id");
                row.count.values[side].insert(key);explained[side].insert(key);
                const auto app=str(member,"application");if(app.empty())continue;
                row.apps[app].values[side].insert(key);
                const auto* finding=index.at(std::string(side_name)+'\0'+key);const auto& scope=field(*finding,"scope");
                auto take=[&](std::initializer_list<const char*> names)->V {for(auto name:names)if(!field(scope,name).null()&&field(scope,name).json()!=V("").json())return field(scope,name);return V();};
                const auto name=take({"operation_name","operation","atom_scene_operation"}),ordinal=take({"operation_index","operation_ordinal"}),test=take({"test_case_name","test_case","test_scene_name"});
                if(name.null()||ordinal.null()||test.null())continue;
                V location=O{{"app_name",app},{"test_case_name",test},{"operation_index",python_str(ordinal)},{"operation_name",name}};
                auto& operation=row.operations[location.json()];operation.first=location;operation.second.values[side].insert(key);
            }
        }
        const auto expected=int_at(field(request,"expected"),side_name);
        complete[side]=expected&&*expected>=0&&I(observed[side].size())==*expected&&observed[side]==explained[side];
    }
    const auto counts=[&](const Counts& value,bool trace_local=false) {
        const I target=I(value.values[0].size()),baseline=I(value.values[1].size());
        const bool matched=!trace_local||(target>0&&baseline>0);
        return V(O{{"target_count",complete[0]&&(!trace_local||target>0)?V(target):V()},
            {"baseline_count",complete[1]&&(!trace_local||baseline>0)?V(baseline):V()},
            {"target_observed_count",target},{"baseline_observed_count",baseline},
            {"comparison_status",!matched?"unmatched_trace_local_object":complete[0]&&complete[1]?"comparable":"incomplete_population"},
            {"delta",matched&&complete[0]&&complete[1]?V(target-baseline):V()}});
    };
    A result;
    for(const auto& row:output) {
        V item=counts(row.count,row.trace_local);item["id"]=row.id;item["title"]=row.title;item["mechanism"]=row.mechanism;
        A apps,operations;
        for(const auto& entry:row.apps) {auto app=counts(entry.second,row.trace_local);app["app_name"]=entry.first;apps.push_back(std::move(app));}
        for(const auto& entry:row.operations) {auto operation=counts(entry.second.second,row.trace_local);for(const auto& part:*object(&entry.second.first))operation[part.first]=part.second;operations.push_back(std::move(operation));}
        item["applications"]=std::move(apps);item["operations"]=std::move(operations);result.push_back(std::move(item));
    }
    O coverage;
    for(int side=0;side<2;++side)coverage[side==0?"target":"baseline"]=O{{"complete",complete[side]},
        {"observed",I(observed[side].size())},{"explained",I(explained[side].size())},
        {"unclassified_observed",I(observed[side].size()-explained[side].size())},
        {"expected",field(field(request,"expected"),side==0?"target":"baseline")}};
    return O{{"schema","native-report-version-comparison/1"},{"rows",std::move(result)},
        {"target_categories",std::move(target_directory)},{"coverage",std::move(coverage)}};
}
} // namespace perfsage::unit::grouping
