#include "unit_cross_frame_opportunities.h"
#include <algorithm>
#include <cassert>
#include <iostream>
#include <stdexcept>
using namespace perfsage::unit;
using perfsage::facts::Array;
using perfsage::facts::Object;
// Typed primitive fixture, not proof of Trace parsing or causal truth. The
// separate Python tests must execute raw ftrace through the C ABI candidate.
int main() {
  perfsage::facts::Store facts;
  facts.functions[10].resize(4);
  Value source = Object{{"source_id", "source"},
                        {"sha256", std::string(64, 'a')},
                        {"side", "target"},
                        {"test_case_name", "case"},
                        {"test_case_execution_id", "A"}};
  Value observations[3] = {Object{{"observation_id", "frame-1"}},
                           Object{{"observation_id", "frame-2"}},
                           Object{{"observation_id", "frame-3"}}};
  I calls[3][9] = {{100, 180, 0, 0, 0, 1, 0, 0, 0},
                   {200, 260, 0, 0, 0, 2, 0, 0, 0},
                   {280, 340, 0, 0, 0, 3, 0, 0, 0}};
  I states[3][6] = {
      {80, 0, 0, 0, 0, 0}, {60, 0, 0, 0, 0, 0}, {60, 0, 0, 0, 0, 0}};
  Value findings[3];
  WorkEvidenceView view;
  view.identities.unit_ref = Object{{"unit_identity", "unit"},
                                    {"analysis_fingerprint", "fp"},
                                    {"kind", "trace"}};
  view.identities.sources.push_back({&source, {}});
  for (std::size_t n = 0; n < 3; ++n) {
    auto &f = facts.functions[10][n + 1];
    f.tid = 10;
    f.start = calls[n][0];
    f.end = calls[n][1];
    f.closed = true;
    f.name = "WorkUnit";
    findings[n] = Object{
        {"source_id", "source"},
        {"thread_id", 10},
        {"start_ns", calls[n][0]},
        {"end_ns", calls[n][1]},
        {"thread_identity",
         Object{{"status", "single_incarnation"},
                {"incarnations", Array{Object{{"incarnation", 1}}}}}},
        {"scope", Object{{"application", "app"},
                         {"test_case_name", "case"},
                         {"test_case_execution_id", "A"},
                         {"operation_index", n == 0 ? 1 : 2},
                         {"operation_name", n == 0 ? "open" : "scroll"}}},
        {"operation_alignment", Object{{"status", "matched"}}}};
    auto evidence = std::make_shared<ScopeEvidence>();
    evidence->calls = {calls[n], 9};
    evidence->call_states = {states[n], 6};
    view.scopes.push_back({0, n, 10, calls[n][0], calls[n][1], &observations[n],
                           &findings[n], evidence, 0, 1, 0, false});
    view.call_index.push_back(0);
    view.scope_index.push_back(std::uint32_t(n));
  }
  const CrossFrameRawCallLookup lookup{
      &facts,
      [](const void *p, std::size_t source_index, I tid,
         I identity) -> const perfsage::facts::Function * {
        if (source_index || identity < 0)
          return nullptr;
        const auto &rows =
            static_cast<const perfsage::facts::Store *>(p)->function_rows(tid);
        return std::size_t(identity) < rows.size()
                   ? &rows[std::size_t(identity)]
                   : nullptr;
      }};
  const auto bound = [&](std::size_t n) -> Value {
    return Object{{"thread_id", 10},
                  {"source_call", I(n + 1)},
                  {"start_ns", calls[n][0]},
                  {"end_ns", calls[n][1]}};
  };
  Value data = Object{{"schema", "cross-frame-work-attestations/1"},
                      {"repeated_inputs", Array{}},
                      {"queue_dependencies", Array{}},
                      {"stale_requests", Array{}}};
  for (std::size_t n = 0; n < 3; ++n)
    data["repeated_inputs"].push(Object{{"call", bound(n)},
                                        {"evidence_ref", "reviewed-input"},
                                        {"work_kind", "paint"},
                                        {"object_lifetime", "object/life1"},
                                        {"input_generation", "content1"},
                                        {"target", "view1"},
                                        {"consumer", "display"},
                                        {"input_complete", true},
                                        {"required_work", false}});
  const auto run = [&](const EvidenceMemoryReservation &prior,
                       const ControlView &control,
                       EvidenceMemoryReservation *own = nullptr) {
    source["optimization_evidence"] =
        Object{{"schema", "optimization-evidence/1"},
               {"source_id", "source"},
               {"trace_sha256", std::string(64, 'a')},
               {"scope", Object{{"thread_id", 10},
                                {"incarnation", 1},
                                {"start_ns", 0},
                                {"end_ns", 1000}}},
               {"cross_frame_observations", data}};
    return discover_cross_frame_opportunities(view, prior, Array{source},
                                              lookup, control, own);
  };
  ControlView control;
  EvidenceMemoryReservation own;
  auto result = run({}, control, &own);
  assert(result.at("candidates").items().size() == 1);
  assert(result.at("candidates").items()[0].at("status").text() ==
         "supported_pattern");
  assert(result.at("candidates")
             .items()[0]
             .at("impact_basis")
             .at("saving_ns")
             .null());
  assert(own.derived_bytes > 0 && own.derived_bytes <= 8 * 1024 * 1024 &&
         own.string_bytes <= 256 * 1024);
  data["repeated_inputs"].items()[1]["object_lifetime"] = "other-life";
  data["repeated_inputs"].items()[2]["input_generation"] = "other-content";
  assert(run({}, control).at("candidates").items().empty());
  data["repeated_inputs"].items()[1]["object_lifetime"] = "object/life1";
  data["repeated_inputs"].items()[2]["input_generation"] = "content1";
  data["repeated_inputs"].items()[0]["required_work"] = true;
  assert(run({}, control).at("candidates").items()[0].at("status").text() ==
         "refuted");
  for (auto &row : data["repeated_inputs"].items())
    row["call"]["source_call"] =
        perfsage::facts::IdentityInteger{std::string(100, '9')};
  assert(run({}, control).at("candidates").items().empty());
  data["repeated_inputs"] = Array{};
  for (std::size_t n = 1; n < 3; ++n)
    data["queue_dependencies"].push(
        Object{{"predecessor_call", bound(0)},
               {"successor_call", bound(n)},
               {"queue", "queue/life1"},
               {"predecessor_task", "task1"},
               {"successor_task", n == 1 ? "task2" : "task3"},
               {"relation", "observed_queue_predecessor"},
               {"ready_ns", 120},
               {"evidence_ref", "observed-edge"}});
  result = run({}, control);
  assert(result.at("candidates").items().size() == 1);
  assert(result.at("candidates")
             .items()[0]
             .at("impact_basis")
             .at("duration_ns")
             .integer() == 60);
  assert(result.at("candidates")
             .items()[0]
             .at("relation_evidence")
             .items()
             .size() == 2);
  for (auto &row : data["queue_dependencies"].items())
    row["relation"] = "time_adjacent";
  assert(run({}, control).at("candidates").items().empty());
  data["queue_dependencies"] = Array{};
  data["stale_requests"] =
      Array{Object{{"old_call", bound(2)},
                   {"request_origin_call", bound(0)},
                   {"current_call", bound(1)},
                   {"evidence_ref", "reviewed-task-owner"},
                   {"object_lifetime", "object/life1"},
                   {"target", "view1"},
                   {"task", "task1"},
                   {"request_generation", "request1"},
                   {"current_request_generation", "request2"},
                   {"cancelled_ns", 270},
                   {"cancellation_complete", true},
                   {"required_work", false},
                   {"consumer_present", false}}};
  result = run({}, control);
  assert(result.at("candidates").items().size() == 1 &&
         result.at("candidates").items()[0].at("status").text() ==
             "supported_pattern");
  data["stale_requests"].items()[0]["consumer_present"] = true;
  assert(run({}, control).at("candidates").items()[0].at("status").text() ==
         "refuted");
  assert(run({8 * 1024 * 1024, 0}, control, &own).null());
  assert(own.derived_bytes == 0 && own.string_bytes == 0);
  assert(run({0, 256 * 1024}, control, &own).null());
  std::uint32_t cancel = 1;
  ControlView cancelled;
  cancelled.cancelled = &cancel;
  bool stopped = false;
  try {
    run({}, cancelled);
  } catch (const std::runtime_error &) {
    stopped = true;
  }
  assert(stopped);
  const auto receipt = [](const Value &summary) {
    return Value(
        Object{{"unit_identity", "unit"},
               {"payload", Object{{"cross_frame_opportunities", summary}}}});
  };
  Value summaries = Array{receipt(result), receipt(result)};
  const auto reduced = reduce_cross_frame_opportunities(
      summaries, Object{{"analysis_fingerprint", "frozen"}}, control);
  assert(reduced.at("unit_summaries").items().size() == 1);
  assert(!std::get<bool>(reduced.at("cross_source_physical_join").data));
  auto conflict = result;
  conflict["missing"] = Array{"changed_saved_summary"};
  bool rejected = false;
  try {
    reduce_cross_frame_opportunities(Array{receipt(result), receipt(conflict)},
                                     Object{}, control);
  } catch (const std::invalid_argument &) {
    rejected = true;
  }
  assert(rejected);
  Array bulk;
  for (std::size_t i = 0; i < 130; ++i) {
    const Value summary =
        Object{{"schema", "cross-frame-opportunities/1"},
               {"detector_revision", "o04/1"},
               {"population_ref",
                Object{{"unit_identity", "unit-" + std::to_string(i)}}},
               {"complete", false},
               {"candidates", Array{}}};
    bulk.push_back(Object{
        {"unit_identity", summary.at("population_ref").at("unit_identity")},
        {"payload", Object{{"cross_frame_opportunities", summary}}}});
  }
  const auto bulk_first =
      reduce_cross_frame_opportunities(bulk, Object{}, control);
  std::reverse(bulk.begin(), bulk.end());
  const auto bulk_reverse =
      reduce_cross_frame_opportunities(bulk, Object{}, control);
  assert(bulk_first.json() == bulk_reverse.json());
  assert(bulk_first.at("unit_summaries").items().size() == 128);
  assert(bulk_first.at("omitted_units").null());
  assert(bulk_first.at("omitted_unit_references").integer() == 2);
  std::cout << "O04 typed adapter/detectors, union, identities, budgets, "
               "cancellation and saved-summary conflicts passed\n";
}
