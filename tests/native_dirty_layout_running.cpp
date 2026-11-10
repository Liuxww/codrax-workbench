#include "unit_supplementary_explanations.h"
#include "unit_json.h"
#include "unit_business.h"
#include "unit_frame_explanations.h"
#include <algorithm>
#include <cassert>
#include <chrono>
#include <iostream>
#include <iterator>
#include <string>
#include <filesystem>

using namespace perfsage;
using namespace perfsage::unit;
using O = facts::Object;
using A = facts::Array;
using I = std::int64_t;

// Match the production fact receipt: each call owns measured scheduler
// intervals and an identity, including synchronous parent/child links.
void running(Value& row, A intervals) {
  auto& facts=row["native_frame_work_facts"];
  facts["resource_context"]["target_running_intervals"]=intervals;
  for(auto& call:facts["functions"].items()) {
    A spans;I amount=0;
    for(const auto& run:intervals) {
      if(run.at("thread_id").integer()!=call.at("thread_id").integer())continue;
      const I a=std::max(call.at("start_ns").integer(),run.at("start_ns").integer());
      const I b=std::min(call.at("end_ns").integer(),run.at("end_ns").integer());
      if(a<b){spans.emplace_back(A{a,b});amount+=b-a;}
    }
    call["states_ns"]=O{{"running",amount}};
    call["state_intervals_ns"]=O{{"running",std::move(spans)}};
  }
}
Value finding() {
  auto row=parse_json(R"({"observation_id":"frame","side":"target","metric_kind":"jank",
    "thread_id":10,"start_ns":0,"end_ns":100000000,"scope":{"platform":"openharmony"},
    "native_frame_work_facts":{"functions":[
      {"id":1,"name":"FlushDirtyNodeUpdate","start_ns":0,"end_ns":1000000,"thread_id":10},
      {"id":2,"parent_id":1,"name":"CustomNodeUpdate name:Widget","start_ns":100000,"end_ns":900000,"thread_id":10},
      {"id":3,"name":"FlushLayoutTask","start_ns":1000000,"end_ns":91000000,"thread_id":10}],
      "resource_context":{"target_running_intervals":[
        {"start_ns":1000000,"end_ns":21000000,"thread_id":10}]}}})");
  running(row,row.at("native_frame_work_facts").at("resource_context").at("target_running_intervals").items());
  return row;
}
Value solve(const Value &row) {
  return supplementary_frame_explanations(A{row}, O{}, ControlView{});
}
Value dirty(const Value &result) {
  for (const auto &row : result.at("frame").items())
    if (row.at("root_cause_id").text() == "harmony_dirty_layout")
      return row;
  return {};
}
int main(int argc, char **argv) {
  if (argc == 2 && std::string(argv[1]) == "--stdin") {
    const std::string raw{std::istreambuf_iterator<char>(std::cin), {}};
    const auto input = parse_json(raw);
    const auto start = std::chrono::steady_clock::now();
    const auto result = supplementary_frame_explanations(
        input.at("findings"), input.at("policy"), ControlView{});
    std::cerr << "native_explanation_ms="
              << std::chrono::duration<double, std::milli>(
                     std::chrono::steady_clock::now() - start).count() << '\n';
    std::cout << result.json() << '\n';
    return 0;
  }
  const auto original = finding();
  const auto before = original.json();
  const auto cause = dirty(solve(original));
  assert(!cause.null());
  assert(std::get<double>(cause.at("impact_duration_ms").data) == 20.0);
  assert(cause.at("measurement_basis").text()=="exclusive_running");
  // Inclusive scheduler spans are context, not exclusive call intervals.
  assert(cause.at("evidence").text().find("20.00 ms（上下文，不叠加）")!=std::string::npos);
  // Raw evidence stays a full marker, not a fabricated CPU-only call.
  assert(cause.at("trace_markers").items().back().at("end_ns").integer() == 91000000);
  assert(original.json() == before);
  // The sink preserves the complete population (baseline lookup
  // and repeated-ID last-write semantics), rather than solving each row alone.
  auto baseline=original;baseline["side"]="baseline";baseline["observation_id"]="normal";baseline["count"]=0;
  auto compared=original;compared["comparison"]=O{{"baseline_observation_id","normal"}};
  auto another=compared;another["observation_id"]="second";
  const Value population=A{compared,baseline,another,compared};
  Value sink_output=O{};
  supplementary_frame_explanations_to(population,O{},ControlView{},
      [&](const std::string& id,Value value){sink_output[id]=std::move(value);});
  assert(sink_output.json()==supplementary_frame_explanations(population,O{},ControlView{}).json());
  // Other frames must not append recurrence statistics to this frame's cause.
  const auto repeated=dirty(O{{"frame",sink_output.at("second")}});
  assert(!repeated.null());
  assert(repeated.at("evidence").text().find("帧命中相同机制")==std::string::npos);
  bool stopped=false;
  try {supplementary_frame_explanations_to(population,O{},ControlView{},
      [&](const std::string&,Value){throw std::runtime_error("sink stopped");});}
  catch(const std::runtime_error& error){stopped=std::string(error.what())=="sink stopped";}
  assert(stopped);
  // Actual publication path: disk rows and legacy memory rows are identical.
  // Only OS-managed private files may be created, and must close on success
  // and cancellation without changing any input evidence.
  const auto workspace=std::filesystem::temp_directory_path()/
      ("native-explanation-spill-"+std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
  std::filesystem::create_directory(workspace);
  struct Cleanup {std::filesystem::path path;~Cleanup(){std::error_code error;std::filesystem::remove(path,error);}} cleanup{workspace};
  Value memory_publication=O{{"findings",population}},disk_publication=memory_publication;
  project_native_frame_explanations(memory_publication,O{},ControlView{});
  project_native_frame_explanations(disk_publication,O{},ControlView{},workspace.u8string());
  assert(memory_publication.json()==disk_publication.json());
  assert(std::filesystem::is_empty(workspace));
  for(const auto* stopped_phase:{"explanation_common","explanation_merge"}) {
    struct State {std::uint32_t flag=0;const char* phase;};
    State state{0,stopped_phase};ReductionProgress progress;progress.context=&state;
    progress.callback=[](void* raw,const char* phase,std::uint64_t,std::uint64_t,
        std::uint64_t,std::uint64_t,std::uint64_t)noexcept{
      auto& value=*static_cast<State*>(raw);if(std::string_view(phase)==value.phase)value.flag=1;
    };
    auto cancelled=Value(O{{"findings",population}});bool rejected=false;
    try{project_native_frame_explanations(cancelled,O{},ControlView{&state.flag,1,&progress},workspace.u8string());}
    catch(const std::runtime_error&){rejected=true;}
    assert(rejected&&std::filesystem::is_empty(workspace));
  }
  // A specific explanation admitted at final publication must remain visible
  // even if an earlier stage authorized a scheduler-only frame observation.
  auto pending=original;
  pending["frame_local_conclusion"]=O{{"eligible",true},{"status","supported"}};
  pending["hypotheses"]=A{O{{"mechanism","unknown"},{"status","insufficient"}}};
  Value publication=O{{"findings",A{pending}}};
  project_native_frame_explanations(publication,O{},ControlView{});
  const auto& final=publication.at("findings").items()[0];
  assert(!final.at("native_frame_explanations").items().empty());
  assert(!std::get<bool>(final.at("frame_local_conclusion").at("eligible").data));
  assert(final.at("frame_local_conclusion").at("reason").text()=="published_specific_explanation_has_priority");
  assert(final.at("hypotheses").json()==pending.at("hypotheses").json());
  auto row = original;
  row["native_frame_work_facts"]["functions"].items()[2]["states_ns"]=O{};
  row["native_frame_work_facts"]["functions"].items()[2]["state_intervals_ns"]=O{};
  assert(dirty(solve(row)).null()); // thread Running cannot replace call measurements
  row=original;
  running(row,A{});
  assert(dirty(solve(row)).null()); // no wall-time fallback
  running(row,A{O{{"start_ns", I(1000000)}, {"end_ns", I(3000000)}, {"thread_id", I(10)}}});
  assert(dirty(solve(row)).null()); // long marker, mostly waiting
  row = original;
  running(row,A{O{{"start_ns", I(1000000)}, {"end_ns", I(21000000)}, {"thread_id", I(11)}}});
  assert(dirty(solve(row)).null()); // another thread cannot supply CPU
  row = original;
  auto &functions = row["native_frame_work_facts"]["functions"].items();
  functions.push_back(functions.back()); // nested/duplicate intervals do not sum
  assert(std::get<double>(dirty(solve(row)).at("impact_duration_ms").data) == 20.0);
  row=original;
  row["native_frame_work_facts"]["functions"].items().push_back(O{{"id",I(4)},{"parent_id",I(3)},
      {"name","BusinessChild"},{"start_ns",I(1000000)},{"end_ns",I(11000000)},{"thread_id",I(10)}});
  running(row,A{O{{"start_ns",I(1000000)},{"end_ns",I(21000000)},{"thread_id",I(10)}}});
  assert(std::get<double>(dirty(solve(row)).at("impact_duration_ms").data)==10.0);
  row=original;
  running(row,A{O{{"start_ns", I(91000000)}, {"end_ns", I(100000000)}, {"thread_id", I(10)}}});
  assert(dirty(solve(row)).null()); // half-open boundary: touching is not overlap
  row = original;
  row["native_frame_work_facts"]["functions"].items()[2]["marker_complete"] = false;
  assert(dirty(solve(row)).null());
  std::cout << "dirty-layout measured Running smoke passed\n";
}
