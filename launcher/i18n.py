"""Локализация интерфейса.

Строки хранятся в JSON-словарях: встроенные (launcher/locales/*.json) и
пользовательские (ROOT_DIR/locales/*.json). Новый язык = новый JSON-файл,
код брать из поля `_meta.code`. Фолбэк — русский, затем сам ключ.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from .util import read_json

META_KEY = "_meta"
BUILTIN_DIR = Path(__file__).with_name("locales")


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:  # noqa: D105
        return "{" + key + "}"


class I18n:
    def __init__(self, extra_dir: Path, default: str = "ru"):
        self.extra_dir = extra_dir
        self.default = default
        self._lock = threading.RLock()
        self._cache: dict[str, dict[str, Any]] = {}
        self._languages: dict[str, dict[str, str]] = {}
        self.reload()

    # ------------------------------------------------------------- loading
    def _build_index(self) -> None:
        self._languages = {}
        self._cache = {}
        for directory in (BUILTIN_DIR, self.extra_dir):
            if not directory or not directory.is_dir():
                continue
            for file in sorted(directory.glob("*.json")):
                data = read_json(file, None)
                if not isinstance(data, dict):
                    continue
                meta = data.get(META_KEY, {}) or {}
                code = str(meta.get("code") or file.stem).lower()
                self._cache[code] = {str(k): str(v) for k, v in data.items() if k != META_KEY}
                self._languages[code] = {
                    "code": code,
                    "name": str(meta.get("name") or code.upper()),
                    "native": str(meta.get("native") or meta.get("name") or code.upper()),
                    "direction": str(meta.get("direction") or "ltr"),
                }

    def reload(self) -> None:
        with self._lock:
            self._build_index()

    def available_languages(self) -> list[dict[str, str]]:
        with self._lock:
            if not self._languages:
                self._build_index()
            ordered = sorted(
                self._languages.values(),
                key=lambda item: (item["code"] != self.default, item["code"]),
            )
            return [dict(item) for item in ordered]

    def resolve(self, code: str | None) -> str:
        code = (code or "").lower()
        with self._lock:
            if code in self._cache:
                return code
            return self.default if self.default in self._cache else "ru"

    def dictionary(self, code: str | None) -> dict[str, str]:
        lang = self.resolve(code)
        with self._lock:
            base = dict(self._cache.get(self.default, {}))
            base.update(self._cache.get(lang, {}))
            return base

    # -------------------------------------------------------------- lookup
    def t(self, key: str, lang: str | None = None, **params: Any) -> str:
        text = self.dictionary(lang).get(key, key)
        try:
            return text.format_map(_SafeDict(params))
        except (IndexError, ValueError):
            return text

    def all_translations(self) -> dict[str, dict[str, str]]:
        with self._lock:
            return {code: dict(values) for code, values in self._cache.items()}
