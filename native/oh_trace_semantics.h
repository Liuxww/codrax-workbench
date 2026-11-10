#pragma once
#include "analysis_unit_contract.h"
#include <string_view>

namespace perfsage::unit {
// Source-reviewed ArkUI payloads, not normalized statistical function names.
// All identities below are frame-local marker attributes, not object incarnations.
enum class OhObjectKind { build,recycle,update,measure,layout,render };
enum class OhParseStatus { unrelated,invalid,object };
struct OhObjectIdentity {
    OhObjectKind kind=OhObjectKind::build;
    I node_id=-1,parent_id=-1,page_id=-1,frame_round=-1;
    std::string component,reuse_id;
};
OhParseStatus decode_oh_object(std::string_view,OhObjectIdentity&);
}
