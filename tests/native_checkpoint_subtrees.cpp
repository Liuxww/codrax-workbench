#include "unit_json.h"
#include "analysis_unit_contract.h"
#include <cassert>
#include <iostream>
using namespace perfsage;using namespace perfsage::unit;
using facts::Value;using facts::Array;using facts::Object;
int main() {
    std::uint32_t cancelled=0;ControlView control{&cancelled};
    Value evidence=Object{{"text",std::string(4096,'x')},{"signed_zero",-0.0},
        {"file_identity",facts::IdentityInteger{"18446744073709551615"}}};
    Value finding=Object{{"scope_identity",Object{{"source_id","same-source"}}},
        {"functions",Array{evidence}},{"sleep_investigation",evidence},{"wait_chain",evidence},
        {"result",Object{{"functions",Array{evidence}},{"sleep_investigation",evidence},{"wait_chain",evidence}}}};
    Value original=Object{};original["analysis"]=Object{{"findings",Array{finding}}};
    auto compact=original;const auto aliases=compact_checkpoint_subtrees(compact,control);
    assert(aliases.items().size()==4);assert(compact.json().size()<original.json().size()/2);
    auto selected=compact.at("analysis");
    restore_checkpoint_subtrees(selected,aliases,control,{"analysis"},true);
    assert(selected.json()==original.at("analysis").json());
    auto full=compact;restore_checkpoint_subtrees(full,aliases,control);assert(full.json()==original.json());
    auto invalid=aliases;invalid.items().push_back(aliases.items().front());bool rejected=false;
    try {auto value=compact;restore_checkpoint_subtrees(value,invalid,control);}
    catch(const std::invalid_argument&){rejected=true;}assert(rejected);
    invalid=aliases;invalid.items()[0].items()[1].items()[1]="different-source";rejected=false;
    try {auto value=compact;restore_checkpoint_subtrees(value,invalid,control);}
    catch(const std::invalid_argument&){rejected=true;}assert(rejected);
    cancelled=1;rejected=false;
    try {auto value=original;compact_checkpoint_subtrees(value,control);}
    catch(const std::exception&){rejected=true;}assert(rejected);
    std::cout<<"subtree storage aliases, selective reads, exact restoration, rejection and cancellation passed\n";
}
