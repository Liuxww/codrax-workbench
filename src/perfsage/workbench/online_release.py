"""Linux fixed releases. Only the installer writes the selection files."""
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
from threading import Event


def selection(anchor, *, web=False):
    state = anchor.parent.parent / 'config' / ('online-' + anchor.name)
    if web:
        import fcntl
        # A trial is visible only while the publishing process holds the lock.
        try:
            trial = state.with_suffix('.trial').open()
        except FileNotFoundError:
            pass
        else:
            with trial:
                try:
                    fcntl.flock(trial, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    return anchor.parent / trial.read().strip()
    if state.exists():
        return anchor.parent / json.loads(state.read_text())['active']
    return anchor


def launch(root):
    env = os.environ.copy()
    for line in (root / 'native-runtime.env').read_text().splitlines():
        key, value = shlex.split(line)[0].split('=', 1)
        env[key] = value
    return str(root / 'venv/bin/python'), env


def worker_release(anchor, projection):
    pinned = projection.get('worker_release')
    if not pinned:
        return selection(anchor)
    if Path(pinned).name != pinned or pinned in ('.', '..'):
        raise ValueError('invalid worker release: ' + pinned)
    root = anchor.parent / pinned
    if not (root / 'release.json').is_file():
        raise ValueError('missing recovery release: ' + pinned)
    return root


def supervise(anchor, workspace, deployment, host, port):
    stopped = Event()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    child = current = None
    try:
        while not stopped.is_set():
            target = selection(anchor, web=True)
            if current != target:
                if child is not None:
                    child.terminate()
                    child.wait()
                python, env = launch(target)
                child = subprocess.Popen([python, '-m', __name__, str(workspace),
                                          str(deployment), host, str(port)], env=env)
                current = target
                print(f'Web release={current.name} pid={child.pid} scheduler={os.getpid()}', flush=True)
            elif child.poll() is not None:
                print(f'Web exited release={current.name} status={child.returncode}', flush=True)
                child = current = None
                stopped.wait(2)
            stopped.wait(.25)
    finally:
        if child is not None:
            child.terminate()
            child.wait()


class RemoteScheduler:
    started = True
    external_dispatcher = True

    def notify_revocation(self, *args, **kwargs):
        # Intent is durable in SQLite. Wake the parent without a second dispatcher.
        os.kill(os.getppid(), signal.SIGUSR1)


if __name__ == '__main__':
    import uvicorn
    from .app import create_app
    from .deployment import load_deployment
    from ..runtime.cluster_monitor import from_environment

    workspace, config, host, port = sys.argv[1:]
    settings = load_deployment(Path(config), int(port))
    settings.pop('codrax', None)
    settings.pop('shared_directories', None)
    app = create_app(Path(workspace), scheduler=RemoteScheduler(),
                     cluster_monitor=from_environment(), **settings)
    uvicorn.run(app, host=host, port=int(port), proxy_headers=False, access_log=False)
