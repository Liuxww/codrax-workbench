#pragma once
#include "analysis_unit_contract.h"
#include <map>

namespace perfsage::unit {
// Owns only bounded source bytes, never Trace facts, business rules or a query
// service. Empty verification result means the exact reviewed block matched.
class SourceSnapshotVerifier {
public:
    std::string verify_block(const Value& site,const std::string& expected,
                             bool shell,bool transformation,const ControlView&);
private:
    std::map<std::string,Value> snapshots_;
    std::size_t snapshot_bytes_=0;
};
}
