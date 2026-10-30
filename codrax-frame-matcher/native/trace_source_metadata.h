#pragma once
#include "fact_store.h"
#include <string_view>

namespace perfsage::facts {
// Capture metadata ingestion only; no root-cause decisions here. These helpers
// never read the analysis host's sysfs or infer policies from topology clusters.
void source_metadata_line(Store&,std::string_view,std::int64_t line);
void finish_source_metadata(Store&);
void note_trace_loss(Store&,const std::string&,std::int64_t count,std::int64_t line=0);
bool trace_integrity_complete(const Store&);
void gate_trace_conclusion(Value&,const Value& integrity);
void gate_trace_finding(Value&,const Value& integrity);
}
