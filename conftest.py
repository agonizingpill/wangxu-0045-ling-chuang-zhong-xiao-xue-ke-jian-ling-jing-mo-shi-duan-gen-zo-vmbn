"""Pytest bootstrap for test suites mounted at the repository root.

The FastAPI application lives in ``backend/``; make its package root
importable when pytest is invoked from ``/workspace`` against an injected
``tests/`` directory.
"""
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent / "backend"
if BACKEND_ROOT.is_dir() and str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
