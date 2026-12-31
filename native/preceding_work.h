#pragma once
#include "unit_frame_matching.h"
#include <map>

namespace perfsage::unit::timeline {
// Keep structured marker identities only. Never copy generic trace payloads,
// file names, URLs, owner IDs or method arguments into the report.
inline std::pair<std::string,std::string> work_identity(std::string_view s,bool harmony) {
    constexpr std::string_view symbols="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.$";
    if(harmony&&s.substr(0,2)=="H:")s.remove_prefix(2);
    if(!harmony&&s.size()>2&&s.front()=='L'&&s.back()==';'&&s.find('/')!=s.npos) {
        s.remove_prefix(1);s.remove_suffix(1);
        if(s.find_first_not_of(std::string(symbols)+"/")==s.npos)return {"class",std::string(s)};
    }
    constexpr std::string_view lock="Lock contention on ";
    if(s.substr(0,lock.size())==lock){
        s.remove_prefix(lock.size());
        auto end=s.find(" (owner tid:");
        if(end!=s.npos&&end&&s.substr(0,end).find_first_not_of(std::string(symbols)+" ")==s.npos)
            return {"lock",std::string(s.substr(0,end))};
    }
    constexpr std::string_view monitor="monitor contention with owner ";
    if(s.substr(0,monitor.size())==monitor){
        auto at=s.find(") at ");
        if(at==s.npos)return {};
        s.remove_prefix(at+5);
        auto args=s.find('(');
        if(args==s.npos)return {};
        auto name=s.substr(0,args);
        name.remove_prefix(name.rfind(' ')+1);
        if(name.find('.')!=name.npos&&name.find_first_not_of(symbols)==name.npos)
            return {"monitor",std::string(name)};
    }
    // Qualified framework callbacks, including ArkUI and Android slices.
    if((s.find("::")!=s.npos||s.find('#')!=s.npos)&&s.find_first_not_of(std::string(symbols)+":#")==s.npos)
        return {"method",std::string(s)};
    return {};
}

inline Value preceding_work(const facts::Store& store,I tid,I pid,I origin,bool mixed,bool harmony,
                            const facts::Array& callbacks,const ControlView& control) {
    using facts::Array;
    Array gaps;
    if(pid<=0||callbacks.empty())return gaps;
    const auto& calls=store.function_rows(tid);
    auto it=std::lower_bound(calls.begin(),calls.end(),origin,[](const auto& f,I at){return f.start()<at;});
    I end=-1,previous=-1;
    for(const auto& callback:callbacks) {
        const auto at=callback.at("_vnext_start_ns").integer();
        const auto stop=callback.at("_vnext_end_ns").integer();
        // Nested frame markers do not open a second interval.
        if(at<end){end=std::max(end,stop);continue;}
        if(end>=origin) {
            struct Measurement {I offset,line,count=0,total=0,last=-1;};
            std::map<std::pair<std::string,std::string>,Measurement> work;
            for(;it!=calls.end()&&it->start()<at;++it) {
                if((it->line&4095)==0&&control.cancelled&&*control.cancelled)
                    throw std::runtime_error("preceding work scan cancelled");
                if(it->start()<end||it->end()>at||!it->closed||it->asynchronous||it->pid!=pid||
                   (mixed&&it->name().compare(0,2,"H:")==0))continue;
                auto key=work_identity(it->name(),harmony);
                if(key.first.empty())continue;
                auto& m=work.try_emplace(std::move(key),Measurement{(it->start()-origin)/1000,I(it->line)}).first->second;
                ++m.count;
                m.total+=std::max<I>(0,it->end()-std::max<I>(it->start(),m.last));
                m.last=std::max<I>(m.last,it->end());
            }
            Array items;
            for(const auto& [key,m]:work)
                items.emplace_back(Array{key.first,key.second,m.offset,m.line,m.count,m.total/1000});
            gaps.emplace_back(Array{(previous-origin)/1000,(end-origin)/1000,(at-origin)/1000,std::move(items)});
        }
        previous=at;end=stop;
    }
    return gaps;
}
}
