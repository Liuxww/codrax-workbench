"""Linux fixed releases. Only the installer writes the selection files."""
import json
import os
from pathlib import Path
import shlex
import select
import signal
import socket
import subprocess
import sys
import time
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
                python, env = launch(target)
                args = [python, '-m', __name__, str(workspace), str(deployment), host, str(port)]
                if child is None:
                    child = subprocess.Popen(args, env=env)
                else:
                    # Construct the candidate while the old listener is still serving.
                    # Only one Web lifespan may consume analysis_requests at a time.
                    started = time.monotonic()
                    control, peer = socket.socketpair()
                    with control, peer:
                        fd = peer.fileno()
                        candidate = subprocess.Popen([*args, str(fd)], env=env, pass_fds=(fd,))
                        peer.close()
                        try:
                            while not stopped.is_set() and selection(anchor, web=True) == target:
                                if not select.select([control], [], [], .25)[0]:
                                    continue
                                if control.recv(1) != b'R':
                                    print(f'Web preparation failed release={target.name} exit={candidate.wait()}',flush=True)
                                    break
                                print(f'Web prepared release={target.name} elapsed_s={time.monotonic()-started:.3f}',flush=True)
                                child.terminate()
                                child.wait()
                                control.sendall(b'G')
                                child = candidate
                                break
                        finally:
                            if child is not candidate:
                                candidate.terminate()
                                candidate.wait()
                    if child is not candidate:
                        stopped.wait(.25)
                        continue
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

    workspace, config, host, port, *handoff = sys.argv[1:]
    settings = load_deployment(Path(config), int(port))
    settings.pop('codrax', None)
    settings.pop('shared_directories', None)
    app = create_app(Path(workspace), scheduler=RemoteScheduler(),
                     cluster_monitor=from_environment(), **settings)
    if handoff:
        with socket.socket(fileno=int(handoff[0])) as control:
            control.sendall(b'R')
            if control.recv(1) != b'G':
                sys.exit(1)
    uvicorn.run(app, host=host, port=int(port), proxy_headers=False, access_log=False)
