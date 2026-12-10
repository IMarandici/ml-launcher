"""Профили запуска: создание, изменение, клонирование, установка версии."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from .loaders import LOADERS, version_kind
from .paths import validate_id
from .util import new_id, now_iso, read_json, write_json

PROFILE_FILE = "launcher-profile.json"
PROFILE_SUBDIRS = ("mods", "config", "saves", "resourcepacks", "shaderpacks", "logs", "crash-reports")
WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
INVALID_FOLDER_CHARS = set('<>:"/\\|?*')


def profile_folder_name(name: str, fallback: str = "profile") -> str:
    """Превращает имя профиля в безопасное имя папки (Windows-совместимое)."""
    text = "".join(
        "_" if ch in INVALID_FOLDER_CHARS or ord(ch) < 32 else ch
        for ch in str(name or "").strip()
    )
    text = re.sub(r"\s+", " ", text).strip(" .")
    if not text or text in (".", ".."):
        text = fallback
    if text.split(".")[0].strip().upper() in WINDOWS_RESERVED:
        text = f"_{text}"
    return (text[:80].rstrip(" .") or fallback)
LOADER_ALIASES = {
    "vanilla": "vanilla",
    "fabric": "fabric",
    "forge": "forge",
    "neoforge": "neoforge",
    "neo": "neoforge",
}


def default_profile(name: str, mc_version: str, loader: str = "vanilla", loader_version: str = "") -> dict:
    return {
        "id": new_id("p"),
        "dir": "",
        "name": name,
        "icon": "",
        "mc_version": mc_version,
        "loader": loader,
        "loader_version": loader_version,
        "version_id": "",
        "java_major": 0,
        "memory": {"inherit": True, "xms": "", "xmx": "", "jvm_args": ""},
        "window": {"inherit": True, "width": 0, "height": 0},
        "created_at": now_iso(),
        "last_played": None,
        "play_time": 0,
        "mods": [],
        "notes": "",
    }


class ProfileService:
    def __init__(self, app: Any):
        self.app = app
        self.paths = app.paths
        self._map: dict[str, str] = {}
        self._reindex()

    # ---------------------------------------------------------------- paths
    def _reindex(self) -> None:
        """Строит карту id -> папка и переименовывает старые p-папки.

        Раньше папка профиля называлась случайным id (profiles/p7d9...).
        Теперь она совпадает с именем профиля, а id остаётся внутренним.
        """
        self._map.clear()
        self.paths.profile_dirs.clear()
        if not self.paths.profiles.is_dir():
            return
        entries = sorted(
            (entry for entry in self.paths.profiles.iterdir() if entry.is_dir()),
            key=lambda entry: entry.name.casefold(),
        )
        for entry in entries:
            meta_file = entry / PROFILE_FILE
            meta = read_json(meta_file, None)
            if not isinstance(meta, dict):
                continue
            profile_id = str(meta.get("id") or entry.name)
            desired = self._unique_folder(
                str(meta.get("name") or profile_id), ignore=entry.name
            )
            if desired != entry.name:
                target = self.paths.join(self.paths.profiles, desired)
                try:
                    entry.rename(target)
                    entry = target
                    meta["dir"] = entry.name
                    write_json(entry / PROFILE_FILE, meta)
                except OSError:
                    # Папку мог держать запущенный процесс — не критично.
                    pass
            if meta.get("dir") != entry.name:
                meta["dir"] = entry.name
                write_json(entry / PROFILE_FILE, meta)
            self._map[profile_id] = entry.name
            self.paths.profile_dirs[profile_id] = entry.name

    def _unique_folder(self, name: str, ignore: str | None = None) -> str:
        base = profile_folder_name(name, "profile")
        existing = {
            entry.name.casefold()
            for entry in self.paths.profiles.iterdir()
            if entry.is_dir()
        } if self.paths.profiles.is_dir() else set()
        ignored = (ignore or "").casefold()
        candidate = base
        index = 2
        while candidate.casefold() in existing and candidate.casefold() != ignored:
            candidate = f"{base[:70]} ({index})"
            index += 1
        return candidate

    def directory(self, profile_id: str) -> Path:
        profile_id = str(profile_id)
        if profile_id not in self._map:
            self._reindex()
        folder = self._map.get(profile_id, profile_id)
        return self.paths.join(self.paths.profiles, folder)

    def meta_path(self, profile_id: str) -> Path:
        return self.directory(profile_id) / PROFILE_FILE

    # ----------------------------------------------------------------- read
    def get(self, profile_id: str) -> dict:
        profile_id = validate_id(profile_id, "профиль")
        data = read_json(self.meta_path(profile_id), None)
        if not isinstance(data, dict):
            self._reindex()
            data = read_json(self.meta_path(profile_id), None)
        if not isinstance(data, dict):
            raise KeyError(f"Профиль {profile_id} не найден")
        data.setdefault("id", profile_id)
        data.setdefault("dir", self._map.get(profile_id, profile_id))
        return data

    def exists(self, profile_id: str) -> bool:
        try:
            return self.meta_path(profile_id).is_file()
        except ValueError:
            return False

    def installed_version_id(self, profile: dict) -> str:
        if profile.get("version_id"):
            return str(profile["version_id"])
        if profile.get("loader") in (None, "", "vanilla"):
            return str(profile.get("mc_version") or "")
        return ""

    def is_installed(self, profile: dict) -> bool:
        version_id = self.installed_version_id(profile)
        if not version_id:
            return False
        try:
            directory = self.paths.version_dir(version_id)
        except ValueError:
            return False
        return (directory / f"{version_id}.json").is_file()

    def is_ready(self, profile: dict) -> bool:
        """Версия, клиент и java установлены."""
        if not self.is_installed(profile):
            return False
        version_id = self.installed_version_id(profile)
        directory = self.paths.version_dir(version_id)
        meta = read_json(directory / f"{version_id}.json", {}) or {}
        parent = meta.get("inheritsFrom")
        client_ok = (directory / "client.jar").is_file() or (
            parent and (self.paths.version_dir(parent) / "client.jar").is_file()
        )
        java_ok = bool(self.app.java.installed()) or bool(self.app.config.get("java_path"))
        return bool(client_ok and java_ok)

    def list(self) -> list[dict]:
        result = []
        if not self.paths.profiles.is_dir():
            return result
        self._reindex()
        for entry in sorted(self.paths.profiles.iterdir()):
            if not entry.is_dir():
                continue
            data = read_json(entry / PROFILE_FILE, None)
            if not isinstance(data, dict):
                continue
            profile_id = str(data.get("id") or entry.name)
            data["id"] = profile_id
            data["dir"] = entry.name
            self._map[profile_id] = entry.name
            self.paths.profile_dirs[profile_id] = entry.name
            data["installed"] = self.is_installed(data)
            data["ready"] = self.is_ready(data)
            result.append(data)
        result.sort(key=lambda item: item.get("last_played") or "", reverse=True)
        return result

    # ---------------------------------------------------------------- write
    def create(self, payload: dict) -> dict:
        name = str(payload.get("name") or "").strip() or "Новый профиль"
        mc_version = str(payload.get("mc_version") or "").strip()
        if not mc_version:
            raise ValueError("Не указана версия Minecraft")
        loader = LOADER_ALIASES.get(str(payload.get("loader") or "vanilla").lower(), "vanilla")
        loader_version = str(payload.get("loader_version") or "").strip()
        if loader != "vanilla" and not loader_version:
            raise ValueError("Не указана версия загрузчика")

        profile = default_profile(name, mc_version, loader, loader_version)
        profile["id"] = new_id("p")
        profile["dir"] = self._unique_folder(name)
        if payload.get("icon"):
            profile["icon"] = str(payload["icon"])[:4096]
        self._merge_options(profile, payload)
        directory = self.paths.join(self.paths.profiles, profile["dir"])
        directory.mkdir(parents=True, exist_ok=False)
        for sub in PROFILE_SUBDIRS:
            (directory / sub).mkdir(parents=True, exist_ok=True)
        write_json(directory / PROFILE_FILE, profile)
        self._map[profile["id"]] = profile["dir"]
        self.paths.profile_dirs[profile["id"]] = profile["dir"]
        return profile

    def _merge_options(self, profile: dict, payload: dict) -> None:
        memory = payload.get("memory")
        if isinstance(memory, dict):
            profile["memory"] = {
                "inherit": bool(memory.get("inherit", profile["memory"]["inherit"])),
                "xms": str(memory.get("xms") or "").strip(),
                "xmx": str(memory.get("xmx") or "").strip(),
                "jvm_args": str(memory.get("jvm_args") or "").strip(),
            }
        window = payload.get("window")
        if isinstance(window, dict):
            profile["window"] = {
                "inherit": bool(window.get("inherit", profile["window"]["inherit"])),
                "width": int(window.get("width") or 0),
                "height": int(window.get("height") or 0),
            }
        for key in ("notes",):
            if key in payload:
                profile[key] = str(payload.get(key) or "")[:4000]

    def update(self, profile_id: str, payload: dict) -> dict:
        profile = self.get(profile_id)
        old_dir = str(profile.get("dir") or self._map.get(profile_id, profile_id))
        old_name = str(profile.get("name") or "")
        for key in ("name", "mc_version", "loader", "loader_version", "icon"):
            if key in payload and payload[key] is not None:
                value = payload[key]
                if key == "loader":
                    value = LOADER_ALIASES.get(str(value).lower(), "vanilla")
                profile[key] = str(value).strip()
        self._merge_options(profile, payload)
        # смена версии/загрузчика => нужна повторная установка
        if "mc_version" in payload or "loader" in payload or "loader_version" in payload:
            profile["version_id"] = ""
        new_name = str(profile.get("name") or "")
        if new_name != old_name:
            new_dir = self._unique_folder(new_name, ignore=old_dir)
            if new_dir != old_dir:
                source = self.paths.join(self.paths.profiles, old_dir)
                target = self.paths.join(self.paths.profiles, new_dir)
                try:
                    source.rename(target)
                    old_dir = new_dir
                except OSError:
                    # Не удалось переименовать (например, папка занята) —
                    # профиль продолжает работать в старой папке.
                    pass
        profile["dir"] = old_dir
        self._map[profile_id] = old_dir
        self.paths.profile_dirs[profile_id] = old_dir
        write_json(self.meta_path(profile_id), profile)
        return profile

    def save(self, profile: dict) -> dict:
        profile_id = validate_id(profile["id"], "профиль")
        folder = str(profile.get("dir") or self._map.get(profile_id) or profile_id)
        profile["dir"] = folder
        self._map[profile_id] = folder
        self.paths.profile_dirs[profile_id] = folder
        directory = self.paths.join(self.paths.profiles, folder)
        directory.mkdir(parents=True, exist_ok=True)
        write_json(directory / PROFILE_FILE, profile)
        return profile

    def delete(self, profile_id: str, keep_files: bool = False) -> None:
        directory = self.directory(profile_id)
        if not directory.is_dir():
            raise KeyError(f"Профиль {profile_id} не найден")
        if keep_files:
            meta = directory / PROFILE_FILE
            meta.unlink(missing_ok=True)
        else:
            shutil.rmtree(directory)
        self._map.pop(profile_id, None)
        self.paths.profile_dirs.pop(profile_id, None)

    def clone(self, profile_id: str, new_name: str | None = None) -> dict:
        source = self.get(profile_id)
        source_dir = self.directory(profile_id)
        clone = dict(source)
        clone["id"] = new_id("p")
        clone["name"] = new_name or f"{source.get('name')} (копия)"
        clone["dir"] = self._unique_folder(clone["name"])
        clone["created_at"] = now_iso()
        clone["last_played"] = None
        clone["play_time"] = 0
        target_dir = self.paths.join(self.paths.profiles, clone["dir"])
        shutil.copytree(source_dir, target_dir, ignore=shutil.ignore_patterns(PROFILE_FILE, "logs"))
        for sub in PROFILE_SUBDIRS:
            (target_dir / sub).mkdir(parents=True, exist_ok=True)
        write_json(target_dir / PROFILE_FILE, clone)
        self._map[clone["id"]] = clone["dir"]
        self.paths.profile_dirs[clone["id"]] = clone["dir"]
        return clone

    # --------------------------------------------------------------- install
    def install(self, profile_id: str, task: Any) -> dict:
        profile = self.get(profile_id)
        mc = str(profile.get("mc_version") or "")
        loader = str(profile.get("loader") or "vanilla")
        loader_version = str(profile.get("loader_version") or "")

        task.progress(2, stage="profile.install", detail=profile.get("name", ""))
        result = self.app.loaders.install(mc, loader, loader_version, task)
        version_id = result["version_id"]

        task.check_cancelled()
        task.progress(0, stage="version.ensure")
        summary = self.app.minecraft.ensure_version(version_id, task)

        # Java скачивается на этапе установки, иначе профиль навсегда остаётся
        # «не готов» на чистой системе (кнопка «Играть» не появляется).
        task.check_cancelled()
        task.progress(0, stage="java.detect", detail=f"Java {summary.get('java_major') or ''}")
        self.app.java.ensure_java(int(summary.get("java_major") or 8), task)

        profile["version_id"] = version_id
        profile["java_major"] = int(summary.get("java_major") or 0)
        self.save(profile)
        task.progress(100, stage="version.done", detail=version_id)
        return {
            "profile": profile,
            "version": summary,
            "kind": version_kind(version_id),
        }

    def touch(self, profile_id: str) -> None:
        profile = self.get(profile_id)
        profile["last_played"] = now_iso()
        self.save(profile)

    def add_play_time(self, profile_id: str, seconds: int) -> None:
        try:
            profile = self.get(profile_id)
        except KeyError:
            return
        profile["play_time"] = int(profile.get("play_time") or 0) + int(seconds)
        self.save(profile)
