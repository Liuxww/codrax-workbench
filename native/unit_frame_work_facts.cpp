#include "unit_frame_work_facts.h"
#include "unit_frame_experience.h"
#include <algorithm>
#include <array>
#include <iterator>
#include <limits>
#include <stdexcept>
#include <string_view>
#include <tuple>

extern "C" int perfsage_scheduler_patterns(const std::int64_t*,std::size_t,
    std::size_t,std::int64_t,std::int64_t,std::int64_t*);

namespace perfsage::unit {
namespace {
using facts::Array;
using facts::Object;
const char* const states[]={"running","runnable","sleep","d","io"};
const Value& get(const Value& value,const char* key) {
    static const Value missing;
    return std::holds_alternative<Object>(value.data)?value.at(key):missing;
}
void poll(const ControlView& control) {
    if(control.cancelled&&*control.cancelled)throw std::runtime_error("native analysis cancelled");
}
Value summary_context(const facts::Store& store,const ScopeDescriptor& scope,const ControlView& control) {
    // Query the existing sorted function column. No extra source scan/index,
    // no inferred input coverage or business/root decisions.
    const I margin=500000000;
    const I a=std::max<I>(0,scope.start_ns-margin);
    const I b=scope.end_ns>std::numeric_limits<I>::max()-margin?
        std::numeric_limits<I>::max():scope.end_ns+margin;
    const auto& calls=store.function_rows(scope.tid);
    auto cursor=std::lower_bound(calls.begin(),calls.end(),a,
        [](const facts::Function& call,I stamp){return call.start()<stamp;});
    Array events;I examined=0,observed=0;
    for(;cursor!=calls.end()&&cursor->start()<b&&examined<4096;++cursor,++examined) {
        if((examined&255)==0)poll(control);
        if(!cursor->closed||cursor->asynchronous)continue;
        const auto kind=summary_event_kind(cursor->name());
        if(kind.empty())continue;
        ++observed;
        if(events.size()<64)events.push_back(Object{{"kind",kind},{"name",cursor->name()},
            {"thread_id",scope.tid},{"start_ns",cursor->start()},{"end_ns",cursor->end()},
            {"source_line",cursor->line},
            {"relation",cursor->end()<=scope.start_ns?"before":cursor->start()>=scope.end_ns?"after":"overlap"}});
    }
    const bool scanned=cursor==calls.end()||cursor->start()>=b;
    return Object{{"schema","saved-summary-context/1"},{"thread_id",scope.tid},
        {"start_ns",a},{"end_ns",b},{"events",std::move(events)},
        {"observed_events",observed},{"scan_complete",scanned},
        {"events_truncated",observed>64},{"input_coverage","unknown"},
        {"scope","same_source_thread_marker_starts_half_open"}};
}
std::vector<std::pair<I,I>> ranges(const ScopeDescriptor& scope,const ScopeEvidence& evidence) {
    std::vector<std::pair<I,I>> result;
    const auto& rows=get(evidence.metadata,"ranges");
    if(std::holds_alternative<Array>(rows.data))for(const auto& row:rows.items()) {
        const I a=get(row,"start_ns").integer(-1),b=get(row,"end_ns").integer(-1);
        if(a<0||b<=a||(!result.empty()&&a<result.back().second))
            throw std::runtime_error("invalid frame work evidence range");
        result.emplace_back(a,b);
    }
    if(result.empty()&&scope.end_ns>scope.start_ns)result.emplace_back(scope.start_ns,scope.end_ns);
    return result;
}
template<class F> void bounded_states(const std::vector<facts::State>& rows,I a,I b,F visit) {
    auto row=std::lower_bound(rows.begin(),rows.end(),a,[](const auto& value,I stamp){return value.end()<=stamp;});
    for(;row!=rows.end()&&row->start()<b;++row) {
        const I left=std::max(a,row->start()),right=std::min(b,row->end());
        if(left<right)visit(*row,left,right);
    }
}
void frequencies(Value& context,const facts::Store& store,
        const std::vector<std::pair<I,I>>& spans,const Value& metadata,const ControlView& control,bool compact) {
    // Completed cards keep frequency_supply. Only a linked frequency cap
    // needs raw frequency intervals for the supplementary savings estimate.
    if(compact) {
        const auto& records=get(get(metadata,"scenario_evidence"),"records");
        const auto* rows=std::get_if<Array>(&records.data);
        if(!rows||std::none_of(rows->begin(),rows->end(),[](const Value& row) {
            return get(row,"family").text()=="resource_limit"&&get(row,"kind").text()=="frequency_cap";
        }))return;
    }
    for(const char* family:{"cpu_frequencies","cpu_frequency_limits"}) {
        if(compact&&std::string_view(family)=="cpu_frequency_limits")continue;
        const auto found=store.point_families().find(family);
        if(found==store.point_families().end())continue;
        Value output=Value::array();
        for(const auto& cpu:found->second)for(const auto& span:spans) {
            poll(control);const auto& points=cpu.second;
            auto row=std::upper_bound(points.begin(),points.end(),span.first,
                [](I stamp,const auto& value){return stamp<value.stamp;});
            if(row!=points.begin())--row;
            for(;row!=points.end()&&row->stamp<span.second;++row) {
                const auto next=std::next(row);
                const I a=std::max(span.first,row->stamp),b=std::min(span.second,
                    next==points.end()?span.second:next->stamp);
                if(b<=a)continue;
                Value value=Object{{"cpu",cpu.first},{"start_ns",a},{"end_ns",b},
                    {"source_line",row->line()},{"carried_from_before_window",row->stamp<span.first}};
                if(std::string(family)=="cpu_frequencies")value["frequency"]=row->a();
                else {value["min_frequency"]=row->a();value["max_frequency"]=row->b();}
                output.push(std::move(value));
            }
        }
        if(!output.items().empty())context[std::string(family)=="cpu_frequencies"?
            "cpu_frequency_intervals":"cpu_frequency_limit_intervals"]=std::move(output);
    }
}
}

Value frame_summary_context(const facts::Store& store,const ScopeDescriptor& scope,const ControlView& control) {
    poll(control);
    if(scope.tid<=0||scope.start_ns<0||scope.end_ns<=scope.start_ns)
        throw std::invalid_argument("invalid summary context source/thread/range");
    return summary_context(store,scope,control);
}

Value frame_work_facts(const facts::Store& store,const ScopeDescriptor& scope,
        const ScopeEvidence& evidence,const ControlView& control,bool compact_frequencies) {
    poll(control);
    if((evidence.calls.size&&!evidence.calls.data)||
            (evidence.call_states.size&&!evidence.call_states.data)||
            (evidence.source_calls.size&&!evidence.source_calls.data)||
            (evidence.running.size&&!evidence.running.data)||
            (evidence.names.size&&!evidence.names.data)||
            evidence.calls.size%9||evidence.call_states.size!=evidence.calls.size/9*6||
            evidence.source_calls.size!=evidence.calls.size/9*2||evidence.running.size%3)
        throw std::runtime_error("malformed bounded frame work evidence columns");
    const auto spans=ranges(scope,evidence);
    const auto& calls=store.function_rows(scope.tid);
    const auto& scheduler=store.state_rows(scope.tid);
    const bool sqlite=get(store.metadata,"source_ref_kind").text()=="sqlite_row_id";
    auto identity=[&](I index)->Value {
        if(index<0||std::size_t(index)>=calls.size())return Value();
        return sqlite?Value(calls[std::size_t(index)].line):Value(index);
    };
    Value functions=Value::array();
    functions.items().reserve(evidence.calls.size/9);
    for(std::size_t i=0;i<evidence.calls.size/9;++i) {
        if((i&1023u)==0)poll(control);
        const I* row=evidence.calls.data+i*9;
        const I source=evidence.source_calls.data[i*2+1];
        if(source<0||std::size_t(source)>=calls.size()||row[6]<0||
                std::size_t(row[6])>=evidence.names.size||row[1]<=row[0])
            throw std::runtime_error("invalid bounded frame work call identity");
        const auto& original=calls[std::size_t(source)];
        Value measured=Value::object();I total=0;
        for(std::size_t state=0;state<5;++state) {
            const I amount=evidence.call_states.data[i*6+state];
            if(amount<0||amount>row[1]-row[0]-total)
                throw std::runtime_error("invalid bounded frame work state duration");
            total+=amount;measured[states[state]]=amount;
        }
        const I unknown=evidence.call_states.data[i*6+5];
        if(unknown<0||unknown>row[1]-row[0]-total)
            throw std::runtime_error("invalid bounded frame work unknown duration");
        const bool covered=unknown==0&&total==row[1]-row[0];
        Value intervals=Value::object();for(const char* state:states)intervals[state]=Value::array();
        bounded_states(scheduler,row[0],row[1],[&](const auto& state,I a,I b) {
            if(state.kind>=1&&state.kind<=5)intervals[states[state.kind-1]].push(Array{a,b});
        });
        // Build in place: map initializer lists copy even moved interval trees.
        auto& fn=functions.items().emplace_back(Object{});
        fn["id"]=identity(source);fn["parent_id"]=identity(original.parent);
        fn["name"]=evidence.names.data[std::size_t(row[6])];fn["thread_id"]=scope.tid;
        fn["start_ns"]=row[0];fn["end_ns"]=row[1];fn["states_ns"]=std::move(measured);
        fn["unknown_ns"]=unknown;fn["complete"]=covered;fn["scheduler_coverage_complete"]=covered;
        fn["marker_complete"]=original.closed;fn["is_async"]=original.asynchronous;fn["async_marker"]=original.asynchronous;
        fn["source_lines"]=Array{original.line,original.end_line};
        fn["state_intervals_ns"]=std::move(intervals);
    }
    Value context=Value::object(),running=Value::array();
    for(std::size_t i=0;i<evidence.running.size;i+=3) {
        if((i&4095u)==0)poll(control);
        const I a=evidence.running.data[i+1],b=evidence.running.data[i+2];
        if(b<=a)throw std::runtime_error("invalid frame work running interval");
        bounded_states(scheduler,a,b,[&](const auto& state,I left,I right) {
            if(state.kind==1&&state.cpu()>=0)running.push(Object{{"thread_id",scope.tid},{"start_ns",left},{"end_ns",right},
                {"cpu",state.cpu()},{"source_lines",Array{state.line(),state.end_line()}}});
        });
    }
    context["target_running_intervals"]=std::move(running);
    if(!get(evidence.metadata,"frequency_supply").null())context["frequency_supply"]=get(evidence.metadata,"frequency_supply");
    if(!get(evidence.metadata,"runnable_running_threads").null())
        context["runnable_running_threads"]=get(evidence.metadata,"runnable_running_threads");
    frequencies(context,store,spans,evidence.metadata,control,compact_frequencies);
    if(const auto* constraints=std::get_if<Object>(&get(evidence.metadata,"constraint_context").data))
        for(const auto& field:*constraints)context[field.first]=field.second;
    std::array<I,28> totals{};Value state_intervals=Value::array();
    for(const auto& span:spans) {
        poll(control);std::vector<I> packed;
        bounded_states(scheduler,span.first,span.second,[&](const auto& state,I a,I b) {
            if(state.kind>=1&&state.kind<=5) {
                packed.insert(packed.end(),{a,b,I(state.kind-1)});
                state_intervals.push(a);state_intervals.push(b);state_intervals.push(I(state.kind-1));
            }
        });
        std::array<I,28> result{};
        if(perfsage_scheduler_patterns(packed.data(),packed.size()/3,5,span.first,span.second,result.data()))
            throw std::runtime_error("native frame work scheduler transition projection failed");
        for(std::size_t i=0;i<totals.size();++i)totals[i]+=result[i];
    }
    Value pairs=Value::array();
    for(std::size_t a=0;a<5;++a)for(std::size_t b=0;b<5;++b)if(totals[3+a*5+b])
        pairs.push(Object{{"from_state",states[a]},{"to_state",states[b]},{"count",totals[3+a*5+b]}});
    std::sort(pairs.items().begin(),pairs.items().end(),[](const Value& a,const Value& b) {
        return std::make_tuple(-get(a,"count").integer(),get(a,"from_state").text(),get(a,"to_state").text())<
            std::make_tuple(-get(b,"count").integer(),get(b,"from_state").text(),get(b,"to_state").text());
    });
    I duration=0;for(const auto& span:spans)duration+=span.second-span.first;
    const double ratio=totals[1]?double(totals[2])/double(totals[1]):0;
    Value transitions=Object{{"switch_count",totals[0]},{"span_count",totals[1]},
        {"short_span_ratio",ratio},{"frequent",totals[0]>=20&&ratio>=.5&&
            static_cast<long double>(totals[0])*1000000000.0L>=static_cast<long double>(duration)*100},
        {"short_span_threshold_ns",I(1000000)},{"min_switch_count",20},
        {"min_switches_per_second",100},{"pairs",std::move(pairs)}};
    Value output=Value::object();
    output["functions"]=std::move(functions);
    output["resource_context"]=std::move(context);
    output["scheduler_transitions"]=std::move(transitions);
    output["target_state_intervals_ns"]=std::move(state_intervals);
    if(!get(evidence.metadata,"scenario_evidence").null())
        output["scenario_evidence"]=get(evidence.metadata,"scenario_evidence");
    return output;
}
}
