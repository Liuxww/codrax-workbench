// Prepared assertions for linkage with the same candidate production objects.
// This file has NOT been built or executed by A11.
#include "unit_startup_observations.h"
#include <cassert>
#include <stdexcept>
using namespace perfsage::unit;
using perfsage::facts::Object;
using perfsage::facts::Array;

Value original_row(const char* id="startup-one") {
    return Object{{"startup_id",id},{"source_id","s"},{"start_ns",100},{"end_ns",200},
        {"startup_platform","aosp"},{"application_name","example.app"},
        {"observation",Object{{"main_thread_id",100},{"activation_ns",100}}},
        {"first_frame_endpoint",Object{{"status","observed"},{"kind","application_draw_completed_fallback"},
            {"timestamp_ns",180},{"presentation_claim",false}}}};
}
Value calculation(Value row=original_row()) {return Object{{"startups",Array{std::move(row)}},{"status","PARTIAL"}};}
Value unit(const Value& value,const char* identity="unit-one") {
    return Object{{"receipt",Object{{"unit_identity",identity},{"payload",Object{{"startup_calculations",value}}}}},
        {"analysis",Object{{"startup_calculations",value}}}};
}
// Test adapter for existing old Array fixtures. Mimics the authoritative
// first-seen unit selection; actual production uses the existing seen map.
StartupEvidenceOutput merge_for_test(const Array& refs,Value& value,
        const EvidenceMemoryReservation& memory,const ControlView& control,StartupEvidenceProof proof) {
    struct Node {const Value* value;Node* next=nullptr;};
    std::map<std::string,Node> nodes;Node* first=nullptr;Node* last=nullptr;
    for(const auto& ref:refs) {
        const auto id=ref.at("receipt").at("unit_identity").text();
        auto item=nodes.emplace(id,Node{&ref,nullptr});
        if(!item.second)continue;
        auto* node=&item.first->second;if(last)last->next=node;else first=node;last=node;
    }
    const StartupEvidenceUnits view{first,nodes.size(),
        [](const void* node)->const Value* {return static_cast<const Node*>(node)->value;},
        [](const void* node)->const void* {return static_cast<const Node*>(node)->next;}};
    return perfsage::unit::merge_startup_observations(view,value,memory,control,proof);
}
int main() {
    SourceSet unavailable;SourceEntry source;source.descriptor=Object{{"source_id","s"}};
    unavailable.entries.push_back(std::move(source));
    const auto baseline=calculation();
    {
        auto value=baseline;const auto result=append_startup_observations(unavailable,value,{},{});
        assert(result.reservation.derived_bytes>0&&result.reservation.derived_bytes<=64*1024);
        assert(result.reservation.string_bytes>0&&result.reservation.string_bytes<=16*1024);
        assert(value.at("startups").items()[0].at("startup_evidence").at("pre_main").at("status").text()=="unknown");
        assert(legacy_startup_calculations(value).json()==baseline.json());
        auto receipt=baseline;mirror_startup_observations(value,receipt,{});assert(receipt.json()==value.json());
        const Value saved=Object{{"payload",Object{{"startup_calculations",value},{"legacy",1}}},{"unit_identity","unit-one"}};
        const auto legacy=legacy_startup_receipt(saved);
        assert(legacy.at("payload").at("startup_calculations").json()==baseline.json());
        assert(legacy.at("payload").at("legacy").integer()==1);
        auto global=baseline;const Array refs{unit(value),unit(value)};
        const auto merged=merge_for_test(refs,global,{}, {},StartupEvidenceProof::source_disjoint_units_verified);
        assert(merged.summary.at("retained").integer()==1);
        assert(global.at("startups").items()[0].at("startup_evidence").json()==value.at("startups").items()[0].at("startup_evidence").json());
        assert(legacy_startup_calculations(global).json()==baseline.json());
        auto unverified=baseline;
        const auto denied=merge_for_test(refs,unverified,{}, {},StartupEvidenceProof::unverified);
        assert(denied.summary.null()&&unverified.json()==baseline.json());
        auto conflict=baseline;
        const auto refused=merge_for_test(Array{unit(value),unit(value,"different-unit")},conflict,{}, {},StartupEvidenceProof::source_disjoint_units_verified);
        assert(refused.summary.at("conflicting").integer()==1&&refused.summary.at("retained").integer()==0);
        assert(legacy_startup_calculations(conflict).json()==baseline.json());
    }
    {
        auto value=baseline;const auto exhausted=append_startup_observations(unavailable,value,{8*1024*1024,256*1024},{});
        assert(exhausted.summary.null()&&exhausted.reservation.derived_bytes==0&&value.json()==baseline.json());
        auto legacy=baseline;
        const auto result=merge_for_test(Array{unit(baseline)},legacy,{}, {},StartupEvidenceProof::source_disjoint_units_verified);
        assert(result.summary.null()&&legacy.json()==baseline.json());
    }
    {
        auto value=Object{{"startups",Array{original_row("one"),original_row("two"),original_row("three")}}};
        Value document(value);const auto result=append_startup_observations(unavailable,document,{},{});
        assert(result.summary.at("eligible").integer()==3);
        const auto retained=result.summary.at("retained").integer();
        assert(retained>0&&retained<3&&result.summary.at("omitted").integer()==3-retained);
        assert(std::get<bool>(result.summary.at("budget_limited").data));
        assert(legacy_startup_calculations(document).json()==Value(value).json());
    }
    {
        std::uint32_t stop=1;auto value=baseline;bool raised=false;
        try{append_startup_observations(unavailable,value,{},ControlView{&stop,1});}
        catch(const std::runtime_error&){raised=true;}
        assert(raised&&value.json()==baseline.json());
    }
    return 0;
}
