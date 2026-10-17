import json
from pathlib import Path
import runpy
from types import SimpleNamespace
import pytest










def full_run(root,name,created):
    path=root/name;path.mkdir()
    (path/'import.json').write_text(json.dumps({'schema':'perfsage-vnext-import/1','created':created}),encoding='utf-8')
    return path




