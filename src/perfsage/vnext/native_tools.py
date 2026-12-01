"""Transport native tool requests before a batch releases its source files.

Admission, ranking, candidate validation and result application belong to C++.
This scoped session only orders admissions, journals reservations and runs the
configured executables. Completed transport replies survive cancellation.
"""
from pathlib import Path
from threading import Condition
from contextlib import nullcontext
import json
import logging
from time import monotonic

from perfsage import native_unit
from perfsage.report_recovery import fenced_json
from .tool_transport import context,apply_updates,restore_preanalysis,application_plan

LOG=logging.getLogger('perfsage.vnext')

def _native(action,outcome,cancelled,**fields):
    started=monotonic();status='failed';unit=outcome.get('unit_identity','unknown')
    LOG.warning('stage=tool_native status=running unit=%s action=%s',unit,action)
    try:
        if action=='reserve':
            result=native_unit.tools(dict(schema='native-analysis-tools-request/1',action='reserve',**fields),
                                     cancelled=cancelled)
            status='completed';return result
        if action=='prepare':native_unit.require_tool_pipeline()
        if action=='io_plan':native_unit.require_io_mapping()
        if action=='apply':fields=dict(fields,plan=application_plan(fields['plan']))
        if isinstance(outcome,native_unit.NativeOwnedOutcome):
            if action=='prepare':result=outcome.prepare_tools(cancelled)
            elif action=='materialize':result=outcome.materialize_tools(fields['reservation'],cancelled)
            elif action=='plan':result=outcome.plan_tools(fields['state'],cancelled)
            elif action=='io_plan':result=outcome.plan_io(cancelled)
            else:result=outcome.apply_tools(fields['plan'],fields['replies'],cancelled)
        else:
            result=native_unit.tools(dict(schema='native-analysis-tools-request/1',
                action='apply_updates' if action=='apply' else action,
                outcome=context(outcome,applying=action=='apply',preparing=action=='prepare'),**fields),cancelled=cancelled)
            if action=='apply':result=apply_updates(outcome,result)
        if action in ('plan','materialize'):
            if action=='materialize':result={'plan':result}
            result=restore_preanalysis(outcome,result)
            if action=='materialize':result=result['plan']
        status='completed';return result
    finally:
        LOG.warning('stage=tool_native status=%s unit=%s action=%s elapsed_s=%.6f',
                    status,unit,action,monotonic()-started)


class ToolSession:
    def __init__(self,run,*,codrax,io_conversion,cancelled,guard=nullcontext,compute=nullcontext):
        self.root=Path(run)/'native-tool-checkpoints'
        self.codrax=codrax;self.io_conversion=io_conversion
        self.cancelled=cancelled;self.guard=guard
        self.compute=compute
        self.condition=Condition();self.next=0
        self.state={}
        self.admission=Path(run)/'native-tool-admission.json'
        path=self.admission
        if path.is_file():self.state=json.loads(path.read_text(encoding='utf8'))

    def _check(self):
        if self.cancelled():raise native_unit.NativeUnitCancelled('tool execution cancelled')

    def _save(self,path,value):
        from .io_writers import disk_writer
        # Device admission, encoding and fsync precede the task fence. Tool
        # reservation order remains protected by the existing condition.
        with disk_writer(self.root.parent,path,self.cancelled):
            fenced_json(path,value,self.guard,self._check,ensure_ascii=False)

    def skip(self,index):
        with self.condition:
            while index!=self.next:
                self._check();self.condition.wait(.2)
            self.next+=1;self.condition.notify_all()

    def run(self,index,outcome,assets,*,resolve_asset=None,io_replies=None):
        self._check()
        with self.compute(1):
            prepared=_native('prepare',outcome,self.cancelled)
        started=monotonic();last_log=started;unit=outcome.get('unit_identity','unknown')
        LOG.warning('stage=tool_admission status=started run_id=%s unit=%s index=%d',
                    self.root.parent.name,unit,index)
        with self.condition:
            while index!=self.next:
                now=monotonic()
                if now-last_log>=5:
                    LOG.warning('stage=tool_admission status=waiting run_id=%s unit=%s index=%d '
                                'waiting_for_index=%d elapsed_s=%.6f',
                                self.root.parent.name,unit,index,self.next,now-started)
                    last_log=now
                self._check();self.condition.wait(.2)
            self._check()
            LOG.warning('stage=tool_admission status=acquired run_id=%s unit=%s index=%d elapsed_s=%.6f',
                        self.root.parent.name,unit,index,monotonic()-started)
        # Only the current index can advance admission. Drop the ordering
        # condition before waiting for compute or for the checkpoint writer.
        with self.compute(1):
            planned=_native('reserve',outcome,self.cancelled,prepared=prepared,state=self.state)
        self._save(self.admission,planned['state'])
        with self.condition:
            self.state=planned['state']
            self.next+=1;self.condition.notify_all()
        self._check()
        with self.compute(1):
            plan=_native('materialize',outcome,self.cancelled,reservation=planned['reservation'])
        dispatched=monotonic()
        LOG.warning('stage=tool_dispatch status=running unit=%s codrax_requests=%d io_records=%d',
                    unit,len(plan['codrax']),len(plan['io']['records']))
        routes={asset['source_id']:asset for asset in assets}
        def route(source_id):
            asset=routes.get(source_id)
            trace=(asset.get('source_supplement') or asset) if asset else None
            if resolve_asset is not None and (trace is None or trace.get('format')=='native_facts' or
                                              not Path(trace['path']).is_file()):
                asset=resolve_asset(source_id);routes[source_id]=asset
            return asset
        folder=self.root/plan['plan_identity'].replace(':','-')
        folder.mkdir(parents=True,exist_ok=True)
        replies=dict(plan_identity=plan['plan_identity'],codrax=[],io=[])
        if io_replies is not None:replies['io']=io_replies
        from . import codrax_runner,io_converter
        for ordinal,item in enumerate(plan['codrax']):
            self._check();saved=folder/('codrax-%d.json'%ordinal)
            reply=json.loads(saved.read_text(encoding='utf8')) if saved.is_file() else None
            if reply is None or reply.get('status')!='succeeded':
                request=json.loads(json.dumps(item['request']))
                try:
                    asset=route(request['trace']['source_id'])
                    if asset is not None:
                        trace_asset=asset.get('source_supplement') or asset
                        request['trace']['path']=trace_asset['path']
                        request['trace']['binary']=trace_asset.get('format')=='openharmony_sys'
                    endpoints=self.codrax['executables']
                    index=ordinal%len(endpoints)
                    ordered=endpoints[index:]+endpoints[:index]
                    dispatch=dict(alternatives=ordered[1:]) if len(ordered)>1 else {}
                    value=codrax_runner._execute(ordered[0],folder/'codrax',request,
                        float(self.codrax['timeout_seconds']),self.cancelled,**dispatch)
                    reply=dict(observation_id=item['id'],status='succeeded',**value)
                except codrax_runner.CodraxCancelled as exc:
                    raise native_unit.NativeUnitCancelled(str(exc)) from exc
                except Exception as exc:
                    self._check()
                    reply=dict(observation_id=item['id'],status='failed',error_type=type(exc).__name__,error=str(exc))
                self._save(saved,reply)
            replies['codrax'].append(reply)
        request=json.loads(json.dumps(plan['io']))
        if io_replies is None and self.io_conversion.get('enabled') and request['records']:
            self._check();saved=folder/'io.json'
            converted=json.loads(saved.read_text(encoding='utf8')) if saved.is_file() else {}
            pending=[row for row in request['records'] if converted.get(row['conversion_id'],{}).get('status')!='mapped']
            if pending:
                request['records']=pending
                config=self.io_conversion
                try:
                    for record in request['records']:
                        asset=route(record['source_id'])
                        if asset is not None:
                            trace_asset=asset.get('source_supplement') or asset
                            path=Path(trace_asset['path']).resolve()
                            record.update(trace_path=str(path),trace_directory=str(path.parent))
                            if not record.get('data_directory'):record['data_directory']=str(path.parent)
                    if config.get('mode')=='directory_map':
                        refreshed,_=io_converter._directory_map_records(folder,request,config,cancel_check=self.cancelled)
                    else:refreshed=io_converter._execute(folder,request,config,cancel_check=self.cancelled)['records']
                    converted.update(refreshed)
                except Exception as exc:
                    self._check()
                    converted.update({row['conversion_id']:dict(conversion_id=row['conversion_id'],status='failed',
                        error_type=type(exc).__name__,reason=str(exc)) for row in request['records']})
                self._save(saved,converted)
            replies['io']=list(converted.values())
        self._check()
        LOG.warning('stage=tool_dispatch status=completed unit=%s elapsed_s=%.6f',unit,monotonic()-dispatched)
        with self.compute(1):
            return _native('apply',outcome,self.cancelled,plan=plan,replies=replies)
