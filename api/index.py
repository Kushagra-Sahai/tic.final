from __future__ import annotations

import os
import sys
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Vercel functions should not write runtime data into the deployed code bundle.
os.environ.setdefault("TIC_DATA_DIR", "/tmp/tic-duty-slip-data")
os.environ.setdefault("TIC_UPLOADS_DIR", "/tmp/tic-duty-slip-uploads")
os.environ.setdefault("SESSION_COOKIE_SECURE", "true")

from backend.app import app  # noqa: E402
