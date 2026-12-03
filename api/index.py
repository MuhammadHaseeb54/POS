"""Root Vercel entrypoint forwarding requests into anzish_pos/api/index.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

APP_DIR = Path(__file__).resolve().parent.parent / "anzish_pos"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

_target = APP_DIR / "api" / "index.py"
_spec = importlib.util.spec_from_file_location("anzish_pos_web_entry", _target)
if _spec is None or _spec.loader is None:
    raise RuntimeError(f"Unable to load Anzish POS entrypoint at {_target}")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

app = _mod.app
