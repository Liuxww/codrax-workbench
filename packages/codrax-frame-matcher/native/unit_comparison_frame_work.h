#pragma once
#include "unit_investigation.h"
#include "analysis_dependencies.h"
#include <stdexcept>
#include <functional>
namespace perfsage::unit {
bool comparison_frame_work_index_bound(const ComparisonFrameWorkIndex&,const facts::Store*);
bool comparison_frame_work_index_available(const ComparisonFrameWorkIndex&);
perfsage::analysis::RenderThreadAssociation indexed_comparison_render_frame(
    const ComparisonFrameWorkIndex&,I main_tid,I identity,I start,I end,const ControlView&);
perfsage::analysis::FrameResponsibilityPlan indexed_comparison_post_and_wait(
    const ComparisonFrameWorkIndex&,const ScopeEvidence&,I main_tid,I render_tid,
    I start,I end,I identity,const ControlView&);
// Visitor borrows exact legacy overlap candidates only during this call.
void visit_comparison_frame_main_functions(const ComparisonFrameWorkIndex&,const ScopeEvidence&,I,
    const ControlView&,const std::function<void(const std::vector<const facts::Function*>&)>&);
bool indexed_comparison_post_wait_seen(const ComparisonFrameWorkIndex&,
    const ScopeEvidence&,I main_tid,I start,I end,const ControlView&);
class ComparisonIndexCapacityExceeded final:public std::runtime_error {
public:ComparisonIndexCapacityExceeded():std::runtime_error("comparison index capacity unavailable"){}
};
}
