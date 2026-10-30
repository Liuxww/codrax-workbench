#include "unit_resource_solution.h"
#include "unit_resource_solution_support.h"
#include "unit_list_solution.h"
#include "unit_io_solution.h"
#include "unit_image_solution.h"

namespace perfsage::unit {
SolutionEvidence prepare_resource_change(const std::string& recipe,const Value& finding,I tid,const Value& context,const ControlView& c) {
    resource_solution_support::poll(c);
    if(recipe=="rv_incremental")return prepare_list_change(finding,tid,context,c);
    if(recipe=="image_target_size")return prepare_image_change(finding,tid,context,c);
    if(recipe=="io_access")return prepare_io_change(finding,tid,context,c);
    return resource_solution_support::failure("semantic_evidence_adapter_not_implemented");
}
}
