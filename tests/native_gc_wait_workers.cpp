#include "unit_supplementary_explanations.h"
#include "unit_business.h"
#include "unit_json.h"
#include <cassert>
#include <chrono>
#include <iostream>
#include <iterator>

using namespace perfsage::unit;
using O = perfsage::facts::Object;
using A = perfsage::facts::Array;
using I = std::int64_t;

Value context() {
  return parse_json(R"({"thread_id":10,"native_frame_work_facts":{
    "sleep_investigation":{"segments":[{"start_ns":1000000,"end_ns":91000000,
      "blocker_ranking":[{"thread_id":20}]}]}}})");
}
Value waiting() {
  return parse_json(R"({"root_cause":"等待GC完成","root_cause_id":"gc_pause",
    "original_root_cause_id":"gc_completion_wait","root_cause_scope":"frame_thread",
    "thread_id":10,"supplementary":true,"impact_duration_ms":90.0,"evidence":"原始等待证据",
    "trace_markers":[{"name":"GC: Wait For Completion Alloc","thread_id":10,
      "start_ns":1000000,"end_ns":91000000}],
    "investigation_detail":{"intervals":[{"start_ns":1000000,"end_ns":91000000}],"gc_workers":[]}})");
}
Value executing() {
  return parse_json(R"({"root_cause":"依赖线程GC执行耗时","root_cause_id":"gc_execution",
    "root_cause_scope":"blocking_dependency","thread_id":20,"supplementary":true,
    "impact_duration_ms":89.0,"evidence":"原始执行证据",
    "investigation_parent":{"family":"wakeup_dependency","worker_tid":20},
    "trace_markers":[{"name":"Alloc young concurrent copying GC","thread_id":20,
      "source_call_id":124,"start_ns":0,"end_ns":90000000}],
    "investigation_detail":{"intervals":[{"start_ns":0,"end_ns":89000000}]}})");
}
int main(int argc, char** argv) {
  if(argc==2 && std::string(argv[1])=="--stdin") {
    const std::string raw{std::istreambuf_iterator<char>(std::cin),{}};
    auto input=parse_json(raw);
    project_blocking_evidence(input["causes"],input["finding"],ControlView{});
    std::cout<<input.json()<<'\n';return 0;
  }
  auto finding=context(); const auto wait=waiting(),worker=executing();
  Value causes=A{worker,wait};
  project_blocking_evidence(causes,finding,ControlView{});
  assert(causes.items().size()==1);
  const auto& result=causes.items()[0];
  assert(result.at("root_cause").text()==wait.at("root_cause").text());
  assert(result.at("impact_duration_ms").json()==wait.at("impact_duration_ms").json());
  assert(result.at("investigation_detail").at("intervals").json()==wait.at("investigation_detail").at("intervals").json());
  assert(result.at("investigation_detail").at("gc_workers").items()[0].json()==worker.json());
  assert(result.at("trace_markers").items().size()==2);
  const auto once=causes.json();
  project_blocking_evidence(causes,finding,ControlView{});
  assert(causes.json()==once); // repeated projection cannot duplicate evidence

  // Time overlap alone, an unrelated wait segment, or a touching boundary is insufficient.
  for(int scenario=0;scenario<5;++scenario) {
    auto unrelated=context();auto execution=worker;
    if(scenario==0)unrelated["native_frame_work_facts"]["sleep_investigation"]["segments"].items()[0]["blocker_ranking"]=A{};
    if(scenario==1)unrelated["native_frame_work_facts"]["sleep_investigation"]["segments"].items()[0]["end_ns"]=I(1000000);
    if(scenario==2)execution["investigation_detail"]["intervals"].items()[0]["end_ns"]=I(1000000);
    if(scenario==3)execution["trace_markers"].items().push_back(O{{"name","another GC"},{"thread_id",I(20)},
      {"source_call_id",I(125)},{"start_ns",I(92000000)},{"end_ns",I(95000000)}});
    if(scenario==4)execution["investigation_parent"]["worker_tid"]=I(30);
    Value separate=A{execution,wait};const auto before=separate.json();
    project_blocking_evidence(separate,unrelated,ControlView{});
    assert(separate.json()==before);
  }
  for(const auto& single:{wait,worker}) {
    auto owner=context();Value separate=A{single};const auto before=separate.json();
    project_blocking_evidence(separate,owner,ControlView{});assert(separate.json()==before);
  }
  // A general runtime pause is not a typed GC-completion wait.
  auto pause=wait;pause["original_root_cause_id"]="runtime_pause";
  Value independent=A{pause,worker};auto separate_owner=context();
  const auto independent_before=independent.json();
  project_blocking_evidence(independent,separate_owner,ControlView{});
  assert(independent.json()==independent_before);
  // Do not guess which wait owns a GC event when two waits match.
  Value ambiguous=A{wait,worker,wait};const auto ambiguous_before=ambiguous.json();
  project_blocking_evidence(ambiguous,separate_owner,ControlView{});
  assert(ambiguous.json()==ambiguous_before);
  // Segmented markers of the SAME source GC call remain one event.
  auto segmented=worker;
  segmented["trace_markers"].items().push_back(O{{"name","Alloc young concurrent copying GC"},
    {"thread_id",I(20)},{"source_call_id",I(124)},{"start_ns",I(0)},{"end_ns",I(500000)}});
  Value combined=A{wait,segmented};auto owner=context();
  project_blocking_evidence(combined,owner,ControlView{});assert(combined.items().size()==1);
  // Exclusive CPU work retains inclusive GC spans only for the wait edge.
  auto exclusive=worker;
  exclusive["impact_duration_ms"]=10.0;
  exclusive["impact_duration_ns"]=I(10000000);
  exclusive["measurement_basis"]="exclusive_running";
  exclusive["investigation_detail"]=O{{"context_intervals",worker.at("investigation_detail").at("intervals")}};
  combined=A{wait,exclusive};owner=context();
  project_blocking_evidence(combined,owner,ControlView{});assert(combined.items().size()==1);
  assert(combined.items()[0].at("investigation_detail").at("gc_workers").items()[0].at("impact_duration_ns").integer()==10000000);
  // Preserve an unrelated first conclusion byte for byte and the remaining order.
  const Value first=O{{"root_cause_id","function_load"},{"root_cause","ProcessMarkStack高负载"},{"rank",I(1)}};
  Value ordered=A{first,worker,wait};owner=context();
  project_blocking_evidence(ordered,owner,ControlView{});
  assert(ordered.items().size()==2 && ordered.items()[0].json()==first.json());

  // Exercise the production producer -> canonical merge -> association -> admission path.
  owner=context();owner["observation_id"]="gc-frame";owner["side"]="target";
  owner["metric_kind"]="jank";owner["start_ns"]=I(0);owner["end_ns"]=I(100000000);
  owner["primary_conclusion"]=first;
  owner["evidence"]=O{{"gc",A{O{{"kind","gc_completion_wait"},{"start_ns",I(1000000)},
    {"end_ns",I(91000000)},{"markers",wait.at("trace_markers")}}}}};
  owner["native_frame_work_facts"]["sleep_investigation"]["blocker_ranking"]=A{
    O{{"thread_id",I(20)},{"contribution_ns",I(90000000)},{"result",O{
      {"evidence",O{{"gc",A{O{{"kind","gc_execution"},{"start_ns",I(0)},
        {"end_ns",I(89000000)},{"markers",worker.at("trace_markers")}}}}}}}}}};
  // A GC execution claim now requires observed function CPU facts.
  owner["native_frame_work_facts"]["sleep_investigation"]["blocker_ranking"].items()[0]["result"]["functions"]=A{
    O{{"id",I(124)},{"parent_id",I(-1)},{"name","Alloc young concurrent copying GC"},
      {"thread_id",I(20)},{"start_ns",I(0)},{"end_ns",I(90000000)},
      {"marker_complete",true},{"states_ns",O{{"running",I(89000000)}}}}};
  Value analysis=O{{"findings",A{owner}}};
  auto reference=analysis;
  reference["findings"].items()[0]["native_frame_work_facts"]["sleep_investigation"]["blocker_ranking"]=A{};
  project_native_frame_explanations(reference,O{},ControlView{}, {},false);
  const auto expected_primary=reference.at("findings").items()[0].at("primary_conclusion");
  project_native_frame_explanations(analysis,O{},ControlView{}, {},false);
  const auto& published=analysis.at("findings").items()[0];
  assert(published.at("primary_conclusion").json()==expected_primary.json());
  const auto& explanations=published.at("native_frame_explanations").items();
  assert(explanations.size()==1 && explanations[0].at("root_cause_id").text()=="gc_pause");
  assert(explanations[0].at("impact_duration_ms").json()==wait.at("impact_duration_ms").json());
  assert(explanations[0].at("investigation_detail").at("gc_workers").items().size()==1);
  auto limited=owner;
  limited["native_frame_work_facts"]["sleep_investigation"]["blocker_ranking"].items()[0]["contribution_ns"]=I(45000000);
  Value limited_analysis=O{{"findings",A{limited}}};
  project_native_frame_explanations(limited_analysis,O{},ControlView{}, {},false);
  const auto& limited_worker=limited_analysis.at("findings").items()[0].at("native_frame_explanations").items()[0]
      .at("investigation_detail").at("gc_workers").items()[0];
  assert(limited_worker.at("impact_duration_ns").integer()==45000000);
  A batch;
  for(int i=0;i<100;++i) {
    auto frame=owner;frame["observation_id"]="gc-frame-"+std::to_string(i);batch.push_back(std::move(frame));
  }
  Value population=O{{"findings",std::move(batch)}};
  const auto batch_start=std::chrono::steady_clock::now();
  project_native_frame_explanations(population,O{},ControlView{}, {},false);
  assert(population.at("findings").items().size()==100);
  for(const auto& frame:population.at("findings").items()) {
    assert(frame.at("primary_conclusion").json()==expected_primary.json());
    assert(frame.at("native_frame_explanations").items().size()==1);
  }
  std::cout<<"GC wait/worker association smoke passed; 100_frames_ms="
    <<std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-batch_start).count()<<'\n';
}
