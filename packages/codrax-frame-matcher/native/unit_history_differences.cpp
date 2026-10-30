#include "unit_optional_evidence.h"
#include "unit_history_differences.h"
#include "unit_operations.h"
#include "unit_json.h"
#include <map>

namespace perfsage::unit {
namespace {
using namespace operation_analysis;
constexpr std::size_t kPairs=32,kBytes=512*1024,kStrings=64*1024;
constexpr std::size_t kSharedBytes=8*1024*1024,kSharedStrings=256*1024;
constexpr std::size_t kPairText=12*1024;

// Bounds are prepaid before constructing result nodes/strings. Four boundary
// copies and two worst-case escaped JSON buffers use the same conservative
// convention as M03. No complete saved summary or trace is copied.
struct Quota {
    EvidenceMemoryReservation used;
    std::size_t bytes,strings;
    explicit Quota(const EvidenceMemoryReservation& prior) {
        if(prior.derived_bytes>kSharedBytes||prior.string_bytes>kSharedStrings)
            throw std::invalid_argument("invalid historical comparison reservation");
        bytes=std::min(kBytes,kSharedBytes-prior.derived_bytes);
        strings=std::min(kStrings,kSharedStrings-prior.string_bytes);
    }
    bool take(std::size_t nodes,std::size_t text) {
        const std::size_t b=4*(nodes*256+text)+12*text+512,s=4*text;
        if(b>bytes-used.derived_bytes||s>strings-used.string_bytes)return false;
        used.derived_bytes+=b;used.string_bytes+=s;return true;
    }
};
const std::string& identifier(const V& value,const char* key) {
    const auto* raw=get(value,key);const auto* text=raw?std::get_if<std::string>(&raw->data):nullptr;
    if(!text||text->empty()||text->find_first_not_of(" \t\r\n")==std::string::npos||text->size()>256)
        throw std::invalid_argument("historical comparison reference is missing or oversized");
    return *text;
}
void exact_fields(const V& value,std::initializer_list<const char*> keys) {
    const auto* fields=object(&value);
    if(!fields||fields->size()!=keys.size())throw std::invalid_argument("historical comparison reference fields are invalid");
    for(const auto* key:keys)if(!get(value,key))throw std::invalid_argument("historical comparison reference fields are invalid");
}
bool same_reference(const V& a,const V& b) {
    return identifier(a,"run_id")==identifier(b,"run_id")&&
        identifier(a,"result_revision")==identifier(b,"result_revision")&&
        identifier(a,"metric_id")==identifier(b,"metric_id");
}
bool matches(const V& row,const char* key,const std::string& expected) {
    const auto* raw=get(row,key);const auto* value=raw?std::get_if<std::string>(&raw->data):nullptr;
    return value&&*value==expected;
}
bool known_version(const V* value,std::size_t& nodes,std::size_t& bytes,std::size_t depth=0) {
    if(!value||value->null()||depth>6||++nodes>32)return false;
    if(const auto* text=std::get_if<std::string>(&value->data)) {
        bytes+=text->size();return !text->empty()&&*text!="unknown"&&bytes<=512;
    }
    if(const auto* list=array(value)) {
        if(list->empty())return false;
        for(const auto& child:*list)if(!known_version(&child,nodes,bytes,depth+1))return false;
        return true;
    }
    if(const auto* fields=object(value)) {
        if(fields->empty())return false;
        for(const auto& [key,child]:*fields) {
            bytes+=key.size();if(bytes>512||!known_version(&child,nodes,bytes,depth+1))return false;
        }
        return true;
    }
    return std::holds_alternative<I>(value->data)||std::holds_alternative<bool>(value->data);
}
const char* version_change(const V* baseline,const V* target) {
    std::size_t bn=0,bs=0,tn=0,ts=0;
    if(!known_version(baseline,bn,bs)||!known_version(target,tn,ts))return "unknown";
    // known_version bounded both serialized inputs before either allocation.
    return baseline->json()==target->json()?"unchanged":"changed";
}
struct Endpoint {const V* result=nullptr;const V* summary=nullptr;const V* metric=nullptr;
    const V* cohort=nullptr;const V* member=nullptr;};
Endpoint endpoint(const V& ref,const V& input,const V& detail,const ControlView& control) {
    exact_fields(ref,{"run_id","result_revision","metric_id"});
    const auto& run=identifier(ref,"run_id");const auto& revision=identifier(ref,"result_revision");
    const auto& metric=identifier(ref,"metric_id");
    const auto* selected=array(get(input,"selected_runs"));
    if(!selected||std::none_of(selected->begin(),selected->end(),[&](const V& v){
        const auto* text=std::get_if<std::string>(&v.data);return text&&*text==run;}))
        throw std::invalid_argument("historical comparison refers to unauthorized run");
    Endpoint out;
    if(const auto* results=array(get(input,"results")))for(const auto& result:*results) {
        check_cancelled(control);if(!matches(result,"run_id",run))continue;
        if(out.result)throw std::invalid_argument("historical comparison run is duplicated");
        out.result=&result;
    }
    if(!out.result)throw std::invalid_argument("historical comparison selected run is absent");
    if(str(*out.result,"status")!="saved")
        throw std::invalid_argument("historical comparison revision is unavailable");
    if(!matches(*out.result,"result_revision",revision))
        throw std::invalid_argument("historical comparison result revision differs from frozen selection");
    out.summary=get(*out.result,"summary");
    if(!out.summary||!object(out.summary))throw std::invalid_argument("invalid historical comparison summary");
    if(const auto* metrics=array(get(*out.summary,"metrics")))for(const auto& row:*metrics) {
        check_cancelled(control);
        const auto* raw=get(row,"metric_id");const auto* id=raw?std::get_if<std::string>(&raw->data):nullptr;
        if(!id||id->empty()){raw=get(row,"record_id");id=raw?std::get_if<std::string>(&raw->data):nullptr;}
        if(!id||*id!=metric)continue;
        if(out.metric)throw std::invalid_argument("historical comparison metric is duplicated");
        out.metric=&row;
    }
    if(!out.metric)throw std::invalid_argument("historical comparison metric is absent");
    if(const auto* cohorts=array(get(detail,"cohorts")))for(const auto& cohort:*cohorts)
        if(const auto* members=array(get(cohort,"members")))for(const auto& member:*members) {
            check_cancelled(control);
            if(!matches(member,"run_id",run)||!matches(member,"metric_id",metric))continue;
            if(out.member||!matches(member,"result_revision",revision))
                throw std::invalid_argument("historical comparison population reference is inconsistent");
            out.cohort=&cohort;out.member=&member;
        }
    return out;
}
bool equal_value(const V& a,const V& b,std::size_t depth=0) {
    if(depth>12||a.data.index()!=b.data.index())return false;
    if(a.null())return true;
    if(const auto* n=std::get_if<I>(&a.data))return *n==std::get<I>(b.data);
    if(const auto* n=std::get_if<double>(&a.data))return std::isfinite(*n)&&*n==std::get<double>(b.data);
    if(const auto* n=std::get_if<bool>(&a.data))return *n==std::get<bool>(b.data);
    if(const auto* n=std::get_if<std::string>(&a.data))return *n==std::get<std::string>(b.data);
    if(const auto* list=array(&a)) {
        const auto& other=std::get<A>(b.data);if(list->size()!=other.size())return false;
        for(std::size_t i=0;i<list->size();++i)if(!equal_value((*list)[i],other[i],depth+1))return false;
        return true;
    }
    if(const auto* fields=object(&a)) {
        const auto& other=std::get<O>(b.data);if(fields->size()!=other.size())return false;
        for(const auto& [key,value]:*fields) {
            const auto found=other.find(key);if(found==other.end()||!equal_value(value,found->second,depth+1))return false;
        }
        return true;
    }
    return false;
}
bool known_text(const V* value) {
    const auto* text=value?std::get_if<std::string>(&value->data):nullptr;
    return text&&!text->empty()&&text->find_first_not_of(" \t\r\n")!=std::string::npos&&
        *text!="unknown"&&*text!="not_recorded"&&*text!="unavailable";
}
bool complete_dimensions(const V& dimensions) {
    for(const auto* key:{"hardware","refresh_policy","sampling","coverage"})
        if(!known_text(get(dimensions,key)))return false;
    const auto* scope=get(dimensions,"scope");if(!scope||!object(scope))return false;
    for(const auto* key:{"product","platform","scenario"})if(!known_text(get(*scope,key)))return false;
    return true;
}
bool same_dimensions(const V& a,const V& b) {
    const auto* af=object(&a);const auto* bf=object(&b);if(!af||!bf||af->size()!=bf->size())return false;
    for(const auto& [key,value]:*af) {
        if(key=="side")continue; // Explicit endpoint roles carry this label.
        const auto found=bf->find(key);if(found==bf->end()||!equal_value(value,found->second))return false;
    }
    return true;
}
const V* exposure(const Endpoint& endpoint) {
    const auto* contract=get(*endpoint.summary,"comparison_contract");if(!contract)return nullptr;
    if(const auto* children=get(*contract,"by_metric_kind"))
        if(const auto* child=get(*children,str(*endpoint.metric,"metric_kind")))contract=child;
    const auto* sides=get(*contract,"exposure");return sides?get(*sides,str(*endpoint.metric,"side")):nullptr;
}
const char* comparability(const Endpoint& b,const Endpoint& t) {
    if(!b.summary||!t.summary)return "saved_result_unavailable";
    if(!b.member||!t.member||!b.cohort||!t.cohort)return "population_member_unavailable";
    if(str(*b.cohort,"status")!="comparable"||str(*t.cohort,"status")!="comparable")return "incomplete_comparison_coordinates";
    const auto* bd=get(*b.cohort,"dimensions");const auto* td=get(*t.cohort,"dimensions");
    if(!bd||!td||!complete_dimensions(*bd)||!complete_dimensions(*td))return "incomplete_comparison_coordinates";
    if(!same_dimensions(*bd,*td))return "comparison_coordinates_differ";
    const auto kind=str(*b.metric,"metric_kind");
    if(kind!=str(*t.metric,"metric_kind"))return "metric_kind_differs";
    // H01 currently defines interaction_latency with count semantics; do not
    // pretend those counts are response durations until R14 fixes the producer.
    if(kind!="jank"&&kind!="startup")return "unsupported_saved_measurement_semantics";
    const auto* definition=array(get(*bd,"metric"));
    const auto* unit=definition&&definition->size()==4?std::get_if<std::string>(&(*definition)[3].data):nullptr;
    if(!unit||!known_text(&(*definition)[3])||unit->size()>128)return "measurement_unit_unknown";
    if(!known_text(&(*definition)[1])||!known_text(&(*definition)[2]))return "metric_definition_unknown";
    if(kind=="jank") {
        const auto* be=exposure(b);const auto* te=exposure(t);
        const auto bn=be?number(get(*be,"execution_count")):std::nullopt;
        const auto tn=te?number(get(*te,"execution_count")):std::nullopt;
        if(!bn||!tn||*bn<=0||*tn<=0)return "execution_denominator_unknown";
        if(*bn!=*tn)return "execution_denominator_differs";
        const auto* bc=get(*be,"capture_seconds");const auto* tc=get(*te,"capture_seconds");
        if((bc&&!tc)||(!bc&&tc))return "capture_exposure_unknown";
        if(bc&&tc) {
            const auto bv=number(bc),tv=number(tc);
            if(!bv||!tv||*bv<=0||*tv<=0)return "capture_exposure_unknown";
            if(*bv!=*tv)return "capture_exposure_differs";
        }
    }
    return "comparable";
}
// H01 member.value is a binary64 display projection, including for int64
// counts. Borrow the authoritative frozen metric scalar instead; H01 still
// owns population membership and all comparison-coordinate decisions above.
const V* saved_measurement(const Endpoint& endpoint) {
    if(str(*endpoint.metric,"metric_kind")=="jank")return get(*endpoint.metric,"count");
    const auto* measurement=get(*endpoint.metric,"measurement");
    return measurement?get(*measurement,"value"):nullptr;
}
bool checked_difference(I target,I baseline,I& result) {
    if((baseline>0&&target<(std::numeric_limits<I>::min)()+baseline)||
       (baseline<0&&target>(std::numeric_limits<I>::max)()+baseline))return false;
    result=target-baseline;return true;
}
struct NumericDifference {
    V baseline,target,absolute,relative;
    const char* status="measurement_unavailable";
    const char* change="unknown";
    const char* basis="unavailable";
};
NumericDifference compare_saved_measurements(const V* baseline,const V* target) {
    NumericDifference out;
    if(!baseline||!target)return out;
    const auto* bi=std::get_if<I>(&baseline->data);const auto* ti=std::get_if<I>(&target->data);
    const auto* bf=std::get_if<double>(&baseline->data);const auto* tf=std::get_if<double>(&target->data);
    if((!bi&&!bf)||(!ti&&!tf)||(bi&&*bi<0)||(ti&&*ti<0)||
       (bf&&(!std::isfinite(*bf)||*bf<0))||(tf&&(!std::isfinite(*tf)||*tf<0)))return out;
    out.baseline=*baseline;out.target=*target;
    constexpr I exact_binary64_integer=I{1}<<53;
    double baseline_value=0,delta_value=0;
    bool zero_baseline=false;
    if(bi&&ti) {
        out.basis="int64_delta_exact_relative_binary64";
        I delta=0;
        if(!checked_difference(*ti,*bi,delta)){out.status="numeric_overflow";return out;}
        // Small differences remain the existing JSON floating representation,
        // where conversion is exact. Wider differences keep int64 spelling.
        out.absolute=delta>=-exact_binary64_integer&&delta<=exact_binary64_integer?
            V(static_cast<double>(delta)):V(delta);
        out.change=delta==0?"unchanged":delta>0?"increased":"decreased";
        baseline_value=static_cast<double>(*bi);delta_value=static_cast<double>(delta);
        zero_baseline=*bi==0;
    } else {
        // A saved float has binary64 semantics. Mixed pairs only admit an
        // integer whose conversion is exact; unsafe integers are never rounded
        // into measured equality with the float side.
        if((bi&&*bi>exact_binary64_integer)||(ti&&*ti>exact_binary64_integer)) {
            out.status="numeric_precision_unavailable";
            out.basis="unsafe_integer_float_precision";return out;
        }
        out.basis=bi||ti?"mixed_exact_integer_saved_binary64":"saved_binary64";
        baseline_value=bi?static_cast<double>(*bi):*bf;
        const double target_value=ti?static_cast<double>(*ti):*tf;
        delta_value=target_value-baseline_value;
        if(!std::isfinite(delta_value)){out.status="numeric_overflow";return out;}
        if(delta_value==0&&target_value!=baseline_value) {
            out.status="numeric_precision_unavailable";return out;
        }
        out.absolute=delta_value;
        out.change=target_value==baseline_value?"unchanged":target_value>baseline_value?"increased":"decreased";
        zero_baseline=baseline_value==0;
    }
    if(zero_baseline){out.status="zero_baseline";return out;}
    const double ratio=delta_value/baseline_value;
    if(!std::isfinite(ratio)){out.status="relative_overflow";return out;}
    if(ratio==0&&delta_value!=0){out.status="relative_precision_unavailable";return out;}
    out.relative=ratio;out.status="measured";return out;
}
}

EvidenceMemoryReservation history_difference_header_reservation(const Value& input) {
    const auto* raw=get(input,"comparison_pairs");if(!raw)return {};
    const auto* pairs=array(raw);
    if(!pairs||pairs->size()>kPairs)throw std::invalid_argument("historical comparison pairs exceed contract");
    std::size_t text=0;
    for(const auto& pair:*pairs) {
        exact_fields(pair,{"comparison_id","baseline","target"});
        text+=identifier(pair,"comparison_id").size()+31;
        for(const auto* side:{"baseline","target"}) {
            const auto* ref=get(pair,side);exact_fields(*ref,{"run_id","result_revision","metric_id"});
            text+=identifier(*ref,"run_id").size()+identifier(*ref,"result_revision").size()+
                identifier(*ref,"metric_id").size()+32;
        }
        if(text>kPairText)throw std::invalid_argument("historical comparison pair text capacity exceeded");
    }
    // Two-times canonical string capacity, worst six escaped bytes per byte;
    // 8KiB covers container punctuation/pointer scratch. The 64KiB/8KiB base
    // holds the fixed status document and its four output boundary copies.
    const auto identity_scratch=12*text+8192;
    return {64*1024+identity_scratch,8*1024+identity_scratch};
}

Value frozen_history_differences(const Value& input,const Value& detail,
        const EvidenceMemoryReservation& prior,EvidenceMemoryReservation& reservation,
        const ControlView& control) {
    check_cancelled(control);
    const auto* pair_value=get(input,"comparison_pairs");if(!pair_value)return V();
    const auto* pairs=array(pair_value);
    if(!pairs||pairs->size()>kPairs)throw std::invalid_argument("historical comparison pairs exceed contract");
    if(str(input,"schema")!="history-summary-input/1"||str(detail,"schema")!="history-comparison-detail/1"||
       str(input,"snapshot_identity").empty()||str(input,"snapshot_identity")!=str(detail,"snapshot_identity")||
       str(input,"comparison_pairs_identity").empty())
        throw std::invalid_argument("historical comparison frozen identity is incomplete");
    (void)identifier(input,"snapshot_identity");(void)identifier(input,"comparison_pairs_identity");
    const auto header=history_difference_header_reservation(input);
    if(prior.derived_bytes<header.derived_bytes||prior.string_bytes<header.string_bytes)
        throw std::invalid_argument("historical comparison status header was not prepaid");
    // Validate every endpoint before emitting any output; resource truncation
    // never conceals an unauthorized, duplicated or stale reference.
    for(std::size_t i=0;i<pairs->size();++i) {
        const auto& pair=(*pairs)[i];
        check_cancelled(control);exact_fields(pair,{"comparison_id","baseline","target"});
        const auto& id=identifier(pair,"comparison_id");
        for(std::size_t j=0;j<i;++j)if(identifier((*pairs)[j],"comparison_id")==id)
            throw std::invalid_argument("historical comparison id is duplicated");
        const auto* b=get(pair,"baseline");const auto* t=get(pair,"target");
        if(!b||!t||!object(b)||!object(t))throw std::invalid_argument("historical comparison endpoints are invalid");
        (void)endpoint(*b,input,detail,control);(void)endpoint(*t,input,detail,control);
        if(same_reference(*b,*t))
            throw std::invalid_argument("historical comparison endpoints are identical");
        for(std::size_t j=0;j<i;++j)
            if(same_reference(*b,*get((*pairs)[j],"baseline"))&&same_reference(*t,*get((*pairs)[j],"target")))
                throw std::invalid_argument("historical comparison endpoints are duplicated");
    }
    // Pair payloads contain only bounded strings and containers, so the
    // integer/string canonical identity is exactly Python stable_id compatible.
    if(stable_integer_identity("history-comparison-pairs",*pair_value)!=str(input,"comparison_pairs_identity"))
        throw std::invalid_argument("historical comparison pairs integrity differs");
    Quota quota(combine_evidence_reservations(prior,reservation));
    A rows;std::size_t omitted=0;
    for(const auto& pair:*pairs) {
        check_cancelled(control);
        // Includes bounded endpoint IDs, fixed reason labels, metadata-version
        // comparison scratch (two <=512-byte version trees), and node overhead.
        if(!quota.take(64,4096)){++omitted;continue;}
        const auto b=endpoint(*get(pair,"baseline"),input,detail,control);
        const auto t=endpoint(*get(pair,"target"),input,detail,control);
        const auto* reason=comparability(b,t);NumericDifference numeric;
        std::string status=reason;
        if(status=="comparable") {
            numeric=compare_saved_measurements(saved_measurement(b),saved_measurement(t));
            status=numeric.status;
        }
        const auto* bi=b.summary?get(*b.summary,"implementation"):nullptr;
        const auto* ti=t.summary?get(*t.summary,"implementation"):nullptr;
        const auto* bversions=b.summary?get(*b.summary,"versions"):nullptr;
        const auto* tversions=t.summary?get(*t.summary,"versions"):nullptr;
        const auto* br=b.metric?get(*b.metric,"rule_version"):nullptr;
        const auto* tr=t.metric?get(*t.metric,"rule_version"):nullptr;
        V unit;
        if(b.cohort)if(const auto* dims=get(*b.cohort,"dimensions"))
            if(const auto* definition=array(get(*dims,"metric"));definition&&definition->size()==4)
                if(const auto* name=std::get_if<std::string>(&(*definition)[3].data);name&&name->size()<=128)unit=*name;
        rows.emplace_back(O{{"comparison_id",copy(get(pair,"comparison_id"))},
            {"baseline",copy(get(pair,"baseline"))},{"target",copy(get(pair,"target"))},
            {"statistic","exact_saved_metric_observation"},{"status",status},{"unit",std::move(unit)},
            {"baseline_value",std::move(numeric.baseline)},{"target_value",std::move(numeric.target)},
            {"absolute_difference",std::move(numeric.absolute)},{"relative_difference",std::move(numeric.relative)},
            {"relative_basis","(target-baseline)/baseline"},{"measurement_change",numeric.change},
            {"numeric_basis",numeric.basis},
            {"performance_cause","not_established"},{"causal_claim",false},
            {"explanation_change",O{{"implementation",version_change(bi,ti)},
                {"versions",version_change(bversions,tversions)},
                {"rule_version",version_change(br,tr)},
                {"performance_evidence",false}}}});
    }
    reservation=combine_evidence_reservations(reservation,quota.used);
    return O{{"schema","history-comparison-differences/1"},
        {"snapshot_identity",copy(get(input,"snapshot_identity"))},
        {"comparison_pairs_identity",copy(get(input,"comparison_pairs_identity"))},
        {"status",omitted?(rows.empty()?"capacity_limited":"partial"):"observed"},
        {"reason",omitted?V("shared_optional_evidence_capacity"):V()},
        {"requested_comparisons",I(pairs->size())},{"measurements",std::move(rows)},
        {"omitted_comparisons",I(omitted)},{"causal_claim",false},
        {"reservation",O{{"header_derived_bytes",I(header.derived_bytes)},
            {"header_string_bytes",I(header.string_bytes)},
            {"additional_derived_bytes",I(quota.used.derived_bytes)},
            {"additional_string_bytes",I(quota.used.string_bytes)},
            {"shared_total_derived_bytes",I(prior.derived_bytes+reservation.derived_bytes)},
            {"shared_total_string_bytes",I(prior.string_bytes+reservation.string_bytes)}}},
        {"limitations",A{V("saved_summaries_only_no_new_causal_evidence"),V("explanation_version_change_is_not_performance_degradation"),
            V("missing_or_oversized_version_metadata_is_unknown")}}};
}
}
