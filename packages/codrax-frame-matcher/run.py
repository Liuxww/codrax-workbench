import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/"src"))
from codrax_frame_matcher.__main__ import main
main()
