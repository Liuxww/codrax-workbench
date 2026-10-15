"""Business composition for durable plans; no Trace computation lives here."""
from .repository import Conflict


class ExecutionCoordinator:
    def __init__(self,repository,publication,*,managed_sources=None):
        self.repository=repository;self.publication=publication;self.managed_sources=managed_sources

    def register_plan(self,task,units):
        units=tuple(sorted(units,key=lambda unit:(unit.semantic_ordinal,unit.unit_id)))
        identities={unit.unit_id for unit in units}
        if len(identities)!=len(units):raise ValueError('duplicate work unit identity')
        if any(unit.task_id!=task.task_id or unit.request_revision!=task.request_revision for unit in units):
            raise Conflict('plan belongs to a different request')
        if any(not set(unit.dependencies)<=identities for unit in units):
            raise Conflict('plan has external dependencies')
        # Dependency registration is topological; partial registration on retry
        # reuses identical units rather than changing budgets or ordinals.
        for unit in units:self.repository.register_unit(unit)
        self.repository.seal_plan(task.task_id,task.request_revision,tuple(unit.unit_id for unit in units))
        return tuple(unit.unit_id for unit in units)

    def register_prepared_plan(self,planner,task):
        units=planner.plan(task)
        from .source_materialization import read_descriptor
        managed=False
        for unit in units:
            if unit.stage=='trace-analysis':
                request=read_descriptor(planner.objects,unit.input_refs[0],access_domain=task.request_ref.access_domain)
                managed=managed or any(row['ref']['schema_version']=='codrax-trace-source/2' for row in request['inputs'])
        if managed and self.managed_sources is None:raise ValueError('managed inputs require lifecycle composition')
        identities=self.register_plan(task,units)
        if managed:self.managed_sources.bind_plan(task,units)
        return identities

    def ready_units(self,task_id):
        return self.repository.ready_units(task_id)

    def freeze_population(self,objects,task_id,request_revision):
        from .population_snapshot import PopulationSnapshots
        return PopulationSnapshots(self.repository,objects).freeze(task_id,request_revision)

    def freeze_investigation(self,objects,task_id,request_revision,ratio):
        from .investigation_plan import InvestigationPlans
        return InvestigationPlans(self.repository,objects).freeze(task_id,request_revision,ratio)

    def register_deepening(self,objects,plan_ref,profile_ref):
        from .deepening import DeepeningTasks
        return DeepeningTasks(self.repository,objects).register(plan_ref,profile_ref)

    def finalize(self,task_id,request_revision):
        result=self.publication.finalize_if_current(task_id,request_revision)
        if self.managed_sources is not None:
            try:self.managed_sources.collect()
            except Exception:
                import logging
                logging.getLogger(__name__).exception('managed input collection deferred for %s',task_id)
        return result
