"""Генерирует version_info.txt для PyInstaller из версии лаунчера.

Без этого ресурса Windows показывает в диспетчере задач и свойствах файла
имя «MLLauncher.exe» вместо «ML Launcher».
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build" / "version_info.txt"


def read_version() -> str:
    """Читает __version__ без импорта пакета (скрипт запускается из scripts/)."""
    text = (ROOT / "launcher" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not match:
        raise SystemExit("Не найдена __version__ в launcher/__init__.py")
    return match.group(1)

TEMPLATE = """VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({v0}, {v1}, {v2}, 0),
    prodvers=({v0}, {v1}, {v2}, 0),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          StringStruct('CompanyName', 'ML Launcher'),
          StringStruct('FileDescription', 'ML Launcher'),
          StringStruct('FileVersion', '{version}'),
          StringStruct('InternalName', 'MLLauncher'),
          StringStruct('OriginalFilename', 'MLLauncher.exe'),
          StringStruct('ProductName', 'ML Launcher'),
          StringStruct('ProductVersion', '{version}'),
          StringStruct('LegalCopyright', 'Personal use')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def main() -> None:
    version = read_version()
    parts = [int(part) for part in version.split(".") if part.isdigit()][:3]
    while len(parts) < 3:
        parts.append(0)
    text = TEMPLATE.format(v0=parts[0], v1=parts[1], v2=parts[2], version=version)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"version_info: {OUT} ({version})")


if __name__ == "__main__":
    main()
