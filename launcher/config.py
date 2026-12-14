"""Хранение настроек лаунчера в ROOT_DIR/launcher_config.json."""

from __future__ import annotations

import copy
import threading
from pathlib import Path
from typing import Any

from .net import DEFAULT_MIRROR, LEGACY_DEFAULT_MIRROR
from .util import read_json, write_json

# Старые сборки сохраняли в конфиг client ID приложения Azure, которое больше
# не выдаёт device code (AADSTS700016). Такое значение считаем пустым и
# заменяем встроенным публичным client ID.
LEGACY_MICROSOFT_CLIENT_IDS = {"00000000402b5328"}

DEFAULT_CONFIG: dict[str, Any] = {
    "language": "ru",
    "memory": {"xms": "2G", "xmx": "4G", "jvm_args": ""},
    "window": {"width": 854, "height": 480},
    "java_path": "",
    "curseforge_api_key": "",
    "microsoft_client_id": "",
    "discord": {
        # Rich Presence: статус в профиле Discord. Без Application ID
        # подключение не запускается.
        "enabled": True,
        "client_id": "1582012844323381270",
        "large_image": "",
    },
    "downloads": {"concurrency": 8, "retries": 3},
    "network": {
        "download_source": "official",
        "mirror": DEFAULT_MIRROR,
        "proxy": "",
    },
    "accounts": [],
    "selected_account": None,
    "last_profile": None,
    "check_updates": True,
    "ui": {
        # Тема интерфейса: classic (по умолчанию) или glass (Liquid Glass).
        "glass": False,
        # Акцентная палитра: emerald, ocean, violet, rose, amber, sunset,
        # crimson, slate или custom (тогда используется accent).
        "palette": "emerald",
        "accent": "#34d399",
        # Отдельные акценты: слева (сайдбар) и справа (контент).
        # Пусто — используется общий accent.
        "accent_left": "",
        "accent_right": "",
    },
    "updates": {
        # Репозиторий GitHub с релизами (приватный или публичный).
        "repo": "IMarandici/ml-launcher",
        # Токен нужен только для приватного репозитория. Если пусто,
        # используется переменная ML_UPDATE_TOKEN или вшитый при сборке.
        "token": "",
        "auto_check": True,
        # Имя файла релиза и адрес API (можно подменить для тестов).
        "asset": "MLLauncher.exe",
        "api": "https://api.github.com",
    },
}


def deep_merge(base: dict, extra: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


class Config:
    def __init__(self, path: Path, defaults: dict | None = None):
        self.path = path
        self.defaults = defaults or DEFAULT_CONFIG
        self._lock = threading.RLock()
        self.data: dict[str, Any] = copy.deepcopy(self.defaults)
        self.load()

    # ------------------------------------------------------------------ io
    def load(self) -> None:
        with self._lock:
            stored = read_json(self.path, {}) or {}
            if not isinstance(stored, dict):
                stored = {}
            raw_config = stored
            self.data = deep_merge(self.defaults, stored)
            migrated = False
            if str(self.data.get("microsoft_client_id") or "").strip() in LEGACY_MICROSOFT_CLIENT_IDS:
                self.data["microsoft_client_id"] = ""
                migrated = True
            network = self.data.get("network")
            if isinstance(network, dict) and not network.get("official_default"):
                # В ранних сборках источником по умолчанию было зеркало (auto).
                # Сохранённый auto переводим на official один раз; если после
                # этого пользователь сам выберет auto, миграция не повторится.
                if str(network.get("download_source") or "").lower() == "auto":
                    network["download_source"] = "official"
                network["official_default"] = True
                migrated = True
            if isinstance(network, dict) and not network.get("mirror_default_fixed"):
                # bmclapi2.bangbang93.com перестал отвечать у части провайдеров.
                # Старое значение по умолчанию (если его не меняли) переводим на
                # рабочий домен; выбранное вручную зеркало не трогаем.
                stored = str(network.get("mirror") or "").strip().rstrip("/")
                if stored == LEGACY_DEFAULT_MIRROR.rstrip("/"):
                    network["mirror"] = DEFAULT_MIRROR
                network["mirror_default_fixed"] = True
                migrated = True
            updates = self.data.get("updates")
            if isinstance(updates, dict) and not updates.get("migrated"):
                # Раньше была только галочка check_updates верхнего уровня.
                if "check_updates" in raw_config:
                    updates["auto_check"] = bool(raw_config.get("check_updates"))
                updates["migrated"] = True
                migrated = True
            discord = self.data.get("discord")
            if isinstance(discord, dict) and not discord.get("default_id_applied"):
                # Владелец лаунчера один раз получает встроенный Application ID,
                # но после этого может очистить поле и оно останется пустым.
                if not str(discord.get("client_id") or "").strip():
                    discord["client_id"] = DEFAULT_CONFIG["discord"]["client_id"]
                discord["default_id_applied"] = True
                migrated = True
            if migrated or not self.path.exists():
                self.save()

    def save(self) -> None:
        with self._lock:
            write_json(self.path, self.data)

    # --------------------------------------------------------------- access
    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return copy.deepcopy(self.data.get(key, default))

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self.data[key] = copy.deepcopy(value)
            self.save()

    def update(self, patch: dict) -> dict:
        with self._lock:
            self.data = deep_merge(self.data, patch or {})
            self.save()
            return copy.deepcopy(self.data)

    def patch_section(self, name: str, values: dict) -> dict:
        with self._lock:
            current = self.data.get(name)
            if not isinstance(current, dict):
                current = {}
            current = deep_merge(current, values or {})
            self.data[name] = current
            self.save()
            return copy.deepcopy(current)

    # ------------------------------------------------------------- accounts
    @property
    def accounts(self) -> list[dict]:
        return self.get("accounts", []) or []

    def save_accounts(self, accounts: list[dict]) -> None:
        with self._lock:
            self.data["accounts"] = copy.deepcopy(accounts)
            self.save()

    def public(self) -> dict[str, Any]:
        """Конфиг для отдачи в UI: без токенов и ключей."""
        with self._lock:
            data = copy.deepcopy(self.data)
        data["accounts"] = [
            {
                "id": acc.get("id"),
                "type": acc.get("type"),
                "username": acc.get("username"),
                "uuid": acc.get("uuid"),
                "expires_at": acc.get("expires_at"),
            }
            for acc in data.get("accounts", [])
        ]
        data["curseforge_api_key_set"] = bool(data.pop("curseforge_api_key", ""))
        updates = data.get("updates")
        if isinstance(updates, dict):
            updates["token_set"] = bool(updates.pop("token", ""))
        return data
