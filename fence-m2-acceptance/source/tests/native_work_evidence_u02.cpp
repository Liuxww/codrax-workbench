#include "analysis_unit_contract.h"
#include <cassert>
#include <chrono>
#include <iostream>
#include <stdexcept>
using namespace perfsage::unit;
using perfsage::facts::Object;using perfsage::facts::Array;

namespace {
bool flag(const Value& value){return std::get<bool>(value.data);}
template<class F> void rejects(F&& f){bool rejected=false;try{f();}catch(const std::exception&){rejected=true;}assert(rejected);}
Value observation(){return Object{{"observation_id","u02-observation"},{"id","u02-observation"}};}
Value finding() {
    const Value coverage=Object{{"requested_ns",200},{"known_ns",200},{"unknown_ns",0},{"complete",true}};
    // A unit-projection fixture representing an already audited decision. It is
    // not an independent test that the root cause engine proved this decision.
    const Value primary=Object{{"id","original-decision"},{"root_cause_id","running_function"},
        {"status","supported"},{"impact_duration_ns",200},{"scheduler_state","running"},
        {"decision_audit",Object{{"coverage",coverage},{"checked_fact_families",Array{"scheduler_states","function_calls"}},{"gaps",Array{}}}}};
    return Object{{"observation_id","u02-observation"},{"scope_identity",Object{{"source_index",0},
        {"thread_id",10},{"start_ns",100},{"end_ns",300},{"observation",observation()}}},
        {"primary_conclusion",primary},{"decision_ids",Array{"original-decision"}},
        {"hypotheses",Array{primary}},{"continuation",Object{
            {"query_id","query-original"},{"stop_reason","completed"},
            {"completed_coverage",Object{{"event_families_complete",true},{"wakeup_frontier_count",0}}},
            {"quality_gaps",Array{}},{"partial_reasons",Array{}}}},
        {"wakeup_source_graph",Object{{"edges",Array{Object{{"waker_tid",11},{"wakee_tid",10},
            {"start_ns",100},{"end_ns",200},{"relation","observed_wakeup_source"},
            {"causal_claim",false},{"source_lines",Array{1,2}}}}}}}};
}
}

int main() {
    try {
        auto store=std::make_shared<perfsage::facts::Store>();
        store->names[10]="app";store->processes[10]=100;
        store->states[10]={{100,300,1,2,0,1}};
        store->functions[10]={
            perfsage::facts::Function{100,300,1,2,10,0,100,-1,"same",{},false,true},
            perfsage::facts::Function{120,180,3,4,10,0,100,0,"same",{},false,true}};
        SourceSet sources;SourceEntry source;source.owner=store;source.store=store.get();
        source.descriptor=Object{{"source_id","u02-source"},{"side","target"},{"status","observed"},
            {"test_case_name","case"},{"test_case_execution_id","execution"}};
        sources.entries.push_back(source);
        std::uint32_t cancelled=0;ControlView control{&cancelled};Value budget=Value::object();
        auto query=make_scope_queries(sources,Value::object(),budget,control);
        ScopeRequest request;request.source_index=0;request.tid=10;request.profile="all";request.ranges={{10,100,300}};
        auto measured=query->query(request);assert(measured&&measured->calls.size/9==2);
        ScopePlan plan;ScopeDescriptor scope;scope.ordinal=0;scope.source_index=0;scope.tid=10;
        scope.start_ns=100;scope.end_ns=300;scope.observation=observation();plan.scopes.push_back(scope);
        plan.frame_inventory=Object{{"measured_normal_frame_count",3},{"unmeasured_frame_count",2}};
        EvidenceSet evidence;evidence.scopes.push_back(measured);
        InvestigationResults investigation;investigation.findings=Array{finding()};
        WorkIdentityView identities;identities.unit_ref=Object{{"unit_identity","unit"},
            {"analysis_fingerprint","fingerprint"},{"kind","trace"},{"parser_revision",Value()}};
        identities.population_coverage.status=WorkIdentityView::PopulationCoverage::Status::complete;
        identities.population_coverage.requested=identities.population_coverage.enumerated=1;
        identities.population_coverage.not_examined=0;identities.population_coverage.unit="unit_test_problem_scope";
        identities.population_coverage.reason="explicit_projection_port_fixture";
        auto owner=std::make_shared<const Value>(source.descriptor);identities.sources.push_back({owner.get(),owner});
        const auto unchanged=investigation.findings.json();
        const auto view=collect_work_evidence(plan,evidence,investigation,identities,control);
        const auto projection=project_work_evidence(view,control);
        const auto& depth=projection.at("analysis_depth_summary");const auto& work=projection.at("work_evidence_summary");
        assert(depth.at("counts").at("eligible").integer()==1);
        assert(depth.at("counts").at("supported").integer()==1);
        assert(flag(depth.at("complete")));
        assert(work.at("segments").items().size()==2);
        assert(work.at("contains").items().size()==1);
        assert(work.at("contains").items()[0].items().back().text()=="not_a_dependency");
        assert(!flag(work.at("wakeup_sources").items()[0].items()[6]));
        assert(depth.at("normal_population").at("eligible").integer()==3);
        assert(depth.at("normal_population").at("examined").null());
        assert(investigation.findings.json()==unchanged);
        assert(projection.json().size()<=1024*1024);
        assert(work.at("projection_reserved_bytes").integer()<=8*1024*1024);

        auto window_plan=plan;window_plan.scopes[0].observation["window"]=Object{{"row",1}};
        const Value frozen_windows=Array{Object{{"row",1}},Object{{"row",2}}};
        const Value calculated_windows=Array{
            Object{{"window",Object{{"row",1}}},{"status","analyzed"}},
            Object{{"window",Object{{"row",2}}},{"status","outside_trace"}}};
        const auto window_coverage=work_population_coverage(window_plan,frozen_windows,calculated_windows,
            Array{source.descriptor},"fence-gap",control);
        assert(window_coverage.status==WorkIdentityView::PopulationCoverage::Status::incomplete);
        assert(window_coverage.requested==2&&window_coverage.enumerated==2&&window_coverage.not_examined==1);
        const auto absent_window_coverage=work_population_coverage(window_plan,frozen_windows,Value(),
            Array{source.descriptor},"fence-gap",control);
        assert(absent_window_coverage.status==WorkIdentityView::PopulationCoverage::Status::not_recorded);
        auto incomplete_identities=identities;incomplete_identities.population_coverage=window_coverage;
        const auto incomplete_projection=project_work_evidence(
            collect_work_evidence(plan,evidence,investigation,incomplete_identities,control),control);
        assert(incomplete_projection.at("analysis_depth_summary").at("counts").null());
        assert(incomplete_projection.at("analysis_depth_summary").at("count_lower_bounds").at("supported").null());
        assert(!flag(incomplete_projection.at("analysis_depth_summary").at("complete")));
        auto long_hypotheses=investigation;
        long_hypotheses.findings.items()[0]["hypotheses"]=Array(33,finding().at("primary_conclusion"));
        long_hypotheses.findings.items()[0]["hypotheses"].items()[32]["status"]="conflicting";
        const auto bounded_hypotheses=project_work_evidence(
            collect_work_evidence(plan,evidence,long_hypotheses,identities,control),control);
        assert(!flag(bounded_hypotheses.at("analysis_depth_summary").at("complete")));
        assert(bounded_hypotheses.at("analysis_depth_summary").at("counts").at("supported").integer()==0);

        // Same observation, second required scope was not measured. Neither a
        // supported first scope nor a matching label completes that observation.
        auto two=plan;auto second=scope;second.ordinal=1;second.tid=11;two.scopes.push_back(second);
        auto missing=evidence;missing.scopes.push_back(nullptr);
        const auto partial=project_work_evidence(collect_work_evidence(two,missing,investigation,identities,control),control);
        const auto& partial_counts=partial.at("analysis_depth_summary").at("counts");
        assert(partial_counts.at("eligible").integer()==1&&partial_counts.at("partial").integer()==1);
        assert(partial_counts.at("supported").integer()==0);

        // Large irrelevant arbitrary objects remain borrowed. The projection
        // neither copies them nor serializes them to estimate their size.
        auto large_descriptor=source.descriptor;
        large_descriptor["clock_alignment"]=Array(20000,Value(Object{{"irrelevant",Array{1,2,3}}}));
        large_descriptor["code_version"]=large_descriptor.at("clock_alignment");
        auto large_owner=std::make_shared<const Value>(std::move(large_descriptor));
        auto bounded_ids=identities;bounded_ids.sources[0]={large_owner.get(),large_owner};
        auto large_investigation=investigation;
        large_investigation.findings.items()[0]["decision_ids"]=Array(20000,Value("original-decision"));
        large_investigation.findings.items()[0]["wakeup_source_graph"]["edges"].items()[0]["source_lines"]=Array(20000,Value(7));
        const auto bounded=project_work_evidence(collect_work_evidence(plan,evidence,large_investigation,bounded_ids,control),control);
        assert(bounded.json().size()<=1024*1024);
        assert(bounded.at("work_evidence_summary").at("projection_reserved_bytes").integer()<=8*1024*1024);
        assert(bounded.at("work_evidence_summary").at("wakeup_sources").items()[0].items()[7].items().size()==2);

        auto malformed=std::make_shared<ScopeEvidence>(*measured);malformed->source_calls.size=1;
        auto invalid=evidence;invalid.scopes[0]=malformed;
        rejects([&]{collect_work_evidence(plan,invalid,investigation,identities,control);});
        cancelled=1;rejects([&]{collect_work_evidence(plan,evidence,investigation,identities,control);});cancelled=0;

        const Value unit="unit";
        const std::vector<WorkEvidenceSummaryRef> refs{{&unit,&depth,&work}};
        const auto reduced=reduce_work_evidence(refs,identities.unit_ref,control);
        assert(reduced.at("analysis_depth_summary").at("counts").at("supported").integer()==1);
        auto wrong=work;wrong["population_ref"]["unit_identity"]="other";
        rejects([&]{reduce_work_evidence({{&unit,&depth,&wrong}},identities.unit_ref,control);});
        const auto legacy=reduce_work_evidence({{&unit,nullptr,nullptr}},identities.unit_ref,control);
        assert(legacy.at("analysis_depth_summary").at("counts").null());
        assert(!flag(legacy.at("analysis_depth_summary").at("complete")));

        const auto started=std::chrono::steady_clock::now();
        for(int i=0;i<1000;++i) {
            const auto result=project_work_evidence(view,control);
            assert(result.at("work_evidence_summary").at("additional_queries").integer()==0);
        }
        const auto elapsed=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-started).count();
        std::cout<<"U02 smoke passed; project_1000_ms="<<elapsed<<" derived_bytes="<<view.derived_bytes<<"\n";
        return 0;
    }catch(const std::exception& error){std::cerr<<error.what()<<"\n";return 1;}
}
