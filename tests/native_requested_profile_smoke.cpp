#include "analysis_unit_contract.h"
#include "unit_investigation.h"
#include "unit_business.h"

#include <cstdlib>
#include <cstdint>
#include <iostream>
#include <memory>
#include <vector>

extern "C" int perfsage_fence_explanation_coverage(const std::int64_t*,std::size_t,
        std::int64_t,std::int64_t*);

using namespace perfsage;
using namespace perfsage::unit;
using O=facts::Object;
using A=facts::Array;

#define REQUIRE(condition) do { if(!(condition)) { \
    std::cerr<<"failed "<<__LINE__<<": "#condition<<std::endl; std::abort(); \
} } while(false)

// Exercise the production incremental investigation boundary with immutable
// all-profile facts shared by both shallow and deep requests. No fact copying
// or test-only analysis implementation is involved.
int main() {
    try {
        const Value case_scope=O{{"test_case_name","case"},{"test_case_execution_id","001"}};
        const Value group_a=O{{"source_id","trace-a"},{"acquisition_group",O{
            {"dataset_id","dataset"},{"selection_id","A"}}}};
        auto second_trace=group_a;second_trace["source_id"]="trace-a2";
        auto group_b=group_a;group_b["acquisition_group"]["selection_id"]="B";
        REQUIRE(physical_execution_identity(group_a,case_scope)==physical_execution_identity(second_trace,case_scope));
        REQUIRE(physical_execution_identity(group_a,case_scope)!=physical_execution_identity(group_b,case_scope));
        auto other_case=case_scope;other_case["test_case_name"]="other";
        REQUIRE(physical_execution_identity(group_a,case_scope)!=physical_execution_identity(group_a,other_case));
        REQUIRE(physical_execution_identity(group_a,Value::object())!=
            physical_execution_identity(second_trace,Value::object()));
        auto store=std::make_shared<facts::Store>();
        store->names[10]="app.main";store->processes[10]=100;
        store->names[11]="worker";store->processes[11]=100;
        store->states[10]={{0,50000000,1,1,0,3},{50000000,100000000,2,2,0,1}};
        store->states[11]={{0,50000000,3,3,0,1}};
        store->functions[10]={facts::Function{0,100000000,1,1,10,0,100,-1,
            "Choreographer#doFrame 1",{},false,true}};
        store->functions[11]={facts::Function{0,50000000,2,2,11,0,100,-1,
            "workerCompute",{},false,true}};
        store->wakes[10]={{50000000,11,10,100,1,2,3,3,false}};
        SourceSet sources;SourceEntry source;source.owner=store;source.store=store.get();
        source.descriptor=O{{"platform","aosp"},{"source_id","requested-profile"},
            {"trace_id","requested-profile"},{"sha256",std::string(64,'d')},
            {"side","target"},{"status","available"}};
        sources.entries.push_back(source);
        std::uint32_t cancelled=0;ControlView control{&cancelled};
        Value policy=O{{"function_load_min_duration_ms",1.0},
            {"function_load_min_running_ratio",.10},{"mechanism_min_impact_ms",1.0},
            {"mechanism_min_impact_ratio",.10},{"explanation_minimum_ms",1.0},
            {"explanation_min_duration_ms",1.0},{"network_min_duration_ms",1.0},
            {"supply_threshold_ms",1.0},{"sleep_supply_ratio_threshold",.60},
            {"low_priority_min_duration_ms",1.0},{"low_priority_min_runnable_ratio",.5},
            {"_constraints",O{{"allowed_thread_ids",Value()},{"exclude_mechanisms",A{}}}},
            {"_query_budget",O{{"max_investigation_nodes",I(16)},
                {"max_wakeup_depth",I(4)},{"sleep_wakeup_min_duration_us",0.0}}},
            {"_native_execution",O{{"unit_identity","requested-profile"},
                {"analysis_fingerprint","requested-profile"},{"continuation",O{}},
                {"continuation_request",Value()}}}};
        Value budget=Value::object();
        auto query=make_scope_queries(sources,policy,budget,control);
        ScopeRequest full;full.source_index=0;full.tid=10;full.profile="all";
        full.ranges={{10,0,100000000}};
        const auto measured=query->query(full);
        REQUIRE(measured&&measured->metadata.at("profile").text()=="all");
        REQUIRE(measured->states_ns[2]==50000000);
        REQUIRE(std::get<bool>(measured->metadata.at("coverage").at("complete").data));

        const auto run=[&](const char* profile,const char* purpose,const char* id) {
            ScopeRequest request=full;request.profile=profile;
            request.identity=O{{"observation_id",id},{"purpose",purpose},{"side","target"},
                {"metric_kind","jank_control"},{"count",I(0)},
                {"scope",O{{"application","app.main"}}}};
            EvidenceSet evidence;evidence.additional.push_back({request,measured});
            ScopePlan empty;ComparisonPlan comparisons;Value current_budget=Value::object();
            return investigate_requested_scopes(sources,empty,evidence,comparisons,*query,
                policy,current_budget,{request},control);
        };
        const auto shallow=run("shallow","normal_control","shallow-control");
        REQUIRE(shallow.findings.items().size()==1);
        const auto& shallow_finding=shallow.findings.items().front();
        REQUIRE(shallow_finding.at("query_profile").text()=="all");
        REQUIRE(shallow_finding.at("analysis_depth").text()=="shallow");
        REQUIRE(shallow_finding.at("sleep_investigation").null());
        REQUIRE(shallow_finding.at("dependency_remaining_nodes").null());
        REQUIRE(std::get<O>(shallow.continuation.at("dependency_queries").data).empty());

        // The same frozen evidence really contains a resolvable wake dependency:
        // passing all must enter that path and consume its node budget.
        const auto deep=run("all","normal_control","deep-control");
        REQUIRE(deep.findings.items().size()==1);
        const auto& deep_finding=deep.findings.items().front();
        REQUIRE(deep_finding.at("analysis_depth").text()=="deep");
        REQUIRE(!deep_finding.at("sleep_investigation").null());
        REQUIRE(deep_finding.at("dependency_remaining_nodes").integer()<16);
        REQUIRE(!std::get<O>(deep.continuation.at("dependency_queries").data).empty());
        // Interleaved sources must keep original request ordinals, duplicate
        // diagnostics, per-query grants and continuation routing at every width.
        {
            SourceSet many;
            for(int i=0;i<3;++i) {
                auto entry=source;
                entry.descriptor["source_id"]="requested-"+std::to_string(i);
                entry.descriptor["side"]=i==1?"baseline":"target";
                many.entries.push_back(std::move(entry));
            }
            const auto make_request=[&](std::size_t index,const char* id,const char* profile) {
                auto r=full;r.source_index=index;r.profile=profile;
                r.identity=O{{"observation_id",id},{"purpose","normal_control"},
                    {"side",index==1?"baseline":"target"},{"metric_kind","jank_control"},
                    {"count",I(0)},{"scope",O{{"application","app.main"}}}};
                return r;
            };
            const auto a=make_request(0,"parallel-a","all");
            const auto b=make_request(1,"parallel-b","shallow");
            const auto c=make_request(2,"parallel-c","all");
            const auto d=make_request(1,"parallel-d","all");
            std::vector<ScopeRequest> requests{a,b,a,c,d};
            const auto canonical=[](const InvestigationResults& r,const Value& state) {
                Value value=O{{"findings",r.findings},{"decisions",r.decisions},
                    {"receipts",r.explanation_receipts},{"optimizations",r.optimizations},
                    {"continuation",r.continuation},{"diagnostics",r.diagnostics},
                    {"model_candidates",r.model_candidates},{"budget",state}};
                const auto clean=[&](auto&& self,Value& v,const std::string& parent)->void {
                    if(auto* fields=std::get_if<O>(&v.data)) {
                        if(parent=="diagnostics")fields->erase("elapsed_ms");
                        if(parent=="runnable_contention")fields->erase("elapsed_ns");
                        for(auto& field:*fields)self(self,field.second,field.first);
                    } else if(auto* rows=std::get_if<A>(&v.data))
                        for(auto& row:*rows)self(self,row,parent);
                };
                clean(clean,value,"");return value.json();
            };
            const auto execute=[&](std::size_t width,const std::vector<ScopeRequest>& pending,Value& state) {
                auto current=control;current.workers=width;
                auto port=make_scope_queries(many,policy,state,current);
                EvidenceSet facts;
                for(const auto* r:{&a,&b,&c,&d}) {
                    auto measured_request=*r;measured_request.profile="all";
                    facts.additional.push_back({measured_request,port->query(measured_request)});
                }
                ScopePlan empty;ComparisonPlan pairs;
                return investigate_requested_scopes(many,empty,facts,pairs,*port,
                    policy,state,pending,current);
            };
            Value serial_state=Value::object();
            const auto expected=execute(1,requests,serial_state);
            REQUIRE(expected.findings.items().size()==4);
            for(const auto width:{2u,4u,8u}) {
                Value state=Value::object();
                const auto actual=execute(width,requests,state);
                REQUIRE(canonical(actual,state)==canonical(expected,serial_state));
                auto serial_resume=serial_state;
                const auto resumed_expected=execute(1,requests,serial_resume);
                REQUIRE(canonical(resumed_expected,serial_resume)==canonical(expected,serial_state));
                const auto resumed=execute(width,requests,state);
                REQUIRE(canonical(resumed,state)==canonical(resumed_expected,serial_resume));
            }
            const auto failure=[&](std::size_t width,std::vector<ScopeRequest> pending) {
                Value state=Value::object();
                try{execute(width,pending,state);}catch(const std::exception& e){return std::string(e.what());}
                return std::string();
            };
            auto invalid=requests;invalid[1].profile="invalid";invalid[2].tid=0;
            REQUIRE(failure(1,invalid)==failure(8,invalid));
            REQUIRE(failure(8,invalid).find("unknown native query profile")!=std::string::npos);
            auto conflict=requests;conflict[1].identity["observation_id"]="parallel-a";
            REQUIRE(failure(1,conflict)==failure(8,conflict));
            REQUIRE(failure(8,conflict).find("conflicting requests")!=std::string::npos);
            cancelled=1;REQUIRE(!failure(8,requests).empty());cancelled=0;
            Value recovered=Value::object();
            REQUIRE(canonical(execute(8,requests,recovered),recovered)==canonical(expected,serial_state));
        }
        ScopeRequest stable=full;stable.profile="shallow";
        stable.identity=O{{"observation_id","stable-control"},{"purpose","normal_control"},
            {"side","target"},{"metric_kind","jank_control"},{"count",I(0)}};
        auto unrelated=stable;unrelated.identity["observation_id"]="unrelated-control";
        EvidenceSet stable_evidence;stable_evidence.additional={{unrelated,nullptr},{stable,measured}};
        ScopePlan no_roots;ComparisonPlan no_pairs;Value stable_budget=Value::object();
        const auto stable_shallow=investigate_requested_scopes(sources,no_roots,stable_evidence,
            no_pairs,*query,policy,stable_budget,{stable},control);
        stable.profile="all";stable_evidence.additional.push_back({stable,measured});
        const auto stable_deep=investigate_requested_scopes(sources,no_roots,stable_evidence,
            no_pairs,*query,policy,stable_budget,{stable},control);
        REQUIRE(stable_shallow.findings.items()[0].at("scope_identity").at("ordinal").integer()==1);
        REQUIRE(stable_shallow.findings.items()[0].at("scope_identity").json()==
            stable_deep.findings.items()[0].at("scope_identity").json());
        // A mechanism first seen on an associated thread carries that child's
        // scope, while the successful promotion authorizes its parent finding.
        auto joined_scope=stable_shallow.findings.items()[0].at("scope_identity");
        joined_scope["thread_id"]=I(11);joined_scope["start_ns"]=I(50000000);
        Value joined_receipt=O{{"scope",joined_scope},{"id","joined-only"},
            {"mechanism","synchronous_wait"},{"signature_key",Value()},
            {"observation_id","stable-control"},{"status","not_applicable"},
            {"budget",O{{"phase","shallow"}}}};
        auto before_joined=stable_shallow;
        before_joined.explanation_receipts.push(joined_receipt);
        auto after_joined=stable_deep;
        joined_receipt["budget"]["phase"]="deep";
        after_joined.explanation_receipts.push(joined_receipt);
        auto merged_joined=before_joined;
        merge_investigation(merged_joined,after_joined,{stable});
        REQUIRE(merged_joined.findings.items()[0].at("analysis_depth").text()=="deep");
        I joined_count=0;
        for(const auto& receipt:merged_joined.explanation_receipts.items())
            if(receipt.at("id").text()=="joined-only") {
                ++joined_count;REQUIRE(receipt.json()==joined_receipt.json());
            }
        REQUIRE(joined_count==1);
        // A sibling parent's receipt is not authorized by the above promotion,
        // even if it was accidentally stamped with the same observation label.
        auto sibling_before=before_joined,sibling_after=after_joined;
        sibling_before.explanation_receipts.items().back()["scope"]["ordinal"]=I(999);
        sibling_after.explanation_receipts.items().back()["scope"]["ordinal"]=I(999);
        bool rejected_sibling=false;
        try {merge_investigation(sibling_before,sibling_after,{stable});}
        catch(const std::runtime_error& error) {
            rejected_sibling=std::string(error.what()).find("conflicting incremental explanation receipts identity")!=std::string::npos;
        }
        REQUIRE(rejected_sibling);
        bool rejected_unauthorized=false;
        try {auto unauthorized=before_joined;merge_investigation(unauthorized,after_joined,{});}
        catch(const std::runtime_error&) {rejected_unauthorized=true;}
        REQUIRE(rejected_unauthorized);
        auto prior_shallow=stable;prior_shallow.profile="shallow";
        EvidenceSet failed_upgrade_evidence;
        failed_upgrade_evidence.additional={{unrelated,nullptr},{prior_shallow,measured},{stable,nullptr}};
        const auto failed_upgrade=investigate_requested_scopes(sources,no_roots,failed_upgrade_evidence,
            no_pairs,*query,policy,stable_budget,{stable},control);
        REQUIRE(failed_upgrade.findings.items().empty());
        REQUIRE(!stable_shallow.explanation_receipts.items().empty());
        REQUIRE(failed_upgrade.explanation_receipts.items().empty());
        const auto& attempt_receipts=failed_upgrade.diagnostics.at("items").items().front().at("attempt_receipts").items();
        REQUIRE(!attempt_receipts.empty());
        for(const auto& receipt:attempt_receipts) {
            REQUIRE(receipt.at("status").text()=="not_checked");
            REQUIRE(receipt.at("scope").json()==stable_shallow.findings.items()[0].at("scope_identity").json());
        }
        REQUIRE(failed_upgrade.diagnostics.at("items").items().front().at("additional_scope_upgrade")
            .at("status").text()=="attempted_unassessed");
        auto first_failed=stable;first_failed.identity["observation_id"]="first-failed-control";
        EvidenceSet first_failed_evidence;first_failed_evidence.additional={{first_failed,nullptr}};
        const auto first_failure=investigate_requested_scopes(sources,no_roots,first_failed_evidence,
            no_pairs,*query,policy,stable_budget,{first_failed},control);
        REQUIRE(first_failure.findings.items().size()==1);
        REQUIRE(first_failure.findings.items()[0].at("analysis_status").text()=="unassessed");

        ScopePlan roots;EvidenceSet root_evidence;
        for(I index=0;index<3;++index) {
            ScopeDescriptor root;root.ordinal=std::size_t(index);root.source_index=0;
            root.tid=10;root.start_ns=0;root.end_ns=100000000;root.purpose="jank";
            root.observation=O{{"observation_id","root-"+std::to_string(index)},
                {"metric_kind","jank"},{"metric_id","metric-"+std::to_string(index)},
                {"side","target"},{"count",I(1)},{"scope",O{{"application","app.main"}}},
                {"operation_alignment",O{{"status","matched"},{"operation_name","Tap"}}}};
            root.frame_links.push_back({10,1,0,100000000,"main"});
            roots.scopes.push_back(root);root_evidence.scopes.push_back(measured);
        }
        ComparisonPlan initial;initial.deep_investigation_plan=O{
            {"representative_target_ids",A{"root-0"}},
            {"representative_fact_ids",A{"root-0"}},
            {"representative_population",A{O{{"observation_id","root-0"}},
                O{{"observation_id","root-1"}},O{{"observation_id","root-2"}}}}};
        ComparisonItem paired;paired.target_scope=1;
        paired.comparison=O{{"status","unpaired"},{"reason","physical_frame_unmatched"}};
        initial.items.push_back(paired);
        Value initial_budget=Value::object();
        const auto first=investigate_scopes(sources,roots,root_evidence,initial,*query,
            policy,initial_budget,control);
        REQUIRE(first.findings.items().size()==3);
        for(std::size_t index=0;index<3;++index) {
            const auto& finding=first.findings.items()[index];
            REQUIRE(finding.at("observation_id").text()=="root-"+std::to_string(index));
            REQUIRE(finding.at("query_profile").text()=="all");
            // Even a legacy frozen subset cannot downgrade another root.
            REQUIRE(finding.at("analysis_depth").text()=="deep");
            REQUIRE(!finding.at("sleep_investigation").null());
        }
        REQUIRE(std::get<O>(first.continuation.at("dependency_queries").data).size()==roots.scopes.size());

        // Stored legacy promotion requests retain their explicit scope checks.
        // This compatibility API is not used to select current root janks.
        const auto& promoted=roots.scopes[1];
        const Value original_identity=O{{"ordinal",I(promoted.ordinal)},
            {"source_index",I(promoted.source_index)},{"thread_id",promoted.tid},
            {"start_ns",promoted.start_ns},{"end_ns",promoted.end_ns},
            {"observation",promoted.observation}};
        ScopeRequest promotion=full;promotion.identity=O{{"observation_id","root-1"},
            {"purpose","jank"},{"side","target"},{"metric_kind","jank"},
            {"original_scope_identity",original_identity},{"original_observation",promoted.observation}};
        auto promoted_evidence=root_evidence;
        promoted_evidence.additional.push_back({promotion,measured});
        Value promoted_budget=Value::object();
        const auto promoted_result=investigate_requested_scopes(sources,roots,promoted_evidence,
            initial,*query,policy,promoted_budget,{promotion},control);
        REQUIRE(promoted_result.findings.items().size()==1);
        const auto& promoted_finding=promoted_result.findings.items().front();
        REQUIRE(promoted_finding.at("scope_identity").json()==original_identity.json());
        REQUIRE(promoted_finding.at("analysis_depth").text()=="deep");
        REQUIRE(promoted_finding.at("observation_id").text()=="root-1");
        REQUIRE(promoted_finding.at("metric_id").text()=="metric-1");
        REQUIRE(promoted_finding.at("operation_alignment").at("status").text()=="matched");
        REQUIRE(promoted_finding.at("comparison").json()==paired.comparison.json());
        REQUIRE(!promoted_finding.at("sleep_investigation").null());
        REQUIRE(std::get<O>(promoted_result.continuation.at("dependency_queries").data).size()==1);
        auto unavailable_evidence=root_evidence;
        unavailable_evidence.additional.push_back({promotion,nullptr});
        Value unavailable_budget=Value::object();
        const auto failed=investigate_requested_scopes(sources,roots,unavailable_evidence,
            initial,*query,policy,unavailable_budget,{promotion},control);
        REQUIRE(failed.findings.items().empty());
        // Failed deep work must remain an attempt. These mechanism identities
        // already have shallow receipts; publishing not_checked under the same
        // key makes the production incremental merger reject the whole unit.
        REQUIRE(failed.explanation_receipts.items().empty());
        const auto& failed_attempt=failed.diagnostics.at("items").items().front();
        REQUIRE(!failed_attempt.at("attempt_receipts").items().empty());
        for(const auto& receipt:failed_attempt.at("attempt_receipts").items()) {
            REQUIRE(receipt.at("status").text()=="not_checked");
            REQUIRE(receipt.at("scope").json()==original_identity.json());
            REQUIRE(receipt.at("observation_id").text()=="root-1");
            REQUIRE(receipt.at("request_identity").json()==promotion.identity.json());
        }
        REQUIRE(failed.diagnostics.at("items").items().front().at("root_promotion")
            .at("status").text()=="attempted_unassessed");
        REQUIRE(std::get<O>(failed.continuation.at("dependency_queries").data).empty());
        auto preserved=first;
        merge_investigation(preserved,failed,{promotion});
        REQUIRE(preserved.findings.json()==first.findings.json());
        REQUIRE(preserved.explanation_receipts.json()==first.explanation_receipts.json());
        auto partial_measurement=std::make_shared<ScopeEvidence>(*measured);
        partial_measurement->metadata["coverage"]["complete"]=false;
        partial_measurement->metadata["coverage"]["known_ns"]=I(50000000);
        partial_measurement->metadata["coverage"]["unknown_ns"]=I(50000000);
        auto partial_evidence=root_evidence;
        partial_evidence.additional.push_back({promotion,partial_measurement});
        Value partial_budget=Value::object();
        const auto partial=investigate_requested_scopes(sources,roots,partial_evidence,
            initial,*query,policy,partial_budget,{promotion},control);
        REQUIRE(!partial.findings.items().empty());
        REQUIRE(!partial.explanation_receipts.items().empty());
        // The population planner does not own startup/explicit-window work.
        // Empty representative membership must not revoke that entry's deep
        // authorization simply because the same result contains a plan.
        ScopePlan startup;auto startup_scope=roots.scopes[0];startup_scope.purpose="startup";
        startup_scope.observation["observation_id"]="startup-root";
        startup_scope.observation["metric_kind"]="startup";
        startup.scopes.push_back(startup_scope);
        EvidenceSet startup_evidence;startup_evidence.scopes.push_back(measured);
        Value startup_budget=Value::object();
        const auto startup_result=investigate_scopes(sources,startup,startup_evidence,initial,
            *query,policy,startup_budget,control);
        REQUIRE(startup_result.findings.items().size()==1);
        REQUIRE(startup_result.findings.items()[0].at("analysis_depth").text()=="deep");
        REQUIRE(!startup_result.findings.items()[0].at("sleep_investigation").null());
        ScopePlan fence;auto fence_scope=roots.scopes[1];fence_scope.purpose="fence_frame";
        fence_scope.observation["window"]=O{{"row",I(1)}};
        fence_scope.observation["frame_decision"]=O{{"present_fence_gap",O{
            {"start_ns",I(0)},{"end_ns",I(100000000)}}}};
        fence.scopes.push_back(fence_scope);
        auto final_projection=promoted_result;
        Value fence_identity=original_identity;
        fence_identity["observation"]=fence_scope.observation;
        final_projection.findings.items()[0]["scope_identity"]=fence_identity;
        for(auto& receipt:final_projection.explanation_receipts.items())receipt["scope"]=fence_identity;
        final_projection.display_evidence["fence_window_contributions"]=A{};
        refresh_fence_window_contributions(final_projection,fence);
        const auto& projected_gap=final_projection.display_evidence.at("fence_window_contributions").items();
        REQUIRE(projected_gap.size()==1);
        REQUIRE(projected_gap[0].at("observation_id").text()=="root-1");
        REQUIRE(projected_gap[0].at("contributions").items().size()==1);
        REQUIRE(std::get<bool>(projected_gap[0].at("contributions").items()[0].at("supported").data)==
            (promoted_finding.at("primary_conclusion").at("status").text()=="supported"));
        // M1: the proven adjacent wait-return range must reach the contribution
        // receipt unchanged, and the production clipping kernel must account
        // for that range (denominator, union and clipping) with real receipt
        // rows. The receipt is built by the production function; only the
        // scope/finding/receipt inputs are synthetic.
        auto complete_scope=fence_scope;
        complete_scope.observation["frame_decision"]=O{{"present_fence_gap",O{
            {"start_ns",I(1053000000)},{"end_ns",I(1078000000)},{"duration_ns",I(25000000)},
            {"basis","wait_return_endpoint_delta"},{"adjacency","proven"},
            {"timestamp_semantics","wait_return_upper_bound"}}}};
        ScopePlan complete_plan;complete_plan.scopes.push_back(complete_scope);
        auto complete_projection=final_projection;
        complete_projection.findings.items()[0]["unknown_ns"]=I(0);
        complete_projection.findings.items()[0]["primary_conclusion"]=O{
            {"mechanism","synchronous_wait"},{"status","supported"},
            {"candidate_impact_ns",I(20000000)}};
        Value complete_identity=original_identity;
        complete_identity["observation"]=complete_scope.observation;
        complete_projection.findings.items()[0]["scope_identity"]=complete_identity;
        complete_projection.explanation_receipts=A{O{{"scope",complete_identity},
            {"status","supported"},{"coverage",O{{"complete",true}}},
            {"budget",O{{"status","complete"}}}}};
        complete_projection.display_evidence["fence_window_contributions"]=A{};
        refresh_fence_window_contributions(complete_projection,complete_plan);
        const auto& complete_rows=
            complete_projection.display_evidence.at("fence_window_contributions").items();
        REQUIRE(complete_rows.size()==1);
        REQUIRE(complete_rows[0].at("coverage_status").text()=="complete");
        REQUIRE(complete_rows[0].at("gap_duration_ns").integer()==25000000);
        const auto& receipt_contributions=complete_rows[0].at("contributions").items();
        REQUIRE(receipt_contributions.size()==1);
        REQUIRE(receipt_contributions[0].at("gap_start_ns").integer()==1053000000);
        REQUIRE(receipt_contributions[0].at("gap_end_ns").integer()==1078000000);
        REQUIRE(receipt_contributions[0].at("unclipped_impact_ns").integer()==20000000);
        REQUIRE(receipt_contributions[0].at("participant_count").integer()==1);
        // Production row encoding: frame_start, frame_end, gap_start, gap_end,
        // impact, supported, participants, endpoint.
        auto coverage=[](std::vector<std::int64_t> rows,std::int64_t budget) {
            std::int64_t out[2]{};
            REQUIRE(perfsage_fence_explanation_coverage(rows.data(),rows.size()/8,budget,out)==0);
            return std::make_pair(out[0],out[1]);
        };
        const auto single=coverage({1053000000,1075000000,1053000000,1078000000,
            20000000,1,1,0},25000000);
        REQUIRE(single.first==20000000);REQUIRE(single.second==5000000);
        const auto overlap=coverage({1053000000,1065000000,1053000000,1078000000,12000000,1,1,0,
            1063000000,1078000000,1053000000,1078000000,15000000,1,1,0},25000000);
        REQUIRE(overlap.first==25000000);REQUIRE(overlap.second==0);
        const auto clipped=coverage({1000000000,1078000000,1053000000,1078000000,
            78000000,1,1,0},25000000);
        REQUIRE(clipped.first==25000000);REQUIRE(clipped.second==0);
        std::cout<<"requested profile scope smoke passed\n";
    } catch(const std::exception& error) {
        std::cerr<<error.what()<<std::endl;return 1;
    }
}
