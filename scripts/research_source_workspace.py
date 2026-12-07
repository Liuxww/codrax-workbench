"""Configure only source_root + llm; resume committed-source research safely."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import os
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))


@contextmanager
def exclusive(path):
    """OS lock releases on process exit; no stale PID lock after interruption."""
    with path.open('a+b') as stream:
        stream.seek(0);stream.write(b'0');stream.flush();stream.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise ValueError('this research workspace is already running')
        try:yield
        finally:
            stream.seek(0)
            if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path)
    parser.add_argument('--source-root',type=Path,help='Git checkout, bare mirror or repo root; overrides config')
    parser.add_argument('--workspace',type=Path,help='persistent ledger and private task root outside source/core')
    parser.add_argument('--model-config',type=Path,help='reuse existing workbench model settings; no secret copied to artifacts')
    parser.add_argument('--materialize',action='store_true',help='explicitly fetch missing selected blobs from origin without moving refs')
    parser.add_argument('--limit',type=int,help='optional number of chunks this invocation; absent means continue to completion or blocker')
    parser.add_argument('--retry-failed',action='store_true',help='explicit new model attempt for recorded failures; original records remain')
    args=parser.parse_args()
    if args.limit is not None and args.limit<1:parser.error('--limit must be positive')
    settings=json.loads(args.config.read_text(encoding='utf8')) if args.config else {}
    if args.source_root:settings['source_root']=str(args.source_root)
    if 'source_root' not in settings:parser.error('--source-root or config.source_root required')
    if args.workspace:settings['workspace']=str(args.workspace)
    if not args.config and 'workspace' not in settings:parser.error('--workspace required without --config')
    root=Path(settings['source_root']).resolve()
    workspace=Path(settings['workspace'] if 'workspace' in settings else args.config.resolve().parent/'research-state').resolve()
    if workspace==root or root in workspace.parents or workspace in root.parents:
        raise ValueError('research state must be outside the source tree')
    workspace.mkdir(parents=True,exist_ok=True)
    private=Path(settings.get('private_workspace',str(workspace/'private'))).resolve();private.mkdir(parents=True,exist_ok=True)
    model=dict(settings.get('llm') or {})
    if args.model_config:
        from perfsage.config import Settings
        configured=Settings.from_file(args.model_config)
        if not configured.model_endpoint or not configured.model_api_key:raise ValueError('workbench model is not configured')
        endpoint=configured.model_endpoint.rstrip('/')
        if not endpoint.endswith('/chat/completions'):endpoint+='/chat/completions'
        os.environ['CODRAX_SOURCE_PROCESS_KEY']=configured.model_api_key
        model.update(endpoint=endpoint,model=configured.model_name,api_key_env='CODRAX_SOURCE_PROCESS_KEY',
            thinking=configured.model_thinking,timeout_seconds=configured.model_timeout_seconds)
    if not model.get('endpoint') or not model.get('model'):parser.error('configure llm or use --model-config')
    model.setdefault('enabled',True);model.setdefault('allowed_domains',['internal'])
    model.setdefault('daily_calls',None);model.setdefault('daily_token_reservations',None)
    model.setdefault('max_request_reservation',32000);model.setdefault('max_output_tokens',5000);model.setdefault('timeout_seconds',180)
    settings.update(workspace=str(workspace),private_workspace=str(private),llm=model)
    from perfsage.evolution.source_workspace import run,materialize,SourceMaterializationError
    def progress(event):print(json.dumps(event,ensure_ascii=False),file=sys.stderr,flush=True)
    with exclusive(workspace/'research.lock'):
        from perfsage.evolution.implementation import private_root,core_root
        private_root(private,core_root())
        if private==root or root in private.parents or private in root.parents:raise ValueError('private workspace overlaps source')
        if args.materialize:
            try:materialize(settings,progress)
            except SourceMaterializationError as error:
                print(json.dumps(error.receipt,ensure_ascii=False),flush=True)
                raise SystemExit(3)
        result=run(settings,limit=args.limit,retry_failed=args.retry_failed,progress=progress)
    print(json.dumps(result,ensure_ascii=False))
    if not result['research_complete']:raise SystemExit(2)


if __name__=='__main__':main()
