#include "trace_time.h"
#include "unit_operations_detail.h"
#include "operation_name.h"
#include "unit_business.h"
#include "package_identity.h"
#include "unit_execution_progress.h"
#include "unit_frame_matching.h"
#include "unit_harmony_startup_phases.h"
#include "trace_source_metadata.h"

#include <filesystem>
#include <array>
#include <map>
#include <set>

namespace perfsage::unit::operation_analysis {
// Consume the catalogue before window hydration. Borrow frame rows and keep
// only per-execution measurements. A producer is evidence, never an expectation.
V operation_frame_profiles(const SourceSet& sources,const ScopePlan& plan,const OperationBindings& bindings,
        const std::map<std::size_t,V>& matches,const ControlView& control) {
    A rows;
    if(!plan.frames)return rows;
    using Location=std::tuple<std::size_t,I,I,I>;
    std::map<Location,int> correspondence;
    for(const auto& [index,row]:matches) {
        if(!str(row,"comparison_exclusion").empty())continue;
        const auto& s=plan.scopes.at(index);
        const int kind=str(row,"status")=="unmatched"?1:0;
        if(s.frame_links.empty())correspondence[{s.source_index,s.tid,s.start_ns,s.end_ns}]=kind;
        for(const auto& link:s.frame_links)if(link.tid==s.tid)
            correspondence[{s.source_index,s.tid,link.start_ns,link.end_ns}]=kind;
    }
    using Frames=std::vector<const FrameDirectoryRow*>;
    std::map<std::pair<std::size_t,int>,std::map<I,Frames>> groups;
    std::size_t visited=0;
    for(const auto& [index,key]:bindings.frame_operation_keys) {
        if((visited++&4095u)==0)check_cancelled(control);
        const auto& f=plan.frames->rows[index];
        if(!f.application_main||!f.frame_platform||f.end_ns>*bindings.operations[key].end_ns)continue;
        groups[{key,f.frame_platform}][f.tid].push_back(&f);
    }
    for(auto& [key,producers]:groups) {
        check_cancelled(control);
        const auto& op=bindings.operations[key.first];
        const auto& scope=op.scope;
        const auto name=first_string(scope,{"operation_name","atom_scene_operation","operation"});
        if(name.empty())continue;
        const auto preferred=op.primary.find(key.second);
        auto choice=preferred==op.primary.end()?producers.end():producers.find(preferred->second.tid);
        // Only complete callbacks enter this profile. A crossing frame may
        // still participate in matching but cannot displace a playable lane.
        if(choice==producers.end())choice=std::max_element(producers.begin(),producers.end(),
            [](const auto& a,const auto& b){return a.second.size()<b.second.size();});
        auto& frames=choice->second;
        std::sort(frames.begin(),frames.end(),[](auto a,auto b){return a->start_ns<b->start_ns;});
        const auto& first=*frames.front();
        const auto actual=first.application_code<0?"":plan.frames->applications[first.application_code];
        auto declared=first_string(scope,{"application","application_name","app_name","app"});
        if(declared.empty()&&actual.empty()) {
            const auto owner=op.frame_owners.find({first.frame_platform,first.tid});
            if(owner!=op.frame_owners.end())declared=str(owner->second,"application");
        }
        const auto& descriptor=sources.entries[op.source_index].descriptor;
        const auto platform=key.second==2?"harmony":str(descriptor,"frame_platform")=="aosp"?"aosp":"guest";
        const auto lease=sources.acquire(op.source_index);
        const auto* calls=lease.store?&lease.store->function_rows(first.tid):nullptr;
        std::array<I,2> counts{};
        I other=0;
        for(const auto& [tid,items]:producers)if(tid!=first.tid)other+=I(items.size());
        V row=O{{"source_id",op.source_id},{"side",op.side},{"platform",platform},
            {"report_platform",descriptor.at("auto_frame_groups").integer()?(key.second==2?"harmony":"guest"):""},
            {"app_name",declared.empty()?actual:declared},{"observed_application",actual},{"thread_id",first.tid},
            {"other_main_frames",other},{"test_scene_name",first_string(scope,{"test_case_name","test_scene_name","test_case","case_name"})},
            {"atom_scene_operation",name},{"execution_id",scalar_key(get(scope,"test_case_execution_id"))},
            {"operation_index",scalar_key(get(scope,"operation_index"))},{"window_basis",scope.at("operation_window_basis")},
            {"start_ns",*op.start_ns},{"end_ns",*op.end_ns},{"duration_ns",*op.end_ns-*op.start_ns}};
        if(preferred!=op.primary.end()&&preferred->second.tid==first.tid)
            row["producer_basis"]=preferred->second.basis;
        const auto bound=op.frame_owners.find({first.frame_platform,first.tid});
        if(bound!=op.frame_owners.end()&&str(bound->second,"status")=="ambiguous_suffix")
            row["identity_conflict"]=true;
        else {
            const auto process=bound!=op.frame_owners.end()&&str(bound->second,"status")=="resolved_process"?
                str(bound->second,"application"):actual;
            if(process!=actual)row["resolved_process"]=process;
            if(bound!=op.frame_owners.end()&&str(bound->second,"name_source")=="window_owner")
                row["window_owner"]=process;
            if(facts::package_label(declared)&&
               (facts::package_label(process)||facts::private_comm(process))&&!facts::declared_owner(declared,process))
                row["identity_conflict"]=true;
        }
        // A framework label and creation of a process are separate facts.
        // Never substitute a host launch or infer a precondition from either.
        if(key.second==1&&lease.store&&!actual.empty()) {
            if(const auto* outcomes=lease.store->metadata_family("operation_launch_outcomes"))
                for(const auto& marker:outcomes->items()) {
                    const I stamp=marker.at("timestamp_ns").integer();
                    if(stamp<*op.start_ns||stamp>=*op.end_ns)continue;
                    const auto label=str(marker,"name");
                    const auto start=label.find(":completed-"),end=label.rfind(':');
                    if(start==std::string::npos||end<=start)continue;
                    const auto package=label.substr(end+1);
                    if(package!=actual&&!facts::matches_package_comm_suffix(actual,package))continue;
                    if(!row.at("framework_startup").null()) {
                        row["framework_startup"]=V();break;
                    }
                    row["framework_startup"]=O{{"label",label.substr(start+1,end-start-1)},{"application",package},
                        {"timestamp_ns",stamp},{"source_line",marker.at("source_line")}};
                }
        }
        std::vector<I> lengths,gaps;
        std::map<std::string,I> markers;
        I previous=0,covered=0;
        const auto snapshot=[&]() {
            const auto percentile=[](std::vector<I> values,int p)->V {
                if(values.empty())return {};
                const auto nth=values.begin()+(values.size()*p-1)/100;
                std::nth_element(values.begin(),nth,values.end());
                return *nth;
            };
            V rates=O{};
            for(const auto& [label,n]:markers)rates[label]=1000*n/covered;
            return V(O{{"frames",I(lengths.size())},{"length_p50_ns",percentile(lengths,50)},
                {"length_p95_ns",percentile(lengths,95)},{"interval_p50_ns",percentile(gaps,50)},
                {"interval_p95_ns",percentile(gaps,95)},{"marker_frames",covered},{"markers_per_mille",rates}});
        };
        const I cut=first.start_ns+5000000000LL;
        row["first_frame_ns"]=first.start_ns;
        for(const auto* f:frames) {
            if((visited++&1023u)==0)check_cancelled(control);
            if(f->end_ns>cut&&row.at("first_5s").null())row["first_5s"]=snapshot();
            if(!lengths.empty())gaps.push_back(f->start_ns-previous);
            previous=f->start_ns;
            lengths.push_back(f->end_ns-f->start_ns);
            auto m=correspondence.find({f->source_index,f->tid,f->start_ns,f->end_ns});
            if(m!=correspondence.end())++counts[m->second];
            if(!calls)continue;
            auto it=std::lower_bound(calls->begin(),calls->end(),f->start_ns,
                [](const auto& call,I t){return call.start()<t;});
            // Count presence once per frame. Missing nested calls in a sparse
            // catalogue do not constitute a measured absence of behaviour.
            std::set<std::string_view> present;
            bool nested=false;
            for(;it!=calls->end()&&it->start()<f->end_ns;++it) {
                if(it->start()<=f->start_ns||it->end()>f->end_ns)continue;
                nested=true;
                for(auto token:{"traversal","measure","layout","draw","TextureView","animation",
                                "FlushLayout","FlushRender","FlushBuild","Animate"})
                    if(it->name().find(token)!=std::string::npos)present.insert(token);
            }
            if(nested)++covered;
            for(auto label:present)++markers[std::string(label)];
        }
        row["whole"]=snapshot();
        if(*op.end_ns>=cut&&row.at("first_5s").null())row["first_5s"]=row.at("whole");
        row["matched"]=counts[0];row["unmatched"]=counts[1];
        rows.emplace_back(std::move(row));
    }
    return rows;
}

MarkerDifference compare_marker_rates(const std::map<std::string,std::pair<I,I>>& rates) {
    MarkerDifference diff;
    for(const auto& [marker,pair]:rates) {
        const auto [a,b]=pair;
        if(std::abs(a-b)>std::abs(diff.target_rate-diff.baseline_rate)) {
            diff.marker=marker;diff.target_rate=a;diff.baseline_rate=b;
        }
        diff.common+=std::min(a,b);diff.total+=std::max(a,b);
    }
    return diff;
}

V screen_operation_profiles(const V& records,const ControlView& control) {
    using Key=std::tuple<std::string,std::string,std::string,std::string,std::string>;
    std::map<Key,std::map<std::string,std::vector<const V*>>> pairs;
    for(const auto& r:records.items()) {
        check_cancelled(control);
        const auto execution=str(r,"execution_id");
        if(execution.empty()||str(r,"test_scene_name").empty())continue;
        pairs[{str(r,"test_scene_name"),str(r,"atom_scene_operation"),str(r,"operation_index"),
               str(r,"platform"),execution}][str(r,"side")].push_back(&r);
    }
    A reviews;
    for(auto& [key,sides]:pairs) {
        check_cancelled(control);
        if(sides["target"].size()!=1||sides["baseline"].size()!=1)continue;
        const auto& t=*sides["target"].front();const auto& b=*sides["baseline"].front();
        std::set<std::string> signals;
        const auto different=[](I x,I y,double ratio) {
            return x>0&&y>0&&std::max(x,y)>ratio*std::min(x,y);
        };
        if(different(t.at("duration_ns").integer(),b.at("duration_ns").integer(),2))signals.insert("duration");
        const auto ta=first_string(t,{"resolved_process","observed_application"}),ba=first_string(b,{"resolved_process","observed_application"});
        const auto conflict=[](const std::string& a,const std::string& b) {
            return !a.empty()&&!b.empty()&&!facts::same_application(a,b);
        };
        const auto mismatch=[](const std::string& process,const std::string& declared) {
            return !process.empty()&&!declared.empty()&&!facts::declared_owner(declared,process);
        };
        const bool identity=conflict(ta,ba)||mismatch(ta,str(t,"app_name"))||mismatch(ba,str(b,"app_name"));
        for(auto field:{"whole","first_5s"}) {
            const auto& x=t.at(field);const auto& y=b.at(field);
            if(x.null()||y.null()||std::min(x.at("frames").integer(),y.at("frames").integer())<8)continue;
            if(different(x.at("frames").integer(),y.at("frames").integer(),1.5))signals.insert("frames");
            for(auto p:{"length_p50_ns","length_p95_ns","interval_p95_ns"})
                if(different(x.at(p).integer(),y.at(p).integer(),2))
                    signals.insert(p[0]=='l'?"length":"interval");
            if(std::min(x.at("marker_frames").integer(),y.at("marker_frames").integer())<8)continue;
            std::map<std::string,std::pair<I,I>> rates;
            if(auto obj=object(get(x,"markers_per_mille")))for(auto& [k,v]:*obj)rates[k].first=v.integer();
            if(auto obj=object(get(y,"markers_per_mille")))for(auto& [k,v]:*obj)rates[k].second=v.integer();
            if(compare_marker_rates(rates).significant())signals.insert("behavior");
        }
        const auto tl=str(t.at("framework_startup"),"label"),bl=str(b.at("framework_startup"),"label");
        const bool different_launch=!tl.empty()&&!bl.empty()&&tl!=bl;
        if(!identity&&!different_launch&&signals.size()<2)continue;
        if(different_launch)signals.insert("startup");
        if(identity)signals.insert("application");
        A labels;for(const auto& label:signals)labels.emplace_back(label);
        reviews.emplace_back(O{{"status","needs_review"},{"signals",labels},{"target",t},{"baseline",b}});
    }
    return O{{"reviews",reviews}};
}

V operation_threshold_counts(const SourceSet& sources,const ScopePlan& plan,
        const V& input,const V& detection,const ControlView& control,
        std::optional<OperationBindings>* single_version_bindings) {
    A result,interval_operations;
    if(!plan.frames)return O{{"counts",A{}},{"interval_operations",A{}}};
    const auto mode=str(detection,"mode");
    const I radar_threshold=detection.at("radar_frames_gt").integer(
        detection.at("jank_frames_gt").integer(6));
    std::vector<std::size_t> counted;
    std::size_t visited=0;
    if(mode=="jank_event_sync")for(const auto& [index,window]:plan.frames->aosp_windows) {
        if((visited++&4095u)==0)check_cancelled(control);
        const auto& frame=plan.frames->rows[index];
        if(window.jank_frames>=0&&frame.detection_state==I(window.jank_frames>radar_threshold))
            counted.push_back(index);
    }
    if(plan.frame_duration_threshold_ns) {
        counted.reserve(plan.frames->rows.size());
        for(std::size_t index=0;index<plan.frames->rows.size();++index) {
            if((index&4095u)==0)check_cancelled(control);
            if(plan.frames->rows[index].detection_state>=0)counted.push_back(index);
        }
    }
    using Group=std::tuple<std::string,std::string,std::string,std::string,std::string,std::string,I>;
    std::map<Group,std::array<I,3>> groups;
    std::map<Group,A> near_normal;
    const auto add=[&](const OperationRecord& operation,const FrameDirectoryRow& frame,
            const char* detector,I value,I threshold) {
        auto application=first_string(operation.scope,{"application","app","app_name","application_name"});
        if(application.empty()&&frame.application_code<0) {
            const auto owner=operation.frame_owners.find({frame.frame_platform,frame.tid});
            if(owner!=operation.frame_owners.end())application=str(owner->second,"application");
        }
        if(application.empty()&&frame.application_code>=0)application=plan.frames->applications[std::size_t(frame.application_code)];
        if(application.empty()) {
            const auto& source=sources.acquire(frame.source_index);
            if(const auto* name=source.store?source.store->thread_name(frame.tid):nullptr;name&&*name!="main")application=*name;
        }
        const auto test_case=first_string(operation.scope,{"test_case","case","test_scene_name","case_name","test_case_name"});
        const auto action=first_string(operation.scope,{"operation","operation_name","atom_scene_operation"});
        if(action.empty())return;
        const auto& descriptor=sources.entries[frame.source_index].descriptor;
        const auto platform=descriptor.at("auto_frame_groups").integer()?(frame.frame_platform==2?"harmony":"guest"):"";
        const Group key{application,test_case,action,operation.side,platform,detector,threshold};
        auto& counts=groups[key];
        const I margin=std::string_view(detector)=="radar_count"?1:threshold/10;
        ++counts[0];
        const I distance=value>=threshold?value-threshold:threshold-value;
        if(distance<=margin)++counts[frame.detection_state?1:2];
        if(distance<=margin&&!frame.detection_state)
            near_normal[key].emplace_back(O{{"source_id",descriptor.at("source_id")},{"thread_id",frame.tid},
                {"start_ns",frame.start_ns},{"end_ns",frame.end_ns},{"frame_id",frame.frame_identity}});
    };
    if(single_version_bindings) {
        // A detected jank needs an operation even without a threshold sample.
        auto frames=counted;
        for(std::size_t index=0;index<plan.frames->rows.size();++index) {
            if((index&4095u)==0)check_cancelled(control);
            if(plan.frames->rows[index].detection_state>0&&
               !std::binary_search(counted.begin(),counted.end(),index))frames.push_back(index);
        }
        single_version_bindings->emplace(bind_jank_operations(sources,plan,input,control,true,&frames));
    }
    if(!counted.empty()) {
        auto sample_bindings=single_version_bindings?OperationBindings{}:
            bind_jank_operations(sources,plan,input,control,true,&counted);
        auto& bindings=single_version_bindings?single_version_bindings->value():sample_bindings;
        visited=0;
        for(const auto index:counted) {
            if((visited++&4095u)==0)check_cancelled(control);
            const auto binding=bindings.frame_operation_keys.find(index);
            if(binding==bindings.frame_operation_keys.end())continue;
            const auto operation_index=binding->second;
            const auto& frame=plan.frames->rows[index];
            if(plan.frame_duration_threshold_ns)
                add(bindings.operations[operation_index],frame,"frame_duration",
                    frame.end_ns-frame.start_ns,*plan.frame_duration_threshold_ns);
            else add(bindings.operations[operation_index],frame,"radar_count",
                    plan.frames->aosp_windows.at(index).jank_frames,radar_threshold);
            if(single_version_bindings&&frame.detection_state<=0)
                bindings.frame_operation_keys.erase(binding);
        }
    }
    if(!plan.threshold_samples.empty()) {
        const auto bindings=bind_jank_operations(sources,plan,input,control,true,nullptr,&plan.threshold_samples);
        visited=0;
        for(const auto& [index,operation_index]:bindings.frame_operation_keys) {
            if((visited++&4095u)==0)check_cancelled(control);
            const auto& operation=bindings.operations[operation_index];
            const auto& sample=plan.threshold_samples[index];
            if(mode=="frame_interval") {
                if(sample.frame.end_ns>=*operation.end_ns)continue;
                if(sample.frame.detection_state)interval_operations.emplace_back(O{
                    {"source_index",I(sample.frame.source_index)},{"thread_id",sample.frame.tid},
                    {"start_ns",sample.frame.start_ns},{"end_ns",sample.frame.end_ns},
                    {"scope",operation.scope}});
            }
            add(operation,sample.frame,mode=="frame_interval"?"frame_interval":"radar_time",sample.value,sample.threshold);
        }
    }
    for(const auto& [key,counts]:groups) {
        const auto& [application,test_case,action,side,platform,detector,threshold]=key;
        result.emplace_back(O{{"application",application},{"test_case_name",test_case},
            {"operation_name",action},{"side",side},{"report_platform",platform},{"threshold",threshold},{"detector",detector},
            {"sample_count",counts[0]},{"near_jank_count",counts[1]},{"near_normal_count",counts[2]},
            {"near_normal_frames",std::move(near_normal[key])}});
    }
    return O{{"counts",std::move(result)},{"interval_operations",std::move(interval_operations)}};
}

// Single-version startup scans have operation bounds without frame assignments.
// Use the same source-local window history as the comparison frame binder.
static V window_owner(const FrameDirectory::WindowOwners& windows,I tid,I start,I end,const std::string& name) {
    const auto client=windows.clients.find(tid);
    if(client==windows.clients.end())return {};
    const auto& history=client->second;
    auto first=std::lower_bound(history.begin(),history.end(),start,
        [](const auto& e,I t){return e.stamp<t;});
    // With no transition in the operation, carry only an earlier observation.
    if(first==history.end()||first->stamp>=end) {
        if(first==history.begin())return {};
        --first;
    }
    bool confirmed=first->confirmed,collision=false;
    for(auto e=first+1;e!=history.end()&&e->stamp<end;++e) {
        if(e->package!=first->package){collision=true;break;}
        confirmed|=e->confirmed;
    }
    if(!confirmed&&!collision)return {};
    return O{{"status",collision?"ambiguous_suffix":"resolved_process"},
        {"application",collision?V():V(first->package)},{"recorded_name",name},
        {"name_source","window_owner"},{"timestamp_ns",first->stamp}};
}

// Consume the existing full marker catalogue before window hydration releases it.
// No parser policy, frame decisions or matching inputs are changed.
V operation_startup_states(const SourceSet& sources,const ScopePlan& plan,const OperationBindings& operations,const ControlView& control) {
    A result;
    if(!plan.frames)return result;
    std::set<std::size_t> startup_sources;
    for(const auto& operation:operations.operations)
        if(first_string(operation.scope,{"operation_name","atom_scene_operation"}).find("启动")!=std::string::npos)
            startup_sources.insert(operation.source_index);
    if(startup_sources.empty())return result;
    struct Thread {std::string application;std::vector<I> frames,binds;std::map<I,I> bind_lines;int platform=0;};
    std::map<std::size_t,std::map<I,Thread>> threads;
    for(const auto& frame:plan.frames->rows) {
        check_cancelled(control);
        if(!startup_sources.count(frame.source_index)||(frame.frame_platform!=1&&frame.frame_platform!=2)||frame.application_code<0||
           std::size_t(frame.application_code)>=plan.frames->applications.size())continue;
        auto& item=threads[frame.source_index][frame.tid];
        item.platform=!item.platform||item.platform==frame.frame_platform?frame.frame_platform:-1;
        item.application=plan.frames->applications[std::size_t(frame.application_code)];
        item.frames.push_back(frame.start_ns);
    }
    for(auto& source:threads) {
        const auto lease=sources.acquire(source.first);if(!lease.store)continue;
        for(auto& thread:source.second) {
            std::sort(thread.second.frames.begin(),thread.second.frames.end());
            if(thread.second.platform!=1)continue;
            const auto* pid=lease.store->process_id(thread.first);
            if(!pid||*pid!=thread.first)continue; // Main thread, never RenderThread or a host worker.
            auto& item=thread.second;
            for(const auto& call:lease.store->function_rows(thread.first)) {
                check_cancelled(control);
                if(call.name()=="bindApplication"){item.binds.push_back(call.start());item.bind_lines.emplace(call.start(),call.line);}
            }
            std::sort(item.binds.begin(),item.binds.end());
        }
    }
    for(const auto& operation:operations.operations) {
        check_cancelled(control);
        const auto name=first_string(operation.scope,{"operation_name","atom_scene_operation"});
        if(name.find("启动")==std::string::npos)continue;
        const auto app=first_string(operation.scope,{"application","application_name","app_name"});
        const auto emit=[&](const std::string& application,I tid,const char* state,const char* reason,I bind=-1,I line=-1,V evidence={}) {
            V row=O{{"source_id",operation.source_id},{"side",operation.side},
                {"execution_identity",operation.identity},{"scope",operation.scope},{"application",application},
                {"main_thread_id",tid>0?V(tid):V()},{"state",state},{"reason",reason},
                {"bind_application_ns",bind>=0?V(bind):V()},
                {"bind_application_source_line",line>=0?V(line):V()},
                {"basis","application_main_thread_bindApplication_in_operation"}};
            if(!evidence.null()) {
                row["basis"]=evidence.at("basis");
                row["startup_evidence"]=std::move(evidence);
                if(str(row,"basis")=="harmony_application_lifecycle_and_process_birth")row["platform"]="harmony";
            }
            result.emplace_back(std::move(row));
        };
        if(operation.status!="observed"||!operation.start_ns||!operation.end_ns) {
            emit(app,-1,"unknown","operation_bounds_unavailable");continue;
        }
        const auto start=*operation.start_ns,end=*operation.end_ns;
        const auto source=threads.find(operation.source_index);
        if(source==threads.end()){emit(app,-1,"unknown","application_main_thread_unavailable");continue;}
        const auto lease=sources.acquire(operation.source_index);if(!lease.store)continue;
        // Resolve comm only inside this source, operation window and drawing layer.
        // A second package with the same suffix must not inherit the first one's bind.
        std::map<int,facts::PackageIndex> packages;
        using Owner=std::pair<int,std::string>;
        std::vector<std::pair<I,Owner>> owners;
        for(const auto& thread:source->second) {
            const auto& item=thread.second;
            const auto frame=std::lower_bound(item.frames.begin(),item.frames.end(),start);
            if(frame==item.frames.end()||*frame>=end)continue;
            auto application=item.application;
            if(!app.empty()) {
                const auto bound=operation.frame_owners.find({item.platform,thread.first});
                V client;
                if(bound==operation.frame_owners.end()&&item.platform==1)
                    client=window_owner(plan.frames->window_owners.at(operation.source_index),thread.first,start,end,application);
                const auto& identity=bound==operation.frame_owners.end()?client:bound->second;
                const auto status=str(identity,"status");
                if(status=="ambiguous_suffix")continue;
                if(status=="resolved_process")application=str(identity,"application");
                auto [names,inserted]=packages.try_emplace(item.platform);
                if(inserted&&app.size()>facts::package_comm_length)names->second.add(app);
                if(application.size()>facts::package_comm_length)names->second.add(application);
            }
            owners.emplace_back(thread.first,Owner{item.platform,std::move(application)});
        }
        std::map<Owner,I> main_candidates;
        bool matched=false;
        for(auto& [tid,owner]:owners) {
            if(!app.empty()) {
                const auto& names=packages.at(owner.first);
                owner.second=names.resolve(owner.second);
                if(owner.second.empty()||owner.second!=names.resolve(app)) {
                    owner.second.clear();
                    continue;
                }
            }
            matched=true;
            const auto* pid=lease.store->process_id(tid);
            if(pid&&*pid==tid)++main_candidates[owner];
        }
        std::set<Owner> ambiguous;
        for(const auto& [tid,owner]:owners) {
            const auto& item=source->second.at(tid);
            const auto& application=owner.second;
            if(!app.empty()&&application.empty())continue;
            const auto* pid=lease.store->process_id(tid);
            if(!pid||*pid!=tid) {
                if(!main_candidates.count(owner)&&ambiguous.insert(owner).second)
                    emit(application,-1,"unknown","application_main_thread_unverified");
                continue;
            }
            if(main_candidates[owner]>1) {
                if(ambiguous.insert(owner).second)emit(application,-1,"unknown","ambiguous_application_main_thread");
                continue;
            }
            if(item.platform==2) {
                auto evidence=harmony_operation_startup_state(*lease.store,tid,start,end,control);
                const auto state=str(evidence,"state"), reason=str(evidence,"reason");
                emit(application,tid,state.c_str(),reason.c_str(),-1,-1,std::move(evidence));
                continue;
            }
            if(item.platform!=1) {
                emit(application,tid,"unknown","ambiguous_application_platform");continue;
            }
            const auto bind=std::lower_bound(item.binds.begin(),item.binds.end(),start);
            if(bind!=item.binds.end()&&*bind<end) {
                emit(application,tid,"cold","bindApplication_observed",*bind,item.bind_lines.at(*bind));continue;
            }
            const bool covered=lease.store->first<=start&&lease.store->last>=end&&
                facts::trace_integrity_complete(*lease.store)&&lease.store->open_markers==0;
            const auto& calls=lease.store->function_rows(tid);
            auto first=std::lower_bound(calls.begin(),calls.end(),start,[](const auto& call,I t){return call.start()<t;});
            const facts::Function *life=nullptr,*marker=nullptr,*stopped=nullptr;
            for(auto it=first;covered&&it!=calls.end()&&it->start()<end;++it) {
                check_cancelled(control);
                if(!it->closed||it->asynchronous||it->end()>end)continue;
                const std::string_view name=it->name();
                if(name.substr(0,14)=="performCreate:"||name.substr(0,14)=="performResume:") {
                    marker=&*it;
                    break;
                }
                if(!life&&(name=="activityStart"||name=="activityResume"||name=="ActivityStart"||name=="ActivityResume"))
                    life=&*it;
            }
            if(!marker&&!life) {
                emit(application,tid,"unknown","startup_capture_coverage_unverified");continue;
            }
            if(!marker)marker=life;
            const bool create=marker->name().rfind("performCreate:",0)==0&&marker->name().size()>14;
            if(marker->name().rfind("performResume:",0)==0&&marker->name().size()>14) {
                const auto component=marker->name().substr(14);
                const auto stop="performStop:"+component;
                const auto destroy="performDestroy:"+component;
                const auto created="performCreate:"+component;
                for(auto it=std::make_reverse_iterator(first);it!=calls.rend();++it) {
                    check_cancelled(control);
                    if(it->asynchronous)continue;
                    if(it->name()=="bindApplication"||it->name()=="performDestroy"||it->name()==destroy||
                       it->name()==created||it->name()==marker->name())break;
                    if(it->name()==stop) {
                        if(it->closed&&it->end()<=start)stopped=&*it;
                        break;
                    }
                }
            }
            V evidence=O{{"basis","android_main_thread_lifecycle"},{"activation_marker",marker->name()},
                {"activation_ns",marker->start()},{"activation_source_line",marker->line}};
            if(stopped)evidence["previous_stop_ns"]=stopped->start();
            emit(application,tid,create?"warm":stopped?"hot":"warm_or_hot",
                create?"activity_created_without_bind":stopped?"stopped_activity_resumed":"activity_instance_reuse_unverified",
                -1,-1,std::move(evidence));
        }
        if(!matched)emit(app,-1,"unknown","application_main_thread_unavailable");
    }
    return result;
}

V compare_operation_startup_states(const V& records,const ControlView& control) {
    struct Group {std::map<std::string,std::map<std::string,I>> counts;A executions;I conflicts=0;};
    std::map<std::tuple<std::string,std::string,std::string>,Group> groups;
    // One vote per source/side/execution/application/state; keep the first
    // record and its evidence on duplicate keys. Conflict is diagnostic only.
    using Identity=std::tuple<std::string,std::string,std::string,std::string>;
    std::map<Identity,std::map<std::string,V>> seen;
    for(const auto& row:records.items()) {
        check_cancelled(control);
        const auto& scope=row.at("scope");
        const auto name=first_string(scope,{"operation_name","atom_scene_operation"});
        if(name.find("启动")==std::string::npos)continue;
        const auto app=str(row,"application"),side=str(row,"side"),state=str(row,"state");
        if((side!="target"&&side!="baseline")||(state!="cold"&&state!="hot"&&state!="unknown"&&
            state!="warm"&&state!="prelaunch"&&state!="warm_or_hot"))
            throw std::invalid_argument("invalid saved operation startup state");
        const auto identity=std::make_tuple(str(row,"source_id"),side,str(row,"execution_identity"),app);
        auto& saved=seen[identity];
        const auto previous=saved.find(state);
        const auto& first=previous==saved.end()?row:previous->second;
        const auto& first_scope=first.at("scope");
        const auto key=std::make_tuple(app,first_string(first_scope,{"test_case_name","test_case","test_scene_name"}),
            first_string(first_scope,{"operation_name","atom_scene_operation"}));
        auto& group=groups[key];
        if(previous!=saved.end()) {
            if(previous->second.json()!=row.json())++group.conflicts;
            continue;
        }
        if(!saved.empty())++group.conflicts;
        saved.emplace(state,row);
        group.executions.push_back(row);++group.counts[side][state];
    }
    A result;
    for(auto& entry:groups) {
        auto& counts=entry.second.counts;O sides;
        std::map<std::string,std::string> states;
        for(const auto* side:{"target","baseline"}) {
            auto& c=counts[side];sides[side]=O{{"cold",c["cold"]},{"hot",c["hot"]},{"unknown",c["unknown"]}};
            for(const auto* key:{"warm","prelaunch","warm_or_hot"})if(c.count(key))sides[side][key]=c.at(key);
            // First observed state wins ties; duplicate records have no vote.
            std::string selected="unknown";I most=0;
            for(const auto& row:entry.second.executions)if(str(row,"side")==side) {
                const auto state=str(row,"state");
                if(c[state]>most){most=c[state];selected=state;}
            }
            states[side]=selected;
        }
        const auto t=states["target"],b=states["baseline"];
        const std::string status=t=="unknown"||b=="unknown"||t=="warm_or_hot"||b=="warm_or_hot"?
            "unknown":t==b?"same":"different";
        const auto label=[](const std::string& state){return state=="cold"?"冷启动":state=="hot"?"热启动（按点位口径）":
            state=="warm"?"温启动":state=="prelaunch"?"温启动（预启动）":state=="warm_or_hot"?"温热无法区分":"无法判定";};
        std::string message=status=="same"?std::string("启动状态一致：均为")+label(t)+"。":
            std::string("启动状态")+(status=="different"?"不同":"待核对")+"：目标"+label(t)+"，基线"+label(b)+"。";
        if(status=="different")message+="启动条件存在差异，不能将丢帧差异全部直接归为版本性能退化。";
        if(entry.second.conflicts)message+="启动记录冲突 "+std::to_string(entry.second.conflicts)+
            " 次，已保留首条记录，按去重后的状态多数判定，平票取首条。";
        const bool harmony=std::any_of(entry.second.executions.begin(),entry.second.executions.end(),
            [](const auto& record){return str(record,"platform")=="harmony";});
        result.emplace_back(O{{"app_name",std::get<0>(entry.first)},{"test_scene_name",std::get<1>(entry.first)},
            {"atom_scene_operation",std::get<2>(entry.first)},{"status",status},{"counts",std::move(sides)},
            {"text",message},{"executions",std::move(entry.second.executions)},
            {"conflict_count",entry.second.conflicts},{"basis",harmony?"native_startup_state_evidence":"bindApplication_marker_convention"}});
    }
    return O{{"schema","operation-startup-state-comparison/1"},{"rows",std::move(result)}};
}

namespace {
const V* descriptor(const SourceSet& sources,std::size_t index) {
    return index<sources.entries.size()?&sources.entries[index].descriptor:nullptr;
}
std::string source_id(const SourceSet& sources,std::size_t index) {
    const auto* row=descriptor(sources,index);
    return row?first_string(*row,{"source_id","id","trace_id"}):std::string();
}
std::string source_side(const SourceSet& sources,std::size_t index) {
    const auto* row=descriptor(sources,index);
    return row?first_string(*row,{"side","role"}):std::string();
}
std::string directory_key(std::string path) {
    std::replace(path.begin(),path.end(),'\\','/');
    return path.empty()?path:std::filesystem::u8path(path).lexically_normal().generic_u8string();
}
std::optional<std::int64_t> normalized_bound_ns(const V& row,const V* source,
        const char* field) {
    if(str(row,"catalog_origin")=="trace_scenarios/1") {
        auto bound=int_at(row,std::string(field)=="start_us"?"start_ns":"end_ns");
        if(bound)*bound=perfsage::microsecond_ns(*bound);
        return bound;
    }
    const auto* raw=get(row,field);if(!raw)return std::nullopt;
    const auto* integer=std::get_if<std::int64_t>(&raw->data);
    const auto value=number(raw);if(!value)return std::nullopt;
    std::optional<std::int64_t> whole;
    if(!integer&&std::trunc(*value)==*value&&
       *value<=static_cast<double>((std::numeric_limits<std::int64_t>::max)()/1000)&&
       *value>=static_cast<double>((std::numeric_limits<std::int64_t>::min)()/1000)) {
        whole=static_cast<std::int64_t>(*value);integer=&*whole;
    }
    auto domain=first_string(row,{"time_domain","clock_domain"});
    if(domain.empty())domain=*value>=946684800000000.0?"unix":"trace";
    std::int64_t exact=0;
    if(integer) {
        if(*integer>(std::numeric_limits<std::int64_t>::max)()/1000||
           *integer<(std::numeric_limits<std::int64_t>::min)()/1000)return std::nullopt;
        exact=*integer*1000;
    }
    long double ns=integer?static_cast<long double>(exact):static_cast<long double>(*value)*1000.0L;
    if(domain=="unix") {
        const auto* alignment=source?get(*source,"clock_alignment"):nullptr;
        if(!alignment||str(*alignment,"status")!="aligned")return std::nullopt;
        const auto uncertainty=int_at(*alignment,"uncertainty_ns");
        const auto offset=int_at(*alignment,"offset_ns");
        if(!uncertainty||*uncertainty<0||!offset)return std::nullopt;
        const std::string bound_name(field);
        const bool end_bound=bound_name=="end_us"||bound_name=="end_time_us"||bound_name=="operation_end_us";
        if(integer) {
            if((*offset>0&&exact<(std::numeric_limits<std::int64_t>::min)()+*offset)||
               (*offset<0&&exact>(std::numeric_limits<std::int64_t>::max)()+*offset))return std::nullopt;
            exact-=*offset;
            if(end_bound) {
                if(exact<(std::numeric_limits<std::int64_t>::min)()+*uncertainty)return std::nullopt;
                exact-=*uncertainty;
            }
            return exact;
        }
        ns-=static_cast<long double>(*offset);
        if(end_bound)ns-=static_cast<long double>(*uncertainty);
    } else if(!domain.empty()&&domain!="trace") {
        return std::nullopt;
    }
    if(integer)return exact;
    if(!std::isfinite(ns)||ns<static_cast<long double>(std::numeric_limits<std::int64_t>::min())||
       ns>static_cast<long double>(std::numeric_limits<std::int64_t>::max()))return std::nullopt;
    return static_cast<std::int64_t>(ns/1000)*1000;
}
std::string scope_value(const V& row,std::initializer_list<const char*> keys) {
    for(const auto* key:keys) {
        const auto value=scalar_key(get(row,key));
        if(!value.empty())return value;
    }
    return {};
}
V operation_scope(const V& row) {
    if(const auto* scope=get(row,"scope");scope&&object(scope))return *scope;
    O result;
    for(const auto* key:{"application","application_name","app_name","test_case",
        "test_case_name","test_scene_name","test_case_execution_id","execution_id",
        "test_scene_trial_id","operation_id","operation_index","operation_ordinal",
        "operation_name","atom_scene_operation","operation_type","operation_start_us","operation_end_us","start_us","end_us",
        "start_time_us","end_time_us","time_domain","operation_window_basis"})
        if(has(row,key))result[key]=copy(get(row,key));
    return V(std::move(result));
}
V enrich_operation_scope(V scope,const V* record,const V* source) {
    if(!object(&scope))scope=V::object();
    auto fill=[&](const char* key,std::initializer_list<const char*> aliases) {
        if(has(scope,key))return;
        for(const auto* alias:aliases)if(record&&has(*record,alias)) {
            scope[key]=copy(get(*record,alias));return;
        }
        for(const auto* alias:aliases)if(source&&has(*source,alias)) {
            scope[key]=copy(get(*source,alias));return;
        }
    };
    fill("application",{"application","application_name","app_name"});
    fill("test_case_name",{"test_case_name","test_case","test_scene_name"});
    fill("test_case_execution_id",{"test_case_execution_id","execution_id","execution","test_scene_trial_id"});
    fill("operation_id",{"operation_id"});
    fill("operation_index",{"operation_index","operation_ordinal"});
    fill("operation_name",{"operation_name","atom_scene_operation","operation"});
    for(const auto* field:{"operation_name","atom_scene_operation","operation"})
        if(auto* label=get(scope,field);label&&std::holds_alternative<std::string>(label->data))
            *label=normalized_operation_name(label->text());
    return scope;
}
}

std::string operation_identity(const V& scope,const std::string& side,bool for_matching) {
    O identity;
    (void)side; // Side describes a population; it is not operation identity.
    identity["application"]=scope_value(scope,{"application","application_name","app_name"});
    identity["test_case_name"]=scope_value(scope,{"test_case_name","test_case","test_scene_name"});
    identity["test_case_execution_id"]=scope_value(scope,{"test_case_execution_id","execution_id","execution","test_scene_trial_id"});
    identity["operation_id"]=scope_value(scope,{"operation_id"});
    identity["operation_index"]=scope_value(scope,{"operation_index","operation_ordinal"});
    const auto label=scope_value(scope,{"operation_name","atom_scene_operation","operation"});
    identity["operation_name"]=for_matching?operation_action_name(label):normalized_operation_name(label);
    const auto case_name=string(&identity["test_case_name"]);
    const auto execution=string(&identity["test_case_execution_id"]);
    const auto name=string(&identity["operation_name"]);
    const auto index=string(&identity["operation_index"]);
    if(case_name.empty()||execution.empty()||(name.empty()&&index.empty()))return {};
    // With complete business coordinates, provider record IDs are provenance,
    // not a new grouping dimension. The Python operation_key oracle and the
    // production contract both match case/execution/index/name across captures.
    // Keep the explicit ID for the pre-existing incomplete-identity route.
    if(for_matching&&!name.empty()) {
        identity.erase("operation_index");
        identity.erase("operation_id");
    } else if(!name.empty()&&!index.empty())identity.erase("operation_id");
    return identity_fields(V(std::move(identity))).json();
}

std::string startup_identity(const V& observation) {
    O identity;
    const auto& payload=metric_payload(observation);
    const auto* window=get(observation,"window");
    for(const auto* key:{"application_name","test_case_name","execution_id",
        "case_execution_id","test_case_execution_id","operation_name","operation_ordinal",
        "sample_id","startup_type"}) {
        if(has(payload,key))identity[key]=copy(get(payload,key));
        else if(const auto* scope=get(observation,"scope");scope&&has(*scope,key))
            identity[key]=copy(get(*scope,key));
        else if(window&&has(*window,key))identity[key]=copy(get(*window,key));
    }
    return identity_fields(V(std::move(identity))).json();
}

// Resolve once while the complete catalogue is live. Detailed frame windows
// need only the resolved intervals, never another read of the marker events.
V resolve_scenario_operations(const SourceSet& sources,V& input,const ControlView& control) {
    const auto& entries=sources.entries;
    const auto& original=input.at("local_scopes").items();
    std::map<std::string,std::vector<const V*>> saved_windows;
    for(const auto& row:original) {
        const auto basis=str(row,"operation_window_basis");
        if((basis=="stepinfo_to_first_start"||basis=="next_start")&&str(row,"time_domain")=="trace")
            saved_windows[str(row,"source_id")].push_back(&row);
    }
    if(saved_windows.empty()&&std::none_of(entries.begin(),entries.end(),[](const auto& e){
        return e.store&&!e.store->metadata.at("scenario_markers").null();
    }))return {};
    using Group=std::vector<std::size_t>;
    std::map<std::pair<std::string,std::string>,Group> groups;
    for(std::size_t i=0;i<entries.size();++i)if(entries[i].store)
        groups[{source_side(sources,i),physical_execution_identity(entries[i].descriptor,V::object())}].push_back(i);
    std::set<std::size_t> replaced,bound;
    std::set<std::size_t> marker_sources;
    const auto owns_step=[&](std::size_t i,const V& row) {
        const auto& desc=entries[i].descriptor;
        return str(row,"side")==source_side(sources,i)&&
            (!has(row,"source_id")||str(row,"source_id")==source_id(sources,i))&&
            str(row,"test_case_name")==str(desc,"test_case_name")&&
            str(row,"test_case_execution_id")==str(desc,"test_case_execution_id")&&
            (!has(row,"data_directory")||!has(desc,"data_directory")||
             directory_key(str(row,"data_directory"))==directory_key(str(desc,"data_directory")));
    };
    A scopes,incomplete,conflicts;
    for(auto& [key,members]:groups) {
        // A matching marker pair can span captures without wall-clock anchors.
        // Establish the span before partitioning, including marker-free files.
        std::stable_sort(members.begin(),members.end(),[&](auto a,auto b){
            return entries[a].store->first<entries[b].store->first;
        });
        std::map<I,std::pair<std::size_t,const V*>> events;
        for(auto i:members)
            if(const auto* points=array(get(entries[i].store->metadata,"scenario_markers")))
                for(const auto& point:*points)events.emplace(point.at("timestamp_ns").integer(),std::make_pair(i,&point));
        std::map<std::size_t,I> bridges;
        auto start=events.end();
        for(auto it=events.begin();it!=events.end();++it) {
            const auto& [i,point]=it->second;
            if(str(*point,"type")=="start"){start=it;continue;}
            if(start==events.end())continue;
            const auto& [owner,opening]=start->second;
            if(str(*opening,"marker_identity")!=str(*point,"marker_identity")||
               normalized_operation_name(str(*opening,"operation_name"))!=normalized_operation_name(str(*point,"operation_name")))continue;
            if(owner!=i)bridges[owner]=it->first;
            start=events.end();
        }
        // Capture names resolve to seconds. Allow a one-second separation
        // between offset intervals locally, without changing event timestamps.
        std::vector<Group> domains;
        I low=0,high=0,bridge_end=-1;
        bool aligned=false;
        for(auto i:members) {
            const auto& clock=entries[i].descriptor.at("clock_alignment");
            const bool known=str(clock,"status")=="aligned";
            const I offset=clock.at("offset_ns").integer();
            const I upper=offset+clock.at("uncertainty_ns").integer();
            const bool compatible=aligned&&known&&
                static_cast<long double>(std::max(low,offset))-std::min(high,upper)<=1000000000;
            if(domains.empty()||(!compatible&&entries[i].store->first>bridge_end))
                domains.emplace_back();
            domains.back().push_back(i);
            if(known) {
                low=compatible?std::max(low,offset):offset;
                high=compatible?std::min(high,upper):upper;
            }
            aligned=known;
            if(auto span=bridges.find(i);span!=bridges.end())bridge_end=std::max(bridge_end,span->second);
        }
        for(const auto& domain:domains) {
            check_cancelled(control);
            std::map<I,V> starts;
            std::multimap<I,V> ends;
            std::vector<std::pair<I,I>> observed;
            for(auto i:domain) {
                const auto& store=*entries[i].store;
                observed.emplace_back(store.first,store.last);
                const auto* points=array(get(store.metadata,"scenario_markers"));
                if(!points)continue;
                for(auto point:*points) {
                    point["source_id"]=source_id(sources,i);
                    const I t=point.at("timestamp_ns").integer();
                    if(str(point,"type")=="start")starts.emplace(t,std::move(point));
                    else ends.emplace(t,std::move(point));
                }
            }
            // Establish the operation once on this execution's clock. Each
            // overlapping Trace keeps its own source and the full interval.
            const auto publish_window=[&](const V& row,I begin,I end,const std::set<std::size_t>& present) {
                for(auto i:domain) {
                    const auto& entry=entries[i];
                    if(present.count(i)||entry.store->last<begin||entry.store->first>=end)continue;
                    scopes.push_back(row);
                    auto& part=scopes.back();
                    part["source_id"]=source_id(sources,i);
                    if(has(entry.descriptor,"data_directory"))part["data_directory"]=entry.descriptor.at("data_directory");
                }
            };
            if(starts.empty()) {
                // A saved effective catalogue can predate cross-capture
                // binding. Complete its absolute windows without re-timing them.
                if(domain.size()<2||saved_windows.empty())continue;
                using Window=std::tuple<std::string,std::string,I,I>;
                std::map<Window,std::pair<const V*,std::set<std::size_t>>> covered;
                for(auto i:domain) {
                    const auto it=saved_windows.find(source_id(sources,i));
                    if(it==saved_windows.end())continue;
                    for(const auto* row:it->second) {
                        if(!owns_step(i,*row))continue;
                        const auto begin=normalized_bound_ns(*row,&entries[i].descriptor,"start_us");
                        const auto end=normalized_bound_ns(*row,&entries[i].descriptor,"end_us");
                        if(!begin||!end||!valid_range(*begin,*end))continue;
                        auto& known=covered[{operation_identity(*row,key.first),scalar_key(get(*row,"operation_type")),*begin,*end}];
                        known.first=row;
                        known.second.insert(i);
                    }
                }
                for(const auto& [window,known]:covered)
                    publish_window(*known.first,std::get<2>(window),std::get<3>(window),known.second);
                continue;
            }
            marker_sources.insert(domain.begin(),domain.end());
            std::sort(observed.begin(),observed.end());
            struct Step {std::size_t index;std::string name,action;std::optional<I> start,end;};
            std::vector<Step> steps;
            for(std::size_t n=0;n<original.size();++n) {
                const auto& row=original[n];
                if(str(row,"side")!=key.first||str(row,"operation_name").empty())continue;
                for(auto i:domain) {
                    if(!owns_step(i,row))continue;
                    const auto& desc=entries[i].descriptor;
                    replaced.insert(n);
                    const auto label=normalized_operation_name(str(row,"operation_name"));
                    steps.push_back({n,label,operation_action_name(label),
                        normalized_bound_ns(row,&desc,"start_us"),normalized_bound_ns(row,&desc,"end_us")});
                    break;
                }
            }
            I ordinal=0;
            // One capture must witness the active step at its own start.
            // Earlier files can start before the step and still contain it.
            const I first_start=starts.begin()->first;
            std::set<const V*> published;
            std::map<std::string,std::size_t> label_counts,action_counts;
            for(const auto& [stamp,point]:starts) {
                const auto label=normalized_operation_name(str(point,"operation_name"));
                ++label_counts[label];++action_counts[operation_action_name(label)];
            }
            for(auto i:domain) {
                const auto& entry=entries[i];
                const I first=entry.store->first;
                if(first>=first_start)continue;
                const V* active=nullptr;
                std::size_t active_index=0;
                I begin=0;
                for(auto n:replaced) {
                    const auto& row=original[n];
                    if(!owns_step(i,row))continue;
                    const auto a=normalized_bound_ns(row,&entry.descriptor,"start_us");
                    const auto b=normalized_bound_ns(row,&entry.descriptor,"end_us");
                    if(!a||!b||*a>first||*b<=first)continue;
                    if(active){active=nullptr;break;}
                    active=&row;active_index=n;begin=*a;
                }
                if(!active||!published.insert(active).second)continue;
                bound.insert(active_index);
                V row=*active;
                row["source_id"]=source_id(sources,i);
                row["catalog_origin"]="trace_scenarios/1";
                row["operation_window_basis"]="stepinfo_to_first_start";
                row["marker_evidence"]=O{{"next_start",starts.begin()->second},{"step",*active}};
                row["time_domain"]="trace";
                row["start_ns"]=begin;row["end_ns"]=first_start;
                row["start_us"]=begin/1000.0;row["end_us"]=first_start/1000.0;
                ordinal=std::max(ordinal,int_at(row,"operation_index").value_or(1));
                publish_window(row,begin,first_start,{});
            }
            for(auto it=starts.begin();it!=starts.end();++it) {
                check_cancelled(control);
                const auto& [begin,point]=*it;
                const auto name=normalized_operation_name(str(point,"operation_name"));
                const auto action=operation_action_name(name);
                const auto next=std::next(it);
                ++ordinal;
                V proof=O{{"start",point}};
                std::optional<I> finish;
                if(next!=starts.end()) {
                    finish=next->first;
                    proof["next_start"]=next->second;
                }
                for(auto e=ends.upper_bound(begin);e!=ends.end()&&(!finish||e->first<=*finish);++e) {
                    if(str(e->second,"marker_identity")!=str(point,"marker_identity")||
                       normalized_operation_name(str(e->second,"operation_name"))!=name)continue;
                    proof["end"]=e->second;
                    if(!finish)finish=e->first;
                    break;
                }
                std::set<I> fallback;
                const Step* matched=nullptr;
                int best=-1;
                for(const auto& candidate:steps) {
                    const auto& [n,step_name,step_action,a,b]=candidate;
                    const auto& step=original[n];
                    if(a&&b&&*a>=begin&&finish&&*a<*finish&&(*a!=begin||*b!=*finish||step_name!=name))
                        conflicts.emplace_back(O{{"start",point},{"step",step}});
                    if(step_action!=action)continue;
                    const bool contains=a&&b&&*a<=begin&&begin<*b;
                    if(!finish&&step_name==name&&contains)fallback.insert(*b);
                    // A capture prefix can be the same step as the first Start.
                    if(published.count(&step)&&!(it==starts.begin()&&contains&&step_name==name))continue;
                    // Never infer a repeated action's occurrence from marker order.
                    if(!contains&&(step_name==name?label_counts.at(name):action_counts.at(action))>1)continue;
                    const int rank=2*(step_name==name)+contains;
                    if(rank>best){matched=&candidate;best=rank;}
                    else if(rank==best)matched=nullptr;
                }
                if(!finish&&fallback.size()==1) {
                    finish=*fallback.begin();
                    proof["stepinfo_end_ns"]=*finish;
                }
                if(!finish){incomplete.push_back(point);continue;}
                if(matched) {
                    const auto& step=original[matched->index];
                    bound.insert(matched->index);
                    published.insert(&step);
                    ordinal=int_at(step,"operation_index").value_or(ordinal);
                    proof["step"]=step;
                }
                I covered=begin;
                for(const auto& [a,b]:observed) {
                    if(a>covered)break;
                    covered=std::max(covered,b);
                }
                proof["capture_gap"]=I(covered<*finish);
                for(auto i:domain) {
                    const auto& entry=entries[i];
                    if(entry.store->last<begin||entry.store->first>=*finish)continue;
                    const auto& desc=entry.descriptor;
                    O row{{"catalog_origin","trace_scenarios/1"},{"side",key.first},{"source_id",source_id(sources,i)},
                        {"test_case_name",str(desc,"test_case_name")},{"test_case_execution_id",str(desc,"test_case_execution_id")},
                        {"operation_index",ordinal},{"operation_name",matched?matched->name:name},{"time_domain","trace"},
                        {"start_ns",begin},{"end_ns",*finish},{"start_us",begin%1000?V(begin/1000.0):V(begin/1000)},
                        {"end_us",*finish%1000?V(*finish/1000.0):V(*finish/1000)},
                        {"operation_window_basis",next!=starts.end()?"next_start":fallback.size()==1?"stepinfo_end":"marker_end"},
                        {"marker_evidence",proof}};
                    if(has(desc,"data_directory"))row["data_directory"]=desc.at("data_directory");
                    scopes.emplace_back(std::move(row));
                }
            }
        }
    }
    if(scopes.empty()&&incomplete.empty())return {};
    // A directory StepInfo can also own an unaligned capture with no Start.
    // Preserve that capture's original scopes without binding them a second time.
    for(auto n:replaced) {
        const auto& row=original[n];
        if(has(row,"source_id"))continue;
        for(std::size_t i=0;i<entries.size();++i) {
            if(marker_sources.count(i)||!owns_step(i,row))continue;
            scopes.push_back(row);
            scopes.back()["source_id"]=source_id(sources,i);
            bound.insert(n);
        }
    }
    A effective,removed,unbound;
    for(std::size_t i=0;i<original.size();++i) {
        if(!replaced.count(i)){effective.push_back(original[i]);continue;}
        removed.emplace_back(I(i));
        if(!bound.count(i)){
            unbound.emplace_back(I(i));
            effective.push_back(original[i]);
            effective.back()["operation_window_basis"]="stepinfo_unbound";
        }
    }
    effective.insert(effective.end(),scopes.begin(),scopes.end());
    input["local_scopes"]=std::move(effective);
    return O{{"scopes",std::move(scopes)},{"removed",std::move(removed)},{"unbound",std::move(unbound)},
             {"incomplete",std::move(incomplete)},{"conflicts",std::move(conflicts)}};
}

OperationBindings bind_jank_operations(const SourceSet& sources,const ScopePlan& plan,
        const V& comparison_input,const ControlView& control,bool bind_frames,
        const std::vector<std::size_t>* frame_subset,
        const std::vector<FrameThresholdSample>* threshold_samples) {
    check_cancelled(control);
    OperationBindings result;
    const V* manifest=get(comparison_input,"manifest");
    const V* raw_scopes=get(comparison_input,"local_scopes");
    if(!array(raw_scopes)&&manifest)raw_scopes=get(*manifest,"local_scopes");
    if(!array(raw_scopes))raw_scopes=get(comparison_input,"operations");
    const auto* operations=array(raw_scopes);
    ProgressItems progress(control.execution_progress,"operation_sources","sources",sources.entries.size());
    std::map<std::string,std::size_t> source_index;
    using CaseKey=std::tuple<std::string,std::string,std::string>;
    std::map<CaseKey,std::vector<std::size_t>> by_case;
    std::map<std::pair<std::string,std::string>,std::vector<std::size_t>> by_directory,by_locator;
    for(std::size_t i=0;i<sources.entries.size();++i) {
        ProgressItems::Item completed(progress,i+1);
        const auto id=source_id(sources,i);
        if(!id.empty())source_index.emplace(id,i);
        const auto& desc=sources.entries.at(i).descriptor;
        const auto side=source_side(sources,i);
        const auto name=first_string(desc,{"test_case_name","test_case","test_scene_name"});
        const auto execution=first_string(desc,{"test_case_execution_id","execution_id","execution"});
        if(!name.empty()&&!execution.empty())by_case[{side,name,execution}].push_back(i);
        const auto directory=directory_key(first_string(desc,{"data_directory","case_directory"}));
        if(!directory.empty())by_directory[{side,directory}].push_back(i);
        const auto path=first_string(desc,{"path"});
        for(const auto& locator:std::set<std::string>{id,path,std::filesystem::u8path(path).filename().u8string()})
            if(!locator.empty())by_locator[{side,locator}].push_back(i);
    }
    // Exact duplicates collapse, but conflicting operation types remain
    // separate candidates so equal windows retain the oracle ambiguity.
    // This is catalog-record identity, not cross-version business identity.
    std::set<std::string> seen;
    progress.reset("operation_catalog","operations",operations?operations->size():0);
    if(operations)for(std::size_t i=0;i<operations->size();++i) {
        ProgressItems::Item completed(progress,i+1);
        if((i&255u)==0)check_cancelled(control);
        const auto& raw=(*operations)[i];
        if(!object(&raw))continue;
        const auto raw_scope=operation_scope(raw);
        auto sid=first_string(raw,{"source_id"});
        if(sid.empty())sid=first_string(raw_scope,{"source_id"});
        auto requested_side=first_string(raw,{"side","role"});
        if(requested_side.empty())requested_side=first_string(raw_scope,{"side","role"});
        const auto case_name=scope_value(raw_scope,{"test_case_name","test_case","test_scene_name"});
        const auto execution=scope_value(raw_scope,{"test_case_execution_id","execution_id","execution"});
        const auto directory=directory_key(first_string(raw,{"data_directory"}));
        std::vector<std::size_t> candidates;
        if(!truthy(get(raw,"_unresolved_source"))) {
            if(!sid.empty()) {
                if(const auto found=source_index.find(sid);found!=source_index.end())candidates.push_back(found->second);
            } else {
                if(!case_name.empty()&&!execution.empty()) {
                    const auto found=by_case.find({requested_side,case_name,execution});
                    if(found!=by_case.end())candidates=found->second;
                }
                if(!directory.empty()) {
                    const auto found=by_directory.find({requested_side,directory});
                    if(found!=by_directory.end())candidates.insert(candidates.end(),found->second.begin(),found->second.end());
                } else if(candidates.empty()) {
                    const auto locator=first_string(raw,{"trace_path","trace_id"});
                    const auto found=by_locator.find({requested_side,locator});
                    if(found!=by_locator.end())candidates=found->second;
                }
            }
        }
        candidates.erase(std::remove_if(candidates.begin(),candidates.end(),[&](auto index) {
            const auto& desc=sources.entries.at(index).descriptor;
            if(!requested_side.empty()&&requested_side!=source_side(sources,index))return true;
            const auto source_case=first_string(desc,{"test_case_name","test_case","test_scene_name"});
            const auto source_execution=first_string(desc,{"test_case_execution_id","execution_id","execution"});
            if(truthy(get(desc,"business_identity_required"))&&(source_case.empty()||source_execution.empty()))return true;
            if(!source_case.empty()&&!source_execution.empty()&&
               (case_name!=source_case||execution!=source_execution))return true;
            const auto source_directory=directory_key(first_string(desc,{"data_directory","case_directory"}));
            return !directory.empty()&&!source_directory.empty()&&directory!=source_directory;
        }),candidates.end());
        std::sort(candidates.begin(),candidates.end());
        candidates.erase(std::unique(candidates.begin(),candidates.end()),candidates.end());
        // A directory operation catalog belongs to every qualified Trace in
        // that execution. Normalize its Unix bounds independently per source;
        // multiple captures are not ambiguous alternative source identities.
        if(candidates.empty())candidates.push_back(sources.entries.size());
        for(const auto candidate:candidates) {
        const std::optional<std::size_t> index=candidate<sources.entries.size()?std::optional<std::size_t>(candidate):std::nullopt;
        auto scope=raw_scope;
        auto side=first_string(raw,{"side","role"});
        if(side.empty())side=first_string(scope,{"side","role"});
        if(side.empty()&&index)side=source_side(sources,*index);
        scope=enrich_operation_scope(std::move(scope),&raw,index?descriptor(sources,*index):nullptr);
        const auto source=index?source_id(sources,*index):sid;
        auto identity=operation_identity(scope,side);
        if(identity.empty())identity="unresolved:"+source+":"+std::to_string(i);
        if(str(scope,"operation_window_basis")=="stepinfo_unbound") {
            result.operations.push_back(OperationRecord{index.value_or(sources.entries.size()),source,side,identity,
                scope,std::nullopt,std::nullopt,"stepinfo_unbound"});
            continue;
        }
        auto start=normalized_bound_ns(raw,index?descriptor(sources,*index):nullptr,"start_us");
        if(!start)start=normalized_bound_ns(scope,index?descriptor(sources,*index):nullptr,"start_us");
        auto end=normalized_bound_ns(raw,index?descriptor(sources,*index):nullptr,"end_us");
        if(!end)end=normalized_bound_ns(scope,index?descriptor(sources,*index):nullptr,"end_us");
        if(!start) {
            auto alt=normalized_bound_ns(raw,index?descriptor(sources,*index):nullptr,"start_time_us");
            if(!alt)alt=normalized_bound_ns(scope,index?descriptor(sources,*index):nullptr,"start_time_us");
            if(alt) {
                // start_time_us/end_time_us are accepted only as an explicit
                // pair from callers that use the startup interval schema.
                auto alt_end=normalized_bound_ns(raw,index?descriptor(sources,*index):nullptr,"end_time_us");
                if(!alt_end)alt_end=normalized_bound_ns(scope,index?descriptor(sources,*index):nullptr,"end_time_us");
                if(alt_end) {const auto key=source+":"+side+":"+identity+":"+std::to_string(*alt)+":"+std::to_string(*alt_end)+":"+scalar_key(get(scope,"operation_type"));
                    if(!seen.insert(key).second)continue;
                    result.operations.push_back(OperationRecord{index.value_or(sources.entries.size()),source,side,identity,scope,*alt,*alt_end,
                        !index?"source_unresolved":valid_range(*alt,*alt_end)?"observed":"invalid_interval"});
                    continue;}
            }
        }
        const auto dedupe=source+":"+side+":"+identity+":"+(start?std::to_string(*start):"?")+":"+(end?std::to_string(*end):"?")+":"+scalar_key(get(scope,"operation_type"));
        if(!seen.insert(dedupe).second)continue;
        auto status="observed";
        if(!index)status="source_unresolved";
        else if(!start||!end)status="clock_or_bounds_unavailable";
        else if(!valid_range(*start,*end))status="invalid_interval";
        result.operations.push_back(OperationRecord{index.value_or(sources.entries.size()),source,side,
            identity,scope,start,end,status});
        }
    }

    // Scope annotations already frozen on selected observations remain usable
    // as operation metadata when the local tool supplied no catalog row.
    progress.reset("operation_scope_annotations","scopes",plan.scopes.size());
    std::size_t annotated=0;
    for(const auto& selected:plan.scopes) {
        ProgressItems::Item completed(progress,++annotated);
        check_cancelled(control);
        const auto& observation=selected.observation;
        const auto* nested=get(observation,"scope");
        if(!nested||!object(nested))continue;
        const auto name=scope_value(*nested,{"operation_name","atom_scene_operation","operation"});
        if(name.empty())continue;
        auto scope=enrich_operation_scope(*nested,&observation,descriptor(sources,selected.source_index));
        const auto sid=observation_source_id(observation);
        auto index=source_index.find(sid);
        if(index==source_index.end())continue;
        const auto selected_side=observation_side(observation).empty()?source_side(sources,index->second):observation_side(observation);
        const auto op_id=operation_identity(scope,selected_side);
        if(op_id.empty())continue;
        const auto start_field=has(scope,"operation_start_us")?"operation_start_us":
            has(scope,"start_us")?"start_us":"start_time_us";
        const auto end_field=has(scope,"operation_end_us")?"operation_end_us":
            has(scope,"end_us")?"end_us":"end_time_us";
        const auto start=normalized_bound_ns(scope,descriptor(sources,index->second),start_field);
        const auto end=normalized_bound_ns(scope,descriptor(sources,index->second),end_field);
        const auto existing_prefix=sid+":"+selected_side+":"+op_id+":";
        const auto existing=seen.lower_bound(existing_prefix);
        if(existing!=seen.end()&&existing->rfind(existing_prefix,0)==0)continue;
        const auto dedupe=existing_prefix+(start?std::to_string(*start):"?")+":"+(end?std::to_string(*end):"?");
        if(seen.insert(dedupe).second)
            result.operations.push_back(OperationRecord{index->second,sid,selected_side,
                op_id,scope,start,end,
                (start&&end&&valid_range(*start,*end))?"observed":start&&end?"invalid_interval":"clock_or_bounds_unavailable"});
    }

    // Report coordinates are on the Trace clock, even when input bounds were
    // Unix microseconds. Keep exact ns in OperationRecord for all computation.
    for(auto& operation:result.operations)if(operation.start_ns&&operation.end_ns) {
        operation.scope["operation_start_us"]=*operation.start_ns/1000;
        operation.scope["operation_end_us"]=*operation.end_ns/1000+(*operation.end_ns%1000!=0);
    }
    progress.reset("operation_sort","operations",result.operations.size());
    std::stable_sort(result.operations.begin(),result.operations.end(),[](const auto& left,const auto& right) {
        const auto left_key=std::make_tuple(left.source_index,
            left.start_ns.value_or((std::numeric_limits<std::int64_t>::max)()),
            left.end_ns.value_or((std::numeric_limits<std::int64_t>::max)()),left.identity);
        const auto right_key=std::make_tuple(right.source_index,
            right.start_ns.value_or((std::numeric_limits<std::int64_t>::max)()),
            right.end_ns.value_or((std::numeric_limits<std::int64_t>::max)()),right.identity);
        return left_key<right_key;
    });

    progress.advance(result.operations.size());
    if(!bind_frames)return result; // Startup facts need the catalogue, not another frame assignment.
    const auto frame_count=threshold_samples?threshold_samples->size():(plan.frames?plan.frames->rows.size():0);
    const auto frame_at=[&](std::size_t i)->const FrameDirectoryRow& {
        return threshold_samples?(*threshold_samples)[i].frame:plan.frames->rows[i];
    };
    progress.reset("frame_sort","frames",frame_count);
    std::vector<std::size_t> frame_order;
    // Comparison needs normal frames in the same operation as controls and
    // baseline candidates. Binding intervals does not request frame details.
    const bool has_operation=std::any_of(result.operations.begin(),result.operations.end(),[](const auto& operation) {
        return operation.status=="observed";
    });
    const bool comparison=has_operation&&std::any_of(sources.entries.begin(),sources.entries.end(),[](const auto& source) {
        return first_string(source.descriptor,{"side","role"})=="baseline";
    });
    if(comparison) {
        // Normalize declarations only for comparison. The original application,
        // ordinal and action survive in each side's operation catalogue.
        const auto action=[](const V& scope) {
            return std::make_tuple(scope_value(scope,{"test_case_name","test_case","test_scene_name"}),
                scope_value(scope,{"test_case_execution_id","execution_id","execution","test_scene_trial_id"}),
                operation_action_name(scope_value(scope,{"operation_name","atom_scene_operation","operation"})));
        };
        std::map<decltype(action(result.operations.front().scope)),facts::PackageIndex> declared;
        for(const auto& op:result.operations) {
            const auto app=scope_value(op.scope,{"application","application_name","app_name"});
            if(app.size()>facts::package_comm_length)declared[action(op.scope)].add(app);
        }
        for(auto& op:result.operations) {
            const auto app=scope_value(op.scope,{"application","application_name","app_name"});
            if(app.size()==facts::package_comm_length&&!declared.empty()) {
                const auto found=declared.find(action(op.scope));
                if(found!=declared.end()) {
                    const auto full=found->second.resolve(app);
                    if(facts::matches_package_comm_suffix(app,full)) {
                        auto scope=op.scope;
                        scope["application"]=full;
                        op.match_identity=operation_identity(scope,op.side,true);
                    }
                }
            }
            if(op.match_identity.empty())op.match_identity=operation_identity(op.scope,op.side,true);
            if(op.match_identity.empty())op.match_identity=op.identity;
        }
    }
    if(frame_subset)frame_order=*frame_subset;
    else for(std::size_t i=0;i<frame_count;++i)
        if(threshold_samples||comparison||frame_at(i).detection_state>0)frame_order.push_back(i);
    std::vector<std::pair<std::size_t,FrameDirectoryRow>> radar_scopes;
    // The single-version threshold subset can omit normal frames. Count them
    // only for sources with suspect producers, without requesting details.
    const auto selected_count=frame_order.size();
    std::vector<bool> count_only;
    if(has_operation&&!comparison&&!threshold_samples&&selected_count<frame_count) {
        std::set<std::size_t> affected;
        for(const auto index:frame_order) {
            const auto& frame=frame_at(index);
            if(frame.detection_state>0&&frame.application_main&&
               (frame.application_code<0||!facts::package_label(plan.frames->applications[frame.application_code])||
                plan.frames->input_times[frame.source_index].count({frame.frame_platform,frame.tid})))
                affected.insert(frame.source_index);
        }
        if(!affected.empty()) {
            count_only.assign(frame_count,true);
            for(const auto index:frame_order)count_only[index]=false;
            for(std::size_t i=0;i<frame_count;++i) {
                if((i&4095u)==0)check_cancelled(control);
                if(count_only[i]&&affected.count(frame_at(i).source_index))frame_order.push_back(i);
            }
        }
    }
    if(!threshold_samples)for(std::size_t i=0;i<plan.scopes.size();++i) {
        const auto& scope=plan.scopes[i];
        if(!scope.radar_operation_frame||scope.radar_operation_frame->directory_row)continue;
        FrameDirectoryRow frame;
        frame.source_index=scope.source_index;frame.tid=scope.tid;
        frame.start_ns=scope.radar_operation_frame->start_ns;frame.detection_state=1;
        frame_order.push_back(frame_count+radar_scopes.size());
        radar_scopes.emplace_back(i,frame);
    }
    const auto binding_frame=[&](std::size_t i)->const FrameDirectoryRow& {
        return i<frame_count?frame_at(i):radar_scopes[i-frame_count].second;
    };
    const auto selected_frame_count=frame_order.size();
    std::stable_sort(frame_order.begin(),frame_order.end(),[&](auto left,auto right) {
        const auto& a=binding_frame(left);const auto& b=binding_frame(right);
        return std::tie(a.source_index,a.start_ns,a.end_ns,a.tid,a.frame_identity)<
               std::tie(b.source_index,b.start_ns,b.end_ns,b.tid,b.frame_identity);
    });
    progress.advance(frame_count);
    progress.reset("operation_index","operations",result.operations.size());
    std::vector<std::vector<std::size_t>> operations_by_source(sources.entries.size());
    std::vector<std::map<std::string,I>> operation_statuses(sources.entries.size());
    for(std::size_t op=0;op<result.operations.size();++op)
        if(result.operations[op].source_index<operations_by_source.size()) {
            ++operation_statuses[result.operations[op].source_index][result.operations[op].status];
            if(result.operations[op].status=="observed")operations_by_source[result.operations[op].source_index].push_back(op);
        }
    for(auto& rows:operations_by_source)std::stable_sort(rows.begin(),rows.end(),[&](auto left,auto right) {
        const auto& a=result.operations[left];const auto& b=result.operations[right];
        return std::tie(*a.start_ns,*a.end_ns,a.identity)<std::tie(*b.start_ns,*b.end_ns,b.identity);
    });
    progress.advance(result.operations.size());
    progress.reset("frame_operation_binding","frames",selected_frame_count);
    std::vector<std::size_t> active;
    std::string candidate_reason;
    std::size_t current_source=std::numeric_limits<std::size_t>::max(),next_operation=0;
    struct Producer {I frames=0;bool render=false;const FrameDirectoryRow* first=nullptr;};
    struct Population {I total=0;std::map<I,Producer> producers;};
    using Family=std::pair<std::size_t,std::uint8_t>;
    std::map<Family,Population> populations;
    for(std::size_t order_index=0;order_index<selected_frame_count;++order_index) {
        // Batch scalar updates on this hot loop; no Trace data is copied.
        if((order_index&511u)==0)progress.advance(order_index);
        if((order_index&511u)==0)check_cancelled(control);
        const auto frame_index=frame_order[order_index];
        const auto& frame=binding_frame(frame_index);
        const bool synthetic=frame_index>=frame_count;
        const auto index=synthetic?radar_scopes[frame_index-frame_count].first:frame_index;
        // Normal matching candidates need only an operation index, not result rows.
        auto& reasons=synthetic?result.radar_scope_reasons:result.frame_reasons;
        auto& reason=frame.detection_state>0?reasons[index]:candidate_reason;
        reason="no_unique_operation_scope";
        if(frame.source_index!=current_source) {
            current_source=frame.source_index;next_operation=0;active.clear();
        }
        if(frame.source_index>=operations_by_source.size())continue;
        const auto& source_operations=operations_by_source[frame.source_index];
        reason=source_operations.empty()?operation_statuses[frame.source_index].count("clock_or_bounds_unavailable")?
            "clock_anchor_unavailable":operations&& !operations->empty()?"operation_source_mismatch":"operation_catalog_empty":
            "frame_outside_operation_intervals";
        while(next_operation<source_operations.size()&&
              *result.operations[source_operations[next_operation]].start_ns<=frame.start_ns)
            active.push_back(source_operations[next_operation++]);
        active.erase(std::remove_if(active.begin(),active.end(),[&](auto op) {
            return *result.operations[op].end_ns<=frame.start_ns;
        }),active.end());
        std::size_t best_index=std::numeric_limits<std::size_t>::max();
        std::int64_t best_duration=std::numeric_limits<std::int64_t>::max();
        std::int64_t best_start=std::numeric_limits<std::int64_t>::min();
        bool ambiguous=false;
        for(const auto op:active) {
            const auto& operation=result.operations[op];
            // Active intervals contain frame.start_ns in [start,end).
            // Frame completion may extend beyond its owning operation.
            const auto duration=*operation.end_ns-*operation.start_ns;
            if(duration<best_duration||(duration==best_duration&&*operation.start_ns>best_start)) {
                best_index=op;best_duration=duration;best_start=*operation.start_ns;ambiguous=false;
            } else if(duration==best_duration&&*operation.start_ns==best_start&&
                    best_index!=std::numeric_limits<std::size_t>::max())ambiguous=true;
        }
        if(ambiguous)reason="ambiguous_operation";
        if(best_index==std::numeric_limits<std::size_t>::max()||ambiguous)continue;
        if(!synthetic&&!threshold_samples&&frame.frame_platform&&frame.application_main&&(!frame_subset||!comparison)) {
            auto& population=populations[{best_index,frame.frame_platform}];
            auto& producer=population.producers[frame.tid];
            ++population.total;++producer.frames;
            producer.render|=frame.linked_render;
            if(!producer.first)producer.first=&frame;
        }
        if(!synthetic&&!count_only.empty()&&count_only[index])continue;
        reason="matched";
        (synthetic?result.radar_scope_operations:result.frame_operation_keys)[index]=best_index;
    }

    // Other executions are corroboration only. Split captures from one run
    // cannot supply multiple votes or lend a frame to a different execution.
    using Series=std::tuple<std::string,std::string,std::string,std::string,std::string,std::uint8_t>;
    const auto series=[](const OperationRecord& op,std::uint8_t platform) {
        return Series{op.side,str(op.scope,"test_case_name"),str(op.scope,"operation_name"),
            scalar_key(get(op.scope,"operation_index")),str(op.scope,"application"),platform};
    };
    std::map<Series,std::set<std::string>> named_runs;
    std::map<std::tuple<std::size_t,std::uint8_t,I>,std::pair<std::string,std::string>> case_names;
    if(!threshold_samples)for(const auto& scope:plan.scopes) {
        if(scope.purpose!="jank")continue;
        const auto& metadata=metric_payload(scope.observation).at("scope");
        const auto& owner=metadata.at("frame_application");
        const auto source=str(owner,"name_source");
        if(source=="same_case_jank"||source=="baseline_case_jank")
            case_names[{scope.source_index,str(metadata,"platform")=="openharmony"?2:1,scope.tid}]={str(owner,"application"),source};
    }
    for(const auto& [family,population]:populations) {
        check_cancelled(control);
        auto& operation=result.operations[family.first];
        const auto expected=first_string(operation.scope,{"application","application_name","app_name"});
        const auto& inputs=plan.frames->input_times.at(operation.source_index);
        const auto received=[&,platform=family.second](I tid) {
            const auto found=inputs.find({platform,tid});
            if(found==inputs.end())return false;
            const auto event=std::lower_bound(found->second.begin(),found->second.end(),*operation.start_ns);
            return event!=found->second.end()&&*event<*operation.end_ns;
        };
        facts::PackageIndex packages;
        if(!facts::private_comm(expected))packages.add(expected);
        std::size_t recipients=0;
        bool named_peer=false;
        for(const auto& [tid,producer]:population.producers) {
            if(received(tid))++recipients;
            const auto code=producer.first->application_code;
            if(code>=0&&plan.frames->applications[code].size()>facts::package_comm_length)
                packages.add(plan.frames->applications[code]);
            if(code>=0&&!expected.empty()&&plan.frames->applications[code]==expected) {
                named_peer=true;
                if(producer.frames>=2*(population.total-producer.frames)&&facts::package_label(expected))
                    named_runs[series(operation,family.second)].insert(scalar_key(get(operation.scope,"test_case_execution_id")));
            }
        }
        for(const auto& [tid,producer]:population.producers) {
            const auto code=producer.first->application_code;
            auto name=code>=0?plan.frames->applications[code]:std::string();
            if(code<0) {
                const auto source=sources.acquire(operation.source_index);
                if(const auto* thread=source.store?source.store->thread_name(tid):nullptr)name=*thread;
            }
            if(family.second==1) {
                auto owner=window_owner(plan.frames->window_owners.at(operation.source_index),tid,
                    *operation.start_ns,*operation.end_ns,name);
                if(!owner.null()) {
                    operation.frame_owners[{family.second,tid}]=std::move(owner);
                    continue;
                }
            }
            const bool input=received(tid);
            // Input and drawing volume can resolve a missing name, never
            // reassign an observed package to the operation's declared app.
            // A colon is a process boundary, not a worker-name wildcard.
            // Resolve per main TID inside the same source, layer and operation.
            if(facts::private_comm(name)){
                const auto peer=packages.resolve(name);
                facts::PackageIndex candidates;
                candidates.witness(name,peer);
                candidates.witness(name,expected);
                const auto source=sources.acquire(operation.source_index);
                if(source.store)candidates.witness(name,str(source.store->metadata.at("process_names"),std::to_string(tid)));
                const auto& launches=plan.frames->process_launches.at(operation.source_index);
                for(auto it=launches.lower_bound(*operation.start_ns);it!=launches.end()&&it->first<*operation.end_ns;++it)
                    if(it->second.platform==family.second&&(!it->second.subject||it->second.subject==tid))
                        candidates.witness(name,it->second.name);
                const auto process=peer.empty()?std::string():candidates.resolve(name);
                const bool resolved=!process.empty()&&process!=name;
                operation.frame_owners[{family.second,tid}]=O{
                    {"status",resolved?"resolved_process":process.empty()?"ambiguous_suffix":"unknown"},
                    {"application",resolved?V(process):V()},{"recorded_name",name}};
                continue;
            }
            if(facts::package_label(name)) {
                if(packages.resolve(name).empty())
                    operation.frame_owners[{family.second,tid}]=O{{"status","ambiguous_suffix"},
                        {"application",V()},{"recorded_name",name}};
                continue;
            }
            const bool supported=input?recipients==1:!recipients&&producer.render;
            const bool inferred=!expected.empty()&&expected!="<...>"&&!named_peer&&supported&&
                producer.frames>=2*(population.total-producer.frames);
            operation.frame_owners[{family.second,tid}]=O{
                {"status",inferred?"inferred":"unknown"},{"application",inferred?V(expected):V()},
                {"thread_frames",producer.frames},{"operation_frames",population.total},
                {"input",input},{"linked_render",producer.render},{"recorded_name",name}};
            // A case-wide jank label must not replace a local frame owner.
            if(name=="main"&&!inferred) {
                const auto peer=case_names.find({operation.source_index,family.second,tid});
                if(peer!=case_names.end()) {
                    auto& owner=operation.frame_owners.at({family.second,tid});
                    owner["status"]="inferred";
                    owner["application"]=peer->second.first;
                    owner["name_source"]=peer->second.second;
                }
            }
        }
        if(population.producers.size()<2)continue;
        // Choose a display producer once. Keep every producer's original
        // frame counts and matching identity, including non-primary apps.
        const auto& focus=plan.frames->window_owners.at(operation.source_index).focus;
        const auto begin=std::lower_bound(focus.begin(),focus.end(),*operation.start_ns,
            [](const auto& e,I start){return e.stamp<start;});
        std::tuple<int,bool,I> best{-1,false,0};
        for(const auto& [tid,p]:population.producers){
            if(p.first->end_ns>*operation.end_ns)continue;
            const auto resolved=operation.frame_owners.find({family.second,tid});
            const auto code=p.first->application_code;
            const auto app=resolved!=operation.frame_owners.end()?str(resolved->second,"application"):
                code<0?std::string():plan.frames->applications[code];
            const bool declared=!expected.empty()&&facts::declared_owner(expected,app);
            bool focused=false;
            for(auto e=begin;e!=focus.end()&&e->stamp<*operation.end_ns;++e){
                if(family.second==2?e->tid==tid:e->tid==0&&facts::declared_owner(e->package,app)){
                    focused=true;break;
                }
            }
            const bool input=received(tid);
            const int rank=input?(focused?4:3):focused?2:declared?1:0;
            const auto score=std::make_tuple(rank,declared,p.frames);
            if(score>best){
                best=score;
                operation.primary[family.second]={tid,input?"input":focused?"focus":declared?"declared":"volume"};
            }
        }
    }
    // Resolve a main-thread comm before constructing either direction's
    // matching demand. Unlike match_identity, identity retains the occurrence.
    // Only physical observations on the same side can witness a full name.
    if(comparison) {
        using CaptureKey=std::tuple<std::string_view,std::string_view,std::string,std::uint8_t,I>;
        // Guest and AOSP doFrame use the same comparison family. Local ownership
        // still requires a shared source platform and operation occurrence.
        using MatchGroup=std::pair<std::string_view,std::uint8_t>;
        std::map<MatchGroup,std::array<facts::PackageIndex,2>> observed;
        using ShortName=std::tuple<std::string_view,std::uint8_t,std::string>;
        std::map<ShortName,std::array<std::set<I>,2>> drawing_tids;
        struct Capture {OperationRecord* op;std::string name;};
        std::map<CaptureKey,std::vector<Capture>> captures;
        for(const auto& [family,population]:populations) {
            auto& op=result.operations[family.first];
            const auto platform=first_string(sources.entries[op.source_index].descriptor,{"frame_platform","platform"});
            for(const auto& [tid,producer]:population.producers) {
                const auto code=producer.first->application_code;
                const auto owner=op.frame_owners.find({family.second,tid});
                auto name=owner!=op.frame_owners.end()?str(owner->second,"recorded_name"):
                    code>=0?plan.frames->applications.at(code):std::string();
                // Count main producers before resolving names or filtering normal frames.
                // Repeated captures of the same TID do not compete with each other.
                if(name.size()>=facts::package_comm_length)
                    drawing_tids[{op.match_identity,family.second,name.substr(name.size()-facts::package_comm_length)}]
                        [op.side=="baseline"].insert(tid);
                if(owner!=op.frame_owners.end()&&str(owner->second,"status")=="resolved_process")
                    name=str(owner->second,"application");
                if(name!="main"&&name.size()<facts::package_comm_length&&!facts::process_label(name))continue;
                if((owner==op.frame_owners.end()&&name.size()>facts::package_comm_length)||
                   (owner!=op.frame_owners.end()&&str(owner->second,"status")=="resolved_process"))
                    observed[{op.match_identity,family.second}][op.side=="baseline"].add(name);
                captures[{op.side,op.identity,platform,family.second,tid}].push_back({&op,std::move(name)});
            }
        }
        for(const auto& [key,parts]:captures) {
            const auto id=std::make_pair(std::get<3>(key),std::get<4>(key));
            const auto peers=observed.find({parts.front().op->match_identity,id.first});
            facts::PackageIndex names;
            std::set<std::string> packages;
            for(const auto& part:parts) {
                const auto owner=part.op->frame_owners.find(id);
                if(owner!=part.op->frame_owners.end()&&str(owner->second,"status")!="resolved_process")continue;
                if(part.name.size()>facts::package_comm_length||owner!=part.op->frame_owners.end())names.add(part.name);
                if(facts::process_label(part.name)&&
                   (part.name.size()!=facts::package_comm_length||owner!=part.op->frame_owners.end()))
                    packages.insert(part.name);
            }
            for(const auto& part:parts) {
                auto& owners=part.op->frame_owners;
                const auto local=owners.find(id);
                if(local!=owners.end()&&(str(local->second,"status")=="resolved_process"||
                   str(local->second,"status")=="ambiguous_suffix"))continue;
                // A literal main has no suffix. Only a single observed package
                // on this main PID/TID can identify it, never a case-wide vote.
                if(part.name=="main"&&packages.size()!=1)continue;
                const auto full=part.name=="main"?*packages.begin():names.resolve(part.name);
                if(full==part.name) {
                    // An exact comm or a unique compatible full process permits
                    // comparison only. Never infer an owner from the opposite side.
                    if(part.name.size()==facts::package_comm_length&&local!=owners.end()&&
                       str(local->second,"status")=="unknown") {
                        const auto& tids=drawing_tids.at({part.op->match_identity,id.first,part.name});
                        if(tids[0].size()==1&&tids[1].size()==1) {
                            const auto group=peers==observed.end()?part.name:
                                peers->second[part.op->side=="target"].resolve(part.name);
                            if(facts::same_application(part.name,group))part.op->matching_aliases[id]=group;
                        }
                        continue;
                    }
                    // A declaration may itself be the recorded short name.
                    // Do not replace a different declared app with a peer name.
                    if(part.name.size()!=facts::package_comm_length||peers==observed.end()||
                       facts::private_comm(part.name))continue;
                    const auto declared=first_string(part.op->scope,{"application","application_name","app_name"});
                    if(!declared.empty()&&declared!="main"&&declared!=part.name)continue;
                    const auto& side=peers->second;
                    if(side[part.op->side=="baseline"].resolve(part.name)!=part.name)continue;
                    const auto peer=side[part.op->side=="target"].resolve(part.name);
                    const auto& tids=drawing_tids.at({part.op->match_identity,id.first,part.name});
                    if(tids[0].size()==1&&tids[1].size()==1&&facts::matches_package_comm_suffix(part.name,peer))
                        part.op->matching_aliases[id]=peer;
                    continue;
                }
                if(local!=owners.end()) {
                    const auto prior=str(local->second,"application");
                    if(!prior.empty()&&prior!="main"&&!full.empty()&&!facts::same_application(prior,full))continue;
                }
                auto& owner=owners.try_emplace(id,O{}).first->second;
                owner["status"]=full.empty()?"ambiguous_suffix":"resolved_process";
                owner["application"]=full.empty()?V():V(full);
                owner["recorded_name"]=part.name;
                owner["name_source"]="same_operation_capture";
            }
        }
    }
    if(!named_runs.empty())for(auto& op:result.operations)for(auto& [key,owner]:op.frame_owners) {
        const auto peers=named_runs.find(series(op,key.first));
        if(peers==named_runs.end())continue;
        const auto self=scalar_key(get(op.scope,"test_case_execution_id"));
        const auto others=peers->second.size()-peers->second.count(self);
        if(others)owner["other_named_executions"]=I(others);
    }
    progress.advance(selected_frame_count);
    return result;
}

void apply_frame_detail_demand(ScopePlan& plan,const SourceSet& sources,
        const V& input,const ControlView& control) {
    const auto kind=str(input,"kind");
    if((!kind.empty()&&kind!="trace")||!plan.frames)return;
    ProgressItems progress(control.execution_progress,"frame_detail_demand","frames",plan.frames->rows.size());
    bool target_seen=false,global_uncertain=false,global_problem=false;
    I target_frames=0;
    std::set<std::tuple<std::size_t,I,I,I>> selected_target_frames,baseline_fault_frames;
    for(const auto& scope:plan.scopes)if(source_side(sources,scope.source_index)=="baseline"&&
            observation_metric_kind(scope.observation,scope.purpose)=="jank") {
        baseline_fault_frames.emplace(scope.source_index,scope.tid,scope.start_ns,scope.end_ns);
        for(const auto& link:scope.frame_links)
            baseline_fault_frames.emplace(scope.source_index,link.tid,link.start_ns,link.end_ns);
    }
    for(const auto& source:sources.entries)if(first_string(source.descriptor,{"side","role"})=="target") {
        target_seen=true;global_uncertain|=!source.store;
    }
    for(std::size_t i=0;i<plan.frames->rows.size();++i) {
        if((i&1023u)==0)progress.advance(i);
        if((i&1023u)==0)check_cancelled(control);
        const auto& frame=plan.frames->rows[i];
        if(source_side(sources,frame.source_index)!="target")continue;
        ++target_frames;global_uncertain|=frame.detection_state<0;global_problem|=frame.detection_state>0;

    }
    progress.advance(plan.frames->rows.size());
    progress.reset("frame_fault_scopes","scopes",plan.scopes.size());
    std::size_t examined=0;
    // External observations can be authoritative even without a located frame.
    for(const auto& scope:plan.scopes) {
        ProgressItems::Item completed(progress,++examined);
        if(source_side(sources,scope.source_index)!="target"||
            observation_metric_kind(scope.observation,scope.purpose)!="jank")continue;
        global_problem=true;
        selected_target_frames.emplace(scope.source_index,scope.tid,scope.start_ns,scope.end_ns);
        for(const auto& link:scope.frame_links)
            selected_target_frames.emplace(scope.source_index,link.tid,link.start_ns,link.end_ns);
    }
    // An otherwise count-only target may be a reference for a baseline jank.
    const bool reverse_cards=truthy(get(input,"_reverse_frame_cards"))&&!baseline_fault_frames.empty();
    const bool whole_normal=target_seen&&target_frames>0&&!global_uncertain&&!global_problem;
    plan.comparison_count_only_frames.assign(plan.frames->rows.size(),0);
    I count_only=0;
    progress.reset("frame_detail_selection","frames",plan.frames->rows.size());
    for(std::size_t i=0;i<plan.frames->rows.size();++i) {
        if((i&1023u)==0)progress.advance(i);
        const auto& frame=plan.frames->rows[i];const auto side=source_side(sources,frame.source_index);
        const bool baseline_fault=side=="baseline"&&(frame.detection_state>0||baseline_fault_frames.count(
            {frame.source_index,frame.tid,frame.start_ns,frame.end_ns}));
        const bool light=!baseline_fault&&((side=="target"&&frame.detection_state==0&&!selected_target_frames.count(
            {frame.source_index,frame.tid,frame.start_ns,frame.end_ns}))||
            ((side=="target"||side=="baseline")&&whole_normal));
        if(!light)continue;
        plan.comparison_count_only_frames[i]=1;++count_only;
        plan.comparison_count_only_ranges[{frame.source_index,frame.tid}].push_back({frame.start_ns,frame.end_ns});
    }
    progress.advance(plan.frames->rows.size());
    progress.reset("detail_range_merge","threads",plan.comparison_count_only_ranges.size());
    std::size_t merged=0;
    for(auto& entry:plan.comparison_count_only_ranges) {
        ProgressItems::Item completed(progress,++merged);
        auto& ranges=entry.second;std::sort(ranges.begin(),ranges.end());std::size_t n=0;
        for(const auto& range:ranges) {
            if(n&&range.first<=ranges[n-1].second)ranges[n-1].second=std::max(ranges[n-1].second,range.second);
            else ranges[n++]=range;
        }
        ranges.resize(n);
    }
    progress.reset("detail_scope_selection","scopes",plan.scopes.size());
    std::size_t selected=0;
    std::map<I,I> ordinals;std::vector<ScopeDescriptor> retained;
    for(auto& scope:plan.scopes) {
        ProgressItems::Item completed(progress,++selected);
        const auto metric=observation_metric_kind(scope.observation,scope.purpose);
        const bool skip=source_side(sources,scope.source_index)=="baseline"&&
            (metric=="jank_control"||metric=="frame_population")&&
            plan.comparison_count_only(scope.source_index,scope.tid,scope.start_ns,scope.end_ns);
        if(skip)continue;
        const auto old=scope.ordinal;scope.ordinal=retained.size();ordinals[I(old)]=I(scope.ordinal);
        retained.push_back(std::move(scope));
    }
    const auto removed=plan.scopes.size()-retained.size();plan.scopes=std::move(retained);
    plan.comparison_count_only_sources.assign(sources.entries.size(),0);
    std::vector<std::uint8_t> seen(sources.entries.size(),0),detailed(sources.entries.size(),0);
    for(std::size_t i=0;i<plan.frames->rows.size();++i) {
        const auto source=plan.frames->rows[i].source_index;seen.at(source)=1;
        detailed[source]|=plan.comparison_detail_required(i);
    }
    for(const auto& scope:plan.scopes)detailed.at(scope.source_index)=1;
    for(std::size_t source=0;source<sources.entries.size();++source)
        plan.comparison_count_only_sources[source]=seen[source]&&!detailed[source]&&
            !(reverse_cards&&source_side(sources,source)=="target");
    const auto remap=[&](V& row) {
        const auto index=int_at(row,"scope_ordinal");if(!index)return;
        const I count=std::max<I>(1,int_at(row,"thread_count").value_or(1));I first=-1,kept=0;
        for(I offset=0;offset<count;++offset)if(const auto found=ordinals.find(*index+offset);found!=ordinals.end()) {
            if(first<0)first=found->second;
            ++kept;
        }
        if(first>=0)row["scope_ordinal"]=first;
        else {std::get<O>(row.data).erase("scope_ordinal");row["root_cause_analysis_skipped"]="target_no_jank";}
        if(has(row,"thread_count"))row["thread_count"]=kept;
    };
    for(auto& row:plan.metric_associations.items())remap(row);
    for(auto& row:plan.external_frame_resolution.items())remap(row);
    plan.diagnostics["frame_detail_demand"]=O{{"policy","target-frame-demand/2"},
        {"count_only_frames",count_only},{"baseline_root_scopes_skipped",I(removed)},
        {"deferred_query_sources",I(std::count(plan.comparison_count_only_sources.begin(),plan.comparison_count_only_sources.end(),std::uint8_t(1)))}};
}

} // namespace perfsage::unit::operation_analysis
