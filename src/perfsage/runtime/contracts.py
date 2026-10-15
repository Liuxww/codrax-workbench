"""Small durable descriptors shared by local and distributed orchestration."""
from dataclasses import asdict, dataclass
import hashlib
import json
from typing import Optional, Protocol, Tuple


def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)


def content_digest(value):
    return hashlib.sha256(encode(value).encode('utf8')).hexdigest()


@dataclass(frozen=True)
class ObjectRef:
    object_id: str
    checksum: str
    schema_version: str
    access_domain: str

    def __post_init__(self):
        if any(not isinstance(value,str) or not value for value in asdict(self).values()):
            raise ValueError('object references require identity, schema and access domain')
        if len(self.checksum)!=64 or any(c not in '0123456789abcdef' for c in self.checksum):
            raise ValueError('object checksum must be SHA-256')


@dataclass(frozen=True)
class TaskRecord:
    task_id: str
    request_ref: ObjectRef
    revision: int
    request_revision: int
    status: str
    cancel_revision: Optional[int]=None
    published_commit_ref: Optional[str]=None


@dataclass(frozen=True)
class ResourceDemand:
    workers: int=1
    memory_bytes: int=0
    storage_bytes: int=0

    def __post_init__(self):
        if any(type(v) is not int or v<0 for v in asdict(self).values()) or self.workers<1:
            raise ValueError('resource demands require positive workers and nonnegative bytes')


@dataclass(frozen=True)
class WorkUnit:
    task_id: str
    request_revision: int
    semantic_key: str
    plan_revision: str
    stage: str
    input_refs: Tuple[ObjectRef,...]
    dependencies: Tuple[str,...]=()
    semantic_ordinal: int=0
    budget_slice_ref: Optional[ObjectRef]=None
    case_execution: Optional[Tuple[str,str]]=None

    def __post_init__(self):
        if (type(self.request_revision) is not int or self.request_revision<1
                or type(self.semantic_ordinal) is not int or self.semantic_ordinal<0
                or not all(isinstance(v,str) and v for v in (self.task_id,self.semantic_key,self.plan_revision,self.stage))):
            raise ValueError('invalid work unit identity')
        if not isinstance(self.input_refs,tuple) or not self.input_refs or any(not isinstance(ref,ObjectRef) for ref in self.input_refs):
            raise ValueError('work unit inputs must be immutable object references')
        if not isinstance(self.dependencies,tuple) or any(not isinstance(v,str) or not v for v in self.dependencies):
            raise ValueError('invalid work dependencies')
        if len(set(self.dependencies))!=len(self.dependencies):raise ValueError('duplicate dependencies')

    @property
    def unit_id(self):
        return 'unit-'+content_digest([self.task_id,self.request_revision,self.semantic_key,self.plan_revision])


@dataclass(frozen=True)
class WorkLease:
    unit_id: str
    owner_id: str
    node_id: str
    fence_epoch: int
    expires_at: float
    grant_ref: str
    workers: int=1

    def __post_init__(self):
        if type(self.workers) is not int or self.workers<1:
            raise ValueError('lease workers must be a positive integer')


@dataclass(frozen=True)
class StopReceipt:
    unit_id: str
    owner_id: str
    fence_epoch: int
    compute_stopped: bool
    memory_released: bool
    storage_released: bool

    def __post_init__(self):
        if any(type(v) is not bool for v in (self.compute_stopped,self.memory_released,self.storage_released)):
            raise ValueError('release receipts require explicit boolean proof')


@dataclass(frozen=True)
class CommitRef:
    commit_id: str
    unit_id: str
    content_digest: str
    artifacts: Tuple[ObjectRef,...]


class TaskRepository(Protocol):
    def create_idempotent(self,key: str,request_ref: ObjectRef) -> TaskRecord: ...
    def load(self,task_id: str) -> TaskRecord: ...
    def request_cancel(self,task_id: str,expected_revision: int) -> TaskRecord: ...
    def load_unit_commit(self,unit_id: str) -> Optional[CommitRef]: ...
    def result_snapshot(self,task_id: str) -> Tuple[TaskRecord,Tuple[Tuple[WorkUnit,Optional[CommitRef]],...]]: ...
    def population_snapshot(self,task_id: str,request_revision: int) -> Tuple[TaskRecord,Optional[ObjectRef]]: ...
    def save_population_snapshot(self,task_id: str,request_revision: int,
        commits: Tuple[Tuple[str,str,str],...],ref: ObjectRef) -> ObjectRef: ...
    def investigation_plan(self,task_id: str,request_revision: int,policy_digest: str) -> Optional[ObjectRef]: ...
    def save_investigation_plan(self,task_id: str,request_revision: int,population: ObjectRef,
        policy_digest: str,ref: ObjectRef,*,selected: Tuple[Tuple[str,str],...]=()) -> ObjectRef: ...
    def investigation_result(self,lease: WorkLease,plan: ObjectRef,observation_id: str) -> Optional[ObjectRef]: ...
    def begin_investigation(self,lease: WorkLease,plan: ObjectRef,observation_id: str,source_id: str,*,profile: Optional[ObjectRef]=None) -> Optional[ObjectRef]: ...
    def record_model_outcome(self,lease: WorkLease,plan: ObjectRef,observation_id: str,profile: ObjectRef,outcome: str) -> None: ...
    def finish_investigation(self,lease: WorkLease,plan: ObjectRef,observation_id: str,result: ObjectRef) -> ObjectRef: ...
    def commit_unit_if_current(self,lease: WorkLease,request_revision: int,
                               artifacts: Tuple[ObjectRef,...]) -> CommitRef: ...


class WorkflowPort(Protocol):
    async def start(self,task: TaskRecord) -> str: ...
    async def signal_cancel(self,task: TaskRecord,reason: str) -> None: ...


class WorkExecutorPort(Protocol):
    def execute(self,unit: WorkUnit,lease: WorkLease) -> Tuple[ObjectRef,...]: ...
    def cancel(self,lease: WorkLease) -> StopReceipt: ...


class ClusterMonitorPort(Protocol):
    def snapshot(self,after: str='',limit: int=50) -> dict: ...
    def performance(self) -> dict: ...
