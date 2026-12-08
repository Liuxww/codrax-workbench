"""Run both existing frame-replay engines against one physical Trace."""
from pathlib import Path
import json
import subprocess

from .. import native_unit
from ..report_recovery import atomic_json
from .configuration import load_configuration
from .frame_issue_receipt import validate_receipt
from .importer import digest


def replay_trace(case, agent, directory, *, timeout=120):
    path = Path(case['path']).resolve(strict=True)
    source_version = digest(path)
    source_id = case['source_id']
    platform = case['platform']
    frame = case['frame']
    bounds = case['coverage']
    rule = dict(kind='frame_thread_runnable_at_least', threshold_ns=case.get('threshold_ns', 4_000_000))
    request = dict(schema='workbench-frame/1', investigation_id=case['case_id'], replay_rule=rule,
                   target=dict(path=str(path), source_id=source_id, source_version=source_version,
                               platform=platform, frame=frame, search=bounds, coverage=bounds))
    directory.mkdir(parents=True, exist_ok=True)
    request_path = directory / 'workbench-frame.json'
    atomic_json(request_path, request)
    configuration = load_configuration()
    configuration['frame_platform'] = platform
    configuration['jank_detection']['mode'] = 'jank_event_sync'
    native = native_unit.execute(dict(schema='native-summary-frame-scan-request/1',
        thread_id=0, configuration=configuration, **bounds,
        source=dict(source_id=source_id, path=str(path), format='text_ftrace', side='target',
                    platform=platform, sha256=source_version),
        frame_issue_replay=dict(rule, seed=dict(frame_id=frame['frame_id'], thread_id=frame['tid'],
                                               start_ns=frame['start_ns'], end_ns=frame['end_ns']))))
    atomic_json(directory / 'workbench-replay.json', native)
    args = [str(Path(agent).resolve(strict=True)), 'workbench-replay-seed', str(request_path.resolve())]
    result = dict(schema='perfsage-contract-replay/1', case_id=case['case_id'], source_version=source_version,
                  platform=platform, frame=frame, assistance='blind', workbench=native.get('seed'),
                  workbench_build=native_unit.implementation_identity(), agent_build=digest(agent))
    try:
        process = subprocess.run(args, cwd=directory, capture_output=True, timeout=timeout)
        if process.returncode:
            result.update(status='agent_failed', agent_error=process.stderr.decode('utf-8', errors='replace'))
        else:
            (directory / 'agent-replay.json').write_bytes(process.stdout)
            try:
                raw = json.loads(process.stdout)
                result['agent'] = validate_receipt(raw['workbench_frame']['replay'], request)
                result['status'] = replay_status(result['workbench'], result['agent'])
            except (KeyError, TypeError, ValueError) as error:
                result.update(status='agent_receipt_invalid', agent_error=str(error))
    except subprocess.TimeoutExpired:
        result['status'] = 'agent_timeout'
    if digest(path) != source_version:
        result['status'] = 'source_changed'
    atomic_json(directory / 'evaluation.json', result)
    return result


def replay_status(native, agent):
    observed = ('confirmed', 'excluded')
    if not native or native['status'] not in observed or agent['status'] not in observed:
        return 'insufficient'
    return ('consistent' if (native['measured_ns'], native['status']) ==
            (agent['measured_ns'], agent['status']) else 'different')
