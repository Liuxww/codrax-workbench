#include "trace_time.h"
#include "marker_objects.h"
#include "unit_summary_scan.h"
#include "unit_operations.h"
#include "cpu_frequency_domains.h"
#include "unit_supplementary_explanations.h"
#include "unit_frame_experience.h"
#include "unit_frame_matching.h"
#include "unit_operation_timeline.h"
#include "unit_harmony_startup_phases.h"
#include "unit_content_paths.h"
#include "unit_lifecycle_facts.h"
#include "unit_operation_resources.h"
#include "unit_operation_dependency_wait.h"
#include "unit_presentation.h"
#include "unit_window_submission.h"
#include "unit_jank_features.h"
#include "function_load_identity.h"
#include "art_load.h"
#include "trace_source_metadata.h"
#include "analysis_dependencies.h"
#include "analysis_core.h"
#include "lock_owner_resolution.h"
#include "harmony_frame_marker.h"
#include <algorithm>
#include <charconv>
#include <cstdio>
#include <regex>
#include <set>
#include <stdexcept>
#include <tuple>

namespace perfsage::unit {
using facts::Array;
using facts::Object;
// Opt-in context for a published frame. Keep input, application and framework
// observations distinct. The nearest input is a temporal clue, not a causal link.
static Value query_startup_points(const facts::Store& store,const std::string& app,bool harmony,
        I tid,I start,I end,I lo,I hi,const ControlView& control) {
    struct Point { I stamp,line; std::string kind,package; };
    std::vector<Point> points;
    facts::PackageIndex packages;
    std::vector<std::pair<I,I>> inputs;
    if(!harmony)if(const auto* outcomes=store.metadata_family("operation_launch_outcomes")) {
        for(const auto& row:outcomes->items()) {
            const I stamp=row.at("timestamp_ns").integer();
            if(stamp<start||stamp>=hi)continue;
            const auto name=row.at("name").text();
            const auto a=name.find(":completed-"),b=name.rfind(':');
            if(a==std::string::npos||b<=a)continue;
            const auto kind=name.substr(a+1,b-a-1),package=name.substr(b+1);
            if(kind!="completed-cold"&&kind!="completed-warm"&&kind!="completed-hot")continue;
            packages.witness(app,package);
            points.push_back({stamp,row.at("source_line").integer(),kind,package});
        }
    }
    for(const auto& [thread,calls]:store.function_threads()) {
        auto it=std::lower_bound(calls.begin(),calls.end(),lo,[](const auto& f,I t){return f.start()<t;});
        for(;it!=calls.end()&&it->start()<hi;++it) {
            if((it->line&4095)==0&&control.cancelled&&*control.cancelled)throw std::runtime_error("startup query cancelled");
            const auto& name=it->name();
            const auto stamp=it->start();
            if(harmony&&name.find("ReportEventFirstFrame app pid ")!=std::string::npos&&stamp>=start) {
                timeline::Point p{};
                if(timeline::describe(p,name)&&p.params["subject_pid"].integer()==tid)
                    points.push_back({stamp,it->line,"first_frame_report",{}});
            }
            if(stamp>start)continue;
            if(thread==tid&&!it->asynchronous) {
                if(!harmony&&name=="bindApplication")points.push_back({stamp,it->line,"bind",{}});
                if(harmony&&name.find("JsUIAbility::On")!=std::string::npos) {
                    timeline::Point p{};
                    if(timeline::describe(p,name)&&p.kind=="ability_start")points.push_back({stamp,it->line,p.kind,{}});
                }
            }
            if(name.compare(0,2,"H:")!=0)continue;
            const auto pkg=facts::icon_package(name);
            if(!pkg.empty()) {
                if(harmony)packages.witness(app,pkg);
                points.push_back({stamp,it->line,"icon",std::string(pkg)});
            } else if(name.find("service report touchId:")!=std::string::npos&&name.find("type: up")!=std::string::npos)
                inputs.emplace_back(stamp,it->line);
        }
    }
    points.push_back({start,0,"frame_start",{}});
    points.push_back({end,0,"frame_end",{}});
    const auto resolved=packages.resolve(app);
    std::sort(inputs.begin(),inputs.end());
    std::sort(points.begin(),points.end(),[](const auto& a,const auto& b){return a.stamp<b.stamp;});
    Array result;
    for(const auto& p:points) {
        if(!p.package.empty()&&(resolved.empty()||p.package!=resolved))continue;
        if(p.kind=="icon") {
            auto it=std::upper_bound(inputs.begin(),inputs.end(),p.stamp,[](I stamp,const auto& row){return stamp<row.first;});
            if(it!=inputs.begin()) {
                --it;
                result.emplace_back(Object{{"kind","preceding_up"},{"timestamp_ns",it->first},{"source_line",it->second}});
            }
        }
        result.emplace_back(Object{{"kind",p.kind},{"timestamp_ns",p.stamp},{"source_line",p.line}});
    }
    return Object{{"start_ns",lo},{"end_ns",hi},{"points",std::move(result)}};
}
// Operation-summary only. These signatures carry the original application
// points so a proposed match can be checked without trusting model prose.
static const facts::Function* operation_frame_marker(const facts::Store& store,const FrameDirectoryRow& frame) {
    const auto& calls=store.function_rows(frame.tid);
    auto call=std::lower_bound(calls.begin(),calls.end(),frame.start_ns,
        [](const auto& row,I time){return row.start()<time;});
    const facts::Function* root=nullptr;
    for(;call!=calls.end()&&call->start()==frame.start_ns;++call) {
        const auto& name=call->name();
        const auto prefix=[&](std::string_view value){return name.compare(0,value.size(),value)==0;};
        const bool marker=frame.frame_platform==1?
            prefix("Choreographer#doFrame ")||prefix("Choreographer::doFrame "):
            prefix("H:ReceiveVsync ")||prefix("ReceiveVsync ");
        if(marker&&call->closed&&!call->asynchronous) {if(root)return nullptr;root=&*call;}
    }
    return root;
}

static Value operation_match_profile(const facts::Store& store,const FrameDirectoryRow& frame) {
    const auto* root=operation_frame_marker(store,frame);
    if(!root)return {};
    const auto& calls=store.function_rows(frame.tid);
    auto call=std::lower_bound(calls.begin(),calls.end(),frame.start_ns,
        [](const auto& row,I time){return row.start()<time;});
    std::set<std::string> windows,surfaces,drivers,ipc;
    Array points,chain,updates;
    std::set<std::string> kinds;
    Object closed_work_points;
    std::set<std::string> seen_work_points;
    bool shared_chain_unambiguous=true;
    for(;call!=calls.end()&&call->start()<root->end();++call) {
        const std::string& name=call->name();
        const auto prefix=[&](std::string_view value){return name.compare(0,value.size(),value)==0;};
        if(call->closed&&call->end()>root->end())continue;
        const auto keep=[&](const std::string& kind) {
            if(kinds.insert(kind).second)
                points.emplace_back(Object{{"name",name},{"line",call->line},{"start_ns",call->start()}});
        };
        const auto scoped=[&](const std::string& role) {
            if(!seen_work_points.insert(role).second) {
                closed_work_points.erase(role);
                if(role=="draw"||role=="submit")shared_chain_unambiguous=false;
            } else if(call->closed&&!call->asynchronous&&call->start()<call->end()) {
                closed_work_points[role]=Object{{"name",name},{"start_ns",call->start()},{"end_ns",call->end()},
                    {"start_line",call->line},{"end_line",call->end_line},{"line_basis","measurement_input"}};
            }
        };
        if(prefix("draw-VRI[")) {windows.insert(name.substr(9,name.find(']')-9));keep("draw");scoped("draw");}
        else if(prefix("DrawFrames setSurfaceName ")) {surfaces.insert(name.substr(26));keep("surface");scoped("submit");}
        else if(prefix("animation#action:")) {drivers.emplace(animation_driver(name));keep("animation");}
        else if(prefix("transact[android.view.IWindowSession:")) {ipc.insert(name);keep("ipc");}
        else if(prefix("VRI[")&&name.find("relayoutWindow")!=std::string::npos) {
            updates.emplace_back(name);keep("window_update");
        }
        else if(name=="traversal"||name=="Record View#draw()"||name=="postAndWait") {
            if(!kinds.count(name))chain.emplace_back(name);
            keep(name);scoped(name);
        }
        else if(&*call==root||name=="measure"||name=="layout"||name=="notifyAnimEnd-ValueAnimator")keep(name);
    }
    const auto values=[](const auto& set){return Array(set.begin(),set.end());};
    return Object{{"start_ns",frame.start_ns},{"end_ns",frame.end_ns},{"state",I(frame.detection_state)},
        {"work_end_ns",root->end()},{"thread_id",frame.tid},{"frame_platform",I(frame.frame_platform)},
        {"frame_id",frame.frame_identity},{"role",windows.size()==1&&surfaces.size()==1&&
            kinds.count("traversal")&&chain.size()>=2},{"draw",values(windows)},{"surface",values(surfaces)},
        {"drivers",values(drivers)},{"chain",std::move(chain)},{"ipc",values(ipc)},
        {"updates",std::move(updates)},{"points",std::move(points)},{"closed_work_points",std::move(closed_work_points)},
        {"shared_chain_unambiguous",shared_chain_unambiguous}};
}

static Array operation_shared_points(const Value& source,const Value& candidate,Span focal_stage,Span control_stage) {
    const auto* focal=std::get_if<Object>(&source.at("closed_work_points").data);
    const auto* baseline=std::get_if<Object>(&candidate.at("closed_work_points").data);
    if(!focal||!baseline)return {};
    const auto start=[](const Value& point){return point.at("start_ns").integer();};
    const auto end=[](const Value& point){return point.at("end_ns").integer();};
    const auto bounded=[&](const Value& point,const Value& frame,Span stage) {
        const I root_end=frame.at("work_end_ns").integer();
        return std::max(stage.first,start(frame))<=start(point)&&start(point)<end(point)&&
            end(point)<=std::min(stage.second,root_end?root_end:end(frame));
    };
    std::vector<std::pair<const Value*,const Value*>> pairs;
    for(const auto& [role,point]:*focal) {
        const auto found=baseline->find(role);
        if(found!=baseline->end()&&point.at("name").text()==found->second.at("name").text()&&
           bounded(point,source,focal_stage)&&bounded(found->second,candidate,control_stage))
            pairs.emplace_back(&point,&found->second);
    }
    const auto signature=[&](const Value& a,const Value& b) {
        const auto order=[](I x,I y){return (x>y)-(x<y);};
        return std::pair(order(start(a),start(b)),order(end(a),end(b)));
    };
    for(std::size_t a=0;a<pairs.size();++a)
        for(std::size_t b=a+1;b<pairs.size();++b)
            if(signature(*pairs[a].first,*pairs[b].first)!=signature(*pairs[a].second,*pairs[b].second))
                return {};
    Array result;
    for(const auto& [point,control]:pairs) {
        const I focal_ns=end(*point)-start(*point),control_ns=end(*control)-start(*control);
        result.emplace_back(Object{{"point",point->at("name")},{"focal",*point},{"control",*control},
            {"focal_ns",focal_ns},{"control_ns",control_ns},{"delta_ns",focal_ns-control_ns}});
    }
    return result;
}

static Value operation_match_candidates(const Value& pairs,const ControlView& control) {
    using facts::Array;using facts::Object;
    Array result;
    const auto equal=[](const Value& a,const Value& b,const char* key) {
        const auto& x=a.at(key).items();const auto& y=b.at(key).items();
        return x.size()==y.size()&&std::equal(x.begin(),x.end(),y.begin(),
            [](const auto& l,const auto& r){return l.text()==r.text();});
    };
    const auto same=[&](const Value& a,const Value& b) {
        return std::get<bool>(a.at("role").data)&&std::get<bool>(b.at("role").data)&&equal(a,b,"draw")&&
            equal(a,b,"surface")&&equal(a,b,"chain");
    };
    const auto submission_order=[](const Value& frame) {
        I draw=-1,submit=-1;
        for(const auto& point:frame.at("points").items()) {
            const auto name=point.at("name").text();
            if(name.compare(0,9,"draw-VRI[")==0&&draw<0)draw=point.at("start_ns").integer();
            if(name.compare(0,26,"DrawFrames setSurfaceName ")==0&&submit<0)submit=point.at("start_ns").integer();
        }
        return draw<0||submit<0||draw==submit?0:draw<submit?1:-1;
    };
    for(const auto& pair:pairs.items()) {
        const auto* only_saved=std::get_if<bool>(&pair.at("existing_candidates_only").data);
        const bool existing_only=only_saved&&*only_saved;
        const Value* sides[]={&pair.at("target"),&pair.at("baseline")};
        const Array* frames[]={&sides[0]->at("frames").items(),&sides[1]->at("frames").items()};
        std::map<I,std::vector<const Value*>> saved_targets;
        if(const auto* saved=std::get_if<Array>(&pair.at("target_preanalysis").data))
            for(const auto& row:*saved)saved_targets[row.at("frame_id").integer()].push_back(&row);
        std::vector<std::size_t> updates[2];
        I cadence[2]{};
        const auto stamp=[&](int side,std::size_t i){return frames[side]->at(i).at("start_ns").integer();};
        for(int side=0;side<2;++side) {
            std::vector<I> gaps;
            for(std::size_t i=0;i<frames[side]->size();++i) {
                if(!frames[side]->at(i).at("updates").items().empty())updates[side].push_back(i);
                if(i) {const I gap=stamp(side,i)-stamp(side,i-1);if(gap>=5000000&&gap<=45000000)gaps.push_back(gap);}
            }
            if(!gaps.empty()){std::sort(gaps.begin(),gaps.end());cadence[side]=(gaps[gaps.size()/2]+gaps[(gaps.size()-1)/2])/2;}
        }
        std::vector<std::pair<I,std::string>> landmarks[2];
        if(!saved_targets.empty())for(int s=0;s<2;++s)for(const auto& frame:*frames[s]) {
            for(const auto& point:frame.at("points").items()) {
                const auto name=point.at("name").text();
                if(name=="notifyAnimEnd-ValueAnimator"||(!frame.at("updates").items().empty()&&
                   name.compare(0,4,"VRI[")==0&&name.find("relayoutWindow")!=std::string::npos))
                    landmarks[s].emplace_back(point.at("start_ns").integer(),
                        name=="notifyAnimEnd-ValueAnimator"?name:"relayoutWindow");
            }
        }
        for(auto& marks:landmarks)std::sort(marks.begin(),marks.end());
        const auto neighborhood=[&](int s,std::size_t i) {
            Array neighbors,events;
            const I center=stamp(s,i);
            for(I offset=-3;offset<=3;++offset) {
                const I at=I(i)+offset;
                if(!offset||at<0||std::size_t(at)>=frames[s]->size())continue;
                const auto& frame=frames[s]->at(at);
                Array points;
                for(const auto& point:frame.at("points").items()) {
                    const auto name=point.at("name").text();
                    if(name=="measure"||name=="layout"||name=="notifyAnimEnd-ValueAnimator")
                        points.emplace_back(name);
                }
                neighbors.emplace_back(Object{{"offset",offset},{"relative_ns",stamp(s,at)-center},
                    {"drivers",frame.at("drivers")},{"draw",frame.at("draw")},
                    {"chain",frame.at("chain")},{"points",std::move(points)}});
            }
            const auto& marks=landmarks[s];
            const auto after=std::lower_bound(marks.begin(),marks.end(),center,
                [](const auto& event,I time){return event.first<time;});
            const auto append=[&](const auto& event){
                events.emplace_back(Object{{"point",event.second},{"relative_ns",event.first-center}});
            };
            if(after!=marks.begin())append(*std::prev(after));
            if(after!=marks.end())append(*after);
            const Value before=i?Value(center-stamp(s,i-1)):Value();
            const Value next=i+1<frames[s]->size()?Value(stamp(s,i+1)-center):Value();
            return Value(Object{{"before_ns",before},{"after_ns",next},
                {"neighbors",std::move(neighbors)},{"landmarks",std::move(events)}});
        };
        bool aligned=updates[0].size()==updates[1].size();
        for(std::size_t i=0;aligned&&i<updates[0].size();++i)
            aligned=frames[0]->at(updates[0][i]).at("updates").items().size()==1&&
                equal(frames[0]->at(updates[0][i]),frames[1]->at(updates[1][i]),"updates");
        const auto slot=[&](int side,std::size_t i) {
            return std::upper_bound(updates[side].begin(),updates[side].end(),i)-updates[side].begin();
        };
        for(int side=0;side<2;++side) {
            const int other=1-side;
            for(std::size_t i=0;i<frames[side]->size();++i) {
                if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation frame review cancelled");
                const auto& source=frames[side]->at(i);
                if(source.at("state").integer()!=1)continue;
                const auto source_order=submission_order(source);
                const Value* saved=nullptr;
                if(side==0)if(const auto rows=saved_targets.find(source.at("frame_id").integer());rows!=saved_targets.end()) {
                    for(const auto* row:rows->second) {
                        const auto time=stamp(side,i);
                        if(row->at("thread_id").integer()!=source.at("thread_id").integer()||
                           time<row->at("start_ns").integer()||time>=row->at("end_ns").integer())continue;
                        if(saved){saved=nullptr;break;}
                        saved=row;
                    }
                }
                std::map<std::size_t,I> supplied;
                if(saved)for(const auto& row:saved->at("candidates").items()) {
                    const auto begin=frames[other]->begin(),end=frames[other]->end();
                    const auto found=std::lower_bound(begin,end,row.at("start_ns").integer(),
                        [](const Value& frame,I time){return frame.at("start_ns").integer()<time;});
                    for(auto it=found;it!=end&&it->at("start_ns").integer()==row.at("start_ns").integer();++it)
                        if(it->at("frame_id").integer()==row.at("frame_id").integer()&&
                           it->at("end_ns").integer()==row.at("end_ns").integer()&&
                           it->at("thread_id").integer()==row.at("thread_id").integer()) {
                            // An independently selected frame can be absent from the ranked list.
                            // Verify it, but leave its existing stage-search priority unchanged.
                            const auto* original=std::get_if<bool>(&row.at("original_selection").data);
                            supplied.try_emplace(std::size_t(it-begin),original&&*original?INT64_MAX:row.at("rank").integer());
                            break;
                        }
                }
                Array proposals;
                auto focal_neighborhood=saved?neighborhood(side,i):Value();
                const auto segment=slot(side,i);
                const auto bounds=[&](int s) {
                    return Span{aligned&&segment?stamp(s,updates[s][segment-1]):sides[s]->at("start_ns").integer(),
                        aligned&&std::size_t(segment)<updates[s].size()?stamp(s,updates[s][segment]):sides[s]->at("end_ns").integer()};
                };
                if(saved||(!existing_only&&aligned&&cadence[0]&&cadence[1])) {
                    const auto [x0,x1]=bounds(side);const auto [y0,y1]=bounds(other);
                    const bool window=segment&&updates[side][segment-1]==i;
                    if(x1>x0&&y1>y0) {
                        const double ratio=double(y1-y0)/double(x1-x0);
                        const double projected=(stamp(side,i)-x0)*ratio;
                        auto supplied_it=supplied.begin();
                        for(std::size_t next=0;saved?supplied_it!=supplied.end():next<frames[other]->size();) {
                            const auto j=saved?supplied_it->first:next++;
                            const auto rank=saved?(supplied_it++)->second:0;
                            const double position=stamp(other,j)-y0;
                            const auto other_segment=slot(other,j);
                            const bool same_segment=aligned&&other_segment==segment;
                            if(!saved) {
                                if(position<projected-6*cadence[other])continue;
                                if(position>projected+6*cadence[other])break;
                                if(!same_segment)continue;
                            }
                            const auto& candidate=frames[other]->at(j);
                            if(candidate.at("state").integer()<0)continue;
                            const bool other_window=other_segment&&updates[other][other_segment-1]==j;
                            const bool core=same(source,candidate);
                            const bool unique=same_segment&&window&&other_window&&core&&!source.at("ipc").items().empty()&&
                                equal(source,candidate,"ipc");
                            const auto nearby=[&](int s,std::size_t origin,I offset) {
                                const I next=I(origin)+offset;
                                const auto own_segment=s==side?segment:other_segment;
                                return next>=0&&std::size_t(next)<frames[s]->size()&&slot(s,next)==own_segment&&
                                    std::abs(stamp(s,next)-stamp(s,origin))<=5*cadence[s];
                            };
                            const auto repeats=[&](const Value& center,const Value& near) {
                                return same(center,near)&&equal(center,near,"drivers");
                            };
                            bool direct_neighbor=false, repeated_neighbor=false;
                            for(I direction:{-1,1}) {
                                if(nearby(side,i,direction)&&nearby(other,j,direction)) {
                                    const auto& a=frames[side]->at(I(i)+direction);
                                    const auto& b=frames[other]->at(I(j)+direction);
                                    direct_neighbor|=repeats(a,b);
                                }
                                // Cadence and an intervening frame can shift the
                                // ordinal neighbor. Require two repetitions on
                                // each side before admitting that cohort.
                                int source_repeats=0,candidate_repeats=0;
                                for(I hop=direction;std::abs(hop)<=3;hop+=direction) {
                                    if(nearby(side,i,hop)&&repeats(source,frames[side]->at(I(i)+hop)))++source_repeats;
                                    if(nearby(other,j,hop)&&repeats(candidate,frames[other]->at(I(j)+hop)))++candidate_repeats;
                                }
                                repeated_neighbor|=source_repeats>=2&&candidate_repeats>=2;
                            }
                            const bool progress_measured=same_segment&&cadence[0]&&cadence[1];
                            const bool local=progress_measured&&std::abs(position-projected)<=3*cadence[other]&&
                                std::abs(position/ratio-(stamp(side,i)-x0))<=3*cadence[side];
                            const bool neighbor=direct_neighbor||repeated_neighbor;
                            const bool group_role=!window&&!other_window&&core&&(saved||local)&&equal(source,candidate,"drivers");
                            const bool different_order=source_order&&submission_order(candidate)==-source_order;
                            Array counter_evidence;
                            if(!saved&&!local)counter_evidence.emplace_back("outside_progress_window");
                            if(window!=other_window)counter_evidence.emplace_back("different_window_update");
                            if(!source.at("draw").items().empty()&&!candidate.at("draw").items().empty()&&
                               !equal(source,candidate,"draw"))counter_evidence.emplace_back("different_draw_window");
                            if(!source.at("surface").items().empty()&&!candidate.at("surface").items().empty()&&
                               !equal(source,candidate,"surface"))counter_evidence.emplace_back("different_surface");
                            if(!source.at("drivers").items().empty()&&!candidate.at("drivers").items().empty()&&
                               !equal(source,candidate,"drivers"))counter_evidence.emplace_back("different_animation_driver");
                            if(different_order)counter_evidence.emplace_back("different_submission_order");
                            Object proposal{{"frame",candidate},{"unique",unique},
                                {"group",group_role&&neighbor&&!different_order},{"default_group",group_role&&direct_neighbor},
                                {"counter_evidence",std::move(counter_evidence)},{"local",local},
                                {"neighbor",neighbor},{"residual_ms",(position-projected)/1e6}};
                            if(saved) {
                                if(rank==INT64_MAX)proposal["original_selection"]=true;
                                else proposal["preanalysis_rank"]=rank;
                                proposal["progress_measured"]=progress_measured;
                                auto context=neighborhood(other,j);
                                const auto& before=focal_neighborhood.at("before_ns");
                                const auto& after=focal_neighborhood.at("after_ns");
                                const auto& base_before=context.at("before_ns");
                                const auto& base_after=context.at("after_ns");
                                if(!before.null()&&!after.null()&&!base_before.null()&&!base_after.null()&&
                                   before.integer()>0&&after.integer()>0&&base_before.integer()>0&&base_after.integer()>0) {
                                    proposal["gap_distance_ns"]=std::abs(before.integer()-base_before.integer())+
                                        std::abs(after.integer()-base_after.integer());
                                }
                                proposal["neighborhood"]=std::move(context);
                            }
                            const auto* focal_chain=std::get_if<bool>(&source.at("shared_chain_unambiguous").data);
                            const auto* control_chain=std::get_if<bool>(&candidate.at("shared_chain_unambiguous").data);
                            if((saved||local)&&window==other_window&&source_order!=0&&source_order==submission_order(candidate)&&
                               focal_chain&&*focal_chain&&control_chain&&*control_chain&&
                               source.at("frame_platform").integer()==1&&candidate.at("frame_platform").integer()==1&&
                               source.at("draw").items().size()==1&&candidate.at("draw").items().size()==1&&
                               source.at("surface").items().size()==1&&candidate.at("surface").items().size()==1&&
                               equal(source,candidate,"draw")&&equal(source,candidate,"surface")&&
                               !source.at("chain").items().empty()&&!candidate.at("chain").items().empty()) {
                                auto shared=operation_shared_points(source,candidate,
                                    {sides[side]->at("start_ns").integer(),sides[side]->at("end_ns").integer()},
                                    {sides[other]->at("start_ns").integer(),sides[other]->at("end_ns").integer()});
                                if(!shared.empty())
                                    proposal["shared_points"]=std::move(shared);
                            }
                            proposals.emplace_back(std::move(proposal));
                        }
                    }
                }
                // Step two already established the common application stage. Keep
                // same-stage controls even when the narrower frame signatures differ.
                Array stage_candidates;
                const auto strict_group_count=std::count_if(proposals.begin(),proposals.end(),[&](const auto& item) {
                    return std::get<bool>(item.at(saved?"group":"default_group").data)&&
                        item.at("counter_evidence").items().empty();
                });
                if(strict_group_count<(saved?1:2)) {
                    const auto [x0,x1]=Span{sides[side]->at("start_ns").integer(),sides[side]->at("end_ns").integer()};
                    const auto [y0,y1]=Span{sides[other]->at("start_ns").integer(),sides[other]->at("end_ns").integer()};
                    const double projected=y0+(stamp(side,i)-x0)*double(y1-y0)/double(x1-x0);
                    const bool window=segment&&updates[side][segment-1]==i;
                    using Rank=std::tuple<bool,bool,bool,I,double,std::size_t>;
                    std::vector<Rank> ranked;
                    for(std::size_t j=0;j<frames[other]->size();++j) {
                        const auto& candidate=frames[other]->at(j);
                        if(candidate.at("state").integer()<0||
                           candidate.at("frame_platform").integer()!=source.at("frame_platform").integer())continue;
                        const auto peer_segment=slot(other,j);
                        const bool peer_window=peer_segment&&updates[other][peer_segment-1]==j;
                        const auto existing=supplied.find(j);
                        const I rank=existing==supplied.end()?INT64_MAX:existing->second;
                        ranked.emplace_back(window&&(!peer_window||segment!=peer_segment),
                            !equal(source,candidate,"draw"),!equal(source,candidate,"surface"),
                            rank,std::abs(stamp(other,j)-projected),j);
                    }
                    const auto accepted=std::min<std::size_t>(5,ranked.size());
                    std::partial_sort(ranked.begin(),ranked.begin()+accepted,ranked.end());
                    for(std::size_t k=0;k<accepted;++k) {
                        const auto [other_update,other_draw,other_surface,rank,distance,j]=ranked[k];
                        const auto& candidate=frames[other]->at(j);
                        const auto peer_segment=slot(other,j);
                        const bool peer_window=peer_segment&&updates[other][peer_segment-1]==j;
                        const auto peer_order=submission_order(candidate);
                        Array differences;
                        if(other_update||window!=peer_window||
                           (window&&peer_window&&!equal(source,candidate,"updates")))
                            differences.emplace_back("different_window_update");
                        if(other_draw&&!source.at("draw").items().empty()&&!candidate.at("draw").items().empty())
                            differences.emplace_back("different_draw_window");
                        if(other_surface&&!source.at("surface").items().empty()&&!candidate.at("surface").items().empty())
                            differences.emplace_back("different_surface");
                        if(!equal(source,candidate,"drivers")&&!source.at("drivers").items().empty()&&
                           !candidate.at("drivers").items().empty())differences.emplace_back("different_animation_driver");
                        if(source_order&&peer_order==-source_order)differences.emplace_back("different_submission_order");
                        stage_candidates.emplace_back(Object{{"frame",candidate},{"behavior_differences",std::move(differences)}});
                    }
                }
                Object row{{"frame",source},{"side",side==0?"target":"baseline"},
                    {"segment",I(segment)},{"window_sequence_aligned",aligned},{"candidates",std::move(proposals)}};
                if(!stage_candidates.empty())row["stage_candidates"]=std::move(stage_candidates);
                if(saved) {
                    row["preanalysis_review"]="verified_against_stage";
                    row["neighborhood"]=std::move(focal_neighborhood);
                }
                result.emplace_back(std::move(row));
            }
        }
    }
    return Object{{"rows",std::move(result)}};
}

static Value phase_references(const facts::Array& rows,const ControlView& control) {
    using facts::Array;using facts::Object;
    struct Capture {const Value* record;std::vector<const Value*> frames;I start,end;};
    std::map<I,std::vector<Capture>> cohorts;
    for(const auto& row:rows) {
        const I start=row.at("start_ns").integer(),end=row.at("end_ns").integer();
        if(start<0||end<=start)throw std::invalid_argument("invalid operation phase capture window");
        auto& capture=cohorts[row.at("frame_platform").integer()].emplace_back(Capture{&row,{},start,end});
        for(const auto& frame:row.at("frames").items()) {
            const auto& f=frame.items();
            if(f.size()!=7)throw std::invalid_argument("invalid operation phase frame catalogue row");
            if(f[1].integer()>=start&&f[1].integer()<end&&f[3].integer()>=0)capture.frames.push_back(&frame);
        }
    }
    Array selected;
    for(const auto& cohort:cohorts) {
        const auto platform=cohort.first;
        const auto& captures=cohort.second;
        I common_end=INT64_MAX;
        for(const auto& capture:captures)common_end=std::min(common_end,capture.end-capture.start);
        std::vector<const Capture*> baselines;
        const auto rate=[&](const Capture& capture) {
            I total=0,jank=0;
            for(const auto* row:capture.frames) {
                const auto& f=row->items();
                if(f[1].integer()-capture.start>=common_end)break;
                ++total;if(f[3].integer()==1)++jank;
            }
            return total?double(jank)/total:-1.;
        };
        std::vector<double> rates;
        for(const auto& capture:captures)if(capture.record->at("side").text()=="baseline") {
            const auto value=rate(capture);
            if(value>=0){baselines.push_back(&capture);rates.push_back(value);}
        }
        if(rates.empty())continue;
        std::sort(rates.begin(),rates.end());
        const auto typical=(rates[rates.size()/2]+rates[(rates.size()-1)/2])/2.;
        for(const auto& capture:captures) {
            if(capture.record->at("side").text()!="target"||rate(capture)<=typical)continue;
            for(const auto* row:capture.frames) {
                if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation phase selection cancelled");
                const auto& f=row->items();
                const I start=f[1].integer(),end=f[2].integer(),previous=f[4].integer(),counter=f[5].integer();
                const I lo=counter>previous&&counter<start?std::max(capture.start,counter):previous;
                if(f[3].integer()!=1||previous<capture.start||start<=previous||end<=lo||
                    end-capture.start>common_end)continue;
                const I relative_lo=lo-capture.start,relative_hi=end-capture.start,gap=start-previous;
                std::vector<std::pair<I,const Capture*>> references;
                for(const auto* base:baselines) {
                    if(base->record->at("execution_id").text()==capture.record->at("execution_id").text())continue;
                    const I left=base->start+relative_lo,right=base->start+relative_hi;
                    auto point=std::lower_bound(base->frames.begin(),base->frames.end(),left,
                        [](const auto* frame,I stamp){return frame->items()[1].integer()<stamp;});
                    I last=-1,largest=0;bool jank=false;
                    for(;point!=base->frames.end();++point) {
                        const auto& b=(*point)->items();
                        const I time=b[1].integer();
                        if(time>=right)break;
                        if(b[3].integer()==1){jank=true;break;}
                        if(last>=0)largest=std::max(largest,time-last);
                        last=time;
                    }
                    if(!jank&&largest>0&&largest<gap)references.emplace_back(largest,base);
                }
                if(references.empty())continue;
                std::stable_sort(references.begin(),references.end(),[](const auto& a,const auto& b){return a.first<b.first;});
                const auto& [base_gap,base]=references[references.size()/2];
                const auto window=[&](const Capture& sample) {
                    return Object{{"source_id",sample.record->at("source_id")},{"thread_id",sample.record->at("thread_id")},
                        {"start_ns",sample.start+relative_lo},{"end_ns",sample.start+relative_hi},{"frame_platform",platform}};
                };
                selected.emplace_back(Object{{"frame_id",f[0]},{"frame_start_ns",start},
                    {"target",window(capture)},{"baseline",window(*base)},{"drawing_gap_ns",gap},
                    {"baseline_gap_ns",base_gap},{"reference_count",I(references.size())}});
            }
        }
    }
    return Object{{"schema","native-operation-phase-references/1"},{"references",std::move(selected)}};
}

static Value compare_frame_work(const Array& pairs,const ControlView& control) {
    constexpr std::array<const char*,4> states{"running_ns","runnable_ns","sleep_ns","blocked_ns"};
    const Value absent_milestone;
    const auto layout_milestone=[&](const Value& frame)->const Value& {
        const auto& milestones=frame.at("milestones");
        return milestones.null()?absent_milestone:milestones.at("layout_to_draw");
    };
    const auto describe=[](I focal,const std::vector<I>& controls) {
        if(controls.empty())return Value(Object{{"focal_ns",focal},{"sample_count",I(0)}});
        const auto [least,most]=std::minmax_element(controls.begin(),controls.end());
        I sum=0;for(const I value:controls)sum+=value;
        const double mean=double(perfsage::microsecond_ns(sum/I(controls.size())));
        return Value(Object{{"focal_ns",focal},{"sample_count",I(controls.size())},
            {"mean_ns",mean},{"min_ns",*least},{"max_ns",*most},{"delta_ns",double(focal)-mean}});
    };
    Array results;
    for(const auto& pair:pairs) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("frame work comparison cancelled");
        const auto& focal=pair.at("focal");
        const auto& candidates=pair.at("candidates").items();
        Value row=Object{{"id",pair.at("id")}};
        Array milestones;
        const auto& draw=layout_milestone(focal);
        if(!draw.null()) {
            Value comparison=Object{{"id","layout_to_draw"},{"status",draw.at("status")}};
            if(draw.at("status").text()=="observed") {
                const auto width=[](const Value& window) {
                    return window.at("end_ns").integer()-window.at("start_ns").integer();
                };
                Array controls;
                std::vector<I> durations;
                std::array<std::vector<I>,4> control_states;
                std::array<std::vector<I>,4> control_upper;
                bool covered=operation_dependency_wait::complete(draw);
                bool aligned=!candidates.empty();
                const auto omitted=[&](const Value& window) {
                    const auto& integrity=window.at("trace_integrity");
                    const I measured=window.at("operation_scheduler").at("covered_ns").integer();
                    return measured>0&&measured<=width(window)&&
                           (integrity.null()||integrity.at("status").text()!="loss_observed")?
                           width(window)-measured:I(-1);
                };
                const I local_omitted=omitted(draw);
                for(const auto& candidate:candidates) {
                    const auto& peer=layout_milestone(candidate);
                    controls.push_back(peer);
                    if(peer.at("status").text()!="observed"||peer.at("window").text()!=draw.at("window").text()) {
                        aligned=false;
                        continue;
                    }
                    durations.push_back(width(peer));
                    const I missing=omitted(peer);
                    if(missing!=0)covered=false;
                    if(missing<0)continue;
                    for(std::size_t i=0;i<states.size();++i) {
                        const I value=peer.at("operation_scheduler").at(states[i]).integer();
                        control_states[i].push_back(value);
                        control_upper[i].push_back(value+missing);
                    }
                }
                comparison["status"]=!aligned?"candidate_milestone_unavailable":
                    covered?"measured":"partial_scheduler";
                comparison["window"]=draw.at("window");
                comparison["focal"]=draw;
                comparison["candidates"]=std::move(controls);
                if(aligned)comparison["duration"]=describe(width(draw),durations);
                if(aligned&&covered) {
                    Object accounts;
                    for(std::size_t i=0;i<states.size();++i)
                        accounts.emplace(states[i],describe(draw.at("operation_scheduler").at(states[i]).integer(),
                                                           control_states[i]));
                    comparison["scheduler"]=std::move(accounts);
                } else if(aligned&&local_omitted>=0&&control_states.front().size()==candidates.size()) {
                    Object bounds;
                    for(std::size_t i=0;i<states.size();++i) {
                        const I value=draw.at("operation_scheduler").at(states[i]).integer();
                        const I low=*std::min_element(control_states[i].begin(),control_states[i].end());
                        const I high=*std::max_element(control_upper[i].begin(),control_upper[i].end());
                        bounds.emplace(states[i],Object{{"focal_observed_ns",value},{"focal_uncovered_ns",local_omitted},
                            {"candidate_lower_ns",low},{"candidate_upper_ns",high},
                            {"delta_lower_ns",value-high},{"delta_upper_ns",value+local_omitted-low}});
                    }
                    comparison["scheduler_bounds"]=std::move(bounds);
                }
            }
            milestones.push_back(std::move(comparison));
        }
        if(!milestones.empty())row["milestones"]=std::move(milestones);
        const auto dependency=operation_dependency_wait::measure(pair,control);
        if(!dependency.receipt.null())row["dependency_chain"]=dependency.receipt;
        std::size_t phase_index=0;
        for(const auto* phase:{"before_frame","in_frame"}) {
            const auto& chain_scopes=dependency.scopes[phase_index++];
            const auto& first=focal.at(phase);
            if(first.null()) {row[phase]=Object{{"status","window_unavailable"}};continue;}
            const auto width=[](const Value& item){return item.at("end_ns").integer()-item.at("start_ns").integer();};
            const auto complete=operation_dependency_wait::complete;
            std::vector<const Value*> measured;
            std::vector<I> durations;
            for(const auto& candidate:candidates) {
                const auto& window=candidate.at(phase);
                if(!window.null()){durations.push_back(width(window));measured.push_back(&window);}
            }
            const bool all_windows=!candidates.empty()&&measured.size()==candidates.size();
            const bool fully_observed=all_windows&&complete(first)&&
                std::all_of(measured.begin(),measured.end(),[&](const auto* item){return complete(*item);});
            Value phase_result=Object{{"status",!all_windows?"candidate_window_missing":
                fully_observed?"measured":"partial_scheduler"},
                {"duration",describe(width(first),durations)},{"expected_sample_count",I(candidates.size())}};
            Object accounts;
            for(const auto* state:states) {
                std::vector<I> values;
                for(const auto* window:measured)if(window->at("operation_scheduler").at("covered_ns").integer()>0)
                    values.push_back(window->at("operation_scheduler").at(state).integer());
                const auto& scheduler=first.at("operation_scheduler");
                if(scheduler.at("covered_ns").integer()>0)accounts[state]=describe(scheduler.at(state).integer(),values);
            }
            phase_result["scheduler"]=std::move(accounts);
            const auto wake_intervals=[](const Value& item) {
                std::vector<Span> spans;
                const auto* edges=std::get_if<Array>(&item.at("wakeup_observations").data);
                if(edges)for(const auto& edge:*edges) {
                    const I left=edge.at("start_ns").integer(),right=edge.at("end_ns").integer();
                    if(item.at("start_ns").integer()<=left&&left<right&&right<=item.at("end_ns").integer())
                        spans.emplace_back(left,right);
                }
                return interval_union(std::move(spans));
            };
            const auto described_wait=[&](const Value& item) {
                I total=0;
                for(const auto& [lo,hi]:wake_intervals(item))total+=hi-lo;
                return total;
            };
            const I wake_wait=described_wait(first);
            std::vector<I> observed_waits;
            for(const auto* window:measured) {
                const I observed=described_wait(*window);
                if(observed>0)observed_waits.push_back(observed);
            }
            if(wake_wait>0)
                phase_result["wake_closed_wait"]=describe(wake_wait,observed_waits);
            const auto dependency_totals=[](const Value& item) {
                std::map<std::string,std::vector<Span>> families;
                const auto* records=std::get_if<Array>(&item.at("dependency_records").data);
                if(records)for(const auto& record:*records) {
                    const auto* observational=std::get_if<bool>(&record.at("observation_only").data);
                    if(observational&&*observational)continue;
                    const auto& relationship=record.at("relationship");
                    if(relationship.null())continue;
                    const auto* intervals=std::get_if<Array>(&relationship.at("intervals").data);
                    if(intervals)for(const auto& interval:*intervals) {
                        const I lo=std::max(item.at("start_ns").integer(),interval.at("start_ns").integer());
                        const I hi=std::min(item.at("end_ns").integer(),interval.at("end_ns").integer());
                        if(lo<hi)families[record.at("family").text()].emplace_back(lo,hi);
                    }
                }
                Object result;
                for(auto& [family,spans]:families) {
                    I total=0;for(const auto& [lo,hi]:interval_union(std::move(spans)))total+=hi-lo;
                    result[family]=total;
                }
                return result;
            };
            std::map<std::string,std::vector<I>> candidate_dependencies;
            for(const auto* window:measured)
                for(const auto& [family,value]:dependency_totals(*window))
                    candidate_dependencies[family].push_back(value.integer());
            Object dependencies;
            for(const auto& [family,value]:dependency_totals(first)) {
                auto delta=describe(value.integer(),candidate_dependencies[family]);
                delta["scope"]="observed_relationship_intervals";
                dependencies[family]=std::move(delta);
            }
            phase_result["dependency_families"]=std::move(dependencies);
            std::map<std::string,const Value*> focal_slices;
            std::vector<std::map<std::string,const Value*>> control_slices(measured.size());
            std::set<std::string> names;
            const auto populate=[&](const Value& window,auto& output){
                for(const auto& item:window.at("operation_state_slices").items()) {
                    auto name=item.at("name").text();names.insert(name);output.emplace(std::move(name),&item);
                }
            };
            populate(first,focal_slices);
            for(std::size_t i=0;i<measured.size();++i)populate(*measured[i],control_slices[i]);
            const auto observed_points=[](const Value& window,const char* field) {
                std::set<std::string> result;
                const auto* points=std::get_if<Array>(&window.at(field).data);
                if(points)for(const auto& point:*points)result.insert(point.text());
                return result;
            };
            const auto focal_capture=observed_points(first,"capture_points");
            const auto focal_points=observed_points(first,"window_points");
            std::vector<std::set<std::string>> control_captures,control_points;
            std::vector<bool> control_complete;
            for(const auto* window:measured) {
                control_captures.push_back(observed_points(*window,"capture_points"));
                control_points.push_back(observed_points(*window,"window_points"));
                control_complete.push_back(complete(*window));
            }
            const auto* focal_counts=std::get_if<Object>(&first.at("operation_closed_calls").data);
            if(focal_counts)for(const auto& [name,count]:*focal_counts)if(count.integer()>0)names.insert(name);
            for(const auto* window:measured)
                if(const auto* counts=std::get_if<Object>(&window->at("operation_closed_calls").data))
                    for(const auto& [name,count]:*counts)if(count.integer()>0)names.insert(name);
            Array changes,call_changes;
            const bool has_dependency=std::any_of(chain_scopes.begin(),chain_scopes.end(),
                [](const auto& scopes){return !scopes.empty();});
            for(const auto& name:names) {
                const auto local=focal_slices.find(name);
                const bool local_seen=local!=focal_slices.end();
                const bool local_absence=complete(first)&&!focal_points.count(name)&&focal_capture.count(name);
                if(focal_counts&&(focal_counts->count(name)||local_absence)) {
                    std::vector<I> values;
                    for(std::size_t i=0;i<measured.size();++i) {
                        const auto* counts=std::get_if<Object>(&measured[i]->at("operation_closed_calls").data);
                        if(!counts)continue;
                        const auto count=counts->find(name);
                        if(count!=counts->end())values.push_back(count->second.integer());
                        else if(control_complete[i]&&!control_points[i].count(name)&&control_captures[i].count(name))
                            values.push_back(0);
                    }
                    const auto found=focal_counts->find(name);
                    const I count=found==focal_counts->end()?0:found->second.integer();
                    Value calls=Object{{"name",name},{"focal_count",count},{"sample_count",I(values.size())}};
                    if(!values.empty()) {
                        const auto [least,most]=std::minmax_element(values.begin(),values.end());
                        double sum=0;for(const I v:values)sum+=double(v);
                        const double mean=sum/double(values.size());
                        calls["mean_count"]=mean;calls["min_count"]=*least;calls["max_count"]=*most;
                        calls["delta_count"]=double(count)-mean;
                    }
                    call_changes.push_back(std::move(calls));
                }
                for(const auto* state:states) {
                    std::vector<I> values;
                    bool any_control_observed=false;
                    for(std::size_t i=0;i<measured.size();++i) {
                        const auto found=control_slices[i].find(name);
                        if(found!=control_slices[i].end()) {
                            any_control_observed=true;values.push_back(found->second->at(state).integer());
                        } else if(control_complete[i]&&!control_points[i].count(name)&&
                                  control_captures[i].count(name))values.push_back(0);
                    }
                    const I current=local_seen?local->second->at(state).integer():0;
                    if(current==0&&std::none_of(values.begin(),values.end(),[](I v){return v>0;}))continue;
                    Value change=local_seen||local_absence?describe(current,values):Value(Object{{"sample_count",I(values.size())}});
                    const bool comparable=fully_observed&&(local_seen||local_absence)&&values.size()==candidates.size();
                    const auto* delta=std::get_if<double>(&change.at("delta_ns").data);
                    change["kind"]=!comparable||!delta?"observed_only":
                        !any_control_observed&&local_seen?"new_in_window":
                        !local_seen?"absent_in_window":*delta>0?"longer":*delta<0?"shorter":"same";
                    change["name"]=name;change["state"]=state;
                    if(local_seen&&!local->second->at("intervals").null())
                        change["focal_intervals"]=local->second->at("intervals").at(state);
                    if(has_dependency&&comparable&&(std::string_view(state)=="sleep_ns"||
                                                    std::string_view(state)=="blocked_ns")) {
                        const auto remainder=operation_dependency_wait::remainder(
                            local_seen?local->second:nullptr,state,chain_scopes.front());
                        std::vector<I> residual_controls;
                        for(std::size_t i=0;i<control_slices.size();++i) {
                            const auto match=control_slices[i].find(name);
                            const auto residual=operation_dependency_wait::remainder(
                                match==control_slices[i].end()?nullptr:match->second,state,chain_scopes[i+1]);
                            if(!residual.null())residual_controls.push_back(residual.integer());
                        }
                        change["outside_dependency"]=!remainder.null()&&residual_controls.size()==candidates.size()?
                            describe(remainder.integer(),residual_controls):Value(Object{{"status","intervals_unavailable"}});
                    }
                    changes.push_back(std::move(change));
                }
            }
            phase_result["work"]=std::move(changes);
            phase_result["closed_calls"]=std::move(call_changes);
            row[phase]=std::move(phase_result);
        }
        results.push_back(std::move(row));
    }
    return Object{{"schema","native-operation-frame-work/1"},{"rows",std::move(results)}};
}

Value compare_operation_evidence(const Value& request,const ControlView& control) {
    using facts::Array;using facts::Object;
    if(!request.at("operation_timelines").null())
        return timeline::compare(request.at("operation_timelines"),control);
    if(const auto* pairs=std::get_if<Array>(&request.at("frame_depth_pairs").data))
        return frame_depth::compare(*pairs,control);
    if(!request.at("operation_match_pairs").null())
        return operation_match_candidates(request.at("operation_match_pairs"),control);
    if(const auto* pairs=std::get_if<Array>(&request.at("operation_frame_work_pairs").data))
        return compare_frame_work(*pairs,control);
    if(!request.at("operation_resource_pairs").null())
        return operation_resources::compare(request.at("operation_resource_pairs"),control);
    if(!request.at("operation_local_resource_pairs").null())
        return operation_resources::compare_local(request.at("operation_local_resource_pairs"),control);
    if(!request.at("operation_file_io_pairs").null())
        return operation_resources::compare_storage(request.at("operation_file_io_pairs"),control);
    if(!request.at("operation_runnable_pairs").null())
        return operation_resources::compare_runnable(request.at("operation_runnable_pairs"),control);
    if(const auto* landmarks=std::get_if<Array>(&request.at("operation_landmarks").data))
        return operation_analysis::compare_operation_landmarks(*landmarks,control);
    if(const auto* behavior=std::get_if<Array>(&request.at("operation_behavior").data))
        return operation_analysis::compare_operation_behavior(*behavior,request.at("operation_application").text(),control);
    if(const auto* captures=std::get_if<Array>(&request.at("phase_captures").data))
        return phase_references(*captures,control);
    if(const auto* observations=std::get_if<Array>(&request.at("phase_observations").data)) {
        Array classes,unresolved;
        for(const auto& row:*observations) {
            if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation phase projection cancelled");
            const auto& id=row.at("observation_id");
            const I target=row.at("target_class_ns").integer(-1),baseline=row.at("baseline_class_ns").integer(-1);
            const I unknown=row.at("baseline_unmeasured_ns").integer(),lead=row.at("callback_to_frame_ns").integer(-1);
            const I gap=row.at("drawing_gap_ns").integer(),reference_gap=row.at("baseline_gap_ns").integer();
            const Value* strongest=nullptr;
            for(const auto& point:row.at("pre_frame_classes").items()) {
                if(point.at("running_ns").integer()<=0)continue;
                if(!strongest||point.at("running_ns").integer()>strongest->at("running_ns").integer())
                    strongest=&point;
            }
            if(strongest&&target>=0&&baseline>=0&&unknown>=0&&target-baseline>unknown) {
                classes.emplace_back(Object{{"observation_id",id},{"dominant_class",strongest->at("name")},
                    {"target_ns",target},{"baseline_ns",baseline},{"baseline_unmeasured_ns",unknown},
                    {"lower_increase_ns",target-baseline-unknown}});
            } else if(row.at("has_state_increase").integer()&&!row.at("has_named_increase").integer()&&
                      lead>=0&&gap-reference_gap>lead) {
                unresolved.emplace_back(Object{{"observation_id",id},{"drawing_gap_ns",gap},
                    {"baseline_gap_ns",reference_gap},{"callback_to_frame_ns",lead}});
            }
        }
        return Object{{"class_work_increase",std::move(classes)},{"unresolved_before_callback",std::move(unresolved)}};
    }
    if(const auto* pairs=std::get_if<Array>(&request.at("threshold_pairs").data)) {
        Array crossings;
        for(const auto& pair:*pairs) {
            if(control.cancelled&&*control.cancelled)throw std::runtime_error("threshold comparison cancelled");
            const auto& target=pair.at("target");const auto& baseline=pair.at("baseline");
            const auto* anomalous=std::get_if<bool>(&target.at("anomalous").data);
            const auto* normal=std::get_if<bool>(&baseline.at("anomalous").data);
            const auto unit=target.at("unit").text();
            if(!anomalous||!*anomalous||!normal||*normal||
               target.at("detector").text()!=baseline.at("detector").text()||
               unit!=baseline.at("unit").text()||target.at("threshold").integer()!=baseline.at("threshold").integer())
                continue;
            const I boundary=target.at("threshold").integer();
            auto crossed=pair;
            crossed["adjacent_count_crossing"]=unit=="count"&&baseline.at("value").integer()==boundary&&
                target.at("value").integer()-boundary==1;
            crossings.push_back(std::move(crossed));
        }
        return Object{{"crossings",std::move(crossings)}};
    }
    if(const auto* samples=std::get_if<Array>(&request.at("radar_samples").data)) {
        std::vector<double> baseline_rates;
        Array candidates;
        for(const auto& row:*samples) {
            if(row.at("side").text()!="baseline")continue;
            const I total=row.at("observed").integer();
            const I jank=row.at("jank").integer();
            if(total>0)baseline_rates.push_back(double(jank)/double(total));
        }
        if(!baseline_rates.empty()) {
            std::sort(baseline_rates.begin(),baseline_rates.end());
            const auto middle=baseline_rates.size()/2;
            const auto typical=(baseline_rates[middle]+baseline_rates[(baseline_rates.size()-1)/2])/2.0;
            for(const auto& row:*samples) {
                if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation evidence comparison cancelled");
                if(row.at("side").text()!="target")continue;
                const I total=row.at("observed").integer();
                const I jank=row.at("jank").integer();
                if(total>0&&double(jank)/double(total)>typical)
                    candidates.emplace_back(Object{{"source_id",row.at("source_id")},
                        {"jank",jank},{"observed",total},{"baseline_median_rate",typical},
                        {"baseline_observations",I(baseline_rates.size())}});
            }
        }
        return Object{{"schema","native-operation-radar-candidates/1"},
            {"candidates",std::move(candidates)}};
    }
    struct Sample {const Value* row; I value;};
    const auto describe=[](std::vector<Sample>& values) {
        std::stable_sort(values.begin(),values.end(),[](const auto& a,const auto& b){return a.value<b.value;});
        const auto& middle=values[values.size()/2];
        return Object{{"ns",(double(middle.value)+double(values[(values.size()-1)/2].value))/2},
            {"count",I(values.size())},{"min_ns",values.front().value},{"max_ns",values.back().value},
            {"representative",middle.row->at("id")},{"largest",values.back().row->at("id")}};
    };
    const auto difference=[](const Value& target,const Value& baseline) {
        return std::get<double>(target.at("ns").data)-std::get<double>(baseline.at("ns").data);
    };
    if(const auto* samples=std::get_if<Array>(&request.at("frame_samples").data)) {
        // The dialogue supplies only measurements from previously admitted windows.
        // An absent value counts toward coverage, never toward the distribution.
        struct Group {
            std::array<std::vector<Sample>,2> known;
            std::array<I,2> selected{};
            Value dimension;
        };
        std::map<std::string,Group> groups;
        for(const auto& row:*samples) {
            if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation evidence comparison cancelled");
            const auto side=row.at("side").text();
            if(side!="target"&&side!="baseline")throw std::invalid_argument("invalid frame sample side");
            const auto& dimension=row.at("dimension");
            auto& group=groups[dimension.json()];
            group.dimension=dimension;
            const auto index=side=="baseline";
            ++group.selected[index];
            if(const auto* ns=std::get_if<I>(&row.at("ns").data);ns&&*ns>=0)
                group.known[index].push_back({&row,*ns});
        }
        const auto direction=[](double delta){return delta>0?"higher":delta<0?"lower":"equal";};
        Array distributions;
        for(auto& entry:groups) {
            auto& group=entry.second;
            Object item{{"dimension",std::move(group.dimension)}};
            for(int i=0;i<2;++i) {
                if(!group.selected[i])continue;
                auto& values=group.known[i];
                Object stats{{"count",I(0)}};
                if(!values.empty()) {
                    stats=describe(values);
                    stats["smallest"]=values.front().row->at("id");
                }
                stats["selected"]=group.selected[i];
                item[i?"baseline":"target"]=std::move(stats);
            }
            if(!group.known[0].empty()&&!group.known[1].empty()) {
                const auto delta=difference(item.at("target"),item.at("baseline"));
                item["delta_ns"]=delta;
                item["direction"]=direction(delta);
            }
            distributions.emplace_back(std::move(item));
        }
        // Hold every other dimension and the side fixed. With more than two
        // levels show the span, never an inferred trend or a paired delta.
        Array comparisons;
        if(const auto* axes=std::get_if<Array>(&request.at("contrast_axes").data))
        for(const auto& axis:*axes) {
            const auto key=axis.text();
            std::map<std::string,std::vector<I>> strata;
            for(I i=0;i<I(distributions.size());++i) {
                const auto& dim=distributions[i].at("dimension");
                if(dim.at(key).null()||dim.at(key).json()=="\"\"")continue;
                auto fixed=std::get<Object>(dim.data);
                fixed.erase(key);
                strata[Value(std::move(fixed)).json()].push_back(i);
            }
            for(const auto& entry:strata)for(const char* side:{"target","baseline"}) {
                I first=-1,last=-1,count=0;
                for(auto i:entry.second) {
                    const auto& stat=distributions[i].at(side);
                    if(stat.null()||!stat.at("count").integer())continue;
                    if(first<0||difference(stat,distributions[first].at(side))>0)first=i;
                    if(last<0||difference(stat,distributions[last].at(side))<=0)last=i;
                    ++count;
                }
                if(count<2)continue;
                const auto delta=difference(distributions[first].at(side),distributions[last].at(side));
                comparisons.emplace_back(Object{{"axis",axis},{"side",side},{"levels",count},
                    {"left",first},{"right",last},{"delta_ns",delta},{"direction",direction(delta)}});
            }
        }
        return Object{{"schema","native-frame-sample-distributions/1"},{"metrics",std::move(distributions)},
                      {"comparisons",std::move(comparisons)}};
    }
    const auto* rows=std::get_if<Array>(&request.at("records").data);
    if(!rows)throw std::invalid_argument("operation evidence requires execution records");
    Array result;
    for(const char* metric:{"operation_ns","frame_ns","running_ns","runnable_ns","sleep_ns","blocked_ns"}) {
        std::array<std::vector<Sample>,2> sides;
        for(const auto& row:*rows) {
            if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation evidence comparison cancelled");
            const auto side=row.at("side").text();
            if(side!="target"&&side!="baseline")throw std::invalid_argument("invalid operation evidence side");
            const auto* v=std::get_if<I>(&row.at(metric).data);
            if(v&&*v>=0)sides[side=="baseline"].push_back({&row,*v});
        }
        if(sides[0].empty()||sides[1].empty())continue;
        const Value target=describe(sides[0]),baseline=describe(sides[1]);
        const auto delta=difference(target,baseline);
        result.emplace_back(Object{{"metric",metric},{"target",target},{"baseline",baseline},{"delta_ns",delta}});
    }
    Object output{{"schema","native-operation-evidence-comparison/1"},{"metrics",std::move(result)}};
    if(const auto* sides=std::get_if<Array>(&request.at("state_slices").data);sides&&sides->size()==2) {
        const auto* target=std::get_if<Array>(&(*sides)[0].data);
        const auto* baseline=std::get_if<Array>(&(*sides)[1].data);
        if(!target||!baseline)throw std::invalid_argument("expected two state slice arrays");
        const auto metric=request.at("state_metric").text();
        if(metric!="running_ns"&&metric!="runnable_ns"&&metric!="sleep_ns"&&metric!="blocked_ns")
            throw std::invalid_argument("invalid slice state metric");
        const auto unknown=request.at("baseline_unmeasured_ns").integer();
        std::map<std::string,const Value*> prior;
        for(const auto& row:*baseline)prior.emplace(row.at("name").text(),&row);
        Array changes;
        for(const auto& row:*target) {
            if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation evidence comparison cancelled");
            const auto found=prior.find(row.at("name").text());
            if(found==prior.end())continue;
            const I delta=row.at(metric).integer()-found->second->at(metric).integer();
            if(delta>unknown)changes.emplace_back(Object{{"name",row.at("name")},{"delta_ns",delta},
                {"min_delta_ns",delta-unknown},
                {"target",row},{"baseline",*found->second}});
        }
        std::stable_sort(changes.begin(),changes.end(),[](const auto& a,const auto& b){
            return a.at("delta_ns").integer()>b.at("delta_ns").integer();
        });
        if(changes.size()>3)changes.resize(3);
        output["state_slices"]=std::move(changes);
    }
    return output;
}

template<class Visitor>
static void visit_window_states(const facts::Store& store,I tid,I start,I end,const ControlView& control,Visitor visit) {
    const auto& states=store.state_rows(tid);
    auto row=std::upper_bound(states.begin(),states.end(),start,[](I stamp,const auto& value){return stamp<value.end();});
    for(;row!=states.end()&&row->start()<end;++row) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation evidence cancelled");
        const I first=std::max(start,row->start()),last=std::min(end,row->end());
        if(first<last)visit(*row,first,last);
    }
}

static Value operation_scheduler_evidence(const facts::Store& store,I tid,I start,I end,
        const ControlView& control,Object* intervals=nullptr,I detail_min_ns=0) {
    std::array<I,5> totals{};
    I covered=0;
    std::array<Array,5> scheduler_intervals;
    visit_window_states(store,tid,start,end,control,[&](const facts::State& row,I first,I last) {
        if(row.kind<1||row.kind>4)return;
        const I duration=last-first;
        totals[std::size_t(row.kind)]+=duration;covered+=duration;
        if(intervals&&duration>=detail_min_ns)scheduler_intervals[std::size_t(row.kind)].emplace_back(Array{first,last});
    });
    if(intervals)*intervals=Object{{"running_ns",std::move(scheduler_intervals[1])},
        {"runnable_ns",std::move(scheduler_intervals[2])},{"sleep_ns",std::move(scheduler_intervals[3])},
        {"blocked_ns",std::move(scheduler_intervals[4])}};
    return Object{{"covered_ns",covered},{"running_ns",totals[1]},
        {"runnable_ns",totals[2]},{"sleep_ns",totals[3]},{"blocked_ns",totals[4]}};
}

static void classify_callback_runnable(Value& row,I duration,I covered,I measured,I threshold) {
    row["covered_ns"]=covered;row["measured_ns"]=measured;
    if(covered!=duration)row["reason"]="scheduler_coverage_incomplete";
    else row["status"]=measured>=threshold?"confirmed":"excluded";
}

static void measure_callback_runnable(Value& row,const facts::Store& store,I tid,I start,I end,
        I threshold,const ControlView& control) {
    I covered=0,measured=0;
    Array intervals;
    visit_window_states(store,tid,start,end,control,[&](const facts::State& state,I a,I b) {
        if(state.kind<1||state.kind>5)return;
        covered+=b-a;
        if(state.kind==2){measured+=b-a;intervals.emplace_back(Array{a,b});}
    });
    row["runnable_intervals_ns"]=std::move(intervals);
    classify_callback_runnable(row,end-start,covered,measured,threshold);
}

static Value measure_callback_locks(const facts::Store& store,I tid,const facts::Function& root,
        const ControlView& control) {
    Array waits;
    const auto& calls=store.function_rows(tid);
    const auto& wakes=store.wake_rows(tid);
    for(auto it=std::lower_bound(calls.begin(),calls.end(),root.start(),
            [](const facts::Function& f,I t){return f.start()<t;});it!=calls.end()&&it->start()<root.end();++it) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("frame lock evidence cancelled");
        const auto& call=*it;
        if(!call.closed||call.asynchronous||call.end()<=call.start()||call.end()>root.end()||
                call.line<=root.line||call.end_line>=root.end_line)continue;
        const char* name=call.name().data();
        const auto length=call.name().size();
        I fields[14]{};
        if(perfsage_lock_markers(&name,&length,1,fields))throw std::runtime_error("invalid lock marker");
        if(!fields[0])continue;
        const auto field=[&](int position)->Value {
            return fields[position+1]?Value(call.name().substr(fields[position],fields[position+1])):Value{};
        };
        I covered=0,blocked=0;
        Array intervals;
        visit_window_states(store,tid,call.start(),call.end(),control,[&](const facts::State& state,I begin,I end) {
            if(state.kind<1||state.kind>5)return;
            covered+=end-begin;
            if(state.kind<3)return;
            blocked+=end-begin;
            Value segment=Object{{"start_ns",begin},{"end_ns",end},{"begin_line",state.line()},
                {"end_line",state.end_line()},{"state",state.kind==3?"S":state.kind==4?"D":"IOWait"},
                {"wake_line",Value{}}};
            auto wake=std::lower_bound(wakes.begin(),wakes.end(),end,
                [](const facts::Wake& w,I stamp){return w.stamp<stamp;});
            for(;wake!=wakes.end()&&wake->stamp==end;++wake)
                if(wake->wait_line()==state.line()&&wake->wakee==tid) {segment["wake_line"]=wake->line();break;}
            intervals.push_back(std::move(segment));
        });
        const auto reported=fields[5]?field(4):field(8);
        const auto owner_name=field(6);
        I owner_id=0;
        const auto raw=reported.text();
        const auto parsed=std::from_chars(raw.data(),raw.data()+raw.size(),owner_id);
        Value owner_host,holder_source=reported.null()?Value{}:Value("contention_payload");
        if(parsed.ec==std::errc{}&&parsed.ptr==raw.data()+raw.size()&&call.pid>0&&store.process_id(tid)) {
            const auto owner=perfsage::analysis::resolve_lock_owner(store,tid,call.pid,owner_id,
                owner_name.text(),call.start(),call.end());
            if(owner.source=="contention_payload"||owner.source=="ns_span_derivation") {
                owner_host=owner.thread_id;holder_source=owner.source;
            }
        }
        waits.emplace_back(Object{{"marker",call.name()},{"start_ns",call.start()},{"end_ns",call.end()},
            {"waiter_tid",tid},{"begin_line",call.line},{"end_line",call.end_line},
            {"owner_name",owner_name},{"owner_tid_raw",reported},{"owner_host_tid",owner_host},
            {"holder_source",holder_source},
            {"wait_site",field(12)},{"holder_site",field(10)},{"blocked_intervals",std::move(intervals)},
            {"blocked_ns",covered==call.end()-call.start()?Value(blocked):Value{}}});
    }
    return Object{{"schema","native-frame-lock-evidence/1"},{"status","ready"},
        {"callback",Object{{"name",root.name()},{"thread_id",tid},{"start_ns",root.start()},{"end_ns",root.end()},
            {"begin_line",root.line},{"end_line",root.end_line}}},{"waits",std::move(waits)}};
}

static Value workbench_trace_overview(const facts::Store& store,I start,I end,const ControlView& control) {
    struct Candidate { I tid; const facts::Function* call; const char* layer; };
    std::vector<Candidate> longest;
    I count=0;
    constexpr std::size_t max_candidates=4;
    const auto slower=[](const Candidate& a,const Candidate& b) {
        return std::make_tuple(a.call->start()-a.call->end(),a.call->start(),a.tid,a.call->line)<
               std::make_tuple(b.call->start()-b.call->end(),b.call->start(),b.tid,b.call->line);
    };
    for(const auto& [tid,calls]:store.function_threads())for(const auto& call:calls) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("Workbench Trace overview cancelled");
        if(!call.closed||call.asynchronous||call.start()<start||call.end()>end||call.end()<=call.start())continue;
        const char* layer=nullptr;
        if(perfsage::analysis::application_frame_identity(call.name())>=0)layer="android";
        else if(std::regex_search(call.name(),harmony_receive_frame(render_service_name(store.thread_name(call.pid)))))
            layer="harmony";
        if(!layer)continue;
        ++count;
        const Candidate candidate{tid,&call,layer};
        const auto position=std::lower_bound(longest.begin(),longest.end(),candidate,slower);
        if(longest.size()==max_candidates&&position==longest.end())continue;
        longest.insert(position,candidate);
        if(longest.size()>max_candidates)longest.pop_back();
    }
    Array callbacks;
    for(const auto& candidate:longest) {
        const auto& call=*candidate.call;
        auto result=measure_callback_locks(store,candidate.tid,call,control);
        result["callback"]["layer"]=candidate.layer;
        result["scheduler"]=operation_scheduler_evidence(store,candidate.tid,call.start(),call.end(),control);
        callbacks.emplace_back(std::move(result));
    }
    return Object{{"callback_count",count},{"callbacks",std::move(callbacks)}};
}

static Value sample_frame_callback(const facts::Store* store,const Value& source,
        const Value& sample,const ControlView& control) {
    const auto platform=source.at("frame_platform").null()?source.at("platform").text():source.at("frame_platform").text();
    const bool android=platform=="aosp"||platform=="android"||platform=="guest";
    const bool harmony=platform=="harmony"||platform=="openharmony";
    const auto original=sample.at("source_integrity_status").text();
    const I threshold=sample.at("threshold_ns").integer();
    Array frames;
    for(const auto& selected:sample.at("frames").items()) {
        const I first=selected.at("start_ns").integer(),last=selected.at("end_ns").integer();
        const I tid=selected.at("thread_id").integer(),id=selected.at("frame_id").integer();
        Value row=Object{{"thread_id",tid},{"frame_id",id},{"start_ns",first},{"end_ns",last},
            {"status","insufficient"},{"measured_ns",Value()}};
        if(original=="loss_observed"||(store&&!facts::trace_integrity_complete(*store)))
            row["reason"]="trace_capture_integrity_incomplete";
        else if(original!="not_reported"&&original!="complete")
            row["reason"]="source_integrity_unavailable";
        else if(!store) {
            const I measured=selected.at("measured_ns").integer(-1);
            if(measured<0||measured>last-first)
                throw std::invalid_argument("saved callback measurement exceeds its closed interval or is missing");
            classify_callback_runnable(row,last-first,last-first,measured,threshold);
        }
        const bool locks=sample.at("kind").text()=="frame_lock_evidence";
        if(!store||!row.at("reason").null()){
            if(locks)return Object{{"schema","native-frame-lock-evidence/1"},{"status","insufficient"},
                {"reason",row.at("reason")},{"waits",Array{}}};
            frames.push_back(std::move(row));continue;
        }
        const auto& calls=store->function_rows(tid);
        auto call=std::lower_bound(calls.begin(),calls.end(),first,
            [](const auto& f,I stamp){return f.start()<stamp;});
        const facts::Function* marker=nullptr;
        for(;call!=calls.end()&&call->start()==first;++call) {
            if(!call->closed||call->asynchronous||call->end()!=last)continue;
            I captured=-1;
            if(android)captured=perfsage::analysis::application_frame_identity(call->name());
            else if(harmony) {
                std::smatch match;
                const auto& pattern=harmony_receive_frame(render_service_name(store->thread_name(call->pid)));
                if(std::regex_search(call->name(),match,pattern)) {
                    const auto digits=match[1].str();
                    std::from_chars(digits.data(),digits.data()+digits.size(),captured);
                }
            }
            if(captured!=id)continue;
            if(marker){row["reason"]="ambiguous_closed_anchor";marker=nullptr;break;}
            marker=&*call;
        }
        if(!marker) {
            if(row.at("reason").null())row["reason"]="closed_anchor_not_found";
            if(locks)return Object{{"schema","native-frame-lock-evidence/1"},{"status","insufficient"},
                {"reason",row.at("reason")},{"waits",Array{}}};
        } else {
            if(locks)return measure_callback_locks(*store,tid,*marker,control);
            row["callback"]=marker->name();row["callback_clip_lines"]=Array{marker->line,marker->end_line};
            measure_callback_runnable(row,*store,tid,first,last,threshold,control);
        }
        frames.push_back(std::move(row));
    }
    return Object{{"schema","native-frame-issue-sample/1"},{"frames",std::move(frames)}};
}

static Value replay_frame_thread_runnable(const facts::Store& store,const FrameDirectory& directory,
        const Value& source,const Value& rule,I start,I end,const ControlView& control) {
    const auto& seed=rule.at("seed");
    const I tid=seed.at("thread_id").integer(),id=seed.at("frame_id").integer(-1);
    const I first=seed.at("start_ns").integer(-1),last=seed.at("end_ns").integer(-1);
    const I threshold=rule.at("threshold_ns").integer();
    if(rule.at("kind").text()!="frame_thread_runnable_at_least"||threshold<=0||
            tid<=0||id<0||first<start||last<=first||last>end)
        throw std::invalid_argument("invalid frame Runnable replay rule or seed outside the requested range");
    const auto& coverage=directory.diagnostics.at("source_frame_completeness").at("0");
    const bool intact=facts::trace_integrity_complete(store);
    const auto* scanned=std::get_if<bool>(&coverage.at("scan_complete").data);
    const bool inside_capture=start>=store.first&&end<=store.last;
    const bool catalogue_complete=scanned&&*scanned&&inside_capture&&
        coverage.at("incomplete_threads").at(std::to_string(tid)).null()&&intact;
    const auto& calls=store.function_rows(tid);
    const auto anchor=std::find_if(directory.rows.begin(),directory.rows.end(),[&](const auto& frame){
        return frame.tid==tid&&frame.frame_identity==id&&frame.start_ns==first&&frame.end_ns==last&&frame.source_call>=0;
    });
    Value out=Object{{"schema","native-frame-issue-replay/1"},{"status","seed_unverified"},
        {"scope",Object{{"source_id",source.at("source_id")},{"thread_id",tid},{"start_ns",start},{"end_ns",end},
            {"denominator","observed_same_thread_callbacks_excluding_seed"},{"window","closed_frame_callback"},
            {"platform",source.at("platform")},{"source_start_ns",store.first},{"source_end_ns",store.last},
            {"request_inside_capture",inside_capture}}},
        {"catalogue_complete",catalogue_complete},{"trace_integrity",store.metadata.at("trace_integrity")},
        {"threshold_ns",threshold}};
    if(anchor==directory.rows.end()) {
        out["seed"]=seed;out["seed"]["status"]="insufficient";out["seed"]["reason"]="closed_anchor_not_found";
        return out;
    }
    const bool guest=source.at("platform").text()=="guest"||source.at("analysis_platform").text()=="guest"||
        source.at("frame_platform").text()=="guest";
    out["scope"]["callback_platform"]=anchor->frame_platform==1?"aosp":"harmony";
    out["scope"]["scheduler_domain"]=guest?"host_or_guest_unresolved":"observed_thread";
    const auto judge=[&](const FrameDirectoryRow& frame)->Value {
        Value row=Object{{"frame_id",frame.frame_identity},{"thread_id",tid},{"start_ns",frame.start_ns},
            {"end_ns",frame.end_ns},{"status","insufficient"},{"measured_ns",Value()}};
        if(frame.source_call<0||frame.frame_identity<0){row["reason"]="unverified_callback_identity";return row;}
        if(frame.end_ns>end){row["reason"]="callback_outside_scan_end";return row;}
        const auto& marker=calls.at(std::size_t(frame.source_call));
        row["callback"]=marker.name();
        row["callback_source_lines"]=Array{marker.line,marker.end_line};
        if(!intact){row["reason"]="trace_capture_integrity_incomplete";return row;}
        measure_callback_runnable(row,store,tid,frame.start_ns,frame.end_ns,threshold,control);
        return row;
    };
    out["seed"]=judge(*anchor);
    if(out.at("seed").at("status").text()!="confirmed")return out;
    const auto pid=calls.at(std::size_t(anchor->source_call)).pid;
    std::set<std::tuple<I,I,I>> seen{{first,last,id}};
    I confirmed=0,excluded=0,insufficient=0;
    Array frames;
    for(const auto& frame:directory.rows) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("frame issue replay cancelled");
        if(frame.tid!=tid||frame.frame_platform!=anchor->frame_platform||frame.start_ns<start||frame.start_ns>=end)continue;
        if(frame.source_call>=0&&calls.at(std::size_t(frame.source_call)).pid!=pid)continue;
        if(!seen.emplace(frame.start_ns,frame.end_ns,frame.frame_identity).second)continue;
        auto row=judge(frame);
        const auto status=row.at("status").text();
        if(status=="confirmed")++confirmed;else if(status=="excluded")++excluded;else ++insufficient;
        frames.push_back(std::move(row));
    }
    out["status"]="ok";out["confirmed"]=confirmed;out["excluded"]=excluded;out["insufficient"]=insufficient;
    out["frames"]=std::move(frames);
    return out;
}

static Value operation_layout_to_draw(const facts::Store& store,I tid,const facts::Function& root,
                                      const Value& frame_work,const ControlView& control,I detail_min_ns) {
    const auto& calls=store.function_rows(tid);
    const auto first=std::lower_bound(calls.begin(),calls.end(),root.start(),
        [](const auto& call,I stamp){return call.start()<stamp;});
    const facts::Function* traversal=nullptr;
    const facts::Function* layout=nullptr;
    const facts::Function* draw=nullptr;
    for(auto call=first;call!=calls.end()&&call->start()<root.end();++call) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation milestone cancelled");
        if(&*call==&root||call->asynchronous)continue;
        const bool begin_traversal=call->name()=="traversal";
        const bool begin_layout=call->name()=="layout";
        const bool begin_draw=call->name().rfind("draw-VRI[",0)==0;
        if(!begin_traversal&&!begin_layout&&!begin_draw)continue;
        if(!call->closed||call->end()<=call->start()||call->end()>root.end())
            return Object{{"status","milestone_boundary_unavailable"}};
        auto& point=begin_traversal?traversal:begin_layout?layout:draw;
        if(point)return Object{{"status","milestone_identity_ambiguous"}};
        point=&*call;
    }
    if(!traversal||!layout||!draw||layout->start()<traversal->start()||
            layout->end()>=draw->start()||draw->end()>traversal->end())
        return Object{{"status","milestone_boundary_unavailable"}};
    const auto bracket=draw->name().find(']',9);
    if(bracket==std::string::npos||bracket==9)
        return Object{{"status","milestone_identity_ambiguous"}};
    const I start=layout->end(),end=draw->start();
    if(end-start<detail_min_ns)return Object{{"status","short_detail_window"}};
    auto scheduler=operation_scheduler_evidence(store,tid,start,end,control);
    const I running=scheduler.at("running_ns").integer();
    Array points;
    I attributed=0;
    std::map<std::string_view,I> closed_calls;
    for(auto call=std::lower_bound(first,calls.end(),start,
            [](const auto& value,I stamp){return value.start()<stamp;});
            call!=calls.end()&&call->start()<end;++call) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation milestone cancelled");
        if(call->closed&&!call->asynchronous&&call->start()<call->end()&&call->end()<=end)
            ++closed_calls[call->name()];
    }
    for(const auto& slice:frame_work.at("operation_state_slices").items()) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation milestone cancelled");
        if(slice.at("running_ns").integer()==0||slice.at("end_ns").integer()<=start||
                slice.at("start_ns").integer()>=end)continue;
        I elapsed=0;
        for(const auto& span:slice.at("intervals").at("running_ns").items()) {
            const auto& bounds=span.items();
            elapsed+=std::max(I(0),std::min(end,bounds[1].integer())-std::max(start,bounds[0].integer()));
        }
        if(!elapsed)continue;
        const auto name=slice.at("name").text();
        const auto* art_class=std::get_if<bool>(&slice.at("art_class_descriptor").data);
        const char* category=name==traversal->name()?"traversal":
            art_class&&*art_class?"class_definition":
            name.rfind("Lock contention on ",0)==0?"art_contention":"other";
        const auto count=closed_calls.find(name);
        points.emplace_back(Object{{"name",name},{"category",category},{"running_ns",elapsed},
            {"closed_count",count==closed_calls.end()?I(0):count->second}});
        attributed+=elapsed;
    }
    return Object{{"status","observed"},{"window",draw->name().substr(9,bracket-9)},
        {"start_ns",start},{"end_ns",end},{"start_point",layout->name()},{"end_point",draw->name()},
        {"start_line",layout->end_line},{"end_line",draw->line},{"line_basis","measurement_input"},
        {"operation_scheduler",std::move(scheduler)},
        {"cpu_work",Object{{"unmarked_running_ns",running-attributed},{"points",std::move(points)}}},
        {"trace_integrity",store.metadata.at("trace_integrity")}};
}

static Value operation_window_evidence(const facts::Store& store,I tid,I start,I end,
        bool aosp_scope,const ControlView& control,bool trace_waits=false,bool exact_work=false,I detail_min_ns=0) {
    const auto check=[&](){if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation evidence cancelled");};
    Value result=Object{};
    Object scheduler_intervals;
    result["operation_scheduler"]=operation_scheduler_evidence(store,tid,start,end,control,
                                                               exact_work?&scheduler_intervals:nullptr,detail_min_ns);
    if(exact_work)result["operation_scheduler_intervals"]=std::move(scheduler_intervals);
    const auto& states=store.state_rows(tid);
    // An interval contributes at most once, to the innermost synchronous
    // slice. Inclusive parents would count the same running time again.
    const auto& calls=store.function_rows(tid);
    struct Edge {I stamp; std::size_t call; bool begin;};
    std::vector<Edge> edges;
    std::set<std::string> work_points;
    std::map<std::string,I> closed_calls;
    for(std::size_t i=0;i<calls.size()&&calls[i].start()<end;++i) {
        check();
        const auto& call=calls[i];
        if(exact_work&&!call.asynchronous&&(call.start()>=start||(call.closed&&call.end()>start)))
            work_points.insert(call.name());
        if(exact_work&&!call.asynchronous&&call.closed&&start<=call.start()&&call.start()<call.end()&&call.end()<=end)
            ++closed_calls[call.name()];
        if(call.closed&&!call.asynchronous&&call.end()>start&&call.end()>call.start()) {
            edges.push_back({std::max(start,call.start()),i,true});
            edges.push_back({std::min(end,call.end()),i,false});
        }
    }
    std::sort(edges.begin(),edges.end(),[](const auto& a,const auto& b){return a.stamp<b.stamp;});
    std::set<std::pair<I,std::size_t>> active;
    struct Slice {
        std::array<I,5> state{};
        std::array<std::vector<Span>,5> spans;
        I first=0,last=0,art_running=0;
        ArtLoad art;
    };
    std::map<std::string,Slice> slices;
    auto state=std::upper_bound(states.begin(),states.end(),start,[](I stamp,const auto& value){return stamp<value.end();});
    I previous=start;
    for(const auto& edge:edges) {
        check();
        if(previous<edge.stamp&&!active.empty()) {
            const auto& call=calls[active.rbegin()->second];
            for(;state!=states.end()&&state->end()<=previous;++state){}
            for(auto s=state;s!=states.end()&&s->start()<edge.stamp;++s) {
                const auto lo=std::max(previous,s->start()),hi=std::min(edge.stamp,s->end());
                if(s->kind<1||s->kind>4||lo>=hi)continue;
                auto& slice=slices[call.name()];
                if(slice.last==0) {
                    slice.first=lo;
                    if(aosp_scope)slice.art=art_load(call.name());
                }
                if(slice.art.family&&s->kind==1&&slice.art.matches(call,calls))
                    slice.art_running+=hi-lo;
                slice.state[std::size_t(s->kind)]+=hi-lo;slice.last=hi;
        if(exact_work) {
                    auto& spans=slice.spans[std::size_t(s->kind)];
                    if(!spans.empty()&&spans.back().second==lo)spans.back().second=hi;
                    else spans.emplace_back(lo,hi);
                }
            }
        }
        const auto key=std::make_pair(calls[edge.call].start(),edge.call);
        if(edge.begin)active.insert(key);else active.erase(key);
        previous=edge.stamp;
    }
    Array details;
    I art_class_running=0,art_pause=0;
    Object art_running;
    Array callbacks;
    for(const auto& call:calls) {
        if(call.start()>=end)break;
        if(call.start()<start)continue;
        if(call.name().rfind("Choreographer#onVsync ",0)==0||
                call.name()=="Choreographer#scheduleVsyncLocked"||
                call.name().rfind("Choreographer#doFrame - resynced to ",0)==0)
            callbacks.emplace_back(Object{{"name",call.name()},{"start_ns",call.start()}});
        if(call.closed&&call.name()=="FullSuspendCheck")
            art_pause+=std::min(end,call.end())-call.start();
    }
    for(const auto& [name,slice]:slices) {
        if(slice.art_running) {
            auto& total=art_running[slice.art.family];
            total=total.integer()+slice.art_running;
            if(slice.art.descriptor)art_class_running+=slice.art_running;
        }
        details.emplace_back(Object{{"name",name},{"running_ns",slice.state[1]},
            {"runnable_ns",slice.state[2]},{"sleep_ns",slice.state[3]},{"blocked_ns",slice.state[4]},
            {"start_ns",slice.first},{"end_ns",slice.last}});
        if(trace_waits&&slice.art.descriptor&&slice.art_running==slice.state[1])
            details.back()["art_class_descriptor"]=true;
        if(exact_work) {
            constexpr std::array<const char*,4> names{"running_ns","runnable_ns","sleep_ns","blocked_ns"};
            Object intervals;
            for(std::size_t i=0;i<names.size();++i) {
                Array bounds;
                for(const auto& [lo,hi]:slice.spans[i+1])
                    if(hi-lo>=detail_min_ns)bounds.emplace_back(Array{lo,hi});
                intervals.emplace(names[i],std::move(bounds));
            }
            details.back()["intervals"]=std::move(intervals);
        }
    }
    result["operation_state_slices"]=std::move(details);
    if(exact_work) {
        result["window_points"]=Array(work_points.begin(),work_points.end());
        Object counts;
        for(const auto& [name,count]:closed_calls)counts[name]=count;
        result["operation_closed_calls"]=std::move(counts);
    }
    result["operation_callback_observations"]=std::move(callbacks);
    if(aosp_scope)
        result["operation_art_observations"]=Object{{"class_descriptor_exclusive_running_ns",art_class_running},
            {"mechanism_exclusive_running_ns",std::move(art_running)},{"full_suspend_check_ns",art_pause}};
    if(trace_waits) {
        Array waits;
        const auto& wakes=store.wake_rows(tid);
        auto wake=std::lower_bound(wakes.begin(),wakes.end(),start,[](const auto& value,I time){
            return value.stamp<time;});
        for(;wake!=wakes.end()&&(wake->stamp<end||(exact_work&&wake->stamp==end));++wake) {
            check();
            if(wake->wait_start<0||wake->wait_start>=wake->stamp||
               wake->stamp-std::max(start,wake->wait_start)<detail_min_ns)continue;
            const auto* name=store.thread_name(wake->waker());
            waits.emplace_back(Object{{"start_ns",wake->wait_start},{"end_ns",wake->stamp},
                {"waker_tid",wake->waker()},{"waker_name",name?Value(*name):Value()},
                {"state",I(wake->state)},{"state_source_line",wake->wait_line()},
                {"wakeup_source_line",wake->line()}});
        }
        result["wakeup_observations"]=std::move(waits);
    }
    return result;
}

static void project_operation_longest_wait(Value& details,const facts::Store& store,I start,
                                           const ControlView& control) {
    const auto& wakes=details.at("wakeup_observations").items();
    const Value* longest=nullptr;
    I duration=0;
    for(const auto& wake:wakes) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation wait cancelled");
        const I span=wake.at("end_ns").integer()-std::max(start,wake.at("start_ns").integer());
        if(span>duration) {duration=span;longest=&wake;}
    }
    if(longest) {
        auto wait=*longest;
        const auto waker=wait.at("waker_tid").integer();
        const auto first=std::max(start,wait.at("start_ns").integer());
        if(waker>0)wait["waker_scheduler"]=operation_scheduler_evidence(
            store,waker,first,wait.at("end_ns").integer(),control);
        details["operation_longest_observed_wait"]=std::move(wait);
    }
    std::get<Object>(details.data).erase("wakeup_observations");
}

static Value workbench_detector_evidence(const SourceSet& sources,const facts::Store& store,
                                         const Value& policy,I start,I end,const ControlView& control) {
    const auto plan=plan_scopes(sources,Object{{"kind","trace"},{"metrics",Array{}},{"rows",Array{}}},policy,control);
    struct Group { I count=0,duration=0,best=0; const ScopeDescriptor* representative=nullptr; };
    std::map<std::pair<std::string,std::string>,Group> groups;
    std::set<std::tuple<I,I,I>> observed;
    I unknown=0;
    const auto mode=policy.at("jank_detection").at("mode").text();
    for(const auto& scope:plan.scopes) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("Workbench detector evidence cancelled");
        if(scope.tid<=0||scope.start_ns<start||scope.end_ns>end||scope.end_ns<=scope.start_ns)continue;
        if(!observed.emplace(scope.tid,scope.start_ns,scope.end_ns).second)continue;
        const auto states=operation_scheduler_evidence(store,scope.tid,scope.start_ns,scope.end_ns,control);
        const auto wall=scope.end_ns-scope.start_ns;
        if(states.at("covered_ns").integer()!=wall) {++unknown;continue;}
        const std::array<I,3> durations{states.at("running_ns").integer(),states.at("runnable_ns").integer(),
            states.at("sleep_ns").integer()+states.at("blocked_ns").integer()};
        const auto largest=std::max_element(durations.begin(),durations.end());
        const char* keys[]={"running","runnable","waiting"};
        const auto& metric=scope.observation.at("metric");
        const auto& metadata=(metric.null()?scope.observation:metric).at("scope");
        auto platform=metadata.at("application_environment").text();
        if(platform.empty())platform=metadata.at("platform").text();
        if(platform.empty())platform=mode=="present_fence"?"display":"unknown";
        auto& group=groups[{platform,keys[largest-durations.begin()]}];
        ++group.count;group.duration+=*largest;
        if(*largest>group.best) {group.best=*largest;group.representative=&scope;}
    }
    std::vector<const decltype(groups)::value_type*> ordered;
    for(const auto& entry:groups)ordered.push_back(&entry);
    std::stable_sort(ordered.begin(),ordered.end(),[](const auto* a,const auto* b){
        return std::tie(a->second.duration,a->second.count)>std::tie(b->second.duration,b->second.count);});
    Array summary;
    for(std::size_t i=0;i<ordered.size();++i) {
        const auto& [key,group]=*ordered[i];
        auto row=Object{{"platform",key.first},{"state",key.second},{"count",group.count}};
        if(i<3) {
            const auto& scope=*group.representative;
            const bool waits=key.second=="waiting";
            auto detail=operation_window_evidence(store,scope.tid,scope.start_ns,scope.end_ns,
                                                   key.first=="aosp"||key.first=="guest",control,waits);
            if(waits)project_operation_longest_wait(detail,store,scope.start_ns,control);
            auto& slices=std::get<Array>(detail["operation_state_slices"].data);
            const auto* active=key.second=="running"?"running_ns":"runnable_ns";
            const auto score=[waits,active](const Value& slice) {
                if(waits)return slice.at("sleep_ns").integer()+slice.at("blocked_ns").integer();
                return slice.at(active).integer();
            };
            const auto keep=std::min(std::size_t(3),slices.size());
            std::partial_sort(slices.begin(),slices.begin()+keep,slices.end(),[&](const auto& a,const auto& b){
                return score(a)>score(b);});
            slices.resize(keep);
            detail["thread_id"]=scope.tid;detail["start_ns"]=scope.start_ns;detail["end_ns"]=scope.end_ns;
            row["representative"]=std::move(detail);
        }
        summary.emplace_back(std::move(row));
    }
    return Object{{"mode",mode},{"metric_count",I(plan.metrics.items().size())},
        {"window_count",I(observed.size())},{"unmeasured_window_count",unknown},
        {"frame_inventory",plan.frame_inventory},{"groups",std::move(summary)}};
}

// The caller may be a normal control frame. Bind the worker to the exact
// caller sleep, the enclosing point and the same process before reading it.
static void attach_operation_render_wait(const facts::Store& store,I tid,Value& wake,
                                         const ControlView& control,bool explicit_post_only) {
    if(wake.at("waker_name").text()!="RenderThread")return;
    const I worker=wake.at("waker_tid").integer(),a=wake.at("start_ns").integer(),b=wake.at("end_ns").integer();
    const auto* main=store.process_id(tid);
    const auto* render=store.process_id(worker);
    if(!main||!render||*main!=*render)return;
    const facts::Function* enclosing=nullptr;
    for(const auto& call:store.function_rows(tid)) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation render wait cancelled");
        if(call.start()>a)break;
        if(call.closed&&!call.asynchronous&&call.end()>=b&&
           (!enclosing||call.end()-call.start()<enclosing->end()-enclosing->start()))enclosing=&call;
    }
    if(!enclosing||(explicit_post_only&&enclosing->name()!="postAndWait"))return;
    wake["waiting_marker"]=Object{{"name",enclosing->name()},{"source_line",enclosing->line},
        {"start_ns",enclosing->start()},{"end_ns",enclosing->end()}};
    auto work=operation_window_evidence(store,worker,a,b,true,control);
    wake["waker_scheduler"]=std::move(work["operation_scheduler"]);
    wake["waker_state_slices"]=std::move(work["operation_state_slices"]);
}

// Scoped to one source lease. The last synchronous bind before end also
// answers every frame in (marker.start, end], even across repeated windows.
struct BindPrefix {
    const facts::Store& store;
    I thread=0,end=0;
    const facts::Function* marker=nullptr;

    Value before(I tid,I stamp,const ControlView& control) {
        if(thread!=tid||(marker&&stamp<=marker->start())) {
            thread=tid;end=0;marker=nullptr;
        }
        if(stamp>end) {
            const auto& calls=store.function_rows(tid);
            auto at=std::lower_bound(calls.begin(),calls.end(),stamp,
                [](const auto& row,I time){return row.start()<time;});
            while(at!=calls.begin()) {
                operation_analysis::check_cancelled(control);
                const auto& call=*--at;
                if(end&&call.start()<end)break;
                if(call.name()=="bindApplication"&&!call.asynchronous) {
                    marker=&call;
                    break;
                }
            }
            end=stamp;
        }
        if(!marker)return {};
        return Object{{"state","cold_marker_observed"},{"reason","bind_application_before_frame"},
            {"basis","trace_header_thread_bind_application"},{"marker_ns",marker->start()},
            {"marker_source_line",marker->line}};
    }
};

std::vector<Array> startup_bind_evidence(const SourceSet& sources,const ScopePlan& plan,
        const std::vector<ScopeRequest>& references,const ControlView& control) {
    // Use the same observation start as the summary request, even when the
    // selected frame's analysis interval starts before or after doFrame.
    std::map<std::pair<std::size_t,I>,std::set<I>> selected;
    const auto add=[&](std::size_t index,const Value& row) {
        if(operation_analysis::observation_scope(row)->at("platform").text()!="aosp")return;
        const I thread=row.at("thread_id").integer(),stamp=row.at("start_ns").integer();
        if(thread>0&&stamp>0)selected[{index,thread}].insert(stamp);
    };
    for(const auto& scope:plan.scopes)
        if(operation_analysis::observation_metric_kind(scope.observation)=="jank")
            add(scope.source_index,scope.observation);
    for(const auto& request:references)
        if(request.identity.at("purpose").text()=="baseline_frame_reference")
            add(request.source_index,request.identity);

    std::vector<Array> evidence(sources.entries.size());
    for(const auto& [owner,stamps]:selected) {
        const auto [index,thread]=owner;
        const auto lease=sources.acquire(index);
        if(!lease.store)continue;
        Value marker;
        // Descending starts share a lookup until they cross the last bind.
        for(auto it=stamps.rbegin();it!=stamps.rend();++it) {
            operation_analysis::check_cancelled(control);
            if(*it>lease.store->last||*it<lease.store->first)continue;
            if(marker.null()||marker.at("marker_ns").integer()>=*it) {
                marker=BindPrefix{*lease.store}.before(thread,*it,control);
                if(marker.null())break;
                marker["thread_id"]=thread;
            }
            marker["start_ns"]=*it;
            evidence[index].push_back(marker);
        }
    }
    return evidence;
}

Value scan_summary_frames(const Value& request,const ControlView& control) {
    using facts::Object;using facts::Array;
    const auto check=[&](){if(control.cancelled&&*control.cancelled)throw std::runtime_error("summary frame scan cancelled");};
    check();
    const auto& source=request.at("source");
    const bool supply_context=!request.at("workbench_clip_start_ns").null();
    const bool frame_handoff=supply_context||!request.at("workbench_frame").null();
    const auto& replay=request.at("frame_issue_replay");
    const auto& sample=request.at("frame_issue_sample");
    const auto format=source.at("format").text();
    const bool database=format=="openharmony_sys_export"||format=="trace_streamer_db"||format=="perfetto_sqlite_export";
    const auto integer=[&](const char* key)->I {
        const auto* value=std::get_if<I>(&request.at(key).data);
        if(!value)throw std::invalid_argument(std::string("summary scan integer required: ")+key);
        return *value;
    };
    const I start=integer("start_ns"),end=integer("end_ns"),tid=integer("thread_id");
    if(!sample.null()) {
        const auto* frames=std::get_if<Array>(&sample.at("frames").data);
        const bool saved=sample.at("evidence_input").text()=="saved_callback_measurement";
        const bool locks=sample.at("kind").text()=="frame_lock_evidence";
        if((!locks&&(sample.at("kind").text()!="frame_thread_runnable_at_least"||sample.at("threshold_ns").integer()<=0))||
                !frames||frames->empty()||frames->size()>2||(locks&&(saved||frames->size()!=1))||
                !replay.null()||start<0||end<=start||tid!=0||
                (!saved&&(format!="text_ftrace"||sample.at("evidence_input").text()!="exported_clip"||end-start>30000000000LL)))
            throw std::invalid_argument("frame issue sample requires one or two selected callbacks with saved measurements or a bounded exported clip");
        for(const auto& frame:*frames) {
            const I a=frame.at("start_ns").integer(-1),b=frame.at("end_ns").integer(-1);
            if(frame.at("thread_id").integer()<=0||frame.at("frame_id").integer(-1)<0||a<start||b<=a||b>end)
                throw std::invalid_argument("selected callback is outside the frame issue sample range");
        }
        if(saved)return sample_frame_callback(nullptr,source,sample,control);
    }
    const auto* compact_flag=std::get_if<bool>(&request.at("operation_context_only").data);
    const bool compact=compact_flag&&*compact_flag;
    const auto* evidence_flag=std::get_if<bool>(&request.at("operation_evidence").data);
    const bool evidence=evidence_flag&&*evidence_flag;
    const auto* rows_flag=std::get_if<bool>(&request.at("operation_query_rows").data);
    const bool rows=evidence&&rows_flag&&*rows_flag;
    const bool system_rows=rows&&request.at("query_system_rows").integer()==1;
    const auto startup_app=request.at("query_startup_application").text();
    const bool startup_context=rows&&!startup_app.empty();
    const I context_lo=std::max<I>(0,start-5000000000LL);
    const I context_hi=std::min<I>(end,(std::numeric_limits<I>::max)()-1000000000)+1000000000;
    const auto application=request.at("catalogue_application").text();
    const auto overview=request.at("workbench_trace_overview").text();
    const auto& resource_windows=request.at("operation_resource_windows");
    const bool resources=!resource_windows.null();
    const auto& binder_requests=request.at("operation_binder_downstream_requests");
    const bool binder=!binder_requests.null();
    const auto* defer_binder_flag=std::get_if<bool>(&request.at("defer_binder_downstream").data);
    const bool defer_binder=defer_binder_flag&&*defer_binder_flag;
    const auto* behavior_flag=std::get_if<bool>(&request.at("operation_behavior_only").data);
    const bool behavior=behavior_flag&&*behavior_flag;
    const auto& timeline_query=request.at("operation_timeline");
    if(!timeline_query.null()&&(!behavior||!request.at("operation_behavior_windows").null()||
       !request.at("startup_frames").null()))
        throw std::invalid_argument("operation timeline requires a single behavior query");
    const auto& batch=request.at("operation_behavior_windows");
    const auto* behavior_windows=std::get_if<Array>(&batch.data);
    bool startup=!request.at("startup_frames").null();
    if(!batch.null()) {
        if(!behavior||!behavior_windows||behavior_windows->empty()||source.at("source_id").text().empty()||
                resources||binder||evidence||compact||!request.at("startup_frames").null()||
                request.at("operation_match_thread").integer()>0||frame_handoff||!replay.null()||!sample.null()||
                !request.at("workbench_frame").null())
            throw std::invalid_argument("operation behavior batch requires one source and independent windows");
        std::set<std::string> ids;
        for(const auto& window:*behavior_windows) {
            check();
            const auto id=window.at("id").text();
            const I first=window.at("start_ns").integer(-1),last=window.at("end_ns").integer(-1);
            if(id.empty()||!ids.insert(id).second||first<start||last>end||first>=last||
                    (!window.at("startup_frames").null()&&!std::get_if<Array>(&window.at("startup_frames").data)))
                throw std::invalid_argument("invalid operation behavior window");
            startup|=!window.at("startup_frames").null();
        }
    }
    const auto match_tid=request.at("operation_match_thread").integer();
    const bool catalogue=!overview.empty()||!application.empty()||behavior||resources||binder||match_tid>0||frame_handoff||!replay.null()||!sample.null();
    const auto* exhaustive_flag=std::get_if<bool>(&request.at("exhaustive_operation").data);
    const bool exhaustive=exhaustive_flag&&*exhaustive_flag;
    const auto* landmarks_flag=std::get_if<bool>(&request.at("operation_landmarks_only").data);
    const bool landmarks=behavior||(landmarks_flag&&*landmarks_flag);
    const auto* scoped_flag=std::get_if<bool>(&request.at("operation_scoped_facts").data);
    // The whole-source catalogue retains marker stacks and thread lifetimes,
    // including bindApplication and Harmony lifecycle events before a frame.
    // A cropped frame Store would lose this prefix. Startup also needs full
    // payload validation: trace loss can invalidate a hot-start conclusion.
    const bool scoped=!database&&(behavior_windows||
        (scoped_flag&&*scoped_flag&&(behavior||(match_tid>0&&!startup))));
    const auto* catalogue_first_flag=std::get_if<bool>(&request.at("operation_match_catalogue_first").data);
    const bool catalogue_first=scoped&&match_tid>0&&catalogue_first_flag&&*catalogue_first_flag;
    if(format!="text_ftrace"&&format!="openharmony_sys"&&
       !((!overview.empty()||exhaustive||landmarks||resources||binder||match_tid>0||frame_handoff||!replay.null())&&database))
        throw std::invalid_argument("summary frame scan requires native Trace input");
    const auto* requested=std::get_if<Array>(&request.at("operation_frame_requests").data);
    std::set<std::pair<I,I>> requested_frames;
    if(requested)for(const auto& frame:*requested)
        requested_frames.emplace(frame.at("thread_id").integer(-1),frame.at("frame_id").integer(-1));
    if(start<0||end<=start||(!compact&&!catalogue&&end-start>30000000000LL)||
            (catalogue?tid!=0:tid<=0)||(catalogue&&evidence)||((exhaustive||landmarks)&&!catalogue))
        throw std::invalid_argument("summary scan requires one thread and a half-open window of at most 30 seconds");
    if(!replay.null()&&end-start>30000000000LL)
        throw std::invalid_argument("frame issue replay window exceeds 30 seconds");
    auto policy=request.at("configuration");
    if(scoped)policy["_summary_scoped_store"]=I(1);
    if(scoped&&behavior&&startup)policy["_summary_startup_catalogue"]=I(1);
    if(scoped&&match_tid>0)policy["_summary_scoped_profile"]=I(1);
    if(catalogue_first)policy["_frame_catalogue_only"]=I(1);
    if(overview.empty()&&(!behavior_windows||scoped)&&match_tid<=0&&!resources&&!binder&&!evidence&&!exhaustive&&!frame_handoff&&replay.null()&&sample.null()&&request.at("operation_issue_series").null()&&!(landmarks&&database))policy["_frame_catalogue_only"]=I(1);
    if(!request.at("operation_issue_series").null()) {
        if(end-start>30000000000LL||application.empty()||resources||landmarks||match_tid>0||exhaustive)
            throw std::invalid_argument("operation issue series requires an independent application window");
    }
    if(rows||!request.at("operation_issue_series").null()) {
        if(system_rows&&format=="text_ftrace")policy["_query_event_window"]=Array{start,end};
        if(system_rows)policy["_operation_preemption"]=I(1);
        // Decode the authorized source in its original format. Keep context for
        // switches crossing the edges, but admit only facts in [start,end).
        constexpr I context_ns=200000000;
        policy["_frame_fact_ranges"]=Object{{source.at("source_id").text(),
            Array{Value(Array{startup_context?context_lo:std::max<I>(0,start-context_ns),
                        startup_context?context_hi:std::min(end,(std::numeric_limits<I>::max)()-context_ns)+context_ns})}}};
    }
    const auto& match_ranges=request.at("operation_match_ranges");
    const auto& needed=request.at("operation_match_required_frames");
    const auto* required_profiles=std::get_if<Array>(&needed.data);
    std::vector<Span> profile_ranges;
    if(!match_ranges.null()) {
        const auto* ranges=std::get_if<Array>(&match_ranges.data);
        if(match_tid<=0||!ranges||ranges->empty())
            throw std::invalid_argument("operation match ranges require a thread and at least one interval");
        for(const auto& range:*ranges) {
            const auto* bounds=std::get_if<Array>(&range.data);
            if(!bounds||bounds->size()!=2)throw std::invalid_argument("invalid operation match interval");
            const I first=bounds->front().integer(-1),last=bounds->back().integer(-1);
            if(first<start||last>end||first>=last)throw std::invalid_argument("operation match interval is outside its source bounds");
            profile_ranges.emplace_back(first,last);
        }
        profile_ranges=interval_union(std::move(profile_ranges));
    } else if(match_tid>0)profile_ranges.emplace_back(start,end);
    if(!needed.null()) {
        if(match_tid<=0||!required_profiles)throw std::invalid_argument("required operation profiles need a thread");
        for(const auto& row:*required_profiles) {
            const I first=row.at("start_ns").integer(-1),last=row.at("end_ns").integer(-1);
            if(first<start||last>end||first>=last||row.at("frame_id").integer(-1)<0)
                throw std::invalid_argument("invalid required operation profile");
        }
    }
    const auto select_profile_windows=[&] {
        constexpr I context_ns=200000000;
        std::vector<Span> context;
        I requested_ns=0,decode_ns=0;
        for(const auto& [first,last]:profile_ranges) {
            requested_ns+=last-first;
            context.emplace_back(std::max<I>(0,first-context_ns),
                std::min(last,(std::numeric_limits<I>::max)()-context_ns)+context_ns);
        }
        Array ranges;
        for(const auto& [first,last]:interval_union(std::move(context))) {
            decode_ns+=last-first;
            ranges.emplace_back(Array{first,last});
        }
        std::fprintf(stderr,"[native_summary_profile_plan] source=%s requested_ranges=%zu decode_ranges=%zu requested_ns=%lld decode_ns=%lld\n",
            source.at("source_id").text().c_str(),profile_ranges.size(),ranges.size(),
            static_cast<long long>(requested_ns),static_cast<long long>(decode_ns));
        policy["_frame_fact_ranges"]=Object{{source.at("source_id").text(),std::move(ranges)}};
    };
    if(binder) {
        const auto* rows=std::get_if<Array>(&binder_requests.data);
        if(!rows||rows->empty()||resources||exhaustive||landmarks||evidence||match_tid>0)
            throw std::invalid_argument("Binder downstream query requires an independent batch");
        std::set<std::string> ids;
        for(const auto& row:*rows) {
            const I first=row.at("start_ns").integer(-1),last=row.at("end_ns").integer(-1),
                sent=row.at("request_ns").integer(-1);
            const auto id=row.at("id").text();
            if(row.at("caller_tid").integer()<=0||first<start||last>end||first>=last||
               last-first>30000000000LL||sent<first||sent>=last||id.empty()||!ids.insert(id).second)
                throw std::invalid_argument("invalid Binder downstream request identity or window");
        }
    }
    if(resources) {
        const bool source_only=control.summary_facts&&request.at("reuse_source_only").integer()==1;
        if(source_only)policy["_summary_open_only"]=I(1);
        bool stages_only=source_only&&!database&&source.at("_summary_shared_store").integer()==1;
        constexpr I context_ns=200000000;
        std::vector<Span> context;
        for(const auto& window:resource_windows.items()) {
            const I first=window.at("start_ns").integer(-1),last=window.at("end_ns").integer(-1);
            if(first<start||last>end||last<=first||last-first>30000000000LL)
                throw std::invalid_argument("operation resource window is outside the request or exceeds 30 seconds");
            // Reconstruct scheduler and resource endpoints around the stage.
            // Aggregation still intersects only the admitted stage windows.
            context.emplace_back(std::max<I>(0,first-context_ns),
                std::min(last,(std::numeric_limits<I>::max)()-context_ns)+context_ns);
            const auto* frames=std::get_if<Array>(&window.at("frames").data);
            if(!frames||!frames->empty()||!window.at("trend_thread_id").null()||window.at("evidence_only").integer()==1)
                stages_only=false;
            if(frames)
                for(const auto& frame:*frames)if(frame.at("runnable_detail").integer()==1||frame.at("frame_depth").integer()==1)
                    policy["_operation_preemption"]=I(1);
        }
        if(context.empty())throw std::invalid_argument("operation resource query requires a stage window");
        if(stages_only) {
            // Consult the full shared Store first. On a miss keep the same
            // whole-source decoding (including SYS scheduler context), but
            // let this source-only batch release it without a private snapshot.
            auto& fields=std::get<Object>(policy.data);
            fields.erase("_frame_catalogue_only");
            fields.erase("_frame_fact_ranges");
            fields.erase("_frame_selected_windows");
            fields["_summary_scoped_store"]=I(1);
            fields["_summary_shared_store"]=I(1);
            fields["_operation_preemption"]=I(1);
        } else {
            Array ranges;
            for(const auto& [first,last]:interval_union(std::move(context)))ranges.emplace_back(Array{first,last});
            policy["_frame_fact_ranges"]=Object{{source.at("source_id").text(),std::move(ranges)}};
        }
    }
    const auto* work_frames=std::get_if<Array>(&request.at("operation_work_frames").data);
    std::map<std::tuple<I,I,I>,const Value*> work_requests;
    if(work_frames)for(const auto& work:*work_frames) {
        const auto key=std::make_tuple(work.at("thread_id").integer(),work.at("start_ns").integer(-1),
            work.at("frame_id").integer(-1));
        if(!work_requests.emplace(key,&work).second)
            throw std::invalid_argument("duplicate frame work request");
    }
    const bool read_detectors=exhaustive&&(work_frames||requested==nullptr||!requested->empty()||
        (request.at("operation_reference_windows").null()&&!work_frames));
    if(read_detectors)policy["jank_detection"]["_summary_detector_facts"]=I(1);
    auto asset=source;
    // A caller cannot sneak a writable recovery path into this interface.
    std::get<Object>(asset.data).erase("cache_directory");
    std::get<Object>(asset.data).erase("fact_path");
    if(match_tid>0) {
        const auto read_profiles=[&](bool bounded)->std::pair<Value,bool> {
            auto inputs=load_sources(Array{source},Array{asset},policy,control);
            const auto view=inputs.acquire(0);
            if(!view.store) {
                if(bounded&&view.descriptor.at("error_code").text()=="invalid_trace")return {{},false};
                throw std::runtime_error("summary scan native source load failed: "+view.diagnostics.at("error").text());
            }
            const auto plan=plan_scopes(inputs,Object{{"kind","trace"},{"metrics",Array{}},{"rows",Array{}}},policy,control);
            if(!plan.frames)throw std::runtime_error("summary scan native frame catalogue unavailable");
            Array profiles;
            for(const auto& frame:plan.frames->rows) {
                check();
                if(frame.tid!=match_tid)continue;
                const auto range=std::upper_bound(profile_ranges.begin(),profile_ranges.end(),frame.start_ns,
                    [](I stamp,const Span& span){return stamp<span.first;});
                if(range==profile_ranges.begin()||frame.end_ns>std::prev(range)->second)continue;
                auto profile=operation_match_profile(*view.store,frame);
                if(!profile.null())profiles.emplace_back(std::move(profile));
            }
            std::stable_sort(profiles.begin(),profiles.end(),[](const auto& a,const auto& b){
                return a.at("start_ns").integer()<b.at("start_ns").integer();
            });
            const auto mode=view.store->decode_statistics.at("mode").text();
            const bool partial=bounded&&(mode=="frame_windows"||mode=="frame_catalogue");
            if(partial&&required_profiles)for(const auto& row:*required_profiles) {
                check();
                const I first=row.at("start_ns").integer(),last=row.at("end_ns").integer(),id=row.at("frame_id").integer();
                auto match=std::lower_bound(profiles.begin(),profiles.end(),first,
                    [](const Value& frame,I stamp){return frame.at("start_ns").integer()<stamp;});
                const bool exact=row.at("exact_bounds").integer()==1;
                for(;match!=profiles.end()&&match->at("start_ns").integer()<last;++match)
                    if(match->at("frame_id").integer()==id&&
                       (!exact||(match->at("start_ns").integer()==first&&match->at("end_ns").integer()==last))&&
                       (row.at("state").null()||match->at("state").integer()==row.at("state").integer()))break;
                if(match==profiles.end()||match->at("start_ns").integer()>=last)return {{},false};
            }
            return {Object{{"frames",std::move(profiles)},{"start_ns",start},{"end_ns",end},
                {"trace_integrity",view.store->metadata.at("trace_integrity")}},true};
        };
        auto& fields=std::get<Object>(policy.data);
        if(catalogue_first) {
            std::fprintf(stderr,"[native_summary_profile_plan] source=%s provider=shared_catalogue requested_ranges=%zu\n",
                source.at("source_id").text().c_str(),profile_ranges.size());
            auto [receipt,complete]=read_profiles(true);
            if(complete)return receipt;
            fields.erase("_frame_catalogue_only");
        }
        if(scoped)select_profile_windows();
        auto [receipt,complete]=read_profiles(scoped);
        if(complete)return receipt;
        std::fprintf(stderr,"[native_summary_profile_windows] source=%s status=full_retry reason=required_profile_uncovered\n",
            source.at("source_id").text().c_str());
        fields.erase("_frame_fact_ranges");fields.erase("_summary_scoped_store");
        return read_profiles(false).first;
    }
    auto sources=load_sources(Array{source},Array{asset},policy,control);
    if(sources.entries.size()!=1)
        throw std::runtime_error("summary scan native source load failed");
    const auto source_view=sources.acquire(0);
    if(!source_view.store) {
        if(resources&&source_view.descriptor.at("error_code").text()=="invalid_trace")
            return Object{{"schema","native-operation-resource-windows/1"},{"source_id",source.at("source_id")},
                {"status","unavailable"},{"reason","resource_trace_has_no_usable_events"},{"windows",Array{}}};
        if(control.summary_facts&&source.at("_summary_shared_store").integer()==1&&
           source_view.descriptor.at("error_code").text()=="invalid_trace")
            return Object{{"schema","native-operation-trace-gap/1"},{"reason","operation_window_no_trace_events"}};
        throw std::runtime_error("summary scan native source load failed: "+source_view.diagnostics.at("error").text());
    }
    if(!timeline_query.null())
        return timeline::scan(*source_view.store,source,timeline_query,start,end,control);
    if(!overview.empty()) {
        const auto& store=*source_view.store;
        Value result;
        if(overview=="auto") {
            result=workbench_trace_overview(store,start,end,control);
            const auto* detector=std::get_if<bool>(&request.at("workbench_detector_evidence").data);
            if(detector&&*detector)result["detector_evidence"]=workbench_detector_evidence(sources,store,policy,start,end,control);
        }
        else if(overview=="radar"&&policy.at("jank_detection").at("mode").text()=="jank_event_sync") {
            if(start!=0||end!=(std::numeric_limits<I>::max)())
                throw std::invalid_argument("Workbench radar overview requires the entire authorized source");
            const auto plan=plan_scopes(sources,Object{{"kind","trace"},{"metrics",Array{}},{"rows",Array{}}},policy,control);
            const auto& reports=plan.diagnostics.at("jank_detection").at("sources").items();
            const auto radar=reports.empty()?Value():reports.front();
            result=Object{{"radar",radar},
                {"radar_frames",radar.at("qualifying_markers").integer()+radar.at("harmony_qualifying_frames").integer()},
                {"scan_complete",plan.frames->diagnostics.at("source_frame_completeness").at("0").at("scan_complete")}};
        } else throw std::invalid_argument("invalid Workbench overview mode");
        result["schema"]="native-workbench-trace-overview/1";
        result["trace_integrity"]=store.metadata.at("trace_integrity").at("status");
        return result;
    }
    if(!sample.null())return sample_frame_callback(source_view.store,source,sample,control);
    if(binder)
        return operation_dependency_wait::query_binder_downstream(*source_view.store,binder_requests.items(),policy,control);
    Value clip_caps;
    if(supply_context) {
        clip_caps=analysis::frequency_caps_at(*source_view.store,integer("workbench_clip_start_ns"));
        if(request.at("workbench_frame").null())return Object{{"clip_frequency_caps",clip_caps}};
    }
    if(const auto& selected=request.at("workbench_frame");!selected.null()) {
        const auto tid=selected.at("tid").integer(-1),id=selected.at("frame_id").integer(-1);
        const auto first=selected.at("start_ns").integer(-1),last=selected.at("end_ns").integer(-1);
        if(tid<=0||id<0||first<start||last>end||last<=first)
            throw std::invalid_argument("Workbench frame anchor is outside its authorized range");
        auto plan=plan_scopes(sources,Object{{"kind","trace"},{"metrics",Array{}},{"rows",Array{}}},policy,control);
        const auto& store=*source_view.store;
        const FrameDirectoryRow* frame=nullptr;
        const facts::Function* previous=nullptr;
        std::size_t index=0;
        Value out=Object{{"schema","native-workbench-frame/1"}};
        for(std::size_t i=0;i<plan.frames->rows.size();++i) {
            check();const auto& row=plan.frames->rows[i];
            if(row.tid!=tid||row.start_ns>first)continue;
            const auto* marker=operation_frame_marker(store,row);
            if(!marker)continue;
            if(row.start_ns==first&&row.frame_identity==id&&marker->end()==last) {
                if(frame){out["reason"]="ambiguous_closed_anchor";return out;}
                frame=&row;index=i;
            } else if(marker->end()>=start&&marker->end()<=first&&marker->start()<first&&
                      (!previous||previous->end()<marker->end()))previous=marker;
        }
        if(supply_context)out["clip_frequency_caps"]=clip_caps;
        if(!frame){out["reason"]="closed_anchor_not_found";return out;}
        const auto original=plan.frames->aosp_windows.find(index);
        const auto common_end=original==plan.frames->aosp_windows.end()?last:std::max(last,original->second.common_end_ns);
        const auto window=[](I a,I b,const char* rule) {
            return Object{{"start_ns",a},{"end_ns",b},{"rule",rule}};
        };
        if(original!=plan.frames->aosp_windows.end()&&original->second.start_ns>=start&&original->second.end_ns<=end)
            out["original"]=window(original->second.start_ns,original->second.end_ns,aosp_frame_window_basis(original->second.basis));
        if(frame->frame_platform==2)for(const auto& planned:plan.scopes) {
            const auto& metric=planned.observation.at("metric");
            const auto& metadata=(metric.null()?planned.observation:metric).at("scope");
            if(planned.tid==tid&&metadata.at("receive_vsync_start_ns").integer(-1)==first&&
                    metadata.at("receive_vsync_end_ns").integer(-1)==last&&planned.start_ns>=start&&
                    planned.end_ns<=end&&!metadata.at("harmony_radar_hits").null()) {
                out["original"]=window(planned.start_ns,planned.end_ns,metadata.at("analysis_window_basis").text().c_str());
                break;
            }
        }
        // The preceding complete frame is an independently observed anchor.
        // Until another platform has the same association contract, only
        // AOSP-shaped frame markers can use this alternate window.
        if(frame->frame_platform==1&&previous&&previous->end()<first&&common_end<=end)
            out["common"]=window(previous->end(),common_end,"previous_do_frame_end_to_do_frame_end");
        const auto& requested=supply_context?out.at("original"):request.at("workbench_window");
        if(requested.null())return out;
        const auto a=requested.at("start_ns").integer(-1),b=requested.at("end_ns").integer(-1);
        if(requested.json()!=out.at("original").json()&&requested.json()!=out.at("common").json())
            throw std::invalid_argument("Workbench measurement does not match an observed analysis window");
        ScopeDescriptor scope;
        scope.tid=tid;scope.start_ns=a;scope.end_ns=b;scope.purpose="jank";
        scope.frame_links.push_back({tid,id,first,last,"main"});
        scope.observation=Object{{"observation_id",request.at("workbench_evidence_ref")},{"kind","jank"},
            {"source_id",source.at("source_id")},{"side",source.at("side")},
            {"scope",Object{{"do_frame_start_ns",first},{"do_frame_end_ns",last},{"do_frame_vsync_id",id},
                {"analysis_start_ns",a},{"analysis_end_ns",b},{"analysis_window_basis",requested.at("rule")},
                {"platform",source.at("frame_platform").null()?source.at("platform"):source.at("frame_platform")}}}};
        if(frame->frame_platform==2) {
            scope.observation["scope"]["receive_vsync_start_ns"]=first;
            scope.observation["scope"]["receive_vsync_end_ns"]=last;
            scope.observation["scope"]["platform"]="openharmony";
        }
        plan.scopes={std::move(scope)};
        Value budget=Object{};
        auto queries=make_scope_queries(sources,policy,budget,control);
        const auto evidence=measure_scopes(plan,*queries,control);
        const auto result=investigate_scopes(sources,plan,evidence,ComparisonPlan{},*queries,policy,budget,control);
        if(!result.findings.items().empty()) {
            const auto& finding=result.findings.items().front();
            if(supply_context) {
                Array observations;
                const auto append=[&](const Value& participant) {
                    auto rows=frame_supply_observations(participant,policy);
                    observations.insert(observations.end(),rows.items().begin(),rows.items().end());
                };
                append(finding);
                if(const auto* parts=std::get_if<Array>(&finding.at("frame_components").data))
                    for(const auto& part:*parts)append(part.at("finding"));
                out["supply_observations"]=std::move(observations);
            }
            for(const auto* key:{"frame_analysis","frame_responsibility","scheduler_accounting","primary_conclusion",
                                "native_frame_explanations","presentation_validation"})
                if(!finding.at(key).null())out[key]=finding.at(key);
            if(const auto* required=std::get_if<Array>(&request.at("workbench_functions").data)) {
                Object functions;
                for(const auto& name:*required) {
                    check();
                    const auto key=name.text();
                    if(key.empty())throw std::invalid_argument("Workbench function key must be nonempty");
                    // Coverage follows each closed call and its scheduler
                    // intersection. A hole outside these calls does not
                    // invalidate the independently measured function.
                    I running=0,wall=0,calls=0;bool complete=true;Array participants;
                    const auto accumulate=[&](const Value& groups,I thread) {
                        const auto* values=std::get_if<Array>(&groups.data);
                        if(!values){complete=false;return;}
                        for(const auto& group:*values)
                            if(perfsage::analysis::function_load_key(group.at("name").text())==key) {
                                const auto* measured=std::get_if<bool>(&group.at("measurement_complete").data);
                                complete&=measured&&*measured;
                                running+=group.at("exclusive_running_ns").integer();
                                wall+=group.at("inclusive_wall_ns").integer();
                                calls+=group.at("calls").integer();
                                participants.emplace_back(Object{{"thread_id",thread},{"function",group.at("name")},
                                    {"source_call_ids",group.at("source_call_ids")}});
                            }
                    };
                    accumulate(finding.at("functions"),tid);
                    if(const auto* parts=std::get_if<Array>(&finding.at("frame_components").data))
                        for(const auto& part:*parts) {
                            const auto& child=part.at("finding");
                            accumulate(child.at("functions"),part.at("thread_id").integer());
                        }
                    if(complete&&!participants.empty())
                        functions[key]=Object{{"exclusive_running_ns",running},{"inclusive_wall_ns",wall},
                            {"calls",calls},{"participants",std::move(participants)}};
                    else functions[key]=Object{{"reason",complete?"function_not_observed":"function_coverage_incomplete"}};
                }
                out["function_measurements"]=std::move(functions);
            }
        }
        if(!evidence.scopes.empty()&&evidence.scopes.front()) {
            const auto& measured=*evidence.scopes.front();
            const char* names[]={"running","runnable","sleep","d","io"};
            Object states;
            for(std::size_t i=0;i<5;++i)states[names[i]]=measured.states_ns[i];
            out["main_states_ns"]=std::move(states);
            out["main_unknown_ns"]=measured.unknown_ns;
        }
        return out;
    }
    if(resources)
        return operation_resources::measure(*source_view.store,Object{{"application",application},
            {"explanation_policy",policy.at("explanation_policy")}},source,resource_windows,control);
    BindPrefix binds{*source_view.store};
    const auto read_landmarks=[&](I start,I end,const Value& startup_frames) {
        const auto& store=*source_view.store;
        auto platform=source.at("analysis_platform").text();
        if(platform.empty())platform=source.at("platform").text();
        if(platform.empty())platform=policy.at("frame_platform").text();
        auto result=behavior?operation_analysis::operation_behavior(store,platform,start,end,control):
            operation_analysis::operation_landmarks(store,application,start,end);
        if(const auto* frames=std::get_if<Array>(&startup_frames.data)) {
            Array evidence;
            for(const auto& frame:*frames) {
                check();
                const auto stamp=frame.at("start_ns").integer(),thread=frame.at("thread_id").integer();
                if(thread<=0||stamp<=0||frame.at("observation_id").text().empty())
                    throw std::invalid_argument("startup frame requires observation_id, thread_id and start_ns");
                const auto frame_platform=frame.at("platform").text();
                bool harmony=frame_platform=="harmony"||frame_platform=="openharmony"||
                    (frame_platform.empty()&&(platform=="harmony"||platform=="openharmony"));
                Value finding=Object{{"state","unknown"},{"reason","startup_frame_outside_trace"}};
                if(stamp>=store.first&&stamp<=store.last) {
                    if(frame_platform.empty()) {
                      const auto& calls=store.function_rows(thread);
                      auto at=std::lower_bound(calls.begin(),calls.end(),stamp,
                          [](const auto& row,I time){return row.start()<time;});
                      for(auto call=at;call!=calls.end()&&call->start()==stamp;++call) {
                        const std::string_view name=call->name();
                        if(name.rfind("H:ReceiveVsync",0)==0||name.rfind("ReceiveVsync",0)==0||
                           name.rfind("H:OnVsyncEvent",0)==0||name.rfind("OnVsyncEvent",0)==0) {
                            harmony=true;break;
                        }
                        if(name.rfind("Choreographer#doFrame",0)==0||name.rfind("Choreographer::doFrame",0)==0) {
                            harmony=false;break;
                        }
                      }
                    }
                    if(harmony) {
                        finding=harmony_operation_startup_state(store,thread,start,stamp,control,true);
                    } else {
                        finding=binds.before(thread,stamp,control);
                        if(finding.null())finding=Object{{"state","unknown"},{"reason","bind_application_not_observed"},
                            {"basis","trace_header_thread_bind_application"}};
                    }
                }
                finding["observation_id"]=frame.at("observation_id");
                finding["thread_id"]=thread;
                finding["start_ns"]=stamp;
                evidence.push_back(std::move(finding));
            }
            result["startup_frame_evidence"]=std::move(evidence);
        }
        result["trace_integrity"]=store.metadata.at("trace_integrity");
        return result;
    };
    if(behavior_windows) {
        Array receipts;
        receipts.reserve(behavior_windows->size());
        for(const auto& window:*behavior_windows) {
            check();
            auto result=read_landmarks(window.at("start_ns").integer(),window.at("end_ns").integer(),
                window.at("startup_frames"));
            if(window.at("measure").text()=="behavior_sequence") {
                Array relations;
                const auto& events=result.at("events").items();
                for(std::size_t index=1;index<events.size();++index) {
                    check();
                    const auto& first=events[index-1];
                    const auto& second=events[index];
                    const auto pid=first.at("pid").integer();
                    if(pid<=0||pid!=second.at("pid").integer()||
                            first.at("application").text()!=second.at("application").text()||
                            first.at("layer").text()!=second.at("layer").text())continue;
                    const auto elapsed=second.at("timestamp_ns").integer()-first.at("timestamp_ns").integer();
                    if(elapsed<=0)continue;
                    relations.emplace_back(Object{{"layer",first.at("layer")},{"from",first.at("category")},
                        {"to",second.at("category")},{"elapsed_ns",elapsed},
                        {"first_event",I(index-1)},{"second_event",I(index)}});
                }
                result["behavior_sequence"]=std::move(relations);
            }
            receipts.emplace_back(Object{{"id",window.at("id")},{"result",std::move(result)}});
        }
        return Object{{"schema","native-operation-behavior-batch/1"},
            {"source_id",source.at("source_id")},{"windows",std::move(receipts)}};
    }
    if(landmarks)return read_landmarks(start,end,request.at("startup_frames"));
    const auto plan=plan_scopes(sources,Object{{"kind","trace"},{"metrics",Array{}},{"rows",Array{}}},policy,control);
    if(!plan.frames)throw std::runtime_error("summary scan native frame catalogue unavailable");
    if(!replay.null())return replay_frame_thread_runnable(*source_view.store,*plan.frames,source,replay,start,end,control);
    // One pass over the application callbacks in an independently observed
    // operation interval. Never use a nearest/longest frame as a counterpart.
    if(const auto& scan=request.at("operation_issue_series");!scan.null()) {
        const I thread=scan.at("thread_id").integer(),code=scan.at("frame_platform").integer();
        const auto& names=scan.at("functions");
        const bool locks=scan.at("lock_scan").integer()==1;
        if(application.empty()||thread<=0||(code!=1&&code!=2)||(locks&&code!=1)||
           !std::holds_alternative<Array>(names.data)||names.items().size()>8||end-start>30000000000LL)
            throw std::invalid_argument("invalid operation issue series scope");
        Array windows;
        const auto& store=*source_view.store;
        const auto* thread_name=store.thread_name(thread);
        for(const auto& frame:plan.frames->rows) {
            check();
            if(frame.tid!=thread||frame.frame_platform!=code||frame.start_ns<start||frame.end_ns>end||
               frame.end_ns<=frame.start_ns)continue;
            if((!thread_name||*thread_name!=application)&&(frame.application_code<0||
                std::size_t(frame.application_code)>=plan.frames->applications.size()||
                plan.frames->applications[std::size_t(frame.application_code)]!=application))continue;
            const auto* marker=operation_frame_marker(store,frame);
            if(!marker||marker->end()>end||marker->end()<=frame.start_ns)continue;
            Value key=Object{{"observation_id",std::to_string(frame.frame_identity)},{"thread_id",thread},
                {"start_ns",frame.start_ns},{"end_ns",marker->end()}};
            Array queries;
            if(!names.items().empty()) {
                auto point=key;
                point["scan_functions"]=names;point["function_load_groups"]=I(1);point["issue_scan"]=I(1);
                queries.push_back(std::move(point));
            }
            if(locks||scan.at("scheduler").integer()==1) {
                key["scheduler_only"]=I(1);
                if(locks) {
                    key["lock_scan"]=I(1);
                    key["lock_wait_min_ns"]=scan.at("lock_wait_min_ns");
                }
                queries.push_back(std::move(key));
            }
            windows.emplace_back(Object{{"id",frame.frame_identity},{"start_ns",frame.start_ns},{"end_ns",marker->end()},
                {"evidence_only",I(1)},{"frames",std::move(queries)}});
        }
        auto receipt=operation_resources::measure(store,Object{{"application",application},
            {"explanation_policy",policy.at("explanation_policy")}},source,windows,control);
        Array samples;
        for(const auto& row:receipt.at("windows").items()) {
            Object sample{{"vsync",row.at("id")},{"start_ns",row.at("start_ns")},{"end_ns",row.at("end_ns")}};
            for(const auto& measured:row.at("frames").items()) {
                if(!measured.at("points").null()) {
                    sample.emplace("points",measured.at("points"));
                    continue;
                }
                const auto& states=measured.at("scheduler");
                if(states.at("covered_ns").integer(-1)==row.at("end_ns").integer()-row.at("start_ns").integer())
                    for(const auto* metric:{"io_wait_ns","runnable_ns","sleep_ns","blocked_ns","running_ns"})
                        sample.emplace(metric,states.at(metric));
                if(locks&&!measured.at("lock_wait_groups").null()) {
                    sample.emplace("lock_complete",measured.at("lock_scan_complete"));
                    sample.emplace("locks",measured.at("lock_wait_groups"));
                }
            }
            samples.emplace_back(std::move(sample));
        }
        return Object{{"schema","native-operation-issue-series/1"},{"samples",std::move(samples)},
            {"trace_integrity",store.metadata.at("trace_integrity")},
            {"scan_complete",plan.frames->diagnostics.at("source_frame_completeness").at("0").at("scan_complete")}};
    }
    if(catalogue) {
        const auto& store=*source_view.store;
        const auto& detector_facts=plan.frames->diagnostics.at("operation_detector_facts");
        std::vector<const FrameDirectoryRow*> harmony;
        std::map<I,std::vector<std::size_t>> threads;
        for(std::size_t i=0;i<plan.frames->rows.size();++i) {
            check();const auto& frame=plan.frames->rows[i];
            if(frame.start_ns<start||frame.start_ns>=end)continue;
            const auto* name=source_view.store->thread_name(frame.tid);
            if((name&&*name==application)||(frame.application_code>=0&&
                    std::size_t(frame.application_code)<plan.frames->applications.size()&&
                    plan.frames->applications[std::size_t(frame.application_code)]==application)) {
                threads[frame.tid].push_back(i);
                if(exhaustive&&frame.frame_platform==2&&frame.detection_state==1&&
                    (!requested||requested_frames.count({frame.tid,frame.frame_identity})))
                    harmony.push_back(&frame);
            }
        }
        auto harmony_render=operation_harmony_render_receipts(store,harmony,control);
        // The system writes the same connection name and VSync timestamp into
        // SendVsyncTo and its socket payload. This is an identity join, not a
        // comparison of the payload clock with the trace's clock.
        static const std::regex send_vsync(R"(^(?:H:)?SendVsyncTo conn:\s*(WM_[^,]+),\s*now:\s*([0-9]+)\b)");
        static const std::regex receive_vsync(R"(^(?:H:)?ReceiveVsync name:\s*(WM_\S+)\s+.*?\bnow:\s*([0-9]+)\b.*?\bfd:\s*[0-9]+\b)");
        using Connection = std::pair<std::string,std::string>;
        std::map<Connection,std::vector<std::pair<I,I>>> sends;
        std::map<Connection,std::size_t> receives;
        if(!harmony.empty())for(const auto& [thread,calls]:store.function_threads()) {
            for(const auto& call:calls) {
                check();
                if(!call.closed||call.asynchronous)continue;
                std::smatch match;
                if((call.name().rfind("H:SendVsyncTo",0)==0||call.name().rfind("SendVsyncTo",0)==0)&&
                    std::regex_search(call.name(),match,send_vsync))
                    sends[{match[1].str(),match[2].str()}].emplace_back(call.start(),call.line);
                if((call.name().rfind("H:ReceiveVsync",0)==0||call.name().rfind("ReceiveVsync",0)==0)&&
                    std::regex_search(call.name(),match,receive_vsync))
                    ++receives[{match[1].str(),match[2].str()}];
            }
        }
        if(!harmony.empty())
            for(const auto point:store.event_rows("instant_markers")) {
                    check();
                    const auto name=point.at("name").text();
                    if(name.rfind("H:SendVsyncTo",0)!=0&&name.rfind("SendVsyncTo",0)!=0)continue;
                    std::smatch match;
                    if(std::regex_search(name,match,send_vsync))
                        sends[{match[1].str(),match[2].str()}].emplace_back(
                            point.at("timestamp_ns").integer(),point.at("source_line").integer());
                }
        std::unique_ptr<WindowSubmissionIndex> render_index;
        std::unique_ptr<FramePresentationIndex> presentation_index;
        std::unique_ptr<LifecycleFactsSource> lifecycle_index;
        std::map<I,std::unique_ptr<ContentPathIndex>> submission_indices;
        const auto& coverage=plan.frames->diagnostics.at("source_frame_completeness").at("0");
        Array sequences,work_receipts;
        for(auto& [thread,indices]:threads) {
            std::stable_sort(indices.begin(),indices.end(),[&](auto a,auto b){
                return plan.frames->rows[a].start_ns<plan.frames->rows[b].start_ns;});
            Array frames,investigations,detectors;
            I previous_start=-1,previous_work_end=-1;
            std::uint8_t previous_platform=0;
            for(const auto index:indices) {
                check();const auto& frame=plan.frames->rows[index];
                const auto window=plan.frames->aosp_windows.find(index);
                frames.emplace_back(Array{frame.frame_identity,frame.start_ns,frame.end_ns,
                    frame.detection_state,previous_start,
                    window!=plan.frames->aosp_windows.end()&&
                    jank_marker_window(aosp_frame_window_basis(window->second.basis))
                        ?window->second.start_ns:I(-1),I(frame.frame_platform)});
                if(work_frames) {
                    const auto work=work_requests.find({thread,frame.start_ns,frame.frame_identity});
                    const auto* marker=operation_frame_marker(store,frame);
                    const I close=marker?marker->end():-1;
                    if(work!=work_requests.end()) {
                        const auto& item=*work->second;
                        const I lo=item.at("stage_start_ns").integer(-1),hi=item.at("stage_end_ns").integer(-1);
                        const I detail_min_ns=item.at("detail_min_ns").integer();
                        if(detail_min_ns<0||detail_min_ns>1000000)
                            throw std::invalid_argument("invalid frame work detail minimum");
                        if(lo<start||hi>end||lo>frame.start_ns||hi<frame.end_ns)
                            throw std::invalid_argument("frame work request outside its admitted stage");
                        Value receipt=Object{{"id",item.at("id")},{"state",I(frame.detection_state)},
                            {"frame_start_ns",frame.start_ns},{"frame_end_ns",frame.end_ns},
                            {"status",close>frame.start_ns&&close<=hi?"measured":"frame_work_boundary_unavailable"}};
                        const auto measure=[&](I left,I right,bool exact_work=true) {
                            auto sample=operation_window_evidence(store,frame.tid,left,right,frame.frame_platform==1,
                                                                  control,true,exact_work,detail_min_ns);
                            sample["start_ns"]=left;sample["end_ns"]=right;
                            sample["trace_integrity"]=store.metadata.at("trace_integrity");
                            if(frame.frame_platform==1&&exact_work)
                                for(auto& wake:sample["wakeup_observations"].items())
                                    if(wake.at("start_ns").integer()>=left)
                                        attach_operation_render_wait(store,frame.tid,wake,control,true);
                            std::set<std::string> recorded;
                            const auto& calls=store.function_rows(frame.tid);
                            auto first=std::lower_bound(calls.begin(),calls.end(),lo,
                                [](const auto& call,I stamp){return call.start()<stamp;});
                            for(;first!=calls.end()&&first->start()<hi;++first) {
                                check();
                                const auto& call=*first;
                                if(call.asynchronous)continue;
                                if(call.closed&&(call.end()<=left||call.start()>=right))recorded.insert(call.name());
                            }
                            const auto& integrity=sample.at("trace_integrity").at("status");
                            if(exact_work&&integrity.text()!="loss_observed")
                                sample["capture_points"]=Array(recorded.begin(),recorded.end());
                            const auto sleep=sample.at("operation_scheduler").at("sleep_ns").integer();
                            const auto blocked=sample.at("operation_scheduler").at("blocked_ns").integer();
                            if((sleep||blocked)&&right-left>=detail_min_ns) {
                                if(!lifecycle_index) {
                                    const auto& configured=policy.at("explanation_policy");
                                    lifecycle_index=std::make_unique<LifecycleFactsSource>(store,
                                        configured.null()?Value::object():configured,control);
                                }
                                auto lifecycle=lifecycle_index->query(frame.tid,{{frame.tid,left,right}},control);
                                sample["dependency_records"]=lifecycle.at("records");
                                sample["lock_owners"]=lifecycle.at("lock_owner_observations");
                                sample["dependency_endpoints"]=lifecycle.at("endpoint_pairs");
                                sample["dependency_async_observations"]=lifecycle.at("async_observations");
                                sample["dependency_query_audit"]=lifecycle.at("audit");
                                operation_dependency_wait::attach_ipc_lifecycles(sample,store,*lifecycle_index,
                                    frame.tid,lo,control,!defer_binder);
                            }
                            return sample;
                        };
                        using operation_dependency_wait::field;
                        const auto detector_key=std::to_string(thread)+":"+
                            std::to_string(frame.start_ns)+":"+std::to_string(frame.end_ns);
                        const auto& detector=field(detector_facts,detector_key.c_str());
                        const auto& radar=field(detector,"observed_window");
                        const I radar_start=field(radar,"start_ns").integer(-1);
                        const I radar_end=field(radar,"end_ns").integer(-1);
                        Value before=Object{{"status","detector_window_unavailable"}};
                        if(radar_start>=0&&marker) {
                            if(radar_start<lo||radar_end>hi)
                                before["status"]="radar_window_crosses_stage";
                            else if(radar_start<marker->start()&&marker->start()<radar_end) {
                                before=measure(radar_start,marker->start(),false);
                                before["status"]="measured";
                                before["basis"]=radar.at("basis");
                                before["radar_end_ns"]=radar_end;
                                before["detector_value"]=detector.at("value");
                                before["detector_unit"]=detector.at("unit");
                                before["callback"]=marker->name();
                            }
                        }
                        receipt["radar_before_frame"]=std::move(before);
                        if(close>frame.start_ns&&close<=hi) {
                            receipt["in_frame"]=measure(frame.start_ns,close);
                            receipt["milestones"]=Object{{"layout_to_draw",frame.frame_platform==1?
                                operation_layout_to_draw(store,frame.tid,*marker,receipt.at("in_frame"),control,detail_min_ns):
                                Value(Object{{"status","platform_milestone_not_defined"}})}};
                        }
                        if(previous_platform==frame.frame_platform&&lo<=previous_work_end&&previous_work_end<frame.start_ns)
                            receipt["before_frame"]=measure(previous_work_end,frame.start_ns);
                        work_receipts.push_back(std::move(receipt));
                    }
                    previous_work_end=close;
                }
                if(!detector_facts.null()) {
                    const auto& fact=detector_facts.at(std::to_string(thread)+":"+
                        std::to_string(frame.start_ns)+":"+std::to_string(frame.end_ns));
                    if(!fact.null()) {
                        auto measure=fact;
                        measure["frame_id"]=frame.frame_identity;
                        measure["frame_start_ns"]=frame.start_ns;
                        measure["frame_end_ns"]=frame.end_ns;
                        const auto* state=std::get_if<bool>(&fact.at("anomalous").data);
                        if(state&&frame.detection_state>=0&&(*state!=(frame.detection_state==1)))
                            measure["status"]="classification_mismatch";
                        detectors.push_back(std::move(measure));
                    }
                }
                if(exhaustive&&frame.detection_state==1&&
                   (!requested||requested_frames.count({thread,frame.frame_identity}))) {
                    const bool has_previous=previous_start>=start&&previous_platform==frame.frame_platform;
                    const I left=has_previous?previous_start:start;
                    const I right=std::min(frame.end_ns,end);
                    const bool aosp=frame.frame_platform==1;
                    Value observation=Object{{"frame_id",frame.frame_identity},{"frame_start_ns",frame.start_ns},
                        {"frame_end_ns",frame.end_ns},{"pre_start_ns",left},{"in_frame_end_ns",right},
                        {"has_predecessor",has_previous},{"frame_platform",I(frame.frame_platform)},
                        {"frame_crosses_window_end",frame.end_ns>end}};
                    if(left<frame.start_ns) {
                        observation["before_frame"]=operation_window_evidence(
                            *source_view.store,thread,left,frame.start_ns,aosp,control,true);
                        const auto expected="Choreographer#onVsync "+std::to_string(frame.frame_identity);
                        I on_vsync=-1,occurrences=0;
                        for(const auto& point:observation.at("before_frame").at("operation_callback_observations").items())
                            if(point.at("name").text()==expected){on_vsync=point.at("start_ns").integer();++occurrences;}
                        if(aosp&&occurrences==1) {
                            observation["on_vsync_ns"]=on_vsync;
                            observation["on_vsync_to_frame_ns"]=frame.start_ns-on_vsync;
                            observation["after_on_vsync"]=operation_window_evidence(
                                *source_view.store,thread,on_vsync,frame.start_ns,true,control,true);
                        }
                    }
                    if(right>frame.start_ns)observation["in_frame"]=operation_window_evidence(
                        *source_view.store,thread,frame.start_ns,right,aosp,control,true);
                    Value delivery=Object{{"status","missing"},{"reason","system_dispatch_connection_unlinked"}};
                    if(!observation.at("on_vsync_ns").null()) {
                        delivery["status"]="partial";
                        delivery["application_receive_ns"]=observation.at("on_vsync_ns");
                    }
                    const auto& calls=store.function_rows(thread);
                    if(frame.frame_platform==2&&frame.source_call>=0&&std::size_t(frame.source_call)<calls.size()) {
                        const auto& call=calls[std::size_t(frame.source_call)];
                        std::smatch match;
                        if(std::regex_search(call.name(),match,receive_vsync)) {
                            delivery["status"]="partial";
                            delivery["application_receive_ns"]=call.start();
                            delivery["receiver_marker"]=call.name();
                            delivery["source_line"]=call.line;
                            const Connection key{match[1].str(),match[2].str()};
                            const auto sent=sends.find(key);
                            const auto received=receives.find(key);
                            if(sent!=sends.end()&&sent->second.size()==1&&received!=receives.end()&&received->second==1) {
                                const auto [stamp,line]=sent->second.front();
                                if(stamp<=call.start()) {
                                    delivery["status"]="observed";delivery["reason"]=Value();
                                    delivery["dispatch_call_start_ns"]=stamp;
                                    delivery["dispatch_source_line"]=line;
                                    delivery["connection_name"]=key.first;
                                    delivery["dispatch_call_to_receive_ns"]=call.start()-stamp;
                                }
                            }
                        }
                    }
                    Value render=Object{{"status","missing"},{"reason","frame_submission_and_present_unlinked"}};
                    if(aosp) {
                        if(!render_index)render_index=std::make_unique<WindowSubmissionIndex>(store,control);
                        auto work=render_index->pipeline_work(Object{{"thread_id",thread},{"frame_identity",frame.frame_identity},
                            {"start_ns",frame.start_ns},{"end_ns",frame.end_ns}},Value::array(),control);
                        Array tasks,submissions;
                        bool linked_presentation=false;
                        const auto* pid=store.process_id(thread);
                        for(const auto& range:work.ranges)if(range.tid!=thread&&range.end_ns>range.start_ns) {
                            const auto* name=store.thread_name(range.tid);
                            tasks.emplace_back(Object{{"thread_id",range.tid},{"thread_name",name?Value(*name):Value()},
                                {"start_ns",range.start_ns},{"end_ns",range.end_ns}});
                            if(!pid)continue;
                            auto& index=submission_indices[*pid];
                            if(!index)index=std::make_unique<ContentPathIndex>(store,control,*pid);
                            auto submitted=index->observe_presented(*pid,range.start_ns,range.end_ns,control);
                            for(const auto& path:submitted.at("paths").items()) {
                                if(path.at("producer_tid").integer(-1)!=range.tid)continue;
                                const auto& app=path.at("application_frame");
                                if(!app.null()&&app.at("thread_id").integer()==thread&&
                                    app.at("start_ns").integer()==frame.start_ns&&app.at("end_ns").integer()==frame.end_ns) {
                                    const auto* claim=std::get_if<bool>(&path.at("presentation_claim").data);
                                    linked_presentation=linked_presentation||(claim&&*claim);
                                }
                                submissions.push_back(path);
                            }
                        }
                        if(!tasks.empty()) {
                            render["status"]="partial";render["reason"]="frame_presentation_unlinked";
                            render["render_tasks"]=std::move(tasks);
                        }
                        if(!submissions.empty())render["submissions"]=std::move(submissions);
                        if(pid&&frame.frame_identity>=0) {
                            if(!presentation_index)presentation_index=std::make_unique<FramePresentationIndex>(store,control);
                            auto path=presentation_index->validate(*pid,frame.frame_identity,frame.start_ns,frame.end_ns,control);
                            bool confirmed=linked_presentation;
                            for(const auto& layer:path.at("layers").items())
                                if(layer.at("presentation_status").text()=="presented")confirmed=true;
                            if(confirmed) {
                                render["status"]=render.at("submissions").null()?"partial":"observed";
                                render["reason"]=render.at("submissions").null()?Value("producer_submission_unlinked"):Value();
                            }
                            render["presentation"]=std::move(path);
                        }
                    } else if(frame.frame_platform==2) {
                        const auto& path=harmony_render.at(std::to_string(thread)+":"+std::to_string(frame.source_call));
                        if(!path.null()) {
                            render["status"]="partial";render["reason"]="transaction_presentation_unlinked";
                            render["transactions"]=path;
                        }
                        const auto* pid=store.process_id(thread);
                        if(pid&&right>frame.start_ns) {
                            auto& index=submission_indices[*pid];
                            if(!index)index=std::make_unique<ContentPathIndex>(store,control,*pid);
                            auto submitted=index->observe_presented(*pid,frame.start_ns,right,control);
                            Array linked;
                            for(const auto& path:submitted.at("paths").items()) {
                                if(path.at("producer_tid").integer(-1)!=thread)continue;
                                const auto& producer=path.at("producer");
                                if(producer.at("start_ns").integer(-1)<frame.start_ns||
                                   producer.at("end_ns").integer(-1)>right)continue;
                                const auto* confirmed=std::get_if<bool>(&path.at("presentation_claim").data);
                                if(confirmed&&*confirmed) {
                                    render["status"]="observed";render["reason"]=Value();
                                } else if(render.at("status").text()=="missing") {
                                    render["status"]="partial";render["reason"]="frame_presentation_unlinked";
                                }
                                linked.push_back(path);
                            }
                            if(!linked.empty())render["submissions"]=std::move(linked);
                        }
                    }
                    Array upstream;
                    I measured_wait=0,covered=0;
                    const auto& states=store.state_rows(thread);
                    auto state=std::upper_bound(states.begin(),states.end(),left,[](I time,const auto& row){return time<row.end();});
                    for(;state!=states.end()&&state->start()<right;++state) {
                        check();
                        const I duration=std::min(right,state->end())-std::max(left,state->start());
                        if(state->kind>=1&&state->kind<=5)covered+=duration;
                        if(state->kind>=3&&state->kind<=5)measured_wait+=duration;
                    }
                    for(const std::string phase:{"before_frame","in_frame"}) {
                        const auto& segment=observation.at(phase);
                        if(segment.null())continue;
                        for(const auto& wake:segment.at("wakeup_observations").items()) {
                            const I a=wake.at("start_ns").integer(),b=wake.at("end_ns").integer();
                            if(wake.at("waker_tid").integer()<=0||wake.at("waker_tid").integer()==thread||
                               a<(phase=="in_frame"?frame.start_ns:left)||b<=a)continue;
                            auto edge=wake;edge["phase"]=phase;
                            if(aosp)attach_operation_render_wait(store,thread,edge,control,false);
                            upstream.push_back(std::move(edge));
                        }
                    }
                    const bool has_edge=!upstream.empty();
                    const bool no_wait=!measured_wait&&has_previous&&covered==right-left&&right==frame.end_ns;
                    Value wait=Object{{"status",no_wait?"observed":has_edge?"partial":"missing"},
                        {"reason",has_edge?"closing_wakeup_observed_origin_unconfirmed":measured_wait?
                            "wait_observed_without_closing_wakeup":no_wait?"complete_scheduler_no_wait":"scheduler_coverage_incomplete"},
                        {"measured_wait_ns",measured_wait},{"covered_ns",covered},
                        {"edges",std::move(upstream)}};
                    if(measured_wait&&left<right) {
                        if(!lifecycle_index) {
                            const auto& configured=policy.at("explanation_policy");
                            lifecycle_index=std::make_unique<LifecycleFactsSource>(store,
                                configured.null()?Value::object():configured,control);
                        }
                        auto lifecycle=lifecycle_index->query(thread,{{thread,left,right}},control);
                        Array links;
                        for(const auto& record:lifecycle.at("records").items()) {
                            const auto family=record.at("family").text();
                            if(family!="lock"&&family!="task"&&family!="ipc")continue;
                            auto link=record;
                            auto& fields=std::get<Object>(link.data);
                            fields.erase("worker_results");
                            fields.erase("worker_states");
                            fields.erase("waiting_context");
                            links.push_back(std::move(link));
                        }
                        if(!links.empty()||!lifecycle.at("lock_owner_observations").items().empty()) {
                            wait["status"]="partial";
                            wait["reason"]="bounded_dependency_observations";
                            wait["links"]=std::move(links);
                            wait["lock_owners"]=lifecycle.at("lock_owner_observations");
                        }
                        wait["query_audit"]=lifecycle.at("audit");
                    }
                    observation["investigation_checks"]=Object{
                        {"per_connection_vsync_delivery",std::move(delivery)},
                        {"render_submission_and_presentation",std::move(render)},
                        {"upstream_wait_cause",std::move(wait)}};
                    investigations.emplace_back(std::move(observation));
                }
                previous_start=frame.start_ns;
                previous_platform=frame.frame_platform;
            }
            sequences.emplace_back(Object{{"thread_id",thread},{"frames",std::move(frames)},
                {"incomplete_frame_markers",coverage.at("incomplete_threads").at(std::to_string(thread))}});
            if(exhaustive)sequences.back()["investigations"]=std::move(investigations);
            if(read_detectors)sequences.back()["detector_rows"]=std::move(detectors);
        }
        Object result{{"schema","native-operation-frame-catalogue/1"},{"sequences",std::move(sequences)},
            {"scan_complete",coverage.at("scan_complete")},
            {"trace_integrity",source_view.store->metadata.at("trace_integrity")}};
        if(work_frames)result["frame_work"]=std::move(work_receipts);
        if(const auto* windows=std::get_if<Array>(&request.at("operation_reference_windows").data)) {
            Array measured;
            for(const auto& window:*windows) {
                check();const auto left=window.at("start_ns").integer(),right=window.at("end_ns").integer();
                const auto thread=window.at("thread_id").integer();
                if(left<start||right>end||left>=right||thread<=0)
                    throw std::invalid_argument("reference window is outside its operation capture");
                auto sample=operation_window_evidence(*source_view.store,thread,left,right,
                    window.at("frame_platform").integer()==1,control);
                sample["id"]=window.at("id");
                measured.push_back(std::move(sample));
            }
            result["reference_windows"]=std::move(measured);
        }
        return result;
    }
    std::vector<const FrameDirectoryRow*> selected;
    for(const auto& frame:plan.frames->rows) {
        check();
        if(frame.tid==tid&&frame.start_ns>=start&&frame.start_ns<end)selected.push_back(&frame);
    }
    std::stable_sort(selected.begin(),selected.end(),[](const auto* a,const auto* b){
        return std::tie(a->start_ns,a->end_ns,a->source_call)<std::tie(b->start_ns,b->end_ns,b->source_call);
    });
    Array frames,samples;I normal=0,jank=0,unknown=0,run=0,longest=0;
    I previous_jank=-1,normal_between=0,unknown_between=0;
    const auto count=std::min<std::size_t>(selected.size(),5000);
    for(std::size_t i=0;i<count;++i) {
        check();const auto& f=*selected[i];
        if(f.detection_state==1){
            ++jank;longest=std::max(longest,++run);
            if(samples.size()<8) samples.emplace_back(Object{{"frame_id",f.frame_identity},
                {"start_ns",f.start_ns},{"end_ns",f.end_ns},{"observed_index",I(i)},
                {"previous_jank_frame_id",previous_jank<0?Value():Value(selected[previous_jank]->frame_identity)},
                {"normal_records_since_previous_jank",previous_jank<0?Value():Value(normal_between)},
                {"unknown_records_since_previous_jank",previous_jank<0?Value():Value(unknown_between)}});
            previous_jank=I(i);normal_between=unknown_between=0;
        }
        else {run=0;if(f.detection_state==0){++normal;++normal_between;}else{++unknown;++unknown_between;}}
        if(!compact)frames.emplace_back(Object{{"start_ns",f.start_ns},{"end_ns",f.end_ns},
            {"duration_ns",f.end_ns-f.start_ns},{"frame_id",f.frame_identity},
            {"source_call",f.source_call},{"detection_state",f.detection_state},
            {"crosses_window_end",f.end_ns>end}});
    }
    const auto& coverage=plan.frames->diagnostics.at("source_frame_completeness").at("0");
    const auto* incomplete=std::get_if<bool>(&coverage.at("incomplete_threads").at(std::to_string(tid)).data);
    Value result=Object{{"schema","native-summary-frame-scan/1"},{"source_id",source.at("source_id")},
        {"thread_id",tid},{"start_ns",start},{"end_ns",end},{"frames",std::move(frames)},
        {"counts",Object{{"normal",normal},{"jank",jank},{"unknown",unknown},
            {"longest_observed_jank_run",longest}}},
        {"distribution",Object{{"observed_frame_count",I(count)},
            {"aggregate_scope","all observed directory records in the requested window, capped at 5000; independent of returned sequence page"},
            {"jank_samples",std::move(samples)},{"samples_truncated",jank>8},
            {"interpretation","normal/unknown record counts between observed janks; not refresh slots, idle time or proof of uninterrupted screen coverage"}}},
        {"truncated",selected.size()>count},
        {"frame_coverage",plan.frames->diagnostics.at("source_frame_completeness")},
        {"selected_thread_coverage",Object{{"thread_id",tid},
            {"catalogue_scan_complete",coverage.at("scan_complete")},
            {"incomplete_frame_markers",incomplete&&*incomplete}}},
        {"trace_integrity",source_view.store->metadata.at("trace_integrity")},
        {"source_read_status",sources.entries[0].diagnostics.at("status")},
        {"scope","original native detector, one source/thread/window; observed frame sequence only, no idle or causal inference"}};
    if(evidence) {
        const bool aosp_scope=std::any_of(plan.frames->rows.begin(),plan.frames->rows.end(),[&](const auto& f){
            return f.tid==tid&&f.frame_platform==1;});
        const auto* waits_flag=std::get_if<bool>(&request.at("operation_wait_evidence").data);
        const bool waits=waits_flag&&*waits_flag;
        const auto& store=*source_view.store;
        auto details=operation_window_evidence(store,tid,start,end,aosp_scope,control,waits||rows,rows);
        if(rows) {
            Array threads,states,calls,runs;
            for(const auto& [id,records]:store.state_threads()) {
                check();
                auto it=std::upper_bound(records.begin(),records.end(),start,
                    [](I t,const auto& state){return t<state.end();});
                if(it==records.end()||it->start()>=end)continue;
                const auto* name=store.thread_name(id);
                const auto* pid=store.process_id(id);
                threads.emplace_back(Array{id,pid?Value(*pid):Value(),name?Value(*name):Value()});
                if(system_rows)for(;it!=records.end()&&it->start()<end;++it) {
                    if(it->kind==1)runs.emplace_back(Array{id,it->cpu(),std::max(start,it->start()),std::min(end,it->end())});
                }
            }
            if(system_rows) {
                for(const auto event:store.event_rows("scheduler_idle_intervals")) {
                    check();
                    const I lo=std::max(start,event.at("start_ns").integer());
                    const I hi=std::min(end,event.at("end_ns").integer());
                    if(lo<hi)runs.emplace_back(Array{I(0),event.at("cpu"),lo,hi});
                }
                details["query_cpu_runs"]=std::move(runs);
                Array switches;
                for(const auto event:store.event_rows("operation_preemption_switches")) {
                    check();
                    const I ts=event.at("timestamp_ns").integer();
                    if(start<=ts&&ts<end)switches.emplace_back(Array{ts,event.at("cpu"),event.at("prev_tid"),event.at("next_tid")});
                }
                details["query_preemptions"]=std::move(switches);
                for(const auto* field:{"query_fences","query_counters"}) {
                    const auto& events=store.metadata.at(field);
                    if(!events.null())details[field]=events;
                }
            }
            if(request.at("query_cpu_supply").integer()==1) {
                const auto supply=analysis::CpuFrequencyDomains(store,control.cancelled)
                    .supply(tid,{{start,end}},control.cancelled);
                Array intervals;
                for(const auto& step:supply.at("intervals").items())
                    intervals.emplace_back(Array{step.at("start_ns"),step.at("end_ns"),step.at("cpu"),
                        step.at("frequency"),step.at("frequency_cap"),step.at("reference_frequency"),
                        step.at("reference_kind"),step.at("compute_scale")});
                details["query_cpu_supply"]=std::move(intervals);
                details["query_cpu_model"]=Array{supply.at("total_running_ns"),supply.at("covered_running_ns"),
                    supply.at("saved_ns"),supply.at("cluster_saved_ns"),supply.at("compute_saved_ns")};
            }
            visit_window_states(store,tid,start,end,control,[&](const facts::State& row,I lo,I hi){
                states.emplace_back(Array{lo,hi,I(row.kind),row.cpu()});
            });
            if(const I peer_tid=request.at("query_peer_tid").integer();peer_tid>0) {
                Array peer_states;
                visit_window_states(store,peer_tid,start,end,control,[&](const facts::State& row,I lo,I hi){
                    peer_states.emplace_back(Array{lo,hi,I(row.kind),row.cpu()});
                });
                details["query_peer_states"]=std::move(peer_states);
            }
            if(request.at("query_wait_causes").integer()) {
                Array causes;
                for(const auto event:store.blocked_rows(tid)) {
                    check();
                    const auto& first=event.at("wait_start_ns");
                    const auto& last=event.at("wait_end_ns");
                    if(first.null()||last.null())continue;
                    const I lo=std::max(start,first.integer()),hi=std::min(end,last.integer());
                    if(lo<hi)causes.emplace_back(Array{lo,hi,event.at("io_wait"),event.at("caller")});
                }
                details["query_wait_causes"]=std::move(causes);
            }
            auto append_calls=[&](I thread,Array& out,bool with_tid) {
                for(const auto& call:store.function_rows(thread)) {
                    check();
                    if(call.start()>=end)break;
                    if(!call.closed||call.asynchronous||call.end()<=start||call.start()>=call.end())continue;
                    Array row{call.name(),std::max(start,call.start()),std::min(end,call.end()),
                        I(call.start()<start||call.end()>end)};
                    if(with_tid)row.emplace_back(thread);
                    out.emplace_back(std::move(row));
                }
            };
            append_calls(tid,calls,false);
            if(request.at("query_thread_slices").integer()) {
                Array all;
                for(const auto& item:store.function_threads())append_calls(item.first,all,true);
                details["query_thread_slices"]=std::move(all);
            }
            details["query_threads"]=std::move(threads);
            details["query_states"]=std::move(states);
            details["query_slices"]=std::move(calls);
            if(startup_context)details["query_startup"]=query_startup_points(store,startup_app,
                source.at("frame_platform").text()=="harmony",tid,start,end,context_lo,context_hi,control);
        } else if(waits)project_operation_longest_wait(details,store,start,control);
        for(auto& [key,field]:std::get<Object>(details.data))result[key]=std::move(field);
    }
    if(compact) {
        const auto& timing=request.at("timing_segment");
        if(!timing.null()) {
            const I lo=timing.at("start_ns").integer(-1),hi=timing.at("end_ns").integer(-1);
            const I bins=timing.at("bins").integer();
            if(lo<start||hi>end||hi<=lo||bins<1||bins>80||hi-lo<bins*1000)
                throw std::invalid_argument("invalid aligned summary timing segment");
            const I width=perfsage::microsecond_ns((hi-lo)/bins);
            std::vector<std::vector<I>> durations(static_cast<std::size_t>(bins));
            for(std::size_t i=0;i<count;++i) {
                check();
                const auto& frame=*selected[i];
                if(frame.start_ns<lo)continue;
                if(frame.start_ns>=hi)break;
                if(frame.detection_state!=0||frame.end_ns>hi||frame.end_ns<=frame.start_ns)continue;
                const auto bin=std::min(bins-1,(frame.start_ns-lo)/width);
                durations[static_cast<std::size_t>(bin)].push_back(frame.end_ns-frame.start_ns);
            }
            Array buckets;
            for(I i=0;i<bins;++i) {
                auto& values=durations[static_cast<std::size_t>(i)];
                if(values.size()<3){buckets.emplace_back();continue;}
                std::sort(values.begin(),values.end());
                const auto middle=values.size()/2;
                const auto lower=values[(values.size()-1)/2];
                const auto median=lower+perfsage::microsecond_ns((values[middle]-lower)/2);
                buckets.emplace_back(Object{{"start_ns",lo+i*width},{"end_ns",i+1==bins?hi:lo+(i+1)*width},
                    {"count",I(values.size())},{"median_ns",median},{"p90_ns",values[(values.size()-1)*9/10]}});
            }
            result["timing_buckets"]=std::move(buckets);
        }
        struct EventRange {I count=0;const facts::Function* first=nullptr;const facts::Function* last=nullptr;};
        std::map<std::string,EventRange> events;
        const auto& calls=source_view.store->function_rows(tid);
        auto call=std::lower_bound(calls.begin(),calls.end(),start,[](const auto& value,I point){return value.start()<point;});
        for(;call!=calls.end()&&call->start()<end;++call) {
            check();
            if(!call->closed||call->asynchronous||call->end()>end)continue;
            const auto kind=summary_event_kind(call->name());
            if(kind.empty()||kind=="frame")continue;
            auto& range=events[kind];
            if(!range.count++)range.first=&*call;
            range.last=&*call;
        }
        Array summary;
        for(const auto& [kind,range]:events)summary.emplace_back(Object{{"kind",kind},{"count",range.count},
            {"first_name",range.first->name()},{"first_ns",range.first->start()},{"first_source_line",range.first->line},
            {"last_name",range.last->name()},{"last_ns",range.last->start()},{"last_source_line",range.last->line}});
        result["operation_events"]=std::move(summary);
    }
    return result;
}
}
