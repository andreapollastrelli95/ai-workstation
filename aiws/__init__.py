import os
import sys
from pathlib import Path

__version__ = "5.3.0"

# librerie incluse con l'app (oggi solo comtypes, puro Python): accanto al programma installato
for _base in (Path(__file__).resolve().parent.parent, Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "AI Workstation"):
    _vendor = _base / "vendor"
    if _vendor.is_dir():
        sys.path.append(str(_vendor))
        break
