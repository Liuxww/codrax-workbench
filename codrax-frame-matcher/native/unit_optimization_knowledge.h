#pragma once
#include <cstddef>
#include <string_view>

namespace perfsage::unit::optimization {
// Offline reviewed knowledge. Does not classify roots or query Trace facts.
enum class Gate {measured_work,full_invalidation,same_queue_release,capture,forced_sync};
struct Recipe {
    const char* identity;
    const char* mechanisms; // Exact canonical IDs separated by commas.
    const char* patterns;
    const char* title;
    const char* goal;
    const char* strategy;
    const char* change_target;
    const char* before;
    const char* after;
    const char* requirement;
    const char* exclusion;
    const char* verification;
    const char* risk;
    const char* reference;
    Gate gate=Gate::measured_work;
};
struct Recipes {const Recipe* data;std::size_t size;};
Recipes reviewed_recipes() noexcept;
constexpr std::string_view knowledge_revision="optimization-knowledge/4-resource-solutions";
}
