"""无控制台窗口的 Tkinter 桌面程序入口。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from proofreader.gui import main

if __name__ == "__main__":
    main()
