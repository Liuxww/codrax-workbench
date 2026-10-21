#include "analysis_unit_contract.h"
#include "unit_investigation.h"
#include <cassert>
#include <iostream>

using namespace perfsage;
using namespace perfsage::unit;
using facts::Array;using facts::Object;

struct RecordingQuery:ScopeQueryPort {
    std::unique_ptr<ScopeQueryPort> delegate;
    std::vector<ScopeRequest> requests;
    std::string corrupt;
    std::shared_ptr<const ScopeEvidence> query(const ScopeRequest& request) override {
        requests.push_back(request);auto result=delegate->query(request);
        const auto id=request.identity.at("observation_id").text();
        if(result&&((corrupt=="family"&&id=="original:pre_frame")||
                (corrupt=="context"&&id=="original:pre_frame_context"))) {
            // Negative provider-contract injection: reject a wrong typed
            // field, never replace it with fabricated measurements.
            auto invalid=std::make_shared<ScopeEvidence>(*result);
            invalid->metadata[corrupt=="family"?"fact_family_status":"coverage"]=Array{};
            return invalid;
        }
        return result;
    }
};

int main() {
    auto store=std::make_shared<facts::Store>();
    store->first=100000000;store->last=250000000;
    store->names[10]="com.demo.app";store->processes[10]=100;
    store->states[10]={{100000000,250000000,1,1,0,1}};
    store->functions[10]={
        facts::Function{100000000,110000000,1,2,10,0,100,-1,"Choreographer#doFrame 1",{},false,true},
        facts::Function{110000000,150000000,3,4,10,0,100,-1,"CompileBeforeFrame",{},false,true},
        facts::Function{150000000,250000000,5,6,10,0,100,-1,"Choreographer#doFrame 2",{},false,true}};
    SourceEntry source;source.owner=store;source.store=store.get();
    source.descriptor=Object{{"source_id","pre-frame-source"},{"side","target"},
        {"platform","aosp"},{"trace_id","pre-frame-trace"},{"sha256",std::string(64,'a')}};
    SourceSet sources;sources.entries.push_back(source);
    ScopeDescriptor scope;scope.source_index=0;scope.tid=10;scope.start_ns=150000000;scope.end_ns=250000000;
    scope.observation=Object{{"id","original"},{"observation_id","original"},
        {"source_id","pre-frame-source"},{"window",Object{{"row",I(2)}}},
        {"metric",Object{{"metric_kind","jank"}}}};
    ScopePlan plan;plan.scopes.push_back(scope);
    auto directory=std::make_shared<FrameDirectory>();
    directory->rows={{0,10,1,0,100000000,110000000},{0,10,2,2,150000000,250000000}};
    plan.frames=directory;
    Value resolution=Object{{"observation",Object{{"row",I(2)}}}};
    resolution["frame_decision"]=Object{{"kind","long_frame"},{"representative",Object{
        {"thread_id",I(10)},{"start_ns",I(150000000)},{"end_ns",I(250000000)}}}};
    plan.external_frame_resolution=Array{resolution};
    std::uint32_t cancelled=0;ControlView control{&cancelled};Value policy=Object{},budget=Object{};
    RecordingQuery query;query.delegate=make_scope_queries(sources,policy,budget,control);
    InvestigationResults result;result.findings=Array{Object{{"original_primary","unchanged"}}};
    const auto original=result.findings.json();
    append_window_pre_frame_analyses(sources,plan,query,policy,budget,control,result);
    assert(result.findings.json()==original);
    const auto& rows=result.analysis_fields.at("window_pre_frame_analyses").items();assert(rows.size()==1);
    const auto& analysis=rows[0].at("analysis");assert(analysis.at("status").text()=="analyzed");
    assert(analysis.at("start_ns").integer()==110000000&&analysis.at("end_ns").integer()==150000000);
    assert(analysis.at("explanations").items()[0].at("id").text()=="pre_frame_observation");
    assert(!analysis.at("hypotheses").items().empty());
    assert(analysis.at("trace_evidence").at("frame_trace_window").at("end_ns").integer()==250000000);
    assert(query.requests.size()>=2);
    assert(query.requests[0].ranges[0].start_ns==110000000&&query.requests[0].ranges[0].end_ns==150000000);
    for(const auto* mode:{"family","context"}) {
        RecordingQuery invalid;invalid.corrupt=mode;
        invalid.delegate=make_scope_queries(sources,policy,budget,control);
        InvestigationResults failed;failed.findings=Array{Object{{"original_primary","unchanged"}}};
        bool rejected=false;
        try {append_window_pre_frame_analyses(sources,plan,invalid,policy,budget,control,failed);}
        catch(const std::runtime_error& error) {
            const std::string message=error.what();
            rejected=message.find("native scope value type mismatch:")!=std::string::npos&&
                message.find("source_index=0 tid=10 ordinal=0")!=std::string::npos&&
                message.find("original=")!=std::string::npos;
            if(invalid.corrupt=="family")rejected=rejected&&
                message.find("flow=investigate_scopes")!=std::string::npos&&
                message.find("purpose=pre_frame observation_id=original:pre_frame")!=std::string::npos;
            else rejected=rejected&&message.find("flow=window_pre_frame_analysis substage=frame_preview")!=std::string::npos&&
                message.find("window_row=2")!=std::string::npos;
        }
        assert(rejected&&failed.findings.json()==original&&
            failed.analysis_fields.at("window_pre_frame_analyses").null());
    }
    cancelled=1;bool cancelled_rejected=false;
    try {InvestigationResults failed;append_window_pre_frame_analyses(sources,plan,query,policy,budget,control,failed);}
    catch(const std::runtime_error& error) {
        const std::string message=error.what();cancelled_rejected=message.find("cancelled")!=std::string::npos&&
            message.find("value type mismatch")==std::string::npos;
    }
    assert(cancelled_rejected);cancelled=0;
    const auto count=query.requests.size();
    plan.scopes[0].start_ns=110000000;
    InvestigationResults covered;
    append_window_pre_frame_analyses(sources,plan,query,policy,budget,control,covered);
    assert(query.requests.size()==count&&covered.analysis_fields.at("window_pre_frame_analyses").null());
    plan.scopes[0].start_ns=150000000;store->functions[10][0].closed=false;
    InvestigationResults open;
    append_window_pre_frame_analyses(sources,plan,query,policy,budget,control,open);
    assert(query.requests.size()==count);
    assert(open.analysis_fields.at("window_pre_frame_analyses").items()[0].at("analysis").at("status").text()=="unchecked");
    std::cout<<"pre-frame uncovered same-source gap and preserved original root passed\n";
}
