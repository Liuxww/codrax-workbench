#include "unit_thread_work_observation.h"
#include <cassert>

int main() {
    using namespace perfsage::unit;
    using namespace perfsage::facts;
    const auto root=blocking_running_fallback("worker",9000000,1000000,false,false,true);
    assert(root.at("status").text()=="supported");
    assert(root.at("impact_duration_ns").integer()==9000000);
    assert(blocking_running_fallback("worker",9000000,1000000,true,false,true).null());
    assert(blocking_running_fallback("worker",9000000,1000000,false,true,true).null());
    assert(blocking_running_fallback("worker",9000000,1000000,false,false,false).null());
    assert(blocking_running_fallback("worker",999999,1000000,false,false,true).null());
    Value hypothesis=Object{{"status","insufficient"},{"impact_threshold_ns",1000000}};
    Value detail=Object{{"root_cause",root},{"contribution_ns",4000000}};
    bind_blocking_running_fallback(hypothesis,detail);
    assert(hypothesis.at("status").text()=="supported");
    assert(hypothesis.at("impact_duration_ns").integer()==4000000);
    for(const auto contribution:{0,999999}) {
        Value pending=Object{{"status","insufficient"},{"impact_threshold_ns",1000000}};
        Value bounded=Object{{"root_cause",root},{"contribution_ns",contribution}};
        bind_blocking_running_fallback(pending,bounded);
        assert(pending.at("status").text()=="insufficient");
    }
    Value absent=Object{{"root_cause",Value()}};
    bind_blocking_running_fallback(hypothesis,absent);
}
