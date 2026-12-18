"""Run the MediFlow Flask app with a file-controlled utcnow clock (test harness only)."""
from __future__ import annotations
import os
from datetime import datetime, timezone
from pathlib import Path

CLOCK_FILE = Path(os.environ.get("MEDIFLOW_CLOCK_FILE", "/tmp/opencode/mediflow-critical-e2e/clock.txt"))

import app.common.base as base

_REAL = base.utcnow

def fake_utcnow() -> datetime:
    try:
        raw = CLOCK_FILE.read_text().strip()
        if raw:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception:
        pass
    return _REAL()

base.utcnow = fake_utcnow

# Patch modules already importing the real function before app creation too.
import sys
from app import create_app

application = create_app()
for mod in list(sys.modules.values()):
    name = getattr(mod, "__name__", "")
    if name.startswith("app.") and hasattr(mod, "utcnow") and getattr(mod, "utcnow") is _REAL:
        setattr(mod, "utcnow", fake_utcnow)

application.config["MEDIFLOW_FAKE_CLOCK_FILE"] = str(CLOCK_FILE)
application.run(host="127.0.0.1", port=5050, use_reloader=False, threaded=True)
