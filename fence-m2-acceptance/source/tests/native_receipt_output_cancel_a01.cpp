// PREPARED_NOT_RUN: actual candidate TU and actual legacy projection.
// Link fresh candidate objects EXCEPT unit_population.o (included here).
// This hook intercepts only the new output projection call, not analysis rules.
#include "analysis_unit_contract.h"
#include "unit_startup_observations.h"
#include <cassert>
#include <iostream>
#include <stdexcept>
namespace {
std::uint32_t flag=0;
std::size_t copies=0;
bool cancel_on_output=false;
}
namespace perfsage::unit {
Value a01_v05_output_receipt_probe(const Value& value) {
    auto result=legacy_startup_receipt(value);
    ++copies;
    if(cancel_on_output)flag=1;
    return result;
}
}
#define legacy_startup_receipt a01_v05_output_receipt_probe
#include "unit_population.cpp"
#undef legacy_startup_receipt
int main() {
    using namespace perfsage::unit;
    using perfsage::facts::Array;
    using perfsage::facts::Object;
    Array receipts;
    for(std::size_t i=0;i<96;++i)receipts.emplace_back(Object{
        {"schema","native-analysis-unit-receipt/1"},{"unit_identity","unit-"+std::to_string(i)},
        {"analysis_fingerprint","a01-v05"},{"kind","startup"},{"source_identities",Array{}},
        {"payload",Object{{"schema","native-analysis-unit-population-receipt/1"},
            {"analysis_status","partial"},{"complete",false}}}});
    const Value frozen=Object{{"kind","startup"},{"analysis_fingerprint","a01-v05"}};
    const ControlView control{&flag};
    cancel_on_output=true;
    bool rejected=false;
    try {(void)reduce_receipts(Value(receipts),frozen,control);}
    catch(const std::runtime_error& error) {
        rejected=std::string(error.what())=="analysis cancelled";
    }
    assert(rejected&&copies==32); // output poll at index32, not whole population.
    flag=0;copies=0;cancel_on_output=false;
    const auto result=reduce_receipts(Value(receipts),frozen,control);
    assert(copies==receipts.size());
    assert(std::get<Array>(result.at("receipt_index").data).size()==receipts.size());
    std::cout<<"actual output copies="<<copies<<" bounded cancellation copies=32\n";
}
