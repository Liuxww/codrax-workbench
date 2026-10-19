#include "unit_cross_frame_opportunities.h"
#include <algorithm>
#include <array>
#include <cassert>
#include <iostream>
#include <set>
#include <vector>

using namespace perfsage::unit;
using perfsage::facts::Array;
using perfsage::facts::Object;

// Typed adapter primitive tests only. Actual raw parsing is separately covered
// by the original 31-case C ABI suite and the new eight-case input regressions.
struct Fixture {
  perfsage::facts::Store facts;
  Value source, data;
  std::vector<Value> observations, findings;
  std::vector<std::array<I, 9>> calls;
  std::vector<std::array<I, 6>> states;
  WorkEvidenceView view;
  ControlView control;
  CrossFrameRawCallLookup lookup;

  explicit Fixture(std::size_t count = 3, bool reverse_call_identities = false)
      : source(Object{{"source_id", "source"},
                      {"sha256", std::string(64, 'a')},
                      {"side", "target"},
                      {"test_case_name", "case"},
                      {"test_case_execution_id", "execution"}}),
        data(Object{{"schema", "cross-frame-work-attestations/1"},
                    {"repeated_inputs", Array{}},
                    {"queue_dependencies", Array{}},
                    {"stale_requests", Array{}}}),
        observations(count), findings(count), calls(count), states(count) {
    facts.functions[10].resize(count + 1);
    view.identities.unit_ref = Object{{"unit_identity", "unit"},
                                      {"analysis_fingerprint", "fingerprint"},
                                      {"kind", "trace"}};
    view.identities.sources.push_back({&source, {}});
    for (std::size_t n = 0; n < count; ++n) {
      const I start = 100 + I(n) * 100;
      const I identity = I(reverse_call_identities ? count - n : n + 1);
      calls[n] = {start, start + 80, 0, 0, 0, identity, 0, 0, 0};
      states[n] = {80, 0, 0, 0, 0, 0};
      auto &f = facts.functions[10][std::size_t(identity)];
      f.tid = 10;
      f.start = start;
      f.end = start + 80;
      f.closed = true;
      f.name = "WorkUnit";
      observations[n] = Object{{"observation_id", "frame-" + std::to_string(n)}};
      findings[n] = Object{
          {"source_id", "source"},
          {"thread_id", 10},
          {"start_ns", start},
          {"end_ns", start + 80},
          {"thread_identity", Object{{"status", "single_incarnation"},
                                     {"incarnations", Array{Object{{"incarnation", 1}}}}}},
          {"scope", Object{{"test_case_name", "case"},
                           {"test_case_execution_id", "execution"}}}};
      auto evidence = std::make_shared<ScopeEvidence>();
      evidence->calls = {calls[n].data(), 9};
      evidence->call_states = {states[n].data(), 6};
      view.scopes.push_back({0, n, 10, start, start + 80, &observations[n],
                             &findings[n], evidence, 0, 1, 0, false});
      view.call_index.push_back(0);
      view.scope_index.push_back(std::uint32_t(n));
    }
    lookup = {&facts, [](const void *p, std::size_t source_index, I tid,
                        I identity) -> const perfsage::facts::Function * {
                if (source_index || identity < 0)
                  return nullptr;
                const auto &rows = static_cast<const perfsage::facts::Store *>(p)
                                       ->function_rows(tid);
                return std::size_t(identity) < rows.size()
                           ? &rows[std::size_t(identity)]
                           : nullptr;
              }};
  }

  Value bound(std::size_t n) const {
    return Object{{"thread_id", 10}, {"source_call", calls.at(n)[5]},
                  {"start_ns", calls.at(n)[0]}, {"end_ns", calls.at(n)[1]}};
  }

  Value edge(std::size_t parent, std::size_t child) const {
    return Object{{"predecessor_call", bound(parent)},
                  {"successor_call", bound(child)},
                  {"queue", "queue/lifetime"},
                  {"predecessor_task", "task-" + std::to_string(parent)},
                  {"successor_task", "task-" + std::to_string(child)},
                  {"relation", "observed_queue_predecessor"},
                  {"ready_ns", calls.at(parent)[0] + 20},
                  {"evidence_ref", "edge-" + std::to_string(parent) + "-" +
                                       std::to_string(child)}};
  }

  void repeat_three() {
    for (std::size_t n = 0; n < 3; ++n)
      data["repeated_inputs"].push(Object{
          {"call", bound(n)}, {"evidence_ref", "input-" + std::to_string(n)},
          {"work_kind", "render"}, {"object_lifetime", "object/lifetime"},
          {"input_generation", "input/generation"}, {"target", "display"},
          {"consumer", "consumer"}, {"input_complete", true},
          {"required_work", false}});
  }

  Value run() {
    source["optimization_evidence"] = Object{
        {"schema", "optimization-evidence/1"}, {"source_id", "source"},
        {"trace_sha256", std::string(64, 'a')},
        {"scope", Object{{"thread_id", 10}, {"incarnation", 1},
                         {"start_ns", 0}, {"end_ns", 10000}}},
        {"cross_frame_observations", data}};
    return discover_cross_frame_opportunities(view, {}, Array{source}, lookup,
                                              control);
  }
};

using Edges = std::set<std::pair<I, I>>;
Edges edges(const Value &result) {
  Edges found;
  for (const auto &candidate : result.at("candidates").items()) {
    std::set<I> work;
    for (const auto &ref : candidate.at("work_refs").items())
      assert(work.insert(ref.at("source_call").integer()).second);
    if (candidate.at("pattern_id").text() != "explicit_predecessor_backlog")
      continue;
    for (const auto &relation : candidate.at("relation_evidence").items())
      assert(found.insert({relation.at("predecessor").at("source_call").integer(),
                           relation.at("successor").at("source_call").integer()}).second);
  }
  return found;
}

bool missing(const Value &result, const char *reason) {
  const auto &items = result.at("missing").items();
  return std::any_of(items.begin(), items.end(), [&](const Value &v) {
    return v.text() == reason;
  });
}

int main() {
  Fixture f;
  f.data["queue_dependencies"] = Array{f.edge(0, 1), f.edge(1, 2)};
  const auto chain = f.run();
  const Edges chain_edges{{1, 2}, {2, 3}};
  assert(edges(chain) == chain_edges);
  assert(chain.at("cost").at("normalized_work_bindings").integer() == 4);
  assert(chain.at("coverage").at("examined").integer() == 3);
  std::reverse(f.data["queue_dependencies"].items().begin(),
               f.data["queue_dependencies"].items().end());
  assert(chain.json() == f.run().json());

  // Four real work references isolate R2 from R1. Query identities are opaque,
  // so stable row sorting must not be the reason an incoming edge survives.
  Fixture reverse_identities(4, true);
  reverse_identities.data["queue_dependencies"] =
      Array{reverse_identities.edge(0, 1), reverse_identities.edge(1, 2)};
  const auto opaque_order = reverse_identities.run();
  const Edges opaque_edges{{4, 3}, {3, 2}};
  assert(edges(opaque_order) == opaque_edges);
  std::reverse(reverse_identities.data["queue_dependencies"].items().begin(),
               reverse_identities.data["queue_dependencies"].items().end());
  assert(opaque_order.json() == reverse_identities.run().json());

  f.repeat_three(); // Seven semantic rows over only three physical calls.
  const auto multi = f.run();
  assert(multi.at("cost").at("normalized_work_bindings").integer() == 7);
  assert(multi.at("candidates").items().size() == 3);
  assert(edges(multi) == chain_edges);
  std::reverse(f.data["queue_dependencies"].items().begin(),
               f.data["queue_dependencies"].items().end());
  assert(multi.json() == f.run().json());

  f.data["repeated_inputs"] = Array{};
  f.data["queue_dependencies"] = Array{f.edge(0, 1), f.edge(0, 2)};
  const auto branch = f.run();
  const Edges branch_edges{{1, 2}, {1, 3}};
  assert(edges(branch) == branch_edges);
  assert(branch.at("candidates").items().size() == 1);
  assert(branch.at("candidates").items()[0].at("work_refs").items().size() == 3);
  std::reverse(f.data["queue_dependencies"].items().begin(),
               f.data["queue_dependencies"].items().end());
  assert(branch.json() == f.run().json());

  for (int change = 0; change != 3; ++change) {
    auto duplicate = f.edge(0, 1);
    if (change == 1)
      duplicate["ready_ns"] = 121;
    if (change == 2)
      duplicate["predecessor_task"] = "conflicting-parent";
    f.data["queue_dependencies"] = Array{f.edge(0, 1), f.edge(1, 2), duplicate};
    const auto unknown = f.run();
    const Edges remaining{{2, 3}};
    assert(edges(unknown) == remaining);
    assert(missing(unknown, "duplicate_detector_call_binding"));
    assert(!std::get<bool>(unknown.at("complete").data));
    std::reverse(f.data["queue_dependencies"].items().begin(),
                 f.data["queue_dependencies"].items().end());
    assert(unknown.json() == f.run().json());
  }

  auto conflicting = f.edge(1, 2);
  conflicting["predecessor_task"] = "different-physical-task-B";
  f.data["queue_dependencies"] = Array{f.edge(0, 1), conflicting};
  const auto unknown = f.run();
  assert(edges(unknown).empty());
  assert(missing(unknown, "conflicting_native_call_semantic_bindings"));
  std::reverse(f.data["queue_dependencies"].items().begin(),
               f.data["queue_dependencies"].items().end());
  assert(unknown.json() == f.run().json());

  Fixture capped(65);
  capped.repeat_three();
  for (std::size_t n = 1; n < 65; ++n)
    capped.data["queue_dependencies"].push(capped.edge(n - 1, n));
  const auto limited = capped.run();
  assert(limited.at("cost").at("normalized_work_bindings").integer() == 127);
  assert(limited.at("omitted_attestation_rows").integer() == 2);
  assert(missing(limited, "unit_attestation_admission_capacity_limited"));
  std::reverse(capped.data["queue_dependencies"].items().begin(),
               capped.data["queue_dependencies"].items().end());
  std::reverse(capped.data["repeated_inputs"].items().begin(),
               capped.data["repeated_inputs"].items().end());
  assert(limited.json() == capped.run().json());
  std::cout << "O04 rev3 semantic row cap, chain, branch, conflicts, physical "
               "uniqueness and admission permutations passed\n";
}
