#pragma once
#include <string_view>

namespace perfsage {
// Borrow a semantic name from the reviewed HiTrace producer envelope. Raw
// facts remain unchanged. Chain/span IDs are metadata, never causal edges.
inline std::string_view hitrace_name(std::string_view name) {
    if(name.compare(0,2,"H:")!=0)return name;
    name.remove_prefix(2);
    // ProcessCommandForUniRender emits a semantic "[pid:N, index:N]"
    // execution label. It is not a chain/span envelope; leave tuple validation
    // to the transaction consumer, and still remove a reviewed tag trailer.
    if(!name.empty()&&name.front()=='['&&name.substr(0,5)!="[pid:") {
        std::size_t cursor=1;
        for(int field=0;field<3;++field) {
            const auto first=cursor;
            while(cursor<name.size()&&((name[cursor]>='0'&&name[cursor]<='9')||
                    (name[cursor]>='a'&&name[cursor]<='f')))++cursor;
            if(cursor==first||cursor-first>16||cursor>=name.size()||
                    name[cursor]!=(field==2?']':','))return {};
            ++cursor;
        }
        if(cursor>=name.size()||name[cursor]!='#')return {};
        name.remove_prefix(cursor+1);
    }
    // FmtSyncBeginRecord appends level + ParseTagBits, optionally followed by
    // custom arguments. Match only the reviewed D/I/C/M and two/four digits.
    auto metadata=std::string_view::npos;
    for(auto bar=name.find('|');bar!=std::string_view::npos;bar=name.find('|',bar+1)) {
        if(bar+1>=name.size()||std::string_view("DICM").find(name[bar+1])==std::string_view::npos)continue;
        const auto next=name.find('|',bar+2);
        const auto stop=next==std::string_view::npos?name.size():next;
        const auto digits=stop-bar-2;
        if(digits!=2&&digits!=4)continue;
        bool valid=true;
        for(auto p=bar+2;p<stop;p+=2) {
            if(name[p]<'0'||name[p]>'9'||name[p+1]<'0'||name[p+1]>'9'||
                    (name[p]-'0')*10+name[p+1]-'0'>63){valid=false;break;}
        }
        if(valid) {
            // A custom argument or user tag can contain a lookalike trailer.
            // Multiple possible boundaries are ambiguous, not permission to
            // truncate a task name into another task's identity.
            if(metadata!=std::string_view::npos)return {};
            metadata=bar;
        }
    }
    return metadata==std::string_view::npos?name:name.substr(0,metadata);
}
}
