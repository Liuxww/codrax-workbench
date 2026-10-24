#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
struct OhFrameDiagnosis {
    Value detail;
    Value explanations=Value::array();
};
// Uses only the caller's bounded, measured facts. No queries, dependency
// invention, primary replacement, or UI/RS population decisions.
OhFrameDiagnosis diagnose_oh_frame(const Value& finding,const ControlView&);
}
