"""Сборка приложения: сервисы и общий контекст."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import APP_NAME, USER_AGENT, __version__
from .accounts import AccountService
from .archive import ArchiveService
from .config import Config
from .i18n import I18n
from .java import JavaService
from .launch import LaunchService
from .loaders import LoaderService
from .minecraft import MinecraftService
from .mods import ModService
from .net import HttpClient, list_mirrors
from .packcode import PackCodeService
from .paths import Paths
from .profiles import ProfileService
from .richpresence import RichPresenceService
from .steam import SteamService
from .tasks import TaskManager
from .updates import UpdateService


class App:
    def __init__(self, root: str | Path, *, user_agent: str = USER_AGENT):
        self.paths = Paths(root)
        self.paths.prepare()
        # Система друзей удалена; старый файл с кодами и ключами больше не нужен.
        try:
            (self.paths.root / "friends.json").unlink(missing_ok=True)
        except OSError:
            pass
        self.config = Config(self.paths.config_file)
        # Аргументы запуска нужны, чтобы обновление перезапустило лаунчер
        # с тем же ROOT_DIR и режимом окна.
        self.startup_args: list[str] | None = None
        self.i18n = I18n(self.paths.locales, default="ru")
        downloads = self.config.get("downloads", {}) or {}
        self.http = HttpClient(
            self.paths,
            user_agent=user_agent,
            retries=int(downloads.get("retries", 3) or 3),
            config=self.config,
        )
        self.tasks = TaskManager()
        self.minecraft = MinecraftService(self)
        self.java = JavaService(self)
        self.loaders = LoaderService(self)
        self.profiles = ProfileService(self)
        self.accounts = AccountService(self)
        self.mods = ModService(self)
        self.archive = ArchiveService(self)
        self.packcode = PackCodeService(self)
        self.steam = SteamService(self)
        self.launch = LaunchService(self)
        self.richpresence = RichPresenceService(self)
        self.updates = UpdateService(self)
        self.name = APP_NAME
        self.version = __version__

    # ------------------------------------------------------------------ lang
    @property
    def language(self) -> str:
        return self.i18n.resolve(str(self.config.get("language") or "ru"))

    def set_language(self, code: str) -> str:
        lang = self.i18n.resolve(code)
        if lang != code.lower():
            raise ValueError(f"Язык {code} не поддерживается")
        self.config.set("language", lang)
        return lang

    # ------------------------------------------------------------- snapshot
    def bootstrap(self) -> dict[str, Any]:
        return {
            "app": {
                "name": self.name,
                "version": self.version,
                "root": str(self.paths.root),
                "people": "personal",
            },
            "language": self.language,
            "languages": self.i18n.available_languages(),
            "translations": self.i18n.dictionary(self.language),
            "config": self.config.public(),
            "mirrors": list_mirrors(),
            "network_hint": self.http.mirror_hint(),
            "update": self.updates.status(),
            "profiles": self.profiles.list(),
            "accounts": self.accounts.list_public(),
            "installed_versions": self.minecraft.installed(),
            "java_runtimes": self.java.installed(),
            "running": self.launch.running(),
            "rich_presence": self.richpresence.status(),
            "tasks": self.tasks.list()[:10],
        }
