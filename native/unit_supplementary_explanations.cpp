#include "unit_supplementary_explanations.h"
#include "frame_image_evidence.h"
#include "unit_reduction_inputs.h"
#include "aosp_markers.h"
#include "analysis_dependencies.h"
#include "analysis_evidence.h"
#include "analysis_core.h"
#include "cpu_frequency_domains.h"
#include "function_compute.h"
#include "public_mechanisms.h"
#include "unit_conclusion_impact.h"
#include "frequency_conclusion_impact.h"
#include "kernel_api.h"
#include "marker_semantics.h"
#include "hitrace_name.h"
#include "oh_object_evidence.h"
#include "scenario_investigation.h"
#include "supplementary_work.h"
#include "unit_frame_explanations.h"
#include "unit_thread_work_observation.h"
#include "unit_json.h"
#include "unit_cause_identity.h"
#include "unit_operations.h"
#include "transaction_identity.h"
#include <algorithm>
#include <cmath>
#include <iomanip>
#include <iterator>
#include <map>
#include <memory>
#include <regex>
#include <set>
#include <sstream>
#include <tuple>
namespace perfsage::unit {
namespace {
using V = Value;
using A = perfsage::facts::Array;
using O = perfsage::facts::Object;
using I = std::int64_t;
const V empty;
const V &f(const V &v, const char *key) {
  if (!std::holds_alternative<O>(v.data))
    return empty;
  return v.at(key);
}
const A &rows(const V &v) {
  static const A none;
  const auto *a = std::get_if<A>(&v.data);
  return a ? *a : none;
}
std::string text(const V &v, const char *key) { return f(v, key).text(); }
I integer(const V &v, const char *key, I fallback = 0) {
  return f(v, key).integer(fallback);
}
double real(const V &v, double fallback = 0) {
  if (const auto *n = std::get_if<double>(&v.data))
    return *n;
  if (const auto *n = std::get_if<I>(&v.data))
    return double(*n);
  return fallback;
}
bool flag(const V &v, bool fallback = false) {
  const auto *p = std::get_if<bool>(&v.data);
  return p ? *p : fallback;
}
const V &facts(const V &finding) {
  const auto &raw = f(finding, "native_frame_work_facts");
  return std::holds_alternative<O>(raw.data) ? raw : f(finding, "result");
}
const V &sleep_facts(const V &finding) {
  const auto &raw = facts(finding);
  return f(f(raw, "_sleep_from_finding").null() ? raw : finding, "sleep_investigation");
}
V worker_context(const V& finding,const V& worker) {
  // Only investigated_causes recurses. It inherits the frame scope, admission
  // policy and comparison, but uses the worker's own calls and sleep graph.
  O context;
  for(const auto* key:{"start_ns","end_ns","source_id","scope","scope_identity",
          "analysis_purpose","conclusion_impact_policy","constraints","comparison",
          "decision_scope","completed_comparison_facts","hypotheses"})
    if(!f(finding,key).null())context.emplace(key,f(finding,key));
  context.emplace("frame_analysis",O{{"schema",f(f(finding,"frame_analysis"),"schema")}});
  context.emplace("primary_conclusion",O{{"mechanism",f(f(finding,"primary_conclusion"),"mechanism")}});
  context.emplace("result",worker);
  context.emplace("evidence",f(worker,"evidence"));
  return V(std::move(context));
}
std::string fixed(double value, int precision = 2) {
  std::ostringstream out;
  out << std::fixed << std::setprecision(precision) << value;
  return out.str();
}
using Span = std::pair<I, I>;
A span_rows(const std::vector<Span> &spans);
std::vector<Span> intersect(const std::vector<Span> &a,
                            const std::vector<Span> &b);
std::vector<Span> unite(std::vector<Span> value) {
  std::sort(value.begin(), value.end());
  std::vector<Span> out;
  for (auto span : value)
    if (span.second > span.first) {
      if (!out.empty() && span.first <= out.back().second)
        out.back().second = std::max(out.back().second, span.second);
      else
        out.push_back(span);
    }
  return out;
}
I duration(std::vector<Span> spans) {
  I value = 0;
  for (auto span : unite(std::move(spans)))
    value += span.second - span.first;
  return value;
}
std::vector<Span> intervals(const V &value) {
  std::vector<Span> out;
  for (const auto &row : rows(value)) {
    if (std::holds_alternative<O>(row.data))
      out.emplace_back(integer(row, "start_ns"), integer(row, "end_ns"));
    else if (rows(row).size() >= 2)
      out.emplace_back(rows(row)[0].integer(), rows(row)[1].integer());
  }
  return unite(std::move(out));
}
I threshold(const V &finding, const V &) {
  return perfsage::unit::scoped_impact_threshold(finding);
}

bool excluded(const V &finding, const std::string &id) {
  for (const auto &name :
       rows(f(f(finding, "constraints"), "exclude_mechanisms")))
    if (name.text() == id)
      return true;
  return false;
}
bool allowed(const V &finding) {
  const auto &ids = f(f(finding, "constraints"), "allowed_thread_ids");
  if (ids.null())
    return true;
  for (const auto &id : rows(ids))
    if (id.integer(-1) == integer(finding, "thread_id", -2))
      return true;
  return false;
}
std::string normalized_thread(std::string name) {
  const auto a = name.find_first_not_of(" \t\r\n"),
             b = name.find_last_not_of(" \t\r\n");
  if (a == std::string::npos)
    return {};
  name = name.substr(a, b - a + 1);
  static const std::vector<std::pair<std::regex, std::string>> aliases{
      {std::regex(R"(^binder:[^_:\s]+_[0-9a-f]+$)", std::regex::icase),
       "binder"},
      {std::regex(R"(^hwbinder:[^_:\s]+_[0-9a-f]+$)", std::regex::icase),
       "HwBinder"},
      {std::regex(R"(^OS_IPC_\d+_\d+$)", std::regex::icase), "OS_IPC"},
      {std::regex(R"(^OS_FFRT_\d+_\d+$)", std::regex::icase), "OS_FFRT"}};
  for (const auto &alias : aliases)
    if (std::regex_match(name, alias.first))
      return alias.second;
  static const std::regex worker(
      R"(^(?:(CompThread|PresentFence)_[0-9]+|(DDGRTask)__[0-9]+|(dh-irq-bind|udk-irq|tppmgr-idle|keva)-[0-9]+|(#tp-(?:default|io|scheduled))-[0-9]+|(#pty-(?:wqp|twqp))-[0-9]+-t|(ledThreadPool)-[0-9]+|(#pool)-[0-9]+-thread)$)");
  std::smatch match;
  if (std::regex_match(name, match, worker))
    for (std::size_t i = 1; i < match.size(); ++i)
      if (match[i].matched)
        return match[i].str();
  return name;
}
std::string platform(const V &finding) {
  const auto &scope = f(finding, "scope");
  auto value = text(scope, "platform");
  const auto &observation=f(f(finding,"scope_identity"),"observation");
  if(value.empty())value=text(observation,"startup_platform");
  if(value.empty())value=text(f(observation,"window"),"platform");
  if (value == "aosp" || value == "android" || value == "guest" || value == "zhuoyitong")
    return "android";
  if (value == "harmony" || value == "openharmony")
    return "openharmony";
  if (!f(scope, "app_vsync_timestamp_ns").null())
    return "openharmony";
  if (!f(scope, "do_frame_vsync_id").null() ||
      !f(scope, "do_frame_start_ns").null() || !f(scope, "frame_number").null())
    return "android";
  return {};
}
struct Slice {
  std::string name;
  I start = 0, end = 0, tid = 0, wait = 0;
  std::vector<Span> running{};
  std::vector<Span> waiting{};
  std::string source_id{},original_name{};
  V function_ref{};
  OhCallWork work{};
};
std::string measurement_key(const V& row) {
  return V(A{f(row,"thread_id"),f(row,"id"),f(row,"name"),f(row,"start_ns"),f(row,"end_ns")}).json();
}
std::map<std::string,OhCallWork> exclusive_calls(const V& input,const ControlView& control={},
                                                FunctionCompute* compute=nullptr) {
  const auto& functions=rows(input);
  A runs;V unique;std::set<std::string> seen;std::map<I,std::vector<Span>> by_thread;
  // This adapter requests one measurement per physical call. Repeated fact
  // rows must not be summed by the shared aggregate projection before the
  // candidate merger has a chance to deduplicate that same call.
  // Most bounded scopes already contain exactly one row per call. Borrow
  // those rows until measurement finishes; only copy on an actual duplicate.
  for(auto it=functions.begin();it!=functions.end();++it) {
    const auto& row=*it;
    if(!seen.insert(measurement_key(row)).second) {
      if(unique.null()) {
        unique=V::array();unique.items().reserve(functions.size());
        unique.items().insert(unique.items().end(),functions.begin(),it);
      }
      continue;
    }
    if(!unique.null())unique.push(row);
    for(const auto& span:rows(f(f(row,"state_intervals_ns"),"running")))
      if(rows(span).size()==2)by_thread[integer(row,"thread_id")].emplace_back(rows(span)[0].integer(),rows(span)[1].integer());
  }
  for(auto& thread:by_thread)for(const auto& span:unite(std::move(thread.second)))
    runs.emplace_back(O{{"thread_id",thread.first},{"start_ns",span.first},{"end_ns",span.second}});
  std::map<std::string,OhCallWork> measured;
  const auto calls=exclusive_frame_work(unique.null()?input:unique,std::move(runs),control,true,compute);
  for(const auto& row:rows(calls))measured.emplace(measurement_key(row),OhCallWork(row));
  return measured;
}
I exclusive_marker_running(const V& finding,const A& markers,const ControlView& control={},OhLoad* load=nullptr) {
  const auto& functions=f(facts(finding),"functions");
  auto compute=load?oh_function_compute(f(f(facts(finding),"resource_context"),"frequency_supply")):FunctionCompute(0);
  const auto measured=exclusive_calls(functions,control,load?&compute:nullptr);
  I impact=0;std::set<std::string> counted;
  for(const auto& function:rows(functions)) {
    const auto key=measurement_key(function);const auto amount=measured.find(key);
    if(amount==measured.end()||!counted.insert(key).second)continue;
    if(std::any_of(markers.begin(),markers.end(),[&](const V& marker){
        return text(marker,"name")==text(function,"name")&&
          integer(marker,"thread_id")==integer(function,"thread_id")&&
          integer(marker,"start_ns")<=integer(function,"start_ns")&&
          integer(marker,"end_ns")>=integer(function,"end_ns");
      })) {
        impact+=amount->second.running;
        if(load)load->add(text(function,"name"),amount->second);
      }
  }
  return impact;
}
void runtime_contributors(V& cause,const V& finding,const std::string& id) {
  for(const auto& decision:rows(f(finding,"hypotheses"))) {
    if(text(decision,"mechanism")!=id||text(decision,"status")!="supported")continue;
    const auto& contributors=f(f(decision,"evidence"),"covered_functions");
    if(rows(contributors).empty())continue;
    if(f(cause,"investigation_detail").null())cause["investigation_detail"]=O{};
    cause["investigation_detail"]["covered_functions"]=contributors;
    for(const auto& item:rows(contributors)) {
      cause["evidence"]=text(cause,"evidence")+"；已归入 "+text(item,"name")+" 排他Running "+
          fixed(double(integer(item,"exclusive_running_ns"))/1e6)+" ms（不另计根因）";
      if(!text(item,"object_evidence").empty())
        cause["evidence"]=text(cause,"evidence")+"；"+text(item,"object_evidence");
    }
    return;
  }
}
// Common numeric thread analysis over a bounded lifecycle fact receipt.
V worker_summary(const V& raw,I start,I end,I minimum,const ControlView& control,
        const std::string& label,bool fallback_allowed) {
  A functions;O states;A running;
  static const char* labels[]={"running","runnable","sleep","d","io"};
  for(const auto* label:labels) {
    std::vector<Span> spans;
    for(const auto& row:rows(f(f(raw,"state_intervals_ns"),label)))if(rows(row).size()==2) {
      const I a=std::max(start,rows(row)[0].integer()),b=std::min(end,rows(row)[1].integer());if(a<b)spans.emplace_back(a,b);
    }
    states[label]=duration(spans);
  }
  for(auto row:rows(f(raw,"functions"))) {
    const I a=std::max(start,integer(row,"start_ns")),b=std::min(end,integer(row,"end_ns"));if(a>=b)continue;
    row["start_ns"]=a;row["end_ns"]=b;O intervals,amounts;
    for(const auto* label:labels) {A clipped;I amount=0;
      for(const auto& span:rows(f(f(row,"state_intervals_ns"),label)))if(rows(span).size()==2) {
        const I x=std::max(a,rows(span)[0].integer()),y=std::min(b,rows(span)[1].integer());if(x<y){clipped.emplace_back(A{x,y});amount+=y-x;}
      }
      intervals[label]=std::move(clipped);amounts[label]=amount;
    }
    row["state_intervals_ns"]=std::move(intervals);row["states_ns"]=std::move(amounts);functions.push_back(std::move(row));
  }
  std::vector<I> bounds,cpus;
  for(const auto& row:rows(f(f(raw,"resource_context"),"target_running_intervals"))) {
    const I a=std::max(start,integer(row,"start_ns")),b=std::min(end,integer(row,"end_ns"));if(a>=b)continue;
    bounds.insert(bounds.end(),{a,b});cpus.push_back(integer(row,"cpu",-1));running.emplace_back(O{{"start_ns",a},{"end_ns",b}});
  }
  const I requested=integer(raw,"requested_ns",end-start);
  std::vector<I> freq_bounds,freq_cpus;std::vector<double> freq_values;
  perfsage::analysis::normalized_frequency_columns(f(f(raw,"resource_context"),"frequency_supply"),freq_bounds,freq_cpus,freq_values);
  FunctionCompute compute(0);
  for(std::size_t i=0;i<freq_values.size();++i)compute.append(freq_bounds[2*i],freq_bounds[2*i+1],freq_values[i]);
  const auto measured=exclusive_frame_work(functions,running,control,false,&compute);const auto& loads=rows(measured);
  std::vector<I> groups,ranks,output(std::max<std::size_t>(1,loads.size()*6)),order(std::max<std::size_t>(1,loads.size()),-1);
  std::map<std::string,I> names;for(const auto& row:loads)names.emplace(text(row,"name"),0);
  I rank=0;for(auto& name:names)name.second=rank++;
  for(const auto& row:loads){groups.insert(groups.end(),{integer(row,"calls"),integer(row,"equivalent_exclusive_running_ns"),integer(row,"wall_ns"),integer(row,"inclusive_running_ns"),integer(row,"inclusive_wall_ns"),integer(row,"leaf_calls")});ranks.push_back(names.at(text(row,"name")));}
  std::vector<double> deltas(loads.size()*2);std::array<I,8> selected{},numeric{};std::array<double,2> ratios{};
  PerfsageFunctionScope function{3,nullptr,0,nullptr,0,ranks.data(),deltas.data(),loads.size(),0,end-start,double(minimum)/1e6,0,nullptr,nullptr,groups.data()};
  PerfsageFunctionResult function_result{output.data(),order.data(),selected.data()};
  PerfsageRunningScope scope{1,&function,bounds.data(),cpus.data(),cpus.size(),freq_bounds.data(),freq_cpus.data(),freq_values.data(),freq_values.size(),freq_values.empty()?0.:1.,nullptr,0,nullptr,0,requested,states["running"].integer(),0,0,0,0};
  PerfsageRunningResult result{&function_result,numeric.data(),ratios.data()};
  if(perfsage_analyze_running_scope(&scope,&result))throw std::runtime_error("native lifecycle thread analysis rejected measured facts");
  const auto witness=perfsage::select_running_witness(scope,result,minimum,nullptr);
  V conclusion=O{{"status",witness.supported?"supported":"insufficient"},{"mechanism",witness.mechanism==0?"function_load":witness.mechanism==1?"cpu_supply":"unknown_cpu_execution"},
    {"impact_duration_ns",witness.impact},{"impact_kind",witness.mechanism==1?"estimated":"measured"}};
  if(witness.supported&&witness.mechanism==0&&selected[0]>=0) {
    const auto index=order.at(std::size_t(selected[0]));conclusion["function"]=f(loads.at(std::size_t(index)),"name");
    conclusion["function_detail"]=loads.at(std::size_t(index));
    conclusion["function_detail"]["exclusive_running_ns"]=f(loads.at(std::size_t(index)),"running_ns");
  }
  auto fallback=blocking_running_fallback(label,states["running"].integer(),minimum,
      witness.supported&&witness.mechanism<2,!fallback_allowed,!bounds.empty());
  if(!fallback.null())conclusion=std::move(fallback);
  I known=0;for(const auto& entry:states)known+=entry.second.integer();
  return O{{"thread_id",f(raw,"thread_id")},{"start_ns",start},{"end_ns",end},{"states_ns",std::move(states)},
    {"requested_ns",requested},{"unknown_ns",requested-known},{"running_conclusion",conclusion},{"frequency_coverage",ratios[0]},
    {"compute_supply_ratio",ratios[1]},{"compute_saved_ns",numeric[4]},{"work_functions",measured}};
}
V work_function_reference(const V& finding,const V& row,I tid) {
  auto source=text(finding,"source_id");
  if(source.empty())source=text(f(f(finding,"scope_identity"),"observation"),"source_id");
  if(source.empty()||f(row,"id").null())return V();
  return O{{"schema","native-work-function-ref/1"},{"source_id",source},{"thread_id",tid},
    {"field","native_frame_work_facts.functions"},{"id",f(row,"id")},
    {"parent_id",f(row,"parent_id")},{"source_lines",f(row,"source_lines")},
    {"start_ns",f(row,"start_ns")},{"end_ns",f(row,"end_ns")}};
}
void bind_saved_marker_references(const V& finding,A& markers,const ControlView& control) {
  // Typed evidence already owns Store call IDs. Preserve them through report
  // projection; a matching name or overlapping time is never a call identity.
  std::map<std::pair<I,I>,const V*> calls;
  for(const auto& row:rows(f(facts(finding),"functions"))) {
    operation_analysis::check_cancelled(control);
    if(f(row,"id").null()||f(row,"thread_id").null())continue;
    const auto inserted=calls.emplace(std::make_pair(integer(row,"thread_id"),integer(row,"id")),&row);
    if(!inserted.second)inserted.first->second=nullptr;
  }
  for(auto& marker:markers) {
    operation_analysis::check_cancelled(control);
    if(!f(marker,"source_function_ref").null()||f(marker,"source_call_id").null())continue;
    const auto at=calls.find({integer(marker,"thread_id",-1),integer(marker,"source_call_id",-1)});
    if(at==calls.end()||!at->second)continue;
    const auto ref=work_function_reference(finding,*at->second,at->first.first);
    if(ref.null()||(!f(marker,"source_id").null()&&text(marker,"source_id")!=text(ref,"source_id")))continue;
    marker["source_id"]=f(ref,"source_id");marker["source_function_ref"]=ref;
  }
}
// Direct cards keep each measured call on its owning thread. The public
// and deferred representations still carry the original flattened arrays.
template<class Visit>
void card_call_groups(const V& finding,bool render,Visit visit) {
  if(render)for(const auto& part:rows(f(finding,"frame_components")))
    visit(f(f(f(part,"finding"),"native_frame_work_facts"),"functions"),nullptr);
  const auto& contexts=rows(f(finding,"aosp_frame_context_components"));
  for(const auto& ref:rows(f(facts(finding),"_card_context_calls"))) {
    const auto* index=std::get_if<I>(&ref.data);
    const auto& part=index?contexts.at(std::size_t(*index)):ref;
    if((text(part,"thread_role")=="render")!=render)continue;
    const auto& source=index?f(f(part,"finding"),"native_frame_work_facts"):part;
    visit(f(source,"functions"),&part);
  }
}
std::vector<Slice> slices(const V &finding, bool render = false,const V* blocker_calls=nullptr) {
  std::vector<Slice> out;
  const auto tid = integer(finding, "thread_id", -1),
             start = integer(finding, "start_ns"),
             end = integer(finding, "end_ns");
  const auto append_rows=[&](const V& selected_rows,bool linked=false,const V* bound=nullptr) {
  const bool own_oh=!render&&platform(finding)=="openharmony";
  auto compute=own_oh?oh_function_compute(f(f(facts(finding),"resource_context"),"frequency_supply")):FunctionCompute(0);
  const auto measured=exclusive_calls(selected_rows,{},own_oh?&compute:nullptr);
  for (const auto &row : rows(selected_rows)) {
    if (!flag(f(row, "marker_complete"), true) ||
        perfsage::non_stack_marker(text(row, "name"),
                                   flag(f(row, "async_marker"))))
      continue;
    if (render && !linked && text(row, "association") != "vsync_linked_render_thread")
      continue;
    if (!render && !f(row, "thread_id").null() &&
        integer(row, "thread_id") != tid)
      continue;
    const bool context=text(row,"evidence_scope")=="aosp_frame_context";
    const I left=bound?integer(*bound,"start_ns"):context?integer(row,"context_start_ns",start):start;
    const I right=bound?integer(*bound,"end_ns"):context?integer(row,"context_end_ns",end):end;
    const I a = std::max(left, integer(row, "start_ns")),
            b = std::min(right, integer(row, "end_ns"));
    if (b <= a)
      continue;
    auto name = std::string(perfsage::hitrace_name(text(row, "name")));
    if (name.empty())
      continue;
    const auto &states = f(row, "states_ns");
    out.push_back({name, a, b, integer(row, "thread_id", tid),
                   integer(states, "sleep") + integer(states, "io") +
                       integer(states, "d"),{}});
    auto& saved=out.back();saved.source_id=text(finding,"source_id");
    const auto amount=measured.find(measurement_key(row));
    if(amount!=measured.end())saved.work=amount->second;
    if(saved.source_id.empty())saved.source_id=text(f(f(finding,"scope_identity"),"observation"),"source_id");
    saved.original_name=text(row,"name");
    saved.function_ref=work_function_reference(finding,row,saved.tid);
    for(const auto& interval:rows(f(f(row,"state_intervals_ns"),"running")))
      if(rows(interval).size()==2) {
        const I x=std::max(a,interval.items()[0].integer()),y=std::min(b,interval.items()[1].integer());
        if(x<y)out.back().running.emplace_back(x,y);
      }
    for(const auto* state:{"sleep","d","io"})
      for(const auto& interval:rows(f(f(row,"state_intervals_ns"),state)))
        if(rows(interval).size()==2) {
          const I x=std::max(a,interval.items()[0].integer()),y=std::min(b,interval.items()[1].integer());
          if(x<y)out.back().waiting.emplace_back(x,y);
        }
  }
  };
  const auto& work=facts(finding);
  if(!render)append_rows(blocker_calls?*blocker_calls:f(work,"functions"));
  if(f(work,"_card_context_calls").null()) {
    append_rows(f(work,render?"associated_render_functions":"associated_pre_frame_functions"));
  } else {
    // Keep the original single exclusive calculation across ALL render
    // groups, including a tail that can share parents with the callback.
    std::vector<std::pair<const V*,const V*>> groups;
    std::size_t count=0;
    card_call_groups(finding,render,[&](const V& calls,const V* context){
      if(rows(calls).empty())return;
      groups.emplace_back(&calls,context);count+=rows(calls).size();
    });
    if(groups.size()==1)append_rows(*groups.front().first,true,groups.front().second);
    else if(!groups.empty()) {
      V joined=V::array();joined.items().reserve(count);
      for(const auto& group:groups)for(const auto& fn:rows(*group.first)) {
        auto& row=joined.items().emplace_back(fn);
        if(group.second) {
          row["evidence_scope"]="aosp_frame_context";
          row["context_start_ns"]=f(*group.second,"start_ns");
          row["context_end_ns"]=f(*group.second,"end_ns");
        }
      }
      append_rows(joined,true);
    }
  }
  return out;
}
std::vector<Slice> matching(const std::vector<Slice> &value,
                            const std::string &pattern) {
  const std::regex expression(pattern, std::regex::icase);
  std::vector<Slice> out;
  for (const auto &row : value)
    if (std::regex_search(row.name, expression))
      out.push_back(row);
  return out;
}
I wall(const std::vector<Slice> &value) {
  std::vector<Span> spans;
  for (const auto &row : value)
    spans.emplace_back(row.start, row.end);
  return duration(std::move(spans));
}
A markers(const std::vector<Slice> &value, std::size_t limit = 16) {
  A out;
  for (const auto &row : value) {
    if (out.size() == limit)
      break;
    out.emplace_back(O{{"thread_id", row.tid},
                       {"name", row.name},
                       {"source_id",row.source_id},{"original_name",row.original_name},
                       {"source_function_ref",row.function_ref},
                       {"start_ns", row.start},
                       {"end_ns", row.end}});
  }
  return out;
}
struct Candidate {
  std::string id, title, family, source, detail;
  I impact = 0, measured = 0, calls = 0;
  std::string marker;
  A marks;
  A contribution_intervals;
  A component_observations{};
  std::string direction{},verification{},measurement{};
};
// Private invocation-local rows, not a persisted protocol. All Candidate
// members travel together; decoding consumes the one current cache record.
V candidate_cache_row(std::vector<Candidate>& selected) {
  A output;
  for(auto& c:selected) {
    // A new Candidate member must fail compilation here until the complete
    // cache row is updated; evidence cannot silently disappear on a spill.
    auto& [id,title,family,source,detail,impact,measured,calls,marker,marks,intervals,components,direction,verification,measurement]=c;
    output.emplace_back(A{V(std::move(id)),V(std::move(title)),V(std::move(family)),V(std::move(source)),V(std::move(detail)),
        impact,measured,calls,V(std::move(marker)),V(std::move(marks)),V(std::move(intervals)),V(std::move(components)),
        V(std::move(direction)),V(std::move(verification)),V(std::move(measurement))});
  }
  return output;
}
std::vector<Candidate> read_candidate_cache(V value) {
  std::vector<Candidate> output;
  for(auto& row:value.items()) {
    auto& a=row.items();if(a.size()!=15)throw std::logic_error("invalid private explanation candidate row");
    Candidate c;
    const auto string_at=[&](std::size_t at){return std::move(std::get<std::string>(a.at(at).data));};
    c.id=string_at(0);c.title=string_at(1);c.family=string_at(2);c.source=string_at(3);c.detail=string_at(4);
    c.impact=a[5].integer();c.measured=a[6].integer();c.calls=a[7].integer();c.marker=string_at(8);
    c.marks=std::move(std::get<A>(a[9].data));c.contribution_intervals=std::move(std::get<A>(a[10].data));
    c.component_observations=std::move(std::get<A>(a[11].data));
    c.direction=string_at(12);c.verification=string_at(13);c.measurement=string_at(14);
    output.push_back(std::move(c));
  }
  return output;
}
void annotate_candidate(V& cause,const Candidate& row) {
  O detail;
  if(!row.contribution_intervals.empty())detail["intervals"]=row.contribution_intervals;
  if(!row.component_observations.empty()) {
    if(row.id=="harmony_custom_build")cause["build_items"]=row.component_observations;
    else detail["component_observations"]=row.component_observations;
  }
  if(!detail.empty())cause["investigation_detail"]=std::move(detail);
  if(row.direction.empty())return;
  cause["optimization_direction"]=row.direction;cause["verification"]=row.verification;
  cause["impact_kind"]="measured";cause["scheduler_state"]=row.measurement;
  cause["evidence"]=text(cause,"evidence")+"；优化方向："+row.direction+"；验证："+row.verification;
  const auto commit=row.source.find("/+/"),line=row.source.rfind('#');
  V location=O{{"url",row.source},{"applicability","upstream_reference_not_vendor_build_mapping"}};
  if(commit!=std::string::npos&&line!=std::string::npos&&commit+44<line) {
    location["commit"]=row.source.substr(commit+3,40);
    location["path"]=row.source.substr(commit+44,line-commit-44);
    location["line"]=I(std::stoll(row.source.substr(line+1)));
  }
  cause["code_provenance"]=location;
  cause["code_guidance"]=O{{"status","investigation_direction"},
    {"direction",row.direction},{"verification",row.verification},
    {"implementation_locations",A{location}},{"code_change_approved",false},
    {"device_source_location_verified",false}};
}
void candidate(std::vector<Candidate> &output, const std::string &id,
               const std::string &title, const std::vector<Slice> &value, const std::string &source, const std::string &family,
               bool wait = false, std::string detail = {},
               const std::vector<Slice> *mark = nullptr) {
  const auto& selected=value;
  if(selected.empty())return;
  I impact=0;std::set<std::tuple<I,I,I,std::string>> counted;
  OhLoad load;
  const bool oh_load=!wait&&id.rfind("harmony_",0)==0;
  std::vector<Span> observed;
  for(const auto& row:selected) {
    if(counted.emplace(row.tid,row.start,row.end,row.original_name).second) {
      impact+=row.work.running;
      if(oh_load)load.add(row.original_name,row.work);
    }
    const auto& spans=wait?row.waiting:row.running;
    observed.insert(observed.end(),spans.begin(),spans.end());
  }
  if(wait)impact=duration(observed);
  if(!detail.empty())detail+="；";
  if(wait)detail+="实测阻塞等待并集";
  else {
    if(!oh_load)detail+="独占 Running；";
    detail+="含子调用 Running 并集 "+fixed(double(duration(observed))/1e6)+" ms（上下文，不叠加）";
  }
  output.push_back({id, title, family, source, detail, impact,
                    impact, I(counted.size()),
                    selected.front().name, markers(mark ? *mark : selected), {}});
  output.back().measurement=wait?"blocking_wait":"running";
  if(oh_load) {
    auto& result=output.back();
    auto [label,measurement]=load.describe(title);
    if(id=="harmony_custom_build")result.component_observations=load.builds.top();
    result.title=std::move(label);
    result.detail=measurement+"；"+result.detail;
    result.marker.clear();
  }
  if(wait)output.back().contribution_intervals=span_rows(unite(observed));
}
const std::string guide =
    "https://developer.android.com/topic/performance/measuring-performance";
const std::string trace =
    "https://source.android.com/docs/core/tests/debug/systrace";
const std::string harmony =
    "https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/"
    "performance/common-trace-using-instructions.md";
struct Rule {
  const char *id;
  const char *title;
  const char *pattern;
  const char *family;
  int platform;
  bool render, wait;
};
const Rule rules[] = {
    {"shader_compile", "Shader 编译",
     perfsage::shader_compile_pattern,
     "gpu_compile", 0, true, false},
    {"gc_pause", "GC 停顿阻塞绘帧",
     "(?:WaitForGcToComplete|SuspendAll|GC pause|StopTheWorld|WaitForGC)",
     "runtime_gc", 0, false, true},
    {"jit_compile", "JIT 编译占用关键帧",
     "(?:^|[.#: ])(?:JitCompile|CompileMethod|JIT "
     "compilation|JitCompiler)(?:\\b|[ (])",
     "runtime_compile", 0, false, false},
    {"image_decode", "图片解码",
     "(?:BitmapFactory[.#]decode(?:FileDescriptor|File|Resource|Stream|"
     "ByteArray)?|ImageDecoder[#.]decode(?:Bitmap|Drawable)|"
     "decodeFileDescriptor|decodeBitmap|SkCodec::getPixels|SkAndroidCodec::"
     "getAndroidPixels|ImageSource.*Decode|decodeImage)(?:\\b|[ (])",
     "resource_codec", 0, false, false},
    {"image_encode", "图片编码",
     "(?:Bitmap[.#]compress|Sk(?:Png|Jpeg|Webp|Avif)Encoder::Encode|"
     "encodeBitmap|encodeImage)(?:\\b|[ (])",
     "resource_codec", 0, false, false},
    {"texture_upload", "纹理上传占用关键帧",
     "(?:glTexImage2D|glTexSubImage2D|uploadTexture|UploadBitmap)", "gpu_upload", 0, true, false},
    {"memory_reclaim", "内存回收/缺页阻塞关键帧",
     "(?:direct[ "
     "_-]?reclaim|try_to_free_pages|do_try_to_free_pages|handle_mm_fault|major_"
     "page_fault)(?:\\b|[ (])",
     "memory_pressure", 0, false, false},
    {"android_monitor_wait", "Java Monitor 锁等待阻塞绘帧",
     "^(?:monitor contention|Lock contention|art::Monitor::Enter)(?:\\b|[ (])",
     "lock_wait", 1, false, true},
    {"compose_recomposition", "Compose 重组占用关键帧",
     "^(?:Compose[: ]recompose|recompose|Recomposer\\.runRecompose)(?:\\b|[ (])", "ui_layout", 1, false, false},
    {"class_loading", "类加载占用关键帧",
     "^(?:ClassLinker::FindClass|ClassLoader\\.loadClass|dex2oat)(?:\\b|[ (])",
     "class_loading", 1, false, false},
    {"android_rv_bind", "RecyclerView 列表项绑定占用关键帧",
     "^(?:RV OnBindView|RecyclerView[.#]onBindViewHolder)(?:\\b|[ (])", "list_binding", 1, false, false},
    {"android_rv_create", "视图创建/布局膨胀占用关键帧",
     "^(?:RV "
     "CreateView|RecyclerView[.#]onCreateViewHolder|LayoutInflater[.#]inflate)("
     "?:\\b|[ (])",
     "list_creation", 1, false, false},
    {"bufferqueue_wait", "BufferQueue 等待阻塞提交",
     "^(?:dequeueBuffer|queueBuffer|eglSwapBuffers)(?:\\b|[ (])", "buffer_wait", 1, true, true},
    {"harmony_page_load", "页面路由与代码加载",
     "^(?:PageRouterManager::LoadPage|JsiDeclarativeEngine::LoadPageSource)(?:"
     "\\b|[ (])",
     "page_loading", 2, false, false},
    {"harmony_rs_marshal", "渲染指令打包与发送",
     "^(?:MarshRSTransferData|SendCommands)(?:\\b|[ (])", "rs_marshal",
     2, false, false},
    {"harmony_ffrt_wait", "FFRT 任务等待阻塞关键帧",
     "^(?:ffrt(?:::|_)(?:wait|task_wait)|FFRT[: ](?:Wait|TaskWait))\\b",
     "ffrt_wait", 2, false, true},
};
const std::string ANDROID_TRAVERSAL =
    "^(?:performTraversals|performMeasure|performLayout|ViewRootImpl[.#]"
    "performTraversals)(?:\\b|[ (])";
const std::string ANDROID_DIRTY =
    "^(?:requestLayout|invalidate|scheduleTraversals)(?:\\b|[ (])";
const std::string OH_DIRTY_FLUSH = "^FlushDirtyNodeUpdate(?:\\b|[ (])";
const std::string OH_DIRTY_WORK =
    "^(?:CustomNodeUpdate|AddDirty(?:Layout|Render|Custom|Property)Node)(?:\\b|"
    "[ (:\\[])";
const std::string OH_LAYOUT = "^FlushLayoutTask(?:\\b|[ (])";
const std::string OH_CUSTOM_BUILD = "^CustomNode:BuildItem(?:\\b|[ (:\\[])";
const std::string OH_TEXT = "^TextLayoutAlgorithm::MeasureContent(?:\\b|\\[)";
const std::string OH_LAZY = "^(?:Builder:BuildLazyItem|ListLayoutAlgorithm::"
                            "MeasureListItem)(?:\\b|[ (:\\[])";
const std::string OH_RUNNING_ANIMATION =
    "^RunningCustomAnimation\\s+num:\\[([1-9]\\d*)\\]";
const std::string OH_ANIMATE = "^(?:Animate|FlushAnimation)(?:\\b|[ (])";
const std::string OH_ACQUIRE =
    "^(?:AcquireBuffer|WaitFence|WaitForFence)(?:\\b|[ (])";
const std::string IMAGE_FILE = "(?<![\\w])([^\\s;={},<>\"\\']+\\.(?:png|jpe?g|"
                               "webp|gif|bmp|heic|heif|avif))(?![\\w])";

const std::map<std::string, std::string> blocker_labels = {
    {"shader_compile", "Shader 编译"},
    {"gc_pause", "GC 停顿"},
    {"jit_compile", "JIT 编译"},
    {"image_decode", "图片解码"},
    {"image_encode", "图片编码"},
    {"texture_upload", "纹理上传"},
    {"memory_reclaim", "内存回收/缺页"},
    {"android_repeated_traversal", "重复布局遍历"},
    {"compose_recomposition", "Compose 重组"},
    {"class_loading", "类加载"},
    {"bufferqueue_wait", "BufferQueue 等待"},
    {"harmony_dirty_layout", "脏节点刷新及布局"},
    {"harmony_text_measure", "文本测量"},
    {"harmony_lazy_build", "列表项构建/测量"},
    {"harmony_custom_build", "自定义组件构建"},
    {"harmony_rs_marshal", "渲染指令打包/发送"},
    {"harmony_animation", "动画计算"},
    {"harmony_buffer_wait", "Buffer/Fence 等待"},
    {"harmony_ffrt_wait", "FFRT 任务等待"},
    {"android_monitor_wait", "Java Monitor 锁等待"},
    {"android_rv_bind", "RecyclerView 列表项绑定"},
    {"android_rv_create", "视图创建/布局膨胀"},
    {"harmony_page_load", "页面路由/代码加载"}};

// CPU and waiting are separate witnesses; neither wall time nor parallel
// thread time is assigned to a concrete mechanism. Keep existing first-root
// rules untouched and let the common merger/admission apply to these additions.
  using W=perfsage::aosp::Work;
  struct Definition {
    W kind;const char* id;const char* title;const char* source;
    const char* direction;const char* boundary;bool wait=false,render_only=false;
  };
  static const Definition aosp_definitions[]={
    {W::image_decode,"image_decode","图片解码","libs/hwui/jni/ImageDecoder.cpp#258",
      "复用已解码资源，按实际显示尺寸解码；非首屏必需的解码移出关键路径，并核对像素格式和后处理成本",
      "包含分配和后处理，仅解释点位内实测 CPU，不等于纯 codec 时间或已确认图片文件"},
    {W::bitmap_transfer,"texture_upload","纹理上传占用关键帧","libs/hwui/HardwareBitmapUploader.cpp#188",
      "复用硬件 Bitmap，避免每帧重复创建和 CPU 到 gralloc 的传输；核对实际尺寸及上传线程依赖",
      "此点包含跨线程同步；仅计算当前线程 Running，不把等待或整段墙钟视为 GPU 上传执行"},
    {W::readback,"graphics_readback_cpu","图形读回占用关键帧","libs/hwui/Readback.cpp#58",
      "避免在关键帧同步读取渲染结果，复用读回结果或延后非关键截图；核对拷贝区域及频率",
      "仅计读回调用的 Running，不能从调用名认定成功、GPU 慢或对应某个可见 Surface"},
    {W::readback,"graphics_readback_wait","图形读回同步等待","libs/hwui/renderthread/RenderProxy.cpp#475",
      "将非必要的同步读回移出交互或首屏关键路径；沿 RenderThread 实际任务查 CPU、调度及依赖等待",
      "仅计 RenderProxy 同步调用内的阻塞，不将此等待称为 GPU 执行时间",true},
    {W::readback_fence,"graphics_readback_fence_wait","图形读回等待源 Buffer","libs/hwui/Readback.cpp#93",
      "检查读回需求与源 Buffer 就绪时机，延后非关键读回；取得同一源 Fence 后再判断具体生产或 GPU 原因",
      "必须处于同线程 copySurfaceInto 内；可能超时或源 Fence 无效，不证明 GPU 高负载或读回成功",true,true},
    {W::gpu_completion,"gpu_completion_wait","强制等待 GPU 完成","libs/hwui/renderthread/EglManager.cpp#621",
      "检查 HWUI waitForGpuCompletion 调试配置是否开启；关闭非必要强制同步后对照同工作量与实际呈现",
      "GLES 等待 EGL fence，Vulkan 分支等待设备 idle；只量阻塞，不将其当 GPU 执行耗时或某个 shader 的成本",true,true},
    {W::text_layout,"text_layout","文本排版占用关键帧","core/java/android/text/StaticLayout.java#734",
      "复用内容与宽度不变的文本布局，减少关键帧文本重建；检查长文本、样式和排版参数变化",
      "仅表示 StaticLayout 构建或动态布局生成，不能据此归因为字体下载、字形光栅化或 IO"},
    {W::rv_prefetch,"android_rv_prefetch","列表预取占用关键帧","androidx:recyclerview/recyclerview/src/main/java/androidx/recyclerview/widget/GapWorker.java#284",
      "检查同线程预取中的创建和绑定，减少非必要数据更新并复用 ViewHolder；forced 标签不能单独作为关闭预取的依据",
      "只解释本次预取 Running，不推定预取失败、缓存未命中或后续帧已使用这些条目"},
    {W::compose_layout,"compose_layout","Compose 测量布局占用关键帧","androidx:compose/ui/ui/src/androidMain/kotlin/androidx/compose/ui/platform/AndroidComposeView.android.kt#1523",
      "核对导致重新测量的约束和布局阶段状态读取，复用不变约束；比较同内容更新的测量布局 CPU",
      "含定位及互操作回调，不能从阶段名推定重组、重复测量或具体状态触发"},
    {W::context_creation,"graphics_context_creation","图形上下文创建占用关键帧","libs/hwui/renderthread/EglManager.cpp#112",
      "核对首次初始化或上下文重建来源，避免关键交互期间反复销毁和创建 EGLContext；预热须比较启动及内存成本",
      "仅计当前任务的 EGLContext 创建 Running，不把驱动等待或邻近其他线程创建归入本帧",false,true},
    {W::skia_capture,"graphics_capture","绘制调试捕获占用关键帧","libs/hwui/pipeline/skia/SkiaPipeline.cpp#303",
      "检查 SKP 调试捕获配置及回调；性能测量关闭非必要捕获，避免关键帧序列化和图片编码",
      "该点在 CaptureMode 非 None 后发出；仅量当前线程 CPU，不计算异步保存或后台线程的全部成本",false,true},
    {W::input_handler,"input_input_handler","输入事件处理耗时","core/java/android/view/ViewRootImpl.java#10500",
      "沿该事件 ID 的实际回调定位输入处理 CPU，将非必要的解析、布局更新和 IO 移出输入关键路径",
      "只计同步 B/E 内实测 Running；事件时间不是排队起点，异步 deliverInputEvent 不能当调用栈或已确认输入到呈现延迟"},
    {W::shader_cache,"shader_cache_cpu","Shader 缓存处理占用关键帧","libs/hwui/pipeline/skia/ShaderCache.cpp#107",
      "区分缓存初始化、查找、存储和落盘，核对缓存重建与数据规模；复用有效缓存，不因阶段名直接清空缓存",
      "只量缓存操作 CPU，锁与 IO 另按状态证据分析；load 可未命中或提前返回，store 不证明本帧发生 Shader 编译"}
  };
void aosp_work_candidates(std::vector<Candidate>& out,const std::vector<Slice>& path,
                          const std::vector<Slice>& render,const V& finding) {
  std::set<I> render_tids;
  if(text(facts(finding),"thread_name")=="RenderThread")render_tids.insert(integer(finding,"thread_id"));
  for(const auto& row:render)render_tids.insert(row.tid);
  const auto renderer=[&](I tid) {return render_tids.count(tid)!=0;};
  for(const auto& spec:aosp_definitions) {
    std::map<I,std::vector<Slice>> selected;
    for(const auto& row:path) {
      if(perfsage::aosp::work(row.name)!=spec.kind||(spec.render_only&&!renderer(row.tid)))continue;
      if(spec.kind==W::readback) {
        const bool proxy=perfsage::aosp::prefix(row.name,"RenderProxy#");
        if(spec.wait?!proxy:(!proxy&&!renderer(row.tid)))continue;
      }
      if(spec.kind==W::readback_fence&&!std::any_of(path.begin(),path.end(),[&](const auto& parent){
          return parent.tid==row.tid&&parent.name=="copySurfaceInto"&&
            parent.start<=row.start&&parent.end>=row.end;}))continue;
      selected[row.tid].push_back(row);
    }
    for(const auto& entry:selected) {
      std::vector<Span> intervals;
      for(const auto& row:entry.second) {
        const auto& spans=spec.wait?row.waiting:row.running;
        intervals.insert(intervals.end(),spans.begin(),spans.end());
      }
      intervals=unite(std::move(intervals));const I measured=duration(intervals);
      if(!measured)continue;
      std::string location=spec.source;
      const bool androidx=perfsage::aosp::prefix(location,"androidx:");
      if(androidx)location.erase(0,9);
      const std::string source=(androidx?
          "https://android.googlesource.com/platform/frameworks/support/+/edd8bafb328feda384a1048242a66d77f12b6699/":
          "https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/")+location;
      candidate(out,spec.id,spec.title,entry.second,source,spec.id,spec.wait);
      auto& result=out.back();result.detail+="；"+std::string(spec.boundary);
      result.direction=spec.direction;result.measurement=spec.wait?"blocking_wait":"running";
      result.verification="按同操作、同内容和同尺寸比较该机制实测贡献及实际呈现；嵌套区间去重，不能与父调用或另一线程墙钟相加";
    }
  }
}
std::vector<Candidate> candidates(const V &finding, bool blockers = true,
                                  bool common = false,const V* blocker_calls=nullptr) {
  if(!f(finding,"completed_comparison_facts").null()) {
    const auto& saved=f(finding,"completed_comparison_facts");
    if(text(saved,"schema")!="completed-comparison-facts/1")
      throw std::invalid_argument("invalid completed comparison facts");
    std::vector<Candidate> restored;
    for(const auto& row:rows(f(saved,"rows"))) {
      Candidate candidate;candidate.id=text(row,"id");candidate.impact=integer(row,"impact_ns");
      if(candidate.id.empty()||candidate.impact<0)throw std::invalid_argument("invalid completed comparison measurement");
      restored.push_back(std::move(candidate));
    }
    return restored;
  }
  const auto kind = platform(finding);
  if (kind.empty() && !common)
    return {};
  auto own = slices(finding,false,blocker_calls), render = slices(finding, true);
  auto path = own;
  path.insert(path.end(), render.begin(), render.end());
  std::vector<Candidate> out;
  if(kind=="android")aosp_work_candidates(out,path,render,finding);
  for (const auto &rule : rules) {
    if ((rule.platform == 1 && kind != "android") ||
        (rule.platform == 2 && kind != "openharmony"))
      continue;
    auto selected = matching(rule.render ? path : own, rule.pattern);
    // Reviewed source spellings own their measured CPU witness. In particular,
    // the legacy decodeBitmap suffix must not re-add the same native decoder
    // as wall time after the typed rule excluded Sleep/D/IO.
    if(kind=="android"&&std::string(rule.id)=="image_decode")
      selected.erase(std::remove_if(selected.begin(),selected.end(),[](const auto& row){
        return perfsage::aosp::work(row.name)==perfsage::aosp::Work::image_decode;
      }),selected.end());
    if(kind=="android"&&(std::string(rule.id)=="compose_recomposition"||
        std::string(rule.id)=="android_rv_bind"||std::string(rule.id)=="android_rv_create")) {
      for(const auto& row:own) {
        const auto phase=perfsage::aosp::phase(row.name);
        const bool matches=std::string(rule.id)=="compose_recomposition"?
            phase==perfsage::aosp::Phase::compose_recompose:
            std::string(rule.id)=="android_rv_bind"?phase==perfsage::aosp::Phase::rv_bind:
            phase==perfsage::aosp::Phase::rv_create||phase==perfsage::aosp::Phase::inflate;
        if(!matches)continue;
        if(std::none_of(selected.begin(),selected.end(),[&](const auto& other){
            return other.tid==row.tid&&other.start==row.start&&other.end==row.end&&other.name==row.name;}))
          selected.push_back(row);
      }
    }
    std::string source = rule.platform == 2 ? harmony : guide;
    const std::string id = rule.id;
    if (id == "shader_compile")
      source = "https://developer.android.com/games/engines/unity/"
               "unity-reduce-memory";
    else if (id == "texture_upload" || id == "bufferqueue_wait")
      source = trace;
    else if (id == "android_rv_bind" || id == "android_rv_create")
      source = "https://developer.android.com/topic/performance/vitals/render";
    else if (id == "harmony_ffrt_wait")
      source = "https://github.com/openharmony/docs/blob/master/en/"
               "application-dev/dfx/hitrace.md";
    std::map<I,std::vector<Slice>> by_thread;
    for(const auto& row:selected)by_thread[row.tid].push_back(row);
    for(const auto& entry:by_thread) {
    const auto& selected=entry.second;
    candidate(out, rule.id, rule.title, selected, source,
              rule.family, rule.wait);
    if (!out.empty() && out.back().id == rule.id &&
        (std::string(rule.id) == "image_decode" ||
         std::string(rule.id) == "image_encode")) {
      std::vector<std::string> names;
      for (const auto &decode : selected)
        for (const auto &row : own)
          if (row.tid == decode.tid && row.start < decode.end &&
              row.end > decode.start) {
              if(auto name=frame_image_name(row.name);!name.empty()) {
              if (std::find(names.begin(), names.end(), name) == names.end())
                names.push_back(name);
            }
          }
      if (!names.empty()) {
        auto &item = out.back();
        item.detail = "已识别图片 " + std::to_string(names.size()) + " 个：";
        for (std::size_t i = 0; i < std::min<std::size_t>(5, names.size());
             ++i) {
          if (i)
            item.detail += "、";
          item.detail += names[i];
        }
        item.marks = markers(selected, 8);
      }
    }
    }
  }
  if (kind == "android") {
    auto traversals = matching(own, ANDROID_TRAVERSAL),
         triggers = matching(own, ANDROID_DIRTY);
    if ((!triggers.empty() || traversals.size() > 1) && !traversals.empty()) {
      auto marks = triggers;
      marks.insert(marks.end(), traversals.begin(), traversals.end());
      candidate(out, "android_repeated_traversal",
                traversals.size() > 1 ? "布局请求触发重复遍历"
                                      : "布局请求引发长时间遍历",
                traversals, guide, "ui_layout", false,
                std::to_string(triggers.size()) + " 次布局触发打点", &marks);
    }
    // Repeated callbacks must belong to the same unambiguous application
    // frame. A window containing normal callbacks in several frames is not
    // repeated layout; nested measure/layout is not a second callback either.
    std::map<std::size_t,std::vector<Slice>> by_frame;
    for(const auto& row:own)if(row.name=="traversal") {
      std::size_t owner=0,count=0;
      for(std::size_t i=0;i<own.size();++i) {
        const auto& app=own[i];
        if(app.tid==row.tid&&app.start<=row.start&&app.end>=row.end&&
            perfsage::analysis::application_frame_identity(app.name)>=0) {
          owner=i;++count;
        }
      }
      if(count==1)by_frame[owner].push_back(row);
    }
    std::vector<Slice> passes;
    for(auto& entry:by_frame) {
      auto& actual=entry.second;
      std::sort(actual.begin(),actual.end(),[](const auto& a,const auto& b){
        return a.start!=b.start?a.start<b.start:a.end>b.end;});
      std::vector<Slice> independent;
      for(const auto& row:actual) {
        if(!independent.empty()&&row.start<independent.back().end)continue;
        independent.push_back(row);
      }
      if(independent.size()>1)passes.insert(passes.end(),independent.begin(),independent.end());
    }
    if(passes.size()>1) {
      std::vector<Span> spans;
      for(const auto& row:passes)spans.insert(spans.end(),row.running.begin(),row.running.end());
      spans=unite(spans);const I work=duration(spans);
      if(work>0) {
        candidate(out,"android_repeated_traversal","重复遍历占用关键帧",passes,guide,"ui_layout");
        out.back().detail+="；独立 traversal 回调；嵌套 measure/layout 不计重复遍历";
      }
    }
  } else if (kind == "openharmony") {
    auto flush = matching(own, OH_DIRTY_FLUSH),
         dirty = matching(own, OH_DIRTY_WORK),
         layouts = matching(own, OH_LAYOUT),
         custom = matching(own, OH_CUSTOM_BUILD);
    bool ordered = false;
    if (!flush.empty() && !dirty.empty())
      for (const auto &mark : dirty)
        for (const auto &layout : layouts)
          ordered = ordered || mark.start <= layout.start;
    // A long layout marker can be mostly Sleep/IO. Only measured execution
    // on the analysed thread is layout work; missing coverage is not wall time.
    std::vector<Span> layout_spans, running_spans;
    for (const auto &layout : layouts)
      layout_spans.emplace_back(layout.start, layout.end);
    for (const auto &run : rows(f(f(facts(finding), "resource_context"),
                                  "target_running_intervals")))
      if (integer(run, "thread_id", -1) == integer(finding, "thread_id", -2))
        running_spans.emplace_back(integer(run, "start_ns"),
                                   integer(run, "end_ns"));
    const auto layout_running = intersect(unite(layout_spans), unite(running_spans));
    const I layout_work = duration(layout_running);
    if (ordered && layout_work > 0) {
      std::vector<std::string> nodes;
      const std::regex node(R"(\bname:([^,\s\]]+))");
      for (const auto &row : dirty) {
        std::smatch match;
        if (std::regex_search(row.name, match, node) &&
            std::find(nodes.begin(), nodes.end(), match[1].str()) ==
                nodes.end())
          nodes.push_back(match[1].str());
      }
      const std::string title="脏节点刷新后的布局";
      std::string detail =
          std::to_string(dirty.size()) + " 次实际组件更新/标脏；布局实际Running " +
          fixed(double(layout_work) / 1e6) + " ms（排除等待）";
      if(!nodes.empty()) {
        detail+="；不同组件标记名 "+std::to_string(nodes.size())+" 个：";
        for(std::size_t i=0;i<nodes.size();++i){if(i)detail+="、";detail+=nodes[i];}
        detail+="（不是节点实例数量）";
      }
      if (!custom.empty())
        detail += "；自定义组件构建 " + std::to_string(custom.size()) +
                  " 次、" + fixed(double(wall(custom)) / 1e6) +
                  " ms（包含于布局）";
      auto marks = flush;
      marks.insert(marks.end(), dirty.begin(), dirty.end());
      marks.insert(marks.end(), layouts.begin(), layouts.end());
      candidate(out, "harmony_dirty_layout", title, layouts,
                "https://gitee.com/openharmony/arkui_ace_engine/blob/"
                "d894d724f800e970f54073c13b20d0bd299854ee/frameworks/core/"
                "pipeline_ng/pipeline_context.cpp",
                "ui_layout", false, detail, &marks);
      const std::regex marker_id(R"(\bid:([^,\s\]]+))");
      for(const auto& row:dirty) {
        std::smatch match,id;if(!std::regex_search(row.name,match,node))continue;
        const bool has_id=std::regex_search(row.name,id,marker_id);
        out.back().component_observations.emplace_back(O{{"name",match[1].str()},
            {"marker_instance_id",has_id?V(id[1].str()):V()},{"identity_scope","recorded_marker_local_id"},
            {"source_id",row.source_id},{"thread_id",row.tid},{"start_ns",row.start},{"end_ns",row.end},
            {"source_function_ref",row.function_ref}});
      }
    }
    for (const auto &definition :
         std::vector<std::tuple<std::string, std::string, std::string>>{
             {"harmony_text_measure", "文本内容测量", OH_TEXT},
             {"harmony_lazy_build", "列表项构建与测量", OH_LAZY},
             {"harmony_custom_build", "自定义组件构建",
              OH_CUSTOM_BUILD}}) {
      auto selected = matching(own, std::get<2>(definition));
      if (!selected.empty())
        candidate(out, std::get<0>(definition), std::get<1>(definition),
                  selected, harmony, "ui_layout");
    }
    if (!matching(own, OH_RUNNING_ANIMATION).empty())
      candidate(out, "harmony_animation", "UI动画计算",
                matching(own, OH_ANIMATE), harmony, "animation");
    if (std::any_of(own.begin(), own.end(), [](const Slice &row) {
          return row.name.find("RSMainThread::") != std::string::npos;
        }))
      candidate(out, "harmony_buffer_wait", "Buffer/Fence 等待阻塞合成",
                matching(own, OH_ACQUIRE), harmony, "buffer_wait",
                true);

  }
  std::map<std::string, std::vector<Slice>> interrupts;
  std::map<std::string, I> overlaps;
  for (const auto &row :
       rows(f(f(facts(finding), "resource_context"), "interrupt_intervals"))) {
    I a = std::max(integer(finding, "start_ns"), integer(row, "start_ns")),
      b = std::min(integer(finding, "end_ns"), integer(row, "end_ns")),
      overlap = integer(row, "target_running_overlap_ns");
    if (b > a && overlap > 0) {
      auto vector = text(row, "vector");
      if (vector.empty())
        vector = text(row, "family");
      if (vector.empty())
        vector = "unknown";
      interrupts[vector].push_back(
          {"IRQ " + vector, a, b, integer(finding, "thread_id"), 0, {}});
      overlaps[vector] += overlap;
    }
  }
  for (const auto &entry : interrupts)
    if (overlaps[entry.first] > 0) {
      candidate(out, "kernel_irq_" + entry.first,
                "IRQ " + entry.first + " 占用关键线程所在 CPU", entry.second, trace, "kernel_irq");
      if (!out.empty() && out.back().id == "kernel_irq_" + entry.first)
        {out.back().measured = out.back().impact = overlaps[entry.first];out.back().measurement="interrupt_overlap";}
    }
  if (blockers) {
    const auto &raw = facts(finding);
    // Only the measured calls enter blocker marker matching. Do not clone
    // its result graph or inherit the worker's independent resource context.
    const auto append_blocker=[&](const V& blocker,const V& functions) {
      const I contribution = integer(blocker, "contribution_ns");
      if (contribution <= 0 || rows(functions).empty())return;
      V child = O{{"scope", f(finding, "scope")},
                  {"thread_id", f(blocker, "thread_id")},
                  {"start_ns", f(finding, "start_ns")},
                  {"end_ns", f(finding, "end_ns")}};
      auto name = normalized_thread(text(blocker, "thread_name"));
      if (name.empty())
        name = "阻塞线程";
      auto measured=candidates(child,false,false,&functions);
      for (auto& row : measured) {
        row.impact = std::min(row.impact, contribution);
        // UI and RenderThread shader work belongs to the same mechanism.
        // Keep the causal thread and wakeup contribution in evidence only.
        const bool shader = row.id == "shader_compile";
        const auto label = blocker_labels.find(row.id);
        if (!shader) row.title =
            name + " 线程的" +
            (label == blocker_labels.end() ? row.title : label->second) +
            "延迟主线程唤醒";
        row.detail += (row.detail.empty() ? "" : "；") +
                      (shader ? name + " 线程；" : std::string()) +
                      "唤醒链阻塞贡献 " +
                      fixed(double(contribution) / 1e6) + " ms";
        if (!shader) {
          row.family = "blocker_" + row.family;
          row.id = "blocker_" + row.id;
        }
        out.push_back(std::move(row));
      }
    };
    const auto& dependencies=f(raw,"causal_dependency_functions");
    if(dependencies.null()) {
      const auto& top=f(sleep_facts(finding),"top_blocker");
      append_blocker(top,f(f(top,"result"),"functions"));
    } else for(const auto& blocker:rows(dependencies))
      append_blocker(blocker,f(blocker,"functions"));
  }
  return out;
}

A span_rows(const std::vector<Span> &spans) {
  A out;
  for (auto span : spans)
    out.emplace_back(O{{"start_ns", span.first}, {"end_ns", span.second}});
  return out;
}
std::vector<Span> intersect(const std::vector<Span> &left,
                            const std::vector<Span> &right) {
  std::vector<Span> out;
  for (auto a : left)
    for (auto b : right)
      if (std::min(a.second, b.second) > std::max(a.first, b.first))
        out.emplace_back(std::max(a.first, b.first),
                         std::min(a.second, b.second));
  return unite(std::move(out));
}
struct Estimate {
  I saved = 0, covered = 0, total = 0;
  A spans;
};
Estimate savings(const A &runs, const A &points, double reference, I start,
                 I end, double binding = -1) {
  Estimate result;
  if (!std::isfinite(reference) || reference <= 0)
    return result;
  double sum = 0;
  for (const auto &run : runs) {
    I a = std::max(start, integer(run, "start_ns")),
      b = std::min(end, integer(run, "end_ns"));
    if (b <= a)
      continue;
    result.total += b - a;
    for (const auto &point : points) {
      if (f(point, "cpu").json() != f(run, "cpu").json())
        continue;
      I left = std::max(a, integer(point, "start_ns")),
        right = std::min(b, integer(point, "end_ns"));
      double frequency = real(f(point, "frequency"));
      if (right <= left || !std::isfinite(frequency) || frequency <= 0 ||
          (binding > 0 &&
           (frequency < binding * .98 || frequency > binding * 1.02)))
        continue;
      result.covered += right - left;
      double gain =
          double(right - left) * (1 - std::min(1., frequency / reference));
      sum += gain;
      if (gain > 0)
        result.spans.emplace_back(
            O{{"start_ns", left}, {"end_ns", right}, {"cpu", f(run, "cpu")}});
    }
  }
  result.saved = I(sum/1000)*1000;
  return result;
}
A frequency_causes(const V &finding, const V &policy) {
  A out;
  if(text(f(finding,"frame_analysis"),"schema")=="frame-work-analysis/1"||
      text(finding,"decision_scope")=="frame_participant_measurement")return out;
  const auto &supply=f(f(facts(finding), "resource_context"), "frequency_supply");
  if(text(supply,"schema")!="cpu-frequency-supply/1")return out;
  const I minimum=std::max<I>(1,I(real(f(policy,"explanation_min_duration_ms"),1)*1e6));
  for(const auto* kind:{"limit","ramp"}) {
    const bool limit=std::string(kind)=="limit";
    const auto amount=integer(supply,limit?"limit_saved_ns":"ramp_saved_ns");
    const bool estimated=amount>=minimum;
    if(!estimated&&(!limit||integer(supply,"active_limit_overlap_ns")<minimum))continue;
    const auto& intervals=f(supply,limit?(estimated?"limit_intervals":"active_limit_intervals"):"ramp_intervals");
    const auto& segments=rows(intervals);
    auto origin=limit&&!segments.empty()?text(segments.front(),"limit_origin"):std::string();
    if(!origin.empty()&&!std::all_of(segments.begin(),segments.end(),
        [&](const auto& row){return text(row,"limit_origin")==origin;}))origin.clear();
    V detail=O{{"status",estimated?"estimated":"unavailable"},{"saved_ns",estimated?V(amount):V()},
      {"frequency_supply_schema",f(supply,"schema")},
      {"minimum_impact_ns",minimum},
      {"frequency_total_saved_ns",f(supply,"saved_ns")},
      {"covered_running_ns",f(supply,"covered_running_ns")},
      {"total_running_ns",f(supply,"total_running_ns")},
      {"coverage_ratio",f(supply,"coverage_ratio")},
      {"domains",f(supply,"domains")},{"model","linear_frequency_scaling"},
      {"intervals",intervals},
      {"active_limit_overlap_ns",limit?f(supply,"active_limit_overlap_ns"):V()},
      {"optimization_benefit_ms",estimated?V(double(amount)/1e6):V()},
      {"attribution",f(supply,"attribution")},
      {"limit_origin",limit?V(origin.empty()?"unknown":origin):V()},
      {"assumptions","同等工作量、按所属调频域线性折算；不估算跨域迁移、IPC或缓存收益；缺频点不折算"}};
    const std::string title=limit?"限频":"提频慢";
    if(limit&&!f(supply,"limit_context").null())detail["limit_context"]=f(supply,"limit_context");
    out.emplace_back(O{{"root_cause",title},
      {"root_cause_id",limit?"resource_frequency_cap":"frequency_ramp_delay"},
      {"source","deterministic_explanation"},{"supplementary",true},
      {"status",estimated?"supported":"candidate"},{"causal_claim",estimated},
      {"impact_group","cpu_frequency_supply"},{"impact_is_additive",false},
      {"thread_id",f(finding,"thread_id")},{"start_ns",f(finding,"start_ns")},{"end_ns",f(finding,"end_ns")},
      {"trace_markers",A{}},{"semantic_tracks",A{}},{"impact_duration_ms",estimated?double(amount)/1e6:0.},
      {"investigation_detail",detail},
      {"evidence",estimated?title+"；影响时长（估算） "+fixed(double(amount)/1e6)+
        " ms；仅计所属调频域中有证据的Running；已包含在频率总影响中，与供给不足不可相加":
        title+"；限制覆盖Running，但缺少达到上限的执行证据，收益未确认；覆盖时长不等于收益"}});
    if(text(f(finding,"primary_conclusion"),"mechanism")=="cpu_supply")
      out.back()["explanation_of_primary"]="cpu_supply";
  }
  return out;
}
A affinity_capacity_causes(const V &finding, const V &policy) {
  constexpr auto mechanism = "cpu_affinity_capacity_limit";
  if (excluded(finding, mechanism))
    return {};
  const auto &context = f(facts(finding), "resource_context");
  const auto &placements = rows(f(context, "constraint_running_placements"));
  const auto &captured_topology = f(context, "cpu_capacity_topology");
  const bool ranked = captured_topology.null();
  const auto &topology = ranked ? f(f(context, "frequency_supply"), "cpu_capacity_topology") : captured_topology;
  const auto *capacity_field = ranked ? "capacity_rank" : "capacity";
  const auto *cpus = std::get_if<O>(&topology.data);
  if (placements.empty() || !cpus)
    return {};

  std::vector<Span> spans;
  A evidence, marks;
  std::size_t matched = 0;
  const I tid = integer(finding, "thread_id");
  for (const auto &placement : placements) {
    const auto &allowed = rows(f(f(placement, "next_info"), "allowed_cpus"));
    const I cpu = integer(placement, "cpu");
    I allowed_max = 0, running_capacity = 0;
    bool complete = !allowed.empty();
    for (const auto &candidate : allowed) {
      const I id = candidate.integer();
      const auto key = std::to_string(id);
      const I capacity = integer(f(topology, key.c_str()), capacity_field);
      if (capacity <= 0) {
        complete = false;
        break;
      }
      allowed_max = std::max(allowed_max, capacity);
      if (id == cpu)
        running_capacity = capacity;
    }
    if (!complete || !running_capacity)
      continue;
    A excluded_higher;
    for (const auto &entry : *cpus)
      if (integer(entry.second, capacity_field) > allowed_max)
        excluded_higher.push_back(entry.second);
    if (excluded_higher.empty())
      continue;

    const I start = integer(placement, "start_ns"), end = integer(placement, "end_ns");
    spans.emplace_back(start, end);
    if (matched++ >= 16)
      continue;
    auto witness = placement;
    witness[ranked ? "actual_cpu_capacity_rank" : "actual_cpu_capacity"] = running_capacity;
    witness[ranked ? "allowed_max_capacity_rank" : "allowed_max_capacity"] = allowed_max;
    witness["excluded_higher_capacity_cpus"] = std::move(excluded_higher);
    evidence.push_back(std::move(witness));
    marks.emplace_back(O{{"thread_id",tid},{"name","Running"},{"marker_type","state"},
                         {"start_ns",start},{"end_ns",end}});
  }
  spans = unite(std::move(spans));
  const I observed = duration(spans);
  if (observed < threshold(finding, policy))
    return {};
  return {O{{"root_cause_id",mechanism},{"root_cause","CPU亲和限制下的低容量核运行"},
            {"source","deterministic_explanation"},{"supplementary",true},{"thread_id",tid},
            {"start_ns",f(finding,"start_ns")},{"end_ns",f(finding,"end_ns")},
            {"impact_duration_ns",observed},{"impact_duration_ms",double(observed)/1e6},
            {"scheduler_state","running"},{"impact_is_additive",false},
            {"measurement_basis","running_with_capacity_restricted_switch_in"},
            {"evidence","目标线程切入时的亲和掩码排除了所有已证实容量高于允许核上限的 CPU。"
                        "关联 Running 时长 "+fixed(double(observed)/1e6)+" ms。"},
            {"investigation_detail",O{{"placements",std::move(evidence)},{"placements_truncated",matched>16},
                {"intervals",span_rows(spans)},{"cpu_capacity_topology",topology},
                {"topology_basis",ranked?"source_approved_cpu_index_order":"captured_cpu_capacity"},
                {"causal_limit","切入亲和性证明当次可选核受限，实际运行时长不代表更换 CPU 后的收益。"}}},
            {"trace_markers",std::move(marks)}}};
}

A higher_capacity_causes(const V &finding, const V &policy, bool local_observations=false) {
  const auto &context = f(facts(finding), "resource_context");
  const auto &observations = f(context, "constraint_higher_capacity");
  if (observations.null())
    return {};
  const auto &captured = f(context, "cpu_capacity_topology");
  const auto &estimated = f(context, "constraint_estimated_capacity_topology");
  const auto &topology = !estimated.null() ? estimated : captured.null()
      ? f(f(context, "frequency_supply"), "cpu_capacity_topology") : captured;
  const char *topology_basis = !estimated.null() ? "trace_observed_frequency_estimate" :
      captured.null() ? "source_approved_cpu_index_order" : "captured_cpu_capacity";
  const I tid = integer(finding, "thread_id");
  A out;
  for (bool idle : {true, false}) {
    const auto *mechanism = idle ? "cpu_not_migrated_to_higher_capacity" : "cpu_higher_capacity_occupied";
    const auto &observation = f(observations, idle ? "idle" : "occupied");
    if (observation.null() || excluded(finding, mechanism))
      continue;
    const auto spans = intervals(f(observation, "intervals"));
    const I observed = duration(spans);
    const I impact = integer(observation, "estimated_saved_ns");
    if (impact <= 0 || (!local_observations && impact < threshold(finding, policy)))
      continue;
    A marks;
    for (const auto &[start, end] : spans) {
      if (marks.size() == 16)
        break;
      marks.emplace_back(O{{"thread_id",tid},{"name","Running"},{"marker_type","state"},
                           {"start_ns",start},{"end_ns",end}});
    }
    const auto cpu_list = [](const A &cpus) {
      std::string result = "CPU ";
      for (std::size_t i = 0; i < cpus.size(); ++i) {
        if (i) result += "、";
        result += std::to_string(cpus[i].integer());
      }
      return result;
    };
    const auto &witnesses = f(observation, "witnesses");
    std::string details;
    std::set<std::string> seen;
    for (const auto &witness : rows(witnesses)) {
      const auto &allowed = rows(f(f(witness, "next_info"), "allowed_cpus"));
      const auto &higher = rows(f(witness, "allowed_higher_capacity_cpus"));
      std::string line = "next_info 允许 " + cpu_list(allowed) + "，实际运行在 CPU " +
          std::to_string(integer(witness, "cpu")) + "，高算力候选核为 " + cpu_list(higher) + "。";
      if (idle) {
        line += "CPU " + std::to_string(integer(f(witness, "idle_cpu"), "cpu")) + " 处于 idle。";
        line += "当前核算力约为该空闲核的 " + fixed(real(f(witness,"relative_compute"))*100) + "%。";
      } else if (f(observation,"top_occupants_by_cpu").null()) {
        for (const auto &occupant : rows(f(witness, "occupied_cpus"))) {
          line += "CPU " + std::to_string(integer(occupant, "cpu")) + " 由 TID " +
              std::to_string(integer(occupant, "thread_id")) + " 占用";
          const auto name = text(occupant, "thread_name");
          if (!name.empty()) line += "（Trace 线程名 " + name + "）";
          line += "。";
        }
      }
      if (seen.insert(line).second) {
        if (!details.empty()) details += "\n";
        details += line;
      }
    }
    if (flag(f(observation, "witnesses_truncated")))
      details += "\n仅列出部分调度样例，实测重叠时长按全部已确认区间计算。";
    const auto evidence = idle
        ? "跳过帧首 20 ms 后，目标线程在低算力核运行且有允许切入的高算力核空闲。迁核预计可节省 " +
            fixed(double(impact)/1e6,3) + " ms 的运行时间。"
        : "允许迁入的更高算力簇均忙，实测重叠 " + fixed(double(observed)/1e6,3) +
            " ms。若能在允许的最高算力簇运行，预计可节省 " + fixed(double(impact)/1e6,3) + " ms 运行时间。";
    out.emplace_back(O{{"root_cause_id",mechanism},{"root_cause",idle?"未迁大核":"高算力核被占用"},
        {"source","deterministic_explanation"},{"supplementary",true},{"causal_claim",false},{"thread_id",tid},
        {"start_ns",f(finding,"start_ns")},{"end_ns",f(finding,"end_ns")},
        {"impact_duration_ns",impact},{"impact_duration_ms",double(impact)/1e6},
        {"scheduler_state","running"},{"impact_is_additive",false},
        {"measurement_basis","estimated_migration_saved_running"},
        {"impact_kind","estimated"},
        {"evidence",evidence},
        {"evidence_details",estimated.null()?std::move(details):"核算力排序按本 Trace 观测频率估算。\n"+details},
        {"investigation_detail",O{{"intervals",f(observation,"intervals")},{"placements",witnesses},
            {"placements_truncated",f(observation,"witnesses_truncated")},{"cpu_capacity_topology",topology},
            {"topology_basis",topology_basis},{"observed_running_ns",observed},
            {"estimate_basis",captured.null()?"perf-mcp-trace-cluster-scale/1":"cpu_capacity_ratio"},
            {"causal_limit",idle?"假设工作量和相对频率不变，按可用空闲核的算力估算。未扣除迁核开销，不能直接等同于整帧缩短时间。":
                "按工作量和相对频率不变估算，未扣除迁核开销。能否抢占尚未确认，估算量不能与核簇损失相加，也不代表整帧缩短量。"}}},
        {"trace_markers",std::move(marks)}});
    if (!f(observation,"thread_name").null())out.back()["thread_name"]=f(observation,"thread_name");
    if (idle) {
      out.back()["investigation_detail"]["migration_start_ns"]=f(observation,"migration_start_ns");
    } else if (!f(observation,"top_occupants_by_cpu").null()) {
      out.back()["investigation_detail"]["top_occupants_by_cpu"]=f(observation,"top_occupants_by_cpu");
    }
  }
  return out;
}

A affinity_causes(const V &finding, const V &policy) {
  A out;
  const auto &context = f(facts(finding), "resource_context");
  const auto &epochs = rows(f(context, "next_info_epochs"));
  if (epochs.empty() || f(finding, "thread_id").null() ||
      excluded(finding, "cpu_affinity_wait"))
    return out;
  const I tid = integer(finding, "thread_id");
  const auto waits = intervals(f(context, "constraint_runnable_intervals"));
  const auto &running = rows(f(context, "constraint_cpu_running"));
  const auto &idle = rows(f(context, "constraint_cpu_idle"));
  std::set<I> cpus;
  for (const auto &cpu : rows(f(context, "constraint_observed_cpus")))
    cpus.insert(cpu.integer());
  if (cpus.empty()) {
    for (const auto &row : running)
      cpus.insert(integer(row, "cpu"));
    for (const auto &row : idle)
      cpus.insert(integer(row, "cpu"));
  }
  std::vector<Span> spans;
  A evidence;
  for (const auto &epoch : epochs) {
    std::set<I> allowed_cpus;
    for (const auto &cpu : rows(f(epoch, "allowed_cpus")))
      allowed_cpus.insert(cpu.integer());
    std::set<I> excluded_cpus;
    std::set_difference(cpus.begin(), cpus.end(), allowed_cpus.begin(),
                        allowed_cpus.end(),
                        std::inserter(excluded_cpus, excluded_cpus.begin()));
    if (allowed_cpus.empty() || excluded_cpus.empty())
      continue;
    auto overlap = intersect(
        waits, {{integer(epoch, "start_ns"), integer(epoch, "end_ns")}});
    for (I cpu : allowed_cpus) {
      std::vector<Span> busy;
      for (const auto &row : running)
        if (integer(row, "cpu") == cpu && integer(row, "thread_id") != tid)
          busy.emplace_back(integer(row, "start_ns"), integer(row, "end_ns"));
      overlap = intersect(overlap, unite(std::move(busy)));
      if (overlap.empty())
        break;
    }
    std::vector<Span> free;
    for (const auto &row : idle)
      if (excluded_cpus.count(integer(row, "cpu")))
        free.emplace_back(integer(row, "start_ns"), integer(row, "end_ns"));
    auto linked = intersect(overlap, unite(std::move(free)));
    if (linked.empty())
      continue;
    spans.insert(spans.end(), linked.begin(), linked.end());
    auto copy = epoch;
    A excluded_idle;
    A idle_evidence;
    for (I cpu : excluded_cpus) {
      bool linked_cpu = false;
      for (const auto &row : idle)
        if (integer(row, "cpu") == cpu &&
            !intersect(linked,
                       {{integer(row, "start_ns"), integer(row, "end_ns")}})
                 .empty()) {
          linked_cpu = true;
          if (idle_evidence.size() < 16)
            idle_evidence.push_back(row);
        }
      if (linked_cpu)
        excluded_idle.emplace_back(cpu);
    }
    copy["excluded_idle_cpus"] = excluded_idle;
    copy["excluded_idle_evidence"] = std::move(idle_evidence);
    evidence.push_back(std::move(copy));
  }
  spans = unite(std::move(spans));
  const I impact = duration(spans);
  if (impact < threshold(finding, policy))
    return out;
  const auto &comparison = f(finding, "comparison");
  if ((text(comparison, "status") == "paired" ||
       text(comparison, "status") == "cohort") &&
      integer(f(comparison, "state_delta_ns"), "runnable") <= 0)
    return out;
  std::set<I> allowed_cpus, excluded_cpus;
  for (const auto &epoch : evidence) {
    for (const auto &cpu : rows(f(epoch, "allowed_cpus")))
      allowed_cpus.insert(cpu.integer());
    for (const auto &cpu : rows(f(epoch, "excluded_idle_cpus")))
      excluded_cpus.insert(cpu.integer());
  }
  std::map<I, I> occupants;
  for (const auto &row : running)
    if (allowed_cpus.count(integer(row, "cpu")) &&
        integer(row, "thread_id") != tid)
      occupants[integer(row, "thread_id")] += duration(intersect(
          spans, {{integer(row, "start_ns"), integer(row, "end_ns")}}));
  std::vector<std::pair<I, I>> ranked;
  for (auto item : occupants)
    if (item.second)
      ranked.push_back(item);
  std::sort(ranked.begin(), ranked.end(), [](auto a, auto b) {
    return a.second != b.second ? a.second > b.second : a.first < b.first;
  });
  A competitors;
  std::string allowed_text, excluded_text, thread_text;
  for (I cpu : allowed_cpus) {
    if (!allowed_text.empty())
      allowed_text += ",";
    allowed_text += std::to_string(cpu);
  }
  for (I cpu : excluded_cpus) {
    if (!excluded_text.empty())
      excluded_text += ",";
    excluded_text += std::to_string(cpu);
  }
  for (std::size_t i = 0; i < std::min<std::size_t>(8, ranked.size()); ++i) {
    competitors.emplace_back(
        O{{"thread_id", ranked[i].first},
          {"running_overlap_ms", double(ranked[i].second) / 1e6}});
    if (i)
      thread_text += ",";
    thread_text += std::to_string(ranked[i].first);
  }
  A marks;
  for (std::size_t i = 0; i < std::min<std::size_t>(16, spans.size()); ++i)
    marks.emplace_back(O{{"thread_id", tid},
                         {"name", "Runnable"},
                         {"marker_type", "state"},
                         {"start_ns", spans[i].first},
                         {"end_ns", spans[i].second}});
  const bool truncated = evidence.size() > 16;
  if (truncated)
    evidence.resize(16);
  out.emplace_back(
      O{{"root_cause_id", "cpu_affinity_wait"},
        {"root_cause", "CPU亲和限制下的调度等待"},
        {"source", "deterministic_explanation"},
        {"supplementary", true},
        {"thread_id", tid},
        {"start_ns", f(finding, "start_ns")},
        {"end_ns", f(finding, "end_ns")},
        {"impact_duration_ms", double(impact) / 1e6},
        {"evidence",
         "允许CPU " + allowed_text + " 均被其他线程占用（主要占用TID " +
             thread_text + "），同时掩码外CPU " + excluded_text +
             " 处于空闲；关联Runnable等待 " + fixed(double(impact) / 1e6) +
             " ms。此为观测等待，不是可节省时间估算"},
        {"investigation_detail",
         O{{"epochs", evidence},
           {"epochs_truncated", truncated},
           {"observed_cpus", A(cpus.begin(), cpus.end())},
           {"competing_threads", competitors},
           {"intervals", span_rows(spans)},
           {"causal_limit", "未证明放开亲和后可消除全部等待"}}},
        {"trace_markers", marks}});
  return out;
}

const std::regex recognized_work(
    "(?:(?:sqlite3_step|SQLiteConnection[.#]execute(?:For\\w+)?|RdbStore::(?:"
    "Query|ExecuteSql))\\b)|(?:(?:SQLiteConnectionPool[.#]waitForConnection(?:"
    "Locked)?|sqlite3_blocking_step)\\b)|(?:(?:^|[ "
    ":.#])(?:fsync|fdatasync|FileChannel[.#]force)\\b)|(?:(?:SQLiteSession[.#]"
    "endTransaction|sqlite3BtreeCommitPhase(?:One|Two))\\b)|(?:(?:JSON[.:#]+(?:"
    "parse|Parse)|cJSON_Parse(?:WithOpts)?|nlohmann::.*\\bparse)\\b)|(?:(?:"
    "JSON[.:#]+(?:stringify|Stringify)|cJSON_Print(?:Unformatted)?|"
    "ObjectOutputStream[.#]writeObject)\\b)|(?:(?:zlib::(?:inflate|deflate)|"
    "Brotli(?:DecoderDecompress|EncoderCompress)|ZSTD_(?:decompress|compress)|"
    "LZ4_(?:decompress_safe|compress_default))\\b)|(?:(?:EVP_(?:Encrypt|"
    "Decrypt)(?:Update|Final_ex)|AES_(?:encrypt|decrypt)|Cipher[.#]doFinal)\\b)"
    "|(?:(?:std::(?:stable_sort|sort)|Arrays[.#]sort|Collections[.#]sort)\\b)|("
    "?:(?:art::gc::Heap::AllocObject\\w*|ObjectFactory::New\\w+)\\b)|(?:(?:"
    "WaitForGcToComplete|WaitForGC|SuspendAll|StopTheWorld|"
    "SafepointSynchronize::begin)\\b)|(?:(?:handle_mm_fault|do_swap_page|major_"
    "page_fault)\\b)|(?:(?:try_to_free_pages|do_try_to_free_pages|direct[ "
    "_]reclaim)\\b)");

A sparse_causes(const V &finding, const V &policy, const ControlView &control) {
  A causes;
  if (excluded(finding, "function_load") || !allowed(finding))
    return causes;
  const V *result = &facts(finding);
  std::set<I> visited{integer(finding, "thread_id")};
  const auto &hypotheses = rows(f(finding, "hypotheses"));
  const V *detail =
      hypotheses.empty() ? &empty : &f(hypotheses.front(), "sleep_detail");
  const V *nested = &f(*detail, "root_cause");
  const I maximum = std::max<I>(
              0, std::min<I>(8, integer(policy, "explanation_max_depth", 3))),
          minimum = std::max<I>(
              1, I(real(f(policy, "explanation_min_duration_ms"), 1) * 1e6));
  for (I depth = 0; depth < maximum; ++depth) {
    operation_analysis::check_cancelled(control);
    const auto &sleep = depth == 0 ? sleep_facts(finding) : f(*result, "sleep_investigation");
    const auto &top = f(sleep, "top_blocker");
    const auto &child = f(top, "result");
    const I tid = integer(top, "thread_id", -1);
    if (tid < 0 || visited.count(tid) || !std::holds_alternative<O>(child.data))
      break;
    if (!detail->null() && integer(*detail, "blocker_thread_id", -2) != tid)
      nested = &empty;
    visited.insert(tid);
    const I contribution = integer(top, "contribution_ns");
    const auto &states = f(child, "states_ns");
    I running = integer(states, "running"), known = 0;
    for (const auto *name : {"running", "runnable", "sleep", "d", "io"})
      known += integer(states, name);
    if (contribution > 0) {
      A functions;
      for (auto row : rows(f(child, "functions")))
        if (!perfsage::non_stack_marker(text(row, "name"),
                                        flag(f(row, "async_marker"))) &&
            integer(row, "thread_id", tid) == tid) {
          if (!flag(f(row, "marker_complete"), true))
            row["complete"] = false;
          functions.push_back(std::move(row));
        }
      const auto &context = f(child, "resource_context");
      const auto loads = exclusive_frame_work(
          functions, f(context, "target_running_intervals"), control);
      I covered = 0;
      std::vector<std::string> names;
      for (const auto &load : rows(loads)) {
        covered += integer(load, "running_ns");
        names.push_back(text(load, "name"));
      }
      covered = std::min(running, covered);
      std::sort(names.begin(), names.end());
      std::vector<I> packed;
      const auto clue = text(f(*nested, "running_clue"), "marker");
      const std::regex common(
          R"(^(?:H:)?(?:Choreographer#doFrame|ReceiveVsync|doFrame|inflate|measure|layout|draw|traversal|animation|dispatch|performTraversals|Record View#|ViewRootImpl))",
          std::regex::icase);
      for (const auto &load : rows(loads)) {
        auto name = text(load, "name");
        packed.insert(
            packed.end(),
            {std::regex_search(name, recognized_work) || clue == name ? 1 : 0,
             integer(load, "running_ns"), integer(load, "calls"),
             I(std::lower_bound(names.begin(), names.end(), name) -
               names.begin()),
             std::regex_search(name, common) ? 0 : 1});
      }
      I interrupts = 0;
      if (const auto *totals =
              std::get_if<O>(&f(context, "interrupt_totals_ns").data))
        for (const auto &item : *totals)
          interrupts += item.second.integer();
      I output[2];
      const bool supply_insufficient =
          text(child, "supply_status") == "insufficient" ||
          text(f(child, "supply_counterfactual"), "status") == "insufficient";
      const auto status = perfsage_select_sparse_blocker_work(
          packed.data(), rows(loads).size(), contribution, running, known,
          integer(child, "unknown_ns"), interrupts, minimum,
          supply_insufficient, text(*nested, "status") == "supported",
          text(f(child, "thread_identity"), "status") !=
              "multiple_incarnations",
          output);
      if (status)
        throw std::runtime_error("invalid sparse blocker evidence");
      if (output[0]) {
        const V *selected =
            output[1] >= 0 ? &rows(loads).at(std::size_t(output[1])) : nullptr;
        auto name = normalized_thread(text(top, "thread_name"));
        if (name.empty())
          name = "阻塞线程";
        const auto spans = intervals(f(top, "intervals"));
        A marks;
        V clue_value;
        std::string evidence =
            "阻塞责任区间内 " + name + " 的 Running " +
            fixed(double(running) / 1e6) + " ms，占阻塞贡献区间 " +
            fixed(double(running) / double(contribution) * 100, 1) +
            "%；调用点位覆盖 Running " +
            fixed(double(covered) / double(running) * 100) +
            "%，线程执行占用已确认，未打点区间的具体函数仍待确认。";
        if (selected) {
          const auto selected_name = text(*selected, "name");
          std::set<std::string> seen;
          for (const auto &function : functions)
            if (text(function, "name") == selected_name &&
                flag(f(function, "marker_complete"), true)) {
              auto bounds = spans;
              if (bounds.empty())
                bounds.emplace_back(integer(function, "start_ns"),
                                    integer(function, "end_ns"));
              for (auto span : bounds) {
                I a = std::max(span.first, integer(function, "start_ns")),
                  b = std::min(span.second, integer(function, "end_ns"));
                V marker = O{{"thread_id", tid},
                             {"name", selected_name},
                             {"start_ns", a},
                             {"end_ns", b}};
                if (b > a && marks.size() < 16 &&
                    seen.insert(marker.json()).second)
                  marks.push_back(std::move(marker));
              }
            }
          clue_value = O{{"function", selected_name},
                         {"calls", f(*selected, "calls")},
                         {"running_ns", f(*selected, "running_ns")},
                         {"causal_claim", false},
                         {"unmarked_running_attributed", false}};
          evidence += "；已有点位中 " + selected_name + " 调用 " +
                      std::to_string(integer(*selected, "calls")) +
                      " 次，独占 Running " +
                      fixed(double(integer(*selected, "running_ns")) / 1e6, 3) +
                      " ms，仅解释这部分已观测执行。";
        }
        for (std::size_t i = 0; i < std::min<std::size_t>(16, spans.size());
             ++i)
          marks.emplace_back(O{{"thread_id", tid},
                               {"name", "Running"},
                               {"marker_type", "state"},
                               {"start_ns", spans[i].first},
                               {"end_ns", spans[i].second}});
        // Keep the original waiting subject: delegated accounting does not
        // turn a dependency cost into independent work on the blocker.
        auto subject = cause_identity::subject_name(*detail);
        if (subject.empty()) subject = text(*result, "thread_name");
        if (subject.empty()) subject = "线程" + std::to_string(integer(*result, "thread_id", integer(finding, "thread_id")));
        A chain;
        for (const auto &segment : rows(f(sleep, "segments"))) {
          const auto &ranked = rows(f(segment, "blocker_ranking"));
          if (!std::any_of(ranked.begin(), ranked.end(), [&](const V &row) {
                return integer(row, "thread_id", -1) == tid;
              })) continue;
          chain.emplace_back(O{{"thread_id", tid}, {"thread_name", name},
              {"root_cause", f(child, "primary_conclusion")},
              {"relation", "scoped_wakeup_dependency_contribution"},
              {"wait_start_ns", f(segment, "start_ns")},
              {"wait_end_ns", f(segment, "end_ns")}});
        }
        causes.emplace_back(
            O{{"root_cause", subject + "被" + name + "阻塞，" + name + "高负载"},
              {"root_cause_id",
               "sparse_blocker_running_" +
                   sha256_bytes(std::to_string(tid)).substr(0, 12)},
              {"source", "trace_mechanism"},
              {"supplementary", true},
              {"thread_id", tid},
              {"explanation_of_primary", "attributed_blocking_wait"},
              {"impact_duration_ms",
               double(std::min(running, contribution)) / 1e6},
              {"evidence", evidence},
              {"trace_markers", marks},
              {"blocking_chain", std::move(chain)},
              {"sparse_function_clue", clue_value},
              {"investigation_parent",
               O{{"family", "wakeup_dependency"}, {"worker_tid", tid}}},
              {"investigation_detail",
               O{{"scope", "attributed_blocking_intervals"},
                 {"contribution_ns", contribution},
                 {"running_ns", running},
                 {"function_covered_running_ns", covered},
                 {"function_coverage_ratio", double(covered) / double(running)},
                 {"intervals", span_rows(spans)},
                 {"specific_function_root_confirmed", false}}}});
      }
    }
    result = &child;
    detail = &f(*nested, "sleep_detail");
    nested = &f(*detail, "root_cause");
  }
  return causes;
}

extern "C" int perfsage_lock_markers(const char *const *, const std::size_t *,
                                     std::size_t, I *);
struct Lock {
  std::string kind, name, location, caller, key;
  V event;
};
std::string repr(const std::string &value) {
  const char quote = value.find('\'') != std::string::npos &&
                             value.find('"') == std::string::npos
                         ? '"'
                         : '\'';
  std::string out(1, quote);
  for (char c : value) {
    if (c == quote || c == '\\')
      out += '\\';
    if (c == '\n')
      out += "\\n";
    else if (c == '\r')
      out += "\\r";
    else if (c == '\t')
      out += "\\t";
    else
      out += c;
  }
  return out + quote;
}
std::vector<Lock> lock_events(const A &markers) {
  std::vector<std::string> names;
  std::vector<const char *> strings;
  std::vector<std::size_t> sizes;
  for (const auto &marker : markers)
    names.push_back(text(marker, "name"));
  for (const auto &name : names) {
    strings.push_back(name.c_str());
    sizes.push_back(name.size());
  }
  std::vector<I> output(markers.size() * 14);
  if (perfsage_lock_markers(strings.data(), sizes.data(), markers.size(),
                            output.data()))
    throw std::runtime_error("invalid lock marker input");
  std::vector<Lock> out;
  std::set<std::string> seen;
  for (std::size_t i = 0; i < markers.size(); ++i) {
    auto row = output.data() + i * 14;
    if (!row[0])
      continue;
    const auto part = [&](std::size_t slot) {
      return row[slot + 1] ? names[i].substr(std::size_t(row[slot]),
                                             std::size_t(row[slot + 1]))
                           : std::string();
    };
    auto kind = row[0] == 1 ? "art_runtime_lock" : "java_monitor";
    auto name = row[0] == 1 ? part(2) : "Java 对象 Monitor";
    const auto location = part(10), caller = part(12);
    auto key = lock_key(kind,name,location,caller);
    V event = O{{"marker", names[i]},
                {"start_ns", f(markers[i], "start_ns")},
                {"end_ns", f(markers[i], "end_ns")},
                {"thread_id", f(markers[i], "thread_id")},
                {"lock_kind", kind},
                {"lock_name", name},
                {"lock_object_id", V()}};
    const auto owner = part(4);
    if (!owner.empty()) {
      if (row[1])
        event["owner_tid"] = row[1];
      else
        event["owner_tid_raw"] = owner;
    }
    if (!part(8).empty()) {
      event["owner_reported_name"] = part(6);
      event["owner_reported_id"] = part(8);
      event["owner_id_semantics"] = "producer_version_unverified";
    }
    if (!location.empty())
      event["wait_location"] = location;
    if (!caller.empty())
      event["blocking_from"] = caller;
    if (seen.insert(event.json()).second)
      out.push_back({kind, name, location, caller, key, event});
  }
  return out;
}
V classify_lock(V cause) {
  const auto id = text(cause, "root_cause_id"), kind = text(cause, "lock_kind");
  if (id != "java_monitor" && id != "art_runtime_lock" &&
      id != "mixed_java_locks" && id != "lock_contention" &&
      id != "android_monitor_wait" &&
      id.compare(0, 19, "scheduler_repeated_") != 0 &&
      id.compare(0, 10, "java_lock_") != 0)
    return cause;
  if (id == "lock_contention" && !kind.empty() && kind != "java_monitor" &&
      kind != "art_runtime_lock" && kind != "mixed_java_locks")
    return cause;
  const auto events = lock_events(rows(f(cause, "trace_markers")));
  if (events.empty())
    return cause;
  A values;
  std::set<std::string> kinds, groups;
  for (const auto &event : events) {
    values.push_back(event.event);
    kinds.insert(event.kind);
    groups.insert(event.kind + "\n" + event.key);
  }
  cause["lock_events"] = values;
  cause["lock_kind"] = kinds.size() == 1 ? *kinds.begin() : "mixed_java_locks";
  if (groups.size() == 1)
    cause["lock_group"] = A{events.front().kind, events.front().key};
  else
    std::get<O>(cause.data).erase("lock_group");
  return cause;
}
} // namespace
std::string lock_key(const std::string& kind,const std::string& name,
                     const std::string& location,const std::string& caller) {
  if(kind=="art_runtime_lock")return name;
  return !location.empty()?location:!caller.empty()?caller:"Monitor";
}
std::string lock_title(const std::string &kind, const std::string &key) {
  if (kind != "art_runtime_lock") {
    std::smatch location;
    if(std::regex_search(key,location,std::regex(R"(\(([^():]+)\.java:[^)]*\))")))
      return location[1].str()+"锁竞争";
    return "Java Monitor锁竞争";
  }
  return "ART " +
         std::regex_replace(key, std::regex(R"(\s+lock$)", std::regex::icase),
                            "") +
         "锁竞争";
}
namespace {
struct LockMeasurement {
  std::string kind,key;I tid=0;A markers;std::vector<Span> waits,walls;
};
std::vector<LockMeasurement> measured_locks(const V& context,const ControlView& control) {
  const I minimum=integer(f(facts(context),"scenario_evidence"),"lock_analysis_min_duration_ns");
  A functions;
  for(const auto& row:rows(f(facts(context),"functions")))
    if(flag(f(row,"marker_complete"),true)&&!perfsage::non_stack_marker(text(row,"name"),flag(f(row,"is_async"))))
      functions.push_back(row);
  std::map<std::tuple<I,I,I,std::string>,const V*> by_call;
  for(const auto& row:functions)by_call.emplace(std::make_tuple(integer(row,"thread_id",integer(context,"thread_id")),integer(row,"start_ns"),integer(row,"end_ns"),text(row,"name")),&row);
  std::map<std::tuple<std::string,std::string,I>,std::size_t> positions;std::vector<LockMeasurement> out;
  for(const auto& event:lock_events(functions)) {
    operation_analysis::check_cancelled(control);
    const auto& e=event.event;const I tid=integer(e,"thread_id",integer(context,"thread_id"));
    const auto found=by_call.find({tid,integer(e,"start_ns"),integer(e,"end_ns"),text(e,"marker")});
    if(found==by_call.end())continue;const auto& row=*found->second;
    const I a=std::max(integer(context,"start_ns"),integer(row,"start_ns")),b=std::min(integer(context,"end_ns"),integer(row,"end_ns"));
    if(a>=b)continue;
    std::vector<Span> waits;
    for(const char* state:{"sleep","d","io"})for(const auto& span:rows(f(f(row,"state_intervals_ns"),state)))
      if(rows(span).size()==2){const I x=std::max(a,rows(span)[0].integer()),y=std::min(b,rows(span)[1].integer());if(x<y)waits.emplace_back(x,y);}
    waits=unite(std::move(waits));if(duration(waits)<minimum)continue;
    const auto key=std::make_tuple(event.kind,event.key,tid);auto inserted=positions.emplace(key,out.size());
    if(inserted.second)out.push_back({event.kind,event.key,tid,{},{},{}});
    auto& group=out[inserted.first->second];group.walls.emplace_back(a,b);
    group.markers.emplace_back(O{{"name",f(row,"name")},{"thread_id",tid},{"start_ns",a},{"end_ns",b},
      {"source_call_id",f(row,"id")},{"source_lines",f(row,"source_lines")}});
    auto source_id=text(context,"source_id");if(source_id.empty())source_id=text(f(f(context,"scope_identity"),"observation"),"source_id");
    if(!source_id.empty()&&!f(row,"id").null()) {
      group.markers.back()["source_id"]=source_id;
      group.markers.back()["source_function_ref"]=O{{"schema","native-work-function-ref/1"},{"source_id",source_id},
        {"thread_id",tid},{"field","native_frame_work_facts.functions"},{"id",f(row,"id")},
        {"parent_id",f(row,"parent_id")},{"source_lines",f(row,"source_lines")},{"start_ns",f(row,"start_ns")},{"end_ns",f(row,"end_ns")}};
    }
    group.waits.insert(group.waits.end(),waits.begin(),waits.end());
  }
  return out;
}
std::string hypothesis_title(const V&);
std::string wait_evidence(const V&);
A split_lock(const V& value,const V& context,const std::vector<LockMeasurement>& measured,const ControlView& control) {
  auto cause=classify_lock(value);const auto id=text(cause,"root_cause_id"),kind=text(cause,"lock_kind");
  if(kind!="java_monitor"&&kind!="art_runtime_lock"&&kind!="mixed_java_locks")return A{cause};
  std::set<std::pair<std::string,std::string>> wanted;
  const auto& group=rows(f(cause,"lock_group"));
  if(group.size()==2)wanted.emplace(group[0].text(),group[1].text());
  else for(const auto& event:lock_events(rows(f(cause,"trace_markers"))))wanted.emplace(event.kind,event.key);
  A out;
  for(const auto& group:measured) {
    operation_analysis::check_cancelled(control);
    if(!wanted.count({group.kind,group.key}))continue;
    I source_tid=integer(cause,"thread_id",integer(context,"thread_id"));
    const auto& marks=rows(f(cause,"trace_markers"));if(f(cause,"thread_id").null()&&!marks.empty())source_tid=integer(marks.front(),"thread_id",source_tid);
    if(group.tid!=source_tid)continue;
    auto row=cause;auto spans=unite(group.waits);const I impact=duration(spans);
    row["root_cause_id"]="java_lock_"+sha256_bytes("("+repr(group.kind)+", "+repr(group.key)+")").substr(0,12);
    row["root_cause"]=lock_title(group.kind,group.key);row["lock_kind"]=group.kind;row["lock_group"]=A{group.kind,group.key};
    row["thread_id"]=group.tid;row["impact_duration_ns"]=impact;row["impact_duration_ms"]=double(impact)/1e6;
    row["impact_kind"]="measured";row["impact_is_additive"]=false;row["measurement_basis"]="observed_blocking_union";
    row["scheduler_state"]="sleep";row["lock_wait_event_count"]=I(group.markers.size());
    row["wait_intervals_ns"]=span_rows(spans);row["lock_wall_duration_ns"]=duration(group.walls);
    row["investigation_detail"]=O{{"intervals",span_rows(spans)},{"wall_duration_ns",duration(group.walls)},{"measurement_basis","observed_blocking_union"}};
    A event_refs;for(const auto& marker:group.markers)
      event_refs.emplace_back(O{{"source_call_id",f(marker,"source_call_id")},{"thread_id",group.tid},
        {"start_ns",f(marker,"start_ns")},{"end_ns",f(marker,"end_ns")}});
    row["lock_event_refs"]=std::move(event_refs);
    A markers=group.markers;if(markers.size()>16)markers.resize(16);row["trace_markers"]=std::move(markers);row["markers_truncated"]=group.markers.size()>16;
    const auto& receipts=f(f(facts(context),"scenario_evidence"),"lock_dependency_results");
    const bool selected_owners=std::holds_alternative<A>(receipts.data);
    std::set<I> visible_owners;
    for(const auto& receipt:rows(receipts))
      if(f(receipt,"lock_group").json()==V(A{group.kind,group.key}).json()&&text(receipt,"analysis_status")!="filtered")
        visible_owners.insert(integer(receipt,"thread_id"));
    A owners;
    for(const auto& observation:rows(f(f(facts(context),"scenario_evidence"),"lock_owner_observations")))
      if(f(observation,"lock_group").json()==V(A{group.kind,group.key}).json()&&integer(observation,"thread_id",-1)>0&&
         (!selected_owners||visible_owners.count(integer(observation,"thread_id")))) {
        O identity;
        for(const char* field:{"thread_id","thread_name","waiting_thread_id","owner_tid_raw","owner_source",
                              "wake_source_line","marker","start_ns","end_ns","intervals","ownership_boundary",
                              "activity_status","activity_reason"})
          if(!f(observation,field).null())identity[field]=f(observation,field);
        owners.emplace_back(std::move(identity));
      }
    A chain;I filtered_owners=0;
    row["evidence"]="锁等待："+group.key+"；实测阻塞并集 "+fixed(double(impact)/1e6)+" ms；"+std::to_string(group.markers.size())+" 个片段；点位墙钟 "+fixed(double(duration(group.walls))/1e6)+" ms（不作为阻塞影响）";
    for(const auto& receipt:rows(receipts)) {
      if(f(receipt,"lock_group").json()!=V(A{group.kind,group.key}).json())continue;
      const I worker=integer(receipt,"thread_id");auto result=f(receipt,"result");
      if(text(receipt,"analysis_status")=="filtered") {
        ++filtered_owners;
        owners.erase(std::remove_if(owners.begin(),owners.end(),[&](const V& owner){return integer(owner,"thread_id")==worker;}),owners.end());
        continue;
      }
      const auto& root=f(result,"primary_conclusion");const bool analyzed=text(receipt,"analysis_status")=="analyzed";
      auto source=std::string("unresolved");
      for(auto& owner:owners)if(integer(owner,"thread_id")==worker) {
        source=text(owner,"owner_source");owner["activity_status"]=analyzed?"observed":"not_checked";
        if(analyzed&&text(result,"thread_name").empty()&&!text(owner,"thread_name").empty())result["thread_name"]=f(owner,"thread_name");
        owner["activity_reason"]=analyzed?"shared_sleep_investigation":text(receipt,"reason");
      }
      if(analyzed) {
        chain.emplace_back(O{{"thread_id",worker},{"thread_name",f(result,"thread_name")},{"root_cause",root},
          {"root_status",text(root,"status")},{"relation","lock_wait_dependency"},{"owner_source",source},
          {"intervals",f(receipt,"intervals")},{"result",result}});
        row["evidence"]=text(row,"evidence")+"；关联线程 "+text(result,"thread_name")+"（TID "+std::to_string(worker)+
          "，"+(source=="contention_payload"?"锁点位记录":source=="ns_span_derivation"?"容器ID映射":"等待结束处唤醒推导")+
          "）："+(text(root,"status")=="supported"?hypothesis_title(root)+"；"+wait_evidence(root):"具体根因尚未确认，已观测状态保留");
        for(const auto& hypothesis:rows(f(result,"hypotheses")))
          if(text(hypothesis,"status")=="supported"&&text(hypothesis,"mechanism")!=text(root,"mechanism"))
            row["evidence"]=text(row,"evidence")+"；该线程同时存在："+hypothesis_title(hypothesis)+"；"+wait_evidence(hypothesis);
      } else row["evidence"]=text(row,"evidence")+"；关联线程 TID "+std::to_string(worker)+" 尚未执行深入分析："+text(receipt,"reason");
    }
    row["lock_owners"]=std::move(owners);std::get<O>(row.data).erase("owner_analysis");
    row["blocking_chain"]=std::move(chain);row["lock_dependency_analysis"]=true;
    row["blocking_status"]=rows(f(row,"blocking_chain")).empty()?"blocker_unresolved":"dependency_observed";
    if(filtered_owners>0&&rows(f(row,"lock_owners")).empty()&&rows(f(row,"blocking_chain")).empty()) {
      row["blocking_status"]="owner_contribution_filtered";
      row["evidence"]=text(row,"evidence")+"；关联线程贡献均不足该锁等待的10%，未执行深入分析；实测锁等待保留";
    }
    out.push_back(classify_lock(std::move(row)));
  }
  if(!out.empty())return out;
  // Without complete measurement facts keep the original evidence unquantified;
  // never copy a parent total into a child group or infer waits from wall time.
  cause["impact_duration_ns"]=V();cause["impact_duration_ms"]=V();cause["status"]="insufficient";
  cause["impact_admission"]="lock_wait_measurement_unavailable";
  return A{cause};
}

I wait_impact(const V &value) {
  const auto &sleep = f(value, "sleep_detail");
  if (!sleep.null()) {
    I limit = integer(sleep, "contribution_ns",
                      integer(sleep, "blocking_contribution_ns",
                              integer(value, "observed_ns")));
    return std::min(limit, wait_impact(f(sleep, "root_cause")));
  }
  const auto &function = f(value, "function_detail");
  if (!function.null())
    return integer(function, "equivalent_exclusive_running_ns",integer(function, "exclusive_running_ns"));
  for (const auto *name : {"wait_detail", "io_detail", "supply_counterfactual"})
    if (!f(value, name).null())
      return integer(f(value, name), "impact_duration_ns");
  return integer(value, "candidate_impact_ns");
}
std::string hypothesis_title(const V &value) {
  const auto mechanism = text(value, "mechanism");
  if(mechanism=="thread_high_load"&&thread_running_evidence(text(value,"evidence_kind")))
    return text(value,"title");
  if (mechanism == "function_load") {
    auto name = text(value, "function");
    if (name.empty())
      name = text(f(value, "function_detail"), "name");
    return (name.empty() ? "线程" : name) + "高负载";
  }
  if (mechanism == "cpu_supply")
    return "供给不足";
  if (mechanism == "priority_insufficiency")
    return "优先级不足";
  if (mechanism == "priority_inversion")
    return "优先级反转";
  if (mechanism == "cpu_scheduling_delay")
    return "CPU调度延迟";
  if (mechanism == "lock_contention") {
    auto name = text(f(value, "wait_detail"), "caller");
    return (name.empty() ? "线程" : name) + "锁竞争";
  }
  if (mechanism == "io_blocking") {
    const auto &io = f(value, "io_detail");
    auto name = text(io, "thread_name");
    if (name.empty())
      name = f(io, "thread_id").null()
                 ? "线程"
                 : "线程" + std::to_string(integer(io, "thread_id"));
    return name +
           (name.compare(0, 6, "线程") == 0 ||
                    (name.size() >= 6 && name.substr(name.size() - 6) == "线程")
                ? ""
                : "线程") +
           "IO阻塞";
  }
  const auto &sleep = f(value, "sleep_detail");
  if (mechanism == "sleep_dependency") {
    if (!f(sleep, "root_cause").null())
      return (text(sleep, "blocked_function").empty()
                  ? "主线程函数"
                  : text(sleep, "blocked_function")) +
             "被" +
             (text(sleep, "blocker_thread_name").empty()
                  ? "未知线程"
                  : text(sleep, "blocker_thread_name")) +
             "阻塞，" + hypothesis_title(f(sleep, "root_cause"));
    auto title = text(sleep, "cause");
    if (title.empty())
      title = text(value, "cause");
    return title.empty() ? "原因待确认" : title;
  }
  return "原因待确认";
}
std::string wait_evidence(const V &value) {
  if(text(value,"mechanism")=="thread_high_load"&&thread_running_evidence(text(value,"evidence_kind")))
    return "已观测线程 Running "+fixed(double(integer(value,"observed_work_ns"))/1e6)+" ms";
  const auto &function = f(value, "function_detail");
  if (!f(function,"equivalent_exclusive_running_ns").null()) {
    const I unknown=integer(function,"uncovered_exclusive_running_ns");
    return text(function,"name")+" 排他 Running "+fixed(double(integer(function,"exclusive_running_ns"))/1e6)+
        " ms，等效大核 "+fixed(double(integer(function,"equivalent_exclusive_running_ns"))/1e6)+" ms"+
        (unknown?"（其中 "+fixed(double(unknown)/1e6)+" ms 缺频点未折算）":"")+"，调用 "+
        std::to_string(integer(function,"calls"))+" 次";
  }
  if (!function.null())
    return text(function, "name") + "：Running " +
           fixed(double(integer(function, "exclusive_running_ns")) / 1e6) +
           " ms，调用 " + std::to_string(integer(function, "calls")) + " 次";
  const auto &lock = f(value, "wait_detail");
  if (!lock.null())
    return (text(lock, "caller").empty() ? "锁竞争" : text(lock, "caller")) +
           "：影响时长 " +
           fixed(double(integer(lock, "impact_duration_ns")) / 1e6) + " ms";
  const auto &io = f(value, "io_detail");
  if (!io.null()) {
    auto object=text(io,"file");
    if(object.empty())object=text(io,"file_path");
    if(object.empty())object=text(io,"path");
    if(object.empty()&&!f(io,"dev").null()) {
      const auto& device=f(io,"dev");
      const auto& inode=f(io,"ino_text").null()?f(io,"ino"):f(io,"ino_text");
      if(!inode.null())object="dev "+(std::holds_alternative<std::string>(device.data)?device.text():device.json())+
          " ino "+(std::holds_alternative<std::string>(inode.data)?inode.text():inode.json());
    }
    if(object.empty())object="未记录文件路径或 dev/ino";
    const auto* count=std::get_if<I>(&f(io,"count").data);
    return "IO对象：" + object + "；" +
           (count&&*count>=0?std::to_string(*count)+"次":"次数未记录") + "，影响时长 " +
           fixed(double(integer(io, "impact_duration_ns")) / 1e6) + " ms";
  }
  const auto &supply = f(value, "supply_counterfactual");
  if (!supply.null())
    return "供给 " + fixed(real(f(supply, "supply_ratio")) * 100, 1) +
           "%，影响时长 " +
           fixed(double(integer(supply, "impact_duration_ns")) / 1e6) + " ms";
  const auto &priority = f(value, "priority_detail");
  if (!priority.null()) {
    std::string label = "未记录";
    for (const auto *key : {"target_priority", "selected_priority", "blocker_thread_priority"}) {
      const auto &number = f(priority, key);
      if (!number.null()) {
        label = std::to_string(number.integer());
        break;
      }
    }
    return "优先级 " + label +
           "，Runnable " +
           fixed(double(integer(priority, "runnable_ns",
                                integer(value, "observed_ns"))) /
                 1e6) +
           " ms";
  }
  const auto &sleep = f(value, "sleep_detail");
  if (!sleep.null())
    return text(sleep, "cause") + "；" + wait_evidence(f(sleep, "root_cause"));
  return "影响时长 " +
         fixed(double(integer(value, "candidate_impact_ns")) / 1e6) + " ms";
}

A repeated_locks(const V &finding, I minimum) {
  struct Group {
    std::string kind, key;
    A marks;
    std::vector<Span> spans;
    std::vector<std::string> names;
  };
  std::vector<Group> groups;
  const I start = integer(finding, "start_ns"),
          end = integer(finding, "end_ns");
  for (const auto &function : rows(f(facts(finding), "functions"))) {
    if (perfsage::non_stack_marker(text(function, "name"),
                                   flag(f(function, "async_marker"))) ||
        !flag(f(function, "marker_complete"), true) ||
        integer(function, "thread_id", integer(finding, "thread_id")) !=
            integer(finding, "thread_id"))
      continue;
    I a = std::max(start, integer(function, "start_ns")),
      b = std::min(end, integer(function, "end_ns"));
    if (b <= a)
      continue;
    V marker = O{{"name", f(function, "name")},
                 {"thread_id", f(finding, "thread_id")},
                 {"start_ns", a},
                 {"end_ns", b}};
    auto events = lock_events(A{marker});
    if (events.empty())
      continue;
    auto spans = intersect(
        intervals(f(f(function, "state_intervals_ns"), "sleep")), {{a, b}});
    if (spans.empty())
      continue;
    const auto &event = events.front();
    auto found =
        std::find_if(groups.begin(), groups.end(), [&](const Group &row) {
          return row.kind == event.kind && row.key == event.key;
        });
    if (found == groups.end()) {
      groups.push_back({event.kind, event.key, {}, {}, {}});
      found = groups.end() - 1;
    }
    if (std::any_of(
            found->marks.begin(), found->marks.end(),
            [&](const V &value) { return value.json() == marker.json(); }))
      continue;
    found->marks.push_back(marker);
    found->spans.insert(found->spans.end(), spans.begin(), spans.end());
    if (std::find(found->names.begin(), found->names.end(), event.name) ==
        found->names.end())
      found->names.push_back(event.name);
  }
  A out;
  for (const auto &group : groups) {
    const auto spans = unite(group.spans);
    const I impact = duration(spans);
    if (impact < minimum)
      continue;
    std::string names;
    for (const auto &name : group.names) {
      if (!names.empty())
        names += "、";
      names += name;
    }
    auto marks = group.marks;
    if (marks.size() > 16)
      marks.resize(16);
    const auto identity = "(" + repr(group.kind) + ", " + repr(group.key) + ")";
    out.push_back(classify_lock(
        O{{"root_cause_id", "scheduler_repeated_" + group.kind + "_" +
                                sha256_bytes(identity).substr(0, 12)},
          {"root_cause", lock_title(group.kind, group.key)},
          {"lock_kind", group.kind},
          {"lock_group", A{group.kind, group.key}},
          {"evidence", std::string(group.marks.size()>1?"反复进入 Sleep；":"进入 Sleep；") + names + "，锁等待事件 " +
                           std::to_string(group.marks.size()) +
                           " 次，实际 Sleep 区间并集 " +
                           fixed(double(impact) / 1e6) + " ms"},
          {"impact_duration_ms", double(impact) / 1e6},
          {"trace_markers", marks},
          {"lock_wait_event_count", I(group.marks.size())},
          {"markers_truncated", group.marks.size() > 16},
          {"wait_intervals_ns", span_rows(spans)},
          {"investigation_trigger", group.marks.size()>1?"frequent_wait_transition":"observed_lock_wait"},
          {"scheduler_state", "sleep"}}));
  }
  return out;
}
A participant_verdict_causes(const V& finding,const V& policy,const ControlView& control) {
  A out;
  if(text(f(finding,"frame_analysis"),"schema")=="frame-work-analysis/1")return out;
  for(const auto& component:rows(f(finding,"frame_components"))) {
    operation_analysis::check_cancelled(control);
    const auto& saved=f(component,"finding");
    if(saved.null())continue;
    const auto& owner=saved;
    const auto& permitted=rows(f(f(finding,"constraints"),"allowed_thread_ids"));
    if(!f(f(finding,"constraints"),"allowed_thread_ids").null()&&
        std::none_of(permitted.begin(),permitted.end(),[&](const V& id){return id.integer(-1)==integer(owner,"thread_id",-2);}))continue;
    if(!allowed(owner)||text(f(owner,"thread_identity"),"status")=="multiple_incarnations")continue;
    for(const auto& verdict:rows(f(owner,"hypotheses"))) {
      const auto id=text(verdict,"mechanism"),title=hypothesis_title(verdict);
      if(text(verdict,"status")!="supported"||id.empty()||id=="unknown"||
          title.empty()||title=="原因待确认"||excluded(finding,id)||excluded(owner,id))continue;
      if(id=="function_load"&&perfsage::frame_envelope_wrapper(text(verdict,"function")))continue;
      const I impact=integer(verdict,"impact_duration_ns",integer(verdict,"impact_ns",wait_impact(verdict)));
      if(impact<threshold(finding,policy))continue;
      A marks=rows(f(verdict,"trace_markers"));
      if(id=="function_load")for(const auto& call:rows(f(facts(owner),"functions")))
        if(text(call,"name")==text(verdict,"function")&&integer(call,"end_ns")>integer(call,"start_ns"))
          marks.emplace_back(O{{"thread_id",f(owner,"thread_id")},{"name",f(call,"name")},
            {"start_ns",f(call,"start_ns")},{"end_ns",f(call,"end_ns")}});
      out.emplace_back(O{{"root_cause_id",id},{"root_cause",title},{"status","supported"},
        {"source","native_participant_verdict"},{"supplementary",true},
        {"thread_id",f(owner,"thread_id")},{"thread_role",f(component,"thread_role")},
        {"start_ns",f(owner,"start_ns")},{"end_ns",f(owner,"end_ns")},
        {"impact_duration_ns",impact},{"impact_duration_ms",double(impact)/1e6},{"impact_kind","measured"},
        {"scheduler_state",f(verdict,"state")},{"state_hypothesis",verdict},
        {"evidence",wait_evidence(verdict)},{"trace_markers",std::move(marks)}});
    }
  }
  return out;
}
A scheduler_causes(const V &finding, const V &policy) {
  A out;
  if (!allowed(finding))
    return out;
  const auto &hypotheses = rows(f(finding, "hypotheses"));
  if (hypotheses.empty())
    return out;
  const auto &primary = hypotheses.front();
  const auto &own = f(primary, "state_analysis");
  const auto &analysis =
      own.null() ? f(finding, "native_scheduler_selection") : own;
  const auto &switching = f(primary, "scheduler_transitions").null()
                              ? f(facts(finding), "scheduler_transitions")
                              : f(primary, "scheduler_transitions");
  const auto &shares = f(analysis, "shares");
  std::map<std::string, I> entries;
  std::vector<std::pair<std::string, I>> ordered;
  if (flag(f(switching, "frequent")))
    for (const auto &pair : rows(f(switching, "pairs"))) {
      const auto state = text(pair, "to_state");
      if (state == "runnable" || state == "sleep" || state == "d" ||
          state == "io")
        entries[state] += integer(pair, "count");
    }
  for (const auto &entry : entries)
    if (entry.second >= 10)
      ordered.push_back(entry);
  std::sort(ordered.begin(), ordered.end(), [](const auto &a, const auto &b) {
    return a.second != b.second ? a.second > b.second : a.first < b.first;
  });
  if (ordered.size() > 3)
    ordered.resize(3);
  std::set<std::string> triggered;
  for (const auto &entry : ordered)
    if (real(f(shares, entry.first.c_str())) >= .10)
      triggered.insert(entry.first);
  const auto &comparison = f(finding, "comparison");
  const bool relative = text(comparison, "status") == "paired" ||
                        text(comparison, "status") == "cohort";
  const auto &deltas = f(comparison, "state_delta_ns");
  const I minimum = I(real(f(policy, "explanation_min_duration_ms"), 1) * 1e6);
  if (triggered.count("sleep") && (!relative || integer(deltas, "sleep") > 0) &&
      !excluded(finding, "lock_contention"))
    out = repeated_locks(finding, minimum);
  const bool repeated = !out.empty();
  std::set<std::string> selected;
  for (const auto &state : rows(f(analysis, "selected_states")))
    selected.insert(state.text());
  for (const auto &state : rows(f(analysis, "switching_states")))
    selected.insert(state.text());
  A branches = rows(f(analysis, "branches"));
  for (const auto &state : triggered)
    if (std::none_of(branches.begin(), branches.end(),
                     [&](const V &row) { return text(row, "state") == state; }))
      for (const auto &row : rows(f(finding, "native_scheduler_branches")))
        if (text(row, "state") == state)
          branches.push_back(row);
  branches.erase(
      std::remove_if(branches.begin(), branches.end(),
                     [&](const V &row) {
                       const auto state = text(row, "state");
                       return !f(analysis, "selected_states").null() &&
                              !selected.count(state) && !triggered.count(state);
                     }),
      branches.end());
  A all{primary};
  all.insert(all.end(), branches.begin(), branches.end());
  for (const auto &branch : all) {
    auto mechanism = f(branch, "running_mechanism");
    // The whole-frame renderer function is already a published work root.
    // Its semantic classification remains attached to that verdict as detail.
    if(text(branch,"decision_scope")=="frame"&&text(branch,"thread_role")=="render"&&
        text(branch,"mechanism")=="function_load")continue;
    if (mechanism.null() ||
        (!f(analysis, "selected_states").null() &&
         !selected.count("running")) ||
        excluded(finding, text(mechanism, "root_cause_id")))
      continue;
    mechanism["thread_id"] = f(branch,"thread_id").null()?f(finding,"thread_id"):f(branch,"thread_id");
    mechanism["supplementary"] = true;
    out.push_back(mechanism);
    break;
  }
  for (const auto &branch : branches) {
    if (text(branch, "status") != "supported")
      continue;
    const auto title = hypothesis_title(branch), state = text(branch, "state");
    if (title == "原因待确认" || title == hypothesis_title(primary))
      continue;
    if (!f(shares, state.c_str()).null() &&
        real(f(shares, state.c_str())) < .10)
      continue;
    if (text(branch, "investigation_trigger") == "frequent_wait_transition" &&
        !triggered.count(state))
      continue;
    if (relative && integer(deltas, state.c_str()) <= 0)
      continue;
    const I impact = wait_impact(branch);
    if (triggered.count(state) && impact < minimum)
      continue;
    if (state == "sleep" && text(branch, "mechanism") == "lock_contention" &&
        repeated)
      continue;
    if (excluded(finding, text(branch, "mechanism")))
      continue;
    std::string transitions;
    if (triggered.count(state)) {
      transitions = "；反复进入 " + state + "：";
      bool first = true;
      for (const auto &pair : rows(f(switching, "pairs")))
        if (text(pair, "to_state") == state) {
          if (!first)
            transitions += "、";
          first = false;
          transitions += text(pair, "from_state") + "→" + state + " " +
                         std::to_string(integer(pair, "count")) + " 次";
        }
    }
    const I span = std::max<I>(1, integer(finding, "end_ns") -
                                      integer(finding, "start_ns"));
    double share =
        real(f(shares, state.c_str()),
             double(integer(f(facts(finding), "states_ns"), state.c_str())) /
                 double(span));
    auto detail =
        state == "runnable" ? text(branch, "reason") : wait_evidence(branch);
    if (detail.find(text(branch, "reason")) == std::string::npos)
      detail += "；" + text(branch, "reason");
    V cause = O{{"root_cause_id", "scheduler_state_" + state},
                {"root_cause", title},
                {"thread_id", f(finding, "thread_id")},
                {"evidence", state + " 占比 " + fixed(share * 100, 1) + "%；" +
                                 detail + transitions},
                {"impact_duration_ms", double(impact) / 1e6},
                {"scheduler_state", state},
                {"state_hypothesis", branch}};
    if (!f(branch, "io_detail").null())
      cause["io_detail"] = f(branch, "io_detail");
    out.push_back(cause);
  }
  return out;
}

extern "C" int perfsage_conclusion_identity(const char *, const char *, int,
                                            int, int, char *, std::size_t,
                                            int *);
extern "C" int perfsage_conclusion_placeholder(const char *);
extern "C" int perfsage_merge_conclusions(const char *const *, const char *const *, const I *,
                                          std::size_t, const I *, std::size_t,
                                          const I *, std::size_t, I *, I *,
                                          I *);
extern "C" int perfsage_prioritize_impacts(const double *, std::size_t, I, I *);
const std::vector<std::string> record_details = {
    "network_detail",       "gc_detail",         "wait_detail",
    "investigation_detail", "state_hypothesis",  "phase_work_detail",
    "sparse_function_clue", "function_detail",   "io_detail",
    "priority_detail",      "running_clue",      "lock_wait_event_count",
    "wait_intervals_ns",    "markers_truncated", "investigation_parent",
    "code_guidance",        "code_provenance",   "transaction_batches",
    "investigation_path", "optimization_direction", "verification",
    "blocking_chain", "blocking_status"};
bool truth(const V &value) {
  if (value.null())
    return false;
  if (const auto *b = std::get_if<bool>(&value.data))
    return *b;
  if (const auto *a = std::get_if<A>(&value.data))
    return !a->empty();
  if (const auto *o = std::get_if<O>(&value.data))
    return !o->empty();
  if (const auto *s = std::get_if<std::string>(&value.data))
    return !s->empty();
  return real(value) != 0;
}
void append_unique(A &values, const V &item) {
  if (std::none_of(values.begin(), values.end(),
                   [&](const V &row) { return row.json() == item.json(); }))
    values.push_back(item);
}
V identify(V cause, const V &context, bool report=false, bool normalize=true, bool context_present=true) {
  cause = classify_lock(cause);
  const auto &hypothesis = f(cause, "state_hypothesis").null()
                               ? cause
                               : f(cause, "state_hypothesis");
  auto id = text(cause, "root_cause_id");
  if (id.empty())
    id = text(hypothesis, "mechanism");
  if (id.empty() && truth(f(cause, "primary_function")))
    id = "function_load";
  if (id.compare(0, 16, "scheduler_state_") == 0 ||
      id.compare(0, 7, "paired_") == 0 ||
      id.compare(0, 12, "fence_stage:") == 0 ||
      id.compare(0, 10, "pre_frame:") == 0) {
    auto typed = text(hypothesis, "mechanism");
    if (!typed.empty())
      id = typed;
  }
  V tid = f(cause, "root_cause_thread_id").null()
              ? f(cause, "thread_id")
              : f(cause, "root_cause_thread_id");
  const V* effective=&hypothesis;
  if(report&&!truth(f(cause,"state_hypothesis"))&&text(hypothesis,"mechanism").empty()) {
    const auto& candidates=rows(f(context,"hypotheses"));
    if(!candidates.empty()&&text(candidates.front(),"mechanism")==id)effective=&candidates.front();
  }
  const V *nested = effective;
  bool dependency = false;
  while (id == "sleep_dependency" &&
         text(*nested, "mechanism") == "sleep_dependency") {
    const auto &detail = f(*nested, "sleep_detail");
    const auto &child = f(detail, "root_cause");
    if (child.null())
      break;
    if (!f(detail, "blocker_thread_id").null())
      tid = f(detail, "blocker_thread_id");
    dependency = true;
    nested = &child;
    id = text(child, "mechanism").empty() ? id : text(child, "mechanism");
  }
  if (!f(f(cause, "investigation_parent"), "worker_tid").null()) {
    tid = f(f(cause, "investigation_parent"), "worker_tid");
    dependency = true;
  }
  const V *marks = &f(cause, "primary_function_markers");
  if (rows(*marks).empty())
    marks = &f(cause, "trace_markers");
  if (rows(*marks).empty())
    marks = &f(*effective, "trace_markers");
  const auto &hypotheses = rows(f(context, "hypotheses"));
  if (tid.null() && rows(*marks).empty() && !hypotheses.empty() &&
      id == text(hypotheses.front(), "mechanism"))
    tid = f(context, "thread_id");
  std::set<std::string> participants, dependencies;
  const auto scalar = [](const V &value) {
    return std::holds_alternative<std::string>(value.data) ? value.text()
                                                           : value.json();
  };
  if (!f(context, "thread_id").null())
    participants.insert(scalar(f(context, "thread_id")));
  const auto &raw = facts(context);
  for (const auto *key : {"android_frame_scope", "joint_frame_scope"}) {
    const auto &scope = f(raw, key);
    for (const auto *role : {"main_thread_id", "render_thread_id"})
      if (!f(scope, role).null())
        participants.insert(scalar(f(scope, role)));
    for (const auto &row : rows(f(scope, "thread_states")))
      if (!f(row, "thread_id").null())
        participants.insert(scalar(f(row, "thread_id")));
  }
  for (const auto *key : {"frame_thread_facts", "frame_composition_scopes",
                          "associated_render_functions"})
    for (const auto &row : rows(f(raw, key)))
      if (!f(row, "thread_id").null())
        participants.insert(scalar(f(row, "thread_id")));
  if(!f(raw,"_card_context_calls").null())
    card_call_groups(context,true,[&](const V& calls,const V*){
      for(const auto& row:rows(calls))if(!f(row,"thread_id").null())
        participants.insert(scalar(f(row,"thread_id")));
    });
  const auto &sleep = sleep_facts(context);
  for (const auto &row : rows(f(sleep, "blocker_ranking")))
    if (!f(row, "thread_id").null())
      dependencies.insert(scalar(f(row, "thread_id")));
  if (!f(f(sleep, "top_blocker"), "thread_id").null())
    dependencies.insert(scalar(f(f(sleep, "top_blocker"), "thread_id")));
  for (const auto &row : rows(f(raw, "causal_dependency_functions")))
    if (!f(row, "thread_id").null())
      dependencies.insert(scalar(f(row, "thread_id")));
  std::set<std::string> tids;
  if (!tid.null())
    tids.insert(scalar(tid));
  else
    for (const auto &marker : rows(*marks))
      if (!f(marker, "thread_id").null())
        tids.insert(scalar(f(marker, "thread_id")));
  bool participant =
      !tids.empty() &&
      std::all_of(tids.begin(), tids.end(), [&](const std::string &t) {
        return participants.count(t) != 0;
      });
  dependency = dependency || (!tids.empty() &&
                              std::all_of(tids.begin(), tids.end(),
                                          [&](const std::string &t) {
                                            return dependencies.count(t) != 0;
                                          }));
  if (text(cause, "analysis_context") == "pre_frame")
    participant = dependency = false;
  const auto scope_name = text(cause, "root_cause_scope");
  if(report&&std::get<O>(cause.data).count("root_cause_scope")&&
     scope_name!="unresolved"&&scope_name!="frame_thread"&&scope_name!="blocking_dependency")
    throw std::invalid_argument("invalid saved conclusion root_cause_scope");
  int scope = scope_name == "frame_thread"          ? 1
              : scope_name == "blocking_dependency" ? 2
                                                    : 0;
  const auto lock_kind = text(cause, "lock_kind").empty()
                             ? text(f(*effective, "wait_detail"), "lock_kind")
                             : text(cause, "lock_kind");
  char canonical[512];
  if (perfsage_conclusion_identity(id.c_str(), lock_kind.c_str(), participant,
                                   dependency, scope, canonical,
                                   sizeof(canonical), &scope))
    throw std::runtime_error("invalid frame conclusion identity");
  if (!tid.null()&&(!report||context_present))
    cause["root_cause_thread_id"] = tid;
  if(!report||context_present||scope!=0||std::get<O>(cause.data).count("root_cause_scope"))
  cause["root_cause_scope"] = scope == 1   ? "frame_thread"
                              : scope == 2 ? "blocking_dependency"
                                           : "unresolved";
  if ((!report||normalize)&&(canonical != text(cause, "root_cause_id")||
                            (report&&f(cause,"root_cause_id").null()))) {
    if (f(cause, "original_root_cause_id").null())
      cause["original_root_cause_id"] = f(cause, "root_cause_id");
    cause["root_cause_id"] = canonical;
  }
  if ((!report||normalize)&&!f(cause, "original_root_cause_id").null()) {
    A originals = rows(f(cause, "original_root_cause_ids"));
    const auto original = f(cause, "original_root_cause_id");
    if (std::none_of(originals.begin(), originals.end(), [&](const V &value) {
          return value.json() == original.json();
        }))
      originals.insert(originals.begin(), original);
    cause["original_root_cause_ids"] = originals;
  }
  return cause;
}
double impact_ms(const V &cause) {
  for (const auto *key :
       {"impact_duration_ms", "impact_duration_ns"})
    if (!f(cause, key).null() &&
        (std::holds_alternative<double>(f(cause, key).data) ||
         std::holds_alternative<I>(f(cause, key).data))) {
      const double value = real(f(cause, key));
      if (std::isfinite(value))
        return std::max(
            0., value / (std::string(key) == "impact_duration_ms" ? 1. : 1e6));
    }
  return -1;
}
A prioritize(const A &input, bool report=false, bool preserve_primary=false) {
  std::vector<double> packed;
  for (const auto &cause : input) {
    double bound = -1;
    if (impact_ms(cause) < 0 && truth(f(cause, "lock_group")) &&
        !rows(f(cause, "trace_markers")).empty()) {
      std::vector<Span> spans;
      bool valid = true;
      for (const auto &marker : rows(f(cause, "trace_markers"))) {
        if (!std::holds_alternative<I>(f(marker, "start_ns").data) ||
            !std::holds_alternative<I>(f(marker, "end_ns").data)) {
          valid = false;
          break;
        }
        spans.emplace_back(integer(marker, "start_ns"),
                           integer(marker, "end_ns"));
      }
      if (valid)
        bound = double(duration(std::move(spans))) / 1e6;
    }
    const bool frequency_observation=!report&&perfsage::analysis::frequency_source_explanation(cause)&&
        text(cause,"status")=="candidate";
    // Zero is the non-additive display amount of an unquantified cap
    // observation, not evidence that the observation should be discarded.
    packed.insert(packed.end(), {frequency_observation?-1.:impact_ms(cause), bound});
  }
  std::vector<I> positions(input.size() + 1);
  if (perfsage_prioritize_impacts(packed.data(), input.size(), preserve_primary,
                                  positions.data()))
    throw std::runtime_error("invalid supplementary impacts");
  A out;
  for (I n = 0; n < positions[0]; ++n) {
    auto row = input.at(std::size_t(positions[std::size_t(n + 1)]));
    if(!preserve_primary||n!=0)row["rank"] = n + 1;
    out.push_back(std::move(row));
  }
  return out;
}
V merge_details(V first, const V &extra, bool report=false) {
  static const auto report_details=[] {
    auto values=record_details;
    values.erase(std::remove(values.begin(),values.end(),"optimization_direction"),values.end());
    values.erase(std::remove(values.begin(),values.end(),"verification"),values.end());
    values.push_back("waiting_thread_id");return values;
  }();
  const auto& details=report?report_details:record_details;
  for (const auto *key : {"trace_markers", "baseline_trace_markers",
                          "semantic_tracks", "evidence_refs", "lock_event_refs"}) {
    if(report&&std::string(key)=="lock_event_refs")continue;
    A values = rows(f(first, key));
    for (const auto &value : rows(f(extra, key)))
      append_unique(values, value);
    if (!values.empty())
      first[key] = values;
  }
  if(report)for(const char* key:{"trace_event_refs","trace_relation_refs"}) {
    A values=rows(f(first,key));for(const auto& value:rows(f(extra,key)))append_unique(values,value);
    if(!values.empty())first[key]=std::move(values);
  }
  const auto detail = text(extra, "evidence");
  if (!detail.empty() &&
      text(first, "evidence").find(detail) == std::string::npos)
    first["evidence"] =
        (text(first, "evidence").empty() ? ""
                                         : text(first, "evidence") + "；") +
        "补充证据：" + detail;
  for (const auto &key : details)
    if (!truth(f(first, key.c_str())) && truth(f(extra, key.c_str())))
      first[key] = f(extra, key.c_str());
  A records = rows(f(first, "merged_explanations"));
  for (const auto &record : rows(f(extra, "merged_explanations")))
    append_unique(records, record);
  bool differs = text(extra, "root_cause_id") != text(first, "root_cause_id");
  for (const auto &key : details)
    if (!f(extra, key.c_str()).null() &&
        f(extra, key.c_str()).json() != f(first, key.c_str()).json())
      differs = true;
  for (const auto *key :
       {"impact_duration_ms", "root_cause", "thread_id", "lock_group",
        "request_id", "root_cause_scope", "root_cause_thread_id",
        "analysis_context", "source", "status"})
    if (!f(extra, key).null() && f(extra, key).json() != f(first, key).json())
      differs = true;
  if (differs) {
    O record;
    for (const auto *key :
         {"root_cause_id", "root_cause_scope", "root_cause", "source",
          "evidence", "impact_duration_ms", "thread_id", "lock_group",
          "request_id", "root_cause_thread_id", "analysis_context", "status",
          "original_root_cause_id", "trace_markers",
          "primary_function_markers"})
      if (std::get<O>(extra.data).count(key))
        record[key] = f(extra, key);
    for (const auto &key : details)
      if (std::get<O>(extra.data).count(key))
        record[key] = f(extra, key.c_str());
    append_unique(records, V(record));
  }
  if (!records.empty())
    first["merged_explanations"] = records;
  for (const auto *key :
       {"thread_id", "lock_group", "request_id", "root_cause_scope",
        "root_cause_thread_id", "original_root_cause_id"}) {
    const auto plural = std::string(key) + "s";
    A values = rows(f(first, plural.c_str()));
    for (const V *item : {static_cast<const V *>(&first), &extra}) {
      if (!f(*item, key).null())
        append_unique(values, f(*item, key));
      for (const auto &value : rows(f(*item, plural.c_str())))
        append_unique(values, value);
    }
    if (values.size() > 1 ||
        (!values.empty() && std::string(key) == "original_root_cause_id"))
      first[plural] = values;
  }
  A events = rows(f(first, "lock_events"));
  for (const auto &event : rows(f(extra, "lock_events")))
    append_unique(events, event);
  if (!events.empty())
    first["lock_events"] = events;
  return first;
}
bool placeholder(const std::string &title) {
  return perfsage_conclusion_placeholder(title.c_str())==1;
}
} // namespace
void coalesce_oh_build_explanations(Value& causes,const Value& finding,const ControlView& control) {
  operation_analysis::check_cancelled(control);
  auto* all=std::get_if<A>(&causes.data);if(!all)return;
  const auto source=text(finding,"source_id");if(source.empty())return;
  std::set<std::size_t> merged;
  for(std::size_t i=0;i<all->size();++i) {
    auto& specific=(*all)[i];
    if(text(specific,"root_cause_id")!="harmony_custom_build"||
        text(specific,"measurement_basis")!="exclusive_running"||
        !std::holds_alternative<I>(f(specific,"impact_duration_ns").data)||
        integer(specific,"impact_duration_ns")<=0)continue;
    const auto& markers=rows(f(specific,"trace_markers"));
    if(markers.size()!=1)continue; // No inference from truncated marker lists.
    const auto& ref=f(markers.front(),"source_function_ref");
    if(text(ref,"schema")!="native-work-function-ref/1"||
        text(ref,"field")!="native_frame_work_facts.functions"||text(ref,"source_id")!=source||
        integer(ref,"id",-1)<0||integer(ref,"thread_id",-1)<0||
        integer(ref,"end_ns")<=integer(ref,"start_ns"))continue;
    for(std::size_t j=0;j<all->size();++j) {
      const auto& generic=(*all)[j];
      if(i==j||merged.count(j)||text(generic,"root_cause_id")!="oh_ui_build_execution"||
          text(generic,"measurement_basis")!="exclusive_running"||
          !std::holds_alternative<I>(f(generic,"impact_duration_ns").data)||
          integer(generic,"impact_duration_ns")!=integer(specific,"impact_duration_ns")||
          integer(generic,"thread_id",-1)!=integer(ref,"thread_id",-2))continue;
      const auto& references=rows(f(f(generic,"investigation_detail"),"references"));
      if(references.size()!=1)continue;
      const auto& candidate=references.front();
      if(integer(candidate,"call_id",-2)!=integer(ref,"id",-1)||
          integer(candidate,"start_ns",-2)!=integer(ref,"start_ns",-1)||
          integer(candidate,"end_ns",-2)!=integer(ref,"end_ns",-1))continue;
      // Same original source/thread/call/range and exact measured self work.
      // This is not a global alias between build, lazy-build and reuse roots.
      if(f(specific,"code_provenance").null()&&!f(generic,"code_provenance").null())
        specific["code_provenance"]=f(generic,"code_provenance");
      merged.insert(j);
    }
  }
  if(merged.empty())return;
  A kept;kept.reserve(all->size()-merged.size());
  for(std::size_t i=0;i<all->size();++i)if(!merged.count(i))kept.push_back(std::move((*all)[i]));
  causes=std::move(kept);
}
namespace {
A merge_conclusion_rows(const A& input,const ControlView& control,bool report=false) {
  if(input.size()<2)return input;
  std::map<std::string, I> codes;
  const auto code = [&](const V &value) {
    const auto key = std::holds_alternative<std::string>(value.data)
                         ? "text:" + value.text()
                         : "value:" + value.json();
    const auto found = codes.find(key);
    if (found != codes.end())
      return found->second;
    const I next = I(codes.size());
    codes.emplace(key, next);
    return next;
  };
  std::vector<std::string> names;
  std::vector<I> packed, markers, identities;
  for (std::size_t i = 0; i < input.size(); ++i) {
    const auto &cause = input[i];
    const auto &hypothesis = f(cause, "state_hypothesis").null()
                                 ? cause
                                 : f(cause, "state_hypothesis");
    auto mechanism = text(cause, "root_cause_id");
    if (mechanism.empty())
      mechanism = text(hypothesis, "mechanism");
    if (mechanism.empty() && truth(f(cause, "primary_function")))
      mechanism = "function_load";
    names.push_back(mechanism);
    O qualifier;
    bool identity_valid = true;
    const auto qualify = [&](const std::string &key, V value) {
      if (key == "thread_id" || key == "owner_tid")
        value = std::holds_alternative<std::string>(value.data)
                    ? value
                    : V(value.json());
      const auto found = qualifier.find(key);
      if (found != qualifier.end() && found->second.json() != value.json())
        identity_valid = false;
      else
        qualifier[key] = value;
    };
    for (const auto *key :
         {"thread_id", "request_id", "transaction", "file", "owner_tid", "lock_group"})
      if (!f(cause, key).null())
        qualify(key, f(cause, key));
    for (const auto *family : {"network_detail", "gc_detail", "wait_detail",
                               "investigation_detail", "state_hypothesis"}) {
      const auto &detail = truth(f(hypothesis, family)) ? f(hypothesis, family)
                                                        : f(cause, family);
      for (const auto *key :
           {"request_id", "transaction", "file", "owner_tid", "gc_id"})
        if (!f(detail, key).null())
          qualify(key, f(detail, key));
    }
    const V *evidence = &f(cause, "primary_function_markers");
    if (rows(*evidence).empty())
      evidence = &f(cause, "trace_markers");
    if (rows(*evidence).empty())
      evidence = &f(hypothesis, "trace_markers");
    std::vector<I> prepared;
    bool valid = true;
    for (const auto &marker : rows(*evidence)) {
      if (f(marker, "thread_id").null() || text(marker, "name").empty() ||
          !std::holds_alternative<I>(f(marker, "start_ns").data) ||
          !std::holds_alternative<I>(f(marker, "end_ns").data) ||
          integer(marker, "end_ns") <= integer(marker, "start_ns")) {
        valid = false;
        break;
      }
      auto tid = f(marker, "thread_id");
      if (!std::holds_alternative<std::string>(tid.data))
        tid = tid.json();
      const auto& ref=f(marker,"source_function_ref");
      const auto& source=f(marker,"source_id").null()?f(ref,"source_id"):f(marker,"source_id");
      const auto& call_id=f(marker,"source_call_id").null()?f(ref,"id"):f(marker,"source_call_id");
      if(!source.null()&&!f(ref,"source_id").null()&&source.json()!=f(ref,"source_id").json()) {
        valid=false;break;
      }
      const auto& original_name=text(marker,"original_name").empty()?f(marker,"name"):f(marker,"original_name");
      const auto marker_name=source.null()&&call_id.null()?original_name:
          V(A{source,original_name,call_id});
      prepared.insert(prepared.end(),
                      {I(i), code(tid), code(marker_name),
                       integer(marker, "start_ns"), integer(marker, "end_ns")});
    }
    auto status = text(cause, "status");
    if (status.empty())
      status = text(cause, "evidence_status");
    if (status.empty())
      status = text(hypothesis, "status");
    const bool llm = text(cause, "source") == "llm" ||
                     text(cause, "source") == "codrax" ||
                     (report?text(cause,"mechanism"):mechanism) == "llm_candidate";
    bool coarse = text(cause, "source") == "trace_mechanism" ||
                  text(cause, "source") == "deterministic_explanation" ||
                  text(cause, "source") == "deterministic_public_mechanism" ||
                  text(cause, "source") == "trace_interval_work";
    for (const auto *key : {"network_detail", "gc_detail", "wait_detail",
                            "state_hypothesis", "explanation_of_primary", "lock_group"})
      if (truth(f(cause, key)))
        coarse = false;
    // Frequency sources belong to a particular thread and Running interval.
    // A coarse merge can otherwise copy a worker parent onto the main source.
    if(!report&&perfsage::analysis::frequency_source_explanation(cause))coarse=false;
    if(!f(cause,"measurement_basis").null()&&text(cause,"measurement_basis")!="exclusive_running")coarse=false;
    const bool legacy_stage_cpu=text(cause,"source")=="deterministic_oh_frame_stage"&&
        f(cause,"measurement_basis").null()&&text(cause,"scheduler_state")=="running"&&
        text(f(cause,"investigation_detail"),"accounting")=="innermost_observed_stage_partition";
    bool exact_stage=(text(cause,"source")=="deterministic_oh_frame_stage"||coarse)&&
        (text(cause,"measurement_basis")=="exclusive_running"||legacy_stage_cpu)&&status=="supported"&&
        !truth(f(cause,"markers_truncated"));
    for(const auto* key:{"network_detail","gc_detail","wait_detail","state_hypothesis","explanation_of_primary","lock_group"})
      if(truth(f(cause,key)))exact_stage=false;
    // Event identity compares observed CPU time even when the ranking uses
    // equivalent work. A regression delta never identifies an absolute stage.
    const auto& detail=f(hypothesis,"function_detail");
    const bool equivalent=mechanism=="function_load"&&!f(detail,"equivalent_exclusive_running_ns").null()&&
        f(detail,"equivalent_exclusive_running_delta_ns").null();
    const auto measured_ns=equivalent?double(integer(detail,"exclusive_running_ns")):
        report&&std::holds_alternative<I>(f(cause,"impact_duration_ns").data)?
        double(integer(cause,"impact_duration_ns")):impact_ms(cause)*1e6;
    if((truth(f(cause,"primary_function"))||exact_stage)&&std::isfinite(measured_ns)&&
        measured_ns>0&&measured_ns<double(std::numeric_limits<I>::max()))
      identities.insert(identities.end(),{I(i),std::numeric_limits<I>::max(),I(report?std::nearbyint(measured_ns):std::llround(measured_ns))});
    const auto scope = text(cause, "root_cause_scope");
    packed.insert(packed.end(),
                  {qualifier.empty() ? -1 : code(V(qualifier)),
                   code(f(cause, "root_cause")),
                   truth(f(cause, "primary_function")) ? 1 : 0, exact_stage ? 2 : coarse ? 1 : 0,
                   !llm && !mechanism.empty() && status != "candidate" &&
                           mechanism != "candidate" &&
                           mechanism != "excluded_by_constraint"
                       ? 1
                       : 0,
                   !rows(*evidence).empty() && valid && identity_valid && !truth(f(cause,"markers_truncated")) ? 1 : 0,
                   scope == "frame_thread"          ? 1
                   : scope == "blocking_dependency" ? 2
                                                    : 0});
    if (valid)
      markers.insert(markers.end(), prepared.begin(), prepared.end());
    for (const auto &entry : qualifier)
      identities.insert(identities.end(),
                        {I(i), code(V(entry.first)), code(entry.second)});
  }
  std::vector<const char *> strings;
  for (const auto &name : names)
    strings.push_back(name.c_str());
  std::vector<std::string> labels;labels.reserve(input.size());
  for(const auto& cause:input)labels.push_back(text(cause,"root_cause"));
  std::vector<const char*> titles;for(const auto& title:labels)titles.push_back(title.c_str());
  std::vector<I> owners(input.size()), actions(input.size()),
      sources(input.size());
  if (perfsage_merge_conclusions(strings.data(), titles.data(), packed.data(), input.size(),
                                 markers.data(), markers.size() / 5,
                                 identities.data(), identities.size() / 3,
                                 owners.data(), actions.data(), sources.data()))
    throw std::runtime_error("invalid supplementary evidence merge");
  A merged;
  std::map<I, std::size_t> positions;
  for (std::size_t i = 0; i < input.size(); ++i) {
    operation_analysis::check_cancelled(control);
    if (owners[i] == I(i)) {
      auto row = input[i];
      if (sources[i] != I(i)) {
        row["root_cause_id"] =
            f(input.at(std::size_t(sources[i])), "root_cause_id");
        if (f(row, "original_root_cause_id").null())
          row["original_root_cause_id"] = f(input[i], "root_cause_id");
      }
      positions[I(i)] = merged.size();
      merged.push_back(std::move(row));
    } else if (actions[i] == 1) {
      auto &row = merged.at(positions.at(owners[i]));
      row = merge_details(std::move(row), input[i],report);
    }
  }
  return merged;
}
}
Value merge_frame_explanations(const Value &existing, const Value &causes,
                               const Value &context,
                               const ControlView &control) {
  operation_analysis::check_cancelled(control);
  const auto lock_measurements=measured_locks(context,control);
  A input,contexts,existing_roots,added_roots;
  for(const auto& value:rows(existing))
    (truth(f(value,"context_only"))?contexts:existing_roots).push_back(value);
  for(const auto& value:rows(causes))
    (truth(f(value,"context_only"))?contexts:added_roots).push_back(value);
  for (const auto &value : existing_roots)
    for (auto row : split_lock(value,context,lock_measurements,control))
      input.push_back(identify(std::move(row), context));
  for (const auto &value : prioritize(added_roots))
    for (auto row : split_lock(value,context,lock_measurements,control))
      input.push_back(identify(std::move(row), context));
  if (input.empty())
    return contexts;
  A merged=merge_conclusion_rows(input,control);
  for (auto &row : merged)
    row = classify_lock(std::move(row));
  merged = prioritize(merged);
  const bool concrete =
      std::any_of(merged.begin(), merged.end(), [](const V &row) {
        const auto title = text(row, "root_cause"),
                   status = text(row, "status");
        return !title.empty() && !placeholder(title) &&
               status != "insufficient" && status != "candidate" &&
               status != "unavailable";
      });
  if (concrete)
    merged.erase(std::remove_if(merged.begin(), merged.end(),
                                [](const V &row) {
                                  return placeholder(text(row, "root_cause"));
                                }),
                 merged.end());
  for (std::size_t i = 0; i < merged.size(); ++i)
    merged[i]["rank"] = I(i + 1);
  for(auto& context:contexts)merged.push_back(std::move(context));
  return merged;
}

namespace {
// Report projection groups saved markers only. Analysis split_lock above owns
// new measured attribution; invoking it here would change existing reports.
A split_saved_lock(const V& value) {
  auto cause=classify_lock(value);const auto id=text(cause,"root_cause_id"),kind=text(cause,"lock_kind");
  if(id!="android_monitor_wait"&&id!="lock_contention")return A{cause};
  if(id=="lock_contention"&&kind!="java_monitor"&&kind!="art_runtime_lock"&&kind!="mixed_java_locks")return A{cause};
  struct Group{std::string kind,key;A markers;};std::vector<Group> groups;
  for(const auto& event:lock_events(rows(f(cause,"trace_markers")))) {
    auto found=std::find_if(groups.begin(),groups.end(),[&](const auto& group){return group.kind==event.kind&&group.key==event.key;});
    if(found==groups.end()){groups.push_back({event.kind,event.key,{}});found=groups.end()-1;}
    for(const auto& marker:rows(f(cause,"trace_markers")))
      if(text(marker,"name")==text(event.event,"marker")&&f(marker,"start_ns").json()==f(event.event,"start_ns").json()&&
         f(marker,"end_ns").json()==f(event.event,"end_ns").json()){found->markers.push_back(marker);break;}
  }
  if(groups.empty()||(groups.size()==1&&id=="lock_contention"))return A{cause};
  A output;
  for(const auto& group:groups) {
    auto row=cause;
    row["root_cause_id"]="java_lock_"+sha256_bytes("("+repr(group.kind)+", "+repr(group.key)+")").substr(0,12);
    row["root_cause"]=group.kind=="art_runtime_lock"?lock_title(group.kind,group.key):"Java Monitor锁竞争";
    row["lock_kind"]=group.kind;row["lock_group"]=A{group.kind,group.key};row["trace_markers"]=group.markers;
    row["impact_duration_ms"]=groups.size()==1?f(cause,"impact_duration_ms"):V();
    row["evidence"]="锁等待："+group.key+"；观测到 "+std::to_string(group.markers.size())+" 个等待片段，位置及持锁线程见关键证据";
    output.push_back(classify_lock(std::move(row)));
  }
  return output;
}
A saved_lock_owners(const V& context,const V& markers) {
  A output;
  for(const auto& event:lock_events(rows(markers))) {
    if(f(event.event,"owner_tid").null())continue;
    const auto tid=integer(event.event,"owner_tid");
    V record=O{{"thread_id",tid},{"marker",f(event.event,"marker")},
      {"start_ns",f(event.event,"start_ns")},{"end_ns",f(event.event,"end_ns")},
      {"activity_status","not_observed"},{"states_ns",O{}}};
    for(const auto& segment:rows(f(sleep_facts(context),"segments"))) {
      if(text(segment,"blocked_function")!=text(event.event,"marker"))continue;
      if(!f(event.event,"start_ns").null()&&!f(event.event,"end_ns").null()&&
         std::min(real(f(event.event,"end_ns")),real(f(segment,"end_ns")))<=
         std::max(real(f(event.event,"start_ns")),real(f(segment,"start_ns"))))continue;
      bool found=false;
      for(const auto& node:rows(f(f(segment,"wakeup_source_graph"),"nodes")))
        if(f(node,"thread_id").json()==V(tid).json()) {
          record["activity_status"]="observed";record["states_ns"]=truth(f(node,"states_ns"))?f(node,"states_ns"):V(O{});
          found=true;break;
        }
      if(found)break;
    }
    append_unique(output,record);
  }
  return output;
}
}
Value project_saved_report_conclusions(const Value& request,const ControlView& control) {
  operation_analysis::check_cancelled(control);
  const auto action=text(request,"action");const auto& context=f(request,"context");
  const bool present=truth(f(request,"context_present"));A output;
  if(action=="marker_statistics")output=prepare_frame_marker_statistics(request,control).items();
  else if(action=="marker_profiles")output=prepare_frame_marker_profiles(f(request,"profiles"),control).items();
  else if(action=="lock_owners")output=saved_lock_owners(context,f(request,"markers"));
  else if(action=="identify"||action=="merge"||action=="append") {
    const auto& causes=rows(f(request,"causes"));
    if(action=="identify") {
      for(const auto& cause:causes)output.push_back(identify(cause,context,true,truth(f(request,"normalize")),present));
    } else if(action=="merge") {
      for(const auto& cause:causes)output.push_back(identify(cause,context,true,true,present));
      output=merge_conclusion_rows(output,control,true);
    } else {
      const auto count=integer(request,"existing_count",-1);
      if(count<0||std::size_t(count)>causes.size())throw std::invalid_argument("invalid saved conclusion boundary");
      const bool preserve=truth(f(request,"preserve_primary"));A extras;
      for(std::size_t i=0;i<causes.size();++i) {
        auto cause=identify(causes[i],context,true,false,present);
        if(i>=std::size_t(count))extras.push_back(std::move(cause));
        else if(preserve&&i==0)output.push_back(classify_lock(std::move(cause)));
        else for(auto row:split_saved_lock(cause))output.push_back(std::move(row));
      }
      for(const auto& cause:prioritize(extras,true))for(auto row:split_saved_lock(cause)) {
        row["rank"]=I(output.size()+1);output.push_back(std::move(row));
      }
      for(auto& row:output)row=identify(std::move(row),context,true,true,present);
      output=merge_conclusion_rows(output,control,true);
      for(auto& row:output)row=classify_lock(std::move(row));
      output=prioritize(output,true,count>0&&preserve);
      const bool concrete=std::any_of(output.begin(),output.end(),[](const V& row){
        const auto title=text(row,"root_cause"),status=text(row,"status");
        return !title.empty()&&!placeholder(title)&&status!="insufficient"&&status!="candidate"&&status!="unavailable";
      });
      if(concrete) {
        const auto end=std::remove_if(output.begin(),output.end(),[](const V& row){return placeholder(text(row,"root_cause"));});
        if(end!=output.end()) {
          output.erase(end,output.end());for(std::size_t i=0;i<output.size();++i)output[i]["rank"]=I(i+1);
        }
      }
    }
  } else throw std::invalid_argument("unsupported saved report projection action: "+action);
  return O{{"rows",std::move(output)}};
}

namespace {
A mechanism_causes(const V &finding, const std::vector<Candidate>* baseline,
                   const std::vector<Candidate> &own,
                   const V &policy) {
  std::vector<const Candidate*> ordered;ordered.reserve(own.size());
  for(const auto& row:own)ordered.push_back(&row);
  std::stable_sort(ordered.begin(), ordered.end(),
                   [](const Candidate* a, const Candidate* b) {
                     return a->impact != b->impact ? a->impact > b->impact
                                                 : a->id < b->id;
                   });
  std::map<std::string,I> references;
  if(baseline)for(const auto& row:*baseline)references[row.id]=row.impact;
  A out;
  std::set<std::pair<std::string,I>> emitted;
  for (const auto* candidate : ordered) {
    const auto& row=*candidate;
    const I tid=row.marks.empty()?integer(finding,"thread_id"):integer(row.marks.front(),"thread_id");
    if (row.impact < threshold(finding, policy) || !emitted.emplace(row.id,tid).second)
      continue;
    std::string evidence = row.marker.empty() ? row.detail : row.marker + " " +
                           fixed(double(row.measured) / 1e6) + " ms，" +
                           std::to_string(row.calls) + " 次";
    if (!row.marker.empty() && !row.detail.empty())
      evidence += "；" + row.detail;
    const auto base = references.find(row.id);
    if (base != references.end())
      evidence += std::string(row.id=="harmony_custom_build"?"；基线全部 BuildItem 合计 ":"；基线 ")+
                  fixed(double(base->second) / 1e6) + " ms";
    out.push_back(classify_lock(
        O{{"root_cause", row.title},
          {"root_cause_id", row.id},
          {"rank", I(out.size() + 2)},
          {"evidence", evidence},
          {"source_url", row.source},
          {"impact_duration_ms",
           double(std::nearbyint(double(row.impact) / 10000)) / 100.},
          {"impact_duration_ns", row.impact},
          {"source", "trace_mechanism"},
          {"impact_kind","measured"},{"impact_is_additive",false},
          {"measurement_basis",row.measurement=="running"?"exclusive_running":row.measurement},
          {"scheduler_state",row.measurement},
          {"trace_markers", row.marks}}));
    if(!row.marks.empty()&&integer(row.marks.front(),"thread_id")!=integer(finding,"thread_id")) {
      out.back()["thread_id"]=f(row.marks.front(),"thread_id");
      out.back()["thread_role"]="render";
    }
    annotate_candidate(out.back(),row);
  }
  return out;
}
extern "C" const char *perfsage_public_mechanisms_baseline();
const V &public_registry() {
  static const V value = []() {
    const std::string raw =
        R"registry({"guidance":{"aosp_render_state_sync":{"direction":"沿已观测的syncFrameState子调用定位状态同步或资源更新的实际CPU贡献；没有对应调用证据时不指定纹理或GPU为原因。","end_line":216,"line":169,"verification":"比较同工作负载的Running贡献及实际子调用，避免把嵌套时长重复求和。"},"aosp_render_sync_wait":{"direction":"先检查同帧RenderThread的运行、调度和外部等待证据；同步等待可能在context.draw前解除，不建议仅据等待时长删除同步。","end_line":92,"line":82,"verification":"核对同帧等待结束、DrawFrames结束与实际绘制分支；不能用等待返回时间替代GPU/Fence信号时间。"},"art_app_image_update_cpu":{"direction":"沿实际子调用核对DexCache位置修补、注册及字符串处理；不将整个阶段命名为类初始化或磁盘读入。","end_line":1824,"line":1753,"verification":"区分Running、锁等待和IO，按区间并集计量，保留更新失败分支；没有实际等待证据不追加锁或存储根因。"},"jit_compile":{"direction":"核对点位中的方法、编译kind和dex来源，沿实际子调用区分编译与缓存整理；跨线程影响须另有调度或等待依赖证据，不凭JIT线程名称推断。","end_line":222,"line":176,"verification":"对照同操作相同方法的实测Running及编译模式；确认完整B/E与调度覆盖，不能用墙钟或模型推断替代CPU测量。"},"oh_ffrt_executor_cpu":{"direction":"检查执行区间中的实际调用及任务提交方。只有具备同一进程、任务生命周期和等待依赖证据时，才将任务CPU贡献归因到等待它的关键帧；不能仅凭gid相同修改队列。","end_line":258,"line":229,"verification":"分别比较执行Running、任务就绪与依赖区间；确认FFRT追踪开关及采集完整性，未观测到任务不作不存在判断。"},"oh_hardware_commit_execution":{"direction":"检查提交任务内实际Running调用及输出有效性/drop分支；缺少同一任务的投递和启动身份时，只保留阶段事实，不建议调整队列或Fence实现。","end_line":321,"line":265,"verification":"分别验证Repaint正向分支、输出/层身份和Fence信号；releaseFence移交不等于完成。"},"oh_rs_command_execution":{"direction":"区分事务等待、缓存、跳号和命令执行；只有同一发送方PID/index及调用证据完整时才调查对应应用更新，不能把命令消费当作反序列化。","end_line":1435,"line":1372,"verification":"核对完整事务批次和精确发送身份；格式错误不保留部分关联。"},"oh_ui_layout_execution":{"direction":"检查已测量的布局任务及节点调用；只有映射到具体业务调用后再考虑减少重复布局或同步工作，不从FlushLayoutTask名称推断节点过多。","end_line":155,"line":129,"verification":"对相同操作比较布局任务次数、CPU贡献与结果正确性；不承诺固定收益。"},"oh_ui_render_task_execution":{"direction":"检查UI渲染更新任务中的实际耗时调用；应用侧更新不等于RS统一渲染耗时，不能据此建议修改RS或GPU。","end_line":246,"line":229,"verification":"分开核对UI更新、事务消费和RS渲染的原始事实。"}},"lifecycle":{"async_input_sources":[{"blob":"00bd11bb3d2835820cf709daa035bfa72047a6a7","commit":"0f54bbf905b0cb7323577d281f015d65e0a91487","end_line":697,"finish_line":1072,"line":682,"path":"interfaces/native/innerkits/src/hitrace_meter.cpp","repository":"https://github.com/openharmony/hiviewdfx_hitrace"},{"blob":"63394dce9c743ab2b4ea60ef1bcb8c6712a64da2","commit":"c21254d8454983973be49ccf67953899c41bd467","end_line":503,"line":442,"path":"smartperf_host/trace_streamer/src/filter/slice_filter.cpp","repository":"https://gitee.com/openharmony/developtools_smartperf_host"}],"async_observations_abi":1,"block_sites_abi":1,"boundaries":["typed request/reply endpoints plus observed actor incarnation and actual Sleep/D/IO intersections; nested callbacks use thread transaction context, not time-nearest replies","FFRT gid is process-local; complete execution slices do not prove readiness or task completion","recursive source investigation shares the caller query budget and excludes ancestor observations"],"contract":"public-lifecycle/1","ffrt_block_sites":[{"blob":"7e2d58258539233c1bcf0722e0880d3311c9ea30","end_line":153,"label":"提交依赖检查路径","line":144,"path":"src/dm/sdependence_manager.cpp","tag":"dep"},{"blob":"7e2d58258539233c1bcf0722e0880d3311c9ea30","end_line":181,"label":"子任务等待调用路径","line":155,"path":"src/dm/sdependence_manager.cpp","tag":"chd"},{"blob":"7e2d58258539233c1bcf0722e0880d3311c9ea30","end_line":238,"label":"数据依赖等待调用路径","line":215,"path":"src/dm/sdependence_manager.cpp","tag":"dat"},{"blob":"b327846ffeaff3fdb918a9035145f2ba6e73b734","end_line":474,"label":"文件描述符等待调用路径","line":466,"path":"src/eu/io_poller.cpp","tag":"fd"},{"blob":"0d76938d4e4a4d0c64689753f77224b4ab773ad3","end_line":246,"label":"互斥锁等待调用路径","line":240,"path":"src/sync/mutex.cpp","tag":"mtx"},{"blob":"9315fe130fb3d5d9c4a6dd60098c27aaeff67b1b","end_line":115,"label":"共享锁等待调用路径","line":108,"path":"src/sync/shared_mutex.cpp","tag":"smx"},{"blob":"6eb5eaf18c6bfe4217a0c2c5529bc9a238700a9d","end_line":55,"label":"休眠调用路径","line":51,"path":"src/sync/sleep.cpp","tag":"slp"},{"blob":"6eb5eaf18c6bfe4217a0c2c5529bc9a238700a9d","end_line":79,"label":"主动让出调用路径","line":64,"path":"src/sync/sleep.cpp","tag":"yld"},{"blob":"e60f705b7b85d4a73c3294696252b050613e9750","end_line":105,"label":"条件变量等待调用路径","line":93,"path":"src/sync/wait_queue.cpp","tag":"cnd"},{"blob":"e60f705b7b85d4a73c3294696252b050613e9750","end_line":166,"label":"条件变量限时等待调用路径","line":148,"path":"src/sync/wait_queue.cpp","tag":"cnt"}],"ffrt_block_source":{"applicability":"upstream_reference_not_vendor_build_mapping","commit":"8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b","repository":"https://github.com/openharmony/resourceschedule_ffrt.git"},"ffrt_identity_source":{"blob":"dec67a70381760de641e190855503c235733666b","commit":"8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b","line":136,"path":"include/tm/task_base.h","repository":"https://github.com/openharmony/resourceschedule_ffrt.git"},"ffrt_wake_source":{"blob":"6eaa144537bb73f13116e1e4811c129a2fd7cc9a","commit":"8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b","end_line":565,"fast_path_line":500,"path":"src/eu/co_routine.cpp","repository":"https://github.com/openharmony/resourceschedule_ffrt.git","wake_line":555},"ipc_source":{"blob":"1c1b6f30a428d46fa26d541de4a361d9440dee30","commit":"2827a4a16b0340ecd07c2d5a6c89991799b362bb","path":"libs/binder/IPCThreadState.cpp","reply_line":1518,"repository":"https://android.googlesource.com/platform/frameworks/native","wait_dispatch_line":1162},"native_abi":1,"task_context_abi":1},"mechanisms":[{"boundary":"确认同帧主线程同步等待；不能据此断言GPU慢、等待覆盖整个DrawFrames或已经物理送显。","id":"aosp_render_sync_wait","source":"aosp-hwui","symbol":"DrawFrameTask::postAndWait","title":"UI与渲染线程同步等待"},{"boundary":"仅计算Running交集；状态同步可能涉及多种工作，不能只据函数名断言GPU或纹理上传。","id":"aosp_render_state_sync","source":"aosp-hwui","symbol":"DrawFrameTask::syncFrameState","title":"渲染状态同步CPU执行"},{"boundary":"需要同线程UITaskScheduler上下文及完整区间；不据此断言节点过多或具体业务触发。","id":"oh_ui_layout_execution","source":"oh-arkui","symbol":"UITaskScheduler::FlushLayoutTask","title":"应用布局任务CPU执行"},{"boundary":"应用渲染更新任务不等于应用有独立RenderThread，也不等于RS合成或硬件呈现。","id":"oh_ui_render_task_execution","source":"oh-arkui","symbol":"UITaskScheduler::FlushRenderTask","title":"应用渲染任务CPU执行"},{"boundary":"ProcessCommandUni处理已取得的事务命令，不把它统称反序列化；没有事务身份链不能归因某个应用。","id":"oh_rs_command_execution","source":"oh-rs","symbol":"RSMainThread::ProcessCommandForUniRender","title":"RS事务命令处理CPU执行"},{"boundary":"只解释提交任务内实测Running；CommitLayers不证明Repaint已执行、Fence已完成或面板已送显；阶段间空隙不是已证实的排队延迟。","id":"oh_hardware_commit_execution","source":"oh-hardware","symbol":"RSHardwareThread::CommitAndReleaseLayers","title":"硬件层提交CPU执行"},{"boundary":"仅统计完整FFRT执行点内的实测Running；提交点P[sq_]不是执行，缺点位不代表未执行，不从任务号或线程名推定业务、依赖或排队原因。","id":"oh_ffrt_executor_cpu","source":"oh-ffrt","symbol":"FFRT_TASK_BEGIN / FFRT_EXECUTOR_TASK_BEGIN","title":"FFRT执行任务CPU占用"},{"boundary":"仅解释被分析线程上完整JIT compiling方法/kind/dex点位内的Running并集；含编译前后处理，不等于纯机器码生成时长或编译成功。其他线程JIT活动不能据时间重叠归因关键帧，缺点位不代表没有编译。","id":"jit_compile","source":"aosp-art-jit","symbol":"JitCompiler::CompileMethod","title":"JIT 编译占用关键帧"},{"boundary":"只解释被分析线程AppImage:Updating内实测Running；应用镜像是ART运行时镜像，不是图片解码。不能从阶段名称推定磁盘IO、所有类加载、更新成功或版本劣化。","id":"art_app_image_update_cpu","source":"aosp-art-class-linker","symbol":"AppImageLoadingHelper::Update","title":"应用镜像更新CPU执行"},{"boundary":"仅识别被分析线程上完整的JIT::Compiler frontend/backend执行点；排他Running不包含子调用，不把JIT::Compile外层投递或等待当作编译；不凭后台线程活跃归因当前帧。","guidance":{"direction":"沿实际编译任务核对前后端贡献；其他线程影响须另有依赖证据。","end_line":88,"line":71,"verification":"分别验证Running、等待、子调用、完整性及线程身份，不推断编译成功或可避免性。"},"id":"jit_compile","source":"oh-ark-jit","symbol":"JitTask::Optimize / JitTask::Finalize","title":"JIT 编译占用关键帧"}],"producer_name_contract":{"boundaries":["optional three lowercase hex uint64 chain/span/parent values are metadata, not evidence of a causal edge","D/I/C/M output levels differ from raw B/E/S/F/C event types","decimal tag-bit positions are two/four digits, optionally followed by custom arguments","unknown envelopes and malformed IDs do not become supported mechanisms"],"scope":"borrowed semantic-name view for reviewed public mechanisms and FFRT markers only; raw facts, async endpoint identity and other scanners unchanged","source":{"blob":"00bd11bb3d2835820cf709daa035bfa72047a6a7","commit":"0f54bbf905b0cb7323577d281f015d65e0a91487","format_lines":[605,706],"path":"interfaces/native/innerkits/src/hitrace_meter.cpp","repository":"https://github.com/openharmony/hiviewdfx_hitrace","tag_lines":[791,845]},"version":"hitrace-semantic-name/1"},"schema":"codrax-public-mechanism-baseline/1","scope":"Reviewed public source reference; not a vendor build mapping or a complete P5/P6 implementation","sources":{"aosp-art-class-linker":{"blob":"b14eaae51b6df81d003f62157dcf868005e261a7","commit":"ed6c006bd06ae060bd9698fd2cb25c4865512ec3","license":"Apache-2.0","path":"runtime/class_linker.cc","reference":"android-16.0.0_r1","repository":"https://android.googlesource.com/platform/art","url":"https://android.googlesource.com/platform/art/+/ed6c006bd06ae060bd9698fd2cb25c4865512ec3/runtime/class_linker.cc"},"aosp-art-jit":{"blob":"4ae3cd1f88b605012d49fabc87e1e17bbe1b4663","commit":"ed6c006bd06ae060bd9698fd2cb25c4865512ec3","license":"Apache-2.0","path":"compiler/jit/jit_compiler.cc","reference":"android-16.0.0_r1","repository":"https://android.googlesource.com/platform/art","url":"https://android.googlesource.com/platform/art/+/ed6c006bd06ae060bd9698fd2cb25c4865512ec3/compiler/jit/jit_compiler.cc"},"aosp-hwui":{"blob":"826d00e1f32f5fdc13b827ecfdd31a1c625e6d26","commit":"99b01a65cc4c104933788b3143285ab6bae65827","license":"Apache-2.0","path":"libs/hwui/renderthread/DrawFrameTask.cpp","reference":"android-16.0.0_r1","repository":"https://github.com/aosp-mirror/platform_frameworks_base.git","url":"https://github.com/aosp-mirror/platform_frameworks_base/blob/99b01a65cc4c104933788b3143285ab6bae65827/libs/hwui/renderthread/DrawFrameTask.cpp"},"oh-ark-jit":{"blob":"20770fc85c62e57044e8d115be55e074e42d02ce","commit":"35b51e259efb5e5e6f762250c7add4941ceae757","license":"Apache-2.0","path":"ecmascript/jit/jit_task.cpp","reference":"OpenHarmony-6.0-Release","repository":"https://github.com/openharmony/arkcompiler_ets_runtime","url":"https://github.com/openharmony/arkcompiler_ets_runtime/blob/35b51e259efb5e5e6f762250c7add4941ceae757/ecmascript/jit/jit_task.cpp"},"oh-arkui":{"blob":"76cc96723cdbd48426bfa3a90250425868e9c47c","commit":"36e564869291f147d2675c1098dae483eca47ba5","license":"Apache-2.0","path":"frameworks/core/pipeline_ng/ui_task_scheduler.cpp","reference":"OpenHarmony-6.0-Release","repository":"https://github.com/openharmony/arkui_ace_engine.git","url":"https://github.com/openharmony/arkui_ace_engine/blob/36e564869291f147d2675c1098dae483eca47ba5/frameworks/core/pipeline_ng/ui_task_scheduler.cpp"},"oh-ffrt":{"blob":"00ab510f4874f680c6f63bd7634da9453f12e9aa","commit":"8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b","license":"Apache-2.0","path":"include/dfx/trace/ffrt_trace.h","reference":"OpenHarmony-6.0-Release","repository":"https://github.com/openharmony/resourceschedule_ffrt.git","url":"https://github.com/openharmony/resourceschedule_ffrt/blob/8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b/include/dfx/trace/ffrt_trace.h"},"oh-hardware":{"blob":"8041e3a5d23e656e15c1d7d96cf6ee04428b62e1","commit":"0fa4396a14a9717472a45ca45f184338760f720a","license":"Apache-2.0","path":"rosen/modules/render_service/core/pipeline/hardware_thread/rs_hardware_thread.cpp","reference":"OpenHarmony-6.0-Release","repository":"https://github.com/openharmony/graphic_graphic_2d.git","url":"https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/hardware_thread/rs_hardware_thread.cpp"},"oh-rs":{"blob":"b309501b3aa5739b8b7e5c3e940bec135faa032d","commit":"0fa4396a14a9717472a45ca45f184338760f720a","license":"Apache-2.0","path":"rosen/modules/render_service/core/pipeline/main_thread/rs_main_thread.cpp","reference":"OpenHarmony-6.0-Release","repository":"https://github.com/openharmony/graphic_graphic_2d.git","url":"https://github.com/openharmony/graphic_graphic_2d/blob/0fa4396a14a9717472a45ca45f184338760f720a/rosen/modules/render_service/core/pipeline/main_thread/rs_main_thread.cpp"}},"verification":{"evidence":"Pinned Git source bodies and trace macros inspected; native positive/negative tests required for release","reviewed_on":"2026-10-15","runtime_llm":false},"version":"public-mechanisms/10-ark-runtime-execution"})registry";
    if (sha256_bytes(raw) != perfsage_public_mechanisms_baseline())
      throw std::runtime_error(
          "public mechanism metadata differs from compiled registry");
    return parse_json(raw);
  }();
  return value;
}
extern "C" int perfsage_transaction_identities(const char *const *, std::size_t,
                                               std::uint64_t *, std::size_t,
                                               std::size_t *);
const std::map<std::string, std::string> work_titles = {
    {"network_dns", "DNS解析耗时"},
    {"network_connect", "网络连接建立耗时"},
    {"network_tls", "TLS握手耗时"},
    {"network_response_wait", "网络响应等待"},
    {"network_transfer", "网络响应接收耗时"},
    {"network_processing", "网络响应处理耗时"},
    {"network_wait", "网络等待阻塞关键路径"},
    {"database_query", "数据库执行耗时"},
    {"database_lock", "数据库连接或锁等待"},
    {"storage_sync", "文件持久化等待"},
    {"database_commit", "数据库事务提交耗时"},
    {"json_parse", "JSON解析耗时"},
    {"data_serialize", "数据序列化耗时"},
    {"compression", "数据压缩或解压耗时"},
    {"crypto", "加解密计算耗时"},
    {"data_sort", "数据排序耗时"},
    {"object_allocation", "对象分配耗时"},
    {"runtime_pause", "运行时暂停等待"},
    {"memory_page_fault", "缺页处理耗时"},
    {"memory_direct_reclaim", "直接内存回收耗时"},
    {"aosp_render_sync_wait", "UI与渲染线程同步等待"},
    {"aosp_render_state_sync", "UI与渲染线程状态同步执行"},
    {"oh_ui_layout_execution", "UI布局任务"},
    {"oh_ui_render_task_execution", "UI渲染更新任务"},
    {"oh_rs_command_execution", "RS渲染指令"},
    {"oh_hardware_commit_execution", "硬件层提交"},
    {"oh_ffrt_executor_cpu", "FFRT任务"},
    {"jit_compile", "JIT编译CPU执行"},
    {"art_app_image_update_cpu", "应用镜像更新CPU执行"}};

V public_cause(const V &witness, const V &finding) {
  const auto &spec = public_registry();
  const auto id = text(witness, "mechanism");
  const V *rule = nullptr;
  for (const auto &row : rows(f(spec, "mechanisms")))
    if (text(row, "id") == id &&
        (text(witness,"source_key").empty()||text(row,"source")==text(witness,"source_key"))) {
      rule = &row;break;
    }
  if (!rule)
    throw std::runtime_error("unregistered public mechanism");
  const auto &source = f(f(spec, "sources"), text(*rule, "source").c_str());
  const auto &guide = f(*rule,"guidance").null()?f(f(spec, "guidance"), id.c_str()):f(*rule,"guidance");
  auto location =
      f(guide, "line").null()
          ? text(source, "url")
          : text(source, "url") + "#L" + std::to_string(integer(guide, "line"));
  V code_location =
      O{{"repository", f(source, "repository")},
        {"commit", f(source, "commit")},
        {"blob", f(source, "blob")},
        {"path", f(source, "path")},
        {"symbol", f(*rule, "symbol")},
        {"line", f(guide, "line")},
        {"end_line", f(guide, "end_line")},
        {"url", location},
        {"applicability", "upstream_reference_not_vendor_build_mapping"}};
  A markers;
  for (const auto &row : rows(f(witness, "markers")))
    markers.emplace_back(O{{"name", f(row, "name")},
                           {"thread_id", f(row, "thread_id")},
                           {"start_ns", f(row, "start_ns")},
                           {"end_ns", f(row, "end_ns")}});
  // Public recognizers own semantic identity; execution uses the same
  // per-call exclusive projection as ordinary function causes.
  const bool oh=id.rfind("oh_",0)==0;
  OhLoad load;
  const I impact=exclusive_marker_running(finding,markers,{},oh?&load:nullptr);
  V cause =
      O{{"root_cause", f(*rule, "title")},
        {"root_cause_id", id},
        {"source", "deterministic_public_mechanism"},
        {"supplementary", true},
        {"evidence", text(*rule, "title") + "；实测状态贡献 " +
                         fixed(double(impact) / 1e6) +
                         " ms；" + text(*rule, "boundary")},
        {"impact_duration_ms", double(impact) / 1e6},{"impact_duration_ns",impact},
        {"impact_kind","measured"},{"impact_is_additive",false},{"measurement_basis","exclusive_running"},
        {"scheduler_state","running"},
        {"measurement_context",O{{"inclusive_running_ns",f(witness,"impact_ns")},{"is_additive",false}}},
        {"thread_id", f(finding, "thread_id")},
        {"start_ns", f(finding, "start_ns")},
        {"end_ns", f(finding, "end_ns")},
        {"trace_markers", markers},
        {"source_url", f(source, "url")},
        {"code_provenance",
         O{{"baseline", f(spec, "version")},
           {"commit", f(source, "commit")},
           {"path", f(source, "path")},
           {"symbol", f(*rule, "symbol")},
           {"applicability", "upstream_reference_not_vendor_build_mapping"}}},
        {"code_guidance", O{{"status", "investigation_direction"},
                            {"implementation_locations", A{code_location}},
                            {"direction", f(guide, "direction")},
                            {"verification", f(guide, "verification")},
                            {"code_change_approved", false},
                            {"device_source_location_verified", false}}}};
  if(oh) {
    auto [title,measurement]=load.describe(work_titles.at(id));
    cause["root_cause"]=std::move(title);
    cause["evidence"]=measurement+"；"+text(*rule,"boundary");
  }
  if(id=="jit_compile")runtime_contributors(cause,finding,id);
  if (id == "oh_rs_command_execution") {
    A batches;
    auto members=[](const auto& identities) {
      A rows;for(const auto& identity:identities)rows.emplace_back(O{
        {"sender_pid",I(identity.first)},{"transaction_index",std::to_string(identity.second)}});
      return rows;
    };
    for(const auto& marker:markers) {
      perfsage::RsTransactionSelection selection;
      const auto valid=perfsage::rs_transaction_selection(text(marker,"name"),selection);
      batches.emplace_back(O{{"status",valid?"valid":"malformed"},
        {"members",members(selection.selected)},{"deferred_members",members(selection.deferred)},
        {"index_skip_members",members(selection.index_skip)},{"execution_claim",false}});
    }
    cause["transaction_batches"] = batches;
  }
  if (id == "oh_ffrt_executor_cpu") {
    const auto &scenario = f(facts(finding), "scenario_evidence");
    V detail =
        O{{"task_lifecycles", f(scenario, "task_lifecycles").null()
                                  ? V(A{})
                                  : f(scenario, "task_lifecycles")},
          {"task_block_observations",
           f(scenario, "task_block_observations").null()
               ? V(A{})
               : f(scenario, "task_block_observations")},
          {"async_observations", f(scenario, "async_observations").null()
                                     ? V(A{})
                                     : f(scenario, "async_observations")}};
    for (const auto &task : rows(f(detail, "task_lifecycles")))
      if (truth(f(task, "lock_resumption_context"))) {
        cause["evidence"] = text(cause, "evidence") +
                            "；另有关联锁调用后的任务执行观测间隔，详见恢复证据"
                            "；不等于锁持有、纯阻塞或排队时长";
        detail["lock_context_boundary"] =
            "supplementary_context_not_root_or_scope_impact";
        break;
      }
    cause["investigation_detail"] = detail;
  }
  return cause;
}
A linked_stage_causes(const V &finding, const V &policy, bool ledger=false) {
  A out;
  const auto &evidence = f(facts(finding), "scenario_evidence");
  const I start = integer(finding, "start_ns"),
          end = integer(finding, "end_ns"), tid = integer(finding, "thread_id"),
          minimum = std::max<I>(
              1, I(real(f(policy, "explanation_min_duration_ms"), 1) * 1e6));
  const auto emit = [&](const std::string &id, const std::string &title,
                        std::vector<Span> spans, const std::string &source,
                        V detail, A marks, A tracks) {
    spans = unite(std::move(spans));
    I impact = duration(spans);
    if (impact < minimum)
      return;
    detail["intervals"] = span_rows(spans);
    out.emplace_back(O{{"root_cause", title},
                       {"root_cause_id", id},
                       {"source", "deterministic_explanation"},
                       {"supplementary", true},
                       {"evidence", title + "；影响时长 " +
                                        fixed(double(impact) / 1e6) + " ms"},
                       {"impact_duration_ms", double(impact) / 1e6},
                       {"thread_id", tid},
                       {"start_ns", start},
                       {"end_ns", end},
                       {"source_url", source},
                       {"trace_markers", marks},
                       {"investigation_detail", detail},
                       {"semantic_tracks", tracks}});
  };
  const auto timestamp = [](const V &value) -> I {
    if (!std::holds_alternative<I>(value.data) || value.integer() < 0 ||
        value.integer() > 9007199254740991LL)
      throw std::invalid_argument("invalid linked timestamp");
    return value.integer();
  };
  for (const auto &record : rows(f(evidence, "records"))) {
    const auto family = text(record, "family");
    if ((family == "task" && !ledger) || family == "ipc" || family == "lock" || (ledger && family=="resource_limit"))
      continue;
    try {
      const auto &relation = f(record, "relationship");
      const auto identity = f(record, "id");
      const auto expected = family == "task" ? "await_result" : family == "presentation"     ? "frame_submission"
                            : family == "input"          ? "input_frame"
                            : family == "runtime"        ? "gc_pause"
                            : family == "resource_limit" ? "resource_limit"
                                                         : "";
      if (expected[0] == '\0' || text(relation, "kind") != expected ||
          integer(relation, "waiting_thread_id", -1) != tid ||
          identity.null() ||
          f(relation, "identity").json() != identity.json() ||
          rows(f(record, "evidence_refs")).empty() ||
          rows(f(relation, "intervals")).empty())
        continue;
      std::vector<Span> links;
      for (const auto &row : rows(f(relation, "intervals"))) {
        const I a = timestamp(f(row, "start_ns")),
                b = timestamp(f(row, "end_ns"));
        if (b <= a)
          throw std::invalid_argument("invalid linked interval");
        if (std::min(end, b) > std::max(start, a))
          links.emplace_back(std::max(start, a), std::min(end, b));
      }
      links = unite(std::move(links));
      if (links.empty())
        continue;
      if(family=="task") {
        const I submitted=timestamp(f(record,"submitted_ns")),ready=timestamp(f(record,"ready_ns")),
                begin=timestamp(f(record,"start_ns")),finish=timestamp(f(record,"end_ns"));
        if(submitted<=ready&&ready<=begin&&begin<=finish) {
          const O detail{{"id",identity},{"family",family},{"evidence_refs",f(record,"evidence_refs")}};
          emit("task_dependency_wait","任务依赖等待",intersect(links,{{submitted,ready}}),"",detail,{},{});
          emit("task_queue_wait","任务排队等待",intersect(links,{{ready,begin}}),"",detail,{},{});
        }
        continue;
      }
      if (family == "resource_limit") {
        const auto kind = text(record, "kind");
        static const std::map<std::string, std::pair<std::string, std::string>>
            limits{{"thermal", {"温控频率上限限制", "thermal_frequency_limit"}},
                   {"power_cap", {"功耗频率上限限制", "power_frequency_limit"}},
                   {"cpu_quota", {"CPU配额限制等待", "cgroup_cpu_throttled"}},
                   {"frequency_cap", {"限频", "cpu_frequency_limits"}}};
        const auto definition = limits.find(kind);
        if(kind=="frequency_cap"&&text(f(finding,"frame_analysis"),"schema")=="frame-work-analysis/1")continue;
        if (definition == limits.end() ||
            text(record, "evidence_kind") != definition->second.second)
          continue;
        const I a = timestamp(f(record, "start_ns")),
                b = timestamp(f(record, "end_ns"));
        if (b <= a)
          continue;
        if (kind != "cpu_quota" &&
            !(timestamp(f(record, "frequency_cap")) > 0 &&
              timestamp(f(record, "frequency_cap")) <
                  timestamp(f(record, "reference_frequency"))))
          continue;
        std::set<I> cpus;
        for (const auto &cpu : rows(f(record, "cpus")))
          cpus.insert(cpu.integer());
        std::vector<Span> states;
        A running;
        for (const auto &row : rows(f(record, "target_states")))
          if (text(row, "state") ==
                  std::string(kind == "cpu_quota" ? "runnable" : "running") &&
              (kind == "cpu_quota" || cpus.count(integer(row, "cpu")))) {
            states.emplace_back(timestamp(f(row, "start_ns")),
                                timestamp(f(row, "end_ns")));
            running.push_back(row);
          }
        const auto overlap =
            intersect(links, intersect({{a, b}}, unite(std::move(states))));
        V detail = O{{"id", identity},
                     {"evidence_refs", f(record, "evidence_refs")},
                     {"metric", "active_limit_overlap"}};
        if (kind == "frequency_cap") {
          detail["frequency_cap"] = f(record, "frequency_cap");
          detail["reference_frequency"] = f(record, "reference_frequency");
          detail["limit_origin"] = "unknown";
          detail["optimization_benefit_ms"] = V();
        }
        const std::size_t previous = out.size();
        auto identity_text = std::holds_alternative<std::string>(identity.data)
                                 ? identity.text()
                                 : identity.json();
        emit("resource_" + kind, definition->second.first, overlap,
             "https://www.kernel.org/doc/html/latest/trace/events-power.html",
             detail, {},
             A{O{{"key", "resource:" + identity_text},
                 {"name", "资源限制"},
                 {"events", A{O{{"name", definition->second.first},
                                {"start_ns", a},
                                {"end_ns", b}}}}}});
        if (out.size() == previous)
          continue;
        auto &cause = out.back();
        cause["evidence"] = definition->second.first + "；关键线程覆盖时长 " +
                            fixed(impact_ms(cause)) + " ms";
        if (kind == "frequency_cap") {
          A clipped;
          for (const auto &row : running)
            for (const auto &interval : overlap) {
              I left = std::max(integer(row, "start_ns"), interval.first),
                right = std::min(integer(row, "end_ns"), interval.second);
              if (right > left) {
                auto copy = row;
                copy["start_ns"] = left;
                copy["end_ns"] = right;
                clipped.push_back(copy);
              }
            }
          const auto estimate =
              savings(clipped,
                      rows(f(f(facts(finding), "resource_context"),
                             "cpu_frequency_intervals")),
                      real(f(record, "reference_frequency")), a, b,
                      real(f(record, "frequency_cap")));
          auto &info = cause["investigation_detail"];
          info["status"] = estimate.covered ? "estimated" : "unavailable";
          info["saved_ns"] = estimate.covered ? V(estimate.saved) : V();
          info["covered_running_ns"] = estimate.covered;
          info["total_running_ns"] = estimate.total;
          info["reference_frequency"] = f(record, "reference_frequency");
          info["model"] = "linear_frequency_scaling";
          info["assumptions"] = "同等工作量、频率线性折算；不估算缓存、IPC或核"
                                "心架构差异；缺频点不折算";
          info["reference_kind"] = "previous_uncapped_ceiling";
          info["active_limit_overlap_ms"] = f(cause, "impact_duration_ms");
          info["optimization_benefit_ms"] =
              estimate.covered ? V(double(estimate.saved) / 1e6) : V();
          cause["impact_duration_ms"] =
              estimate.covered ? double(estimate.saved) / 1e6 : 0.;
          if (estimate.covered)
            cause["evidence"] =
                "限频；影响时长（估算） " +
                fixed(double(estimate.saved) / 1e6) + " ms；恢复频率上限 " +
                std::to_string(integer(record, "reference_frequency")) +
                " 可节省 " + fixed(double(estimate.saved) / 1e6) +
                " ms；仅折算同CPU达到限频上限的Running；与供给不足估算不可相加";
          else
            cause["evidence"] = text(cause, "evidence") +
                                "；不限频可节省时长未确认：缺少达到上限的实际频"
                                "点证据，覆盖时长不等于收益";
        }
        continue;
      }
      std::vector<std::tuple<std::string, std::string, I, I>> stages;
      std::string source =
          "https://perfetto.dev/docs/data-sources/cpu-scheduling";
      if (family == "runtime") {
        bool affected = false;
        for (const auto &value : rows(f(record, "affected_tids")))
          affected = affected || value.integer(-1) == tid;
        if (text(record, "kind") != "stop_the_world" || !affected)
          continue;
        stages.emplace_back("runtime_gc_pause", "运行时GC暂停",
                            timestamp(f(record, "start_ns")),
                            timestamp(f(record, "end_ns")));
        source = "https://github.com/openharmony/arkcompiler_ets_runtime";
      } else {
        const bool present = family == "presentation";
        if (text(record, "association") != (present
                                                ? "submission_fence_identity"
                                                : "event_frame_identity") ||
            f(record, "frame_id").null() ||
            f(record, present ? "fence_id" : "event_id").null())
          continue;
        const auto &scope = f(finding, "scope");
        V frame;
        for (const auto *field :
             {"do_frame_vsync_id", "frame_id", "frame_number"})
          if (!f(scope, field).null()) {
            frame = f(scope, field);
            break;
          }
        const auto scalar = [](const V &value) {
          return std::holds_alternative<std::string>(value.data) ? value.text()
                                                                 : value.json();
        };
        if (!frame.null() && scalar(frame) != scalar(f(record, "frame_id")))
          continue;
        if (present)
          source = "https://perfetto.dev/docs/data-sources/gpu";
        static const std::map<std::string, std::string> labels{
            {"gpu", "GPU关键路径执行耗时"},
            {"composition", "合成处理耗时"},
            {"display", "显示端等待"},
            {"render", "渲染线程处理耗时"},
            {"app_draw", "应用绘制耗时"},
            {"input_queue", "输入事件排队等待"},
            {"input_dispatch", "输入事件分发耗时"},
            {"input_handler", "输入事件处理耗时"}};
        for (const auto &stage : rows(f(record, "stages"))) {
          const auto key = text(stage, "kind");
          const bool valid =
              present
                  ? (key == "gpu" || key == "composition" || key == "display" ||
                     key == "render" || key == "app_draw")
                  : (key == "input_queue" || key == "input_dispatch" ||
                     key == "input_handler");
          if (!valid)
            throw std::invalid_argument("invalid linked stage kind");
          const I a = timestamp(f(stage, "start_ns")),
                  b = timestamp(f(stage, "end_ns"));
          if (b <= a)
            throw std::invalid_argument("invalid linked stage interval");
          stages.emplace_back(family + "_" + key, labels.at(key), a, b);
        }
      }
      for (const auto &stage : stages) {
        const I a = std::get<2>(stage), b = std::get<3>(stage);
        if (b < a)
          throw std::invalid_argument("invalid lifecycle interval");
        const auto identity_text =
            std::holds_alternative<std::string>(identity.data)
                ? identity.text()
                : identity.json();
        const bool cpu_stage=family!="runtime"&&
            (std::get<0>(stage)=="presentation_render"||std::get<0>(stage)=="presentation_app_draw"||
             std::get<0>(stage)=="presentation_composition"||std::get<0>(stage)=="input_input_dispatch"||
             std::get<0>(stage)=="input_input_handler");
        const auto previous=out.size();
        emit(std::get<0>(stage), std::get<1>(stage), intersect(links, {{a, b}}),
             source,
             O{{"id", identity},
               {"family", family},
               {"evidence_refs", f(record, "evidence_refs")}},
             A{},
             A{O{{"key", family + ":" + identity_text},
                 {"name",
                  std::string("关联") + (family == "presentation" ? "送显"
                                         : family == "input"      ? "输入"
                                                                  : "运行时")},
                 {"events", A{O{{"name", std::get<1>(stage)},
                                {"start_ns", a},
                                {"end_ns", b}}}}}});
        if(cpu_stage&&out.size()>previous) {
          auto& context=out.back();context["context_only"]=true;context["status"]="context_only";
          context["stage_elapsed_ns"]=duration(intervals(f(f(context,"investigation_detail"),"intervals")));
          context["evidence"]=text(context,"root_cause")+"；阶段耗时仅作上下文，不参与根因排序。";
          context["impact_duration_ms"]=V();context["impact_duration_ns"]=V();
          context["evidence_kind"]="stage_context";context["measurement_basis"]="associated_stage_elapsed";
        }
      }
    } catch (const std::invalid_argument &) {
    }
  }
  return out;
}

struct WorkRule {
  std::string id, title, source;
  I selector;
};
const std::vector<WorkRule> work_rules = {
    {"database_query", "数据库执行耗时",
     "https://www.sqlite.org/lang_transaction.html", 1},
    {"database_lock", "数据库连接或锁等待",
     "https://www.sqlite.org/lang_transaction.html", 28},
    {"storage_sync", "文件持久化等待",
     "https://www.sqlite.org/lang_transaction.html", 28},
    {"database_commit", "数据库事务提交耗时",
     "https://www.sqlite.org/lang_transaction.html", 31},
    {"json_parse", "JSON解析耗时",
     "https://github.com/openharmony/arkcompiler_ets_runtime", 1},
    {"data_serialize", "数据序列化耗时",
     "https://github.com/openharmony/arkcompiler_ets_runtime", 1},
    {"compression", "数据压缩或解压耗时",
     "https://perfetto.dev/docs/data-sources/cpu-scheduling", 1},
    {"crypto", "加解密计算耗时",
     "https://perfetto.dev/docs/data-sources/cpu-scheduling", 1},
    {"data_sort", "数据排序耗时",
     "https://perfetto.dev/docs/data-sources/cpu-scheduling", 1},
    {"object_allocation", "对象分配耗时",
     "https://github.com/openharmony/arkcompiler_ets_runtime", 1},
    {"runtime_pause", "运行时暂停等待",
     "https://github.com/openharmony/arkcompiler_ets_runtime", 28},
    {"memory_page_fault", "缺页处理耗时",
     "https://perfetto.dev/docs/data-sources/cpu-scheduling", 31},
    {"memory_direct_reclaim", "直接内存回收耗时",
     "https://perfetto.dev/docs/data-sources/cpu-scheduling", 31},
};

A function_work_causes(const V &finding, const V &policy,
                       const ControlView &control) {
  const auto &functions = rows(f(facts(finding), "functions"));
  const I start = integer(finding, "start_ns"),
          end = integer(finding, "end_ns"), tid = integer(finding, "thread_id"),
          minimum = 1;
  const auto measured=exclusive_calls(f(facts(finding),"functions"),control);
  std::vector<I> packed, states, selectors;
  for (const auto &rule : work_rules)selectors.push_back(rule.selector);
  static const std::vector<std::string> names{"running", "runnable", "sleep",
                                              "d", "io"};
  for (std::size_t i = 0; i < functions.size(); ++i) {
    operation_analysis::check_cancelled(control);
    const auto &function = functions[i];
    const auto name = std::string(perfsage::hitrace_name(text(function, "name")));
    const I mask = analysis::supplementary_marker_mask(name);
    const bool work = !perfsage::non_stack_marker(
                   name, flag(f(function, "async_marker"))),
               eligible = work && flag(f(function, "marker_complete"), true) &&
                          integer(function, "thread_id", tid) == tid;
    if (!(mask && eligible))
      continue;
    const I position = I(packed.size() / 6);
    packed.insert(packed.end(),
                  {I(i), integer(function, "start_ns"),
                   integer(function, "end_ns"), mask, eligible, 0});
    const auto &intervals = f(function, "state_intervals_ns");
    for (std::size_t state = 0; state < names.size(); ++state)
      for (const auto &span : rows(f(intervals, names[state].c_str()))) {
        auto values =
            std::holds_alternative<O>(span.data)
                ? Span{integer(span, "start_ns"), integer(span, "end_ns")}
            : rows(span).size() >= 2
                ? Span{rows(span)[0].integer(), rows(span)[1].integer()}
                : Span{0, 0};
        states.insert(states.end(),
                      {position, I(state), values.first, values.second});
      }
  }
  PerfsageSupplementaryScope request{2,
                                     start,
                                     end,
                                     minimum,
                                     packed.data(),
                                     packed.size() / 6,
                                     states.data(),
                                     states.size() / 4,
                                     selectors.data(),
                                     selectors.size(),
                                     nullptr,
                                     0};
  void *raw = nullptr;
  if (perfsage_analyze_supplementary_work(&request, &raw))
    throw std::runtime_error("native function work scope rejected");
  std::unique_ptr<void, decltype(&perfsage_supplementary_free)> handle(
      raw, perfsage_supplementary_free);
  const I *columns[4] = {};
  std::size_t sizes[4] = {};
  if (perfsage_supplementary_columns(handle.get(), columns, sizes))
    throw std::runtime_error("native function work result rejected");
  std::map<I, A> spans, markers;
  for (std::size_t i = 0; i < sizes[1]; i += 3)
    spans[columns[1][i]].emplace_back(
        O{{"start_ns", columns[1][i + 1]}, {"end_ns", columns[1][i + 2]}});
  for (std::size_t i = 0; i < sizes[2]; i += 2) {
    const I code = columns[2][i];
    const auto &function = functions.at(std::size_t(columns[2][i + 1]));
    I a = integer(function, "start_ns"), b = integer(function, "end_ns");
    if (code < I(work_rules.size())) {
      a = std::max(start, a);
      b = std::min(end, b);
    }
    markers[code].emplace_back(O{{"thread_id", tid},
                                 {"name", f(function, "name")},
                                 {"start_ns", a},
                                 {"end_ns", b}});
    const auto reference=work_function_reference(finding,function,tid);
    if(!reference.null()) {
      markers[code].back()["source_id"]=f(reference,"source_id");
      markers[code].back()["source_function_ref"]=reference;
    }
  }
  A output;
  for (std::size_t i = 0; i < sizes[0]; i += 3) {
    const I code = columns[0][i], inclusive = columns[0][i + 1],
            calls = columns[0][i + 2];
    I impact=inclusive;
    const bool execution=code<I(work_rules.size())&&(work_rules.at(std::size_t(code)).selector&1)&&
        work_rules.at(std::size_t(code)).id!="runtime_pause";
    if(execution) {
      impact=0;std::set<std::string> seen;
      for(const auto& function:functions) {
        const auto key=measurement_key(function),name=std::string(perfsage::hitrace_name(text(function,"name")));
        const auto amount=measured.find(key);
        if(integer(function,"thread_id",tid)==tid&&amount!=measured.end()&&
            (analysis::supplementary_marker_mask(name)&(I(1)<<code))&&seen.insert(key).second)impact+=amount->second.running;
      }
    }
    if(impact<threshold(finding,policy))continue;
    std::string id, title, source;
    V detail;
    if (code < I(work_rules.size())) {
      const auto &rule = work_rules.at(std::size_t(code));
      id = rule.id;
      title = rule.title;
      source = rule.source;
      detail = O{{"calls", calls}};
      if(execution){detail[work_rules.at(std::size_t(code)).selector==1?"inclusive_running_ns":"inclusive_state_union_ns"]=inclusive;
        detail["measurement_basis"]="exclusive_running";detail["context_only_inclusive_amount"]=true;}
    }
    if(!execution)detail["intervals"] = spans[code];
    output.emplace_back(
        O{{"root_cause", title},
          {"root_cause_id", id},
          {"source", "deterministic_explanation"},
          {"supplementary", true},
          {"evidence", title + "；影响时长 " + fixed(double(impact) / 1e6) +
                           " ms" +
                           (code < I(work_rules.size())
                                ? "；调用 " + std::to_string(calls) + " 次"
                                : "")},
          {"impact_duration_ms", double(impact) / 1e6},
          {"impact_duration_ns",impact},{"impact_kind","measured"},{"impact_is_additive",false},
          {"measurement_basis",execution?"exclusive_running":"observed_state_union"},
          {"scheduler_state", execution ? "running" : "mixed"},
          {"thread_id", tid},
          {"start_ns", start},
          {"end_ns", end},
          {"source_url", source},
          {"trace_markers", markers[code]},
          {"investigation_detail", detail},
          {"semantic_tracks", A{}}});
  }
  return output;
}
A investigated_causes(const V &, const V &, const ControlView &, I depth = 0);
A scenario_causes(const V &finding, const V &policy, const ControlView &control,
                  I depth) {
  A records;
  for(const auto& record:rows(f(f(facts(finding), "scenario_evidence"), "records")))
    if(text(record,"family")!="ipc")records.push_back(record);
  A out;
  if (records.empty())
    return out;
  const I start = integer(finding, "start_ns"),
          end = integer(finding, "end_ns"), tid = integer(finding, "thread_id"),
          minimum = std::max<I>(
              1, I(real(f(policy, "explanation_min_duration_ms"), 1) * 1e6));
  std::vector<I> packed, links, states;
  std::vector<double> priorities;
  std::vector<V> priority_details;
  const auto timestamp = [](const V &value) -> I {
    if (!std::holds_alternative<I>(value.data) || value.integer() < 0 ||
        value.integer() > 9007199254740991LL)
      throw std::invalid_argument("invalid lifecycle timestamp");
    return value.integer();
  };
  for (std::size_t index = 0; index < records.size(); ++index) {
    operation_analysis::check_cancelled(control);
    const auto &record = records[index];
    const auto family = text(record, "family");
    const I code = family == "task"   ? 0
                   : family == "lock" ? 2
                                      : -1;
    I values[10] = {code, 0, 0, 0, 0, 0, 0, 0, 1, -1};
    double priority[6] = {};
    V priority_detail = O{};
    if (code >= 0) {
      try {
        const auto &relationship = f(record, "relationship");
        const auto expected = code == 2 ? "lock_owner_wakeup" : "await_result";
        if (text(relationship, "kind") != expected ||
            integer(relationship, "waiting_thread_id", -1) != tid ||
            f(record, "id").null() ||
            f(relationship, "identity").json() != f(record, "id").json() ||
            rows(f(record, "evidence_refs")).empty() ||
            rows(f(relationship, "intervals")).empty())
          throw std::invalid_argument("lifecycle identity missing");
        for (const auto &ref : rows(f(record, "evidence_refs")))
          if (!(std::holds_alternative<std::string>(ref.data) &&
                !ref.text().empty()) &&
              !(std::holds_alternative<I>(ref.data) && ref.integer() > 0))
            throw std::invalid_argument("invalid lifecycle reference");
        std::vector<I> own_links;
        for (const auto &interval : rows(f(relationship, "intervals"))) {
          I a = timestamp(f(interval, "start_ns")),
            b = timestamp(f(interval, "end_ns"));
          if (b <= a)
            throw std::invalid_argument("invalid lifecycle link interval");
          own_links.insert(own_links.end(), {I(index), a, b});
        }
        links.insert(links.end(), own_links.begin(), own_links.end());
        values[1] = 1;
        try {
          if (code == 0) {
            values[3] = timestamp(f(record, "submitted_ns"));
            values[4] = timestamp(f(record, "ready_ns"));
            values[5] = timestamp(f(record, "start_ns"));
            values[6] = timestamp(f(record, "end_ns"));
          } else {
            values[3] = values[4] = values[5] =
                timestamp(f(record, "start_ns"));
            values[6] = values[7] = timestamp(f(record, "end_ns"));
          }
          const auto &workers = rows(f(record, "worker_results"));
          values[2] =
              workers.empty() ? 0
              : std::any_of(workers.begin(), workers.end(),
                            [](const V &worker) {
                              return text(f(worker, "thread_identity"),
                                          "status") == "multiple_incarnations";
                            })
                  ? 2
                  : 1;
          if (values[2] == 1) {
            for (const auto &state : rows(f(record, "worker_states"))) {
              static const std::vector<std::string> names{"running", "runnable",
                                                          "sleep", "d", "io"};
              const auto found =
                  std::find(names.begin(), names.end(), text(state, "state"));
              if (found != names.end())
                states.insert(states.end(), {I(index), I(found - names.begin()),
                                             timestamp(f(state, "start_ns")),
                                             timestamp(f(state, "end_ns"))});
            }
            const auto &waiting = f(record, "waiting_context");
            std::set<std::string> levels, semantics;
            for (const auto &worker : workers) {
              const auto &context = f(worker, "resource_context");
              levels.insert(f(context, "target_scheduler_priority").json());
              semantics.insert(f(context, "priority_semantics").json());
            }
            const auto &blocker_context =
                f(workers.front(), "resource_context");
            const V blocker =
                        levels.size() == 1
                            ? f(blocker_context, "target_scheduler_priority")
                            : V(),
                    semantic = semantics.size() == 1
                                   ? f(blocker_context, "priority_semantics")
                                   : V();
            const auto waiting_semantic = text(waiting, "priority_semantics");
            I direction =
                waiting_semantic == "higher_number_is_higher" ? 2
                : waiting_semantic == "linux_sched_lower_number_is_higher" ||
                        waiting_semantic ==
                            "aosp_sched_lower_number_is_higher" ||
                        waiting_semantic ==
                            "harmony_sched_lower_number_is_higher"
                    ? 1
                    : 0;
            priority[0] = !f(waiting, "target_scheduler_priority").null();
            priority[1] = real(f(waiting, "target_scheduler_priority"));
            priority[2] = !blocker.null();
            priority[3] = real(blocker);
            priority[4] =
                !f(waiting, "priority_semantics").null() &&
                f(waiting, "priority_semantics").json() == semantic.json();
            priority[5] = double(direction);
            priority_detail =
                O{{"waiting_priority", f(waiting, "target_scheduler_priority")},
                  {"worker_priority", blocker},
                  {"priority_semantics", f(waiting, "priority_semantics")}};
          }
        } catch (const std::invalid_argument &) {
          values[2] = -1;
        }
      } catch (const std::invalid_argument &) {
      }
    }
    packed.insert(packed.end(), std::begin(values), std::end(values));
    priorities.insert(priorities.end(), std::begin(priority),
                      std::end(priority));
    priority_details.push_back(priority_detail);
  }
  PerfsageScenarioScope request{2,
                                start,
                                end,
                                minimum,
                                packed.data(),
                                records.size(),
                                links.data(),
                                links.size() / 3,
                                states.data(),
                                states.size() / 4,
                                priorities.data()};
  void *raw = nullptr;
  if (perfsage_analyze_scenarios(&request, &raw))
    throw std::runtime_error("native lifecycle scope rejected");
  std::unique_ptr<void, decltype(&perfsage_scenario_free)> handle(
      raw, perfsage_scenario_free);
  const I *columns[4] = {};
  std::size_t sizes[4] = {};
  if (perfsage_scenario_columns(handle.get(), columns, sizes))
    throw std::runtime_error("native lifecycle result rejected");
  std::map<I, A> spans;
  for (std::size_t index = 0; index < sizes[1]; index += 3)
    spans[columns[1][index]].emplace_back(O{{"start_ns", columns[1][index + 1]},
                                            {"end_ns", columns[1][index + 2]}});
  static const std::vector<std::pair<std::string, std::string>> stages{
      {"task_dependency_wait", "任务依赖等待"},
      {"task_queue_wait", "任务排队等待"}};
  std::vector<bool> specific_records(records.size(),false);
  for(std::size_t offset=0;offset<sizes[0];offset+=7)
    if(columns[0][offset+1]==11||columns[0][offset+1]==14)
      specific_records.at(std::size_t(columns[0][offset]))=true;
  static const std::vector<std::string> names{"running", "runnable", "sleep",
                                              "d", "io"};
  for (std::size_t index = 0; index < sizes[0]; index += 7) {
    operation_analysis::check_cancelled(control);
    const auto *row = columns[0] + index;
    const auto record_index = std::size_t(row[0]);
    const auto &record = records.at(record_index);
    const auto family = text(record, "family");
    const I stage = row[1];
    std::string key, title;
    V detail;
    A tracks;
    if (stage < 10) {
      if (stage < 0 || std::size_t(stage) >= stages.size())
        throw std::runtime_error("invalid lifecycle stage");
      key = stages[std::size_t(stage)].first;
      title = stages[std::size_t(stage)].second;
      detail = O{{"id", f(record, "id")},
                 {"family", family},
                 {"evidence_refs", f(record, "evidence_refs")}};
      const auto identity =
          std::holds_alternative<std::string>(f(record, "id").data)
              ? f(record, "id").text()
              : f(record, "id").json();
      tracks.emplace_back(
          O{{"key", family + ":" + identity},
            {"name", family == "task" ? "关联任务" : "关联IPC"},
            {"events",
             A{O{{"name", title}, {"start_ns", row[2]}, {"end_ns", row[3]}}}}});
    } else {
      const auto state = names.at(std::size_t(stage - 10));
      const auto label = state == "running" ? "执行耗时"
                         : state == "runnable"
                             ? (row[5] ? "优先级反转" : "CPU调度延迟")
                         : state == "io" ? "IO等待"
                                         : "阻塞等待";
      key = family + "_worker_" + state;
      title = (family == "task"  ? "异步任务"
               : "持锁关联线程") +
              std::string(label);
      detail = O{{"id", f(record, "id")},
                 {"worker_tid", f(record, "worker_tid")},
                 {"evidence_refs", f(record, "evidence_refs")}};
      if (state == "runnable")
        for (const auto &entry :
             std::get<O>(priority_details[record_index].data))
          detail[entry.first] = entry.second;
    }
    detail["intervals"] = spans[row[6]];
    for(const char* field:{"sent_ns","received_ns","start_ns","end_ns","reply_received_ns","source_positions","service_boundary","lifecycle_contract","ownership_boundary","waiting_thread_name","worker_thread_name"})
      if(!f(record,field).null())detail[field]=f(record,field);
    A worker_analysis;
    if(stage>=10)for(const auto& worker:rows(f(record,"worker_results"))) {
      auto label=text(record,"worker_thread_name");
      if(label.empty())label="线程"+std::to_string(integer(record,"worker_tid"));
      worker_analysis.push_back(worker_summary(worker,integer(worker,"start_ns"),integer(worker,"end_ns"),
          threshold(finding,policy),control,label,!specific_records[record_index]&&
              !excluded(finding,"thread_high_load")&&!excluded(finding,"function_load")));
    }
    if(!worker_analysis.empty())detail["worker_analysis"]=std::move(worker_analysis);
    if (family == "lock") {
      O dependency;
      for (const auto *field : {"marker", "wake_evidence", "owner_incarnation",
                                "ownership_boundary", "capability_provenance"})
        if (std::string(field) != "capability_provenance" ||
            !f(record, field).null())
          dependency[field] = f(record, field);
      detail["lock_dependency"] = dependency;
    }
    out.emplace_back(
        O{{"root_cause", title},
          {"root_cause_id", key},
          {"source", "deterministic_explanation"},
          {"supplementary", true},
          {"evidence",
           title + "；影响时长 " + fixed(double(row[4]) / 1e6) + " ms"},
          {"impact_duration_ms", double(row[4]) / 1e6},{"impact_duration_ns",row[4]},
          {"scheduler_state",stage>=10?names.at(std::size_t(stage-10)):"sleep"},
          {"waiting_thread_id",tid},{"thread_id",stage>=10?f(record,"worker_tid"):V(tid)},
          {"investigation_parent",O{{"family",family},{"id",f(record,"id")},{"worker_tid",f(record,"worker_tid")}}},
          {"start_ns", start},
          {"end_ns", end},
          {"source_url",
           family == "task"
               ? "https://github.com/openharmony/arkcompiler_ets_runtime"
               : "https://perfetto.dev/docs/data-sources/cpu-scheduling"},
          {"trace_markers", A{}},
          {"investigation_detail", detail},
          {"semantic_tracks", tracks}});
    if(family=="task"&&stage==10) {
      // The lifecycle proves the wait edge. Reuse its already-computed worker
      // verdict; Running alone must not manufacture a more specific cause.
      V root;I largest=-1;
      for(const auto& worker:rows(f(detail,"worker_analysis"))) {
        const auto& verdict=f(worker,"running_conclusion");
        if(text(verdict,"status")=="supported"&&integer(verdict,"impact_duration_ns")>largest) {
          root=verdict;largest=integer(verdict,"impact_duration_ns");
        }
      }
      const bool supported=!root.null();
      if(supported) {
        auto& function=root["function_detail"];
        if(!function.null()&&f(function,"exclusive_running_ns").null())
          function["exclusive_running_ns"]=f(function,"running_ns");
        root["candidate_impact_ns"]=f(root,"impact_duration_ns");
      }
      auto waiting=text(record,"waiting_thread_name"),worker=text(record,"worker_thread_name");
      if(waiting.empty())waiting="线程"+std::to_string(tid);
      if(worker.empty())worker="线程"+std::to_string(integer(record,"worker_tid"));
      const std::string mechanism=supported?"sleep_dependency":"synchronous_wait";
      const I impact=supported?std::min(row[4],wait_impact(root)):row[4];
      const V sleep=O{{"blocked_function",waiting},{"blocker_thread_id",f(record,"worker_tid")},
          {"blocker_thread_name",worker},{"contribution_ns",row[4]},{"root_cause",root}};
      const V verdict=O{{"mechanism",mechanism},{"status","supported"},{"thread_id",tid},
          {"source_id",f(finding,"source_id")},{"impact_duration_ns",impact},{"sleep_detail",sleep}};
      auto& cause=out.back();
      title=waiting+"被"+worker+"阻塞，"+(supported?hypothesis_title(root):"阻塞线程根因待确认");
      cause["root_cause_id"]=mechanism;cause["root_cause"]=title;cause["status"]="supported";
      cause["state_hypothesis"]=verdict;
      cause["impact_duration_ns"]=impact;cause["impact_duration_ms"]=double(impact)/1e6;
      cause["evidence"]=title+"；影响时长 "+fixed(double(impact)/1e6)+" ms"+
          (supported?"；"+wait_evidence(root):"；已实测服务线程Running，具体根因尚未确认");
    }
  }
  if (depth <
      std::max<I>(0,
                  std::min<I>(8, integer(policy, "explanation_max_depth", 3))))
    for (std::size_t offset = 0; offset < sizes[3]; ++offset) {
      const auto &record = records.at(std::size_t(columns[3][offset]));
      for (const auto &worker : rows(f(record, "worker_results"))) {
        auto child = worker_context(finding,worker);
        child["thread_id"] = f(record, "worker_tid");
        child["start_ns"] = f(worker, "start_time_us").null()
                                ? f(worker, "start_ns")
                                : V(I(real(f(worker, "start_time_us")) * 1000));
        child["end_ns"] = f(worker, "end_time_us").null()
                              ? f(worker, "end_ns")
                              : V(I(real(f(worker, "end_time_us")) * 1000));
        for (auto cause :
             investigated_causes(child, policy, control, depth + 1)) {
          const V parent = O{{"family", f(record, "family")},
                             {"id", f(record, "id")},
                             {"worker_tid", f(record, "worker_tid")}};
          if (text(record, "lifecycle_contract") == "public-lifecycle/1" ||
              text(record, "lifecycle_contract") == "public-lock/1" ||
              truth(f(cause, "investigation_path"))) {
            A path = rows(f(cause, "investigation_path"));
            if (path.empty() && !f(cause, "investigation_parent").null())
              path.push_back(f(cause, "investigation_parent"));
            path.insert(path.begin(), parent);
            cause["investigation_path"] = path;
            if (f(cause, "investigation_parent").null())
              cause["investigation_parent"] = parent;
            if (!std::holds_alternative<O>(
                    f(cause, "investigation_detail").data))
              cause["investigation_detail"] = O{};
            cause["investigation_detail"]["dependency_path"] = path;
          } else
            cause["investigation_parent"] = parent;
          out.push_back(std::move(cause));
        }
      }
    }
  return out;
}

void blocking_evidence(V& cause,const V& finding) {
  if(truth(f(cause,"lock_dependency_analysis")))return;
  const auto state=text(cause,"scheduler_state"),id=text(cause,"root_cause_id");
  if(state!="sleep"&&state!="d"&&state!="io"&&id!="bufferqueue_wait"&&id!="lock_contention")return;
  const auto& marks=rows(f(cause,"trace_markers"));
  if(marks.empty())return;
  const I tid=integer(marks.front(),"thread_id",integer(finding,"thread_id"));
  const V* owner=&finding;
  for(const auto& component:rows(f(finding,"frame_components")))
    if(integer(component,"thread_id")==tid)owner=&f(component,"finding");
  const auto& investigation=sleep_facts(*owner);
  A chain;std::set<I> seen;
  for(const auto& segment:rows(f(investigation,"segments"))) {
    const bool intersects=std::any_of(marks.begin(),marks.end(),[&](const V& mark) {
      return integer(mark,"thread_id",tid)==tid&&integer(mark,"start_ns")<integer(segment,"end_ns")&&
        integer(segment,"start_ns")<integer(mark,"end_ns");
    });
    if(!intersects)continue;
    for(const auto& ranked:rows(f(segment,"blocker_ranking"))) {
      const I worker=integer(ranked,"thread_id");
      if(worker<=0||worker==tid||chain.size()>=8||!seen.insert(worker).second)continue;
      const V* evidence=nullptr;
      for(const auto& aggregate:rows(f(investigation,"blocker_ranking")))
        if(integer(aggregate,"thread_id")==worker)evidence=&f(aggregate,"result");
      if((!evidence||evidence->null())&&integer(f(investigation,"top_blocker"),"thread_id")==worker)
        evidence=&f(f(investigation,"top_blocker"),"result");
      const auto& root=evidence?f(*evidence,"primary_conclusion"):f(V(),"missing");
      const bool supported=text(root,"status")=="supported";
      chain.emplace_back(O{{"thread_id",worker},{"thread_name",f(ranked,"thread_name")},
        {"depth",f(ranked,"depth")},{"root_status",supported?"supported":"insufficient"},
        {"root_cause",root},{"relation","scoped_wakeup_dependency_contribution"},
        {"wait_start_ns",f(segment,"start_ns")},{"wait_end_ns",f(segment,"end_ns")}});
      auto name=text(ranked,"thread_name");if(name.empty())name="线程";
      cause["evidence"]=text(cause,"evidence")+"；等待依赖贡献线程 "+name+"（TID "+std::to_string(worker)+"）："+
        (supported?hypothesis_title(root)+"；"+wait_evidence(root):"阻塞线程根因未确认");
    }
  }
  cause["blocking_chain"]=std::move(chain);
  cause["blocking_status"]=rows(f(cause,"blocking_chain")).empty()?"blocker_unresolved":"dependency_observed";
  if(rows(f(cause,"blocking_chain")).empty())
    cause["evidence"]=text(cause,"evidence")+"；阻塞线程及其根因尚未确认，不能仅凭等待点位推断消费者或GPU繁忙";
  else cause["evidence"]=text(cause,"evidence")+"；上述为该等待片段的唤醒依赖贡献，资源持有者身份仍须同一资源证据确认";
}

A investigated_causes(const V &finding, const V &policy,
                      const ControlView &control, I depth) {
  A out;
  if (!allowed(finding) || text(f(facts(finding), "thread_identity"),
                                "status") == "multiple_incarnations")
    return out;
  const auto &evidence = f(finding, "evidence");
  // These are already computed, typed mechanism witnesses from the shared
  // kernels. Do not mistake every non-primary hypothesis for an explanation.
  for (const auto *family : {"network", "public_mechanisms"})
    for (const auto &witness : rows(f(evidence, family))) {
      operation_analysis::check_cancelled(control);
      const auto id = text(witness, "mechanism");
      if (perfsage_public_mechanism_role(id.c_str()) == 1)
        continue;
      I impact = integer(witness, "impact_ns");
      if (impact < threshold(finding, policy) || excluded(finding, id))
        continue;
      if (std::string(family) == "public_mechanisms") {
        auto cause=public_cause(witness,finding);
        if(integer(cause,"impact_duration_ns")>=threshold(finding,policy))out.push_back(std::move(cause));
        continue;
      }
      const auto title = work_titles.find(id);
      if (title == work_titles.end())
        throw std::runtime_error(
            "unregistered native supplementary mechanism: " + id);
      A marks;
      for (auto marker : rows(f(witness, "markers"))) {
        O projected;
        for (const auto *key : {"thread_id", "name", "start_ns", "end_ns", "source_call_id"})
          projected[key] = f(marker, key);
        marks.emplace_back(projected);
      }
      bind_saved_marker_references(finding,marks,control);
      std::vector<Span> spans;
      for (const auto &marker : marks)
        spans.emplace_back(integer(marker, "start_ns"),
                           integer(marker, "end_ns"));
      const auto count = integer(witness, "calls", I(marks.size()));
      const bool execution=id=="network_processing";const I inclusive=impact;
      if(execution)impact=exclusive_marker_running(finding,marks,control);
      if(impact<threshold(finding,policy))continue;
      V cause =
          O{{"root_cause", title->second},
            {"root_cause_id", id},
            {"source", std::string(family) == "network" ? "trace_network"
                       : std::string(family) == "public_mechanisms"
                           ? "public_source_mechanism"
                           : "deterministic_explanation"},
            {"supplementary", true},
            {"thread_id", f(finding, "thread_id")},
            {"start_ns", f(finding, "start_ns")},
            {"end_ns", f(finding, "end_ns")},
            {"impact_duration_ms", double(impact) / 1e6},
            {"trace_markers", marks},
            {"evidence", title->second + "；影响时长 " +
                             fixed(double(impact) / 1e6) + " ms"},
            {"investigation_detail",
             O{{"calls", count}, {"intervals", span_rows(unite(spans))}}}};
      if(execution) {
        cause["impact_duration_ns"]=impact;cause["measurement_basis"]="exclusive_running";
        cause["scheduler_state"]="running";cause["impact_kind"]="measured";cause["impact_is_additive"]=false;
        cause["measurement_context"]=O{{"inclusive_running_ns",inclusive},{"context_only",true}};
        cause["investigation_detail"]=O{{"calls",count}};
      }
      out.push_back(std::move(cause));
    }
  auto function_work = function_work_causes(finding, policy, control);
  out.insert(out.end(), function_work.begin(), function_work.end());
  auto linked = linked_stage_causes(finding, policy);
  out.insert(out.end(), linked.begin(), linked.end());
  auto scenarios = scenario_causes(finding, policy, control, depth);
  out.insert(out.end(), scenarios.begin(), scenarios.end());
  auto affinity = affinity_causes(finding, policy);
  out.insert(out.end(), affinity.begin(), affinity.end());
  auto capacity_limit = affinity_capacity_causes(finding, policy);
  out.insert(out.end(), capacity_limit.begin(), capacity_limit.end());
  auto higher_capacity = higher_capacity_causes(finding, policy);
  out.insert(out.end(), higher_capacity.begin(), higher_capacity.end());
  auto ramp = frequency_causes(finding, policy);
  out.insert(out.end(), ramp.begin(), ramp.end());
  if (depth == 0) {
    auto sparse = sparse_causes(finding, policy, control);
    out.insert(out.end(), sparse.begin(), sparse.end());
  }
  std::map<std::string, std::vector<Span>> gc;
  std::map<std::string, A> gc_marks;
  for (const auto &row : rows(f(evidence, "gc"))) {
    const auto kind = text(row, "kind");
    gc[kind].emplace_back(integer(row, "start_ns"), integer(row, "end_ns"));
    for (const auto &marker : rows(f(row, "markers")))
      append_unique(gc_marks[kind], marker);
  }
  for(auto& entry:gc_marks)bind_saved_marker_references(finding,entry.second,control);
  for (const auto &entry : gc) {
    I impact = duration(entry.second);const I inclusive=impact;
    const bool execution=entry.first=="gc_execution";
    if(execution)impact=exclusive_marker_running(finding,gc_marks[entry.first],control);
    if (impact < threshold(finding, policy) || excluded(finding, entry.first))
      continue;
    const auto title =
        entry.first == "gc_completion_wait" ? "等待GC完成" : "GC执行耗时";
    out.emplace_back(
        O{{"root_cause", title},
          {"root_cause_id", entry.first},
          {"source", "deterministic_explanation"},
          {"supplementary", true},
          {"thread_id", f(finding, "thread_id")},
          {"impact_duration_ms", double(impact) / 1e6},
          {"evidence",
           entry.first == "gc_completion_wait"
               ? "关键线程等待GC完成；Sleep " + fixed(double(impact) / 1e6) +
                     " ms；" + std::to_string(entry.second.size()) +
                     " 次等待；等待时长不等于全局Stop-The-World停顿"
               : "关键线程执行GC；Running " + fixed(double(impact) / 1e6) +
                     " ms；并发回收时长不等于全局停顿"},
          {"trace_markers", gc_marks[entry.first]},
          {"investigation_detail",
           O{{"intervals", span_rows(unite(entry.second))},
             {"gc_workers", A{}}}}});
    if(execution) {
      auto& cause=out.back();cause["impact_duration_ns"]=impact;cause["measurement_basis"]="exclusive_running";
      cause["scheduler_state"]="running";cause["impact_kind"]="measured";cause["impact_is_additive"]=false;
      cause["measurement_context"]=O{{"inclusive_running_ns",inclusive},{"context_only",true}};
      cause["investigation_detail"]=O{{"context_intervals",span_rows(unite(entry.second))},
          {"interval_basis","inclusive_gc_running_context"},{"gc_workers",A{}}};
      runtime_contributors(cause,finding,entry.first);
    }
  }

  if (depth > 0)
    for (const auto &row : candidates(finding, false, true)) {
      out.emplace_back(
          O{{"root_cause", row.title},
            {"root_cause_id", row.id},
            {"source", "trace_mechanism"},
            {"supplementary", true},
            {"source_url", row.source},
            {"evidence", row.marker.empty() ? row.detail : row.marker + "：" + fixed(double(row.impact) / 1e6) +
                             " ms，" + std::to_string(row.calls) + " 次；" +
                             row.detail},
            {"impact_duration_ms", double(row.impact) / 1e6},
            {"trace_markers", row.marks}});
      annotate_candidate(out.back(),row);
    }
  if (depth <
      std::max<I>(
          0, std::min<I>(8, integer(policy, "explanation_max_depth", 3)))) {
    const auto &sleep = sleep_facts(finding);
    const auto &blockers = rows(f(sleep, "blocker_ranking"));
    for (std::size_t i = 0; i < std::min<std::size_t>(8, blockers.size());
         ++i) {
      const auto &blocker = blockers[i];
      const auto &top=f(sleep,"top_blocker");
      const auto &worker = f(blocker,"result").null()&&integer(blocker,"thread_id")==integer(top,"thread_id")
          ?f(top,"result"):f(blocker,"result");
      const I contribution = integer(blocker, "contribution_ns");
      if (worker.null() ||
          contribution <
              I(real(f(policy, "explanation_min_duration_ms"), 1) * 1e6))
        continue;
      auto child = worker_context(finding,worker);
      child["thread_id"] = f(blocker, "thread_id");
      for (auto cause :
           investigated_causes(child, policy, control, depth + 1)) {
        if(flag(f(cause,"context_only"))) {
          cause["investigation_parent"]=O{{"family","wakeup_dependency"},{"worker_tid",f(blocker,"thread_id")}};
          out.push_back(std::move(cause));continue;
        }
        auto id = text(cause, "root_cause_id");
        const bool shader = id == "shader_compile";
        if (!shader && id.compare(0, 8, "blocker_") != 0)
          cause["root_cause_id"] = "blocker_" + id;
        auto title = text(cause, "root_cause");
        if (!shader && title.compare(0, 12, "依赖线程") != 0)
          cause["root_cause"] = "依赖线程" + title;
        cause["impact_duration_ms"] =
            std::min(impact_ms(cause), double(contribution) / 1e6);
        if(!f(cause,"impact_duration_ns").null())
          cause["impact_duration_ns"]=std::min(integer(cause,"impact_duration_ns"),contribution);
        cause["investigation_parent"] =
            O{{"family", "wakeup_dependency"},
              {"worker_tid", f(blocker, "thread_id")}};
        if (id=="cpu_higher_capacity_occupied" || id=="cpu_not_migrated_to_higher_capacity") {
          auto &parent=cause["investigation_parent"];
          parent["waiting_thread_id"]=f(finding,"thread_id");
          parent["intervals"]=f(blocker,"intervals");
          parent["contribution_ns"]=contribution;
          const auto name=text(cause,"thread_name");
          if(!name.empty())parent["worker_name"]=name;
          cause["evidence"]="阻塞线程 "+(name.empty()?"":name+" ")+"TID "+std::to_string(integer(blocker,"thread_id"))+
              "，等待方 TID "+std::to_string(integer(finding,"thread_id"))+
              "，关联等待 "+fixed(double(contribution)/1e6)+" ms。"+text(cause,"evidence");
        } else {
          cause["evidence"] = text(cause, "evidence") + "；阻塞贡献 " +
                              fixed(double(contribution) / 1e6) + " ms；TID " +
                              std::to_string(integer(blocker, "thread_id"));
        }
        out.push_back(std::move(cause));
      }
    }
  }
  A contexts,roots;
  for(auto& cause:out)
    (flag(f(cause,"context_only"))?contexts:roots).push_back(std::move(cause));
  out=std::move(roots);
  std::set<std::string> ids;
  for (const auto &cause : out)
    ids.insert(text(cause, "root_cause_id"));
  std::set<std::string> seen;
  out.erase(
      std::remove_if(
          out.begin(), out.end(),
          [&](const V &cause) {
            const auto id = text(cause, "root_cause_id");
            // These are independently measured sources of the common total,
            // not a second whole-frame root. Their own 1ms admission (or known
            // active-cap observation) must survive the generic frame-ratio gate.
            const bool frequency_source=perfsage::analysis::frequency_source_explanation(cause);
            if (excluded(finding, id) ||
                (!frequency_source&&impact_ms(cause) * 1e6 < double(threshold(finding, policy))))
              return true;
            if ((id == "gc_pause" && ids.count("runtime_pause")) ||
                (id == "memory_reclaim" &&
                 (ids.count("memory_page_fault") ||
                  ids.count("memory_direct_reclaim"))))
              return true;
            const auto key = V(A{id, f(cause, "thread_id"),
                                 f(f(cause, "investigation_detail"), "id"),
                                 f(cause, "investigation_parent")})
                                 .json();
            return !seen.insert(key).second;
          }),
      out.end());
  std::stable_sort(out.begin(), out.end(), [](const V &a, const V &b) {
    const double x = impact_ms(a), y = impact_ms(b);
    return x != y ? x > y : text(a, "root_cause_id") < text(b, "root_cause_id");
  });
  out.insert(out.end(),std::make_move_iterator(contexts.begin()),std::make_move_iterator(contexts.end()));
  return out;
}
// Use the ranking of the intersecting wait segment, never the frame-wide ranking.
std::vector<Span> gc_wait_dependency_intervals(const V& wait,I worker,const V& finding) {
  const I tid=integer(wait,"thread_id",-1);
  const V* owner=integer(finding,"thread_id",-2)==tid?&finding:nullptr;
  for(const auto& component:rows(f(finding,"frame_components")))
    if(integer(component,"thread_id",-2)==tid)owner=&f(component,"finding");
  if(!owner)return {};
  const auto waits=intervals(f(f(wait,"investigation_detail"),"intervals"));
  std::vector<Span> result;
  for(const auto& segment:rows(f(sleep_facts(*owner),"segments"))) {
    const auto& ranking=rows(f(segment,"blocker_ranking"));
    if(std::none_of(ranking.begin(),ranking.end(),[&](const V& row){
      return integer(row,"thread_id",-2)==worker;
    }))continue;
    auto matched=intersect(waits,{{integer(segment,"start_ns"),integer(segment,"end_ns")}});
    result.insert(result.end(),matched.begin(),matched.end());
  }
  return unite(std::move(result));
}
void merge_gc_wait_workers(V& causes,const V& finding,const ControlView& control) {
  const auto& rows_in=rows(causes);
  if(std::none_of(rows_in.begin(),rows_in.end(),[](const V& row){
    return text(row,"root_cause_id")=="gc_execution";
  }))return;
  A input=rows_in;std::vector<bool> absorbed(input.size(),false);
  for(std::size_t i=0;i<input.size();++i) {
    operation_analysis::check_cancelled(control);
    const auto& worker=input[i];
    const auto& parent=f(worker,"investigation_parent");
    const I tid=integer(worker,"thread_id",-1);
    if(text(worker,"root_cause_id")!="gc_execution"||
       text(worker,"root_cause_scope")!="blocking_dependency"||tid<=0||
       text(parent,"family")!="wakeup_dependency"||integer(parent,"worker_tid",-2)!=tid)
      continue;
    std::size_t owner=input.size();bool ambiguous=false;
    for(std::size_t j=0;j<input.size();++j) {
      operation_analysis::check_cancelled(control);
      const auto& wait=input[j];
      bool completion=text(wait,"root_cause_id")=="gc_completion_wait"||
          text(wait,"original_root_cause_id")=="gc_completion_wait";
      for(const auto& original:rows(f(wait,"original_root_cause_ids")))
        completion=completion||original.text()=="gc_completion_wait";
      if(!completion||text(wait,"root_cause_scope")!="frame_thread")continue;
      const auto linked=gc_wait_dependency_intervals(wait,tid,finding);
      const auto& detail=f(worker,"investigation_detail");
      const auto& gc_context=f(detail,"intervals").null()?f(detail,"context_intervals"):f(detail,"intervals");
      if(intersect(linked,intervals(gc_context)).empty())continue;
      // One output item may contain several GC events. Absorb only when every
      // original source call is linked; segmented markers retain source_call_id.
      std::map<std::string,bool> calls;
      for(const auto& marker:rows(f(worker,"trace_markers"))) {
        const auto key=f(marker,"source_call_id").null()?marker.json():f(marker,"source_call_id").json();
        const bool matches=integer(marker,"thread_id",-2)==tid&&
          !intersect(linked,{{integer(marker,"start_ns"),integer(marker,"end_ns")}}).empty();
        calls[key]=calls[key]||matches;
      }
      if(calls.empty()||std::any_of(calls.begin(),calls.end(),[](const auto& call){return !call.second;}))continue;
      if(owner!=input.size()){ambiguous=true;break;}
      owner=j;
    }
    if(owner==input.size()||ambiguous)continue;
    auto& wait=input[owner];
    A workers=rows(f(f(wait,"investigation_detail"),"gc_workers"));
    const auto count=workers.size();append_unique(workers,worker);
    wait["investigation_detail"]["gc_workers"]=std::move(workers);
    A markers=rows(f(wait,"trace_markers"));
    for(const auto& marker:rows(f(worker,"trace_markers")))append_unique(markers,marker);
    wait["trace_markers"]=std::move(markers);
    if(rows(f(f(wait,"investigation_detail"),"gc_workers")).size()!=count)
      wait["evidence"]=text(wait,"evidence")+"；依赖线程 TID "+std::to_string(tid)+
          " 执行GC，Running "+fixed(impact_ms(worker))+" ms";
    // Keep the original wait identity, intervals and impact; Running is evidence
    // for this wait, not another additive delay or another top-level root.
    absorbed[i]=true;
  }
  A retained;
  for(std::size_t i=0;i<input.size();++i)
    if(!absorbed[i])retained.push_back(std::move(input[i]));
  causes=std::move(retained);
}
} // namespace
Value linked_frame_stages(const Value& finding) {
    return linked_stage_causes(finding,O{{"explanation_min_duration_ms",0}},true);
}
FrameHint frame_hint(std::string_view raw,bool harmony,bool rs) {
    using H=FrameHint;
    const auto n=perfsage::hitrace_name(raw);
    if(!harmony) {
        if(n=="traversal")return H::callback;
        if(n=="copySurfaceInto")return H::copy_surface;
        const auto type=perfsage::aosp::work(n);
        if(type==perfsage::aosp::Work::readback&&n.substr(0,12)=="RenderProxy#")return H::readback;
        if(type==perfsage::aosp::Work::readback_fence)return H::fence;
        if(perfsage::analysis::application_frame_identity(std::string(n))>=0)return H::app;
        static const std::regex traversal(ANDROID_TRAVERSAL,std::regex::icase),trigger(ANDROID_DIRTY,std::regex::icase);
        if(std::regex_search(n.begin(),n.end(),traversal))return H::traversal;
        if(std::regex_search(n.begin(),n.end(),trigger))return H::trigger;
    } else if(rs) {
        if(n=="Sync")return H::sync;
        if(n=="RenderFrame")return H::render_frame;
        if(n.substr(0,5)=="[pid:")return H::transaction;
        if(n.find("RSMainThread::")!=n.npos)return H::rs_main;
        static const std::regex acquire(OH_ACQUIRE,std::regex::icase);
        if(std::regex_search(n.begin(),n.end(),acquire))return H::buffer;
    } else {
        static const std::regex flush(OH_DIRTY_FLUSH,std::regex::icase),dirty(OH_DIRTY_WORK,std::regex::icase),
            layout(OH_LAYOUT,std::regex::icase),count(OH_RUNNING_ANIMATION,std::regex::icase),animate(OH_ANIMATE,std::regex::icase);
        for(const auto& [rx,kind]:{std::pair{&flush,H::flush},{&dirty,H::dirty},{&layout,H::layout},
                                   {&count,H::animation_count},{&animate,H::animation}})
            if(std::regex_search(n.begin(),n.end(),*rx))return kind;
    }
    return H::none;
}
FrameWorkTag frame_work_tag(std::string_view raw,bool harmony,bool render) {
  const std::string name(perfsage::hitrace_name(raw));
  if(name.empty()||perfsage::non_stack_marker(name,false))return {};
    if(!render) {
        if(harmony?perfsage::ark_jit_execution(name):perfsage::art_jit_execution(name))
            return {"jit_compile","JIT 编译占用关键帧"};
        if(!harmony&&name=="AppImage:Updating")return {"art_app_image_update_cpu","ART 应用镜像更新"};
    }
  if(!harmony) {
    using W=perfsage::aosp::Work;
    const auto kind=perfsage::aosp::work(name);
    for(const auto& spec:aosp_definitions) {
      if(spec.kind!=kind||(spec.render_only&&!render)||kind==W::readback_fence)continue;
      if(kind==W::readback&&!render&&!perfsage::aosp::prefix(name,"RenderProxy#"))continue;
      return {spec.id,spec.title,spec.wait};
    }
    using P=perfsage::aosp::Phase;
    switch(perfsage::aosp::phase(name)) {
      case P::compose_recompose:return {"compose_recomposition","Compose 重组占用关键帧"};
      case P::rv_bind:return {"android_rv_bind","RecyclerView 列表项绑定占用关键帧"};
      case P::rv_create:case P::inflate:return {"android_rv_create","视图创建/布局膨胀占用关键帧"};
      case P::measure:return {"measure","测量高负载"};
      case P::layout:return {"layout","布局高负载"};
      case P::draw:return {"draw","绘制高负载"};
      case P::record:return {"record","绘制指令录制高负载"};
      default:break;
    }
  } else {
    static const std::pair<std::regex,FrameWorkTag> ui[]={
      {std::regex(OH_TEXT),{"harmony_text_measure","文本内容测量"}},
      {std::regex(OH_LAZY),{"harmony_lazy_build","列表项构建与测量"}},
      {std::regex(OH_CUSTOM_BUILD),{"harmony_custom_build","自定义组件构建"}},
      {std::regex(OH_LAYOUT),{"oh_ui_layout_execution","UI布局任务高负载"}}
    };
    for(const auto& [pattern,tag]:ui)if(std::regex_search(name,pattern))return tag;
    if(name.rfind("JSView: ExecuteRerender",0)==0)return {"harmony_rerender","组件重新渲染高负载"};
    if(name.rfind("FlushRenderTask",0)==0||name.rfind("FrameNode::RenderTask",0)==0)
      return {"oh_ui_render_task_execution","UI渲染更新任务高负载"};
  }
  if(name=="ShaderCache::Miss"||name=="ShaderCache::miss"||name=="ShaderCache::load miss"||
     name=="shader_cache: cache miss"||name=="Shader cache miss")
    return {"shader_cache_miss","Shader 缓存未命中"};
  if(harmony&&(name=="shader_cache: load/compile shaders, use_cache:0"||
               name=="shader_cache: load/compile shaders, use_cache:1"))
    return {"shader_cache_cpu","Shader 加载或编译"};
  const auto gc=analysis::gc_marker_kind(name);
  if(gc==0||(harmony&&name=="SuspendTime::WaitGCFinished"))return {"gc_completion_wait","等待GC完成",true};
  if(gc>0)return {"gc_execution","GC执行耗时"};
  const auto mask=analysis::supplementary_marker_mask(name);
  for(std::size_t i=0;i<work_rules.size();++i)if(mask&(I(1)<<i)) {
    const auto& rule=work_rules[i];
    return {rule.id,rule.title,rule.selector==28};
  }
  const auto net=analysis::network_marker_kind(name);
  if(net>=0) {
    static constexpr const char* keys[]={"network_connect","network_dns","network_processing","network_response_wait","network_tls"};
    return {keys[net],work_titles.at(keys[net]),net!=2};
  }
  static const auto patterns=[] {
    std::vector<std::regex> result;
    for(const auto& rule:rules)result.emplace_back(rule.pattern,std::regex::icase);
    return result;
  }();
  for(std::size_t i=0;i<patterns.size();++i) {
    const auto& rule=rules[i];
    if((rule.platform==1&&harmony)||(rule.platform==2&&!harmony))continue;
    if(std::regex_search(name,patterns[i]))return {rule.id,rule.title,rule.wait};
  }
  return {};
}
void project_lock_conclusions(Value& finding,const ControlView& control) {
  const auto& causes=rows(f(finding,"native_frame_explanations"));
  A verdicts=rows(f(finding,"hypotheses"));
  for(const auto& cause:causes) {
    const auto& branch=f(cause,"state_hypothesis");
    if(text(cause,"root_cause_id")!="lock_contention"||text(branch,"mechanism")!="lock_contention"||
        text(branch,"status")!="supported")continue;
    const auto& wait=f(branch,"wait_detail");const auto& call=f(wait,"source_call");
    if(!flag(f(call,"marker_complete")))continue;
    std::string id;
    for(const auto& existing:verdicts)
      if(text(existing,"mechanism")=="lock_contention"&&f(f(existing,"wait_detail"),"source_call").json()==call.json()&&
          intervals(f(f(existing,"wait_detail"),"intervals"))==intervals(f(wait,"intervals"))) {id=text(existing,"id");break;}
    if(id.empty())id=text(finding,"observation_id")+":lock-state:"+std::to_string(integer(call,"source_call_id",-1))+":"+
        sha256_bytes(f(wait,"intervals").json()).substr(0,12);
    auto saved=branch;saved["id"]=id;saved["thread_id"]=f(call,"thread_id");verdicts.push_back(std::move(saved));
  }
  A decisions;std::set<std::string> seen;
  for(const auto& verdict:verdicts) {
    operation_analysis::check_cancelled(control);
    const auto id=text(verdict,"id");
    if(text(verdict,"mechanism")!="lock_contention"||text(verdict,"status")!="supported"||id.empty()||!seen.insert(id).second)continue;
    const auto& wait=f(verdict,"wait_detail");const auto& call=f(wait,"source_call");
    if(!flag(f(call,"marker_complete")))continue;
    const I source_call=integer(call,"source_call_id",-1),tid=integer(call,"thread_id",-1);
    if(source_call<0||tid<=0||tid!=integer(verdict,"thread_id",tid))continue;
    const auto wanted=intervals(f(wait,"intervals"));if(wanted.empty())continue;
    A targets;std::vector<Span> covered;
    for(std::size_t index=0;index<causes.size();++index) {
      const auto& cause=causes[index];
      if(text(cause,"impact_admission")!="admitted"||integer(cause,"thread_id",-1)!=tid||rows(f(cause,"lock_group")).size()!=2)continue;
      bool linked=false;
      for(const auto& event:rows(f(cause,"lock_event_refs")))
        if(integer(event,"source_call_id",-2)==source_call&&integer(event,"thread_id",-2)==tid)linked=true;
      if(!linked)continue;
      const auto shared=intersect(wanted,intervals(f(cause,"wait_intervals_ns")));
      if(shared.empty())continue;
      targets.emplace_back(I(index));covered.insert(covered.end(),shared.begin(),shared.end());
    }
    if(targets.empty())continue;
    // Legacy state wrappers have no decision ID. Bind them here using the
    // same source call and exact selected wait, never renderer-side guessing.
    for(auto& cause:finding["native_frame_explanations"].items()) {
      if(text(cause,"root_cause_id")!="lock_contention")continue;
      const auto& branch=f(cause,"state_hypothesis");
      const auto& detail=f(cause,"wait_detail").null()?f(branch,"wait_detail"):f(cause,"wait_detail");
      const auto& witness=f(detail,"source_call");
      if(integer(witness,"source_call_id",-2)==source_call&&integer(witness,"thread_id",-2)==tid&&
          intervals(f(detail,"intervals"))==wanted)cause["native_decision_id"]=id;
    }
    covered=unite(std::move(covered));std::vector<Span> residual;
    for(const auto& span:wanted) {
      I left=span.first;for(const auto& cut:covered) {
        if(cut.second<=left||cut.first>=span.second)continue;
        if(left<cut.first)residual.emplace_back(left,std::min(cut.first,span.second));
        left=std::max(left,cut.second);if(left>=span.second)break;
      }
      if(left<span.second)residual.emplace_back(left,span.second);
    }
    V remainder;
    if(!residual.empty()) {
      remainder=verdict;remainder["id"]=id+":uncovered";const I amount=duration(residual);
      remainder["impact_duration_ns"]=amount;remainder["candidate_impact_ns"]=amount;
      remainder["wait_detail"]["intervals"]=span_rows(residual);
      remainder["wait_detail"]["impact_duration_ns"]=amount;remainder["wait_detail"]["impact_ns"]=amount;
      remainder["status"]=amount>=scoped_impact_threshold(finding)?"supported":"insufficient";
      remainder["impact_admission"]=amount>=scoped_impact_threshold(finding)?"frame_work_threshold":"below_threshold";
    }
    decisions.emplace_back(O{{"decision_id",id},{"target_indices",std::move(targets)},
      {"covered_intervals",span_rows(covered)},{"residual_intervals",span_rows(residual)},
      {"residual_verdict",std::move(remainder)},{"source_call",call}});
  }
  if(!decisions.empty())finding["lock_conclusion_projection"]=O{{"schema","native-lock-conclusion-projection/1"},{"decisions",std::move(decisions)}};
}
// The main Sleep verdict binds only the highest ranked blocker. If its work
// is already represented by this frame's renderer, use the remaining measured
// dependencies without changing the primary verdict or charging that work twice.
static void append_external_sleep_cause(V& causes,const V& finding,const ControlView& control) {
  const auto& frame=f(finding,"frame_analysis");
  const auto& audit=rows(f(frame,"candidate_audit"));
  if(std::none_of(audit.begin(),audit.end(),[](const V& row){
       return text(row,"thread_role")=="main"&&text(row,"impact_admission")=="internal_frame_dependency";
     })||!allowed(finding)||excluded(finding,"sleep_dependency"))return;
  const auto& sleep=sleep_facts(finding);
  const auto& participants=rows(f(frame,"participants"));
  const auto internal=[&](I tid) {
    return std::any_of(participants.begin(),participants.end(),[&](const V& p){return integer(p,"thread_id")==tid;});
  };
  const I minimum=scoped_impact_threshold(finding);
  const auto& permitted=f(f(finding,"constraints"),"allowed_thread_ids");
  for(const auto& blocker:rows(f(sleep,"blocker_ranking"))) {
    operation_analysis::check_cancelled(control);
    const I tid=integer(blocker,"thread_id");
    if(internal(tid)||integer(blocker,"contribution_ns")<minimum)continue;
    if(!permitted.null()&&std::none_of(rows(permitted).begin(),rows(permitted).end(),
        [&](const V& id){return id.integer()==tid;}))continue;
    const auto& worker=f(blocker,"result");
    const auto& chosen=f(worker,"dependency_conclusion");
    const auto& root=chosen.null()?f(worker,"primary_conclusion"):chosen;
    const auto mechanism=text(root,"mechanism");
    if(text(root,"status")!="supported"||excluded(finding,mechanism)||text(root,"impact_kind")=="upper_bound")continue;
    const auto title=hypothesis_title(root);
    if(title.empty()||title=="原因待确认")continue;
    // A worker can also appear downstream of the renderer in a different segment.
    std::vector<Span> waits;
    std::string via;
    I largest=0;
    for(const auto& segment:rows(f(sleep,"segments"))) {
      const auto& chain=rows(f(segment,"blocker_ranking"));
      const auto direct=std::find_if(chain.begin(),chain.end(),[](const V& row){return truth(f(row,"direct"));});
      if(direct==chain.end()||internal(integer(*direct,"thread_id")))continue;
      for(const auto& link:chain)if(integer(link,"thread_id")==tid) {
        waits.emplace_back(integer(segment,"start_ns"),integer(segment,"end_ns"));
        if(integer(link,"contribution_ns")>largest) {
          largest=integer(link,"contribution_ns");
          via=text(*direct,"thread_name");
        }
      }
    }
    const auto spans=intersect(intervals(f(blocker,"intervals")),waits);
    const I contribution=duration(spans);
    I impact=std::min(contribution,integer(root,"impact_duration_ns",wait_impact(root)));
    if(impact<minimum)continue;
    if(contribution<integer(blocker,"contribution_ns")) {
      // Only the Runnable witness can be split exactly using the stored state triples.
      if(mechanism!="cpu_scheduling_delay")continue;
      const auto& states=rows(f(worker,"target_state_intervals_ns"));
      std::vector<Span> ready;
      for(std::size_t i=0;i+2<states.size();i+=3)
        if(states[i+2].integer()==1)ready.emplace_back(states[i].integer(),states[i+1].integer());
      impact=std::min(impact,duration(intersect(spans,ready)));
      if(impact<minimum)continue;
    }
    const auto name=text(blocker,"thread_name");
    const auto label=via.empty()||via==name?"主线程等待"+name+"，"+title:
        "主线程等待"+via+"，"+name+" "+title;
    causes.push(O{{"root_cause_id","sleep_dependency"},{"root_cause",label},
      {"source","deterministic_explanation"},{"status","supported"},{"supplementary",true},
      {"scheduler_state","sleep"},{"thread_id",tid},{"waiting_thread_id",f(finding,"thread_id")},
      {"impact_is_additive",false},{"impact_duration_ns",impact},{"impact_duration_ms",double(impact)/1e6},
      {"evidence","主线程 Sleep "+fixed(double(duration(waits))/1e6)+" ms，唤醒链中 "+name+
          "（TID "+std::to_string(tid)+"）贡献 "+fixed(double(contribution)/1e6)+" ms，其中"+
          title+"影响 "+fixed(double(impact)/1e6)+" ms"},
      {"investigation_detail",O{{"intervals",span_rows(spans)},{"wait_intervals",span_rows(waits)},
          {"depth",f(blocker,"depth")},{"contribution_ns",contribution},{"worker_root_cause",root}}},
      {"investigation_parent",O{{"family","sleep_wakeup_dependency"},{"worker_tid",tid}}}});
    return;
  }
}

void project_blocking_evidence(Value& causes,Value& finding,const ControlView& control) {
  for(auto& cause:causes.items()) {
    operation_analysis::check_cancelled(control);
    blocking_evidence(cause,finding);
  }
  merge_gc_wait_workers(causes,finding,control);
  append_external_sleep_cause(causes,finding,control);
  // Dependency frequency sources explain the existing wait, not a second root.
  A sources, retained;
  for(auto cause:causes.items()) {
    auto id=text(cause,"root_cause_id");
    while(id.rfind("blocker_",0)==0)id=id.substr(8);
    if((id=="resource_frequency_cap"||id=="frequency_ramp_delay")&&
        !f(cause,"investigation_parent").null()&&
        integer(cause,"thread_id",-1)==integer(f(cause,"investigation_parent"),"worker_tid",-2)) {
      cause["root_cause_id"]=id;
      cause["root_cause"]=id=="resource_frequency_cap"?"限频":"提频慢";
      sources.push_back(std::move(cause));
    } else retained.push_back(std::move(cause));
  }
  causes=std::move(retained);
  const auto bind=[&](V& cause,I rank) {
    A linked;
    const auto& hypothesis=f(cause,"state_hypothesis").null()?cause:f(cause,"state_hypothesis");
    for(auto& source:sources) {
      const I tid=integer(source,"thread_id",-1);
      bool matches=false;
      const V* nested=&hypothesis;
      for(I depth=0;depth<8&&!f(*nested,"sleep_detail").null();++depth) {
        const auto& detail=f(*nested,"sleep_detail");
        matches=matches||integer(detail,"blocker_thread_id",-2)==tid;
        nested=&f(detail,"root_cause");
      }
      for(const auto& worker:rows(f(cause,"blocking_chain")))
        matches=matches||integer(worker,"thread_id",-2)==tid;
      if(!matches)continue;
      if(f(source,"parent_rank").null())source["parent_rank"]=rank;
      source["rank"]=f(source,"parent_rank");
      linked.push_back(source);
    }
    if(!linked.empty()) {
      cause["dependency_supply_evidence"]=linked;
      for(const auto& source:linked)
        cause["evidence"]=text(cause,"evidence")+"；阻塞线程 TID "+
            std::to_string(integer(source,"thread_id"))+"："+text(source,"evidence");
    }
  };
  if(!f(finding,"primary_conclusion").null())bind(finding["primary_conclusion"],1);
  if(!f(finding,"hypotheses").null())
    for(auto& hypothesis:finding["hypotheses"].items())bind(hypothesis,1);
  for(std::size_t i=0;i<causes.items().size();++i)bind(causes.items()[i],I(i+2));
  finding["dependency_supply_evidence"]=std::move(sources);
}
Value completed_comparison_facts(const Value& finding) {
  A measured;
  // A matched reference contributes only its measured mechanism impact to
  // the target's evidence text. It needs neither markers nor work trees.
  for(const auto& selected:candidates(finding))
    measured.emplace_back(O{{"id",selected.id},{"impact_ns",selected.impact}});
  return O{{"schema","completed-comparison-facts/1"},{"rows",std::move(measured)}};
}
bool frame_explanation_target(const Value &finding) {
  if(truth(f(finding,"frame_result_complete")))return false;
  if(text(finding,"analysis_depth")=="window")return false;
  const auto kind=text(finding,"metric_kind"),purpose=text(finding,"analysis_purpose");
  if(text(finding,"side")=="baseline") {
    if(kind=="jank")return integer(finding,"count",1)>0;
    // A population control may also be deep. Only the matched frame owns
    // single-frame explanations, independent of its zero jank count.
    const auto& request=f(finding,"request_identity");
    return kind=="jank_reference"&&purpose=="baseline_frame_reference"&&
        text(finding,"analysis_depth")=="deep"&&text(finding,"analysis_status")!="unassessed"&&
            text(request,"match_status")=="baseline_normal";
  }
  if(text(finding,"side")!="target")return false;
  return kind=="jank"||kind=="startup"||purpose=="startup"||
      purpose.rfind("fence_",0)==0;
}
void supplementary_frame_explanations_to(const Value &findings,
                                       const Value &policy,
                                       const ControlView &control,
                                       const FrameExplanationSink &emit) {
  supplementary_frame_explanations_to(ArrayFindingReader(findings),policy,control,emit);
}
void supplementary_frame_explanations_to(const FindingRowReader& findings,const Value& policy,
    const ControlView& control,const FrameExplanationSink& emit,std::string_view workspace) {
  std::map<std::string, std::size_t> by_id;
  // Keep the original typed cache for bounded/explicit in-memory callers.
  // Only the workspace path encodes Candidate records for the spill store.
  std::map<std::string,std::vector<Candidate>> memory_cache;
  std::unique_ptr<ReductionRowMap> cache;
  if(!workspace.empty())cache=std::make_unique<ReductionRowMap>(control,workspace,true);
  const bool parallel=!cache&&findings.concurrent_reads()&&control.workers>1;
  std::vector<std::vector<Candidate>> selected_rows(parallel?findings.size():0);
  if(parallel)for_finding_sources(findings.size(),control,
      [&](std::size_t i){return text(*findings.read_fields(i,{{"source_id"}}),"source_id");},
      [&](std::size_t i) {
          const auto finding=findings.read(i);
          if(frame_explanation_target(*finding))selected_rows[i]=candidates(*finding);
      });
  std::size_t position=0;
  for (const auto &finding : findings) {
    operation_analysis::check_cancelled(control);
    const auto id = text(finding, "observation_id");
    if (!id.empty())
      by_id[id] = position;
    ++position;
    if (!frame_explanation_target(finding))
      continue;
    auto selected = parallel?std::move(selected_rows[position-1]):candidates(finding);
    if(cache)cache->put(id,candidate_cache_row(selected));
    else memory_cache[id]=std::move(selected);
  }
  // Only immutable in-memory readers opt in. Spill-backed readers retain
  // their serial IO/cache contract; sinks are called in original row order.
  std::vector<std::optional<std::pair<std::string,V>>> completed(parallel?findings.size():0);
  auto parallel_control=control;
  if(!parallel)parallel_control.workers=1;
  for_finding_sources(findings.size(),parallel_control,
      [&](std::size_t i){return text(*findings.read_fields(i,{{"source_id"}}),"source_id");},
      [&](std::size_t i) {
    const auto owner=findings.read(i);const auto& original=*owner;
    const bool add_constraints=f(original, "constraints").null() && !f(policy, "_constraints").null();
    V decorated;
    if(add_constraints) {decorated=original;decorated["constraints"]=f(policy, "_constraints");}
    const V& finding=add_constraints?decorated:original;
    operation_analysis::check_cancelled(control);
    if (!frame_explanation_target(finding))
      return;
    const auto id = text(finding, "observation_id");
    const V &local_policy = truth(f(finding, "supplementary_policy"))
                                ? f(finding, "supplementary_policy")
                            : truth(f(finding, "frequency_policy"))
                                ? f(finding, "frequency_policy")
                                : policy;
    const auto &comparison = f(finding, "comparison");
    auto baseline_id = text(comparison, "baseline_observation_id");
    if (baseline_id.empty())
      baseline_id =
          text(f(comparison, "frame_match"), "baseline_observation_id");
    const auto found = by_id.find(baseline_id);
    const auto baseline_row=found==by_id.end()?std::shared_ptr<const V>{}:findings.read(found->second);
    const V *baseline=baseline_row.get();
    std::vector<Candidate> decoded;
    const std::vector<Candidate>* selected=nullptr;
    if(cache) {
      auto cached=cache->get(id);
      if(cached)decoded=read_candidate_cache(std::move(*cached));
      selected=&decoded;
    } else selected=&memory_cache.at(id);
    // The first pass already measured eligible baselines, with the same
    // candidate order. Completed tokens and non-target rows still resolve
    // through their original facts instead of a different observation.
    std::vector<Candidate> restored;
    const std::vector<Candidate>* reference=nullptr;
    if(baseline) {
      if(!cache&&frame_explanation_target(*baseline))reference=&memory_cache.at(baseline_id);
      else {restored=candidates(*baseline);reference=&restored;}
    }
    V causes = mechanism_causes(finding, reference, *selected, local_policy);
    const auto &hypotheses = rows(f(finding, "hypotheses"));
    if (hypotheses.empty() ||
        text(hypotheses.front(), "mechanism") != "excluded_by_constraint") {
      causes = merge_frame_explanations(
          causes, investigated_causes(finding, local_policy, control), finding,
          control);
      causes = merge_frame_explanations(
          causes, scheduler_causes(finding, local_policy), finding, control);
      causes = merge_frame_explanations(
          causes, participant_verdict_causes(finding, local_policy, control), finding, control);
      std::vector<const V*> owners{&finding};
      for(const auto& component:rows(f(finding,"frame_components")))
        owners.push_back(&f(component,"finding"));
      for(const auto* owner:owners) {
        const auto& investigation=f(*owner,"d_wakeup_investigation");
        const auto& top=f(investigation,"top_blocker");
        for(const auto& blocker:rows(f(investigation,"blocker_ranking"))) {
          const I tid=integer(blocker,"thread_id",-1);
          const auto& worker=tid==integer(top,"thread_id",-2)?f(top,"result"):f(blocker,"result");
          const auto& selected=f(worker,"dependency_conclusion");
          const auto& root=selected.null()?f(worker,"primary_conclusion"):selected;
          if(text(root,"status")!="supported" || excluded(finding,text(root,"mechanism")))continue;
          const I impact=std::min(integer(blocker,"contribution_ns"),
              integer(root,"impact_duration_ns",wait_impact(root)));
          if(impact<=0 || impact<threshold(finding,local_policy))continue;
          auto name=text(blocker,"thread_name");
          if(name.empty())name="线程"+std::to_string(tid);
          const auto waiter=integer(*owner,"thread_id");
          causes.push(O{{"root_cause_id","d_wakeup_dependency_"+std::to_string(waiter)+"_"+std::to_string(tid)},
              {"root_cause","D 等待唤醒链："+name+"，"+hypothesis_title(root)},
              {"source","deterministic_explanation"},{"supplementary",true},{"scheduler_state","d"},
              {"thread_id",tid},{"waiting_thread_id",waiter},{"impact_is_additive",false},
              {"impact_duration_ns",impact},{"impact_duration_ms",double(impact)/1e6},
              {"evidence","等待线程 TID "+std::to_string(waiter)+"；唤醒链贡献线程 "+name+
                "（TID "+std::to_string(tid)+"）；"+wait_evidence(root)},
              {"investigation_detail",O{{"intervals",f(blocker,"intervals")},{"depth",f(blocker,"depth")},
                {"contribution_ns",f(blocker,"contribution_ns")},{"worker_root_cause",root}}},
              {"investigation_parent",O{{"family","d_wakeup_dependency"},{"worker_tid",tid}}}});
        }
      }
    }
    for (std::size_t i = 0; i < causes.items().size(); ++i)
      causes.items()[i]["rank"] = I(i + 2);
    if(parallel)completed[i].emplace(id,std::move(causes));
    else emit(id,std::move(causes)); // Preserve streaming for serial/spill readers.
  });
  for(auto& row:completed)if(row) {
    operation_analysis::check_cancelled(control);
    emit(row->first,std::move(row->second));
  }
}
Value frame_supply_observations(const Value& finding,const Value& policy) {
  return higher_capacity_causes(finding,policy,true);
}

Value supplementary_frame_explanations(const Value &findings,const Value &policy,
                                       const ControlView &control) {
  O output;
  supplementary_frame_explanations_to(findings,policy,control,
      [&](const std::string& id,Value causes){output[id]=std::move(causes);});
  return output;
}
} // namespace perfsage::unit
