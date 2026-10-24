#include "unit_supplementary_explanations.h"
#include "unit_json.h"
#include "unit_business.h"
#include "unit_frame_explanations.h"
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

Value finding() {
  return parse_json(R"({"observation_id":"frame","side":"target","metric_kind":"jank",
    "thread_id":10,"start_ns":0,"end_ns":100000000,"scope":{"platform":"openharmony"},
    "native_frame_work_facts":{"functions":[
      {"name":"FlushDirtyNodeUpdate","start_ns":0,"end_ns":1000000,"thread_id":10},
      {"name":"CustomNodeUpdate name:Widget","start_ns":100000,"end_ns":900000,"thread_id":10},
      {"name":"FlushLayoutTask","start_ns":1000000,"end_ns":91000000,"thread_id":10}],
      "resource_context":{"target_running_intervals":[
        {"start_ns":1000000,"end_ns":21000000,"thread_id":10}]}}})");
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
  const auto &spans = cause.at("investigation_detail").at("intervals").items();
  assert(spans.size() == 1);
  assert(spans[0].at("start_ns").integer() == 1000000);
  assert(spans[0].at("end_ns").integer() == 21000000);
  // Raw evidence stays a full marker, not a fabricated CPU-only call.
  assert(cause.at("trace_markers").items().back().at("end_ns").integer() == 91000000);
  assert(original.json() == before);
  // The sink preserves the complete population (recurrence, baseline lookup
  // and repeated-ID last-write semantics), rather than solving each row alone.
  auto baseline=original;baseline["side"]="baseline";baseline["observation_id"]="normal";baseline["count"]=0;
  auto compared=original;compared["comparison"]=O{{"baseline_observation_id","normal"}};
  auto another=compared;another["observation_id"]="second";
  const Value population=A{compared,baseline,another,compared};
  Value sink_output=O{};
  supplementary_frame_explanations_to(population,O{},ControlView{},
      [&](const std::string& id,Value value){sink_output[id]=std::move(value);});
  assert(sink_output.json()==supplementary_frame_explanations(population,O{},ControlView{}).json());
  Value old_audit=O{},sink_audit=O{};std::map<std::string,Value> sink_work;
  const auto old_work=frame_work_explanations(population,O{},O{},ControlView{},&old_audit);
  frame_work_explanations_to(population,O{},O{},ControlView{},
      [&](const std::string& id,Value value){sink_work[id]=std::move(value);},
      [&](const std::string& id,Value value){sink_audit[id]=std::move(value);});
  assert(sink_audit.json()==old_audit.json()&&sink_work.size()==old_work.size());
  for(const auto& row:old_work)assert(sink_work.at(row.first).json()==row.second.json());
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
  for(const auto* stopped_phase:{"explanation_common","explanation_work","explanation_merge"}) {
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
  auto &facts = row["native_frame_work_facts"];
  facts["resource_context"]["target_running_intervals"] = A{};
  assert(dirty(solve(row)).null()); // no wall-time fallback
  facts["resource_context"]["target_running_intervals"] = A{
      O{{"start_ns", I(1000000)}, {"end_ns", I(3000000)}, {"thread_id", I(10)}}};
  assert(dirty(solve(row)).null()); // long marker, mostly waiting
  row = original;
  row["native_frame_work_facts"]["resource_context"]["target_running_intervals"].items()[0]["thread_id"] = I(11);
  assert(dirty(solve(row)).null()); // another thread cannot supply CPU
  row = original;
  auto &functions = row["native_frame_work_facts"]["functions"].items();
  functions.push_back(functions.back()); // nested/duplicate intervals do not sum
  assert(std::get<double>(dirty(solve(row)).at("impact_duration_ms").data) == 20.0);
  row = original;
  row["native_frame_work_facts"]["resource_context"]["target_running_intervals"] = A{
      O{{"start_ns", I(91000000)}, {"end_ns", I(100000000)}, {"thread_id", I(10)}}};
  assert(dirty(solve(row)).null()); // half-open boundary: touching is not overlap
  row = original;
  row["native_frame_work_facts"]["functions"].items()[2]["complete"] = false;
  assert(dirty(solve(row)).null());
  std::cout << "dirty-layout measured Running smoke passed\n";
}
