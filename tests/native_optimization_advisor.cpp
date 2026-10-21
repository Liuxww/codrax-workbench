#include "unit_optimization_advisor.h"
#include "unit_optimization_knowledge.h"
#include "unit_json.h"
#include <cassert>
#include <cstdio>
#include <set>
#include <stdexcept>
using namespace perfsage::unit;
using perfsage::facts::Object;using perfsage::facts::Array;

Value finding(const char* mechanism="image_decode",const char* status="supported") {
    return Object{{"observation_id","frame-1"},{"source_id","source-1"},{"side","target"},
        {"start_ns",I(0)},{"end_ns",I(100000000)},{"thread_id",100},
        {"scope",Object{{"platform","guest"},{"application","app"}}},
        {"primary_conclusion",Object{{"root_cause_id",mechanism},{"mechanism",mechanism},
            {"status",status},{"impact_duration_ns",I(80000000)}}},
        {"native_frame_work_facts",Object{{"functions",Array{}}}}};
}
Value call(const char* name) {
    return Object{{"id",7},{"name",name},{"thread_id",100},{"start_ns",I(1000000)},
        {"end_ns",I(80000000)},{"marker_complete",true},{"scheduler_coverage_complete",true},
        {"is_async",false},{"states_ns",Object{{"running",I(79000000)}}}};
}
Value run(Value value,const ControlView& c={}) {
    const auto old=value.at("primary_conclusion").json();Value values=Array{std::move(value)};
    project_optimization_advice(values,c);
    assert(values.items()[0].at("primary_conclusion").json()==old);
    return std::move(values.items()[0]);
}
const Array& proposals(const Value& f){return f.at("native_optimization_proposals").items();}

Value nested_cookie() {
    auto value=finding("sleep_dependency");
    value["primary_conclusion"]["sleep_detail"]=Object{{"blocker_thread_id",200},
        {"blocker_thread_name","CookieMonsterCl"},{"blocked_function","H:ExecuteJS"},
        {"root_cause",Object{{"mechanism","cpu_scheduling_delay"},{"root_cause_id","cpu_scheduling_delay"},
            {"status","supported"},{"impact_duration_ns",I(26209000)}}}};
    value["sleep_investigation"]=Object{{"top_blocker",Object{{"thread_id",200},
        {"intervals",Array{Object{{"start_ns",I(10000000)},{"end_ns",I(20000000)}},
            Object{{"start_ns",I(60000000)},{"end_ns",I(82852000)}}}},
        {"result",Object{{"thread_id",200},{"start_ns",I(10000000)},{"end_ns",I(82852000)},
            {"thread_identity",Object{{"thread_id",200},{"name","CookieMonsterCl"}}},
            {"query_coverage",Object{{"requested_ns",I(32852000)},{"unknown_ns",I(0)},{"complete",true}}}}}}}};
    return value;
}
void nested_scope_advice() {
    const auto result=run(nested_cookie());assert(proposals(result).size()==1);
    const auto& proposal=proposals(result).front();
    assert(proposal.at("research_level").integer()==1);
    assert(!std::get<bool>(proposal.at("code_change_approved").data));
    assert(proposal.at("expected_effect").at("estimated_gain_ns").null());
    const auto& scopes=proposal.at("scope_refs").items();assert(scopes.size()==1);
    assert(scopes[0].at("thread_id").integer()==200);
    assert(scopes[0].at("requested_ns").integer()==32852000);
    assert(scopes[0].at("bounds_semantics").text()=="bounding_only_not_contiguous_query");
    assert(proposal.at("parent_scope_ref").at("thread_id").integer()==100);
    auto partial=nested_cookie();partial["sleep_investigation"]["top_blocker"]["result"]["query_coverage"]["complete"]=false;
    auto rejected=run(partial);assert(proposals(rejected).empty());
    assert(!rejected.at("native_optimization_audit").at("gaps").items().empty());
    auto wrong=nested_cookie();wrong["sleep_investigation"]["top_blocker"]["result"]["thread_id"]=201;
    assert(proposals(run(wrong)).empty());
    auto unsupported=nested_cookie();unsupported["primary_conclusion"]["sleep_detail"]["root_cause"]["status"]="insufficient";
    assert(proposals(run(unsupported)).empty());
}

int main() {
    nested_scope_advice();
    const auto recipes=optimization::reviewed_recipes();assert(recipes.size>=15);
    std::set<std::string> ids;
    for(std::size_t i=0;i<recipes.size;++i) {
        const auto& r=recipes.data[i];assert(ids.insert(r.identity).second);
        assert(*r.patterns&&*r.before&&*r.after&&*r.requirement&&*r.exclusion&&*r.verification&&*r.reference);
    }
    auto value=run(finding());assert(proposals(value).size()==1);
    const auto& p=proposals(value).front();
    assert(p.at("research_level").integer()==1&&p.at("target_research_level").integer()==2);
    assert(p.at("status").text()=="candidate");
    assert(std::get<bool>(p.at("code_change_approved").data)==false);
    assert(p.at("expected_effect").at("estimated_gain_ns").null());
    assert(p.at("unresolved_gaps").items().size()==3);
    auto again=run(value);assert(proposals(again).front().at("proposal_id").text()==p.at("proposal_id").text());
    for(const char* status:{"candidate","insufficient","not_applicable","refuted"})assert(proposals(run(finding("image_decode",status))).empty());
    for(const char* id:{"unknown","oh_ui_layout_execution","aosp_render_sync_wait","network_wait","function_load"})assert(proposals(run(finding(id))).empty());
    auto excluded=finding();excluded["constraints"]=Object{{"exclude_mechanisms",Array{"image_decode"}}};
    assert(proposals(run(std::move(excluded))).empty());
    auto low=finding();low["primary_conclusion"]["impact_duration_ns"]=I(1000);assert(proposals(run(low)).empty());
    auto estimate=finding();estimate["primary_conclusion"]["impact_kind"]="estimated";assert(proposals(run(estimate)).empty());
    auto model=finding();model["primary_conclusion"]["source"]="llm";assert(proposals(run(model)).empty());
    auto oh=finding();oh["scope"]["platform"]="harmony";assert(proposals(run(oh)).empty());
    auto baseline=finding();baseline["side"]="baseline";assert(proposals(run(baseline)).empty());
    auto no_identity=finding();no_identity["observation_id"]=Value();assert(proposals(run(no_identity)).empty());
    auto multi=finding("unknown","insufficient");multi["hypotheses"]=Array{finding().at("primary_conclusion")};
    auto duplicate=multi.at("hypotheses").items().front();multi["native_frame_explanations"]=Array{duplicate};
    assert(proposals(run(multi)).size()==1);
    auto rv=finding("android_rv_bind");assert(proposals(run(rv)).empty());
    rv["native_frame_work_facts"]["functions"]=Array{call("RV FullInvalidate")};assert(proposals(run(rv)).size()==1);
    rv["native_frame_work_facts"]["functions"].items()[0]["is_async"]=true;assert(proposals(run(rv)).empty());
    rv["native_frame_work_facts"]["functions"].items()[0]["is_async"]=false;
    rv["native_frame_work_facts"]["functions"].items()[0]["scheduler_coverage_complete"]=false;
    assert(proposals(run(rv)).empty());
    auto buffer=finding("bufferqueue_wait");assert(proposals(run(buffer)).empty());
    buffer["native_frame_work_facts"]["buffer_backpressure"]=Object{{"thread_id",100},{"episodes",Array{Object{{"release_links",Array{
        Object{{"queue_identity_confirmed",true},{"queue_id","18446744073709551614"},{"buffer_sequence","7"}}}}}}}};
    assert(proposals(run(buffer)).size()==1);
    auto other_producer=buffer;
    other_producer["native_frame_work_facts"]["buffer_backpressure"]["thread_id"]=101;
    assert(proposals(run(other_producer)).empty());
    auto other_owner=rv;
    other_owner["native_frame_work_facts"]["functions"].items()[0]["scheduler_coverage_complete"]=true;
    other_owner["native_frame_work_facts"]["functions"].items()[0]["thread_id"]=101;
    assert(proposals(run(other_owner)).empty());
    auto raw=run(buffer);Value analysis=Object{{"findings",Array{raw,raw}}};
    auto portfolio=optimization_portfolio(analysis,{});assert(portfolio.at("groups").items().size()==1);
    assert(portfolio.at("groups").items()[0].at("observed_diagnosis_count").integer()==1);
    assert(portfolio.at("groups").items()[0].at("estimated_gain_ns").null());
    auto other=raw;other["observation_id"]="frame-2";other["native_optimization_proposals"].items()[0]["proposal_id"]="another";
    analysis["findings"]=Array{raw,other};assert(optimization_portfolio(analysis,{}).at("groups").items()[0].at("observed_diagnosis_count").integer()==2);
    std::uint32_t cancelled=1;bool caught=false;
    try {run(finding(),ControlView{&cancelled});}catch(const std::runtime_error&){caught=true;}
    assert(caught);
    std::puts("native optimization recipes, gates, unknown fallback, identity, budgets and non-additive grouping passed");
}
