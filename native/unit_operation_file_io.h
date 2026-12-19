#pragma once

#include "trace_time.h"
#include "analysis_unit_contract.h"
#include "interval_sets.h"
#include "resource_measurement_index.h"

namespace perfsage::unit::operation_resources {

inline Value io_wait_callers(const facts::Store& store,I tid,I start,I end,const ControlView& control) {
    using facts::Array;
    using facts::Object;
    struct Group { I count=0, total=0, longest=0, iowait_zero=0; Array evidence; };
    std::map<std::pair<std::string,std::string>,Group> groups;
    const auto& states=store.state_rows(tid);
    const auto& wakes=store.wake_rows(tid);
    const auto reasons=store.blocked_rows(tid);
    if(reasons.empty())return Array{};
    const auto first=std::lower_bound(states.begin(),states.end(),start,
        [](const auto& state,I stamp){return state.end()<=stamp;});
    for(auto state=first;state!=states.end()&&state->start()<end;++state) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation I/O caller query cancelled");
        if(state->kind!=5 || state->start()<start || state->end()>end)continue;
        auto wake=std::lower_bound(wakes.begin(),wakes.end(),state->end(),
            [](const auto& event,I stamp){return event.stamp<stamp;});
        while(wake!=wakes.end()&&wake->stamp==state->end()&&wake->line()!=state->end_line())++wake;
        const bool matched_wake=wake!=wakes.end()&&wake->stamp==state->end()&&wake->line()==state->end_line()&&
            wake->wait_start==state->start()&&wake->io;
        std::size_t lo=0,hi=reasons.size(),matched_index=reasons.size();
        while(lo<hi){
            const auto mid=lo+(hi-lo)/2;
            if(reasons[mid].at("timestamp_ns").integer()<state->start())lo=mid+1;
            else hi=mid;
        }
        for(;lo<reasons.size();++lo) {
            const auto reason=reasons[lo];
            const I stamp=reason.at("timestamp_ns").integer();
            if(stamp>state->end()&&stamp-state->end()>2000)break;
            const bool direct=reason.at("resolved_wait_state").text()=="io" &&
                reason.at("wait_start_ns").integer(-1)==state->start() &&
                reason.at("wait_end_ns").integer(-1)==state->end();
            // The guest Trace emits the reason immediately after the wakeup.
            // A nearby event alone is insufficient to bind it to the wait.
            const bool adjacent=matched_wake&&stamp>=state->end()&&
                reason.at("source_line").integer(-1)==wake->line()+1;
            if(!direct&&!adjacent)continue;
            if(matched_index!=reasons.size()){matched_index=reasons.size();break;}
            matched_index=lo;
        }
        if(matched_index==reasons.size())continue;
        const auto matched=reasons[matched_index];
        const auto raw=matched.at("caller").text();
        const auto module_start=raw.find('[');
        const auto offset=raw.find("+0x");
        const auto caller=raw.substr(0,std::min(offset,module_start));
        if(caller.empty())continue;
        const auto module=module_start==std::string::npos?std::string():raw.substr(module_start);
        auto& group=groups[{caller,module}];
        const I duration=state->end()-state->start();
        ++group.count;group.total+=duration;group.longest=std::max(group.longest,duration);
        const I iowait=matched.at("io_wait").integer(-1);
        if(iowait==0)++group.iowait_zero;
        group.evidence.emplace_back(Object{{"start_ns",state->start()},{"end_ns",state->end()},
            {"start_line",state->line()},{"end_line",state->end_line()},{"reason_line",matched.at("source_line")},
            {"raw_caller",raw},{"raw_iowait",iowait}});
    }
    Array output;
    for(auto& [key,group]:groups)output.emplace_back(Object{{"caller",key.first},{"module",key.second},
        {"count",group.count},{"duration_ns",group.total},{"longest_ns",group.longest},
        {"raw_iowait_zero_count",group.iowait_zero},{"evidence",std::move(group.evidence)}});
    return output;
}

// Filemap pages and completed requests retain independent identities. A
// single-file, byte-balanced issue burst with a completion on the waking
// thread supports a file-associated wait. It does not map file offsets to LBA.
inline Value storage_frame(const facts::Store& store, analysis::ResourceMeasurementIndex& index,
                           I tid, I start, I end, const ControlView& control) {
    using facts::Array;
    using facts::Object;
    using Family=analysis::ResourceMeasurementIndex;
    using File=std::pair<std::string,std::string>;
    struct Page {
        I stamp,line,count;
        File file;
    };
    struct Observation {
        I pages=0, linked_pages=0, wait_ns=0, request_bytes=0;
        I completion_to_wake_ns=0,wake_to_resume_ns=0;
        std::size_t resumed=0;
        std::vector<Span> requests;
        Array episodes;
        Array page_lines;
    };
    const std::vector<Span> scope{{start,end}};
    const auto page_rows=store.event_rows("filemap_events");
    const auto block_rows=store.event_rows("block_requests");
    std::map<File,Observation> files;
    std::vector<Page> pages;
    for(const auto position:index.select(Family::filemap,scope,control.cancelled)) {
        const auto row=page_rows[position];
        if(row.at("issuer_tid").integer(-1)!=tid)continue;
        File identity{row.at("dev").text(),row.at("ino_text").text()};
        if(identity.first.empty()||identity.second.empty())continue;
        const auto count=row.at("page_count").integer(1);
        const auto line=row.at("source_line").integer(-1);
        pages.push_back({row.at("timestamp_ns").integer(),line,count,identity});
        auto& file=files[identity];
        file.pages+=count;
        file.page_lines.emplace_back(line);
    }
    std::vector<facts::MetadataRow> requests;
    for(const auto position:index.select(Family::block_requests,scope,control.cancelled)) {
        const auto row=block_rows[position];
        if(row.at("issuer_tid").integer(-1)==tid)requests.push_back(row);
    }
    I unassigned_ns=0;
    const auto& states=store.state_rows(tid);
    auto state=std::lower_bound(states.begin(),states.end(),start,
        [](const auto& item,I stamp){return item.end()<=stamp;});
    const auto& wakes=store.wake_rows(tid);
    for(;state!=states.end()&&state->start()<end;++state) {
        if(state->kind!=5)continue;
        const auto observed=std::min(end,state->end())-std::max(start,state->start());
        unassigned_ns+=observed;
        if(state->start()<start||state->end()>end||state==states.begin())continue;
        const auto& running=*std::prev(state);
        if(running.kind!=1||running.end()!=state->start())continue;
        const auto first=std::max(start,running.start());
        const auto wake=std::lower_bound(wakes.begin(),wakes.end(),state->end(),
            [](const auto& item,I stamp){return item.stamp<stamp;});
        if(wake==wakes.end()||wake->stamp!=state->end()||wake->wait_start!=state->start())continue;
        std::set<File> identities;
        I page_count=0;
        Array refs;
        for(const auto& page:pages)if(first<=page.stamp&&page.stamp<state->start()) {
            identities.insert(page.file);
            page_count+=page.count;
            refs.emplace_back(page.line);
        }
        if(identities.size()!=1)continue;
        I bytes=0;
        std::set<std::string> devices;
        std::vector<Span> intervals;
        Array endpoints;
        I terminal=-1;
        bool other_request=false;
        for(const auto& request:requests) {
            const auto issued=request.at("start_ns").integer();
            if(issued<first||issued>=state->start())continue;
            const auto complete=request.at("end_ns").integer();
            const auto size=request.at("length_bytes").integer(-1);
            const auto flags=request.at("rwbs").text();
            const auto direction=request.at("direction").integer(-1);
            const bool reads=direction==0||(direction<0&&!flags.empty()&&flags.front()=='R'&&
                flags.find_first_of("WDF")==std::string::npos);
            if(!reads||size<=0||complete>end) {
                other_request=true;
                continue;
            }
            bytes+=size;
            devices.insert(request.at("dev").text());
            intervals.emplace_back(issued,complete);
            const auto completion_line=request.at("complete_line").integer(-1);
            if(request.at("complete_tid").integer(-1)==wake->waker()&&state->start()<=complete&&
               complete<=state->end()&&completion_line>=0&&completion_line<wake->line())
                terminal=std::max(terminal,complete);
            endpoints.emplace_back(Object{{"issue_line",request.at("source_line")},
                {"complete_line",completion_line},{"duration_ns",complete-issued},{"bytes",size},
                {"device",request.at("dev")}});
        }
        // The byte check uses the 4 KiB effective page unit. Where it does
        // not fit the observed request size, leave the wait unattributed.
        if(other_request||devices.size()!=1||terminal<0||bytes!=page_count*4096)continue;
        auto& file=files.at(*identities.begin());
        file.linked_pages+=page_count;
        file.request_bytes+=bytes;
        file.wait_ns+=observed;
        const I wake_after_completion=state->end()-terminal;
        file.completion_to_wake_ns+=wake_after_completion;
        I resume=state->end();
        auto next=std::next(state);
        while(next!=states.end()&&next->start()==resume&&next->kind==2&&next->end()<end) {
            resume=next->end();
            ++next;
        }
        Value runnable;
        if(next!=states.end()&&next->kind==1&&next->start()==resume&&resume<end) {
            runnable=resume-state->end();
            file.wake_to_resume_ns+=runnable.integer();
            ++file.resumed;
        }
        unassigned_ns-=observed;
        file.requests.insert(file.requests.end(),intervals.begin(),intervals.end());
        file.episodes.emplace_back(Object{{"start_ns",state->start()},{"end_ns",state->end()},
            {"switch_line",state->line()},{"wake_line",wake->line()},{"page_lines",std::move(refs)},
            {"completion_to_wake_ns",wake_after_completion},{"wake_to_resume_ns",runnable},
            {"requests",std::move(endpoints)}});
    }
    Array output;
    for(auto& [identity,file]:files) {
        I service=0;
        for(const auto& [first,last]:interval_union(std::move(file.requests)))service+=last-first;
        output.emplace_back(Object{{"dev",identity.first},{"ino_text",identity.second},{"pages",file.pages},
            {"linked_pages",file.linked_pages},{"cache_4k_bytes",file.pages*4096},{"request_bytes",file.request_bytes},
            {"block_ns",service},{"wait_ns",file.wait_ns},{"page_lines",std::move(file.page_lines)},
            {"completion_to_wake_ns",file.episodes.empty()?Value():Value(file.completion_to_wake_ns)},
            {"wake_to_resume_ns",file.resumed&&file.resumed==file.episodes.size()?Value(file.wake_to_resume_ns):Value()},
            {"episodes",std::move(file.episodes)}});
    }
    return Object{{"files",std::move(output)},{"unassigned_wait_ns",unassigned_ns},
        {"page_capture",!page_rows.empty()},{"block_capture",!block_rows.empty()}};
}

// Paths must be provided by a source-qualified inode map. Unresolved inode
// numbers from different captures are never treated as equal file identities.
inline Value compare_storage(const Value& pairs, const ControlView& control) {
    using facts::Array;
    using facts::Object;
    Array output;
    for(const auto& pair:pairs.items()) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation file I/O comparison cancelled");
        const auto& focal=pair.at("focal");
        const auto& candidates=pair.at("candidates").items();
        Array rows;
        for(const auto& file:focal.at("files").items()) {
            const auto path=file.at("path").text();
            if(path.empty()||file.at("wait_ns").integer()<=0||
               file.at("pages").integer()!=file.at("linked_pages").integer())continue;
            if(std::count_if(focal.at("files").items().begin(),focal.at("files").items().end(),
                [&](const auto& other){return other.at("path").text()==path;})!=1)continue;
            Array controls;
            I max_wait=0,min_bytes=(std::numeric_limits<I>::max)(),max_bytes=0,total_wait=0;
            for(const auto& candidate:candidates) {
                const Value* match=nullptr;
                for(const auto& other:candidate.at("files").items())if(other.at("path").text()==path) {
                    if(match) { match=nullptr;break; }
                    match=&other;
                }
                if(!match||match->at("wait_ns").integer()<=0||
                   match->at("pages").integer()!=match->at("linked_pages").integer())break;
                const auto duration=match->at("wait_ns").integer();
                max_wait=std::max(max_wait,duration);
                total_wait+=duration;
                const auto size=match->at("request_bytes").integer();
                min_bytes=std::min(min_bytes,size);max_bytes=std::max(max_bytes,size);
                controls.emplace_back(*match);
            }
            if(controls.empty()||controls.size()!=candidates.size())continue;
            const auto bytes=file.at("request_bytes").integer(),wait=file.at("wait_ns").integer();
            const auto kind=bytes>max_bytes?"more_data":bytes==max_bytes&&bytes==min_bytes&&wait>max_wait?
                "equal_data_longer_wait":"mixed_or_no_increase";
            rows.emplace_back(Object{{"path",path},{"kind",kind},{"focal",file},
                {"controls",std::move(controls)},{"control_mean_wait_ns",perfsage::microsecond_ns(total_wait/I(candidates.size()))},
                {"excess_wait_ns",std::max<I>(0,wait-max_wait)}});
        }
        output.emplace_back(Object{{"observation_id",pair.at("observation_id")},{"side",pair.at("side")},
            {"comparisons",std::move(rows)}});
    }
    return Object{{"schema","native-operation-file-io-comparison/1"},{"pairs",std::move(output)}};
}
}
