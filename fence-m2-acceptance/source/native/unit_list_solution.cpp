#include "unit_list_solution.h"
#include "unit_resource_solution_support.h"
#include "interval_sets.h"
#include <algorithm>
#include <map>
#include <set>

namespace perfsage::unit {
namespace {
using namespace resource_solution_support;

// Level-1 binding: a complete synchronous RV bind/create call inside the
// admitted full invalidation, on the admitted thread. Component projections can
// repeat the same call, so the caller unions (never sums) these spans.
void list_work(const Value& f,I tid,const Value& invalidate,std::vector<Span>& intervals,const ControlView& c) {
    for(const auto& fn:rows(at(at(f,"native_frame_work_facts"),"functions"))) {
        poll(c);const std::string name(hitrace_name(at(fn,"name").text()));
        if(at(fn,"thread_id").integer(-1)!=tid||!yes(at(fn,"marker_complete"))||
           !yes(at(fn,"scheduler_coverage_complete"))||yes(at(fn,"is_async"))||
           (name.rfind("RV onBindViewHolder",0)!=0&&name.rfind("RV onCreateViewHolder",0)!=0)||
           at(fn,"start_ns").integer()<at(invalidate,"start_ns").integer()||
           at(fn,"end_ns").integer()>at(invalidate,"end_ns").integer())continue;
        for(const auto& range:rows(at(at(fn,"state_intervals_ns"),"running")))if(rows(range).size()==2)
            intervals.emplace_back(range.items()[0].integer(),range.items()[1].integer());
    }
    for(const char* family:{"frame_components","aosp_frame_context_components"})for(const auto& part:rows(at(f,family)))
        list_work(at(part,"finding"),tid,invalidate,intervals,c);
}

// /1 is the accepted RS1 shape. /2 is an explicit later version: same reviewed
// data-set semantics plus the two attestations needed to read item positions
// across two different snapshots. /1 behaviour is unchanged, never widened.
constexpr const char* content_contract="list-update-contract/1";
constexpr const char* structure_contract="list-update-contract/2";
constexpr std::size_t max_items=4096;
// Each notification is one reviewed source line; a larger program is a rewrite,
// not a local update, so it stays level 1 instead of emitting a large patch.
constexpr std::size_t max_statements=512;

bool reviewed_semantics(const Value& v) {
    return at(v,"snapshot_semantics").text()=="immutable_complete_bind_inputs"&&
        at(v,"notification_semantics").text()=="same_adapter_notifyDataSetChanged_caused_this_full_invalidate"&&
        at(v,"observer_semantics").text()=="range_change_equivalent_no_full_refresh_side_effects"&&
        at(v,"publication").text()=="same_adapter_main_thread_current_generation"&&
        ref(at(v,"adapter_identity"))&&ref(at(v,"generation"));
}
// A payload is never emitted: notifyItemRangeChanged(start,count) is the null
// payload call, so the notified positions take the complete bind path. The
// reviewer states that no payload-only fast path is being relied on and that
// item identity, not list position, names the same item in both snapshots.
bool structural_semantics(const Value& v) {
    return at(v,"bind_semantics").text()=="full_rebind_from_snapshot_bind_inputs"&&
        at(v,"identity_semantics").text()=="stable_unique_item_identity_across_generations";
}

// /1: same count, unique identity, same order, exactly one content range.
const char* content_range(const Array& old,const Array& next,std::size_t& first,std::size_t& count,const ControlView& c) {
    if(old.empty()||old.size()>max_items||old.size()!=next.size())return "list_structure_or_snapshot_limit";
    std::set<std::string> identities;std::size_t last=0;first=old.size();count=0;
    for(std::size_t i=0;i<old.size();++i) {
        poll(c);const auto id=at(old[i],"id").text();
        if(!ref(at(old[i],"id"))||!identities.insert(id).second||id!=at(next[i],"id").text()||
           !digest(at(old[i],"bind_sha256"))||!digest(at(next[i],"bind_sha256")))return "list_identity_order_or_bind_inputs_invalid";
        if(at(old[i],"bind_sha256").text()!=at(next[i],"bind_sha256").text()){first=std::min(first,i);last=i;++count;}
    }
    if(count==0||count==old.size()||last-first+1!=count)return "list_no_single_partial_change_range";
    return nullptr;
}

// Emitted notifications in the order RecyclerView consumes them. Every reported
// position indexes the list state left by the previous notification.
struct Notifications {
    std::vector<Span> removed,inserted,changed; // first=start, second=count
    std::vector<Span> moved;                    // first=from, second=to
    std::size_t statements()const{return removed.size()+inserted.size()+moved.size()+changed.size();}
};

const char* snapshot_index(const Array& items,std::map<std::string,std::size_t>& into,const ControlView& c) {
    for(std::size_t i=0;i<items.size();++i) {
        poll(c);const auto& identity=at(items[i],"id");
        if(!ref(identity)||!digest(at(items[i],"bind_sha256")))return "list_identity_order_or_bind_inputs_invalid";
        if(!into.emplace(identity.text(),i).second)return "list_identity_not_unique";
    }
    return nullptr;
}

// Two identity-keyed snapshots already bound by the caller. Removals descend so
// earlier starts stay valid, insertions ascend so each new index is final, then
// the current list is rotated into the new order one item at a time, then the
// content ranges report final positions whose complete bind inputs changed.
const char* plan_notifications(const Array& old,const Array& next,Notifications& plan,const ControlView& c) {
    if(old.empty()||next.empty())return "list_snapshot_empty";
    if(old.size()>max_items||next.size()>max_items)return "list_structure_or_snapshot_limit";
    std::map<std::string,std::size_t> old_at,next_at;
    if(const char* why=snapshot_index(old,old_at,c))return why;
    if(const char* why=snapshot_index(next,next_at,c))return why;
    bool shared=false;for(const auto& entry:next_at)if(old_at.count(entry.first)){shared=true;break;}
    // No shared identity means the whole data set was replaced: a full
    // invalidation is the honest notification, not a generated delta.
    if(!shared)return "list_snapshot_identity_replaced";
    for(std::size_t i=old.size();i-->0;) {
        poll(c);if(next_at.count(at(old[i],"id").text()))continue;
        std::size_t start=i;
        while(start>0&&!next_at.count(at(old[start-1],"id").text()))--start;
        plan.removed.emplace_back(I(start),I(i-start+1));i=start;
    }
    for(std::size_t i=0;i<next.size();++i) {
        poll(c);if(old_at.count(at(next[i],"id").text()))continue;
        std::size_t end=i;
        while(end+1<next.size()&&!old_at.count(at(next[end+1],"id").text()))++end;
        plan.inserted.emplace_back(I(i),I(end-i+1));i=end;
    }
    // Every notification is a reviewed line; a longer program is a rewrite.
    if(plan.statements()>max_statements)return "list_change_program_too_large";
    std::vector<std::string> current,pending;
    for(const auto& item:old){const auto id=at(item,"id").text();if(next_at.count(id))pending.push_back(id);}
    current.reserve(next.size());std::size_t next_common=0;
    for(const auto& item:next){const auto id=at(item,"id").text();
        current.push_back(old_at.count(id)?pending[next_common++]:id);}
    for(std::size_t i=0;i<current.size();++i) {
        poll(c);const auto want=at(next[i],"id").text();
        if(current[i]==want)continue;
        std::size_t from=i+1;while(from<current.size()&&current[from]!=want)++from;
        if(from==current.size())return "list_identity_order_or_bind_inputs_invalid";
        plan.moved.emplace_back(I(from),I(i));
        std::rotate(current.begin()+static_cast<std::ptrdiff_t>(i),
                    current.begin()+static_cast<std::ptrdiff_t>(from),
                    current.begin()+static_cast<std::ptrdiff_t>(from+1));
        if(plan.statements()>max_statements)return "list_change_program_too_large";
    }
    const auto changed=[&](std::size_t position) {
        const auto found=old_at.find(at(next[position],"id").text());
        return found!=old_at.end()&&
            at(old[found->second],"bind_sha256").text()!=at(next[position],"bind_sha256").text();
    };
    for(std::size_t i=0;i<next.size();++i) {
        poll(c);if(!changed(i))continue;
        std::size_t end=i;while(end+1<next.size()&&changed(end+1))++end;
        plan.changed.emplace_back(I(i),I(end-i+1));i=end;
        if(plan.statements()>max_statements)return "list_change_program_too_large";
    }
    if(plan.statements()==0)return "list_no_change_detected";
    // Unchanged identity, unchanged bind inputs, no structural edit: nothing to
    // report. A full content replacement keeps the full notification because it
    // saves no binding work and would only change animation behaviour.
    if(plan.removed.empty()&&plan.inserted.empty()&&plan.moved.empty()) {
        I rebinds=0;for(const auto& span:plan.changed)rebinds+=span.second;
        if(rebinds>=I(next.size()))return "list_change_covers_all_items";
    }
    return nullptr;
}

std::string notified(const std::string& adapter,const Notifications& plan) {
    std::string code;
    const auto append=[&](const std::string& call) {if(!code.empty())code+='\n';code+=adapter+call;};
    for(const auto& span:plan.removed)
        append(".notifyItemRangeRemoved("+std::to_string(span.first)+", "+std::to_string(span.second)+");");
    for(const auto& span:plan.inserted)
        append(".notifyItemRangeInserted("+std::to_string(span.first)+", "+std::to_string(span.second)+");");
    for(const auto& span:plan.moved)
        append(".notifyItemMoved("+std::to_string(span.first)+", "+std::to_string(span.second)+");");
    for(const auto& span:plan.changed)
        append(".notifyItemRangeChanged("+std::to_string(span.first)+", "+std::to_string(span.second)+");");
    return code;
}

Value ranges(const std::vector<Span>& spans,const char* first_key,const char* second_key) {
    Array out;
    for(const auto& span:spans)out.push_back(Object{{first_key,I(span.first)},{second_key,I(span.second)}});
    return Value(std::move(out));
}
I span_total(const std::vector<Span>& spans) {I total=0;for(const auto& span:spans)total+=span.second;return total;}

SolutionEvidence content_change(const Value& v,const Value& witness,const std::string& adapter,
                               const Array& old,const Array& next,const ControlView& c) {
    std::size_t first=0,count=0;
    if(const char* why=content_range(old,next,first,count,c))return failure(why);
    if(!word(adapter))return failure("list_change_expression_unsupported");
    auto out=ready("native_full_invalidation_and_computed_content_change_range",v,witness,
        adapter+".notifyDataSetChanged();",adapter+".notifyItemRangeChanged("+std::to_string(first)+", "+std::to_string(count)+");",
        "在已核验的同Adapter更新位置替换通知；保持先更新数据、主线程发布和原代次校验。验证完整绑定、动画、滚动位置、无障碍和观察者；失败恢复全量通知。");
    out.change["changed_range"]=Object{{"start",I(first)},{"count",I(count)},{"total",I(old.size())}};
    out.change["adapter_identity"]=at(v,"adapter_identity");out.change["generation"]=at(v,"generation");return out;
}

SolutionEvidence structural_change(const Value& v,const Value& witness,const std::string& adapter,
                                   const Array& old,const Array& next,const ControlView& c) {
    Notifications plan;
    if(const char* why=plan_notifications(old,next,plan,c))return failure(why);
    if(!word(adapter))return failure("list_change_expression_unsupported");
    auto out=ready("native_full_invalidation_and_computed_positional_notifications",v,witness,
        adapter+".notifyDataSetChanged();",notified(adapter,plan),
        "在已核验的同Adapter更新位置按移除、插入、移动、内容顺序替换全量通知；数据必须先写入、通知只在主线程当前代次发布，不传payload。"
        "验证完整绑定、稳定item语义、动画/预测布局、滚动位置、无障碍和LayoutManager.onItemsChanged来源；失败恢复全量通知。");
    out.change["changed_ranges"]=ranges(plan.changed,"start","count");
    out.change["removed_ranges"]=ranges(plan.removed,"start","count");
    out.change["inserted_ranges"]=ranges(plan.inserted,"start","count");
    out.change["moves"]=ranges(plan.moved,"from","to");
    out.change["operations"]=Object{{"removed",span_total(plan.removed)},{"inserted",span_total(plan.inserted)},
        {"moved",I(plan.moved.size())},{"changed",span_total(plan.changed)},{"statements",I(plan.statements())}};
    out.change["total_old"]=I(old.size());out.change["total_new"]=I(next.size());
    out.change["payload"]="none_full_rebind_of_notified_positions";
    out.change["bind_semantics"]=at(v,"bind_semantics");out.change["identity_semantics"]=at(v,"identity_semantics");
    out.change["adapter_identity"]=at(v,"adapter_identity");out.change["generation"]=at(v,"generation");return out;
}

SolutionEvidence list_change(const Value& f,I tid,const Value& v,const ControlView& c) {
    const auto schema=at(v,"schema").text();
    const bool structural=schema==structure_contract;
    if((!structural&&schema!=content_contract)||!ref(at(v,"evidence_ref")))return failure("list_update_contract_missing");
    const auto* witness=call(f,tid,at(v,"full_invalidate"),c);
    if(!witness||hitrace_name(at(*witness,"name").text())!="RV FullInvalidate"||at(at(*witness,"states_ns"),"running").integer()<=0)
        return failure("list_full_invalidation_binding_missing");
    std::vector<Span> spans;list_work(f,tid,*witness,spans,c);I work=0;
    for(const auto& span:interval_union(std::move(spans)))work+=span.second-span.first;
    if(work<threshold(f))return failure("list_bind_create_work_not_core_inside_invalidation");
    if(!reviewed_semantics(v))return failure("list_identity_effects_or_generation_unknown");
    if(structural&&!structural_semantics(v))return failure("list_bind_or_identity_semantics_unknown");
    const auto& old=rows(at(v,"old_items"));const auto& next=rows(at(v,"new_items"));
    const auto adapter=at(v,"adapter_expression").text();
    // /1 keeps the RS1 order of checks inside content_change: snapshot shape,
    // identity/order, the single range, then the generated expression. An
    // unchanged /1 input therefore keeps its former reason and output.
    return structural?structural_change(v,*witness,adapter,old,next,c)
                     :content_change(v,*witness,adapter,old,next,c);
}
}
SolutionEvidence prepare_list_change(const Value& finding, I tid, const Value& context, const ControlView& c) {
    resource_solution_support::poll(c);
    return list_change(finding,tid,resource_solution_support::at(context,"list_update"),c);
}
}
