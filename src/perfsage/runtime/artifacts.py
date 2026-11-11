"""Content-addressed, streaming object IO outside database transactions."""
import hashlib
import os
from pathlib import Path
import tempfile
from contextlib import nullcontext

from .contracts import ObjectRef


def _filesystem_path(path):
    value=str(Path(path).resolve())
    if os.name=='nt' and not value.startswith('\\\\?\\'):
        value=('\\\\?\\UNC\\'+value[2:] if value.startswith('\\\\') else '\\\\?\\'+value)
    return Path(value)


class LocalArtifactStore:
    """A shared mount can use the same store; callers authorize access domains."""
    def __init__(self,root):
        self.root=_filesystem_path(root)
        self.root.mkdir(parents=True,exist_ok=True)

    def _path(self,ref):
        domain=hashlib.sha256(ref.access_domain.encode('utf8')).hexdigest()
        # Never interpret an external object ID or access domain as a path.
        if ref.object_id!='sha256:'+ref.checksum:
            raise ValueError('unsupported object identity')
        root=self.root/'managed-inputs' if ref.schema_version=='codrax-trace-source/2' else self.root
        return root/domain/ref.checksum[:2]/ref.checksum

    def put(self,source,*,schema_version,access_domain,publication_guard=None,before_publish=None,after_publish=None):
        domain=hashlib.sha256(access_domain.encode('utf8')).hexdigest()
        staging=self.root/domain/'staging';staging.mkdir(parents=True,exist_ok=True)
        fd,name=tempfile.mkstemp(dir=str(staging),prefix='object-')
        digest=hashlib.sha256()
        try:
            with os.fdopen(fd,'wb') as output:
                while True:
                    block=source.read(1024*1024)
                    if not block:break
                    digest.update(block);output.write(block)
                output.flush();os.fsync(output.fileno())
            checksum=digest.hexdigest()
            ref=ObjectRef('sha256:'+checksum,checksum,schema_version,access_domain)
            destination=self._path(ref);destination.parent.mkdir(parents=True,exist_ok=True)
            # Same content converges to one immutable object, including races.
            with publication_guard(ref) if publication_guard else nullcontext():
                if before_publish:before_publish(ref)
                reuse=False
                if ref.schema_version=='codrax-trace-source/2' and destination.exists():
                    try:self.verify(ref);reuse=True
                    except ValueError:pass
                if reuse:os.unlink(name)
                else:os.replace(name,destination)
                if after_publish:after_publish(ref)
            return ref
        finally:
            if os.path.exists(name):os.unlink(name)

    def verify(self,ref):
        if ref.schema_version in ('codrax-trace-source/1','codrax-trace-source/2'):
            with self._path(ref).open('rb'):pass
            return ref
        digest=hashlib.sha256()
        with self._path(ref).open('rb') as source:
            for block in iter(lambda:source.read(1024*1024),b''):digest.update(block)
        if digest.hexdigest()!=ref.checksum:raise ValueError('artifact checksum mismatch')
        return ref

    def open(self,ref,*,access_domain):
        if ref.access_domain!=access_domain:raise PermissionError('object access domain mismatch')
        return self._path(ref).open('rb')

    def local_read_path(self,ref,*,access_domain):
        """Read capability for indexed derived files on this mounted adapter."""
        if ref.access_domain!=access_domain:raise PermissionError('object access domain mismatch')
        return self._path(ref)

    def delete_managed_input(self,ref):
        if ref.schema_version!='codrax-trace-source/2':raise ValueError('only managed input objects can be collected')
        path=self._path(ref)
        if _filesystem_path(path)!=path:raise ValueError('managed input path contains a link; not removed')
        if path.exists():path.unlink()
        return not path.exists()
