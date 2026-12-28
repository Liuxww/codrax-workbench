#pragma once
#include "fact_store.h"
#include "frame_execution_envelope.h"
#include <string_view>

namespace perfsage::unit {
struct ArtLoad {
    const char* family=nullptr;
    const char* title=nullptr;
    bool descriptor=false;
    bool needs_parent=false;

    // Context belongs to an invocation. The same name can also occur
    // outside ART or in the other PID namespace on a guest thread.
    bool matches(const facts::Function& call,const std::vector<facts::Function>& source) const {
        bool scoped=!needs_parent;
        for(auto i=call.parent;i>=0;i=source[i].parent) {
            const auto& parent=source[i];
            const std::string_view n=parent.name();
            if(maybe_raw_aosp_frame(n)&&(call.pid==parent.pid||frame_execution_envelope(parent.name())))
                return scoped&&call.pid==parent.pid;
            if(scoped||!parent.closed||parent.pid!=call.pid)continue;
            if(n.rfind("AppImage:",0)==0)scoped=std::string_view(family)=="art_app_image";
            else if(n=="OpenDexFilesFromOat"||n.rfind("OpenDexFilesFromOat(",0)==0)
                scoped=std::string_view(family)=="art_dex";
        }
        return scoped;
    }
};

// Classify a synchronous Android runtime marker, never its ancestors or
// substrings in a JIT method, monitor description, path or stack trace.
inline ArtLoad art_load(std::string_view name) {
    using S=std::string_view;
    if(name.empty())return {};
    const auto prefix=[&](S p){return name.size()>p.size()&&name.substr(0,p.size())==p;};
    const auto method=[&](S p){return name==p||(prefix(p)&&name[p.size()]=='(');};
    constexpr ArtLoad definition{"art_class_definition","类加载与链接"};
    constexpr ArtLoad verification{"art_class_verification","类校验"};
    constexpr ArtLoad dex{"art_dex","DEX 文件处理"};
    constexpr ArtLoad image{"art_app_image","ART 应用镜像加载"};
    if(name.size()>2&&name.back()==';'&&(name.front()=='L'||prefix("lcom/")||prefix("lx/"))) {
        const auto body=name.substr(1,name.size()-2);
        if(body.front()=='/'||body.back()=='/'||body.find("//")!=S::npos)return {};
        for(unsigned char c:body)
            if(c<128&&!((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')||
                         c=='/'||c=='_'||c=='$'||c=='-'))return {};
        return {definition.family,definition.title,true};
    }
    if(prefix("art::"))name.remove_prefix(5);
    switch(name.front()) {
    case 'C':
        if(method("ClassLinker::DefineClass")||method("ClassLinker::LoadClass")||
           method("ClassLinker::LinkClass")||method("ClassLinker::LoadSuperAndInterfaces"))return definition;
        if(method("ClassLinker::VerifyClass")||method("ClassVerifier::VerifyClass"))return verification;
        if(name=="CreateContextForClassLoader")return dex;
        break;
    case 'M':
        if(method("MethodVerifier::VerifyMethod"))return verification;
        break;
    case 'V':
        if(prefix("VerifyClass "))return verification;
        if(method("VerifyClassLoaderContextMatch")||prefix("Verify dex file ")||
           prefix("VdexFile::OpenAtAddress ")||method("VdexFile::OpenAtAddress"))return dex;
        break;
    case 'A':
        if(prefix("AppImage:")||prefix("Adding image space for location "))return image;
        break;
    case 'O':
        if(method("OpenDexFilesFromOat")||method("OatFileManager::OpenDexFilesFromOat")||
           method("OatDexFile::OpenDexFile")||prefix("Open dex file ")||prefix("Open oat file "))return dex;
        break;
    case 's':
        if(prefix("std::unique_ptr<")&&name.find(" art::OatDexFile::OpenDexFile(")!=S::npos)return dex;
        break;
    case 'E':if(prefix("Extract dex file "))return dex;break;
    case 'R':if(prefix("RegisterDexFile ")||method("RegisterDexFile"))return dex;break;
    case 'D':
        if(method("DexChecksumUpToDate")||prefix("DexChecksumUpToDate ")||
           prefix("Dex file open Zip ")||prefix("Dex file open from Zip "))return dex;
        break;
    case 'H':if(method("HasDexFiles")||prefix("HasDexFiles "))return dex;break;
    case 'c':if(name=="createClassloaderNamespace")return dex;break;
    case 'i':if(name=="initializeJavaContextClassLoader")return dex;break;
    }
    if(name=="OpenImageFile"||name=="ReadImageHeader"||name=="MapImageFile"||
       name=="CreateImageBitmap"||name=="RelocateImage"||name=="Adding image space"||
       name=="LZ4 decompress block"||name=="Fixup classes"||name=="Fixup objects"||
       name=="Fixup methods"||name=="Fixup fields"||name=="Fixup imt"||
       name=="Fixup conflict tables"||name=="Fixup intern table")
        return {image.family,image.title,false,true};
    if(name=="GetBestInfo"||name=="IsUseable"||name=="Status"||name=="ReleaseFileForUse"||
       prefix("Open sdm file ")||prefix("bool art::ElfOatFile::ElfFileOpen("))
        return {dex.family,dex.title,false,true};
    return {};
}
} // namespace perfsage::unit
