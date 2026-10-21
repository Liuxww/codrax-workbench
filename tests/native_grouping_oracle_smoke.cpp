#include "unit_grouping.h"
#include "unit_json.h"

#include <cassert>
#include <fstream>
#include <iostream>
#include <iterator>
#include <optional>
#include <string>

using perfsage::facts::Array;
using perfsage::facts::Object;
using perfsage::facts::Value;
namespace {
std::optional<long double> number(const Value& value) {
    if(const auto* integer=std::get_if<std::int64_t>(&value.data))return *integer;
    if(const auto* real=std::get_if<double>(&value.data))return *real;
    return std::nullopt;
}
bool equal(const Value& actual,const Value& expected) {
    if(const auto a=number(actual);a) {
        const auto b=number(expected);return b&&*a==*b;
    }
    if(const auto* a=std::get_if<Array>(&actual.data)) {
        const auto* b=std::get_if<Array>(&expected.data);
        if(!b||a->size()!=b->size())return false;
        for(std::size_t index=0;index<a->size();++index)
            if(!equal((*a)[index],(*b)[index]))return false;
        return true;
    }
    if(const auto* a=std::get_if<Object>(&actual.data)) {
        const auto* b=std::get_if<Object>(&expected.data);
        if(!b||a->size()!=b->size())return false;
        for(const auto& entry:*a) {
            const auto found=b->find(entry.first);
            if(found==b->end()||!equal(entry.second,found->second))return false;
        }
        return true;
    }
    return actual.json()==expected.json();
}
}

void cause_display_categories() {
    namespace g=perfsage::unit::grouping;
    const auto load=[](const char* name) {return Value(Object{{"mechanism","function_load"},{"status","supported"},
        {"function",name},{"impact_duration_ns",std::int64_t(12000000)}});};
    auto a=load("H:UIVsyncTask[timestamp:168284551794][vsyncID:3054][instanceID:700000]");
    auto b=load("H:UIVsyncTask[timestamp:168284661794][vsyncID:3055][instanceID:700001]");
    assert(g::concrete_signature(a).json()==g::concrete_signature(b).json());
    assert(g::concrete_signature(load("HTTP2")).json()!=g::concrete_signature(load("L2")).json());
    const auto original=a.at("function").text();g::project_cause_display(a);
    assert(a.at("function").text()==original);
    assert(a.at("root_cause_display").at("title").text()=="H:UIVsyncTask高负载");
    Value root=Object{{"mechanism","cpu_scheduling_delay"},{"status","supported"}};
    Value wait=Object{{"mechanism","sleep_dependency"},{"status","supported"},
        {"sleep_detail",Object{{"blocker_thread_id",514},{"blocker_thread_name","wk:0/-20/0/12"},
            {"blocked_subject",Object{{"kind","function"},{"name","H:ExecuteJS"}}},{"root_cause",root}}}};
    g::project_cause_display(wait);
    assert(wait.at("root_cause_display").at("title").text()=="H:ExecuteJS被wk:0/-20/0/12阻塞，CPU调度延迟");
    assert(!g::concrete_signature(wait).null());
    for(int i=0;i<10;++i)wait=Object{{"mechanism","sleep_dependency"},{"status","supported"},
        {"sleep_detail",Object{{"root_cause",std::move(wait)}}}};
    assert(g::concrete_signature(wait).null());
    const auto finding=[](const char* obs,const char* app,Value cause) {
        return Value(Object{{"source_id",std::string("source-")+obs},{"observation_id",obs},{"side","target"},
            {"thread_id",100},{"thread_name","main"},{"count",1},{"start_ns",0},{"end_ns",100000000},
            {"scope",Object{{"application",app}}},{"selection",Object{{"selected",true}}},
            {"hypotheses",Array{std::move(cause)}}});
    };
    auto f1=finding("one","photos",a),f2=finding("two","amap",b);
    Value dirty=Object{{"root_cause_id","harmony_dirty_layout"},{"root_cause","AlbumSetPage 等 6 个节点 脏节点刷新触发长时间布局"},
        {"source","trace_mechanism"},{"impact_admission","admitted"},{"impact_duration_ns",12000000},
        {"investigation_detail",Object{{"intervals",Array{Object{{"start_ns",100},{"end_ns",200}}}}}}};
    f1["native_frame_explanations"]=Array{dirty};
    f2["native_frame_explanations"]=Array{dirty};
    Value analysis=Object{{"findings",Array{f1,f2}},{"hypothesis_validation",Object{{"hypotheses",Array{}}}}};
    const auto saved=analysis.at("findings").json();g::project_business_groups(analysis,Object{});
    assert(analysis.at("findings").json()==saved);
    const auto& directory=analysis.at("root_cause_categories");
    assert(directory.at("schema").text()=="native-root-cause-categories/1");
    const auto& categories=directory.at("categories").items();assert(categories.size()==2);
    assert(categories[0].at("title").text()=="H:UIVsyncTask高负载");
    assert(categories[0].at("observation_count").integer()==2);
    assert(categories[0].at("application_distribution").items().size()==2);
    for(const auto& app:categories[0].at("application_distribution").items())assert(app.at("observation_count").integer()==1);
    assert(categories[0].at("contribution_union_ns").null()); // no wall-clock fallback
    assert(categories[1].at("title").text()=="脏节点刷新触发长时间布局");
    assert(categories[1].at("contribution_union_ns").integer()==200); // different source domains
    assert(categories[0].at("members").items()[0].at("cause_ref").at("field").text()=="hypotheses");
    assert(categories[1].at("members").items()[0].at("cause_ref").at("field").text()=="native_frame_explanations");
    assert(categories[1].at("members").items()[0].at("cause_ref").at("index").integer()==0);
    assert(categories[1].at("estimated_gain_ns").null());

    Value shared_wait=Object{{"mechanism","sleep_dependency"},{"status","supported"},{"impact_duration_ns",12000000},
        {"sleep_detail",Object{{"blocker_thread_id",514},{"blocker_thread_name","CookieMonsterCl"},
            {"blocked_function","H:ExecuteJS"},{"root_cause",Object{{"mechanism","cpu_scheduling_delay"},
                {"status","supported"},{"impact_duration_ns",12000000}}}}}};
    auto other_wait=shared_wait;other_wait["sleep_detail"]["blocked_function"]="OtherWaitCall";
    analysis=Object{{"findings",Array{finding("wait-one","photos",shared_wait),finding("wait-two","amap",other_wait)}},
        {"hypothesis_validation",Object{{"hypotheses",Array{}}}}};
    g::project_business_groups(analysis,Object{});
    const auto& terminal=analysis.at("root_cause_categories").at("categories").items();assert(terminal.size()==1);
    assert(terminal[0].at("mechanism").text()=="cpu_scheduling_delay");
    assert(terminal[0].at("observation_count").integer()==2);
    assert(terminal[0].at("members").items()[0].at("thread_id").integer()==514);
    assert(terminal[0].at("members").items()[0].at("cause_ref").at("path").text()=="sleep_detail/root_cause");
    auto lock1=Object{{"mechanism","lock_contention"},{"status","supported"},
        {"wait_detail",Object{{"caller","same_caller"},{"lock_id","lock-one"}}}};
    auto lock2=lock1;lock2["wait_detail"]["lock_id"]="lock-two";
    analysis=Object{{"findings",Array{finding("lock-one","photos",lock1),finding("lock-two","photos",lock2)}},
        {"hypothesis_validation",Object{{"hypotheses",Array{}}}}};
    g::project_business_groups(analysis,Object{});
    assert(analysis.at("root_cause_categories").at("categories").items().size()==2);
    auto unknown=finding("unknown","photos",Object{{"mechanism","function_load"},{"status","insufficient"},{"function","H:UIVsyncTask"}});
    analysis=Object{{"findings",Array{unknown}},{"hypothesis_validation",Object{{"hypotheses",Array{}}}}};
    g::project_business_groups(analysis,Object{});
    assert(analysis.at("root_cause_categories").at("categories").items().empty());
    assert(!analysis.at("root_cause_categories").at("unresolved_cause_refs").items().empty());
}

int main(int argc,char** argv) {
    cause_display_categories();
    assert(argc==2);
    std::ifstream stream(argv[1],std::ios::binary);assert(stream);
    const std::string bytes((std::istreambuf_iterator<char>(stream)),{});
    const auto fixtures=perfsage::unit::parse_json(bytes);
    assert(!fixtures.items().empty());
    for(const auto& fixture:fixtures.items()) {
        Array validated,optimizations;
        // This fixture freezes the grouping projection with an explicitly
        // supplied validated signature set. It is not an evidence-completeness
        // fixture and does not authorize the full reducer to invent checks.
        for(const auto& signature:fixture.at("signatures").items())
            validated.emplace_back(Object{{"signature",signature},{"validation_complete",true}});
        for(const auto& finding:fixture.at("findings").items())
            if(const auto* selected=std::get_if<bool>(&finding.at("selection").at("selected").data);selected&&*selected)
                optimizations.emplace_back(Object{{"observation_id",finding.at("observation_id")},
                    {"recommendation_status","executable"}});
        Value analysis=Object{{"findings",fixture.at("findings")},{"optimizations",std::move(optimizations)},
            {"hypothesis_validation",Object{{"hypotheses",std::move(validated)}}}};
        perfsage::unit::grouping::project_business_groups(analysis,Object{{"budgets",Object{{"max_group_candidates",10000}}}});
        for(const auto& expected:std::get<Object>(fixture.at("expected").data)) {
            if(!equal(analysis.at(expected.first),expected.second)) {
                std::cerr<<fixture.at("name").text()<<": "<<expected.first<<" differs\n";
                return 1;
            }
        }
        assert(equal(analysis.at("findings"),fixture.at("findings")));
        for(const auto& group:analysis.at("groups").items())
            if(group.at("validation").at("counterexample_observations").integer()>0)
                for(const auto& member:group.at("members").items())
                    for(const auto& optimization:analysis.at("optimizations").items())
                        if(optimization.at("observation_id").json()==member.json())
                            assert(optimization.at("recommendation_status").text()=="evidence_only");
    }
}
