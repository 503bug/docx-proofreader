#!/usr/bin/env python3
"""开发者命令行入口：python run.py [serve|check ...]。普通用户请使用 Windows exe。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from proofreader.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
