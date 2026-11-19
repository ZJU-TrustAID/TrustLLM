from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
WEB_DEMO = ROOT / "web_demo"
for path in (str(SRC), str(WEB_DEMO)):
    if path not in sys.path:
        sys.path.insert(0, path)
