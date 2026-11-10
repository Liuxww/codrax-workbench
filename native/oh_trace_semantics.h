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
bool has_oh_objects(const ColumnView<std::string>&);

struct OhBoundObject {
    OhObjectIdentity identity;
    I source_call=-1,start_ns=0,end_ns=0;
};
struct OhCallAttribution {
    I source_call=-1,query_index=-1,start_ns=0,end_ns=0,exclusive_running_ns=0;
    std::size_t object=0;
};
struct OhObjectBindings {
    static constexpr std::size_t max_calls=8192,max_ancestors=8192,max_objects=1024;
    enum class Status { complete,budget_limited,invalid_ancestry };
    Status status=Status::complete;
    std::size_t source_index=0,visited_ancestors=0;
    I tid=0,start_ns=0,end_ns=0,bound_running_ns=0;
    const I* measured_calls=nullptr;
    const I* source_keys=nullptr;
    std::size_t call_scalars=0;
    std::vector<OhBoundObject> objects;
    std::vector<OhCallAttribution> calls;
    bool matches(const ScopeEvidence& e)const {
        return source_index==e.scope.source_index&&tid==e.scope.tid&&
            start_ns==e.scope.start_ns&&end_ns==e.scope.end_ns&&
            measured_calls==e.calls.data&&source_keys==e.source_calls.data&&call_scalars==e.calls.size;
    }
};
// Same-thread ancestry only; exact query fragments and already measured work.
// Owns small labels, never pins a Store or serializes full object/call tables.
std::shared_ptr<const OhObjectBindings> bind_oh_objects(const facts::Store&,
    const ScopeEvidence&,const std::vector<I>& call_work,const ControlView&);
}
