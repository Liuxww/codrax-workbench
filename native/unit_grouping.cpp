#include "unit_scope_identity.h"
#include "unit_grouping.h"
#include "unit_fragments.h"
#include "unit_operations.h"
#include "unit_json.h"
#include "unit_cause_identity.h"
#include "aosp_markers.h"
#include "oh_trace_semantics.h"
#include "function_load_identity.h"
#include <regex>
#include <sstream>
#include <iomanip>
#include <string_view>

namespace perfsage::unit::grouping {
using namespace operation_analysis;
namespace {
const V& field(const V& value,const char* key) {static const V missing;const auto* p=get(value,key);return p?*p:missing;}
const A& rows(const V& value) {static const A empty;const auto* p=array(&value);return p?*p:empty;}
std::string trim(const std::string& value) {const auto a=value.find_first_not_of(" \t\r\n"),b=value.find_last_not_of(" \t\r\n");return a==std::string::npos?std::string():value.substr(a,b-a+1);}
bool model(const V& hypothesis) {return str(hypothesis,"source")=="llm"||str(hypothesis,"mechanism")=="llm_candidate";}
bool missing(const V& value) {return value.null()||(std::holds_alternative<std::string>(value.data)&&value.text().empty())||(array(&value)&&array(&value)->empty());}
double rounded(double value,int digits) {const auto scale=std::pow(10.,digits);return std::nearbyint(value*scale)/scale;}
V count_value(double value) {return std::trunc(value)==value&&value<double((std::numeric_limits<I>::max)())?V(I(value)):V(value);}
A strings(const std::set<std::string>& values) {A output;for(const auto& value:values)output.emplace_back(value);return output;}
std::string python_repr(const V& value) {
    if(value.null())return "None";
    if(const auto* flag=std::get_if<bool>(&value.data))return *flag?"True":"False";
    if(const auto* text=std::get_if<std::string>(&value.data)) {
        const char quote=text->find('\'')!=std::string::npos&&text->find('"')==std::string::npos?'"':'\'';
        std::string output(1,quote);
        for(const auto c:*text) {if(c==quote||c=='\\')output+='\\';
            if(c=='\n')output+="\\n";else if(c=='\r')output+="\\r";else if(c=='\t')output+="\\t";else output+=c;}
        return output+quote;
    }
    if(const auto* values=array(&value)) {std::string output="[";for(std::size_t i=0;i<values->size();++i){if(i)output+=", ";output+=python_repr((*values)[i]);}return output+"]";}
    if(const auto* values=object(&value)) {std::string output="{";bool first=true;for(const auto& row:*values){if(!first)output+=", ";first=false;output+=python_repr(V(row.first))+": "+python_repr(row.second);}return output+"}";}
    return value.json();
}
std::string python_str(const V& value) {return std::holds_alternative<std::string>(value.data)?value.text():python_repr(value);}
// Display aliases only: never feed these labels back into selection, signatures
// or evidence matching. Reuse the reviewed producer and object decoders.
std::string semantic_function(const std::string& raw) {
    const auto name=perfsage::hitrace_name(raw);
    OhObjectIdentity object;
    const auto object_status=decode_oh_object(raw,object);
    if(object_status==OhParseStatus::object) {
        if(name.substr(0,10)=="CreateTask")return "创建 "+object.component+" 节点"+
            (object.kind==OhObjectKind::measure?"测量任务":"布局任务");
        const char* action="";
        switch(object.kind) {
            case OhObjectKind::build:return "构建 "+object.component+" 组件";
            case OhObjectKind::recycle:action="复用构建";break;
            case OhObjectKind::update:action="状态更新";break;
            case OhObjectKind::measure:action="测量";break;
            case OhObjectKind::layout:action="布局";break;
            case OhObjectKind::render:action="渲染更新";break;
        }
        return object.component+"组件"+action;
    }
    // A merged function root keeps its own display title. Do not expose
    // reuse/parent metadata as the component when the view name is missing.
    if(object_status==OhParseStatus::invalid&&name.find("CustomNode:BuildItem")==0)
        return "构建自定义组件（名称未识别）";
    // An object-looking but malformed payload must not fall through to a
    // looser phase alias and silently lose its unverified identity.
    if(object_status==OhParseStatus::invalid)return raw;
    using P=perfsage::aosp::Phase;
    switch(perfsage::aosp::phase(raw)) {
        case P::measure:return "测量";
        case P::layout:return "布局";
        case P::draw:return "绘制";
        case P::record:return "绘制指令录制";
        case P::traversal:return "视图树遍历";
        case P::compose_recompose:return "Compose重组";
        case P::compose_animation:return "Compose动画处理";
        case P::rv_bind:return "RecyclerView列表项绑定";
        case P::rv_create:return "RecyclerView列表项创建";
        case P::inflate:return "布局膨胀";
        default:break;
    }
    using W=perfsage::aosp::Work;
    switch(perfsage::aosp::work(raw)) {
        case W::image_decode:return "图片解码";
        case W::bitmap_transfer:return "位图传输";
        case W::text_layout:return "文本排版";
        case W::rv_prefetch:return "RecyclerView列表预取";
        case W::compose_layout:return "Compose测量与布局";
        case W::context_creation:return "图形上下文创建";
        case W::input_handler:return "输入事件处理";
        default:break;
    }
    static const std::map<std::string_view,const char*> aliases{
        {"FlushDirtyNodeUpdate","UI状态更新"},{"FlushDirtyPropertyNodes","UI属性更新"},
        {"FlushLayoutTask","UI布局任务"},{"FlushRenderTask","UI渲染更新任务"},
        {"FrameNode::RenderTask","UI组件渲染更新"},
        {"FlushAnimation","UI动画处理"},{"FlushAnimationClosure","动画回调处理"},
        {"FlushTouchEvents","触摸事件处理"},{"FlushMessages","UI事务提交"},
        {"JSView: ExecuteRerender","组件重新渲染"},{"aboutToAppear","组件出现回调"},
        {"TextLayoutAlgorithm::MeasureContent","文本内容测量"},
        {"ListLayoutAlgorithm::MeasureListItem","列表项测量"},
        {"Builder:BuildLazyItem","列表项按需构建"},
        {"PageRouterManager::LoadPage","页面加载"},
        {"JsiDeclarativeEngine::LoadPageSource","页面代码加载"},
        {"MarshRSTransferData","渲染事务数据打包"},
        {"Constructing StaticLayout","文本排版"},
        {"Generating StaticLayout For DynamicLayout","动态文本排版"},
        {"RV Prefetch","RecyclerView列表预取"},{"RV Nested Prefetch","RecyclerView嵌套列表预取"},
        {"AndroidOwner:measureAndLayout","Compose测量与布局"},
        {"AndroidOwner:onMeasure","Compose测量"},{"Creating EGLContext","图形上下文创建"},
        {"ImageDecoder_nDecodeBitmap","图片解码"},{"AppImage:Updating","ART应用镜像更新"},
        {"JIT::Compiler frontend","JIT前端编译"},{"JIT::Compiler backend","JIT后端编译"},
        {"ShaderCache::load","Shader缓存读取"},{"ShaderCache::store","Shader缓存存储"}
    };
    if(const auto at=aliases.find(name);at!=aliases.end())return at->second;
    for(const auto& [key,value]:aliases)if(name.size()>key.size()&&name.substr(0,key.size())==key&&
        std::string_view(" [(").find(name[key.size()])!=std::string_view::npos)return value;
    // Et contains sender, send/handle timestamps, task/event, priority, caller.
    // Only the reviewed full record is accepted; ET-like business names stay raw.
    if(name.substr(0,3)=="Et:") {
        std::array<std::string_view,6> fields;std::size_t begin=3;
        for(std::size_t i=0;i<5;++i) {
            const auto comma=name.find(',',begin);if(comma==name.npos)return raw;
            fields[i]=name.substr(begin,comma-begin);begin=comma+1;
        }
        fields[5]=name.substr(begin);
        const auto digits=[](std::string_view s){return !s.empty()&&
            std::all_of(s.begin(),s.end(),[](char c){return c>='0'&&c<='9';});};
        if(!digits(fields[0])||!digits(fields[1])||!digits(fields[2])||
            !digits(fields[4])||fields[5].size()<2||fields[5].front()!='['||fields[5].back()!=']')return raw;
        auto title=fields[3].empty()||digits(fields[3])?std::string("事件处理"):std::string(fields[3])+"事件回调处理";
        const auto caller=fields[5];const auto open=caller.find('('),colon=caller.rfind(':');
        if(open!=caller.npos&&open>1&&colon!=caller.npos&&colon>open+1&&
            caller.size()>colon+3&&caller.substr(caller.size()-2)==")]"&&
            digits(caller.substr(colon+1,caller.size()-colon-3)))
            title+="（提交自 "+std::string(caller.substr(1,open-1))+"::"+
                std::string(caller.substr(open+1,colon-open-1))+"）";
        return title;
    }
    return raw;
}
std::string semantic_work(const V& hypothesis) {
    const auto& detail=field(hypothesis,"function_detail");
    const auto subject=str(detail,"object_work_name");
    if(!subject.empty())return subject;
    auto name=str(hypothesis,"function");if(name.empty())name=str(detail,"name");
    const auto& originals=rows(field(detail,"raw_function_names"));
    const auto count=int_at(detail,"raw_function_name_count").value_or(I(originals.size()));
    if(!originals.empty()&&count==I(originals.size())) {
        std::string common;
        for(const auto& original:originals) {
            const auto raw=original.text();if(raw.empty())return semantic_function(name);
            const auto translated=semantic_function(raw);
            if(common.empty())common=translated;
            else if(common!=translated)return semantic_function(name);
        }
        return common;
    }
    return semantic_function(name);
}
std::string label_at(const V& hypothesis,std::size_t depth,bool display=false) {
    if(depth>8)return "原因待确认";
    const auto source=str(hypothesis,"source");
    const bool semantic=display&&!model(hypothesis)&&source!="codrax"&&source!="model";
    if(display&&rows(field(hypothesis,"lock_group")).size()==2) {
        auto title=str(hypothesis,"root_cause");
        if(title.empty())title="Java Monitor锁竞争";
        double largest=-1;std::string selected;
        const auto consider=[&](const V& owner,const V& result) {
            auto thread=canonical_thread(str(owner,"thread_name"));
            if(thread.empty())thread="TID "+python_str(field(owner,"thread_id"));
            if(thread.size()<6||thread.substr(thread.size()-6)!="线程")thread+="线程";
                A verdicts{field(result,"primary_conclusion")};
                for(const auto& other:rows(field(result,"hypotheses")))verdicts.push_back(other);
                for(const auto& verdict:verdicts)if(str(verdict,"status")=="supported") {
                    const auto impact=number(&field(verdict,"impact_duration_ns"));
                    if(!impact||!std::isfinite(*impact)||*impact<0||*impact<=largest)continue;
                    auto reason=label_at(verdict,depth+1,true);if(reason=="原因待确认")continue;
                    if(reason.rfind(thread,0)!=0)reason=thread+reason;
                    largest=*impact;selected=std::move(reason);
                }
        };
        if(array(&field(hypothesis,"blocking_chain"))) {
            for(const auto& owner:rows(field(hypothesis,"blocking_chain")))
                if(str(owner,"relation")=="lock_wait_dependency")consider(owner,field(owner,"result"));
        } else for(const auto& owner:rows(field(hypothesis,"owner_analysis")))
            for(const auto& analysis:rows(field(owner,"analysis")))consider(owner,field(analysis,"deep_result"));
        return selected.empty()?title:title+"，"+selected;
    }
    const auto mechanism=str(hypothesis,"mechanism");
    if(depth>8)return "原因待确认";
    if(str(hypothesis,"source")=="codrax_agent") {
        const auto title=first_string(hypothesis,{"summary","cause","reason"});
        if(!title.empty())return title;
    }
    if(mechanism=="sleep_dependency"||mechanism=="synchronous_wait") {
        const auto& detail=field(hypothesis,"sleep_detail");auto subject=cause_identity::subject_name(detail);
        if(semantic&&str(field(detail,"blocked_subject"),"kind")!="thread")subject=semantic_function(subject);
        const auto blocker=str(detail,"blocker_thread_name");
        if(subject.empty())subject="线程";
        if(!blocker.empty()) {
            const auto& nested=field(detail,"root_cause");
            if(display) {
                const auto relation=subject+"被"+blocker+"阻塞";
                if(mechanism!="sleep_dependency"||str(nested,"status")!="supported") {
                    // A capture-integrity downgrade is not an absence of
                    // investigation. Keep its saved candidate visible without
                    // promoting the saved child verdict to a causal claim.
                    if(str(nested,"reason")=="trace_capture_integrity_incomplete") {
                        const auto reason=label_at(nested,depth+1,true);
                        if(reason!="原因待确认")return relation+"，"+reason+"（Trace完整性不足，根因待确认）";
                        return relation+"，阻塞线程根因待确认（Trace完整性不足）";
                    }
                    return relation;
                }
                const auto reason=label_at(nested,depth+1,true);
                return reason=="原因待确认"?relation:relation+"，"+reason;
            }
            const auto& observation=field(detail,"blocker_state_observation");
            const auto observed_summary=str(observation,"schema")=="native-blocker-state-observation/1"?str(observation,"summary"):std::string();
            const auto reason=mechanism=="sleep_dependency"&&str(nested,"status")=="supported"?label_at(nested,depth+1):
                observed_summary.empty()?"阻塞线程根因待确认":observed_summary;
            return subject+"被"+blocker+"阻塞，"+reason;
        }
        const auto cause=str(detail,"cause");return cause.empty()?"原因待确认":cause;
    }
    static const std::map<std::string,std::string> labels{{"cpu_supply","供给不足"},{"priority_insufficiency","优先级不足"},
        {"cpu_higher_capacity_occupied","高算力核被占用"},{"cpu_not_migrated_to_higher_capacity","未迁大核"},
        {"cpu_affinity_capacity_limit","CPU亲和性限制"},{"cpu_cluster_unresolved","核簇供给不足（原因待确认）"},
        {"active_sleep","主动休眠"},{"wakeup_unobserved","未观测到下层唤醒"},
        {"priority_inversion","优先级反转"},{"cpu_scheduling_delay","CPU调度延迟"},
        {"network_dns","DNS解析耗时"},{"network_connect","网络连接建立耗时"},{"network_tls","TLS握手耗时"},
        {"network_response_wait","网络响应等待"},{"network_transfer","网络响应接收耗时"},
        {"network_processing","网络响应处理耗时"},{"network_wait","网络等待阻塞关键路径"}};
    if(const auto found=labels.find(mechanism);found!=labels.end())return found->second;
    if(mechanism=="thread_high_load"&&(str(hypothesis,"evidence_kind")=="observed_thread_running_without_work_calls"||
            str(hypothesis,"evidence_kind")=="observed_thread_running_without_specific_cause")) {
        const auto title=str(hypothesis,"title");return title.empty()?"线程高负载":title;
    }
    if(mechanism=="unknown_cpu_execution"&&str(hypothesis,"evidence_kind")=="observed_running_with_insufficient_function_coverage")
        return "未知CPU执行耗时(函数覆盖不足)";
    if(mechanism=="function_load") {auto name=str(hypothesis,"function");if(name.empty())name=str(field(hypothesis,"function_detail"),"name");name=semantic?semantic_work(hypothesis):cause_identity::function_name(name);return (name.empty()?"线程":name)+"高负载";}
    if(mechanism=="lock_contention") {auto caller=str(field(hypothesis,"wait_detail"),"caller");return (caller.empty()?"线程":caller)+"锁竞争";}
    if(mechanism=="io_blocking") {
        const auto& detail=field(hypothesis,"io_detail");auto thread=canonical_thread(str(detail,"thread_name"));
        if(thread.empty())thread=field(detail,"thread_id").null()?"线程":"线程"+python_str(field(detail,"thread_id"));
        if(thread.rfind("线程",0)!=0&&(thread.size()<6||thread.substr(thread.size()-6)!="线程"))thread+="线程";
        return thread+"IO阻塞";
    }
    return "原因待确认";
}
std::string label(const V& hypothesis) {return label_at(hypothesis,0);}


// Display-only, linear balanced-segment scan; raw Trace names stay untouched.
std::string without_numeric_parameters(const std::string& text) {
    static const std::array<std::pair<std::string_view,std::string_view>,5> pairs{{
        {"(",")"},{"[","]"},{"{","}"},{"（","）"},{"【","】"}}};
    std::vector<std::string_view> closing;std::string output;output.reserve(text.size());
    std::size_t start=0;bool numeric=false;
    for(std::size_t i=0;i<text.size();) {
        bool opening=false;
        for(const auto& pair:pairs)if(text.compare(i,pair.first.size(),pair.first)==0) {
            if(closing.empty()){start=i;numeric=false;}
            closing.push_back(pair.second);i+=pair.first.size();opening=true;break;
        }
        if(opening)continue;
        if(!closing.empty()) {
            const auto end=closing.back();
            if(text.compare(i,end.size(),end)==0) {
                i+=end.size();closing.pop_back();
                if(closing.empty()&&!numeric)output.append(text,start,i-start);
                continue;
            }
            if(text[i]>='0'&&text[i]<='9')numeric=true;
        } else output+=text[i];
        ++i;
    }
    if(!closing.empty()&&!numeric)output.append(text,start,text.size()-start);
    return output;
}


bool display_digit(char c) {return c>='0'&&c<='9';}
bool display_word(char c) {return display_digit(c)||(c>='A'&&c<='Z')||(c>='a'&&c<='z')||c=='_';}
bool display_space(char c) {return c==' '||c=='\t'||c=='\r'||c=='\n';}
bool display_prefix(const std::string& text,std::size_t at,std::string_view value) {
    if(value.size()>text.size()-at)return false;
    for(std::size_t n=0;n<value.size();++n) {
        auto a=static_cast<unsigned char>(text[at+n]),b=static_cast<unsigned char>(value[n]);
        if(a>='A'&&a<='Z')a+=32;if(b>='A'&&b<='Z')b+=32;
        if(a!=b)return false;
    }
    return true;
}
struct DisplayNumber {std::size_t end;bool exponent=false;};
DisplayNumber display_number(const std::string& text,std::size_t start) {
    auto i=start;if(i<text.size()&&(text[i]=='+'||text[i]=='-'))++i;
    std::size_t digits=0;
    while(i<text.size()&&display_digit(text[i])){++i;++digits;}
    if(i<text.size()&&text[i]=='.') {
        ++i;while(i<text.size()&&display_digit(text[i])){++i;++digits;}
    }
    if(!digits)return {start,false};
    if(i<text.size()&&(text[i]=='e'||text[i]=='E')) {
        auto end=i+1;if(end<text.size()&&(text[end]=='+'||text[end]=='-'))++end;
        const auto first=end;while(end<text.size()&&display_digit(text[end]))++end;
        if(end>first)return {end,true};
    }
    return {i,false};
}
std::size_t display_unit_end(const std::string& text,std::size_t start) {
    static const std::array<std::string_view,29> units{{"GHz","MHz","kHz","Hz","ms","us","ns","s","%",
        "calls","call","times","time","items","item","frames","frame","毫秒","微秒","纳秒","秒","次","个","项","帧","条","组","samples","sample"}};
    auto i=start;while(i<text.size()&&display_space(text[i]))++i;
    for(const auto unit:units)if(display_prefix(text,i,unit)) {
        const auto end=i+unit.size();if(end==text.size()||!display_word(text[end]))return end;
    }
    return start;
}
std::string without_title_amounts(const std::string& text) {
    static const std::array<std::string_view,8> keys{{"timestamp","vsyncID","instanceID","nodeCount","nodeId","frameNumber","frameId","bufferSequence"}};
    std::string output;output.reserve(text.size());
    for(std::size_t i=0;i<text.size();) {
        bool parameter=false;
        if(i==0||!display_word(text[i-1]))for(const auto key:keys)if(display_prefix(text,i,key)) {
            auto value=i+key.size();while(value<text.size()&&display_space(text[value]))++value;
            if(value==text.size()||(text[value]!=':'&&text[value]!='='))continue;
            ++value;while(value<text.size()&&display_space(text[value]))++value;
            auto number=display_number(text,value);
            // Recorded node/frame IDs can be hexadecimal; only metadata keys
            // authorize consuming the hex suffix, never ordinary API names.
            if(value+2<text.size()&&text[value]=='0'&&(text[value+1]=='x'||text[value+1]=='X')) {
                auto end=value+2;
                while(end<text.size()&&(display_digit(text[end])||
                        (text[end]>='a'&&text[end]<='f')||(text[end]>='A'&&text[end]<='F')))++end;
                if(end>value+2)number={end,false};
            }
            if(number.end==value)continue;
            i=display_unit_end(text,number.end);
            while(!output.empty()&&(display_space(output.back())||output.back()==','||output.back()==';'))output.pop_back();
            auto end=i;while(end<text.size()&&display_space(text[end]))++end;
            if(end<text.size()&&(text[end]==','||text[end]==';'))i=end+1;
            parameter=true;break;
        }
        if(parameter)continue;
        if(text.compare(i,std::string_view("等").size(),"等")==0) {
            auto start=i+std::string_view("等").size();while(start<text.size()&&display_space(text[start]))++start;
            const auto number=display_number(text,start);const auto end=display_unit_end(text,number.end);
            if(number.end>start&&end>number.end){i=end;continue;}
        }
        const auto number=display_number(text,i);
        if(number.end>i) {
            const auto end=display_unit_end(text,number.end);
            if(end>number.end||number.exponent){i=end;continue;}
            output.append(text,i,number.end-i);i=number.end;continue;
        }
        output+=text[i++];
    }
    return output;
}

} // namespace

// Final user-facing titles omit numeric data. Raw names, evidence, signatures,
// counts and durations remain unchanged and available in the details.
std::string conclusion_display_text(const std::string& raw,const std::string& mechanism) {
    // Typed ArkUI display labels contain semantic digits, never marker IDs.
    if(mechanism.rfind("oh_ui_",0)==0||mechanism=="harmony_custom_build")return raw;
    if(mechanism=="function_load") {
        if(raw.rfind("构建 ",0)==0||raw.rfind("创建 ",0)==0||
           raw.rfind("组件重新渲染（",0)==0||raw.rfind("组件出现回调（",0)==0)return raw;
        for(std::string_view suffix:{"组件状态更新高负载","组件复用构建高负载","组件测量高负载",
                                     "组件布局高负载","组件渲染更新高负载"})
            if(raw.size()>=suffix.size()&&raw.compare(raw.size()-suffix.size(),suffix.size(),suffix)==0)return raw;
    }
    auto text=without_numeric_parameters(cause_identity::function_name(raw));
    text=without_title_amounts(text);
    const auto numeric_punctuation=[](unsigned char c) {
        return c=='+'||c=='-'||c=='.'||c==':'||c=='/'||c=='_'||c=='#'||
            c=='['||c==']'||c=='('||c==')'||c=='{'||c=='}';
    };
    std::string output;output.reserve(text.size());
    for(std::size_t i=0;i<text.size();) {
        const auto c=static_cast<unsigned char>(text[i]);
        if((c>='0'&&c<='9')||numeric_punctuation(c)) {
            auto end=i;bool number=false;
            while(end<text.size()) {
                const auto next=static_cast<unsigned char>(text[end]);
                if(next>='0'&&next<='9')number=true;
                else if(!numeric_punctuation(next))break;
                ++end;
            }
            if(!number)output.append(text,i,end-i);
            i=end;continue;
        }
        if(c==' '||c=='\t'||c=='\r'||c=='\n') {
            if(!output.empty()&&output.back()!=' ')output+=' ';
        } else output+=text[i];
        ++i;
    }
    const auto title=trim(output);
    return title.empty()&&!raw.empty()?"已记录活动":title;
}

namespace {
// Freeze the pre-existing adaptive group key while correcting its displayed
// name. The additional cause-category directory owns the new presentation key.
std::string frozen_feature_label(const V& hypothesis) {
    const auto mechanism=str(hypothesis,"mechanism");
    if(mechanism=="sleep_dependency") {const auto value=str(field(hypothesis,"sleep_detail"),"cause");return value.empty()?"原因待确认":value;}
    if(mechanism=="function_load") {auto value=str(hypothesis,"function");if(value.empty())value=str(field(hypothesis,"function_detail"),"name");return (value.empty()?"线程":value)+"高负载";}
    return label(hypothesis);
}
using Features=O;
Features features(const V& finding,const V& hypothesis,bool projected=false) {
    if(projected) {
        const auto& saved=field(hypothesis,"_reduction_features");
        const auto& value=object(&saved)?saved:field(finding,"_reduction_empty_features");
        const auto* fields=object(&value);
        if(!fields)throw std::logic_error("missing projected grouping features");
        return *fields;
    }
    const auto& saved=field(finding,"result");const auto& result=object(&saved)?saved:finding;
    const auto& scope=field(finding,"scope");
    const auto function=first_string(finding,{"causal_function","normalized_function","top_function"});
    const auto cause=str(hypothesis,"source")=="codrax"?first_string(hypothesis,{"cause","reason"}):std::string();
    const auto* functions=array(get(finding,"grouping_call_structure"));
    if(!functions)functions=array(get(result,"functions"));
    std::vector<const V*> ordered;
    if(functions)for(const auto& row:*functions)ordered.push_back(&row);
    std::stable_sort(ordered.begin(),ordered.end(),[](const auto* a,const auto* b){return std::make_pair(int_at(*a,"start_ns").value_or(0),int_at(*a,"end_ns").value_or(0))<std::make_pair(int_at(*b,"start_ns").value_or(0),int_at(*b,"end_ns").value_or(0));});
    A structure;for(std::size_t i=0;i<std::min<std::size_t>(4,ordered.size());++i)if(!str(*ordered[i],"name").empty())structure.emplace_back(canonical_name(str(*ordered[i],"name")));
    std::set<std::string> io_keys;
    const auto& io=field(field(result,"kernel_wait_context"),"io_requests");
    for(const auto& row:rows(io))if(!rows(field(row,"io_state_intervals")).empty()) {
        const auto& mapped=field(field(row,"conversion"),"mapped");
        const V* identity=nullptr;for(const auto* name:{"normalized_key","file_identity","path"})if(!missing(field(mapped,name))){identity=&field(mapped,name);break;}
        io_keys.insert(identity?python_str(*identity):str(row,"dev")+":"+str(row,"rwbs"));
    }
    std::string io_pattern;for(const auto& key:io_keys){if(!io_pattern.empty())io_pattern+='|';io_pattern+=key;}
    const auto& states=field(result,"states_ns");std::string dominant=str(hypothesis,"state");
    if(const auto* values=object(&states);values&&!values->empty()) {
        double maximum=-(std::numeric_limits<double>::infinity)();
        std::set<std::string> seen;
        for(const auto* name:{"running","runnable","sleep","d","io","unknown"})if(get(states,name)) {
            const auto amount=num_at(states,name).value_or(0);seen.insert(name);if(amount>maximum){maximum=amount;dominant=name;}}
        for(const auto& [name,value]:*values)if(!seen.count(name)) {const auto amount=number(&value).value_or(0);if(amount>maximum){maximum=amount;dominant=name;}}
    }
    return {{"conclusion",canonical_name(frozen_feature_label(hypothesis))},{"specialist_cause",canonical_name(cause)},
        {"normalized_top_function",canonical_name(function)},{"platform",canonical_name(first_string(scope,{"platform"}).empty()?str(finding,"platform"):str(scope,"platform"))},
        {"process_role",canonical_name(first_string(scope,{"process_role","thread_role"}))},
        {"phase",canonical_name(first_string(scope,{"phase","startup_phase"}))},{"call_structure",V(std::move(structure))},
        {"io_pattern",io_pattern},{"dominant_state",dominant}};
}
const std::array<const char*,9> priority{{"conclusion","specialist_cause","normalized_top_function","platform","process_role","phase","call_structure","io_pattern","dominant_state"}};
struct Member {const V* finding;const V* hypothesis;Features values;};
struct Cohort {std::vector<Member> members;std::vector<std::string> selected;A audit;};
struct Bucket {std::string mechanism;V signature,feature_values;std::vector<const Member*> members;};

A fold_groups(const std::vector<const V*>& findings,bool projected=false) {
    std::map<std::string,Cohort> cohorts;
    for(const auto* finding:findings)for(const auto& hypothesis:rows(field(*finding,"hypotheses")))if(!model(hypothesis)) {
        const auto mechanism=str(hypothesis,"mechanism");if(mechanism.empty())throw std::invalid_argument("grouping hypothesis is missing mechanism");
        cohorts[mechanism].members.push_back({finding,&hypothesis,features(*finding,hypothesis,projected)});
    }
    std::map<std::string,Bucket> buckets;
    for(auto& [mechanism,cohort]:cohorts) {
        const auto count=double(cohort.members.size());
        for(const auto* name:priority) {
            std::map<std::string,I> frequencies;I present=0;
            for(const auto& member:cohort.members) {const auto& value=member.values.at(name);if(!missing(value)){++present;++frequencies[value.json()];}}
            I repeated=0;for(const auto& row:frequencies)if(row.second>1)repeated+=row.second;
            const auto coverage=present/count,repeat=double(repeated)/count;
            const bool chosen=((std::string(name)=="conclusion"||std::string(name)=="specialist_cause"||std::string(name)=="normalized_top_function")&&present>0)||
                (coverage>=.5&&frequencies.size()>1);
            cohort.audit.emplace_back(O{{"feature",name},{"coverage",rounded(coverage,6)},{"cardinality",I(frequencies.size())},
                {"repeated_coverage",rounded(repeat,6)},{"score",rounded(coverage*(1+(double(frequencies.size())-1)/std::max(1.,count))+.25*repeat,6)},
                {"selected",chosen},{"normalization",std::string(name)=="call_structure"||std::string(name)=="dominant_state"?"exact":"canonical_name"}});
            if(chosen)cohort.selected.emplace_back(name);
        }
        if(cohort.selected.size()>3)cohort.selected.resize(3);
        for(const auto& member:cohort.members) {
            A signature{mechanism};O values;
            for(const auto& name:cohort.selected) {const auto value=missing(member.values.at(name))?V("__missing__"):member.values.at(name);signature.emplace_back(A{name,value});values[name]=value;}
            const V identity(signature);auto& bucket=buckets[identity.json()];bucket.mechanism=mechanism;bucket.signature=identity;bucket.feature_values=V(std::move(values));bucket.members.push_back(&member);
        }
    }
    std::vector<const Bucket*> ordered;for(const auto& row:buckets)ordered.push_back(&row.second);
    std::sort(ordered.begin(),ordered.end(),[](const auto* a,const auto* b){return a->members.size()==b->members.size()?a->signature.json()<b->signature.json():a->members.size()>b->members.size();});
    A output;
    for(const auto* bucket:ordered) {
        const auto& cohort=cohorts.at(bucket->mechanism);std::set<std::string> affected,sources,scopes,statuses,refs;
        std::map<std::string,double> metrics;
        for(const auto* member:bucket->members) {
            const auto& finding=*member->finding;const auto& hypothesis=*member->hypothesis;
            const auto id=str(finding,"observation_id");affected.insert(id);sources.insert(field(finding,"source_id").json());scopes.insert(field(finding,"scope").json());statuses.insert(str(hypothesis,"status"));
            const auto metric=str(finding,"metric_id");if(!metric.empty())metrics[metric]=num_at(finding,"count").value_or(0);
            refs.insert(stable_integer_identity("hypothesis",A{id,field(hypothesis,"mechanism"),field(hypothesis,"cause"),field(hypothesis,"function")}));
        }
        const auto status=statuses.count("supported")?"supported":statuses.count("candidate")?"candidate":"insufficient";
        const auto& first=*bucket->members.front();A selected{"mechanism"},exclusions;
        for(const auto& name:cohort.selected) {selected.emplace_back(name);if(str(bucket->feature_values,name)=="__missing__")exclusions.emplace_back(O{{"reason","missing_selected_feature"},{"feature",name}});}
        const auto& function=field(bucket->feature_values,"normalized_top_function");
        auto cause=projected?str(*first.hypothesis,"_reduction_label"):label(*first.hypothesis);
        const auto& specialist=field(bucket->feature_values,"specialist_cause");
        if(!specialist.null()&&specialist.text()!="__missing__"&&!str(*first.hypothesis,"cause").empty())cause=str(*first.hypothesis,"cause");
        double total=0;for(const auto& row:metrics)total+=row.second;
        output.emplace_back(O{{"id",stable_integer_identity("group",bucket->signature)},{"mechanism",bucket->mechanism},
            {"function",function.null()||function.text()=="__missing__"?V():function},{"cause",cause},{"status",status},
            {"evidence_statuses",strings(statuses)},{"members",strings(affected)},{"independent_observations",I(affected.size())},
            {"independent_sources",I(sources.size())},{"scope_count",I(scopes.size())},{"affected_metric_count",count_value(total)},
            {"validation_status",sources.size()>=2?"repeated":"single_source"},{"hypothesis_refs",strings(refs)},
            {"selected_features",V(std::move(selected))},{"feature_values",bucket->feature_values},{"feature_selection",V(cohort.audit)},
            {"distance_rule","exact_match_on_selected_features"},{"distance_threshold",0},{"random_seed",V()},
            {"exclusions",V(std::move(exclusions))},{"outlier",bucket->members.size()==1&&cohort.members.size()>1},
            {"revision","adaptive-deterministic-groups/5"}});
    }
    std::stable_sort(output.begin(),output.end(),[](const V& a,const V& b) {
        return std::make_tuple(-num_at(a,"affected_metric_count").value_or(0),-int_at(a,"independent_observations").value_or(0),str(a,"mechanism"),str(a,"function"))<
            std::make_tuple(-num_at(b,"affected_metric_count").value_or(0),-int_at(b,"independent_observations").value_or(0),str(b,"mechanism"),str(b,"function"));
    });return output;
}
void counterexamples(A& groups,const std::vector<const V*>& findings,bool projected=false) {
    for(auto& group:groups) {
        std::set<std::string> members,counter;
        for(const auto& member:rows(field(group,"members")))members.insert(string(&member));
        const auto& expected=field(group,"feature_values");const auto function_specific=!field(expected,"normalized_top_function").null()&&str(expected,"normalized_top_function")!="__missing__";
        for(const auto* finding:findings) {
            const auto id=str(*finding,"observation_id");
            if(str(*finding,"side")!="target"||members.count(id)||truthy(get(field(*finding,"selection"),"selected")))continue;
            const auto check=[&](const V& hypothesis) {
                const auto actual=features(*finding,hypothesis,projected);
                if(function_specific)return actual.at("normalized_top_function").json()==field(expected,"normalized_top_function").json();
                if(str(hypothesis,"mechanism")!=str(group,"mechanism"))return false;
                if(const auto* values=object(&expected))for(const auto& [name,value]:*values) {
                    if(name=="conclusion")continue;
                    const auto got=missing(actual.at(name))?V("__missing__"):actual.at(name);
                    if(got.json()!=value.json())return false;
                }
                return true;
            };
            const auto& hypotheses=rows(field(*finding,"hypotheses"));
            if(hypotheses.empty()?check(V::object()):std::any_of(hypotheses.begin(),hypotheses.end(),check))counter.insert(id);
        }
        const auto previous=str(group,"status");if(!counter.empty()&&previous=="supported") {group["pre_validation_status"]=previous;group["status"]="candidate";}
        group["validation"]=O{{"supporting_observations",I(members.size())},{"counterexample_observations",I(counter.size())},
            {"counterexample_ids",strings(counter)},{"conclusion",counter.empty()?field(group,"validation_status"):
                V(previous=="supported"?"downgraded_by_counterexamples":"candidate_with_counterexamples")}};
    }
}
}
std::string canonical_name(const std::string& value) {return normalize_anomaly_name(value);}
std::string canonical_caller(const std::string& value) {
    static const std::regex suffix(R"(\+(?:0x)?[0-9a-fA-F]+(?:/(?:0x)?[0-9a-fA-F]+)*$)");
    return std::regex_replace(trim(value),suffix,"");
}
std::string canonical_thread(const std::string& value) {
    const auto name=trim(value);
    static const std::array<std::pair<std::regex,const char*>,11> rules{{
        {std::regex(R"(^binder:[^_:\s]+_[0-9a-f]+$)",std::regex::icase),"binder"},
        {std::regex(R"(^hwbinder:[^_:\s]+_[0-9a-f]+$)",std::regex::icase),"HwBinder"},
        {std::regex(R"(^OS_IPC_\d+_\d+$)",std::regex::icase),"OS_IPC"},
        {std::regex(R"(^OS_FFRT_\d+_\d+$)",std::regex::icase),"OS_FFRT"},
        {std::regex(R"(^(CompThread|PresentFence)_\d+$)"),"$1"},{std::regex(R"(^(DDGRTask)__\d+$)"),"$1"},
        {std::regex(R"(^(dh-irq-bind|udk-irq|tppmgr-idle|keva)-\d+$)"),"$1"},
        {std::regex(R"(^(#tp-(?:default|io|scheduled|fixed))-\d+$)"),"$1"},
        {std::regex(R"(^(#pty-(?:wqp|twqp))-\d+-t$)"),"$1"},
        {std::regex(R"(^(ledThreadPool)-\d+$)"),"$1"},{std::regex(R"(^(#pool)-\d+-thread$)"),"$1"}}};
    for(const auto& rule:rules)if(std::regex_match(name,rule.first))return std::regex_replace(name,rule.first,rule.second);
    return name;
}
std::string blocker_thread(const std::string& value) {
    const auto name=trim(value);
    const auto family=canonical_thread(name);
    // DNS numbers identify the network and application. Keep the established
    // identities for Binder, FFRT, IPC and other platform-specific names.
    if(family!=name||name.rfind("Dns_",0)==0)return family;
    const auto last=name.find_last_not_of("0123456789");
    if(last==std::string::npos||last+1==name.size())return name;
    // Only the final worker ordinal is volatile, e.g. pool-1-thread-2.
    const auto end=name.find_last_not_of("-_# ",last);
    return end==std::string::npos?name:name.substr(0,end+1);
}
namespace {
V signature_at(const V& hypothesis,std::size_t depth) {
    if(depth>8)return V();
    if(model(hypothesis)||str(hypothesis,"status")!="supported")return V();
    const auto mechanism=str(hypothesis,"mechanism");
    if(str(hypothesis,"source")=="codrax_agent")return A{mechanism,
        field(hypothesis,"thread_name"),field(hypothesis,"resource_name"),
        field(hypothesis,"phase_name"),field(hypothesis,"function")};
    if(mechanism=="sleep_dependency") {const auto& detail=field(hypothesis,"sleep_detail");const auto nested=signature_at(field(detail,"root_cause"),depth+1);
        if(nested.null())return V();return A{mechanism,cause_identity::function_key(cause_identity::subject_name(detail)),blocker_thread(str(detail,"blocker_thread_name")),nested};}
    if(mechanism=="function_load") {auto name=str(hypothesis,"function");if(name.empty())name=str(field(hypothesis,"function_detail"),"name");name=cause_identity::function_key(name);return name.empty()?V():V(A{mechanism,name});}
    if(mechanism=="lock_contention") {const auto caller=canonical_caller(str(field(hypothesis,"wait_detail"),"caller"));return caller.empty()?V():V(A{mechanism,caller});}
    if(mechanism=="io_blocking") {const auto& detail=field(hypothesis,"io_detail");const auto thread=canonical_thread(str(detail,"thread_name")),file=str(detail,"file");return thread.empty()&&file.empty()?V():V(A{mechanism,thread,file});}
    return mechanism=="cpu_supply"||mechanism=="priority_insufficiency"||
        mechanism=="cpu_scheduling_delay"||mechanism=="priority_inversion"?V(A{mechanism}):V();
}
void display_at(V& cause,std::size_t depth) {
    if(depth>8||!object(&cause))return;
    auto title=label_at(cause,depth,true);const auto mechanism=cause_identity::mechanism(cause);
    if(mechanism=="harmony_dirty_layout")title="脏节点刷新后的布局高负载";
    else if(title=="原因待确认"&&!str(cause,"root_cause").empty())title=str(cause,"root_cause");
    else if(title=="原因待确认"&&(mechanism=="content_submission_observed"||
            str(cause,"source")=="window_observation"||str(cause,"source")=="window_execution")&&
            !str(cause,"summary").empty())title=str(cause,"summary");
    if(title=="原因待确认"&&str(cause,"root_cause").empty())return;
    title=conclusion_display_text(title,mechanism);
    if(!title.empty())cause["root_cause_display"]=O{{"schema","native-root-cause-display/1"},
        {"title",title},{"mechanism",mechanism},{"raw_function_name_preserved",true}};
    if(auto* detail=get(cause,"sleep_detail"))if(auto* nested=get(*detail,"root_cause"))display_at(*nested,depth+1);
}
}
V concrete_signature(const V& hypothesis) {return signature_at(hypothesis,0);}
std::string display_title(const V& hypothesis) {
    return conclusion_display_text(label_at(hypothesis,0,true),cause_identity::mechanism(hypothesis));
}
void project_cause_display(V& cause) {display_at(cause,0);}
namespace {
// Bind the *measured* calls before work facts are released. A function total
// spanning several paths cannot be assigned to any one of those paths.
const char* bind_measured_call_path(V& detail,const A& functions,const V& finding,I tid,
                                    std::map<std::pair<I,I>,const V*>& by_id) {
    const auto& refs=rows(field(detail,"source_call_refs"));
    if(refs.empty()||int_at(detail,"calls")!=I(refs.size()))return "incomplete_call_refs";
    if(by_id.empty())for(const auto& fn:functions) {
        if(const auto id=int_at(fn,"id"))by_id.emplace(std::make_pair(int_at(fn,"thread_id").value_or(-1),*id),&fn);
    }
    static const std::regex frame_marker(R"(^(Choreographer#doFrame|DrawFrames) [0-9]+$)");
    static const std::regex qualified(R"(^[a-zA-Z_$][a-zA-Z0-9_$]*(?:(?:\.|::)[a-zA-Z_$][a-zA-Z0-9_$]*)+(?:\(\))?$)");
    A path;
    for(const auto& ref:refs) {
        if(str(ref,"source_id")!=str(finding,"source_id")||int_at(ref,"thread_id")!=tid)return "call_owner_mismatch";
        auto id=int_at(ref,"source_call_id");
        auto left=int_at(ref,"start_ns"),right=int_at(ref,"end_ns");
        if(!id||!left||!right||*left>=*right)return "incomplete_call_refs";
        A chain;bool has_caller=false;
        for(std::size_t depth=0;id;++depth) {
            const auto it=by_id.find({tid,*id});
            if(it==by_id.end()||depth>=functions.size())return "incomplete_chain";
            const auto& fn=*it->second;
            const auto start=int_at(fn,"start_ns"),end=int_at(fn,"end_ns");
            if(!start||!end||*start>*left||*end<*right||!truthy(get(fn,"marker_complete"))||
               truthy(get(fn,"is_async"))||truthy(get(fn,"async_marker")))return "incomplete_chain";
            auto name=cause_identity::function_name(str(fn,"name"));
            if(name.empty())return "incomplete_chain";
            if(chain.empty()) {
                if(start!=left||end!=right||perfsage::analysis::function_load_key(str(fn,"name"))!=
                        perfsage::analysis::function_load_key(str(detail,"name")))return "call_mismatch";
            } else {
                if(std::regex_match(name,qualified))has_caller=true;
                name=std::regex_replace(name,frame_marker,"$1");
            }
            // Android resync diagnostics wrap business calls with a changing
            // frame number and delay. Verify the edge but omit that wrapper.
            if(chain.empty()||name.rfind("Choreographer#doFrame - resynced to ",0)!=0)
                chain.emplace_back(std::move(name));
            left=start;right=end;id=int_at(fn,"parent_id");
        }
        if(!has_caller)return "no_qualified_caller";
        std::reverse(chain.begin(),chain.end());
        if(path.empty())path=std::move(chain);
        else if(!std::equal(path.begin(),path.end(),chain.begin(),chain.end(),
                            [](const V& a,const V& b){return a.text()==b.text();}))return "mixed_paths";
    }
    detail["measured_call_path"]=std::move(path);
    return nullptr;
}
}
void project_conclusion_display(V& finding) {
    // The decision owns a statistical name. Reattach its saved original calls
    // before display; parsing <number> placeholders would lose ArkUI objects.
    const auto& functions=rows(field(field(finding,"native_frame_work_facts"),"functions"));
    std::map<std::pair<I,I>,const V*> by_id;
    const auto bind=[&](auto&& self,V& cause,I tid,std::size_t depth)->void {
        if(depth>8||!object(&cause))return;
        if(cause_identity::mechanism(cause)=="function_load"&&!model(cause)&&
            str(cause,"source")!="codrax"&&str(cause,"source")!="codrax_agent") {
            auto name=str(cause,"function");if(name.empty())name=str(field(cause,"function_detail"),"name");
            const auto key=perfsage::analysis::function_load_key(name);
            A names,refs;std::set<std::string> unique;I calls=0;
            for(const auto& fn:functions) {
                if(int_at(fn,"thread_id").value_or(-1)!=tid||
                    truthy(get(fn,"is_async"))||truthy(get(fn,"async_marker"))||
                    !truthy(get(fn,"marker_complete"))||
                    perfsage::analysis::function_load_key(str(fn,"name"))!=key)continue;
                if(unique.insert(str(fn,"name")).second&&names.size()<16)names.push_back(field(fn,"name"));
                ++calls;
                if(refs.size()<16)refs.emplace_back(O{{"name",field(fn,"name")},
                    {"source_id",field(finding,"source_id")},{"thread_id",field(fn,"thread_id")},
                    {"source_call_id",field(fn,"id")},{"start_ns",field(fn,"start_ns")},{"end_ns",field(fn,"end_ns")}});
            }
            if(!names.empty()) {
                if(!object(&field(cause,"function_detail")))cause["function_detail"]=O{};
                auto& detail=cause["function_detail"];
                detail["raw_function_names"]=std::move(names);
                detail["raw_function_name_count"]=I(unique.size());
                if(calls==I(refs.size())&&field(detail,"source_call_refs").null())detail["source_call_refs"]=std::move(refs);
                // Legacy decisions receive their frame-thread scope at card
                // projection. Admission belongs to frame_problem_index.
                if(depth==0&&field(detail,"measured_call_path").null()) {
                    const auto gap=calls==int_at(detail,"calls")
                        ?bind_measured_call_path(detail,functions,finding,tid,by_id):"call_count_mismatch";
                    if(gap)detail["call_path_gap"]=gap;
                }
            }
        }
        if(auto* detail=get(cause,"sleep_detail"))if(auto* child=get(*detail,"root_cause"))
            self(self,*child,int_at(*detail,"blocker_thread_id").value_or(-1),depth+1);
    };
    const auto project=[&](V& cause){bind(bind,cause,int_at(finding,"thread_id").value_or(-1),0);display_at(cause,0);};
    if(auto* primary=get(finding,"primary_conclusion"))project(*primary);
    for(const char* family:{"hypotheses","native_frame_explanations","content_submission_summaries"})
        if(auto* values=get(finding,family))if(auto* list=std::get_if<A>(&values->data))for(auto& cause:*list)project(cause);
    if(auto* local=get(finding,"frame_local_conclusion"))if(auto* cause=get(*local,"conclusion"))project(*cause);
}
V business_finding_projection(const V& finding) {
    O out;
    for(const auto* name:{"observation_id","source_id","side","metric_kind","metric_id","count",
            "start_ns","end_ns","thread_id","thread_name","scope","selection","platform",
            "analysis_depth"})
        if(const auto* value=get(finding,name))out.emplace(name,*value);
    V projected(std::move(out));
    A hypotheses;
    for(const auto& row:rows(field(finding,"hypotheses"))) {
        O small;for(const auto* name:{"mechanism","status","source","cause","function"})
            if(const auto* value=get(row,name))small.emplace(name,*value);
        small["_reduction_features"]=features(finding,row);
        small["_reduction_label"]=label(row);
        small["_reduction_signature"]=concrete_signature(row);
        hypotheses.emplace_back(std::move(small));
    }
    projected["hypotheses"]=std::move(hypotheses);
    projected["_reduction_empty_features"]=features(finding,V::object());
    return projected;
}
static void project_business_groups_impl(V& analysis,const V& config,const FindingRowReader* source) {
    const bool projected=source!=nullptr;
    const auto& findings=rows(field(analysis,"findings"));std::vector<const V*> all,selected;
    for(const auto& finding:findings) {all.push_back(&finding);if(str(finding,"side")=="target"&&truthy(get(field(finding,"selection"),"selected")))selected.push_back(&finding);}
    std::stable_sort(selected.begin(),selected.end(),[](const auto* a,const auto* b){return std::make_tuple(-num_at(*a,"count").value_or(0),-std::max<I>(0,int_at(*a,"end_ns").value_or(0)-int_at(*a,"start_ns").value_or(0)),str(*a,"observation_id"))<std::make_tuple(-num_at(*b,"count").value_or(0),-std::max<I>(0,int_at(*b,"end_ns").value_or(0)-int_at(*b,"start_ns").value_or(0)),str(*b,"observation_id"));});
    std::set<std::string> validated;
    for(const auto& hypothesis:rows(field(field(analysis,"hypothesis_validation"),"hypotheses")))if(truthy(get(hypothesis,"validation_complete"))) {
        const auto& signature=field(hypothesis,"signature");if(array(&signature))validated.insert(signature.json());
    }
    A formal_findings;I formal_count=0;
    for(const auto* finding:selected) {
        A hypotheses;
        for(const auto& hypothesis:rows(field(*finding,"hypotheses"))) {const auto signature=projected?field(hypothesis,"_reduction_signature"):concrete_signature(hypothesis);if(!signature.null()&&validated.count(signature.json()))hypotheses.push_back(hypothesis);}
        if(hypotheses.empty())continue;
        auto copy=*finding;copy["hypotheses"]=V(std::move(hypotheses));formal_findings.push_back(std::move(copy));++formal_count;
    }
    std::vector<const V*> formal;for(const auto& finding:formal_findings)formal.push_back(&finding);
    auto groups=fold_groups(selected,projected);auto formal_groups=fold_groups(formal,projected);counterexamples(groups,all,projected);
    std::set<std::string> invalidated;
    for(const auto& group:groups)if(int_at(field(group,"validation"),"counterexample_observations").value_or(0)>0)
        for(const auto& member:rows(field(group,"members")))invalidated.insert(string(&member));
    if(auto* optimizations=get(analysis,"optimizations"))if(auto* values=std::get_if<A>(&optimizations->data))for(auto& candidate:*values)
        if(invalidated.count(str(candidate,"observation_id"))) {
            candidate["recommendation_status"]="evidence_only";candidate["validation_status"]="invalidated_by_counterexample";
            candidate["invalidation_reason"]="同一特征在可比的正常目标样本中也出现，尚不能作为可执行优化结论";
        }
    // Frame measurements remain shared with the comparison and frame report.
    // The retired page dimension fold and cause directory are not constructed.
    if(!get(analysis,"native_scope_measurements"))
        if(auto* measured=get(analysis,"scope_views"))analysis["native_scope_measurements"]=std::move(*measured);
    std::get<O>(analysis.data).erase("scope_views");
    analysis["groups"]=V(std::move(groups));analysis["formal_groups"]=V(std::move(formal_groups));
    const auto budget=int_at(field(config,"budgets"),"max_group_candidates").value_or(10000);
    if(budget<1)throw std::invalid_argument("max_group_candidates must be positive");
    analysis["grouping_coverage"]=O{{"selected",I(selected.size())},{"grouped",I(selected.size())},{"deferred",0},
        {"formally_validated",formal_count},{"pending_validation",I(selected.size())-formal_count},{"batch_size_hint",budget}};
}
void project_business_groups(V& analysis,const V& config){project_business_groups_impl(analysis,config,nullptr);}
void project_business_groups_projected(V& analysis,const V& config,const FindingRowReader& source){project_business_groups_impl(analysis,config,&source);}

namespace {
// A mechanism group identifies a repeatable observation, not a common fix.
// Missing actors must not become a shared "unknown" subject.
V frame_subject(const V& cause,const std::string& kind) {
    if(kind=="function_load") {
        auto name=first_string(cause,{"function","primary_function"});
        if(name.empty())name=str(field(cause,"function_detail"),"name");
        name=cause_identity::function_name(name);
        if(!name.empty())return O{{"function",name}};
    } else if(kind=="cpu_supply"||kind=="cpu_scheduling_delay"||
              kind=="priority_insufficiency"||kind=="priority_inversion") {
        const auto role=str(cause,"thread_role");
        if(!role.empty())return O{{"thread_role",role}};
    } else if(kind=="lock_contention"||kind=="java_monitor"||kind=="art_runtime_lock"||
              kind=="android_monitor_wait"||kind=="mixed_java_locks") {
        const auto& lock=rows(field(cause,"lock_group"));
        const auto caller=canonical_caller(str(field(cause,"wait_detail"),"caller"));
        O subject;
        if(lock.size()>=2&&!lock[1].text().empty())subject["lock_group"]=field(cause,"lock_group");
        if(!caller.empty())subject["caller"]=caller;
        if(!subject.empty())return subject;
    } else if(kind=="io_blocking") {
        const auto& io=field(cause,"io_detail");
        const auto file=str(io,"file"),type=str(io,"file_identity_kind");
        if(!file.empty()&&!type.empty()&&type!="device_inode"&&type!="unavailable"&&
           !truthy(get(io,"estimated")))return O{{"file",file},{"file_identity_kind",type}};
    } else if(kind=="sleep_dependency") {
        const auto& sleep=field(cause,"sleep_detail");
        const auto blocker=blocker_thread(str(sleep,"blocker_thread_name"));
        const auto& root=field(sleep,"root_cause");
        const auto signature=concrete_signature(root);
        if(!blocker.empty()&&!signature.null()&&cause_identity::supported_root(root).root)
            return O{{"blocker",blocker},{"waiting",cause_identity::subject_name(sleep)},{"dependency",signature}};
    }
    return V();
}
}

// One request covers one operation. These are investigation leads, never root verdicts.
V investigation_candidates(const V& request,const ControlView& control) {
    struct Sample {I weight;std::string id;};
    std::map<std::string,std::vector<Sample>> buckets;
    std::map<std::string,O> decisions;
    std::map<std::string,std::set<std::string>> covered;
    std::map<std::string,std::set<std::string>> families;
    std::map<std::string,Sample> extremes;
    const auto better=[](const Sample& a,const Sample& b) {
        return a.weight>b.weight||(a.weight==b.weight&&a.id<b.id);
    };
    for(const auto& row:request.at("frames").items()) {
        check_cancelled(control);
        const auto id=row.at("id").text();
        auto& decision=decisions[id];
        decision["id"]=id;
        if(!truthy(get(row,"usable"))) {decision["reason"]="missing_capture";continue;}
        const auto& causes=rows(field(row,"causes"));
        const auto& primary=field(row,"primary");
        const bool paired=truthy(get(row,"paired"));
        const I duration=int_at(row,"duration_ns").value();
        const I delta=paired?duration-int_at(row,"baseline_duration_ns").value():0;
        const auto state=first_string(primary,{"state"});
        const auto phase=str(primary,"phase");
        const auto kind=str(primary,"kind");
        const auto status=str(row,"status");
        const std::string direction=!paired?"single":delta>0?"increase":delta<0?"decrease":"flat";
        decision["direction"]=direction;
        const auto platform=str(row,"platform");
        const auto add=[&](const std::string& family,const V& subject,I weight) {
            const auto key=family+":"+V(A{platform,field(row,"stage"),phase,direction,subject}).json();
            if(covered[id].insert(key).second) {
                buckets[key].push_back({weight,id});
                families[family].insert(key);
            }
        };
        const bool growing=paired&&int_at(primary,"delta_ns").value_or(0)>0;
        const I change=paired?std::abs(delta):duration;
        auto thread_state=state;
        if(thread_state.empty()) {
            double largest=0;
            for(const auto& metric:rows(field(row,"scheduler_states"))) {
                const auto ms=number(get(metric,"duration_ms")).value_or(0);
                if(ms>largest) {largest=ms;thread_state=str(metric,"name");}
            }
        }
        if(!paired&&!causes.empty()) {
            const auto observed=str(causes.front(),"scheduler_state");
            if(!observed.empty())thread_state=observed;
        }
        decision["state"]=thread_state;
        if(paired&&status!="explained"&&status!="no_regression"&&(delta>0||growing)) {
            add("gap",A{thread_state,kind},std::max(delta,int_at(primary,"delta_ns").value_or(0)));
        }
        if(!paired&&causes.empty()) {
            if(thread_state.empty()) {decision["reason"]="missing_capture";continue;}
            add("gap",A{thread_state,"unknown"},duration);
        }
        if(paired&&growing&&delta<=0)add("counterexample",A{thread_state,kind},int_at(primary,"delta_ns").value());
        std::set<std::string> mechanisms;
        for(const auto& cause:causes) {
            const auto name=first_string(cause,{"root_cause_id","mechanism"});
            const auto subject=frame_subject(cause,name);
            const auto& path=field(field(cause,"function_detail"),"measured_call_path");
            const auto& role=field(cause,"thread_role");
            const I impact=int_at(cause,"impact_duration_ns").value_or(0);
            const bool supported=str(cause,"status")=="supported"&&
                (!get(cause,"causal_claim")||truthy(get(cause,"causal_claim")));
            const V signature=A{name,role,subject,path};
            mechanisms.insert(signature.json());
            if(!paired&&(!supported||subject.null()||
                (name=="function_load"&&rows(path).size()<2)||
                name=="cpu_scheduling_delay"||name=="lock_contention"||name=="java_monitor"||
                name=="art_runtime_lock"||name=="io_blocking"||name=="cpu_supply")) {
                add("gap",A{signature,thread_state},impact>0?impact:duration);
            }
            add("typical",signature,paired?change:impact);
        }
        if(mechanisms.size()>1)add("mixed",A{thread_state,strings(mechanisms)},change);
        if(paired&&delta>0&&truthy(get(row,"new_jank")))add("new_jank",thread_state,change);
        if(paired&&delta!=0) {
            auto& peak=extremes[direction];
            Sample candidate{change,id};
            if(peak.id.empty()||better(candidate,peak))peak=candidate;
        }
    }
    std::map<std::string,std::set<std::string>> reasons;
    for(const auto& [direction,peak]:extremes)reasons[peak.id].insert(direction);
    // A selected diagnostic example can also cover the group's exploratory purpose.
    // Consider special events before typical samples, preserving distinct long tails.
    for(const auto* label:{"gap","counterexample","new_jank","mixed","typical"})for(const auto& key:families[label]) {
        check_cancelled(control);
        auto& items=buckets.at(key);
        std::sort(items.begin(),items.end(),better);
        const auto& peak=items.front();
        const auto& typical=items[items.size()/2];
        const std::string family=label;
        if(family=="gap") {
            reasons[peak.id].insert("gap");
            for(const auto& member:items)if(member.id!=peak.id)
                decisions[member.id]["similar_to"]=peak.id;
        } else if(family=="typical") {
            if(items.size()<2||typical.weight<=0)continue;
            const auto chosen=std::find_if(items.begin(),items.end(),[&](const auto& sample) {
                return reasons.count(sample.id)>0;
            });
            reasons[chosen==items.end()?typical.id:chosen->id].insert("typical");
            // Tukey's upper fence isolates exceptional tails without a global time cutoff.
            const I q3=items[items.size()/4].weight,q1=items[3*items.size()/4].weight;
            if(items.size()>=4&&peak.weight>q3+1.5*(q3-q1))reasons[peak.id].insert("outlier");
        } else reasons[peak.id].insert(family);
    }
    A output;
    for(auto& [id,decision]:decisions) {
        decision["reasons"]=strings(reasons[id]);
        output.emplace_back(std::move(decision));
    }
    return O{{"frames",std::move(output)}};
}

V frame_problem_index(const V& request,const ControlView& control) {
    struct Measurement {
        I running,threshold;
        bool sole_main,equivalent;
        I uncovered=0;
    };
    struct Side {
        std::set<std::string> observations,sources,executions;
        std::map<std::string,I> peaks;
        std::map<std::string,std::set<std::string>> path_gaps;
    };
    struct Bucket {
        V signature;
        Side target,baseline;
        std::map<std::string,Measurement> measurements;
        std::string representative;
        I impact=0;
    };
    std::map<std::string,Bucket> groups,issues;
    std::map<std::string,std::set<std::string>> gaps;
    std::set<std::string> seen;
    for(const auto& row:request.at("records").items()) {
        check_cancelled(control);
        const auto id=str(row,"observation_id"),source=str(row,"source_id"),side=str(row,"side");
        if(id.empty()||source.empty()||(side!="target"&&side!="baseline")||!seen.insert(id).second)
            throw std::invalid_argument("frame problem index requires unique observations with source and side");
        const auto app=str(row,"application");
        auto environment=str(row,"application_environment");
        if(environment.empty())environment=str(field(request,"environments"),source);
        if(environment=="android")environment="aosp";
        if(environment=="openharmony")environment="harmony";
        if(environment!="guest"&&environment!="harmony"&&environment!="host"&&environment!="aosp") {
            gaps["environment_unknown"].insert(id);continue;
        }
        if(app.empty()) {gaps["application_unknown"].insert(id);continue;}
        const auto vsync=int_at(row,"vsync_id");
        const auto frame=vsync&&*vsync>=0?V(A{source,environment,app,*vsync}).json():V(A{source,id}).json();
        const auto execution=str(row,"execution_id");
        bool assigned=false;
        for(const auto& cause:rows(field(row,"causes"))) {
            const auto origin=str(cause,"source");
            if(model(cause)||origin=="codrax"||origin=="codrax_agent"||origin=="model"||
               origin.find("llm")!=std::string::npos)continue;
            const auto status=str(cause,"status");
            if(status!="supported"&&!(status.empty()&&str(cause,"impact_admission")=="admitted"))continue;
            if(get(cause,"causal_claim")&&!truthy(get(cause,"causal_claim")))continue;
            const auto scope=str(cause,"root_cause_scope");
            if(scope!="frame_thread") {gaps["owner_unresolved"].insert(id);continue;}
            const auto kind=first_string(cause,{"root_cause_id","mechanism"});
            const auto subject=frame_subject(cause,kind);
            if(subject.null()) {gaps["subject_unresolved"].insert(id);continue;}
            V signature=O{{"environment",environment},{"application",app},{"mechanism",kind},
                          {"scope",scope},{"subject",subject}};
            const auto measured=int_at(cause,"impact_duration_ns");
            const auto impact=measured.value_or(0);
            const auto add=[&](Bucket& group,const V& key) {
                if(group.signature.null())group.signature=key;
                Side& part=side=="target"?group.target:group.baseline;
                part.observations.insert(id);
                part.sources.insert(source);
                part.executions.insert(execution);
                // Causes on the same logical frame can overlap. Retain one
                // peak per frame, distinguishing absent evidence from zero.
                auto& peak=part.peaks.try_emplace(frame,-1).first->second;
                if(measured&&*measured>peak)peak=*measured;
                if(kind=="function_load") {
                    const auto& detail=field(cause,"function_detail");
                    const auto equivalent=int_at(detail,"equivalent_exclusive_running_ns");
                    const auto running=equivalent.value_or(int_at(detail,"exclusive_running_ns").value_or(-1));
                    const auto threshold=int_at(cause,"impact_threshold_ns").value_or(0);
                    const auto tid=int_at(row,"thread_id").value_or(0);
                    const auto owner=int_at(cause,"root_cause_thread_id").value_or(int_at(cause,"thread_id").value_or(0));
                    const bool sole=rows(field(row,"causes")).size()==1&&str(cause,"thread_role")=="main"&&
                        tid>0&&owner==tid&&impact==running&&threshold>0&&running>=threshold;
                    auto [entry,unique]=group.measurements.emplace(id,Measurement{running,threshold,sole,equivalent.has_value(),
                        int_at(detail,"uncovered_exclusive_running_ns").value_or(0)});
                    // A single observation with two matching causes has no
                    // unique measurement. Never choose by order or add them.
                    if(!unique)entry->second=Measurement{-1,0,false,false};
                }
                if(side=="target"&&(group.representative.empty()||impact>group.impact||
                        (impact==group.impact&&id<group.representative))) {
                    group.impact=impact;group.representative=id;
                }
            };
            auto& mechanism=groups[signature.json()];
            add(mechanism,signature);
            assigned=true;
            // Only the native call-tree binder can identify a measured path.
            // Do not turn labels, activity overlap or model text into paths.
            if(kind!="function_load")continue;
            const auto& detail=field(cause,"function_detail");
            const auto& path=field(detail,"measured_call_path");
            const auto role=str(cause,"thread_role");
            if(!role.empty()&&rows(path).size()>=2) {
                signature["call_path"]=path;
                signature["thread_role"]=role;
                add(issues[signature.json()],signature);
            } else {
                auto reason=str(detail,"call_path_gap");
                if(reason.empty())reason=role.empty()?"thread_role_missing":"unavailable";
                auto& part=side=="target"?mechanism.target:mechanism.baseline;
                part.path_gaps[reason].insert(frame);
            }
        }
        if(!assigned)gaps["unassigned"].insert(id);
    }
    A representatives,checks;
    const auto statistics=[&](const Side& part) {
        std::vector<I> values;
        values.reserve(part.peaks.size());
        for(const auto& [frame,peak]:part.peaks)if(peak>=0)values.push_back(peak);
        std::sort(values.begin(),values.end());
        // Discrete percentiles select a measured value (nearest rank).
        const auto ranked=[&](std::size_t percent) {
            return values.empty()?V():V(values[(values.size()*percent-1)/100]);
        };
        O result{{"frames",I(part.peaks.size())},{"sources",I(part.sources.size())},
                 {"executions",part.executions.count("")?V():V(I(part.executions.size()))},
                 {"measured_frames",I(values.size())},{"median_impact_ns",ranked(50)},
                 {"p95_impact_ns",ranked(95)},{"peak_impact_ns",ranked(100)}};
        if(!part.path_gaps.empty()) {
            O counts;
            for(const auto& [reason,frames]:part.path_gaps)counts[reason]=I(frames.size());
            result["path_gaps"]=std::move(counts);
        }
        return result;
    };
    const auto project=[&](const auto& buckets,const std::string& family) {
        A output;
        const auto revision=family+"/1";
        for(const auto& [key,group]:buckets) {
            check_cancelled(control);
            const auto& signature=group.signature;
            const auto group_id=stable_integer_identity(family,A{revision,key});
            output.emplace_back(O{{"id",group_id},{"revision",revision},{"mechanism",field(signature,"mechanism")},
                {"signature",signature},{"status","candidate"},{"members",strings(group.target.observations)},
                {"baseline_members",strings(group.baseline.observations)},{"affected_metric_count",I(group.target.peaks.size())},
                {"baseline_frame_count",I(group.baseline.peaks.size())},
                {"statistics",O{{"target",statistics(group.target)},{"baseline",statistics(group.baseline)}}},
                {"history_identity",O{{"platform",field(signature,"environment")},{"application",field(signature,"application")},
                    {"object",key},{"rule_version",revision},{"metric_definition",O{{"id",family+"-jank"},{"revision","1"}}}}}});
            if(!group.representative.empty())representatives.emplace_back(O{{"group_id",group_id},
                {"observation_id",group.representative},{"revision",revision}});
            if(group.representative.empty()||group.measurements.size()<2)continue;
            const auto& seed=group.measurements.at(group.representative);
            const bool usable=seed.threshold>0&&seed.running>=seed.threshold;
            const bool path=family=="frame-call-path";
            A members;
            I met=0,below=0;
            for(const auto& [id,m]:group.measurements) {
                check_cancelled(control);
                const bool target=group.target.observations.count(id);
                const bool known=usable&&m.running>=0;
                const bool match=known&&m.running>=seed.threshold;
                met+=match;below+=known&&!match;
                members.emplace_back(O{{"observation_id",id},{"side",target?"target":"baseline"},
                    {"measured_ns",m.running<0?V():V(m.running)},
                    {"measurement_field",m.running<0?V():V(m.equivalent?"equivalent_exclusive_running_ns":"exclusive_running_ns")},
                    {"status",!known?"insufficient":match?"met":"below"},
                    {"eligible",target&&path&&match&&seed.sole_main&&m.sole_main&&id!=group.representative}});
                if(m.equivalent&&m.uncovered>0)members.back()["uncovered_exclusive_running_ns"]=m.uncovered;
            }
            checks.emplace_back(O{{"group_id",group_id},{"revision",revision},{"rule","function-exclusive-running/1"},
                {"seed",group.representative},{"function",field(field(signature,"subject"),"function")},
                {"threshold_ns",seed.threshold>0?V(seed.threshold):V()},
                {"status",!usable?"seed_unverified":below?"counterexample":met<I(members.size())?"partial":"all_met"},
                {"members",std::move(members)}});
        }
        return output;
    };
    auto output=project(groups,"frame-mechanism");
    auto specific=project(issues,"frame-call-path");
    O missing;
    for(const auto& [reason,ids]:gaps)missing[reason]=strings(ids);
    return O{{"schema","frame-problem-index/1"},{"level","mechanism"},{"observations",I(seen.size())},
             {"groups",std::move(output)},{"gaps",std::move(missing)},{"issues",std::move(specific)},
             {"representatives",std::move(representatives)},{"member_checks",std::move(checks)}};
}
}
