#include "unit_history_differences.h"
#include "unit_work_evidence_budget.h"
#include "unit_json.h"
#include <cassert>
#include <iostream>
#include <cmath>
#include <limits>
#include <stdexcept>

using namespace perfsage::unit;
using V=perfsage::facts::Value;
using O=perfsage::facts::Object;
using A=perfsage::facts::Array;

struct Fixture {V input,detail;};
Fixture fixture() {
    const V baseline=O{{"run_id","b"},{"result_revision","rb"},{"metric_id","m"}};
    const V target=O{{"run_id","t"},{"result_revision","rt"},{"metric_id","m"}};
    const V pairs=A{O{{"comparison_id","pair"},{"baseline",baseline},{"target",target}}};
    V input=parse_json(R"h02({"schema":"history-summary-input/1","snapshot_identity":"snapshot",
        "selected_runs":["b","t"],"selected_revisions":[],"results":[
          {"run_id":"b","status":"saved","result_revision":"rb","summary":{
            "metrics":[{"metric_id":"m","metric_kind":"jank","side":"target","count":0}],
            "comparison_contract":{"exposure":{"target":{"execution_count":1}}}}},
          {"run_id":"t","status":"saved","result_revision":"rt","summary":{
            "metrics":[{"metric_id":"m","metric_kind":"jank","side":"target","count":10}],
            "comparison_contract":{"exposure":{"target":{"execution_count":1}}}}}]})h02");
    input["comparison_pairs"]=pairs;
    input["comparison_pairs_identity"]=stable_integer_identity("history-comparison-pairs",pairs);
    V detail=parse_json(R"h02({"schema":"history-comparison-detail/1","snapshot_identity":"snapshot",
        "cohorts":[{"cohort_id":"cohort","status":"comparable","dimensions":{
          "metric":["jank","external","1","source_count"],"hardware":"device",
          "refresh_policy":"fixed","sampling":"complete","coverage":"complete",
          "refresh_hz":60,"side":"target","scope":{"product":"product","platform":"OH","scenario":"open"}},
          "members":[{"run_id":"b","result_revision":"rb","metric_id":"m","value":0},
                     {"run_id":"t","result_revision":"rt","metric_id":"m","value":10}]}]})h02");
    return {std::move(input),std::move(detail)};
}
void saved_values(Fixture& fixture,V baseline,V target,bool startup=false) {
    std::array<V,2> values{{std::move(baseline),std::move(target)}};
    for(std::size_t i=0;i<values.size();++i) {
        auto& metric=fixture.input["results"].items()[i]["summary"]["metrics"].items()[0];
        metric["count"]=values[i];
        if(startup) {
            metric["metric_kind"]="startup";
            metric["measurement"]=O{{"value",values[i]},{"unit","ms"}};
        }
        // Reproduce H01's existing display projection, deliberately rounded
        // for adjacent large integers. The new H02 must not read it as facts.
        V projected;
        if(const auto* value=std::get_if<I>(&values[i].data);value&&*value>=0)
            projected=static_cast<double>(*value);
        if(const auto* value=std::get_if<double>(&values[i].data);value&&std::isfinite(*value)&&*value>=0)
            projected=*value;
        fixture.detail["cohorts"].items()[0]["members"].items()[i]["value"]=std::move(projected);
    }
    if(startup)fixture.detail["cohorts"].items()[0]["dimensions"]["metric"]=
        A{V("startup"),V("startup_duration"),V("1"),V("ms")};
}
template<class F> void rejected(F&& function) {
    bool caught=false;try {function();}catch(const std::exception&){caught=true;}
    assert(caught);
}
int main() {
    static_assert(sizeof(std::size_t)>=8,"H02 acceptance requires the current 64-bit target");
    int groups=0;
    {
        auto f=fixture();auto header=history_difference_header_reservation(f.input);
        EvidenceMemoryReservation extra;
        const auto out=frozen_history_differences(f.input,f.detail,header,extra,{});
        const auto& row=out.at("measurements").items()[0];
        assert(row.at("status").text()=="zero_baseline");
        assert(std::get<double>(row.at("absolute_difference").data)==10);
        assert(row.at("relative_difference").null());
        assert(extra.derived_bytes>0&&header.derived_bytes+extra.derived_bytes<=8*1024*1024);
        assert(extra.string_bytes>0&&header.string_bytes+extra.string_bytes<=256*1024);
        ++groups;
    }
    {
        auto f=fixture();EvidenceMemoryReservation extra;
        const EvidenceMemoryReservation full{8*1024*1024,256*1024};
        const auto out=frozen_history_differences(f.input,f.detail,full,extra,{});
        assert(out.at("status").text()=="capacity_limited");
        assert(out.at("omitted_comparisons").integer()==1);
        assert(out.at("requested_comparisons").integer()==1);
        assert(out.at("reason").text()=="shared_optional_evidence_capacity");
        assert(out.at("measurements").items().empty());
        assert(extra.derived_bytes==0&&extra.string_bytes==0);
        ++groups;
    }
    {
        auto f=fixture();std::get<O>(f.input.data).erase("comparison_pairs");
        EvidenceMemoryReservation extra;
        assert(frozen_history_differences(f.input,f.detail,{8*1024*1024,256*1024},extra,{}).null());
        assert(extra.derived_bytes==0&&extra.string_bytes==0);++groups;
    }
    {
        auto f=fixture();EvidenceMemoryReservation extra;
        rejected([&]{frozen_history_differences(f.input,f.detail,{},extra,{});});++groups;
    }
    {
        auto f=fixture();EvidenceMemoryReservation extra;
        std::uint32_t cancelled=1;
        rejected([&]{frozen_history_differences(f.input,f.detail,{8*1024*1024,256*1024},extra,{&cancelled,1});});
        assert(extra.derived_bytes==0&&extra.string_bytes==0);++groups;
    }
    {
        auto f=fixture();EvidenceMemoryReservation extra;
        f.input["comparison_pairs"].items()[0]["target"]["run_id"]="unselected";
        f.input["comparison_pairs_identity"]=stable_integer_identity("history-comparison-pairs",f.input.at("comparison_pairs"));
        rejected([&]{frozen_history_differences(f.input,f.detail,{8*1024*1024,256*1024},extra,{});});++groups;
    }
    {
        auto f=fixture();EvidenceMemoryReservation extra;
        f.detail["cohorts"].items()[0]["members"].items()[0]["value"]=V();
        f.input["results"].items()[0]["summary"]["metrics"].items()[0]["count"]=V();
        const auto out=frozen_history_differences(f.input,f.detail,history_difference_header_reservation(f.input),extra,{});
        const auto& row=out.at("measurements").items()[0];
        assert(row.at("absolute_difference").null()&&row.at("relative_difference").null());
        assert(row.at("status").text()=="measurement_unavailable");++groups;
    }
    {
        auto f=fixture();EvidenceMemoryReservation extra;
        f.detail["cohorts"].items()[0]["status"]="partial";
        const auto out=frozen_history_differences(f.input,f.detail,history_difference_header_reservation(f.input),extra,{});
        const auto& row=out.at("measurements").items()[0];
        assert(row.at("absolute_difference").null()&&row.at("relative_difference").null());
        assert(row.at("status").text()=="incomplete_comparison_coordinates");++groups;
    }
    {
        std::vector<WorkEvidenceSummaryRef> references;references.reserve(4);
        EvidenceMemoryReservation own;
        const auto out=reduce_work_evidence(references,V::object(),{},
            {8*1024*1024,256*1024},&own);
        assert(std::get<O>(out.data).empty());
        assert(references.capacity()>=4); // Caller storage remains live here.
        assert(own.derived_bytes==16384+references.capacity()*sizeof(WorkEvidenceSummaryRef));
        assert(own.string_bytes==4096); // {} never grants the caller another budget.
        ++groups;
    }
    {
        struct Case {I baseline,target,delta;const char* change;};
        constexpr I exact=I{1}<<53,maximum=(std::numeric_limits<I>::max)();
        const std::array<Case,5> cases{{{exact,exact+1,1,"increased"},
            {exact+1,exact,-1,"decreased"},{maximum-1,maximum,1,"increased"},
            {maximum,0,-maximum,"decreased"},{0,maximum,maximum,"increased"}}};
        for(const auto& sample:cases) {
            auto f=fixture();saved_values(f,sample.baseline,sample.target);
            EvidenceMemoryReservation extra;
            const auto out=frozen_history_differences(f.input,f.detail,history_difference_header_reservation(f.input),extra,{});
            const auto& row=out.at("measurements").items()[0];
            assert(std::get<I>(row.at("baseline_value").data)==sample.baseline);
            assert(std::get<I>(row.at("target_value").data)==sample.target);
            if(sample.delta>=-exact&&sample.delta<=exact)
                assert(std::get<double>(row.at("absolute_difference").data)==static_cast<double>(sample.delta));
            else assert(std::get<I>(row.at("absolute_difference").data)==sample.delta);
            assert(row.at("measurement_change").text()==sample.change);
            assert(row.at("numeric_basis").text()=="int64_delta_exact_relative_binary64");
            if(sample.baseline==0)assert(row.at("relative_difference").null());
            else assert(std::get<double>(row.at("relative_difference").data)!=0);
            ++groups;
        }
    }
    {
        constexpr I unsafe=(I{1}<<53)+1;
        for(bool reverse:{false,true}) {
            auto f=fixture();
            saved_values(f,reverse?V(9007199254740992.0):V(unsafe),reverse?V(unsafe):V(9007199254740992.0),true);
            EvidenceMemoryReservation extra;
            const auto out=frozen_history_differences(f.input,f.detail,history_difference_header_reservation(f.input),extra,{});
            const auto& row=out.at("measurements").items()[0];
            assert(row.at("status").text()=="numeric_precision_unavailable");
            assert(row.at("absolute_difference").null()&&row.at("relative_difference").null());
            assert(row.at("measurement_change").text()=="unknown");++groups;
        }
    }
    {
        auto f=fixture();saved_values(f,I{1}<<53,9007199254740994.0,true);
        EvidenceMemoryReservation extra;
        const auto out=frozen_history_differences(f.input,f.detail,history_difference_header_reservation(f.input),extra,{});
        const auto& row=out.at("measurements").items()[0];
        assert(row.at("status").text()=="measured");
        assert(std::get<double>(row.at("absolute_difference").data)==2);
        assert(std::get<double>(row.at("relative_difference").data)>0);++groups;
    }
    {
        auto f=fixture();saved_values(f,4.5,6.0,true);
        EvidenceMemoryReservation extra;
        const auto out=frozen_history_differences(f.input,f.detail,history_difference_header_reservation(f.input),extra,{});
        const auto& row=out.at("measurements").items()[0];
        assert(std::get<double>(row.at("absolute_difference").data)==1.5);
        assert(row.at("numeric_basis").text()=="saved_binary64");++groups;
    }
    {
        for(const auto& invalid:A{V(I{-1}),V((std::numeric_limits<double>::quiet_NaN)()),
                V((std::numeric_limits<double>::infinity)())}) {
            auto f=fixture();saved_values(f,invalid,10,true);EvidenceMemoryReservation extra;
            const auto out=frozen_history_differences(f.input,f.detail,history_difference_header_reservation(f.input),extra,{});
            const auto& row=out.at("measurements").items()[0];
            assert(row.at("status").text()=="measurement_unavailable");
            assert(row.at("absolute_difference").null()&&row.at("relative_difference").null());
            assert(row.at("measurement_change").text()=="unknown");++groups;
        }
    }
    {
        auto f=fixture();saved_values(f,1e-300,1e300,true);EvidenceMemoryReservation extra;
        const auto out=frozen_history_differences(f.input,f.detail,history_difference_header_reservation(f.input),extra,{});
        const auto& row=out.at("measurements").items()[0];
        assert(row.at("status").text()=="relative_overflow");
        assert(std::isfinite(std::get<double>(row.at("absolute_difference").data)));
        assert(row.at("relative_difference").null());
        assert(row.at("measurement_change").text()=="increased");++groups;
    }
    {
        std::vector<WorkEvidenceSummaryRef> references;references.reserve(4);
        EvidenceMemoryReservation own;
        const auto before=reduce_work_evidence(references,V::object(),{},{});
        const auto after=reduce_work_evidence(references,V::object(),{}, {},&own);
        assert(before.json()==after.json());
        assert(own.derived_bytes>=16384+references.capacity()*sizeof(WorkEvidenceSummaryRef));
        ++groups;
    }
    std::cout<<"{\"schema\":\"a04-h02-typed-boundaries/1\",\"groups\":"<<groups
        <<",\"all_passed\":true,\"assertions_active\":true}"<<std::endl;
}
