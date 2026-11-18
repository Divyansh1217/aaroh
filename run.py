#!/usr/bin/env python3
"""Sentinel entry point — delegates to the CLI in ``sentinel.app.cli``.

  python run.py analyze RELIANCE.NS --reason
  python run.py receipt RELIANCE.NS
  python run.py validate RELIANCE.NS --reason

Paper research only. Nothing here places a real order.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sentinel.app.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
