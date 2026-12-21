#pragma once
#include <regex>
#include <optional>
#include <string>

namespace perfsage::oh_frame_events {
// Application-side ArkUI TouchType, NOT MMI PointerAction. Ownership and
// completed synchronous-call admission belong to the caller's source/threads.
enum class Touch { none, down, up, move, cancel };
inline std::optional<std::pair<double,double>> coordinates(const std::string& name) {
    static const std::regex xy(R"(\bpointX=(-?\d+(?:\.\d+)?)\s+pointY=(-?\d+(?:\.\d+)?)(?=\s|,|$))");
    std::smatch match;
    if(!std::regex_search(name,match,xy))return std::nullopt;
    return std::make_pair(std::stod(match[1]),std::stod(match[2]));
}
struct Marker {
    const char* phase="";
    const char* lifecycle_name="";
    Touch touch=Touch::none;
    std::string pointer;
};
inline Marker parse(const std::string& name) {
    Marker out;
    // Fast rejection matters on the all-function correspondence scan.
    if(name.find("JsUIAbility::")!=std::string::npos) {
        static const std::regex life(R"(^\s*(?:H:\s*)?(?:void\s+)?(?:OHOS::AbilityRuntime::)?JsUIAbility::(OnStart|OnForeground|OnBackground|OnStop)(?:\([^\r\n]*\))?\s*$)");
        std::smatch match;
        if(std::regex_match(name,match,life)) {
            const auto method=match[1].str();
            if(method=="OnStart"){out.phase="start";out.lifecycle_name="JsUIAbility::OnStart";}
            else if(method=="OnForeground"){out.phase="resume";out.lifecycle_name="JsUIAbility::OnForeground";}
            else if(method=="OnBackground"){out.phase="pause";out.lifecycle_name="JsUIAbility::OnBackground";}
            else {out.phase="stop";out.lifecycle_name="JsUIAbility::OnStop";}
        }
    } else if(name.find("DispatchTouchEvent")!=std::string::npos) {
        static const std::regex dispatch(R"(^\s*(?:H:\s*)?DispatchTouchEvent\s+)");
        static const std::regex type(R"((?:^|[\s,])type\s*(?:[=:]\s*)?([0-3])(?=$|[\s,]))");
        static const std::regex pointer(R"((?:^|[\s,])id\s*[=:]\s*([0-9]+)(?=$|[\s,]))");
        std::smatch match;
        if(std::regex_search(name,dispatch)&&std::regex_search(name,match,type)) {
            switch(match[1].str()[0]) {
                case '0':out.touch=Touch::down;break;
                case '1':out.touch=Touch::up;break;
                case '2':out.touch=Touch::move;break;
                case '3':out.touch=Touch::cancel;break;
            }
            if(std::regex_search(name,match,pointer))out.pointer=match[1].str();
        }
    }
    return out;
}
}
