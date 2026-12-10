"""Входная точка для сборки PyInstaller (не пакетный запуск)."""

import sys

from launcher.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
