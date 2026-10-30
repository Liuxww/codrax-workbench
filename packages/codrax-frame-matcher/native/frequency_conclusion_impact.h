#pragma once
#include "fact_store.h"

namespace perfsage::analysis {
// A measured source of the shared frequency total has already passed its own
// duration/observation admission. Publication must not apply a second whole-
// frame root threshold to it. Other explanations keep their existing policy.
inline bool frequency_source_explanation(const facts::Value& cause) {
    const auto field=[](const facts::Value& value,const char* key)->const facts::Value& {
        static const facts::Value missing;
        return std::holds_alternative<facts::Object>(value.data)?value.at(key):missing;
    };
    auto id=field(cause,"root_cause_id").text();
    if(id.rfind("blocker_",0)==0)id=id.substr(8);
    return (id=="resource_frequency_cap"||id=="frequency_ramp_delay")&&
        field(field(cause,"investigation_detail"),"frequency_supply_schema").text()=="cpu-frequency-supply/1";
}
}
