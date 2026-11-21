"""Compatibility alias for the renamed ``aaroh`` package.

The project was renamed from ``sentinel`` to ``aaroh``. Anything still pointing
at the old name — a start command in a hosting dashboard, a saved bookmark, an
old script — keeps working through this shim instead of failing on import.

Nothing here is imported by the application itself; ``aaroh`` is the real
package. This exists purely so a stale ``uvicorn sentinel.app.server:app``
still boots.
"""
import sys as _sys
from pathlib import Path as _Path

_ROOT = _Path(__file__).resolve().parent.parent
if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))
