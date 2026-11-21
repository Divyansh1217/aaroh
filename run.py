#!/usr/bin/env python3
"""Aaroh entry point — delegates to the CLI in ``aaroh.app.cli``.

  python run.py analyze RELIANCE.NS --reason
  python run.py receipt RELIANCE.NS
  python run.py validate RELIANCE.NS --reason

Paper research only. Nothing here places a real order.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from aaroh.app.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
