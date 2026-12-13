"""Изолированная файловая система лаунчера.

Любой путь, с которым работает лаунчер, обязан находиться внутри ROOT_DIR.
Все проверки собраны здесь, чтобы изоляцию было легко тестировать.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

# Идентификаторы профилей, версий, аккаунтов и пр. — только безопасные символы.
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class PathEscapeError(ValueError):
    """Попытка выйти за пределы ROOT_DIR."""


def _plain_path(path: Path) -> Path:
    """Убирает Windows-префикс \\\\?\\, который появляется у длинных путей.

    Path.resolve() на Windows добавляет его к путям длиннее MAX_PATH. Из-за
    этого сравнение с ROOT_DIR ломалось, хотя файл находится внутри него.
    """
    text = str(path)
    if text.startswith("\\\\?\\UNC\\"):
        text = "\\\\" + text[len("\\\\?\\UNC\\"):]
    elif text.startswith("\\\\?\\"):
        text = text[len("\\\\?\\"):]
    return Path(text)


def validate_id(value: str, kind: str = "id") -> str:
    value = str(value or "").strip()
    if not SAFE_ID_RE.match(value):
        raise ValueError(f"Недопустимый {kind}: {value!r}")
    return value


class Paths:
    """Каталоги лаунчера. Ничего не создаёт до вызова prepare()."""

    def __init__(self, root: str | os.PathLike[str]):
        self.root = _plain_path(Path(root).expanduser().resolve())
        self.config_file = self.root / "launcher_config.json"
        self.friends_file = self.root / "friends.json"
        self.runtimes = self.root / "runtimes"
        self.assets = self.root / "assets"
        self.asset_indexes = self.assets / "indexes"
        self.asset_objects = self.assets / "objects"
        self.libraries = self.root / "libraries"
        self.versions = self.root / "versions"
        self.profiles = self.root / "profiles"
        self.exports = self.root / "exports"
        self.cache = self.root / "cache"
        self.avatars = self.cache / "avatars"
        self.skins = self.cache / "skins"
        self.capes = self.cache / "capes"
        self.temp = self.root / "temp"
        self.logs = self.root / "logs"
        self.locales = self.root / "locales"
        self.updates = self.root / "updates"
        # id профиля -> имя папки внутри profiles. Заполняется ProfileService,
        # чтобы папки могли называться по-человечески, а id оставался стабильным.
        self.profile_dirs: dict[str, str] = {}

    # ------------------------------------------------------------------ utils
    def ensure(self, path: str | os.PathLike[str]) -> Path:
        """Приводит путь к абсолютному и требует, чтобы он был внутри ROOT_DIR."""
        p = Path(path)
        if not p.is_absolute():
            p = self.root / p
        resolved = _plain_path(p.resolve())
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise PathEscapeError(
                f"Путь {resolved} находится за пределами ROOT_DIR {self.root}"
            ) from exc
        return resolved

    def is_inside(self, path: str | os.PathLike[str]) -> bool:
        try:
            self.ensure(path)
            return True
        except PathEscapeError:
            return False

    def join(self, base: str | os.PathLike[str], *parts: str) -> Path:
        """Безопасное соединение путей: части не могут содержать разделители."""
        for part in parts:
            text = str(part)
            if not text or text in (".", "..") or "/" in text or "\\" in text:
                raise PathEscapeError(f"Недопустимый элемент пути: {part!r}")
            if ":" in text:
                raise PathEscapeError(f"Недопустимый элемент пути: {part!r}")
        return self.ensure(Path(base).joinpath(*parts))

    def relative(self, path: str | os.PathLike[str]) -> str:
        return self.ensure(path).relative_to(self.root).as_posix()

    # --------------------------------------------------------------- resources
    def profile_dir(self, profile_id: str) -> Path:
        folder = self.profile_dirs.get(str(profile_id), str(profile_id))
        return self.join(self.profiles, folder)

    def version_dir(self, version_id: str) -> Path:
        return self.join(self.versions, validate_id(version_id, "версия"))

    def runtime_dir(self, name: str) -> Path:
        return self.join(self.runtimes, validate_id(name, "рантайм"))

    def export_file(self, filename: str) -> Path:
        safe = re.sub(r"[^A-Za-zА-Яа-я0-9._ -]+", "_", Path(filename).name)
        if not safe.lower().endswith(".zip"):
            safe += ".zip"
        return self.join(self.exports, safe)

    # ----------------------------------------------------------------- create
    def prepare(self) -> None:
        for directory in (
            self.root,
            self.runtimes,
            self.assets,
            self.asset_indexes,
            self.asset_objects,
            self.libraries,
            self.versions,
            self.profiles,
            self.exports,
            self.cache,
            self.avatars,
            self.skins,
            self.capes,
            self.temp,
            self.logs,
            self.locales,
            self.updates,
        ):
            directory.mkdir(parents=True, exist_ok=True)
