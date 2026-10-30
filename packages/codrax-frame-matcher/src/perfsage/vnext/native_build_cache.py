"""Build-time dependency/cache orchestration; no analysis or runtime policy."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from threading import Event, Lock
import time
from uuid import uuid4


def digest(path):
    value=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
    return value.hexdigest()


def make_dependencies(text):
    """Parse compiler Make dependencies, including spaces and Windows drives."""
    text=text.replace('\\\r\n','').replace('\\\n','')
    body=text.split(':',1)[1];tokens=[];word=[];index=0
    while index<len(body):
        char=body[index]
        if char=='\\' and index+1<len(body) and (body[index+1].isspace() or body[index+1] in '\\#:$'):
            index+=1;word.append(body[index])
        elif char.isspace():
            if word:tokens.append(''.join(word));word=[]
        elif char=='$' and index+1<len(body) and body[index+1]=='$':
            word.append('$');index+=1
        else:word.append(char)
        index+=1
    if word:tokens.append(''.join(word))
    return sorted({str(Path(token).resolve()) for token in tokens})


def _source_prefix_map(source_root):
    # Include the separator: /release-one must not rewrite /release-one-sdk.
    return '-ffile-prefix-map='+str(Path(source_root).resolve())+os.sep+'=./'


def source_flags(flags,source_root):
    """Make GCC/Clang emitted source names portable between release roots."""
    flags=list(flags)
    if source_root is not None:
        mapping=_source_prefix_map(source_root)
        if mapping not in flags:flags.append(mapping)
    return flags


class NativeBuild:
    def __init__(self,cache,compiler,environment,*,jobs,reuse,is_msvc,source_root=None):
        self.cache=Path(cache).resolve();self.cache.mkdir(parents=True,exist_ok=True)
        self.work=self.cache/('work-'+uuid4().hex);self.work.mkdir()
        # argv[0] selects the language driver: clang++ commonly symlinks to
        # clang on Linux. Resolve the executable through PATH, not symlinks.
        self.compiler=os.path.abspath(shutil.which(str(compiler),path=environment.get('PATH')) or str(compiler))
        self.env=environment
        # Linux releases share native content, not their generated directory.
        # MSVC keeps its existing absolute-path identity until a supported
        # equivalent of the GCC/Clang file-prefix mapping is selected.
        self.source_root=Path(source_root).resolve() if source_root is not None and not is_msvc else None
        self.jobs=jobs;self.reuse=reuse;self.is_msvc=is_msvc
        self.stopped=Event();self.lock=Lock();self.processes=set();self.dependencies={}
        self.stats=dict(compiled=0,cache_hits=0,dependency_scans=0,jobs=jobs)
        # Flags include no output directory; update staging paths do not evict
        # objects. Tool and include environments remain part of every key.
        self.tool=dict(path=self.compiler,sha256=digest(self.compiler),platform=os.sys.platform,
            environment={key:environment.get(key) for key in
                ('INCLUDE','LIB','LIBPATH','PATH','CPATH','CPLUS_INCLUDE_PATH','SDKROOT',
                 'CL','_CL_','CXXFLAGS','MACOSX_DEPLOYMENT_TARGET')})
        companions={}
        name=Path(self.compiler).name.lower()
        if name in ('cl','cl.exe'):
            for filename in ('c1xx.dll','c2.dll'):
                path=Path(self.compiler).parent/filename
                if path.is_file():companions[str(path)]=digest(path)
        elif name.startswith('g++'):
            for program in ('cc1plus','as'):
                value=subprocess.check_output([self.compiler,'-print-prog-name='+program],env=environment,text=True).strip()
                path=Path(shutil.which(value,path=environment.get('PATH')) or value)
                if not path.is_file():raise RuntimeError('compiler backend is unavailable: '+value)
                companions[str(path.resolve())]=digest(path)
        self.tool['backends']=companions

    def stop(self):
        self.stopped.set()
        with self.lock:processes=list(self.processes)
        for process in processes:
            if process.poll() is None:
                try:process.terminate()
                except OSError:pass

    def close(self):
        self.stop()
        # Only this invocation's generated directory may be removed.
        self.work.resolve().relative_to(self.cache)
        shutil.rmtree(self.work)

    def run(self,command,*,stdout=None):
        if self.stopped.is_set():raise RuntimeError('native build cancelled')
        process=subprocess.Popen(list(map(str,command)),env=self.env,stdout=stdout)
        with self.lock:
            self.processes.add(process)
            if self.stopped.is_set():process.terminate()
        try:
            code=process.wait()
            if code:raise subprocess.CalledProcessError(code,command)
        finally:
            with self.lock:self.processes.discard(process)

    def snapshot(self,paths):
        return {str(Path(path).resolve()):digest(path) for path in paths}

    def scan(self,source,flags,directory):
        if self.is_msvc:
            target=directory/'preprocessed.txt'
            with target.open('wb') as stream:self.run(flags+['/E',str(source)],stdout=stream)
            paths={str(source)}
            # MSVC may emit paths in the active Windows code page. Never
            # replace undecodable bytes and silently omit a dependency.
            data=target.read_bytes()
            try:text=data.decode('utf-8-sig')
            except UnicodeDecodeError:text=data.decode('mbcs' if os.name=='nt' else 'utf-8')
            for line in text.splitlines():
                found=re.match(r'^\s*#(?:line)?\s+\d+\s+"([^"]+)"',line)
                if found:
                    filename=found.group(1).replace('\\\\','\\')
                    if filename.startswith('<'):continue
                    path=Path(filename)
                    if not path.is_file():path=source.parent/path
                    if not path.is_file():raise FileNotFoundError('compiler dependency unavailable: '+filename)
                    paths.add(str(path.resolve()))
        else:
            target=directory/'dependencies.d'
            self.run(flags+['-M','-MF',str(target),'-MT','codrax-object',str(source)])
            paths=make_dependencies(target.read_text(encoding='utf-8'))
        if str(source) not in paths:raise RuntimeError('compiler dependency record omitted source: '+str(source))
        snapshot=self.snapshot(paths)
        with self.lock:
            for path,checksum in snapshot.items():
                if path in self.dependencies and self.dependencies[path]!=checksum:
                    raise RuntimeError('native dependency changed during build: '+path)
                self.dependencies[path]=checksum
            self.stats['dependency_scans']+=1
        return snapshot

    def source_identity(self,path):
        path=Path(path).resolve()
        if self.source_root is not None:
            try:return '@source/'+path.relative_to(self.source_root).as_posix()
            except ValueError:pass
        return str(path)

    def cache_flags(self,flags):
        if self.source_root is None:return flags
        mapping=_source_prefix_map(self.source_root)
        def include_path(value):
            root=str(self.source_root)
            # Preserve lexical include spelling (notably symlinks and '..');
            # it can affect __FILE__ even when dependencies resolve identically.
            return '@source'+value[len(root):] if value==root or value.startswith(root+os.sep) else value
        result=[];include_next=False
        for flag in flags:
            if flag==mapping:result.append('-ffile-prefix-map=@source/=./')
            elif include_next:result.append(include_path(flag))
            elif flag.startswith('-I') and len(flag)>2:result.append('-I'+include_path(flag[2:]))
            else:result.append(flag)
            include_next=flag=='-I'
        return result

    def compile(self,source,flags):
        source=Path(source).resolve();flags=source_flags([self.compiler]+list(flags[1:]),self.source_root)
        directory=self.work/uuid4().hex;directory.mkdir()
        dependencies=self.scan(source,flags,directory)
        signature=dict(schema='native-build-object/2' if self.source_root is not None else 'native-build-object/1',tool=self.tool,flags=self.cache_flags(flags),
            dependencies={self.source_identity(path):checksum for path,checksum in dependencies.items()})
        key=hashlib.sha256(json.dumps(signature,sort_keys=True).encode()).hexdigest()
        obj=self.cache/(key+('.obj' if os.name=='nt' else '.o'));manifest=obj.with_suffix('.json')
        if self.reuse and obj.is_file() and manifest.is_file():
            try:
                old=json.loads(manifest.read_text(encoding='utf-8'))
                if old['signature']==signature and old['object_sha256']==digest(obj):
                    with self.lock:self.stats['cache_hits']+=1
                    print('native_cache_hit '+source.name,flush=True)
                    return obj
            except (OSError,ValueError,KeyError):pass
        temporary=directory/obj.name
        suffix=['/c','/Fo'+str(temporary)] if self.is_msvc else ['-c','-o',str(temporary)]
        started=time.perf_counter();print('native_compile start '+source.name,flush=True)
        self.run(flags+[str(source)]+suffix)
        if self.snapshot(dependencies)!=dependencies:raise RuntimeError('native dependency changed during compilation: '+str(source))
        if self.stopped.is_set():raise RuntimeError('native build cancelled')
        checksum=digest(temporary);os.replace(temporary,obj)
        temporary_json=directory/'object.json'
        temporary_json.write_text(json.dumps(dict(signature=signature,object_sha256=checksum),sort_keys=True),encoding='utf-8')
        os.replace(temporary_json,manifest)
        with self.lock:self.stats['compiled']+=1
        print('native_compile completed %s elapsed_s=%.3f'%(source.name,time.perf_counter()-started),flush=True)
        return obj

    def objects(self,sources,flags):
        pool=ThreadPoolExecutor(max_workers=self.jobs);futures={}
        try:
            futures={pool.submit(self.compile,source,flags):index for index,source in enumerate(sources)}
            results=[None]*len(sources)
            for future in as_completed(futures):results[futures[future]]=future.result()
            return results
        except BaseException:
            self.stop()
            for future in futures:future.cancel()
            raise
        finally:pool.shutdown(wait=True)

    def validate(self):
        if self.snapshot(self.dependencies)!=self.dependencies:
            raise RuntimeError('native dependencies changed during build; candidate was not accepted')
