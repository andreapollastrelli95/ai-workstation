import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from aiws.app import main
    main()
except Exception as e:  # senza console: mostra l'errore e registralo
    import ctypes
    import traceback
    from aiws.core import log
    log.error(traceback.format_exc())
    ctypes.windll.user32.MessageBoxW(None, f"AI Workstation non si è avviata:\n{e}", "AI Workstation", 0x10)
