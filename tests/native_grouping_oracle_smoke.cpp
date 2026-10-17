#include "unit_grouping.h"
#include "unit_json.h"

#include <cassert>
#include <fstream>
#include <iostream>
#include <iterator>
#include <optional>
#include <string>

using perfsage::facts::Array;
using perfsage::facts::Object;
using perfsage::facts::Value;
namespace {
std::optional<long double> number(const Value& value) {
    if(const auto* integer=std::get_if<std::int64_t>(&value.data))return *integer;
    if(const auto* real=std::get_if<double>(&value.data))return *real;
    return std::nullopt;
}
bool equal(const Value& actual,const Value& expected) {
    if(const auto a=number(actual);a) {
        const auto b=number(expected);return b&&*a==*b;
    }
    if(const auto* a=std::get_if<Array>(&actual.data)) {
        const auto* b=std::get_if<Array>(&expected.data);
        if(!b||a->size()!=b->size())return false;
        for(std::size_t index=0;index<a->size();++index)
            if(!equal((*a)[index],(*b)[index]))return false;
        return true;
    }
    if(const auto* a=std::get_if<Object>(&actual.data)) {
        const auto* b=std::get_if<Object>(&expected.data);
        if(!b||a->size()!=b->size())return false;
        for(const auto& entry:*a) {
            const auto found=b->find(entry.first);
            if(found==b->end()||!equal(entry.second,found->second))return false;
        }
        return true;
    }
    return actual.json()==expected.json();
}
}
int main(int argc,char** argv) {
    assert(argc==2);
    std::ifstream stream(argv[1],std::ios::binary);assert(stream);
    const std::string bytes((std::istreambuf_iterator<char>(stream)),{});
    const auto fixtures=perfsage::unit::parse_json(bytes);
    assert(!fixtures.items().empty());
    for(const auto& fixture:fixtures.items()) {
        Array validated,optimizations;
        // This fixture freezes the grouping projection with an explicitly
        // supplied validated signature set. It is not an evidence-completeness
        // fixture and does not authorize the full reducer to invent checks.
        for(const auto& signature:fixture.at("signatures").items())
            validated.emplace_back(Object{{"signature",signature},{"validation_complete",true}});
        for(const auto& finding:fixture.at("findings").items())
            if(const auto* selected=std::get_if<bool>(&finding.at("selection").at("selected").data);selected&&*selected)
                optimizations.emplace_back(Object{{"observation_id",finding.at("observation_id")},
                    {"recommendation_status","executable"}});
        Value analysis=Object{{"findings",fixture.at("findings")},{"optimizations",std::move(optimizations)},
            {"hypothesis_validation",Object{{"hypotheses",std::move(validated)}}}};
        perfsage::unit::grouping::project_business_groups(analysis,Object{{"budgets",Object{{"max_group_candidates",10000}}}});
        for(const auto& expected:std::get<Object>(fixture.at("expected").data)) {
            if(!equal(analysis.at(expected.first),expected.second)) {
                std::cerr<<fixture.at("name").text()<<": "<<expected.first<<" differs\n";
                return 1;
            }
        }
        assert(equal(analysis.at("findings"),fixture.at("findings")));
        for(const auto& group:analysis.at("groups").items())
            if(group.at("validation").at("counterexample_observations").integer()>0)
                for(const auto& member:group.at("members").items())
                    for(const auto& optimization:analysis.at("optimizations").items())
                        if(optimization.at("observation_id").json()==member.json())
                            assert(optimization.at("recommendation_status").text()=="evidence_only");
    }
}
