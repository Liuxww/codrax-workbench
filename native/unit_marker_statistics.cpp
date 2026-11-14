#include "unit_supplementary_explanations.h"
#include "unit_json.h"
#include "native_result_transport.h"
#include <algorithm>
#include <map>
#include <tuple>
#include <set>
#include <cmath>
#include <limits>

namespace perfsage::unit {
namespace {
using V=facts::Value;using A=facts::Array;using O=facts::Object;
// Persisted batch identity uses Python's original default JSON separators and
// ensure_ascii=False, including its short control-character escapes.
std::string quote(const std::string& value) {
    static constexpr char hex[]="0123456789abcdef";
    std::string out="\"";
    for(unsigned char c:value) switch(c) {
        case '"':out+="\\\"";break;case '\\':out+="\\\\";break;
        case '\b':out+="\\b";break;case '\f':out+="\\f";break;
        case '\n':out+="\\n";break;case '\r':out+="\\r";break;case '\t':out+="\\t";break;
        default:if(c<32){out+="\\u00";out+=hex[c>>4];out+=hex[c&15];}else out+=char(c);
    }
    return out+'"';
}
std::string scalar_key(const V& value) {
    if(const auto* n=std::get_if<I>(&value.data))return "n"+std::to_string(*n);
    if(const auto* b=std::get_if<bool>(&value.data))return *b?"n1":"n0";
    if(const auto* n=std::get_if<double>(&value.data))
        if(std::isfinite(*n)&&*n>=double(std::numeric_limits<I>::min())&&
           *n<double(std::numeric_limits<I>::max())&&std::trunc(*n)==*n)return "n"+std::to_string(I(*n));
    return value.json();
}

struct LearningBatches {
    struct Group {std::string app,role;std::map<std::array<std::string,3>,std::vector<std::string>> frames;};
    std::vector<Group> groups_;
    std::map<std::tuple<I,std::string,std::string>,std::size_t> positions_;
    const ControlView& control;std::size_t visited=0;
    explicit LearningBatches(const ControlView& value):control(value){}
    void check()const {if(control.cancelled&&*control.cancelled)throw facts::ResultEncodingCancelled();}
    void add(I batch,const std::string& app,const std::string& role,
             const V& source,const V& tid,const V& stamp,const V& names) {
        if((visited++&1023)==0)check();
        if(role!="main"&&role!="render")throw std::invalid_argument("invalid native marker profile role");
        const auto inserted=positions_.emplace(std::make_tuple(batch,app,role),groups_.size());
        if(inserted.second)groups_.push_back({app,role,{}});
        std::set<std::string> unique;
        for(const auto& name:names.items()) {
            if(!std::holds_alternative<std::string>(name.data))throw std::invalid_argument("marker name must be text");
            unique.insert(name.text());
        }
        groups_[inserted.first->second].frames[{scalar_key(source),scalar_key(tid),scalar_key(stamp)}]={unique.begin(),unique.end()};
    }
    Value finish() {
    A output;
    for(const auto& group:groups_) {
        check();
        std::vector<std::vector<std::string>> values;
        for(const auto& frame:group.frames)values.push_back(frame.second);
        std::sort(values.begin(),values.end());
        std::string document="["+quote(group.app)+", "+quote(group.role)+", [";
        O counts;bool first_frame=true;
        for(const auto& names:values) {
            if(!first_frame)document+=", ";first_frame=false;document+='[';bool first_name=true;
            for(const auto& name:names) {
                if(!first_name)document+=", ";first_name=false;document+=quote(name);
                counts[name]=counts[name].integer()+1;
            }
            document+=']';
        }
        document+="]]";counts[""]=I(values.size());
        output.emplace_back(O{{"digest",sha256_bytes(document)},{"app",group.app},
                              {"role",group.role},{"counts",std::move(counts)}});
    }
    return output;
}
};
}
Value prepare_frame_marker_statistics(const Value& request,const ControlView& control) {
    LearningBatches learning(control);
    for(const auto& batch:request.at("batches").items()) {
        learning.check();const auto& fields=batch.items();
        if(fields.size()!=4||!std::holds_alternative<I>(fields[0].data)||
           !std::holds_alternative<std::string>(fields[1].data))throw std::invalid_argument("invalid marker batch");
        const auto app=fields[1].text(),role=fields[2].text();
        if(role!="main"&&role!="render")throw std::invalid_argument("invalid native marker profile role");
        for(const auto& frame:fields[3].items()) {
            const auto& packed=frame.items();if(packed.size()!=4)throw std::invalid_argument("invalid compact marker frame");
            learning.add(fields[0].integer(),app,role,packed[0],packed[1],packed[2],packed[3]);
        }
    }
    return learning.finish();
}
Value prepare_frame_marker_profiles(const Value& profiles,const ControlView& control) {
    LearningBatches learning(control);if(profiles.null())return learning.finish();I batch=0;
    for(const auto& profile:profiles.items()) {
        learning.check();const auto role=profile.at("role").text(),app=profile.at("app").text();
        if(role!="main"&&role!="render")throw std::invalid_argument("invalid native marker profile role");
        for(const auto& frame:profile.at("frames").items()) {
            const auto& fields=std::get<O>(frame.data);
            if(!fields.count("kernel_time"))throw std::invalid_argument("marker frame kernel_time missing");
            const auto& stamp=fields.count("_vnext_start_ns")?frame.at("_vnext_start_ns"):frame.at("kernel_time");
            learning.add(batch,app.empty()?frame.at("process_name").text():app,role,
                         frame.at("trace_path_id"),frame.at("thread_id"),stamp,frame.at("names"));
        }
        ++batch;
    }
    return learning.finish();
}
}
