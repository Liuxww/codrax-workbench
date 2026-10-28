#include "value_array.h"
#include <cassert>
#include <limits>
#include <cstdio>
using namespace perfsage::facts;
int main() {
    Array rows;rows.reserve(1);
    rows.emplace_back(Object{{"id",1},{"payload",Array{Object{{"name","retained evidence"},{"duration_ns",123}}}}});
    const auto unchanged=[&] {
        assert(rows.front().at("id").integer()==1);
        const auto& payload=rows.front().at("payload").items();
        assert(payload.size()==1&&payload.front().at("name").text()=="retained evidence");
        assert(payload.front().at("duration_ns").integer()==123);
    };
    const auto* node=&rows.front().at("payload");
    reserve_value_append(rows,3);
    assert(&rows.front().at("payload")==node); // A deep copy changes this allocation.
    unchanged();
    for(int id=2;id<=4;++id)rows.emplace_back(Object{{"id",id}});
    assert(rows.size()==4);unchanged();
    for(int id=1;id<=4;++id)assert(rows[std::size_t(id-1)].at("id").integer()==id);
    const auto* storage=rows.data();reserve_value_append(rows,0);assert(rows.data()==storage);
    bool rejected=false;
    try {reserve_value_append(rows,(std::numeric_limits<std::size_t>::max)());}
    catch(const std::length_error&){rejected=true;}
    assert(rejected&&rows.size()==4);unchanged();
    Object ordered{{"z",2},{"a",1}};
    const auto* stable=&ordered.at("a");
    for(int index=0;index<1000;++index)ordered.emplace("key"+std::to_string(index),index);
    assert(&ordered.at("a")==stable);
    auto independent=ordered;independent.at("a")=9;
    assert(ordered.at("a").integer()==1&&independent.at("a").integer()==9);
    Object transferred=std::move(ordered);
    assert(&transferred.at("a")==stable&&transferred.at("a").integer()==1);
    assert(Value(Object{{"z",2},{"a",1}}).json()=="{\"a\":1,\"z\":2}");
    std::puts("Value array growth preserves nested allocation ownership, order and overflow rejection");
}
