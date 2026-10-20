#include "unit_cross_frame_opportunities.h"
#include "unit_json.h"
#include "unit_operations_detail.h"
#include "unit_optimization_evidence.h"
#include <algorithm>
#include <array>
#include <deque>
#include <iterator>
#include <limits>
#include <map>
#include <set>
#include <stdexcept>
#include <tuple>

namespace perfsage::unit {
namespace {
using facts::Array;
using facts::Object;
// Source-local semantic observations must already be tied to the indicated
// immutable queried call. Names, adjacent timestamps and proposals are not
// semantic identities. All text/views borrow their producer for this call.
struct CrossFrameWorkSemantics {
  enum class Pattern { repeated_input, predecessor, stale_request };
  Pattern pattern = Pattern::repeated_input;
  std::size_t work_index = 0;
  std::size_t origin_work_index = static_cast<std::size_t>(-1),
              current_work_index = static_cast<std::size_t>(-1);
  std::string_view work_instance, work_kind, object_lifetime, input_generation,
      target, consumer;
  std::string_view queue, task, predecessor, operation, current_operation,
      request_generation, current_request_generation;
  std::string_view evidence_ref;
  I ready_ns = -1, execution_start_ns = -1, cancelled_ns = -1;
  enum class Truth { unknown, no, yes };
  Truth input_complete = Truth::unknown, required_work = Truth::unknown;
  Truth consumer_present = Truth::unknown,
        cancellation_complete = Truth::unknown;
  // Explicit producer/consumer edge, never inferred from queue/time equality.
  bool predecessor_edge_observed = false;
};
struct CrossFrameWorkBindings {
  const CrossFrameWorkSemantics *data = nullptr;
  std::size_t size = 0;
  bool complete = false;
  // Owning producer's capacity reservation, including its strings. No copy.
  EvidenceMemoryReservation reservation;
  const char *missing_reason = "work_semantics_not_recorded";
};

using Truth = CrossFrameWorkSemantics::Truth;
I number(const Value &value, I fallback = -1) {
  const auto *integer = std::get_if<I>(&value.data);
  return integer ? *integer : fallback;
}

constexpr std::size_t bytes_limit = 8 * 1024 * 1024, strings_limit = 256 * 1024;
constexpr std::size_t row_limit = 8192, candidate_limit = 128,
                      member_limit = 64;
const Value &get(const Value &v, const char *k) {
  static const Value none;
  const auto *p = std::get_if<Object>(&v.data);
  if (!p)
    return none;
  const auto i = p->find(k);
  return i == p->end() ? none : i->second;
}
const Array &rows(const Value &v) {
  static const Array none;
  const auto *p = std::get_if<Array>(&v.data);
  return p ? *p : none;
}
bool yes(const Value &v) {
  const auto *b = std::get_if<bool>(&v.data);
  return b && *b;
}
void poll(const ControlView &c) {
  if (c.cancelled && *c.cancelled)
    throw std::runtime_error("cross frame opportunities cancelled");
}
bool id(std::string_view s) {
  return !s.empty() && s.size() <= 256 &&
         s.find_first_not_of(" \r\n\t") != std::string_view::npos;
}
Value text(std::string_view s) {
  return id(s) ? Value(std::string(s)) : Value();
}
bool sum(std::size_t a, std::size_t b, std::size_t &out) {
  if (b > std::numeric_limits<std::size_t>::max() - a)
    return false;
  out = a + b;
  return true;
}
struct Meter {
  std::size_t bytes = 0, strings = 0;
  bool limited = false;
  bool admit(std::size_t b, std::size_t s) {
    if (bytes > bytes_limit || strings > strings_limit ||
        b > bytes_limit - bytes || s > strings_limit - strings) {
      limited = true;
      return false;
    }
    bytes += b;
    strings += s;
    return true;
  }
};
struct Work {
  const WorkEvidenceView::Scope *scope = nullptr;
  const CrossFrameWorkSemantics *semantics = nullptr;
  I source_call = -1, start = 0, end = 0, running = -1;
  std::string_view source, side, execution, case_name;
};
using Key = std::tuple<std::string_view, std::string_view, I, I, I>;
Key key(const Work &w) {
  return {w.source, w.side, w.scope->tid, w.source_call, w.start};
}
std::string_view str(const Value &v) {
  const auto *s = std::get_if<std::string>(&v.data);
  return s && id(*s) ? std::string_view(*s) : std::string_view();
}
Value work_ref(const Work &w) {
  return Object{
      {"source_id", text(w.source)},
      {"side", text(w.side)},
      {"thread_id", w.scope->tid},
      {"source_call", w.source_call},
      {"start_ns", w.start},
      {"end_ns", w.end},
      {"work_instance",
       stable_identity("observed-work",
                       Array{text(w.source), text(w.side), w.scope->tid,
                             w.source_call, w.start, w.end})}};
}
const Value &observation_id(const WorkEvidenceView::Scope &scope) {
  static const Value none;
  if (scope.finding && !get(*scope.finding, "observation_id").null())
    return get(*scope.finding, "observation_id");
  if (!scope.observation)
    return none;
  const auto &explicit_id = get(*scope.observation, "observation_id");
  return explicit_id.null() ? get(*scope.observation, "id") : explicit_id;
}
Value scope_ref(const Work &w) {
  const auto *p = w.scope->observation;
  return Object{{"source_id", text(w.source)},
                {"side", text(w.side)},
                {"observation_id", p ? observation_id(*w.scope) : Value()},
                {"start_ns", w.scope->start_ns},
                {"end_ns", w.scope->end_ns},
                {"control", w.scope->control}};
}
using Domain = std::tuple<std::string_view, std::string_view, std::string_view,
                          std::string_view>;
Domain domain(const Work &w) {
  return {w.source, w.side, w.case_name, w.execution};
}
bool physical(const Work &w) { return id(w.source) && id(w.side); }
bool business_execution(const Work &w) {
  return id(w.case_name) && id(w.execution);
}
I union_duration(std::vector<std::pair<I, I>> &spans) {
  std::sort(spans.begin(), spans.end());
  I total = 0;
  std::size_t written = 0;
  for (std::size_t i = 0; i < spans.size(); ++i) {
    const auto p = spans[i];
    if (p.second <= p.first)
      continue;
    if (written && p.first <= spans[written - 1].second)
      spans[written - 1].second = std::max(spans[written - 1].second, p.second);
    else
      spans[written++] = p;
  }
  spans.resize(written);
  for (const auto &p : spans) {
    if (p.second - p.first > std::numeric_limits<I>::max() - total)
      return -1;
    total += p.second - p.first;
  }
  return total;
}
Value truth_value(Truth t) {
  return t == Truth::unknown ? Value() : Value(t == Truth::yes);
}
Value semantics_ref(const Work &w) {
  const auto &s = *w.semantics;
  Object result{{"work_ref", work_ref(w)},
                {"evidence_ref", text(s.evidence_ref)},
                {"origin", "caller_attested_native_call_bound"},
                {"required_work", truth_value(s.required_work)}};
  if (s.pattern == CrossFrameWorkSemantics::Pattern::repeated_input) {
    result["work_kind"] = text(s.work_kind);
    result["object_lifetime"] = text(s.object_lifetime);
    result["input_generation"] = text(s.input_generation);
    result["target"] = text(s.target);
    result["consumer"] = text(s.consumer);
    result["input_complete"] = truth_value(s.input_complete);
  } else if (s.pattern == CrossFrameWorkSemantics::Pattern::predecessor) {
    result["queue"] = text(s.queue);
    result["task"] = text(s.task);
    result["predecessor_task"] = text(s.predecessor);
    result["ready_ns"] = s.ready_ns;
    result["ready_time_origin"] = "caller_attested";
    result["execution_start_ns"] = s.execution_start_ns;
    result["explicit_edge_attested"] = s.predecessor_edge_observed;
  } else {
    result["object_lifetime"] = text(s.object_lifetime);
    result["target"] = text(s.target);
    result["task"] = text(s.task);
    result["origin_operation_ref"] = text(s.operation);
    result["current_operation_ref"] = text(s.current_operation);
    result["request_generation"] = text(s.request_generation);
    result["current_request_generation"] = text(s.current_request_generation);
    result["cancelled_ns"] =
        s.cancelled_ns < 0 ? Value() : Value(s.cancelled_ns);
    result["cancellation_origin"] = "caller_attested";
    result["cancellation_complete"] = truth_value(s.cancellation_complete);
    result["consumer_present"] = truth_value(s.consumer_present);
  }
  return result;
}
struct Discovery {
  const WorkEvidenceView &view;
  const ControlView &control;
  Meter meter;
  Array candidates;
  I unknown = 0, examined = 0, eligible = 0, omitted = 0,
    omitted_candidates = 0;
  bool complete = true;
  void emit(const char *pattern, const std::vector<const Work *> &members,
            Array missing, Array counter, Array relations,
            std::vector<std::pair<I, I>> spans, const char *basis) {
    poll(control);
    if (members.empty())
      return;
    if (candidates.size() >= candidate_limit || members.size() > member_limit) {
      ++omitted_candidates;
      complete = false;
      meter.limited = true;
      return;
    }
    // A constant upper bound prepays both durable copies and all Value/map
    // overhead before allocating any member identity or interval vectors.
    const std::size_t b = 32768 + members.size() * 32768,
                      s = 4096 + members.size() * 8192;
    if (!meter.admit(b, s)) {
      ++omitted_candidates;
      complete = false;
      return;
    }
    Array refs, scopes, evidence, semantics;
    std::set<Key> distinct;
    for (const auto *w : members) {
      if (!distinct.insert(key(*w)).second)
        continue;
      refs.push_back(work_ref(*w));
      scopes.push_back(scope_ref(*w));
      evidence.emplace_back(text(w->semantics->evidence_ref));
      semantics.push_back(semantics_ref(*w));
      const auto &s = *w->semantics;
      if (s.pattern == CrossFrameWorkSemantics::Pattern::stale_request) {
        for (const auto i : {s.origin_work_index, s.current_work_index})
          if (i < view.call_index.size()) {
            const auto &scope = view.scopes.at(view.scope_index.at(i));
            const auto *call =
                scope.evidence->calls.data + view.call_index[i] * 9;
            Work witness = *w;
            witness.scope = &scope;
            witness.source_call = call[5];
            witness.start = call[0];
            witness.end = call[1];
            relations.emplace_back(
                Object{{"kind", i == s.origin_work_index
                                    ? "caller_attested_request_origin"
                                    : "caller_attested_current_request"},
                       {"native_call", work_ref(witness)},
                       {"evidence_ref", text(s.evidence_ref)},
                       {"causal_claim", false}});
            scopes.push_back(scope_ref(witness));
          }
      }
    }
    std::sort(refs.begin(), refs.end(), [](const Value &a, const Value &b) {
      return a.json() < b.json();
    });
    std::sort(scopes.begin(), scopes.end(), [](const Value &a, const Value &b) {
      return a.json() < b.json();
    });
    std::sort(semantics.begin(), semantics.end(),
              [](const Value &a, const Value &b) {
                return get(a, "work_ref").json() < get(b, "work_ref").json();
              });
    const auto identity = stable_identity(
        "cross-frame-opportunity",
        Array{"cross-frame-opportunities/1", "o04/1", view.identities.unit_ref,
              pattern, refs, semantics});
    const bool refuted = !counter.empty();
    const bool supported = !refuted && missing.empty();
    const I duration = union_duration(spans);
    Array intervals;
    for (const auto &p : spans)
      intervals.emplace_back(Array{p.first, p.second});
    candidates.emplace_back(Object{
        {"candidate_id", identity},
        {"detector_revision", "o04/1"},
        {"pattern_id", pattern},
        {"population_ref", view.identities.unit_ref},
        {"scope_refs", std::move(scopes)},
        {"work_refs", std::move(refs)},
        {"semantic_evidence", std::move(semantics)},
        {"relation_evidence", std::move(relations)},
        {"evidence_refs", std::move(evidence)},
        {"preconditions",
         Array{"same_native_source_side_clock_domain",
               "native_source_call_binding", "explicit_semantic_identity"}},
        {"counterevidence", std::move(counter)},
        {"missing", std::move(missing)},
        {"status", refuted     ? "refuted"
                   : supported ? "supported_pattern"
                               : "needs_evidence"},
        {"causal_claim", false},
        {"implementation_status", "candidate"},
        {"benefit_status", "not_verified"},
        {"semantic_evidence_status", "caller_attested_native_call_bound"},
        {"implementation_missing",
         Array{"source_change_correctness_and_side_effects_not_checked"}},
        {"comparison_ref", Value()},
        {"coverage", Object{{"complete", complete},
                            {"normal_comparison", "not_evaluated"}}},
        {"impact_basis",
         Object{{"kind", basis},
                {"role", "work_or_relation_witness_only_not_explained_delay"},
                {"timing_origin",
                 std::string_view(pattern) == "explicit_predecessor_backlog"
                     ? "native_work_with_caller_attested_ready"
                     : "native_work_interval"},
                {"duration_ns", duration < 0 ? Value() : Value(duration)},
                {"intervals_ns", std::move(intervals)},
                {"accounting",
                 "source_local_union_not_additive_between_candidates"},
                {"saving_ns", Value()},
                {"responsible_delay_ns", Value()}}}});
  }
};
using RepeatKey = std::tuple<Domain, std::string_view, std::string_view,
                             std::string_view, std::string_view>;
void duplicate_input(Discovery &d, const std::vector<Work> &work) {
  std::map<RepeatKey, std::vector<const Work *>> groups;
  for (const auto &w : work) {
    poll(d.control);
    const auto &s = *w.semantics;
    if (s.pattern != CrossFrameWorkSemantics::Pattern::repeated_input)
      continue;
    if (!physical(w) || !id(s.work_kind) || !id(s.object_lifetime) ||
        !id(s.input_generation) || !id(s.target) ||
        s.input_complete != Truth::yes) {
      d.complete = false;
      continue;
    }
    groups[{domain(w), s.work_kind, s.object_lifetime, s.input_generation,
            s.target}]
        .push_back(&w);
  }
  for (auto &entry : groups) {
    auto &members = entry.second;
    if (members.size() < 2)
      continue;
    std::set<std::string_view> observations;
    std::set<std::string_view> instances;
    for (const auto *w : members) {
      observations.insert(str(observation_id(*w->scope)));
      instances.insert(w->semantics->work_instance);
    }
    // Repeated components of one physical call are not repeated work.
    if (instances.size() < 2 || observations.size() < 2)
      continue;
    Array missing, counter;
    std::vector<std::pair<I, I>> spans;
    for (const auto *w : members) {
      const auto &s = *w->semantics;
      if (s.required_work == Truth::yes)
        counter.emplace_back("required_animation_or_cleanup");
      else if (s.required_work == Truth::unknown)
        missing.emplace_back("business_necessity_unknown");
      if (!business_execution(*w))
        missing.emplace_back("test_case_execution_identity_unknown");
      if (!id(s.consumer))
        missing.emplace_back("consumer_identity_unknown");
      spans.emplace_back(w->start, w->end);
    }
    d.emit("same_effective_input_repeated_work", members, std::move(missing),
           std::move(counter), {}, std::move(spans),
           "observed_repeated_work_wall_union");
  }
}
void predecessor_backlog(Discovery &d, const std::vector<Work> &work) {
  using TaskKey = std::tuple<Domain, std::string_view, std::string_view>;
  std::map<TaskKey, const Work *> tasks;
  std::set<TaskKey> ambiguous;
  for (const auto &w : work) {
    poll(d.control);
    const auto &s = *w.semantics;
    if (s.pattern != CrossFrameWorkSemantics::Pattern::predecessor ||
        !physical(w) || !id(s.task) || !id(s.queue))
      continue;
    const TaskKey k{domain(w), s.queue, s.task};
    if (!tasks.emplace(k, &w).second)
      ambiguous.insert(k);
  }
  std::map<const Work *, std::vector<const Work *>> victims;
  for (const auto &w : work) {
    poll(d.control);
    const auto &s = *w.semantics;
    if (!s.predecessor_edge_observed || !id(s.predecessor))
      continue;
    const TaskKey k{domain(w), s.queue, s.predecessor};
    const auto p = tasks.find(k);
    if (p == tasks.end() || ambiguous.count(k) || !physical(w) ||
        !id(s.queue) || s.ready_ns < 0 || s.execution_start_ns < s.ready_ns) {
      d.complete = false;
      continue;
    }
    const auto *parent = p->second;
    if (parent == &w || parent->end <= s.ready_ns ||
        parent->end > s.execution_start_ns || parent->start >= parent->end)
      continue;
    victims[parent].push_back(&w);
  }
  for (auto &item : victims) {
    std::vector<const Work *> members{item.first};
    Array relations, missing;
    std::vector<std::pair<I, I>> spans;
    for (const auto *w : item.second) {
      members.push_back(w);
      const auto &s = *w->semantics;
      if (!business_execution(*w) || !business_execution(*item.first))
        missing.emplace_back("test_case_execution_identity_unknown");
      relations.emplace_back(
          Object{{"kind", "explicit_queue_predecessor"},
                 {"origin", "caller_attested_native_calls_bound"},
                 {"predecessor", work_ref(*item.first)},
                 {"successor", work_ref(*w)},
                 {"evidence_ref", text(s.evidence_ref)},
                 {"causal_claim", false}});
      spans.emplace_back(std::max(s.ready_ns, item.first->start),
                         item.first->end);
    }
    if (item.second.size() < 2)
      missing.emplace_back("sustained_backlog_not_established");
    d.emit("explicit_predecessor_backlog", members, std::move(missing), {},
           std::move(relations), std::move(spans),
           "explicit_predecessor_overlap_union");
  }
}
void stale_operation(Discovery &d, const std::vector<Work> &work) {
  std::map<std::tuple<Domain, std::string_view, std::string_view>,
           std::vector<const Work *>>
      groups;
  for (const auto &w : work) {
    poll(d.control);
    const auto &s = *w.semantics;
    if (s.pattern != CrossFrameWorkSemantics::Pattern::stale_request)
      continue;
    if (!physical(w) || !id(s.operation) || !id(s.current_operation) ||
        s.operation == s.current_operation || !id(s.task) ||
        !id(s.object_lifetime) || !id(s.request_generation) ||
        !id(s.current_request_generation) || !id(s.target)) {
      d.complete = false;
      continue;
    }
    if (s.request_generation == s.current_request_generation)
      continue;
    groups[{domain(w), s.target, s.request_generation}].push_back(&w);
  }
  for (const auto &entry : groups) {
    Array missing, counter;
    std::vector<std::pair<I, I>> spans;
    for (const auto *w : entry.second) {
      const auto &s = *w->semantics;
      if (s.consumer_present == Truth::yes)
        counter.emplace_back("still_has_consumer");
      else if (s.consumer_present == Truth::unknown)
        missing.emplace_back("consumer_coverage_unknown");
      if (s.required_work == Truth::yes)
        counter.emplace_back("necessary_cleanup");
      else if (s.required_work == Truth::unknown)
        missing.emplace_back("business_necessity_unknown");
      if (s.cancellation_complete != Truth::yes || s.cancelled_ns < 0 ||
          s.cancelled_ns > w->start)
        missing.emplace_back("prior_request_cancellation_not_observed");
      spans.emplace_back(w->start, w->end);
    }
    d.emit("cross_operation_stale_work", entry.second, std::move(missing),
           std::move(counter), {}, std::move(spans),
           "observed_stale_generation_work_union");
  }
}

// Only three per-detector row shapes are accepted. This is a bounded adapter of
// caller observations, not a generic relation table or a source of native IDs.
struct LookupStats {
  I raw_source_call_lookups = 0, scope_work_references_examined = 0,
    context_admissions = 0;
};
struct BindingOwner {
  std::vector<CrossFrameWorkSemantics> work;
  std::deque<std::string> text;
  EvidenceMemoryReservation reservation;
  std::size_t actual_strings = 0;
  I attestation_rows_examined = 0, omitted_attestation_rows = 0;
  LookupStats stats;
  bool complete = true, limited = false;
  std::set<std::string> missing;
  explicit BindingOwner() {
    work.reserve(128);
    reservation = {512 * 1024, 32768};
  }
  std::string_view keep(const Value &value) {
    const auto s = str(value);
    if (!id(s))
      return {};
    if (actual_strings + s.size() > 32768 || text.size() == 512) {
      limited = true;
      complete = false;
      return {};
    }
    actual_strings += s.size();
    text.emplace_back(s);
    return text.back();
  }
  std::string_view instance(const WorkEvidenceView &v, std::size_t i) {
    const auto &scope = v.scopes.at(v.scope_index.at(i));
    const auto *call = scope.evidence->calls.data + v.call_index.at(i) * 9;
    const auto &source =
        *v.identities.sources.at(scope.source_index).descriptor;
    return keep(stable_identity(
        "observed-work", Array{get(source, "source_id"), get(source, "side"),
                               scope.tid, call[5], call[0], call[1]}));
  }
  void append(CrossFrameWorkSemantics row) {
    if (work.size() == 128) {
      limited = true;
      complete = false;
      return;
    }
    work.push_back(row);
  }
};
Truth truth(const Value &v) {
  const auto *b = std::get_if<bool>(&v.data);
  return b ? (*b ? Truth::yes : Truth::no) : Truth::unknown;
}
std::string operation(const WorkEvidenceView::Scope &scope) {
  if (!scope.finding ||
      get(get(*scope.finding, "operation_alignment"), "status").text() !=
          "matched")
    return {};
  const auto identity =
      operation_analysis::operation_identity(get(*scope.finding, "scope"), "");
  return identity.empty() ? std::string()
                          : stable_identity("native-operation", identity);
}
bool bind_call(const WorkEvidenceView &view, std::size_t source,
               const Value &binding, OptimizationEvidence &external,
               const CrossFrameRawCallLookup &lookup, LookupStats &stats,
               const ControlView &control, std::size_t &index,
               std::string &reason) {
  const I tid = number(get(binding, "thread_id")),
          identity = number(get(binding, "source_call")),
          start = number(get(binding, "start_ns")),
          end = number(get(binding, "end_ns"));
  if (tid <= 0 || identity < 0 || start < 0 || end <= start) {
    reason = "native_call_binding_invalid";
    return false;
  }
  const auto &src = view.identities.sources.at(source);
  if (!get(binding, "source_id").null() &&
      get(binding, "source_id").text() !=
          get(*src.descriptor, "source_id").text()) {
    reason = "native_call_source_conflict";
    return false;
  }
  if (!lookup.find) {
    reason = "native_source_call_lookup_unavailable";
    return false;
  }
  ++stats.raw_source_call_lookups;
  const auto *original = lookup.find(lookup.context, source, tid, identity);
  if (!original) {
    reason = "native_call_not_observed";
    return false;
  }
  if (!original->closed || original->asynchronous || original->tid != tid ||
      original->start != start || original->end != end) {
    reason = "native_call_incomplete_or_clipped";
    return false;
  }
  bool found = false;
  std::string best;
  for (std::size_t i = 0; i < view.call_index.size(); ++i) {
    if ((i & 127u) == 0)
      poll(control);
    ++stats.scope_work_references_examined;
    const auto &scope = view.scopes.at(view.scope_index.at(i));
    if (scope.source_index != source || scope.tid != tid || !scope.evidence ||
        !scope.finding)
      continue;
    if (str(get(*scope.finding, "source_id")) !=
        str(get(*src.descriptor, "source_id"))) {
      reason = "native_finding_source_identity_conflict";
      continue;
    }
    const auto finding_side = str(get(*scope.finding, "side"));
    if (!finding_side.empty() &&
        finding_side != str(get(*src.descriptor, "side"))) {
      reason = "native_finding_side_identity_conflict";
      continue;
    }
    const auto row = view.call_index[i];
    if (row >= scope.evidence->calls.size / 9)
      throw std::invalid_argument("cross frame borrowed row invalid");
    const auto *c = scope.evidence->calls.data + row * 9;
    if (c[5] != identity || c[0] != start || c[1] != end ||
        scope.evidence->call_states.data[row * 6 + 5] != 0)
      continue;
    const Value *context = nullptr;
    try {
      ++stats.context_admissions;
      context =
          external.observation_context(*scope.finding, tid, reason, control);
    } catch (const std::out_of_range &) {
      reason = "external_evidence_integer_out_of_range";
    } catch (const std::bad_variant_access &) {
      reason = "external_evidence_type_invalid";
    } catch (const std::invalid_argument &) {
      reason = "external_evidence_invalid";
    }
    if (!context)
      continue;
    const auto observation = str(observation_id(scope));
    if (!id(observation)) {
      reason = "native_observation_identity_unknown";
      continue;
    }
    if (!found || observation < std::string_view(best)) {
      index = i;
      best = std::string(observation);
      found = true;
    }
  }
  if (!found && reason.empty())
    reason = "native_call_not_in_admitted_work";
  return found;
}
} // namespace

static Value discover_bound_cross_frame_opportunities(
    const WorkEvidenceView &view, const EvidenceMemoryReservation &prior,
    const CrossFrameWorkBindings &bindings, const ControlView &control,
    EvidenceMemoryReservation *own) {
  poll(control);
  if (bindings.size && !bindings.data)
    throw std::invalid_argument("cross frame bindings missing storage");
  Discovery d{view, control, {}, {}, 0, 0, 0, 0, 0, true};
  if (own)
    *own = {};
  const auto b = prior.derived_bytes, s = prior.string_bytes;
  if (!sum(b, bindings.reservation.derived_bytes, d.meter.bytes) ||
      !sum(s, bindings.reservation.string_bytes, d.meter.strings) ||
      !d.meter.admit(16384, 4096))
    return Value();
  const auto count = std::min(bindings.size, row_limit);
  if (!d.meter.admit(count * (sizeof(Work) + sizeof(std::size_t) * 16 + 512),
                     0))
    return Value();
  d.complete = bindings.complete && !view.capacity_limited &&
               bindings.size <= row_limit &&
               view.identities.population_coverage.status ==
                   WorkIdentityView::PopulationCoverage::Status::complete;
  d.omitted = I(bindings.size - count);
  std::vector<Work> work;
  work.reserve(count);
  std::map<std::pair<Key, int>, std::size_t> seen;
  std::set<std::size_t> bound, conflicting;
  for (std::size_t n = 0; n < count; ++n) {
    poll(control);
    const auto &semantic = bindings.data[n];
    if (semantic.work_index >= view.call_index.size()) {
      d.complete = false;
      continue;
    }
    const auto si = view.scope_index.at(semantic.work_index);
    const auto &scope = view.scopes.at(si);
    if (!scope.evidence || scope.source_index >= view.identities.sources.size())
      throw std::invalid_argument("cross frame work source unavailable");
    const auto row = view.call_index[semantic.work_index];
    const auto &e = *scope.evidence;
    if (row >= e.calls.size / 9 || row >= e.call_states.size / 6)
      throw std::invalid_argument("cross frame work columns malformed");
    const auto *c = e.calls.data + row * 9;
    const auto &source =
        *view.identities.sources[scope.source_index].descriptor;
    Work w{&scope,
           &semantic,
           c[5],
           c[0],
           c[1],
           e.call_states.data[row * 6],
           str(get(source, "source_id")),
           str(get(source, "side")),
           str(get(source, "test_case_execution_id")),
           str(get(source, "test_case_name"))};
    if (scope.finding) {
      const auto &native = get(*scope.finding, "scope");
      const auto execution = str(get(native, "test_case_execution_id")),
                 case_name = str(get(native, "test_case_name"));
      if (!execution.empty()) {
        if (!w.execution.empty() && w.execution != execution) {
          w.execution = {};
          d.complete = false;
        } else
          w.execution = execution;
      }
      if (!case_name.empty()) {
        if (!w.case_name.empty() && w.case_name != case_name) {
          w.case_name = {};
          d.complete = false;
        } else
          w.case_name = case_name;
      }
    }
    if (!id(semantic.work_instance) || !id(semantic.evidence_ref) ||
        w.start < 0 || w.end <= w.start) {
      d.complete = false;
      continue;
    }
    const auto inserted = seen.emplace(
        std::make_pair(key(w), int(semantic.pattern)), work.size());
    if (!inserted.second) {
      const auto &previous = *work[inserted.first->second].semantics;
      bool conflict = previous.work_instance != semantic.work_instance ||
                      previous.queue != semantic.queue ||
                      previous.task != semantic.task;
      if (semantic.pattern == CrossFrameWorkSemantics::Pattern::predecessor) {
        // A physical task can be a successor and a later edge's parent.
        // Parent witnesses carry no incoming edge; they must never erase it.
        if (previous.predecessor_edge_observed &&
            semantic.predecessor_edge_observed)
          conflict = conflict || previous.predecessor != semantic.predecessor ||
                     previous.ready_ns != semantic.ready_ns ||
                     previous.execution_start_ns != semantic.execution_start_ns;
        if (!conflict &&
            ((!previous.predecessor_edge_observed &&
              semantic.predecessor_edge_observed) ||
             (previous.predecessor_edge_observed ==
                  semantic.predecessor_edge_observed &&
              semantic.evidence_ref < previous.evidence_ref)))
          work[inserted.first->second].semantics = &semantic;
      } else {
        conflict = conflict ||
                   previous.input_generation != semantic.input_generation ||
                   previous.object_lifetime != semantic.object_lifetime ||
                   previous.target != semantic.target ||
                   previous.request_generation != semantic.request_generation;
      }
      if (conflict) {
        conflicting.insert(inserted.first->second);
        d.complete = false;
      }
      continue;
    }
    bound.insert(semantic.work_index);
    work.push_back(w);
  }
  if (!conflicting.empty()) {
    std::size_t written = 0;
    bound.clear();
    for (std::size_t i = 0; i < work.size(); ++i)
      if (!conflicting.count(i)) {
        bound.insert(work[i].semantics->work_index);
        work[written++] = work[i];
      }
    work.resize(written);
  }
  d.examined = I(bound.size());
  d.eligible = I(view.call_index.size());
  d.unknown = I(view.call_index.size() - bound.size());
  std::sort(work.begin(), work.end(),
            [](const Work &a, const Work &b) { return key(a) < key(b); });
  duplicate_input(d, work);
  predecessor_backlog(d, work);
  stale_operation(d, work);
  std::sort(d.candidates.begin(), d.candidates.end(),
            [](const Value &a, const Value &b) {
              return get(a, "candidate_id").text() <
                     get(b, "candidate_id").text();
            });
  if (d.meter.limited || d.unknown || d.omitted || d.omitted_candidates)
    d.complete = false;
  if (!d.complete)
    for (auto &candidate : d.candidates)
      candidate["coverage"]["complete"] = false;
  Array missing;
  if (!bindings.complete)
    missing.emplace_back(bindings.missing_reason);
  if (!conflicting.empty())
    missing.emplace_back("conflicting_native_call_semantic_bindings");
  if (own)
    *own = {d.meter.bytes - prior.derived_bytes,
            d.meter.strings - prior.string_bytes};
  return Object{
      {"schema", "cross-frame-opportunities/1"},
      {"detector_revision", "o04/1"},
      {"population_ref", view.identities.unit_ref},
      {"candidates", std::move(d.candidates)},
      {"detectors",
       Array{"same_effective_input_repeated_work",
             "explicit_predecessor_backlog", "cross_operation_stale_work"}},
      {"missing", std::move(missing)},
      {"coverage", Object{{"eligible", d.eligible},
                          {"examined", d.examined},
                          {"unknown", d.unknown},
                          {"omitted", d.omitted},
                          {"complete", d.complete},
                          {"unit", "admitted_scope_call_reference"},
                          {"normal_population", view.normal_population},
                          {"normal_comparison", "not_evaluated"}}},
      {"complete", d.complete},
      {"omitted_candidates", d.omitted_candidates},
      {"capacity_limited", d.meter.limited},
      {"additional_queries", 0},
      {"shared_total_reserved_bytes", I(d.meter.bytes)},
      {"shared_total_string_reserved_bytes", I(d.meter.strings)},
      {"accounting", "supplemental_candidates_no_root_or_count_changes"}};
}

Value discover_cross_frame_opportunities(const WorkEvidenceView &view,
                                         const EvidenceMemoryReservation &prior,
                                         const Value &descriptors,
                                         const CrossFrameRawCallLookup &lookup,
                                         const ControlView &control,
                                         EvidenceMemoryReservation *own) {
  if (own)
    *own = {};
  poll(control);
  const auto requested_source = [](const Value &source) {
    return !get(get(source, "optimization_evidence"),
                "cross_frame_observations")
                .null() ||
           id(str(
               get(get(get(source, "optimization_evidence_intake"), "sections"),
                   "cross_frame_observations")));
  };
  bool requested = false, known_extension = false;
  for (const auto &source : rows(descriptors)) {
    if (requested_source(source))
      requested = true;
    known_extension |= requested_source(source);
  }
  if (!requested)
    return Value(); // Legacy absence adds no audit leaf.
  // Prepay the maximum normalized adapter storage before allocating it.
  if (prior.derived_bytes > bytes_limit - 512 * 1024 ||
      prior.string_bytes > strings_limit - 32768)
    return Value();
  BindingOwner owner;
  OptimizationEvidence external(descriptors);
  Array detector_inputs;
  std::set<std::tuple<std::size_t, int, I, I, I, I>> admitted_rows;
  std::array<std::size_t, 16> sources{};
  std::size_t source_count = 0;
  const auto source_key = [&](std::size_t i) {
    const auto &s = *view.identities.sources[i].descriptor;
    return std::make_pair(str(get(s, "source_id")), str(get(s, "side")));
  };
  std::size_t eligible_sources = 0;
  for (std::size_t i = 0; i < view.identities.sources.size(); ++i) {
    poll(control);
    if (!requested_source(*view.identities.sources[i].descriptor))
      continue;
    ++eligible_sources;
    std::size_t position = 0;
    while (position < source_count &&
           source_key(sources[position]) < source_key(i))
      ++position;
    if (position == sources.size())
      continue;
    const auto end = std::min(source_count, sources.size() - 1);
    for (std::size_t n = end; n > position; --n)
      sources[n] = sources[n - 1];
    sources[position] = i;
    if (source_count < sources.size())
      ++source_count;
  }
  const auto omitted_sources = eligible_sources - source_count;
  if (omitted_sources) {
    owner.complete = false;
    owner.limited = true;
    owner.missing.insert("source_attestation_admission_capacity_limited");
  }
  for (std::size_t source_position = 0; source_position < source_count;
       ++source_position) {
    poll(control);
    const auto source = sources[source_position];
    const Value *document = nullptr;
    std::string reason = "native_scope_finding_not_available";
    for (const auto &scope : view.scopes) {
      if (scope.source_index != source || !scope.finding)
        continue;
      const auto &descriptor = *view.identities.sources.at(source).descriptor;
      if (str(get(*scope.finding, "source_id")) !=
          str(get(descriptor, "source_id"))) {
        reason = "native_finding_source_identity_conflict";
        continue;
      }
      const auto finding_side = str(get(*scope.finding, "side"));
      if (!finding_side.empty() &&
          finding_side != str(get(descriptor, "side"))) {
        reason = "native_finding_side_identity_conflict";
        continue;
      }
      try {
        ++owner.stats.context_admissions;
        document = external.observation_context(*scope.finding, scope.tid,
                                                reason, control);
      } catch (const std::out_of_range &) {
        reason = "external_evidence_integer_out_of_range";
      } catch (const std::bad_variant_access &) {
        reason = "external_evidence_type_invalid";
      } catch (const std::invalid_argument &) {
        reason = "external_evidence_invalid";
      }
      if (document)
        break;
    }
    if (!document) {
      owner.complete = false;
      owner.missing.insert(reason);
      continue;
    }
    const auto &observations = get(*document, "cross_frame_observations");
    if (observations.null())
      continue;
    known_extension = true;
    if (get(observations, "schema").text() !=
        "cross-frame-work-attestations/1") {
      owner.complete = false;
      owner.missing.insert("cross_frame_attestation_schema_unsupported");
      continue;
    }
    for (int detector = 0; detector < 3; ++detector) {
      poll(control);
      const char *field = detector == 0   ? "repeated_inputs"
                          : detector == 1 ? "queue_dependencies"
                                          : "stale_requests";
      const auto *entries = std::get_if<Array>(&get(observations, field).data);
      if (!entries) {
        owner.complete = false;
        owner.missing.insert(std::string(field) + "_not_recorded");
        detector_inputs.emplace_back(
            Object{{"source_index", I(source)},
                   {"detector", field},
                   {"status", "needs_evidence"},
                   {"reason", "observations_not_collected"}});
        continue;
      }
      if (entries->size() > 64) {
        owner.omitted_attestation_rows += I(entries->size());
        owner.complete = false;
        owner.limited = true;
        owner.missing.insert(std::string(field) + "_capacity_limited");
        detector_inputs.emplace_back(Object{{"source_index", I(source)},
                                            {"detector", field},
                                            {"status", "needs_evidence"},
                                            {"omitted", I(entries->size())}});
        continue;
      }
      // A duplicated row is ambiguous input, including byte-identical
      // duplicates. Reject every occurrence, rather than trusting first.
      using LocalKey = std::tuple<I, I, I, I>;
      std::map<LocalKey, std::size_t> occurrences;
      for (const auto &row : *entries) {
        poll(control);
        const auto &call = get(row, detector == 1   ? "successor_call"
                                    : detector == 2 ? "old_call"
                                                    : "call");
        ++occurrences[{
            number(get(call, "thread_id")), number(get(call, "source_call")),
            number(get(call, "start_ns")), number(get(call, "end_ns"))}];
      }
      // Bounded borrowed row order makes the existing admission cap independent
      // of transport order. Repeated main-call keys remain rejected as before.
      std::array<const Value *, 64> ordered{};
      std::size_t ordered_size = 0;
      for (const auto &row : *entries)
        ordered[ordered_size++] = &row;
      const auto main_call_key = [detector](const Value &row) {
        const auto &call = get(row, detector == 1   ? "successor_call"
                                   : detector == 2 ? "old_call" : "call");
        return LocalKey{number(get(call, "thread_id")),
                        number(get(call, "source_call")),
                        number(get(call, "start_ns")),
                        number(get(call, "end_ns"))};
      };
      std::sort(ordered.begin(), ordered.begin() + ordered_size,
                [&](const Value *a, const Value *b) {
                  return main_call_key(*a) < main_call_key(*b);
                });
      I admitted = 0;
      for (std::size_t ordinal = 0; ordinal < ordered_size; ++ordinal) {
        const auto &row = *ordered[ordinal];
        poll(control);
        std::size_t index = 0;
        if (owner.attestation_rows_examined == 128 ||
            owner.work.size() + (detector == 1 ? 2 : 1) > 128) {
          ++owner.omitted_attestation_rows;
          owner.limited = true;
          owner.complete = false;
          owner.missing.insert("unit_attestation_admission_capacity_limited");
          continue;
        }
        ++owner.attestation_rows_examined;
        const auto &call = get(row, detector == 1   ? "successor_call"
                                    : detector == 2 ? "old_call"
                                                    : "call");
        if (occurrences.at({number(get(call, "thread_id")),
                            number(get(call, "source_call")),
                            number(get(call, "start_ns")),
                            number(get(call, "end_ns"))}) > 1) {
          owner.complete = false;
          owner.missing.insert("duplicate_detector_call_binding");
          continue;
        }
        if (!bind_call(view, source, call, external, lookup, owner.stats,
                       control, index, reason)) {
          owner.complete = false;
          owner.missing.insert(reason);
          continue;
        }
        const auto stamp = std::make_tuple(
            source, detector, number(get(call, "thread_id")),
            number(get(call, "source_call")), number(get(call, "start_ns")),
            number(get(call, "end_ns")));
        if (!admitted_rows.insert(stamp).second) {
          owner.complete = false;
          owner.missing.insert("duplicate_detector_call_binding");
          continue;
        }
        CrossFrameWorkSemantics s;
        s.work_index = index;
        s.pattern = CrossFrameWorkSemantics::Pattern(detector);
        s.work_instance = owner.instance(view, index);
        s.evidence_ref = owner.keep(get(row, "evidence_ref"));
        s.object_lifetime = owner.keep(get(row, "object_lifetime"));
        s.target = owner.keep(get(row, "target"));
        s.required_work = truth(get(row, "required_work"));
        s.consumer = owner.keep(get(row, "consumer"));
        if (detector == 0) {
          s.work_kind = owner.keep(get(row, "work_kind"));
          s.input_generation = owner.keep(get(row, "input_generation"));
          s.input_complete = truth(get(row, "input_complete"));
          if (!id(s.work_kind) || !id(s.object_lifetime) ||
              !id(s.input_generation) || !id(s.target) || !id(s.evidence_ref) ||
              s.input_complete != Truth::yes) {
            owner.complete = false;
            owner.missing.insert("repeated_inputs_identity_incomplete");
            continue;
          }
          owner.append(s);
          ++admitted;
          continue;
        }
        if (detector == 1) {
          std::size_t p = 0;
          if (!bind_call(view, source, get(row, "predecessor_call"), external,
                         lookup, owner.stats, control, p, reason)) {
            owner.complete = false;
            owner.missing.insert(reason);
            continue;
          }
          s.queue = owner.keep(get(row, "queue"));
          s.task = owner.keep(get(row, "successor_task"));
          s.predecessor = owner.keep(get(row, "predecessor_task"));
          s.predecessor_edge_observed =
              get(row, "relation").text() == "observed_queue_predecessor";
          s.ready_ns = number(get(row, "ready_ns"));
          s.execution_start_ns = number(get(call, "start_ns"));
          if (!id(s.queue) || !id(s.task) || !id(s.predecessor) ||
              !id(s.evidence_ref) || !s.predecessor_edge_observed) {
            owner.complete = false;
            owner.missing.insert("explicit_predecessor_relation_not_observed");
            continue;
          }
          CrossFrameWorkSemantics parent = s;
          parent.work_index = p;
          parent.work_instance = owner.instance(view, p);
          parent.task = s.predecessor;
          parent.predecessor = {};
          parent.predecessor_edge_observed = false;
          parent.ready_ns = -1;
          parent.execution_start_ns = -1;
          parent.required_work = Truth::unknown;
          owner.append(parent);
          owner.append(s);
          ++admitted;
          continue;
        }
        std::size_t current = 0, origin = 0;
        if (!bind_call(view, source, get(row, "current_call"), external, lookup,
                       owner.stats, control, current, reason)) {
          owner.complete = false;
          owner.missing.insert(reason);
          continue;
        }
        if (!bind_call(view, source, get(row, "request_origin_call"), external,
                       lookup, owner.stats, control, origin, reason)) {
          owner.complete = false;
          owner.missing.insert(reason);
          continue;
        }
        const auto &old_scope = view.scopes.at(view.scope_index.at(origin));
        const auto &current_scope =
            view.scopes.at(view.scope_index.at(current));
        const auto &stale_scope = view.scopes.at(view.scope_index.at(index));
        const auto &old_business = get(*old_scope.finding, "scope");
        const auto &current_business = get(*current_scope.finding, "scope");
        const auto &stale_business = get(*stale_scope.finding, "scope");
        bool same_execution = true;
        for (const char *field : {"test_case_name", "test_case_execution_id"}) {
          const auto id = str(get(old_business, field));
          same_execution &= !id.empty() &&
                            id == str(get(current_business, field)) &&
                            id == str(get(stale_business, field));
        }
        if (!same_execution) {
          owner.complete = false;
          owner.missing.insert(
              "physical_execution_identity_unknown_or_conflicting");
          continue;
        }
        s.operation = owner.keep(operation(old_scope));
        s.current_operation = owner.keep(operation(current_scope));
        s.origin_work_index = origin;
        s.current_work_index = current;
        s.task = owner.keep(get(row, "task"));
        s.request_generation = owner.keep(get(row, "request_generation"));
        s.current_request_generation =
            owner.keep(get(row, "current_request_generation"));
        s.cancelled_ns = number(get(row, "cancelled_ns"));
        s.cancellation_complete = truth(get(row, "cancellation_complete"));
        s.consumer_present = truth(get(row, "consumer_present"));
        if (!id(s.operation) || !id(s.current_operation) ||
            s.operation == s.current_operation || !id(s.task) ||
            !id(s.object_lifetime) || !id(s.target) ||
            !id(s.request_generation) || !id(s.current_request_generation) ||
            !id(s.evidence_ref)) {
          owner.complete = false;
          owner.missing.insert(
              "native_operation_or_request_identity_incomplete");
          continue;
        }
        const auto *origin_call =
            old_scope.evidence->calls.data + view.call_index[origin] * 9;
        const auto *current_call =
            current_scope.evidence->calls.data + view.call_index[current] * 9;
        if (origin_call[0] >= current_call[0] ||
            current_call[0] > number(get(call, "start_ns"))) {
          owner.complete = false;
          owner.missing.insert("request_generation_order_not_observed");
          continue;
        }
        if (s.cancelled_ns >= 0 && s.cancelled_ns < origin_call[0]) {
          owner.complete = false;
          owner.missing.insert("cancellation_precedes_request_origin");
          continue;
        }
        owner.append(s);
        ++admitted;
      }
      detector_inputs.emplace_back(
          Object{{"source_index", I(source)},
                 {"detector", field},
                 {"status", "caller_attested_native_call_bound"},
                 {"examined_rows", I(entries->size())},
                 {"admitted_rows", admitted},
                 {"causal_claim", false}});
    }
  }
  if (!known_extension)
    return Value(); // Existing non-O04 metadata remains unchanged.
  CrossFrameWorkBindings bindings{owner.work.data(), owner.work.size(),
                                  owner.complete, owner.reservation,
                                  "caller_observation_coverage_incomplete"};
  auto result = discover_bound_cross_frame_opportunities(view, prior, bindings,
                                                         control, own);
  if (!result.null()) {
    Array gaps;
    auto all_missing = owner.missing;
    for (const auto &gap : rows(get(result, "missing")))
      all_missing.insert(gap.text());
    for (const auto &gap : all_missing)
      gaps.emplace_back(gap);
    result["missing"] = std::move(gaps);
    result["detector_inputs"] = std::move(detector_inputs);
    result["omitted_sources"] = I(omitted_sources);
    result["omitted_attestation_rows"] = owner.omitted_attestation_rows;
    result["cost"] =
        Object{{"attestation_rows_examined", owner.attestation_rows_examined},
               {"normalized_work_bindings", I(owner.work.size())},
               {"raw_source_call_lookups", owner.stats.raw_source_call_lookups},
               {"scope_work_references_examined",
                owner.stats.scope_work_references_examined},
               {"context_admissions", owner.stats.context_admissions},
               {"source_metadata_admitted", I(source_count)}};
    if (owner.limited)
      result["capacity_limited"] = true;
  }
  return result;
}

Value reduce_cross_frame_opportunities(const Value &verified_resolved_receipts,
                                       const Value &frozen,
                                       const ControlView &control,
                                       const EvidenceMemoryReservation &prepaid,
                                       EvidenceMemoryReservation *own) {
  if (own)
    *own = {};
  const auto unwrap = [](const Value &value) -> const Value & {
    const auto &wrapped = get(value, "receipt");
    return std::holds_alternative<Object>(wrapped.data) ? wrapped : value;
  };
  if (std::none_of(rows(verified_resolved_receipts).begin(),
                   rows(verified_resolved_receipts).end(),
                   [&](const Value &row) {
                     poll(control);
                     return !get(get(unwrap(row), "payload"),
                                 "cross_frame_opportunities")
                                 .null();
                   }))
    return Value();
  poll(control);
  Meter meter{prepaid.derived_bytes, prepaid.string_bytes, false};
  // Includes top-k borrowed indexes, retained IDs, recursion scratch and outer
  // result capacity. The input documents remain owned by the verified caller.
  if (!meter.admit(65536, 4096))
    return Value();
  bool complete = true;
  const auto same = [&](const auto &self, const Value &left, const Value &right,
                        std::size_t depth, std::size_t &nodes) -> int {
    poll(control);
    if (depth > 24 || ++nodes > 16384)
      return -1;
    if (left.data.index() != right.data.index())
      return 0;
    if (left.null())
      return 1;
    if (const auto *v = std::get_if<bool>(&left.data))
      return *v == std::get<bool>(right.data);
    if (const auto *v = std::get_if<I>(&left.data))
      return *v == std::get<I>(right.data);
    if (const auto *v = std::get_if<double>(&left.data))
      return *v == std::get<double>(right.data);
    if (const auto *v = std::get_if<std::string>(&left.data)) {
      if (v->size() > 4096 || std::get<std::string>(right.data).size() > 4096)
        return -1;
      return *v == std::get<std::string>(right.data);
    }
    if (const auto *v = std::get_if<Array>(&left.data)) {
      const auto &other = std::get<Array>(right.data);
      if (v->size() != other.size())
        return 0;
      if (v->size() > 4096)
        return -1;
      for (std::size_t i = 0; i < v->size(); ++i) {
        const int result = self(self, (*v)[i], other[i], depth + 1, nodes);
        if (result != 1)
          return result;
      }
      return 1;
    }
    if (const auto *v = std::get_if<Object>(&left.data)) {
      const auto &other = std::get<Object>(right.data);
      if (v->size() != other.size())
        return 0;
      if (v->size() > 128)
        return -1;
      auto j = other.begin();
      for (const auto &field : *v) {
        if (field.first != j->first)
          return 0;
        if (field.first.size() > 256)
          return -1;
        const int result =
            self(self, field.second, j->second, depth + 1, nodes);
        if (result != 1)
          return result;
        ++j;
      }
      return 1;
    }
    return -1;
  };
  std::map<std::string_view, const Value *> selected;
  // Stable unit identity, not arrival order, determines the bounded prefix.
  for (const auto &row : rows(verified_resolved_receipts)) {
    poll(control);
    const auto &receipt = unwrap(row);
    const auto &summary =
        get(get(receipt, "payload"), "cross_frame_opportunities");
    if (get(summary, "schema").text() != "cross-frame-opportunities/1" ||
        get(summary, "detector_revision").text() != "o04/1")
      continue;
    const auto unit = str(get(receipt, "unit_identity"));
    if (unit.empty() ||
        unit != str(get(get(summary, "population_ref"), "unit_identity")))
      throw std::invalid_argument(
          "cross frame opportunity unit identity mismatch");
    const auto previous = selected.find(unit);
    if (previous != selected.end()) {
      std::size_t nodes = 0;
      const auto equal = same(same, *previous->second, summary, 0, nodes);
      if (!equal)
        throw std::invalid_argument("conflicting cross frame opportunity unit");
      if (equal < 0)
        complete = false;
      continue;
    }
    if (selected.size() == 128) {
      auto last = std::prev(selected.end());
      if (unit > last->first)
        continue;
      selected.erase(last);
    }
    selected.emplace(unit, &summary);
  }
  Array units;
  std::set<std::string_view> retained;
  for (const auto &item : selected) {
    poll(control);
    const auto &summary = *item.second;
    std::size_t nodes = 0, text_bytes = 0;
    const auto measure = [&](const auto &self, const Value &value,
                             std::size_t depth) -> bool {
      if (depth > 24 || ++nodes > 16384)
        return false;
      if (const auto *text = std::get_if<std::string>(&value.data)) {
        if (text->size() > 4096 || text_bytes > 131072 - text->size())
          return false;
        text_bytes += text->size();
      } else if (const auto *array = std::get_if<Array>(&value.data)) {
        if (array->size() > 4096)
          return false;
        for (const auto &child : *array) {
          poll(control);
          if (!self(self, child, depth + 1))
            return false;
        }
      } else if (const auto *object = std::get_if<Object>(&value.data)) {
        if (object->size() > 128)
          return false;
        for (const auto &field : *object) {
          poll(control);
          if (field.first.size() > 256 ||
              text_bytes > 131072 - field.first.size())
            return false;
          text_bytes += field.first.size();
          if (!self(self, field.second, depth + 1))
            return false;
        }
      } else if (std::holds_alternative<facts::IdentityInteger>(value.data))
        return false;
      return true;
    };
    if (!measure(measure, summary, 0)) {
      complete = false;
      continue;
    }
    const auto b = nodes * 384 + text_bytes * 12 + 8192,
               strings = text_bytes * 2;
    if (!meter.admit(b, strings)) {
      complete = false;
      continue;
    }
    complete &= yes(get(summary, "complete"));
    retained.insert(item.first);
    units.push_back(summary);
  }
  // Count references against the FINAL stable selection. Duplicates outside
  // the bounded prefix cannot be counted as distinct units; leave that unknown.
  std::size_t missing_refs = 0, omitted_refs = 0, outside_refs = 0;
  for (const auto &row : rows(verified_resolved_receipts)) {
    poll(control);
    const auto &receipt = unwrap(row);
    const auto &summary =
        get(get(receipt, "payload"), "cross_frame_opportunities");
    if (get(summary, "schema").text() != "cross-frame-opportunities/1" ||
        get(summary, "detector_revision").text() != "o04/1") {
      ++missing_refs;
      continue;
    }
    const auto unit = str(get(receipt, "unit_identity"));
    if (!selected.count(unit))
      ++outside_refs;
    if (!retained.count(unit))
      ++omitted_refs;
  }
  if (missing_refs || omitted_refs)
    complete = false;
  if (own)
    *own = {meter.bytes - prepaid.derived_bytes,
            meter.strings - prepaid.string_bytes};
  return Object{
      {"schema", "cross-frame-opportunities/1"},
      {"detector_revision", "o04/1"},
      {"population_ref", frozen},
      {"unit_summaries", std::move(units)},
      {"complete", complete},
      {"missing_units", missing_refs ? Value() : Value(0)},
      {"missing_unit_references", I(missing_refs)},
      {"omitted_units",
       outside_refs ? Value() : Value(I(selected.size() - retained.size()))},
      {"omitted_unit_references", I(omitted_refs)},
      {"unit_admission", "stable_identity_prefix"},
      {"capacity_limited", meter.limited || outside_refs > 0},
      {"cross_source_physical_join", false},
      {"additional_queries", 0},
      {"shared_total_reserved_bytes", I(meter.bytes)},
      {"shared_total_string_reserved_bytes", I(meter.strings)}};
}

} // namespace perfsage::unit
