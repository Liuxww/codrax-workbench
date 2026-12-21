#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
struct OhExecutionPhase {
    const char* id;
    const char* title;
    bool has_wait;
};
bool selected_rs_transaction(std::string_view command,std::string_view item,const Value& association,const facts::Store& store);
OhExecutionPhase oh_execution_phase(std::string_view raw,bool rs);
// Existing CPU and blocking supplementary roots only; no OH context products.
Value oh_frame_execution_explanations(const Value& finding,const ControlView&);
}
