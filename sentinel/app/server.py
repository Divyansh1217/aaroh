"""Compatibility alias: ``uvicorn sentinel.app.server:app`` still boots.

The real module is :mod:`aaroh.app.server`; this re-exports its ``app`` so a
hosting dashboard whose start command predates the rename keeps working.
"""
from aaroh.app.server import *       # noqa: F401,F403
from aaroh.app.server import app     # noqa: F401
