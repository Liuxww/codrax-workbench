/* Arena-only derivative: original A/B/C text/assertions retained in reference and inactive lazy-only branches below. No lazy contract is approved. */
/*
 * V02-PREP independent native test: SourceQueryGeneration staging and the
 * demand-built filemap (IO source) index.
 *
 * Product path:  tests/native_index_generation_v02_external.cpp
 * Staged copy:   outputs/external-cooperation/V02-PREP/staged/tests/
 *
 * It is compiled by tests/test_index_generation_v02_external.py from the
 * production translation units, with only native/unit_investigation.cpp replaced
 * by the staged candidate. Synthetic facts only: no real Trace, no report, no
 * default library, no service.
 *
 * Cases map to the V02-PREP acceptance items:
 *   A. construction no longer registers the filemap index, so a corrupt filemap
 *      family is not read until measured IO evidence demands it;
 *   B. the demanded index returns the same observed filemap row the projection
 *      publishes, and the generation caches exactly one build;
 *   C. scheduler staging still registers every thread (including an empty one)
 *      and the borrowed axes answer every later query with unchanged totals.
 */
#include "analysis_unit_contract.h"
#include "unit_investigation.h"

#include <array>
#include <cstdint>
#include <functional>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

using namespace perfsage;
using namespace perfsage::unit;
using I = std::int64_t;

namespace {

int checks = 0;
int failures = 0;

#define CHECK(condition) do { ++checks; if (!(condition)) { \
    std::cerr << "CHECK failed " << __FILE__ << ":" << __LINE__ << " : " #condition << std::endl; \
    ++failures; } } while (false)

const Value& field(const Value& value, const char* key) {
    static const Value missing;
    const auto* fields = std::get_if<facts::Object>(&value.data);
    if (!fields) return missing;
    const auto found = fields->find(key);
    return found == fields->end() ? missing : found->second;
}

std::size_t rows(const Value& value) {
    const auto* array = std::get_if<facts::Array>(&value.data);
    return array ? array->size() : 0;
}

Value observation(const char* id) {
    return facts::Object{{"observation_id", id}, {"id", id},
        {"trace_id", "v02-prep-trace"}, {"investigation_plan", facts::Object{}}};
}

// Minimal resolved policy accepted by the production deep-investigation path.
// Same shape the repository smoke test already uses; no new policy key is added.
Value analysis_policy() {
    return facts::Object{{"function_load_min_duration_ms", 1.0},
        {"function_load_min_running_ratio", .10}, {"mechanism_min_impact_ms", 1.0},
        {"mechanism_min_impact_ratio", .10}, {"explanation_minimum_ms", 1.0},
        {"explanation_min_duration_ms", 1.0}, {"network_min_duration_ms", 1.0},
        {"supply_threshold_ms", 1.0}, {"sleep_supply_ratio_threshold", .60},
        {"low_priority_min_duration_ms", 1.0}, {"low_priority_min_runnable_ratio", .5},
        {"_constraints", facts::Object{{"allowed_thread_ids", Value()},
            {"exclude_mechanisms", facts::Array{}}}},
        {"_query_budget", facts::Object{{"max_investigation_nodes", I(16)},
            {"max_wakeup_depth", I(4)}, {"sleep_wakeup_min_duration_us", 0.0}}},
        {"_native_execution", facts::Object{{"unit_identity", "v02-prep"},
            {"continuation", facts::Object{}}, {"continuation_request", Value()}}}};
}

// One source, one thread with Running + IO wait, one thread without IO wait.
std::shared_ptr<facts::Store> base_store(bool valid_filemap) {
    auto store = std::make_shared<facts::Store>();
    store->names[10] = "v02.main";
    store->processes[10] = 100;
    store->names[20] = "v02.worker";
    store->processes[20] = 100;
    store->states[10] = {{100, 200, 1, 1, 0, 1}, {200, 300, 3, 3, 0, 5}};
    store->states[20] = {{100, 300, 1, 1, 0, 1}};
    store->functions[10] = {
        facts::Function{100, 300, 1, 1, 10, 0, 100, -1, "doFrame", {}, false, true}};
    store->functions[20] = {
        facts::Function{100, 300, 2, 2, 20, 0, 100, -1, "WorkerWork", {}, false, true}};
    store->metadata["filemap_events"] = facts::Array{};
    if (valid_filemap) {
        store->append_event("filemap_events", facts::Object{{"timestamp_ns", I(250)},
            {"issuer_tid", I(10)}, {"source_line", I(7)}, {"dev", "8:16"}, {"ino", I(4242)},
            {"ino_text", "0x1092"}, {"page_count", I(4)},
            {"event", "mm_filemap_add_to_page_cache"}});
    } else {
        // Missing timestamp_ns: rejected by IoSourceIndex only when it is built.
        store->append_event("filemap_events", facts::Object{{"issuer_tid", I(10)},
            {"source_line", I(7)}, {"dev", "8:16"}, {"ino", I(4242)}});
    }
    return store;
}

SourceSet one_source(const std::shared_ptr<facts::Store>& store) {
    SourceSet sources;
    SourceEntry entry;
    entry.owner = store;
    entry.store = store.get();
    entry.descriptor = facts::Object{{"source_id", "v02-prep-source"},
        {"platform", "aosp"}, {"sha256", std::string(64, 'c')},
        {"trace_id", "v02-prep-trace"}, {"side", "target"}, {"status", "available"}};
    sources.entries.push_back(entry);
    return sources;
}

ScopePlan single_scope(std::size_t source_index, I tid, I start, I end, const char* purpose) {
    ScopePlan plan;
    ScopeDescriptor scope;
    scope.ordinal = 0;
    scope.source_index = source_index;
    scope.tid = tid;
    scope.start_ns = start;
    scope.end_ns = end;
    scope.purpose = purpose;
    scope.observation = observation("v02-prep-observation");
    plan.scopes.push_back(scope);
    return plan;
}

std::shared_ptr<const ScopeEvidence> measured_scope(ScopeQueryPort& query, std::size_t source_index,
        I tid, I start, I end, const char* profile) {
    ScopeRequest request;
    request.source_index = source_index;
    request.tid = tid;
    request.ranges.push_back({tid, start, end});
    request.profile = profile;
    return query.query(request);
}

bool rejects_filemap(std::string& message, const std::function<void()>& body) {
    try {
        body();
    } catch (const std::exception& error) {
        message = error.what();
        return true;
    }
    return false;
}

} // namespace

int main() {
    try {
        const Value policy = analysis_policy();
        std::uint32_t cancelled = 0;
        ControlView control{&cancelled};

#if 0 // lazy-only A, not applicable: validation timing change rejected
        // ---- A. construction must not read the filemap family --------------
        {
            auto store = base_store(false);
            auto sources = one_source(store);
            Value budget = Value::object();
            auto query = make_scope_queries(sources, Value::object(), budget, control);
            CHECK(query != nullptr);

            // A scope with no IO wait never demands the filemap index, so even a
            // corrupt family still yields a complete measured finding.
            auto plan = single_scope(0, 20, 100, 300, "jank");
            auto measured = measure_scopes(plan, *query, control);
            CHECK(measured.scopes.size() == 1 && measured.scopes[0]);
            if (measured.scopes.size() == 1 && measured.scopes[0]) {
                CHECK((measured.scopes[0]->states_ns == std::array<I, 5>{{200, 0, 0, 0, 0}}));
                CHECK(measured.scopes[0]->unknown_ns == 0);
            }
            Value investigation_budget = Value::object();
            auto investigated = investigate_scopes(sources, plan, measured, ComparisonPlan{},
                *query, policy, investigation_budget, control);
            CHECK(investigated.findings.items().size() == 1);

            // The same source demands IO evidence for the thread that waits:
            // the corrupt filemap family must surface here, not at construction.
            auto io_plan = single_scope(0, 10, 100, 300, "jank");
            auto io_measured = measure_scopes(io_plan, *query, control);
            CHECK(io_measured.scopes.size() == 1 && io_measured.scopes[0]);
            std::string message;
            Value rejected_budget = Value::object();
            const bool rejected = rejects_filemap(message, [&] {
                (void)investigate_scopes(sources, io_plan, io_measured, ComparisonPlan{},
                    *query, policy, rejected_budget, control);
            });
            CHECK(rejected);
            CHECK(message.find("filemap") != std::string::npos);
            std::cout << "case A filemap-demand error: " << message << std::endl;
        }

#else
        // Arena subset A: the old eager admission remains authoritative.
        {
            auto store = base_store(false);
            auto sources = one_source(store);
            Value budget = Value::object();
            std::string message;
            CHECK(rejects_filemap(message, [&] {
                (void)make_scope_queries(sources, Value::object(), budget, control);
            }));
            CHECK(message.find("filemap") != std::string::npos);
            std::cout << "arena A eager filemap rejection: " << message << std::endl;
        }
#endif

        // ---- B. one demanded build serves the projection and stays cached ---
        {
            auto store = base_store(true);
            auto sources = one_source(store);
            Value budget = Value::object();
            auto query = make_scope_queries(sources, Value::object(), budget, control);
            CHECK(query != nullptr);

            auto plan = single_scope(0, 10, 100, 300, "jank");
            auto measured = measure_scopes(plan, *query, control);
            CHECK(measured.scopes.size() == 1 && measured.scopes[0]);
            if (measured.scopes.size() == 1 && measured.scopes[0]) {
                CHECK((measured.scopes[0]->states_ns == std::array<I, 5>{{100, 0, 0, 0, 100}}));
                CHECK(measured.scopes[0]->unknown_ns == 0);
            }
            Value budget_one = Value::object();
            auto first = investigate_scopes(sources, plan, measured, ComparisonPlan{},
                *query, policy, budget_one, control);
            CHECK(first.findings.items().size() == 1);
            const auto& wait_context = field(first.findings.items().front(), "kernel_wait_context");
            const auto& requests = field(wait_context, "io_requests");
            CHECK(rows(requests) == 1);
            if (rows(requests) == 1) {
                CHECK(field(requests.items()[0], "dev").text() == "8:16");
            }
            CHECK(field(field(wait_context, "access_evidence"), "schema").text() ==
                "io-access-context/1");

            // A second investigation reuses the cached index. The appended row
            // is invalid, so any rebuild would throw instead of returning.
            store->append_event("filemap_events", facts::Object{{"issuer_tid", I(10)},
                {"dev", "8:16"}});
            Value budget_reuse = Value::object();
            auto reuse = investigate_scopes(sources, plan, measured, ComparisonPlan{},
                *query, policy, budget_reuse, control);
            CHECK(reuse.findings.items().size() == 1);
            const auto& reuse_requests =
                field(field(reuse.findings.items().front(), "kernel_wait_context"), "io_requests");
            CHECK(rows(reuse_requests) == 1);
            if (rows(reuse_requests) == 1) {
                CHECK(field(reuse_requests.items()[0], "dev").text() == "8:16");
            }

#if 0 // lazy-only fresh-generation B, not applicable
            // A new generation still constructs (lazy) and still measures the
            // non-IO thread, then reports the corrupt family only on IO demand.
            Value fresh_budget = Value::object();
            auto fresh = make_scope_queries(sources, Value::object(), fresh_budget, control);
            CHECK(fresh != nullptr);
            CHECK(measured_scope(*fresh, 0, 20, 100, 300, "all") != nullptr);
            std::string fresh_message;
            Value fresh_investigation_budget = Value::object();
            const bool fresh_rejected = rejects_filemap(fresh_message, [&] {
                (void)investigate_scopes(sources, plan, measured, ComparisonPlan{},
                    *fresh, policy, fresh_investigation_budget, control);
            });
            CHECK(fresh_rejected);
            CHECK(fresh_message.find("filemap") != std::string::npos);
            std::cout << "case B fresh-generation error: " << fresh_message << std::endl;
#else
            // A fresh generation must still reject the newly malformed family eagerly.
            Value fresh_budget = Value::object();
            std::string fresh_message;
            CHECK(rejects_filemap(fresh_message, [&] {
                (void)make_scope_queries(sources, Value::object(), fresh_budget, control);
            }));
            CHECK(fresh_message.find("filemap") != std::string::npos);
#endif
        }

        // ---- C. single-arena staging keeps every thread and every query -----
        {
            auto store = std::make_shared<facts::Store>();
            store->names[30] = "v02.loop";
            store->processes[30] = 300;
            constexpr int loop_rows = 2000;
            for (int i = 0; i < loop_rows; ++i) {
                const I start = 1000 + I(i) * 10;
                store->states[30].push_back({start, start + 6, 1, 1, 0, 1 + (i % 5)});
            }
            store->states[31] = {}; // registered with zero rows, not skipped
            store->states[32] = {{500, 600, 1, 1, 0, 1}};
            store->functions[30] = {facts::Function{1000, 1000 + I(loop_rows) * 10, 1, 1, 30,
                0, 300, -1, "loop", {}, false, true}};
            store->functions[32] = {facts::Function{500, 600, 2, 2, 32, 0, 300, -1, "once",
                {}, false, true}};
            auto sources = one_source(store);
            Value budget = Value::object();
            auto query = make_scope_queries(sources, Value::object(), budget, control);
            CHECK(query != nullptr);

            const I loop_end = 1000 + I(loop_rows) * 10;
            auto full = measured_scope(*query, 0, 30, 1000, loop_end, "scheduler");
            CHECK(full != nullptr);
            if (full) {
                CHECK((full->states_ns == std::array<I, 5>{{2400, 2400, 2400, 2400, 2400}}));
                CHECK(full->unknown_ns == I(loop_rows) * 10 - I(loop_rows) * 6);
            }

            auto clipped = measured_scope(*query, 0, 30, 2000, 3000, "scheduler");
            CHECK(clipped != nullptr);
            if (clipped) {
                CHECK((clipped->states_ns == std::array<I, 5>{{120, 120, 120, 120, 120}}));
                CHECK(clipped->unknown_ns == 400);
            }

            auto empty_thread = measured_scope(*query, 0, 31, 1000, 1100, "scheduler");
            CHECK(empty_thread != nullptr);
            if (empty_thread) {
                CHECK((empty_thread->states_ns == std::array<I, 5>{{0, 0, 0, 0, 0}}));
                CHECK(empty_thread->unknown_ns == 100);
            }

            auto repeat = measured_scope(*query, 0, 30, 1000, loop_end, "scheduler");
            CHECK(repeat != nullptr);
            CHECK(full && repeat && (repeat->states_ns == full->states_ns) &&
                repeat->unknown_ns == full->unknown_ns);

            // Cancellation during a later query rejects without corrupting the
            // already registered generation; retry returns the same totals.
            cancelled = 1;
            bool cancelled_rejected = false;
            try {
                (void)measured_scope(*query, 0, 30, 1000, loop_end, "scheduler");
            } catch (const std::runtime_error&) {
                cancelled_rejected = true;
            }
            CHECK(cancelled_rejected);
            cancelled = 0;
            auto recovered = measured_scope(*query, 0, 30, 1000, loop_end, "scheduler");
            CHECK(recovered != nullptr);
            CHECK(full && recovered && (recovered->states_ns == full->states_ns) &&
                recovered->unknown_ns == full->unknown_ns);
        }

        // D. Empty arena/no-thread and all-empty registered threads stay unknown.
        for (const bool with_empty_threads : {false, true}) {
            auto store = std::make_shared<facts::Store>();
            if (with_empty_threads) { store->states[41] = {}; store->states[42] = {}; }
            auto sources = one_source(store);
            Value budget = Value::object();
            auto query = make_scope_queries(sources, Value::object(), budget, control);
            CHECK(query != nullptr);
            auto measured = measured_scope(*query, 0, 41, 1000, 1100, "scheduler");
            CHECK(measured != nullptr);
            if (measured) {
                CHECK((measured->states_ns == std::array<I, 5>{{0, 0, 0, 0, 0}}));
                CHECK(measured->unknown_ns == 100);
            }
        }
        // E. Reuse the original scheduler validator; invalid rows reject, not clip.
        for (int variant = 0; variant < 4; ++variant) {
            auto store = std::make_shared<facts::Store>();
            store->states[50] = {{100, 200, 1, 1, 0, 1}};
            if (variant == 0) store->states[50][0].set_end(100);
            if (variant == 1) store->states[50][0].kind = 6;
            if (variant == 2) store->states[50].push_back({150, 250, 2, 2, 0, 1});
            if (variant == 3) store->states[50][0].set_end(I(9223372036854775807LL));
            auto sources = one_source(store);
            Value budget = Value::object();
            std::string message;
            CHECK(rejects_filemap(message, [&] {
                (void)make_scope_queries(sources, Value::object(), budget, control);
            }));
            CHECK(message == "invalid native scheduler facts for query generation");
        }
        // F. Constructor precancel/retry; no partial generation escapes.
        {
            auto store = base_store(true);
            auto sources = one_source(store);
            Value budget = Value::object();
            cancelled = 1;
            std::string message;
            CHECK(rejects_filemap(message, [&] {
                (void)make_scope_queries(sources, Value::object(), budget, control);
            }));
            cancelled = 0;
            auto query = make_scope_queries(sources, Value::object(), budget, control);
            CHECK(query != nullptr);
            CHECK(measured_scope(*query, 0, 20, 100, 300, "scheduler") != nullptr);
        }
        std::cout << "lazy-only A/fresh-generation B: not_applicable_no_contract" << std::endl;

        std::cout << "v02_index_generation checks=" << checks
                  << " failures=" << failures << std::endl;
        if (failures) return 1;
        std::cout << "v02_index_generation ok" << std::endl;
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "uncaught v02 exception: " << error.what() << std::endl;
        return 2;
    } catch (...) {
        std::cerr << "uncaught non-standard v02 exception" << std::endl;
        return 3;
    }
}
