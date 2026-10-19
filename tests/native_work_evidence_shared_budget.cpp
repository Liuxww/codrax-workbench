#include "analysis_unit_contract.h"
#include <cassert>
#include <chrono>
#include <iostream>
#include <stdexcept>
#include <limits>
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

namespace perfsage::unit {
WorkEvidenceView baseline_collect_work_evidence(const ScopePlan&,const EvidenceSet&,
    const InvestigationResults&,const WorkIdentityView&,const ControlView&);
Value baseline_project_work_evidence(const WorkEvidenceView&,const ControlView&);
Value baseline_reduce_work_evidence(const std::vector<WorkEvidenceSummaryRef>&,const Value&,const ControlView&);
}

int main() {
    try {
        constexpr std::size_t bytes=8*1024*1024,strings=256*1024;
        std::uint32_t cancelled=0;ControlView control{&cancelled};
        std::vector<I> calls{100,300,200,1,0,0,0,1,200};
        std::vector<I> states{200,0,0,0,0,0},source_calls{0,0};
        auto measured=std::make_shared<ScopeEvidence>();
        measured->calls={calls.data(),calls.size()};measured->call_states={states.data(),states.size()};
        measured->source_calls={source_calls.data(),source_calls.size()};
        measured->metadata=Object{{"coverage",Object{{"complete",true},{"unknown_ns",0}}}};
        ScopePlan plan;ScopeDescriptor scope;scope.ordinal=0;scope.source_index=0;scope.tid=10;
        scope.start_ns=100;scope.end_ns=300;scope.observation=observation();plan.scopes.push_back(scope);
        plan.frame_inventory=Object{{"measured_normal_frame_count",3},{"unmeasured_frame_count",0}};
        EvidenceSet evidence;evidence.scopes.push_back(measured);
        InvestigationResults investigation;investigation.findings=Array{finding()};
        Value source=Object{{"source_id","source"},{"side","target"},{"status","observed"},
            {"test_case_name","case"},{"test_case_execution_id","execution"}};
        WorkIdentityView ids;ids.sources.push_back({&source,{}});
        ids.unit_ref=Object{{"unit_identity","unit"},{"analysis_fingerprint","fingerprint"},{"kind","trace"}};
        ids.population_coverage.status=WorkIdentityView::PopulationCoverage::Status::complete;
        ids.population_coverage.unit="test_projection_fixture";ids.population_coverage.reason="explicit_fixture";
        const auto original=investigation.findings.json();
        const auto base=baseline_project_work_evidence(baseline_collect_work_evidence(plan,evidence,investigation,ids,control),control);
        const auto zero=project_work_evidence(collect_work_evidence(plan,evidence,investigation,ids,control),control);
        assert(base.json()==zero.json());
        assert(zero.at("work_evidence_summary").at("shared_prepaid_derived_bytes").null());
        const auto& legacy_work=zero.at("work_evidence_summary");
        assert(legacy_work.at("derived_bytes").integer()>0);
        assert(legacy_work.at("projection_reserved_bytes").integer()>0);
        assert(legacy_work.at("serialized_upper_bound_bytes").integer()>0);
        ids.prior_reservation={512*1024,64*1024};
        const auto shared=project_work_evidence(collect_work_evidence(plan,evidence,investigation,ids,control),control);
        const auto& work=shared.at("work_evidence_summary");
        assert(work.at("shared_prepaid_derived_bytes").integer()==512*1024);
        assert(work.at("shared_prepaid_string_bytes").integer()==64*1024);
        assert(work.at("own_projection_reserved_bytes").integer()==work.at("projection_reserved_bytes").integer());
        assert(work.at("shared_total_reserved_bytes").integer()==work.at("own_projection_reserved_bytes").integer()+512*1024);
        assert(work.at("shared_total_reserved_bytes").integer()<=I(bytes));
        assert(work.at("shared_total_string_reserved_bytes").integer()<=I(strings));
        assert(shared.at("analysis_depth_summary").at("counts").json()==zero.at("analysis_depth_summary").at("counts").json());
        assert(shared.at("analysis_depth_summary").at("normal_population").at("examined").null());
        ids.prior_reservation={bytes-16384,0};
        assert(std::get<Object>(project_work_evidence(collect_work_evidence(plan,evidence,investigation,ids,control),control).data).empty());
        ids.prior_reservation={std::numeric_limits<std::size_t>::max(),0};
        assert(std::get<Object>(project_work_evidence(collect_work_evidence(plan,evidence,investigation,ids,control),control).data).empty());
        ids.prior_reservation={0,strings};
        assert(std::get<Object>(project_work_evidence(collect_work_evidence(plan,evidence,investigation,ids,control),control).data).empty());
        ids.prior_reservation={0,strings-4096};
        const auto string_limited=project_work_evidence(collect_work_evidence(plan,evidence,investigation,ids,control),control);
        assert(flag(string_limited.at("analysis_depth_summary").at("capacity_limited")));
        assert(!flag(string_limited.at("analysis_depth_summary").at("complete")));
        assert(string_limited.at("analysis_depth_summary").at("counts").null());
        const Value unit("unit"),population=Object{{"analysis_fingerprint","fingerprint"}};
        std::vector<WorkEvidenceSummaryRef> refs{{&unit,&zero.at("analysis_depth_summary"),&zero.at("work_evidence_summary")}};
        const auto old_reduced=baseline_reduce_work_evidence(refs,population,control);
        assert(old_reduced.json()==reduce_work_evidence(refs,population,control).json());
        const auto reduced=reduce_work_evidence(refs,population,control,{512*1024,64*1024});
        assert(reduced.at("work_evidence_summary").at("shared_prepaid_derived_bytes").integer()==512*1024);
        assert(reduced.at("work_evidence_summary").at("shared_total_reserved_bytes").integer()<=I(bytes));
        assert(std::get<Object>(reduce_work_evidence(refs,population,control,{bytes,0}).data).empty());
        std::vector<WorkEvidenceSummaryRef> legacy{{&unit,nullptr,nullptr}};
        const auto legacy_reduced=reduce_work_evidence(legacy,population,control,{512*1024,64*1024});
        assert(legacy_reduced.at("analysis_depth_summary").at("counts").null());
        assert(!flag(legacy_reduced.at("analysis_depth_summary").at("complete")));
        cancelled=1;
        rejects([&]{collect_work_evidence(plan,evidence,investigation,ids,control);});
        rejects([&]{project_work_evidence({},control);});
        rejects([&]{reduce_work_evidence(refs,population,control,{bytes,strings});});
        cancelled=0;ids.prior_reservation={512*1024,64*1024};
        auto malformed=std::make_shared<ScopeEvidence>(*measured);malformed->calls.size=8;
        evidence.scopes[0]=malformed;
        rejects([&]{collect_work_evidence(plan,evidence,investigation,ids,control);});
        evidence.scopes[0]=measured;
        auto bad_source=ids;bad_source.sources[0].descriptor=nullptr;
        rejects([&]{collect_work_evidence(plan,evidence,investigation,bad_source,control);});
        assert(investigation.findings.json()==original);
        const Value unit2("unit-two");
        std::vector<WorkEvidenceSummaryRef> two_legacy{{&unit,nullptr,nullptr},{&unit2,nullptr,nullptr}};
        const auto two_reduced=reduce_work_evidence(two_legacy,population,control,{512*1024,64*1024});
        assert(two_reduced.at("work_evidence_summary").at("shared_prepaid_derived_bytes").integer()==512*1024);
        assert(two_reduced.at("analysis_depth_summary").at("counts").null());
        assert(std::get<Object>(reduce_work_evidence(refs,population,control,{0,strings}).data).empty());
        auto invalid_range=plan;invalid_range.scopes[0].end_ns=100;
        rejects([&]{collect_work_evidence(invalid_range,evidence,investigation,ids,control);});
        const auto timed=[](auto&& call){
            const auto started=std::chrono::steady_clock::now();
            for(int i=0;i<1000;++i)call();
            return std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now()-started).count();
        };
        auto zero_ids=ids;zero_ids.prior_reservation={};
        const auto baseline_us=timed([&]{baseline_project_work_evidence(
            baseline_collect_work_evidence(plan,evidence,investigation,zero_ids,control),control);});
        const auto zero_us=timed([&]{project_work_evidence(
            collect_work_evidence(plan,evidence,investigation,zero_ids,control),control);});
        const auto prepaid_us=timed([&]{project_work_evidence(
            collect_work_evidence(plan,evidence,investigation,ids,control),control);});
        std::cout<<"shared_budget_cases=17 projection_iterations_each=1000 baseline_us="<<baseline_us
            <<" zero_us="<<zero_us<<" prepaid_us="<<prepaid_us<<"\n";
        return 0;
    }catch(const std::exception& error){std::cerr<<error.what()<<"\n";return 1;}
}
