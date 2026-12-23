#include "unit_frame_experience.h"
#include "oh_frame_events.h"
#include <algorithm>
#include <cctype>
#include <map>
#include <set>
#include <string>
#include <vector>

namespace perfsage::unit {
namespace {
using facts::Function;using facts::Object;
enum Flag:unsigned {first_draw=1,prediction=2,down=4,move=8,up=16,lifecycle=32,cancel=64};
char lower(unsigned char c){return c>='A'&&c<='Z'?char(c-'A'+'a'):char(c);}
bool word(unsigned char c){return c>=128||std::isalnum(c)||c=='_';}
bool same_at(const std::string& text,std::size_t at,const char* token) {
    for(std::size_t i=0;token[i];++i)if(at+i>=text.size()||lower(static_cast<unsigned char>(text[at+i]))!=lower(static_cast<unsigned char>(token[i])))return false;
    return true;
}
bool bounded(const std::string& text,std::size_t at,std::size_t size) {
    return (at==0||!word(static_cast<unsigned char>(text[at-1])))&&
        (at+size==text.size()||!word(static_cast<unsigned char>(text[at+size])));
}
unsigned tags(const std::string& text) {
    unsigned result=0;
    for(std::size_t at=0;at<text.size();++at) {
        if(at&&word(static_cast<unsigned char>(text[at-1])))continue;
        if(same_at(text,at,"first")) {
            auto next=at+5;
            if(next<text.size()&&(text[next]==' '||text[next]=='_'||text[next]=='-'))++next;
            if(same_at(text,next,"draw")) {
                next+=4;if(next<text.size()&&(text[next]==' '||text[next]=='_'||text[next]=='-'))++next;
                if(same_at(text,next,"frame")&&bounded(text,at,next+5-at))result|=first_draw;
            }
        }
        if(same_at(text,at,"predictionerror")&&bounded(text,at,15))result|=prediction;
        if(same_at(text,at,"action_down")&&bounded(text,at,11))result|=down;
        if(same_at(text,at,"action_move")&&bounded(text,at,11))result|=move;
        if(same_at(text,at,"action_up")&&bounded(text,at,9))result|=up;
        for(const auto* name:{"ActivityStart","ActivityResume","ActivityPause","ActivityStop"}) {
            const auto size=std::char_traits<char>::length(name);
            if(same_at(text,at,name)&&bounded(text,at,size))result|=lifecycle;
        }
    }
    const auto oh=oh_frame_events::parse(text);
    if(*oh.phase)result|=lifecycle;
    using Touch=oh_frame_events::Touch;
    if(oh.touch==Touch::down)result|=down;
    if(oh.touch==Touch::move)result|=move;
    if(oh.touch==Touch::up)result|=up;
    if(oh.touch==Touch::cancel)result|=cancel;
    return result;
}
std::string event_name(const std::string& text) {
    for(std::size_t at=0;at<text.size();++at)for(const auto* name:{"ACTION_UP","ActivityStart","ActivityResume","ActivityPause","ActivityStop"}) {
        const auto size=std::char_traits<char>::length(name);
        if(same_at(text,at,name)&&bounded(text,at,size))return text.substr(at,size);
    }
    const auto oh=oh_frame_events::parse(text);
    if(*oh.phase)return oh.lifecycle_name;
    if(oh.touch==oh_frame_events::Touch::up)return "DispatchTouchEvent UP";
    return {};
}
bool frame_start(const std::string& text) {
    std::size_t at=0;while(at<text.size()&&std::isspace(static_cast<unsigned char>(text[at])))++at;
    for(const auto* name:{"Choreographer#doFrame","Choreographer.doFrame"})if(same_at(text,at,name)) {
        at+=std::char_traits<char>::length(name);
        if(at==text.size()||!std::isspace(static_cast<unsigned char>(text[at])))return false;
        while(at<text.size()&&std::isspace(static_cast<unsigned char>(text[at])))++at;
        return at<text.size()&&text[at]>='0'&&text[at]<='9';
    }
    if(same_at(text,at,"H:"))at+=2;
    if(!same_at(text,at,"OnVsyncEvent"))return false;
    at+=12;
    return at==text.size()||std::isspace(static_cast<unsigned char>(text[at]));
}
void check(const ControlView& control){if(control.cancelled&&*control.cancelled)throw std::runtime_error("frame experience cancelled");}
const Value& field(const Value& value,const char* key) {
    static const Value missing;const auto* object=std::get_if<Object>(&value.data);
    if(!object)return missing;const auto found=object->find(key);return found==object->end()?missing:found->second;
}
Value result(const char* status,const char* code,const std::string& conclusion,const std::string& evidence) {
    return Object{{"status",status},{"code",code},{"conclusion",conclusion},{"evidence",evidence}};
}
}

std::string summary_event_kind(const std::string& name) {
    const auto flags=tags(name);
    if(flags&(down|move|up|cancel))return "touch";
    if(flags&lifecycle)return "lifecycle";
    if(flags&first_draw)return "first_draw";
    if(flags&prediction)return "prediction";
    if(frame_start(name))return "frame";
    return {};
}

struct FrameExperienceIndex::Data {
    struct Mark {const Function* call;unsigned flags;};
    struct Thread {std::vector<Mark> marks;std::vector<I> prefix_end;std::vector<const Function*> anchors;};
    const facts::Store* store=nullptr;
    std::map<I,Thread> threads;
};

FrameExperienceIndex::FrameExperienceIndex(const facts::Store& store,const ControlView& control) {
    auto data=std::make_shared<Data>();data->store=&store;
    std::size_t visited=0;
    for(const auto& thread:store.function_threads())for(const auto& call:thread.second) {
        if((visited++&1023u)==0)check(control);
        if(!call.closed||call.asynchronous||call.start()<0||call.end()<call.start())continue;
        const auto flags=tags(call.name());if(!flags)continue;
        auto& index=data->threads[thread.first];index.marks.push_back({&call,flags});
        index.prefix_end.push_back(index.prefix_end.empty()?call.end():std::max(index.prefix_end.back(),call.end()));
        if(flags&(up|lifecycle))index.anchors.push_back(&call);
    }
    for(auto& thread:data->threads)std::stable_sort(thread.second.anchors.begin(),thread.second.anchors.end(),
        [](const Function* a,const Function* b){return a->end()<b->end();});
    data_=std::move(data);
}

Value FrameExperienceIndex::classify(const Value& input,I start,I end,const ControlView& control) const {
    check(control);
    const auto* frames=std::get_if<facts::Array>(&input.data);
    if(!frames||start<0||end<=start)throw std::invalid_argument("invalid frame experience range or selected frames");
    std::set<I> tids;const Value* first=nullptr;
    for(const auto& frame:*frames) {
        const auto tid=field(frame,"thread_id").integer(-1),stamp=field(frame,"start_ns").integer(-1);
        if(tid>0)tids.insert(tid);
        if(tid>0&&stamp>=0&&(!first||stamp<field(*first,"start_ns").integer()))first=&frame;
    }
    const auto contains=[&](unsigned wanted,const std::set<I>* selected) {
        for(const auto& thread:data_->threads) {
            if(selected&&!selected->count(thread.first))continue;
            const auto& index=thread.second;
            const auto begin=std::upper_bound(index.prefix_end.begin(),index.prefix_end.end(),start);
            for(auto pos=std::size_t(begin-index.prefix_end.begin());pos<index.marks.size()&&index.marks[pos].call->start()<end;++pos) {
                if((pos&1023u)==0)check(control);
                if(index.marks[pos].call->end()>start&&(index.marks[pos].flags&wanted))return true;
            }
        }
        return false;
    };
    if(!tids.empty()&&contains(first_draw,&tids))return result("likely_low","first_window_draw",
        "窗口首绘帧延迟，通常不造成动画跳帧","候选绘帧线程明确标记 FIRST_DRAW_FRAME；不能据此排除启动响应延迟");
    if(first) {
        const I tid=field(*first,"thread_id").integer(),stamp=field(*first,"start_ns").integer();
        const auto thread=data_->threads.find(tid);
        if(thread!=data_->threads.end()) {
            const auto& anchors=thread->second.anchors;
            auto after=std::upper_bound(anchors.begin(),anchors.end(),stamp,[](I value,const Function* call){return value<call->end();});
            if(after!=anchors.begin()) {
                const auto latest=(*(after-1))->end();
                const auto chosen=std::lower_bound(anchors.begin(),after,latest,[](const Function* call,I value){return call->end()<value;});
                const auto* anchor=*chosen;
                if(latest>=0&&stamp-latest<=500000000) {
                    bool intervening=false;const auto& calls=data_->store->function_rows(tid);
                    auto cursor=std::upper_bound(calls.begin(),calls.end(),latest,[](I value,const Function& call){return value<call.start();});
                    std::size_t scanned=0;
                    for(;cursor!=calls.end()&&cursor->start()<stamp;++cursor) {
                        if((scanned++&1023u)==0)check(control);
                        if(frame_start(cursor->name())){intervening=true;break;}
                    }
                    if(!intervening) {
                        const auto name=event_name(anchor->name());
                        const bool clicked=same_at(name,0,"ACTION_UP")||name=="DispatchTouchEvent UP";
                        return result("contextual","first_frame_after_event",name+(clicked?"点击事件":"生命周期")+"后的第一帧",
                            "同一主线程在 "+anchor->name()+" 后的第一帧；不能据此排除响应延迟");
                    }
                }
            }
        }
    }
    for(const auto tid:tids) {
        const auto thread=data_->threads.find(tid);if(thread==data_->threads.end())continue;
        const auto& marks=thread->second.marks;const I lookback=std::max<I>(0,start-200000000);
        auto begin=std::lower_bound(marks.begin(),marks.end(),lookback,[](const Data::Mark& mark,I value){return mark.call->start()<value;});
        const Function* latest=nullptr;
        for(auto cursor=begin;cursor!=marks.end()&&cursor->call->start()<=start;++cursor)
            if((cursor->flags&down)&&(!latest||cursor->call->start()>latest->start()))latest=cursor->call;
        if(!latest)continue;
        const auto initial_oh=oh_frame_events::parse(latest->name());
        const bool oh_touch=initial_oh.touch==oh_frame_events::Touch::down;
        std::size_t moves=0,scanned=0;I first_move=-1;bool released=false;
        for(auto cursor=begin;cursor!=marks.end()&&cursor->call->start()<end;++cursor) {
            if((scanned++&1023u)==0)check(control);
            if(cursor->call->start()<latest->start())continue;
            const auto marker=oh_frame_events::parse(cursor->call->name());
            if(oh_touch?(marker.touch==oh_frame_events::Touch::none||marker.pointer!=initial_oh.pointer):
                         marker.touch!=oh_frame_events::Touch::none)continue;
            if(cursor->flags&(up|cancel))released=true;
            if(cursor->flags&move){++moves;if(first_move<0)first_move=cursor->call->start();}
        }
        if(moves>=1&&moves<=3&&!released&&first_move-latest->start()<=200000000)
            return result("contextual","click_first_frame","点击首帧（ACTION_DOWN 后初始滑动）",
                oh_touch?"同一应用帧线程观察到 DispatchTouchEvent DOWN 后前"+std::to_string(moves)+"次 MOVE，未见 UP 或 CANCEL；按触摸初始阶段口径归类，不代表已排除响应延迟":
                "同一应用帧线程观察到 ACTION_DOWN 后前"+std::to_string(moves)+"次 ACTION_MOVE，未见 ACTION_UP；按触摸初始阶段口径归类，不代表已排除响应延迟");
    }
    if(contains(prediction,nullptr)&&frames->size()<=1)return result("likely_low","isolated_prediction_error",
        "单次显示预测偏差通常不易察觉","Trace 明确标记 PredictionError；不代表整个区间无体验影响");
    if(contains(down|move|up,nullptr))return result("undetermined","touch_response_unverified",
        "触摸响应是否受影响待核实","触摸后的首帧不等同于窗口首绘帧，不能仅凭触摸事件判定无感");
    return result("undetermined","visibility_unverified","体验影响待核实","缺少窗口可见性、动画或实际内容更新证据");
}
}
