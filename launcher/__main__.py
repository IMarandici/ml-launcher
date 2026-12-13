"""Точка входа: python -m launcher --root <папка>."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import webbrowser
from pathlib import Path

from . import APP_NAME, __version__
from .app import App
from .server import serve, start_server


def default_root() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path.cwd()
    return base / "launcher-data"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ml-launcher",
        description="ML Launcher — автономный лаунчер Minecraft с изолированным ROOT_DIR.",
    )
    parser.add_argument(
        "--root",
        type=str,
        default=os.environ.get("ML_ROOT") or str(default_root()),
        help="Корневая папка лаунчера (все данные хранятся только внутри неё).",
    )
    parser.add_argument("--port", type=int, default=0, help="Порт локального интерфейса (0 — свободный).")
    parser.add_argument("--browser", action="store_true",
                        help="Открыть интерфейс в системном браузере вместо встроенного окна.")
    parser.add_argument("--no-browser", action="store_true",
                        help="Запустить только локальный сервер, без окна и браузера.")
    parser.add_argument("--lang", type=str, default="", help="Язык интерфейса: ru, en, ...")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)

    app = App(root)
    app.startup_args = list(sys.argv[1:] if argv is None else argv)
    if args.lang:
        try:
            app.set_language(args.lang)
        except ValueError:
            pass

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(app.paths.logs / "launcher.log", encoding="utf-8"),
            logging.StreamHandler(sys.stderr),
        ],
    )
    logger = logging.getLogger("mlauncher")
    logger.info("%s %s, ROOT_DIR=%s", APP_NAME, __version__, root)
    try:
        app.friends.start_if_enabled()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Друзья: не удалось открыть порт: %s", exc)

    def ready(url: str) -> None:
        print(f"{APP_NAME} {__version__}")
        print(f"ROOT_DIR: {root}")
        print(f"Интерфейс: {url}")
        sys.stdout.flush()
        logger.info("Интерфейс: %s", url)

    try:
        if args.no_browser:
            serve(app, port=args.port, open_browser=False, on_ready=ready)
        else:
            server, thread, url = start_server(app, port=args.port, on_ready=ready)
            try:
                if not args.browser:
                    from .window import hide_console, run_window

                    hide_console()
                    if run_window(app, url, logger):
                        return 0
                    logger.warning("Встроенное окно недоступно, открываю браузер")
                webbrowser.open(url)
                while thread.is_alive():
                    thread.join(0.5)
            finally:
                server.shutdown()
                server.server_close()
    except KeyboardInterrupt:
        logger.info("Остановка по Ctrl+C")
    finally:
        app.friends.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
