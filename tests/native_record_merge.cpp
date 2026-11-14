#include "unit_record_merge.h"
#include "unit_finding_rows.h"
#include <array>
#include <atomic>
#include <chrono>
#include <thread>
#include <cassert>
#include <iostream>
#include <set>

using perfsage::facts::Array;
using perfsage::facts::Object;
using perfsage::facts::Value;
using perfsage::unit::detail::RecordArrayMergeIndex;

namespace {
void original_append(Array& existing,const Array& incoming) {
    std::set<std::string> seen;
    for(const auto& row:existing)seen.insert(row.json());
    for(const auto& row:incoming)if(seen.insert(row.json()).second)existing.push_back(row);
}

std::size_t indexed_ordinals(const RecordArrayMergeIndex& index) {
    std::size_t rows=0;
    for(const auto& bucket:index.buckets)rows+=bucket.second.size();
    return rows;
}
}

int main() {
    {
        using namespace perfsage::unit;
        Array input;
        for(int round=0;round<2;++round)for(int source=0;source<20;++source)
            input.emplace_back(Object{{"source_id",std::to_string(source)},
                {"round",round},{"payload",std::string(10000,'x')}});
        Value data=std::move(input);ArrayFindingEditor editor(data);
        const auto* buffer=std::get<std::string>(data.items()[0].at("payload").data).data();
        std::array<std::atomic<int>,20> sequence{};
        std::atomic<int> active{0},peak{0};std::uint32_t cancelled=0;
        ControlView control{&cancelled};control.workers=16;
        editor.transform_sources(control,[&](Value& row) {
            const auto source=std::stoul(row.at("source_id").text());
            assert(sequence[source].fetch_add(1)==row.at("round").integer());
            const auto current=++active;auto saved=peak.load();
            while(saved<current&&!peak.compare_exchange_weak(saved,current)){}
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
            row["edited"]=true;--active;
        });
        assert(active==0&&peak>=2&&peak<=8);
        assert(std::get<std::string>(data.items()[0].at("payload").data).data()==buffer);
        for(std::size_t i=0;i<data.items().size();++i) {
            assert(data.items()[i].at("source_id").text()==std::to_string(i%20));
            assert(std::get<bool>(data.items()[i].at("edited").data));
        }
        bool failed=false;
        try {
            editor.transform_sources(control,[&](Value& row) {
                ++active;
                if(row.at("source_id").text()=="0"){--active;throw std::runtime_error("source failed");}
                std::this_thread::sleep_for(std::chrono::milliseconds(1));--active;
            });
        } catch(const std::runtime_error&){failed=true;}
        assert(failed&&active==0); // No borrower survives failure/unwind.
        cancelled=1;failed=false;
        try{editor.transform_sources(control,[](Value&){});}catch(const std::runtime_error&){failed=true;}
        assert(failed);cancelled=0;editor.transform_sources(control,[](Value&){});
    }
    const Value a=Object{{"id","same"},{"evidence","A"}};
    const Value b=Object{{"id","same"},{"evidence","B"}};
    Array expected{a,a},actual=expected;
    RecordArrayMergeIndex index;
    for(const auto& incoming:std::vector<Array>{{a,b,b},{b,a},{},{Value(),Value(true),Value(7),Value("汉字")}}) {
        original_append(expected,incoming);
        index.append(actual,incoming);
        assert(Value(actual).json()==Value(expected).json());
        assert(index.indexed_rows==actual.size());
        assert(indexed_ordinals(index)==actual.size());
    }
    assert(actual[0].json()==a.json()&&actual[1].json()==a.json());
    assert(actual[2].json()==b.json());

    // A consumed shard must transfer the same population, including duplicate
    // IDs with different complete evidence, without copying accepted buffers.
    Array moved{a,a},move_expected=moved;
    RecordArrayMergeIndex moving_index;
    Array owned{a,b,Object{{"id","large"},{"evidence",std::string(200000,'x')}}};
    const auto* owned_buffer=std::get<std::string>(owned.back().at("evidence").data).data();
    original_append(move_expected,owned);
    moving_index.append(moved,std::move(owned));
    assert(owned.empty()&&Value(moved).json()==Value(move_expected).json());
    assert(std::get<std::string>(moved.back().at("evidence").data).data()==owned_buffer);
    moving_index.append(moved,std::move(moved));
    assert(Value(moved).json()==Value(move_expected).json());

    // Structural comparison must preserve canonical spelling equality.
    const std::vector<Value> leaves{Value(),false,true,0,1,-1,0.0,-0.0,1.0,1.5,
        Value(perfsage::facts::IdentityInteger{"1"}),
        Value(perfsage::facts::IdentityInteger{"9223372036854775808"}),
        "1","null","[1]","\\\"\n",Value(Array{}),Value(Object{})};
    std::vector<Value> values=leaves;
    for(const auto& leaf:leaves) {
        values.emplace_back(Array{leaf,leaf});
        values.emplace_back(Object{{"value",leaf},{"汉字",Array{leaf}}});
    }
    for(const auto& left:values)for(const auto& right:values) {
        const bool expected_equal=left.json()==right.json();
        assert(perfsage::unit::detail::canonical_value_equal(left,right)==expected_equal);
        if(expected_equal)assert(perfsage::unit::detail::canonical_value_hash(left)==
            perfsage::unit::detail::canonical_value_hash(right));
    }

    // A bucket may contain distinct canonical rows: force that condition
    // without changing production hashing or relying on a rare real collision.
    Array collision;
    RecordArrayMergeIndex collision_index;
    collision_index.append(collision,Array{a});
    const auto hash_b=perfsage::unit::detail::canonical_value_hash(b);
    auto& bucket=collision_index.buckets[hash_b];
    if(std::find(bucket.begin(),bucket.end(),0)==bucket.end())bucket.push_back(0);
    collision_index.append(collision,Array{b,b,a});
    assert(Value(collision).json()==Value(Array{a,b}).json());
    assert(collision_index.indexed_rows==2);

    // Reallocation must not invalidate identity: indexes retain row ordinals.
    Array growing,oracle;
    RecordArrayMergeIndex growing_index;
    for(int batch=0;batch<201;++batch) {
        Array incoming;
        for(int row=0;row<20;++row)
            incoming.emplace_back(Object{{"id",batch*20+row},{"evidence",std::string(128,'x')}});
        incoming.push_back(a);
        original_append(oracle,incoming);
        growing_index.append(growing,incoming);
        assert(growing_index.indexed_rows==growing.size());
    }
    assert(Value(growing).json()==Value(oracle).json());
    assert(indexed_ordinals(growing_index)==growing.size());

    // Per-field state owns no rows and cannot leak a sibling field's seen set.
    Array sibling;
    RecordArrayMergeIndex sibling_index;
    sibling_index.append(sibling,Array{a});
    assert(sibling.size()==1&&sibling_index.indexed_rows==1);
    std::size_t slots=0;
    for(const auto& bucket:growing_index.buckets)slots+=bucket.second.capacity();
    std::cout<<"native_record_merge passed rows="<<growing.size()
             <<" buckets="<<growing_index.buckets.size()
             <<" ordinal_capacity="<<slots<<"\n";
}
