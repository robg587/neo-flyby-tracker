"""Make sure each run uses the code on disk.

Streamlit runs app.py fresh on every rerun, but the modules it imports stay loaded. Run locally,
Streamlit's file watcher reloads a changed module. On Streamlit Community Cloud it didn't: after a
push, app.py was new while ui/core.py was still the old copy in memory, and every page failed with
an ImportError until the app was restarted.

So app.py calls check() before importing anything from this project. When any project file has
changed since the last run, the project's modules are dropped and the imports that follow load
them again. This module itself is never dropped, so it keeps the last stamp. Sessions already in
the middle of a run keep their own references to the old modules and finish normally."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PACKAGES = ("ui", "ai")
_last = {"stamp": None}


def _files():
    yield from ROOT.glob("*.py")
    for pkg in PACKAGES:
        yield from (ROOT / pkg).glob("*.py")


def stamp():
    return tuple(sorted((str(p), p.stat().st_mtime_ns) for p in _files()))


def _ours(name, module):
    """A module of this project that can be loaded again. Not this module, and not the running
    script itself (app.py runs as __main__)."""
    path = getattr(module, "__file__", None) or ""
    return (name not in (__name__, "__main__") and not name.startswith("__")
            and path.startswith(str(ROOT)) and "/venv/" not in path and not path.endswith("app.py"))


def check():
    """Drop the project's modules if any project file changed since the last run, or on the first
    run after this module loads, since older copies may already be in memory then. Returns True
    when it dropped them."""
    now = stamp()
    if now == _last["stamp"]:
        return False
    _last["stamp"] = now
    for name in [n for n, m in list(sys.modules.items()) if _ours(n, m)]:
        sys.modules.pop(name, None)
    return True
