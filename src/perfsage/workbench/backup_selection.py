"""Conservative omission of task-owned, regenerable completed-run data."""
import json
from pathlib import Path
from perfsage.result_retention import WORK_DIRECTORIES, WORK_FILES
from perfsage.output_branding import report_path


class BackupSelection:
    def __init__(self,root,db):
        self.root=Path(root).absolute();self.completed=set();self.protected=set()
        unfinished={(project,run_id) for project,run_id in db.execute(
            "SELECT project_id,engine_run_id FROM jobs WHERE status!='completed' AND engine_run_id IS NOT NULL")}
        owners={}
        for path,status,project,run_id in db.execute('SELECT a.path,j.status,j.project_id,j.engine_run_id FROM artifacts a JOIN jobs j ON j.id=a.job_id'):
            candidate=self._local(path)
            if candidate is None:continue
            self._protect(candidate)
            if candidate.name in ('report.html','codrax-report.html'):
                owners.setdefault(candidate.parent,set()).add('unfinished' if (project,run_id) in unfinished else status)
        for (path,) in db.execute('SELECT storage_path FROM assets'):
            candidate=self._local(path)
            if candidate is not None:self._protect(candidate)
        for run,statuses in owners.items():
            if statuses!={'completed'}:continue
            try:
                manifest_path=run/'import.json'
                if manifest_path.is_symlink() or run.resolve()!=run:continue
                manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
                if not isinstance(manifest,dict) or manifest.get('schema')!='perfsage-vnext-import/1':continue
                if manifest.get('cache_scope')!='run':continue
                if not report_path(run).is_file():continue
                if not any((run/name).is_file() for name in ('analysis.json','result.json')):continue
            except (OSError,ValueError,TypeError):continue
            self.completed.add(run)

    def _local(self,path):
        if not path:return None
        candidate=Path(path).absolute()
        try:candidate.relative_to(self.root)
        except ValueError:return None
        return candidate

    def _protect(self,path):
        self.protected.add(path)
        for parent in path.parents:
            if parent==self.root:break
            self.protected.add(parent)

    def omit(self,path):
        path=Path(path).absolute()
        if path in self.protected:return False
        for run in path.parents:
            if run not in self.completed:continue
            parts=path.relative_to(run).parts
            if run/parts[0] in self.protected:return False
            if parts[0] in WORK_DIRECTORIES:return True
            for base in WORK_FILES:
                if base.endswith('.sqlite') and parts[0].startswith(base):
                    if run/base in self.protected or run/(base+'.artifacts') in self.protected:return False
                    return True
            if len(parts)==1:
                name=parts[0]
                return name in WORK_FILES or name.startswith('checkpoint-') and name.endswith('.json')
            return False
        return False
