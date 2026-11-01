"""Shared filename inventory; importing it never loads an analysis runtime."""
IGNORED={'.git','.pytest_cache','.codrax','__pycache__','node_modules','outputs','cache',
         'stage-cache','trace_cache','trace-parse-cache','codrax-workspaces',
         'converted-traces','codrax-text-traces','.venv','venv'}
IGNORED_FILES={'manifest.json','metadata.json'}
TRACE_EXTENSIONS=('.ftrace','.systrace','.trace','.sys','.html','.gz','.zip',
                  '.perfetto-trace','.pftrace','.htrace')
