"""Встроенное окно приложения: WebView2 через pywebview.

Открывается как обычное настольное приложение. Если pywebview или
WebView2 недоступны, вызывающий код откатывается на системный браузер.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

STATIC_DIR = Path(__file__).with_name("static")
# pywebview на Windows грузит иконку окна через System.Drawing.Icon, поэтому
# нужен именно .ico (PNG там падает с ArgumentException).
WINDOW_ICON = STATIC_DIR / ("icon.ico" if sys.platform == "win32" else "icon.png")

if sys.platform == "win32":
    # Статические импорты нужны PyInstaller: pywebview выбирает бэкенд динамически.
    try:
        import webview.platforms.edgechromium  # noqa: F401
        import webview.platforms.winforms  # noqa: F401
    except Exception:  # noqa: BLE001
        pass


def hide_console() -> None:
    """Убирает консоль у собранного exe (для запуска как приложения)."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetConsoleWindow()
        if handle:
            ctypes.windll.user32.ShowWindow(handle, 0)
        # ShowWindow скрывает окно, но кнопка консоли в панели задач может
        # остаться. FreeConsole уничтожает консоль вместе с этой кнопкой
        # (терминал, из которого запустили exe, при этом не закрывается).
        kernel32.FreeConsole()
    except Exception:  # noqa: BLE001
        pass


def prepare_taskbar() -> None:
    """Своя AppUserModelID: панель задач группирует окно как ML Launcher."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ML.Launcher")
    except Exception:  # noqa: BLE001
        pass


def run_window(app: Any, url: str, logger: logging.Logger | None = None) -> bool:
    """Запускает встроенное окно и блокирует поток до его закрытия."""
    logger = logger or logging.getLogger("mlauncher")
    try:
        import webview
    except Exception as exc:  # noqa: BLE001
        logger.warning("pywebview недоступен (%s), используется браузер", exc)
        return False

    storage = app.paths.root / "webview"
    try:
        storage.mkdir(parents=True, exist_ok=True)
        prepare_taskbar()
        webview.create_window(
            "ML Launcher",
            url,
            width=1200,
            height=820,
            min_size=(940, 620),
            background_color="#0f1115",
        )
        # private_mode=False + storage_path держат кэш WebView2 внутри ROOT_DIR.
        # icon задаёт иконку окна; у собранного exe она уже вшита в ресурсы.
        webview.start(
            private_mode=False,
            storage_path=str(storage),
            icon=str(WINDOW_ICON) if WINDOW_ICON.exists() else None,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Не удалось открыть встроенное окно: %s", exc)
        return False
    return True
