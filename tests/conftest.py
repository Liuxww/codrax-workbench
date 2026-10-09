"""Import deployment helpers as their Linux script entry points do."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'deploy/workbench-linux'))
