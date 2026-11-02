#include "function_load_identity.h"
#include <array>
#include <cassert>
#include <cstdio>

using perfsage::analysis::FunctionLoadGroups;
using perfsage::analysis::function_load_key;

int main() {
    assert(function_load_key("item[1][parent:-1]") == "item[<number>][parent:<number>]");
    assert(function_load_key("item[200][parent:2]") == function_load_key("item[1][parent:-1]"));
    assert(function_load_key("work -12.5e+3 id=0xFF") == "work <number> id=<number>");
    assert(function_load_key("work +7.2E-4 id=-0Xaf") == "work <number> id=<number>");
    assert(function_load_key("HTTP2") == function_load_key("HTTP3"));
    assert(function_load_key("workX1") != function_load_key("workY1"));
    assert(function_load_key("tail+") == "tail+");
    assert(function_load_key("Lcom/abc") == "lcom");
    assert(function_load_key("lCoM/bcd42") == "lcom");
    assert(function_load_key("LX/abc") == "lx");
    assert(function_load_key("lX/bcd") == "lx");
    assert(function_load_key("Lcom/") == "lcom");
    assert(function_load_key("lx/") == "lx");
    assert(function_load_key("lcomX/abc") == "lcomX/abc");
    assert(function_load_key("prefix Lcom/abc") == "prefix Lcom/abc");
    assert(function_load_key("lcom/abc") != function_load_key("lx/abc"));

    const std::vector<std::string> names{"work[1]", "work[2]", "other3"};
    const std::array<int64_t, 27> calls{
        10,30,20,1,0,20,0,1,1,
        15,20, 5,2,1, 5,1,1,1,
        40,50,10,3,0,10,2,1,1};
    const std::array<double, 6> deltas{10,1,-3,2,5,-1};
    const std::array<int64_t, 18> loads{
        1,10,11,12,13,14, 1,20,21,22,23,24, 1,30,31,32,33,34};
    PerfsageFunctionScope scope{};
    scope.abi_version=3;scope.calls=calls.data();scope.call_count=3;
    scope.name_count=names.size();scope.deltas=deltas.data();scope.measured_loads=loads.data();
    const auto original=scope;
    FunctionLoadGroups grouped;grouped.apply(scope,names);
    assert(scope.calls[6]==0 && scope.calls[15]==0 && scope.calls[24]==2);
    for(std::size_t i=0;i<calls.size();++i)
        if(i%9!=6)assert(scope.calls[i]==calls[i]); // IDs, ancestry and intervals stay raw.
    assert(calls[15]==1 && names[1]=="work[2]");
    assert(scope.deltas[0]==7 && scope.deltas[1]==3);
    assert(scope.deltas[2]==0 && scope.deltas[3]==0);
    assert(scope.deltas[4]==5 && scope.deltas[5]==-1);
    const std::array<int64_t,6> expected{2,30,32,34,36,38};
    for(std::size_t i=0;i<6;++i) {
        assert(scope.measured_loads[i]==expected[i]);
        assert(scope.measured_loads[6+i]==0);
        assert(scope.measured_loads[12+i]==loads[12+i]);
    }
    auto independent=original;
    FunctionLoadGroups unchanged;unchanged.apply(independent,{"first1","second2","third3"});
    assert(independent.calls==original.calls && independent.deltas==original.deltas);
    assert(independent.measured_loads==original.measured_loads);

    for(const auto& prefix_names:std::vector<std::vector<std::string>>{
            {"Lcom/abc", "lCOM/bcd", "other3"}, {"LX/abc", "lx/bcd", "other3"}}) {
        auto prefix_scope=original;
        FunctionLoadGroups prefixes;prefixes.apply(prefix_scope,prefix_names);
        for(std::size_t i=0;i<6;++i)assert(prefix_scope.measured_loads[i]==expected[i]);
        for(std::size_t i=0;i<calls.size();++i)
            assert(prefix_scope.calls[i]==(i==15?0:calls[i]));
    }

    auto excessive=loads;excessive[0]=9007199254740991LL;excessive[6]=1;
    auto invalid=original;invalid.measured_loads=excessive.data();
    bool rejected=false;
    try {FunctionLoadGroups checked;checked.apply(invalid,names);}
    catch(const std::overflow_error&) {rejected=true;}
    assert(rejected);
    std::puts("Numeric function identity: syntax, grouping, raw ancestry, independent names and overflow passed");
}
