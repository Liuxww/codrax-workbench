// RS2 list strategy unit test: contract versions, computed delta, cancellation.
// Pure module test: no Trace, files, or shared verifier. The actual ABI path is
// covered by tests/test_native_list_solution_rs2.py; both are needed.
#include "unit_list_solution.h"
#include <cassert>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <string>

using perfsage::facts::Array;
using perfsage::facts::Object;
using perfsage::unit::ControlView;
using perfsage::unit::I;
using perfsage::unit::Value;

namespace {

Value function(const char* name,I start,I end) {
    return Object{{"name",name},{"thread_id",I(7)},{"start_ns",start},{"end_ns",end},
        {"marker_complete",true},{"scheduler_coverage_complete",true},{"is_async",false},
        {"states_ns",Object{{"running",I(end-start)}}},
        {"state_intervals_ns",Object{{"running",Array{Array{I(start),I(end)}}}}}};
}
Value finding_with(Array functions) {
    return Object{{"thread_id",I(7)},{"start_ns",I(0)},{"end_ns",I(1000000)},
        {"native_frame_work_facts",Object{{"functions",std::move(functions)}}}};
}
// Two complete RV calls inside the admitted invalidation: 300 us of the 1000 us
// scope, above the shared exact-10% threshold.
Value finding() {
    return finding_with(Array{function("RV FullInvalidate",100000,900000),
        function("RV onBindViewHolder type=0x1",200000,400000),
        function("RV onCreateViewHolder type=0x1",500000,600000)});
}
std::string hash(int n) {
    static const char digits[]="0123456789abcdef";
    std::string out(64,'0');out[62]=digits[(n>>4)&15];out[63]=digits[n&15];return out;
}
Value item(int n) {return Object{{"id","item-"+std::to_string(n)},{"bind_sha256",hash(n)}};}
Value items(std::size_t count) {Array out;for(std::size_t n=0;n<count;++n)out.push_back(item(int(n)));return Value(std::move(out));}
Value snapshot(const Array& source) {return Value(source);}

Value contract(bool structural,const Array& old,const Array& next) {
    Object v{{"schema",structural?"list-update-contract/2":"list-update-contract/1"},
        {"evidence_ref","reviewed-list-snapshot"},
        {"full_invalidate",Object{{"name","RV FullInvalidate"},{"start_ns",I(100000)},{"end_ns",I(900000)}}},
        {"snapshot_semantics","immutable_complete_bind_inputs"},
        {"notification_semantics","same_adapter_notifyDataSetChanged_caused_this_full_invalidate"},
        {"observer_semantics","range_change_equivalent_no_full_refresh_side_effects"},
        {"publication","same_adapter_main_thread_current_generation"},
        {"adapter_identity","screen-list-42"},{"generation","update-8"},
        {"old_items",snapshot(old)},{"new_items",snapshot(next)},
        {"adapter_expression","adapter"}};
    if(structural) {
        v["bind_semantics"]="full_rebind_from_snapshot_bind_inputs";
        v["identity_semantics"]="stable_unique_item_identity_across_generations";
    }
    return Value(std::move(v));
}
Value context(const Value& update) {return Object{{"list_update",update}};}

} // namespace

int main() {
    ControlView control;
    const auto base=finding();
    const auto eight=items(8);

    // /1 keeps the RS1 shape exactly: one contiguous content range.
    {
        Array next=eight.items();
        next[2]["bind_sha256"]=hash(20);
        const auto context_value=context(contract(false,eight.items(),next));
        const auto out=perfsage::unit::prepare_list_change(base,7,context_value,control);
        assert(out.ready);
        assert(out.reason=="native_full_invalidation_and_computed_content_change_range");
        assert(out.change.at("before").text()=="adapter.notifyDataSetChanged();");
        assert(out.change.at("after").text()=="adapter.notifyItemRangeChanged(2, 1);");
        assert(out.change.at("changed_range").at("start").integer()==2);
    }
    // /1 never widens to several ranges, and /2 computes each range separately.
    {
        Array next=eight.items();
        next[2]["bind_sha256"]=hash(20);next[6]["bind_sha256"]=hash(21);
        const auto legacy=perfsage::unit::prepare_list_change(base,7,context(contract(false,eight.items(),next)),control);
        assert(!legacy.ready&&legacy.reason=="list_no_single_partial_change_range");
        const auto out=perfsage::unit::prepare_list_change(base,7,context(contract(true,eight.items(),next)),control);
        assert(out.ready&&out.reason=="native_full_invalidation_and_computed_positional_notifications");
        assert(out.change.at("after").text()==
            "adapter.notifyItemRangeChanged(2, 1);\nadapter.notifyItemRangeChanged(6, 1);");
        assert(out.change.at("changed_ranges").items().size()==2);
        assert(out.change.at("operations").at("statements").integer()==2);
    }
    // Structural edits: removal descends, insertion ascends, then one move.
    {
        Array old=items(4).items(),next=items(4).items();
        next.erase(next.begin()+1);                                 // item-1 removed
        const auto removed=perfsage::unit::prepare_list_change(base,7,context(contract(true,old,next)),control);
        assert(removed.ready);
        assert(removed.change.at("after").text()=="adapter.notifyItemRangeRemoved(1, 1);");
        Array swapped=items(3).items();std::swap(swapped[0],swapped[1]); // item-1 moved to front
        const auto moved=perfsage::unit::prepare_list_change(base,7,context(contract(true,items(3).items(),swapped)),control);
        assert(moved.ready&&moved.change.at("after").text()=="adapter.notifyItemMoved(1, 0);");
        Array mixed=items(4).items();
        mixed.erase(mixed.begin()+1);                                // item-1 removed
        mixed.insert(mixed.begin(),mixed.back());mixed.pop_back();    // item-3 moved to front
        const auto program=perfsage::unit::prepare_list_change(base,7,context(contract(true,items(4).items(),mixed)),control);
        assert(program.ready);
        assert(program.change.at("after").text()==
            "adapter.notifyItemRangeRemoved(1, 1);\nadapter.notifyItemMoved(2, 0);");
        Array front=items(3).items();front.insert(front.begin(),item(9)); // item-9 inserted first
        const auto inserted=perfsage::unit::prepare_list_change(base,7,context(contract(true,items(3).items(),front)),control);
        assert(inserted.ready&&inserted.change.at("after").text()=="adapter.notifyItemRangeInserted(0, 1);");
    }
    // Identity must be unique and shared; the full-refresh shapes stay level 1.
    {
        Array duplicate=items(4).items();duplicate[1]["id"]="item-0";
        assert(perfsage::unit::prepare_list_change(base,7,context(contract(true,items(4).items(),duplicate)),control).reason
            =="list_identity_not_unique");
        Array replaced{Object{{"id","other-0"},{"bind_sha256",hash(1)}}};
        assert(perfsage::unit::prepare_list_change(base,7,context(contract(true,items(2).items(),replaced)),control).reason
            =="list_snapshot_identity_replaced");
        Array all=items(4).items();
        for(auto& row:all)row["bind_sha256"]=hash(30);
        assert(perfsage::unit::prepare_list_change(base,7,context(contract(true,items(4).items(),all)),control).reason
            =="list_change_covers_all_items");
        assert(perfsage::unit::prepare_list_change(base,7,context(contract(true,items(4).items(),items(4).items())),control).reason
            =="list_no_change_detected");
        assert(perfsage::unit::prepare_list_change(base,7,context(contract(true,items(4).items(),Array{})),control).reason
            =="list_snapshot_empty");
    }
    // The two /2 attestations are required and are echoed, never inferred.
    {
        Array next=eight.items();next[2]["bind_sha256"]=hash(20);
        auto v=contract(true,eight.items(),next);
        v["bind_semantics"]="payload_requires_three_arg_bind";
        assert(perfsage::unit::prepare_list_change(base,7,context(v),control).reason
            =="list_bind_or_identity_semantics_unknown");
        auto unstable=contract(true,eight.items(),next);
        unstable["identity_semantics"]="position_based";
        assert(perfsage::unit::prepare_list_change(base,7,context(unstable),control).reason
            =="list_bind_or_identity_semantics_unknown");
        const auto out=perfsage::unit::prepare_list_change(base,7,context(contract(true,eight.items(),next)),control);
        assert(out.ready&&out.change.at("payload").text()=="none_full_rebind_of_notified_positions");
        assert(out.change.at("after").text().find("payload")==std::string::npos);
    }
    // Work outside the admitted invalidation never contributes.
    {
        Array next=eight.items();next[2]["bind_sha256"]=hash(20);
        const auto outside=finding_with(Array{function("RV FullInvalidate",100000,900000),
            function("RV onBindViewHolder type=0x1",20000,40000),
            function("RV onCreateViewHolder type=0x1",950000,990000)});
        const auto out=perfsage::unit::prepare_list_change(outside,7,context(contract(true,eight.items(),next)),control);
        assert(!out.ready&&out.reason=="list_bind_create_work_not_core_inside_invalidation");
    }
    // A program larger than the reviewed line budget stays level 1.
    {
        Array next=items(1100).items();
        for(std::size_t n=0;n<next.size();n+=2)next[n]["bind_sha256"]=hash(40);
        const auto out=perfsage::unit::prepare_list_change(base,7,context(contract(true,items(1100).items(),next)),control);
        assert(!out.ready&&out.reason=="list_change_program_too_large");
    }
    // Cancellation interrupts with the original exception, never a quiet unknown.
    {
        Array next=eight.items();next[2]["bind_sha256"]=hash(20);
        std::uint32_t cancelled=1;const ControlView stopped{&cancelled};
        bool interrupted=false;
        try{perfsage::unit::prepare_list_change(base,7,context(contract(true,eight.items(),next)),stopped);}
        catch(const std::runtime_error&){interrupted=true;}
        assert(interrupted);
    }
    std::cout<<"list_solution_rs2_unit=ok\n";
    return 0;
}
