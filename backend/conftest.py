"""Pytest bootstrap: ensure the backend package root (this directory) is on
``sys.path`` so ``import main`` / ``import domain.*`` / ``import core.*`` work
无论测试文件放在仓库何处。"""
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
