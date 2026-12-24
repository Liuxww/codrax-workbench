"""Inspect or regenerate a version summary using its verified saved packet."""
from time import monotonic

from ..vnext.result_store import ResultReader
from ..vnext.run_pipeline import AnalysisContext
from ..vnext.run_store import read_json
from ..vnext.summary_publication import version_summary_retry_input, _retry_saved_summary
from .artifacts import _controlled
from .contracts import WorkbenchError
from .operation_summary_replay import SummaryReplayRecords, write_replay_preview
from .worker import execution_run


def saved_version(store, job, platform=None):
    if job['kind'] != 'analysis' or job['status'] not in ('completed','partial') or not job['engine_run_id']:
        raise WorkbenchError('version_replay_source_unavailable',409)
    with store.db() as db:
        artifact = db.execute(
            "SELECT path,sha256 FROM artifacts WHERE job_id=? AND name='analysis.json' AND state='published'",
            (job['id'],)).fetchone()
    if not artifact:
        raise WorkbenchError('version_replay_source_unavailable',409)
    run = execution_run(store,job)
    try:
        path = _controlled(store,job['project_id'],artifact['path'])
        result = ResultReader(path).read(('kind','frame_card_schema','report_layout','platform_reports','frame_problem_index',
                                          'run_id','status','analysis_fingerprint','overview'))
        proof = version_summary_retry_input(run,result,replay=True)
        manifest = read_json(run/'import.json') if proof else None
    except (OSError, ValueError) as error:
        raise WorkbenchError('version_replay_source_unavailable',409) from error
    if not proof:
        raise WorkbenchError('version_replay_packet_unavailable',409,'缺少与已发布报告一致的版本总结证据包。')
    if 'platform_proofs' in proof:
        choices = proof['platform_proofs']
        if platform is None and len(choices)==1:
            platform = next(iter(choices))
        if platform is None:
            raise WorkbenchError('version_replay_platform_required',409,'请选择报告平台。')
        if platform not in choices:
            raise WorkbenchError('version_replay_packet_unavailable',409)
        proof = choices[platform]
        result = {**result,**result['platform_reports'][platform]}
    elif platform not in (None,'default'):
        raise WorkbenchError('version_replay_packet_unavailable',409)
    return result,proof,manifest,artifact['sha256'],platform or 'default'


class VersionSummaryReplays(SummaryReplayRecords):
    def __init__(self, store, settings):
        super().__init__(store,settings,'version-summary-replays',error_prefix='version_replay')

    def run(self, record, selection):
        result,proof,manifest,_,_ = selection

        def execute(directory):
            overview = result['overview']
            record.update(original_summary=overview.get('agent_version_summary'),
                          request=proof['request'], source_input_sha256=proof['input_sha256'])
            if record['mode']=='inspect':
                record.update(status='succeeded')
                return
            context = AnalysisContext(run=directory,manifest=manifest,config=manifest.get('config',{}),
                workers=1,backend='cpp',analysis_fingerprint=result['analysis_fingerprint'],catalog=None,
                started=monotonic(),summary_model=self.model_settings(record))
            (directory/'operation-summaries').mkdir()
            updated = _retry_saved_summary(context,result,proof,lambda:False,lambda _:None)
            overview = updated['overview']
            summary = overview['agent_version_summary']
            if summary.get('status')!='succeeded' or not summary.get('html'):
                record.update(status='failed', error_code='version_replay_generation_failed', summary=summary)
                return
            data = dict(report_layout=dict(result['report_layout'],pages=['overview'],report_name='版本总结回放'),
                        overview=overview,frame={'items':[]})
            write_replay_preview(directory,data,'版本总结回放')
            record.update(status='succeeded',summary=summary,preview_available=True)

        self.execute_record(record,execute)
