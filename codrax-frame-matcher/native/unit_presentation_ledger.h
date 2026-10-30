#pragma once
#include "analysis_unit_contract.h"
#include "unit_buffer_dependencies.h"
#include "unit_content_paths.h"
#include "unit_presentation.h"

namespace perfsage::unit {
// One operator-configured present-signal observation. signal_ns is Trace event
// time; no display clock mapping is claimed unless the collection declares one.
struct PresentSignalFact {
    std::string display,event_name,layer,sequence;
    I time_ns=-1,line=-1,slot=-1;
    bool virtual_display=false,active_known=false;
    Value refresh_hz=Value();
    Value evidence_ref=Value();
};
using PresentSignalFacts=std::vector<PresentSignalFact>;
// One bounded scan per source on the first diagnose ledger window; sorted by
// time so every later window uses a lower_bound instead of rescanning the family.
std::shared_ptr<const PresentSignalFacts> load_present_signals(const facts::Store&,
    const ControlView&);
// M2 read-only facts ledger. Facts only: every row is observed, estimated or
// unresolved. No verdict, no presented_associated, no healthy/not_delivered.
// The ledger borrows the existing content buffer and FrameTimeline indexes and
// the immutable Store; it never parses markers or defines a generation from a
// flush.
Value build_presentation_ledger(const Value& fence_match,const ContentPathIndex& index,
    const BufferDependencyIndex& buffer_dependencies,const FramePresentationIndex& presentation_index,
    const facts::Store& store,const PresentSignalFacts& signals,const Value& window_row,
    I source_index,const Value& descriptor,I start_ns,I end_ns,const Value& policy,
    const ControlView& control);
}
