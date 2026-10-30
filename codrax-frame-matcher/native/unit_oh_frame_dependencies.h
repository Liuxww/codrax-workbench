#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Supplement bounded OH diagnoses from original source-call identities. This
// does not query roots, change frame membership, or quantify causal impact.
void append_oh_frame_dependencies(const SourceSet&,Value& findings,const ControlView&);
// Narrow fact-store entry also used by native behavioral tests.
void append_oh_frame_dependencies(const facts::Store&,const std::string& source_id,
    Value& findings,const ControlView&);
}
